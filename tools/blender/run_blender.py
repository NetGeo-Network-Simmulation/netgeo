"""Memory-safe Blender launcher. Always go through this instead of calling `blender` directly.

  python3 tools/blender/run_blender.py build [key ...]             # fidelity keys or build_assets GLB stems, <= 4 per Blender (none = all fidelity)
  python3 tools/blender/run_blender.py render <glb> <prefix> [view ...] [--width 1600] [--samples 16]
  python3 tools/blender/run_blender.py render-many <outdir> <glb> [<glb> ...] [view ...] [--width N]   # <outdir>/<glb stem>-<view>.png
  python3 tools/blender/run_blender.py script <script.py> [args ...]  # any other script, same guard rails

Options (before the subcommand's own args):  --threads N  --max-ram-mb M  --lock-timeout S  --group N (1-4, default 4)

* One short-lived `--background --factory-startup` process per --group keys (default 4, max 4); the build
  and render scripts reset the whole scene (datablocks, orphans, gc) between keys, so memory returns to
  baseline and the GLBs are byte-identical to one-key builds. A failing key is reported, the others still run,
  and the exit code is non-zero at the end. If MemAvailable < group x per-key peak + 1 GB the group shrinks.
* A machine-wide lock (exclusive file lock in the user temp dir) lets only one Blender run at a time
  across every agent/terminal; the others wait with a message and give up after --lock-timeout.
* The child runs at below-normal priority with a thread cap (default min(4, cores/2)) and is killed
  cleanly if its working set exceeds --max-ram-mb (needs psutil; without it the guard is off, with a warning).
* Hardware OpenGL is disabled for every background Blender process. Mesa llvmpipe keeps Blender off the desktop GPU;
  render quality and samples are unchanged. Render commands refuse to run while a graphical desktop is active unless
  the caller supplies --allow-active-desktop-render after the user has explicitly accepted that risk. An authorized
  desktop render is forced into a one-thread, 25% duty-cycle quiet profile so sustained heat does not spin up the fan.
"""
import argparse
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
LOCK_PATH = os.path.join(tempfile.gettempdir(), 'netgeo-blender.lock')
LOCK_OFFSET = 4096  # lock a byte past the info text: on Windows a locked region can't be read by other handles

MAX_GROUP = 4
# Observed peak working set of one key in a group process (build: tools/blender/FIDELITY.md measurements; a render
# scene sits near 1.6 GB however many keys the process renders).
PER_KEY_MB = {'build': 320, 'render': 800}
HEADROOM_MB = 1024
DESKTOP_RESERVE_MB = 4096
DESKTOP_RESERVE_CORES = 2
DESKTOP_RENDER_THREADS = 1
DESKTOP_RENDER_DUTY = .25
def _on_ac_power():
    """True when a mains adapter reports online (Linux sysfs); False on battery or unknown."""
    for path in glob.glob('/sys/class/power_supply/*'):
        try:
            with open(os.path.join(path, 'type')) as t, open(os.path.join(path, 'online')) as o:
                if t.read().strip() == 'Mains' and o.read().strip() == '1':
                    return True
        except OSError:
            continue
    return False


# Surya 2026-10-31: the strict limits apply on battery only (laptop idles ~62 C).
# On AC there is no start gate; the pause stays as a hardware-safety backstop.
if _on_ac_power():
    DESKTOP_RENDER_START_C, DESKTOP_RENDER_PAUSE_C, DESKTOP_RENDER_RESUME_C = 999.0, 95.0, 85.0
else:
    DESKTOP_RENDER_START_C, DESKTOP_RENDER_PAUSE_C, DESKTOP_RENDER_RESUME_C = 70.0, 80.0, 70.0
GRAPHICAL_PROCESSES = {'gnome-shell', 'kwin_wayland', 'kwin_x11', 'plasmashell', 'Xorg', 'Xwayland'}

try:
    import psutil
except ImportError:  # the guard degrades, the lock and thread cap still work
    psutil = None


def find_blender():
    if os.environ.get('BLENDER'):
        return os.environ['BLENDER']
    found = shutil.which('blender')
    if found:
        return found
    roots = [os.environ.get(v, '') for v in ('ProgramFiles', 'LOCALAPPDATA')]
    for root in roots:
        hits = sorted(glob.glob(os.path.join(root, '**', 'Blender Foundation', 'Blender *', 'blender.exe'), recursive=True)
                      if root and os.path.isdir(root) else [], reverse=True)
        if hits:
            return hits[0]
    sys.exit('blender not found: put it on PATH or set BLENDER=<path to blender>')


def _try_lock(f):
    f.seek(LOCK_OFFSET)
    if os.name == 'nt':
        import msvcrt
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)


def acquire(label, timeout):
    """Block until this process owns the machine-wide Blender lock. The OS drops it if we crash."""
    f = open(LOCK_PATH, 'a+b', buffering=0)  # noqa: SIM115 - held for the whole run; unbuffered: a buffered read would cross the locked byte
    start, last_msg = time.time(), None
    while True:
        try:
            _try_lock(f)
            break
        except OSError:
            if time.time() - start > timeout:
                sys.exit(f'timed out after {timeout:.0f}s waiting for another Blender run to finish ({LOCK_PATH})')
            if last_msg is None or time.time() - last_msg > 20:
                f.seek(0)
                holder = f.read(512).decode(errors='replace').strip() or 'unknown'
                print(f'[run_blender] another Blender run is active ({holder}); waiting ({time.time() - start:.0f}s)...', flush=True)
                last_msg = time.time()
            time.sleep(2)
    f.seek(0)
    f.truncate(0)
    f.write(f'pid {os.getpid()}, {label}, since {time.strftime("%H:%M:%S")}'.encode())
    f.flush()
    return f


def release(f):
    f.close()  # closing drops the OS lock; the stale text is overwritten by the next holder


def graphical_desktop_processes():
    """Return active desktop processes; an empty set means a headless/TTY session."""
    if not psutil:
        return set()
    found = set()
    for process in psutil.process_iter(['name']):
        try:
            name = process.info.get('name')
            if name in GRAPHICAL_PROCESSES:
                found.add(name)
        except psutil.Error:
            continue
    return found


def cpu_package_temp_c():
    """Best-effort package temperature from Linux thermal zones; None elsewhere."""
    if os.name == 'nt':
        return None
    for zone in glob.glob('/sys/class/thermal/thermal_zone*'):
        try:
            with open(os.path.join(zone, 'type'), encoding='utf-8') as f:
                kind = f.read().strip().lower()
            if kind not in ('x86_pkg_temp', 'cpu-thermal', 'cpu_thermal'):
                continue
            with open(os.path.join(zone, 'temp'), encoding='utf-8') as f:
                raw = float(f.read().strip())
            return raw / 1000 if raw > 1000 else raw
        except (OSError, ValueError):
            continue
    return None


def child_env(blender, threads):
    """Create a bounded, CPU-only Blender environment.

    Blender's glTF exporter dlopen()s libmeshoptimizer.so by bare name; a symlinked launcher
    (~/.local/bin/blender) leaves it off the loader path, so add the install's own lib dir.
    Mesa software rendering is mandatory here: repeated Eevee jobs on the Intel i915 desktop GPU
    caused GPU hangs and host lockups even though process RSS stayed below the memory guard.
    """
    env = dict(os.environ)
    lib = os.path.join(os.path.dirname(os.path.realpath(blender)), 'lib')
    if os.name != 'nt' and os.path.isdir(lib):
        env['LD_LIBRARY_PATH'] = lib + os.pathsep + env.get('LD_LIBRARY_PATH', '')
    if os.name != 'nt':
        env.update({
            'LIBGL_ALWAYS_SOFTWARE': '1',
            'GALLIUM_DRIVER': 'llvmpipe',
            'LP_NUM_THREADS': str(max(1, threads)),
            'MESA_SHADER_CACHE_DISABLE': 'true',
            'OMP_NUM_THREADS': str(max(1, threads)),
            'OPENBLAS_NUM_THREADS': str(max(1, threads)),
            'MKL_NUM_THREADS': str(max(1, threads)),
            'NUMEXPR_NUM_THREADS': str(max(1, threads)),
        })
    return env


def pick_group(requested, kind, desktop_active=False):
    """Shrink the group while MemAvailable is below group x per-key peak + 1 GB (needs psutil)."""
    group = max(1, min(requested, MAX_GROUP))
    if desktop_active and group > 1:
        print(f'[run_blender] graphical desktop active: group reduced {group} -> 1', flush=True)
        group = 1
    if not psutil:
        return group
    avail = psutil.virtual_memory().available / 2**20
    while group > 1 and avail < group * PER_KEY_MB[kind] + HEADROOM_MB:
        group -= 1
    if group != max(1, min(requested, MAX_GROUP)):
        print(f'[run_blender] MemAvailable {avail:.0f} MB: group reduced {requested} -> {group}', flush=True)
    return group


def run(script, args, opts, label):
    """One Blender process under the lock. Returns (returncode, peak_rss_mb, seconds)."""
    cmd = [find_blender(), '--background', '--factory-startup', '-t', str(opts.threads), '--python-exit-code', '1',
           '--python', script, '--', *args]
    lock = acquire(label, opts.lock_timeout)
    child = None
    try:
        flags = 0x4000 if os.name == 'nt' else 0  # BELOW_NORMAL_PRIORITY_CLASS
        child = subprocess.Popen(cmd, creationflags=flags, env=child_env(cmd[0], opts.threads))
        if os.name != 'nt':
            os.setpriority(os.PRIO_PROCESS, child.pid, 15)
        proc = psutil.Process(child.pid) if psutil else None
        if proc and os.name != 'nt':
            try:
                proc.ionice(psutil.IOPRIO_CLASS_IDLE)
            except (AttributeError, psutil.Error, PermissionError):
                pass
        peak, start, over = 0, time.time(), False
        quiet_render = opts.cmd in ('render', 'render-many') and opts.desktop_active
        thermal_paused = False
        last_thermal_message = 0.0
        while child.poll() is None:
            if proc:
                try:
                    rss = sum(p.memory_info().rss for p in [proc, *proc.children(recursive=True)]) / 2**20
                except psutil.Error:
                    rss = 0
                peak = max(peak, rss)
                if rss > opts.max_ram_mb:
                    over = True
                    for p in [*proc.children(recursive=True), proc]:
                        try:
                            p.kill()
                        except psutil.Error:
                            pass
                    child.wait()
                    break
            time.sleep(.2)
            if quiet_render and proc and child.poll() is None:
                package_c = cpu_package_temp_c()
                if package_c is not None and package_c >= DESKTOP_RENDER_PAUSE_C:
                    try:
                        proc.suspend()
                        thermal_paused = True
                        if time.time() - last_thermal_message >= 60:
                            print(f'[run_blender] quiet thermal pause at {package_c:.1f} C; '
                                  f'resume below {DESKTOP_RENDER_RESUME_C:.1f} C', flush=True)
                            last_thermal_message = time.time()
                        while child.poll() is None:
                            time.sleep(2)
                            package_c = cpu_package_temp_c()
                            if package_c is None or package_c <= DESKTOP_RENDER_RESUME_C:
                                break
                    except psutil.Error:
                        pass
                    finally:
                        if thermal_paused and child.poll() is None:
                            try:
                                proc.resume()
                            except psutil.Error:
                                pass
                        thermal_paused = False
                    continue
                # A single llvmpipe worker can still hold one CPU at 100% long
                # enough to make a laptop fan audible.  Suspend the whole
                # Blender process for an equal interval: samples/resolution are
                # unchanged, only wall time grows and average CPU heat halves.
                try:
                    proc.suspend()
                    time.sleep(.2 * (1 - DESKTOP_RENDER_DUTY) / DESKTOP_RENDER_DUTY)
                    proc.resume()
                except psutil.Error:
                    pass
        seconds = time.time() - start
    except KeyboardInterrupt:
        if child and child.poll() is None:
            targets = []
            if psutil:
                try:
                    targets = [*psutil.Process(child.pid).children(recursive=True), psutil.Process(child.pid)]
                except psutil.Error:
                    targets = []
            for process in targets:
                try:
                    process.kill()
                except psutil.Error:
                    pass
            if not targets:
                child.kill()
            child.wait()
        raise
    finally:
        release(lock)
    if over:
        print(f'[run_blender] ABORTED {label}: working set {peak:.0f} MB exceeded --max-ram-mb {opts.max_ram_mb}', flush=True)
        return 3, peak, seconds
    return child.returncode, peak, seconds


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--threads', type=int, default=max(1, min(4, (os.cpu_count() or 2) // 2)))
    ap.add_argument('--max-ram-mb', type=int, default=3072)
    ap.add_argument('--desktop-reserve-mb', type=int, default=DESKTOP_RESERVE_MB,
                    help='minimum MemAvailable left to the graphical desktop (default 4096)')
    ap.add_argument('--desktop-reserve-cores', type=int, default=DESKTOP_RESERVE_CORES,
                    help='logical CPU cores left outside Blender while the graphical desktop is active (default 2)')
    ap.add_argument('--lock-timeout', type=float, default=1800)
    ap.add_argument('--group', type=int, default=MAX_GROUP, help=f'build/render-many: keys per Blender process (1-{MAX_GROUP})')
    ap.add_argument('--allow-active-desktop-render', action='store_true',
                    help='override the desktop render guard only after explicit user authorization; software GL remains mandatory')
    ap.add_argument('cmd', choices=['build', 'render', 'render-many', 'script'])
    ap.add_argument('rest', nargs=argparse.REMAINDER)
    opts = ap.parse_args()
    if not psutil:
        print('[run_blender] psutil missing: RAM guard disabled (pip install psutil)', flush=True)

    desktop = graphical_desktop_processes()
    desktop_active = bool(desktop)
    opts.desktop_active = desktop_active
    if desktop_active:
        total_cores = os.cpu_count() or 2
        spare_cores = max(1, total_cores - max(1, opts.desktop_reserve_cores))
        if opts.threads > spare_cores:
            print(f'[run_blender] graphical desktop active: threads reduced {opts.threads} -> {spare_cores} '
                  f'({opts.desktop_reserve_cores} logical cores reserved)', flush=True)
            opts.threads = spare_cores
        if psutil:
            available_mb = int(psutil.virtual_memory().available / 2**20)
            spare_ram_mb = max(512, available_mb - max(1024, opts.desktop_reserve_mb))
            if opts.max_ram_mb > spare_ram_mb:
                print(f'[run_blender] graphical desktop active: RAM guard reduced {opts.max_ram_mb} -> {spare_ram_mb} MB '
                      f'({opts.desktop_reserve_mb} MB MemAvailable reserved)', flush=True)
                opts.max_ram_mb = spare_ram_mb
        if opts.cmd in ('render', 'render-many') and opts.threads > DESKTOP_RENDER_THREADS:
            print(f'[run_blender] quiet desktop render: threads reduced {opts.threads} -> {DESKTOP_RENDER_THREADS}; '
                  f'{DESKTOP_RENDER_DUTY:.0%} duty cycle; thermal pause at {DESKTOP_RENDER_PAUSE_C:.0f} C', flush=True)
            opts.threads = DESKTOP_RENDER_THREADS
    if opts.cmd in ('render', 'render-many') and desktop_active and not opts.allow_active_desktop_render:
        names = ', '.join(sorted(desktop))
        sys.exit('render deferred: graphical desktop is active '
                 f'({names}). Full-quality rendering is intentionally blocked to protect desktop stability; '
                 'run from a logged-out/headless session, or use --allow-active-desktop-render only with explicit user approval.')
    if opts.cmd in ('render', 'render-many') and desktop_active:
        package_c = cpu_package_temp_c()
        if package_c is None or package_c >= DESKTOP_RENDER_START_C:
            measured = 'unavailable' if package_c is None else f'{package_c:.1f} C'
            sys.exit('render deferred: quiet desktop preflight requires a verified CPU package temperature below '
                     f'{DESKTOP_RENDER_START_C:.1f} C (current: {measured}). No Blender process was started.')
    if os.name != 'nt':
        print(f'[run_blender] CPU-only Mesa llvmpipe, {opts.threads} thread(s); hardware GPU disabled', flush=True)

    results = []
    if opts.cmd == 'build':
        build = os.path.join(HERE, 'build_assets.py')
        keys = opts.rest
        blender = find_blender()
        probe = subprocess.run([blender, '--background', '--factory-startup', '--python', build, '--', '--list-fidelity'],
                               capture_output=True, text=True, check=False,
                               env=child_env(blender, opts.threads)).stdout
        fidelity = next(line.split()[1:] for line in probe.splitlines() if line.startswith('FIDELITY_KEYS'))
        keys = keys or fidelity
        # Anything that is not a fidelity key is a build_assets.py GLB file stem (e.g. corning-cch-01u, router-6671):
        # that run builds the legacy models but writes only the requested files.
        legacy = [k for k in keys if k not in fidelity]
        keys = [k for k in keys if k in fidelity]
        group = pick_group(opts.group, 'build', desktop_active)
        jobs = [(build, ['--only-fidelity', *keys[i:i + group]], ' '.join(keys[i:i + group]))
                for i in range(0, len(keys), group)]
        jobs += [(build, ['--only-legacy', *legacy[i:i + group]], 'legacy ' + ' '.join(legacy[i:i + group]))
                 for i in range(0, len(legacy), group)]
    elif opts.cmd == 'render-many':
        outdir, rest = opts.rest[0], opts.rest[1:]
        glbs, views = [a for a in rest if a.endswith('.glb')], [a for a in rest if not a.endswith('.glb')]
        group = pick_group(opts.group, 'render', desktop_active)
        jobs = []
        for i in range(0, len(glbs), group):
            chunk = glbs[i:i + group]
            args = [a for g in chunk for a in ('--job', g, os.path.join(outdir, os.path.splitext(os.path.basename(g))[0]))]
            jobs.append((os.path.join(HERE, 'render_qa.py'), [*args, *views], 'render ' + ' '.join(map(os.path.basename, chunk))))
    elif opts.cmd == 'render':
        jobs = [(os.path.join(HERE, 'render_qa.py'), opts.rest, f'render {os.path.basename(opts.rest[0])}')]
    else:
        jobs = [(opts.rest[0], opts.rest[1:], os.path.basename(opts.rest[0]))]

    for script, args, label in jobs:
        code, peak, seconds = run(script, args, opts, label)
        results.append((label, code, peak, seconds))
        print(f'[run_blender] {label}: exit {code}, peak {peak:.0f} MB, {seconds:.1f}s', flush=True)
    if len(results) > 1:
        print(f'[run_blender] {len(results)} runs, max peak {max(r[2] for r in results):.0f} MB, total {sum(r[3] for r in results):.1f}s')
    if opts.cmd == 'build':  # tracked tree stays logo-free: pruned GLB in public/3d, logo original in public/3d-local
        sys.path.insert(0, os.path.join(HERE, '..', '..', 'scripts'))
        import glb_logo_prune
        pub = os.path.join(HERE, '..', '..', 'frontend', 'public')
        done = glb_logo_prune.split_tree(os.path.join(pub, '3d'), os.path.join(pub, '3d-local'))
        print(f'[run_blender] logo split: {len(done)} GLB(s) pruned in public/3d, originals in public/3d-local', flush=True)
        subprocess.run(['python3' if os.name == 'posix' else 'py', os.path.join(HERE, 'glb_webp.py')], check=True)  # needs Pillow, like fidelity_textures.py
    bad = [r for r in results if r[1]]
    if bad:  # every group ran; report which failed and exit non-zero
        print('[run_blender] FAILED groups: ' + '; '.join(f'{r[0]} (exit {r[1]})' for r in bad), flush=True)
        sys.exit(max(r[1] for r in bad))


if __name__ == '__main__':
    main()

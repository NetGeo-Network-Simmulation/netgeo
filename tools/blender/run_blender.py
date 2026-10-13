"""Memory-safe Blender launcher. Always go through this instead of calling `blender` directly.

  python tools/blender/run_blender.py build [key ...]              # fidelity GLBs, one Blender per key (none = all)
  python tools/blender/run_blender.py render <glb> <prefix> [view ...] [--width 1600] [--samples 16]
  python tools/blender/run_blender.py script <script.py> [args ...]  # any other script, same guard rails

Options (before the subcommand's own args):  --threads N  --max-ram-mb M  --lock-timeout S  --group N

* One short-lived `--background --factory-startup` process per key (or per --group keys), so memory
  returns to the OS between SKUs.
* A machine-wide lock (exclusive file lock in the user temp dir) lets only one Blender run at a time
  across every agent/terminal; the others wait with a message and give up after --lock-timeout.
* The child runs at below-normal priority with a thread cap (default min(4, cores/2)) and is killed
  cleanly if its working set exceeds --max-ram-mb (needs psutil; without it the guard is off, with a warning).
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


def run(script, args, opts, label):
    """One Blender process under the lock. Returns (returncode, peak_rss_mb, seconds)."""
    cmd = [find_blender(), '--background', '--factory-startup', '-t', str(opts.threads), '--python-exit-code', '1',
           '--python', script, '--', *args]
    lock = acquire(label, opts.lock_timeout)
    try:
        flags = 0x4000 if os.name == 'nt' else 0  # BELOW_NORMAL_PRIORITY_CLASS
        child = subprocess.Popen(cmd, creationflags=flags)
        if os.name != 'nt':
            os.setpriority(os.PRIO_PROCESS, child.pid, 10)
        proc = psutil.Process(child.pid) if psutil else None
        peak, start, over = 0, time.time(), False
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
        seconds = time.time() - start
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
    ap.add_argument('--lock-timeout', type=float, default=1800)
    ap.add_argument('--group', type=int, default=1, help='build: keys per Blender process')
    ap.add_argument('cmd', choices=['build', 'render', 'script'])
    ap.add_argument('rest', nargs=argparse.REMAINDER)
    opts = ap.parse_args()
    if not psutil:
        print('[run_blender] psutil missing: RAM guard disabled (pip install psutil)', flush=True)

    results = []
    if opts.cmd == 'build':
        build = os.path.join(HERE, 'build_assets.py')
        keys = opts.rest
        if not keys:
            probe = subprocess.run([find_blender(), '--background', '--factory-startup', '--python', build, '--', '--list-fidelity'],
                                   capture_output=True, text=True, check=False).stdout
            keys = next(line.split()[1:] for line in probe.splitlines() if line.startswith('FIDELITY_KEYS'))
        jobs = [(build, ['--only-fidelity', *keys[i:i + opts.group]], ' '.join(keys[i:i + opts.group]))
                for i in range(0, len(keys), opts.group)]
    elif opts.cmd == 'render':
        jobs = [(os.path.join(HERE, 'render_qa.py'), opts.rest, f'render {os.path.basename(opts.rest[0])}')]
    else:
        jobs = [(opts.rest[0], opts.rest[1:], os.path.basename(opts.rest[0]))]

    for script, args, label in jobs:
        code, peak, seconds = run(script, args, opts, label)
        results.append((label, code, peak, seconds))
        print(f'[run_blender] {label}: exit {code}, peak {peak:.0f} MB, {seconds:.1f}s', flush=True)
        if code:
            sys.exit(code)
    if len(results) > 1:
        print(f'[run_blender] {len(results)} runs, max peak {max(r[2] for r in results):.0f} MB, total {sum(r[3] for r in results):.1f}s')


if __name__ == '__main__':
    main()

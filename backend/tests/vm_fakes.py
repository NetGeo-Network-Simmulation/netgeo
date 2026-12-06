"""Stand-in qemu / qemu-img / dynamips / bwrap programs, and image files, for the VM tests."""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

FAKE_QEMU = r'''
import json, os, re, select, signal, socket, sys
args = sys.argv[1:]
open(os.path.join(os.getcwd(), "argv.json"), "w").write(json.dumps(sys.argv))
if os.environ.get("FAKE_FAIL") or os.path.exists("fail"):
    sys.stderr.write(open("fail").read()); sys.exit(1)
joined = " ".join(args)
def listen(path):
    s = socket.socket(socket.AF_UNIX); s.bind(path); s.listen(4); return s
con_l = listen(re.search(r"id=con0,path=([^,]+)", joined)[1]); qmp_l = listen(re.search(r"id=qmp0,path=([^,]+)", joined)[1])
nics = []
for m in re.finditer(r"local.path=([^,]+),remote.type=unix,remote.path=([^, ]+)", joined):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM); s.bind(m[1]); nics.append((s, m[2]))
con = None
qmps = []
log = open("qmp.log", "a")
while True:
    r, _, _ = select.select([con_l, qmp_l, *([con] if con else []), *qmps, *[n[0] for n in nics]], [], [])
    for s in r:
        if s is con_l:
            con, _ = s.accept(); con.sendall(b"FAKE BOOT\r\nlogin: ")
        elif s is qmp_l:
            q, _ = s.accept(); q.sendall(b'{"QMP": {}}\n'); qmps.append(q)
        elif s is con:
            d = s.recv(4096)
            if d.startswith(b"send"):
                nics[0][0].sendto(b"\xff" * 12 + b"\x08\x00" + b"hello" * 10, nics[0][1])
            elif d.startswith(b"die"):
                sys.exit(3)
            con.sendall(b"echo:" + d)
        elif s in qmps:
            d = s.recv(4096)
            if not d: qmps.remove(s); continue
            for line in d.splitlines():
                c = json.loads(line); log.write(line.decode() + "\n"); log.flush()
                s.sendall(b'{"event": "X"}\n{"return": {}}\n')
                if c["execute"] in ("quit", "system_powerdown") and not os.path.exists("stubborn"): sys.exit(0)
        else:
            f = s.recv(65536); con and con.sendall(b"frame:%d\r\n" % len(f))
'''

FAKE_IMG = r'''
import json, os, sys
a = sys.argv[1:]
log = os.path.join(os.path.dirname(os.path.abspath(__file__)), "img.log")
open(log, "a").write(json.dumps(a) + "\n")
if a[0] == "info":
    side = a[-1] + ".info"
    if os.path.exists(side):
        print(open(side).read()); sys.exit(0)
    head = open(a[-1], "rb").read(4)
    fmt = {b"QFI\xfb": "qcow2", b"KDMV": "vmdk"}.get(head, "raw")
    print(json.dumps({"format": fmt, "virtual-size": 1048576}))
elif a[0] == "create":
    open(a[-1], "wb").write(b"QFI\xfb overlay")
'''

FAKE_DYNAMIPS = r'''
# A Dynamips hypervisor (-H ip:port) speaking the text protocol: commands go to hv.log in the first folder.
import base64, json, os, select, shlex, socket, sys
host, port = sys.argv[sys.argv.index("-H") + 1].rsplit(":", 1)
log = open(os.path.join(os.getcwd(), "hv.log"), "a")
ctl = socket.socket(); ctl.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); ctl.bind((host, int(port))); ctl.listen(8)
vms, nios, cons, clients, listeners = {}, {}, {}, [], {}
def reply(c, *lines):
    c.sendall("".join(f"101 {l}\r\n" for l in lines[:-1]).encode() + f"{lines[-1]}\r\n".encode())
def handle(c, line):
    log.write(line + "\n"); log.flush()
    w = shlex.split(line)
    mod, cmd, args = w[0], w[1], w[2:]
    if (mod, cmd) == ("hypervisor", "version"): return reply(c, "100-0.2.23-fake")
    if (mod, cmd) == ("hypervisor", "working_dir"): os.chdir(args[0]); return reply(c, "100-OK")
    if (mod, cmd) == ("hypervisor", "stop"): reply(c, "100-OK"); sys.exit(0)
    if mod == "vm" and cmd == "create": vms[args[0]] = {"plat": args[2], "dir": os.getcwd()}; return reply(c, f"100-VM '{args[0]}' created")
    vm = vms.get(args[0]) if mod in ("vm",) or mod.startswith("c") else None
    if mod == "vm" and cmd in ("delete", "clean_delete"): vms.pop(args[0], None); return reply(c, "100-OK")
    if cmd == "set_ios": vm["ios"] = args[1]
    if cmd == "set_ghost_status": vm["ghost"] = args[1]
    if cmd == "set_ghost_file": vm["gfile"] = args[1]
    if cmd == "set_con_tcp_port": vm["con"] = int(args[1])
    if cmd == "slot_add_binding" and args[3] not in ("NM-1FE-TX", "WIC-1T", "PA-4E", "C7200-IO-FE"):
        return reply(c, f"205-VM {args[0]}: unable to add binding for slot {args[1]}/{args[2]}")
    if mod == "nio" and cmd == "create_unix":
        s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM); s.bind(args[1]); nios[args[0]] = (s, args[2])
    if mod == "nio" and cmd == "delete": nios.pop(args[0])[0].close()
    if mod == "vm" and cmd == "start":
        if "ios" not in vm: sys.exit(1)
        if vm.get("ghost") == "1": open(vm["gfile"], "wb").write(b"ghost")
        open(os.path.join(vm["dir"], f"{vm['plat']}_{args[0]}_nvram"), "ab").write(b"x")
        if "con" in vm:
            l = socket.socket(); l.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); l.bind((host, vm["con"])); l.listen(2)
            listeners[l] = args[0]
        return reply(c, f"100-VM '{args[0]}' started")
    if mod == "vm" and cmd == "stop":
        for l, n in list(listeners.items()):
            if n == args[0]: l.close(); del listeners[l]
        return reply(c, f"100-VM '{args[0]}' stopped")
    if cmd == "get_idle_pc_prop": return reply(c, "0x60a1b2c3 [20]", "0x60c08728 [75]", "100-OK")
    if cmd == "extract_config":
        return reply(c, "100-'" + base64.b64encode(b"hostname R1\n").decode() + "' ''")
    reply(c, "100-OK")
bufs = {}
while True:
    r, _, _ = select.select([ctl, *clients, *listeners, *cons, *[n[0] for n in nios.values()]], [], [])
    for s in r:
        if s is ctl:
            c, _ = s.accept(); clients.append(c); bufs[c] = b""
        elif s in listeners:
            c, _ = s.accept(); cons[c] = listeners[s]; c.sendall(b"\xff\xfb\x01\xff\xfb\x03Connected to Dynamips VM \xff\xff\r\nRouter>")
        elif s in cons:
            d = s.recv(4096)
            if not d: del cons[s]; continue
            if d.startswith(b"send"):
                sock, remote = next(iter(nios.values())); sock.sendto(b"\xff" * 12 + b"\x08\x00" + b"hello" * 10, remote)
            s.sendall(b"echo:" + d)
        elif s in clients:
            d = s.recv(4096)
            if not d: clients.remove(s); continue
            bufs[s] += d
            while b"\n" in bufs[s]:
                line, bufs[s] = bufs[s].split(b"\n", 1)
                if line.strip(): handle(s, line.decode().strip())
        else:
            s.recv(65536)
'''

FAKE_BWRAP = r'''
import json, os, sys
open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "bwrap.log"), "a").write(json.dumps(sys.argv) + "\n")
cmd = sys.argv[sys.argv.index("--") + 1:]
os.execv(cmd[0], cmd)
'''


def program(folder: Path, name: str, body: str) -> str:
    path = folder / name
    path.write_text(f"#!{sys.executable} -I\n{body}")
    path.chmod(0o755)
    return str(path)


def raw_image(path: Path) -> Path:
    path.write_bytes(b"\0" * 510 + b"\x55\xaa" + b"\0" * 4096)
    return path


def qcow2_image(path: Path, *, backing=0, features=0, crypt=0, version=3) -> Path:
    head = b"QFI\xfb" + struct.pack(">IQIIQIIQQIIQ", version, backing, 0, 16, 1 << 20, crypt, 1, 0, 0, 1, 0, 0)
    path.write_bytes(head + struct.pack(">Q", features) + b"\0" * 1024)
    return path


def vmdk_image(path: Path, text: str = 'createType="monolithicSparse"\nparentCID=ffffffff\n', capacity=2048) -> Path:
    head = b"KDMV" + struct.pack("<IIQQQQ", 1, 3, capacity, 128, 1, 1)
    path.write_bytes(head.ljust(512, b"\0") + text.encode().ljust(512, b"\0"))
    return path


def ios_image(path: Path) -> Path:
    path.write_bytes(b"\x7fELF\x01\x02\x01" + b"\0" * 4096)
    return path


def logged(path: Path) -> list:
    return [json.loads(line) for line in path.read_text().splitlines()]

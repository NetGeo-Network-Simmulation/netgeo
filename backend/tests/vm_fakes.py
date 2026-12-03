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
import json, os, re, sys, select
open("argv.json", "w").write(json.dumps(sys.argv))
assert os.isatty(0)
open("c3725_i0_nvram", "ab").write(b"x")
os.write(1, b"Connected to Dynamips VM\r\nRouter>")
while True:
    d = os.read(0, 100)
    if not d: break
    if d.startswith(b"\x1d") and b"i" in d:
        os.write(1, b"\r\nDone. Suggested idling PC:\r\n   0x60a1b2c3 (count=20)\r\n   0x60c08728 (count=75)\r\nRestart\r\n")
    else:
        os.write(1, b"echo:" + d)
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

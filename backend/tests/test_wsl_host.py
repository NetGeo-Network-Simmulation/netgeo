"""The engine in the user's own Linux (WSL 2): what the Windows side reads, packs and starts."""
from __future__ import annotations

import io
import sys
import tarfile
from pathlib import Path

import pytest

from app.services import wsl_host

REPO = Path(__file__).resolve().parents[2]


def test_list_keeps_only_usable_systems():
    text = ("  NAME              STATE           VERSION\n* FedoraLinux-44    Stopped         2\n"
            "  docker-desktop    Running         2\n  Old    Stopped         1\n  Ubuntu-26.04      Wird beendet    2\n")
    assert wsl_host.parse_list(text) == [{"name": "FedoraLinux-44", "default": True},
                                         {"name": "Ubuntu-26.04", "default": False}]


def test_status_says_what_is_wrong():
    good = ("os=Ubuntu 26.04 LTS\nuser=me\npython=3.14\nvenv=yes\nqemu-system-x86_64=/usr/bin/qemu-system-x86_64\n"
            "qemu-img=/usr/bin/qemu-img\ndynamips=\nbwrap=/usr/bin/bwrap\nkvm=denied\nmanager=apt-get\n")
    facts = wsl_host.read_status("U", good)
    assert facts["ready"] and facts["qemu"] and facts["sandbox"] and not facts["dynamips"] and facts["kvm"] == "denied"
    assert "python3-venv" in facts["packages"]
    assert "venv" in wsl_host.read_status("U", good.replace("venv=yes\n", ""))["problem"]
    assert "3.11" in wsl_host.read_status("U", good.replace("3.14", "3.11"))["problem"]
    assert not wsl_host.read_status("U", "")["ready"]


def test_payload_holds_the_engine_and_is_stable():
    data = wsl_host.build_payload(REPO)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        names = set(tar.getnames())
        wanted = tar.extractfile("requirements.txt").read().decode()
    assert {"backend/app/main.py", "packaging/launcher.py", "packaging/shell_contract.py", "config-gen/targets.yaml",
            "backend/engine/emulation/vm_adaptor.py"} <= names
    assert not any("__pycache__" in n or "/tests/" in n for n in names)
    assert "fastapi==" in wanted and "asyncpg" not in wanted and "pytest" not in wanted
    assert wsl_host.build_payload(REPO) == data


@pytest.mark.parametrize("bad", ["", "a b", "x;rm", "--exec", "docker-desktop", "gone"])
def test_only_an_installed_system_is_used(monkeypatch, bad):
    monkeypatch.setattr(wsl_host, "distros", lambda: [{"name": "Ubuntu", "default": True}])
    with pytest.raises(wsl_host.WslError):
        wsl_host.status(bad)


def test_install_needs_a_known_package_manager(monkeypatch):
    monkeypatch.setattr(wsl_host, "status", lambda d: wsl_host.read_status(d, "user=me\npython=3.14\nvenv=yes\nkvm=ok\n"))
    with pytest.raises(wsl_host.WslError, match="apt or dnf"):
        wsl_host.install("Arch")
    assert wsl_host.job()["state"] == "idle"


def test_windows_paths_become_linux_paths_only_in_wsl(monkeypatch):
    monkeypatch.delenv("NETGEO_WSL", raising=False)
    assert wsl_host.linux_path(r"C:\img\r.bin") == r"C:\img\r.bin"
    monkeypatch.setenv("NETGEO_WSL", "Ubuntu")
    monkeypatch.setattr(wsl_host.subprocess, "run",
                        lambda argv, **_: type("R", (), {"stdout": "/mnt/c/" + argv[-1][3:].replace("\\", "/") + "\n"}))
    assert wsl_host.linux_path('"C:\\my img\\r.bin"') == "/mnt/c/my img/r.bin"
    assert wsl_host.linux_path("/home/me/r.bin") == "/home/me/r.bin"


async def test_api_is_closed_to_servers(client):
    assert (await client.get("/api/system/wsl")).json()["distros"] == []
    assert (await client.post("/api/system/wsl/Ubuntu/install")).status_code == 404


@pytest.fixture
def launcher():
    sys.path.insert(0, str(REPO / "packaging"))
    import launcher as module

    return module


def test_app_opens_with_the_windows_engine_when_linux_fails(monkeypatch, launcher, capsys):
    started = []

    def start(profile, args, headless_ui=False):
        started.append(profile["mode"])
        if profile["mode"] == "native-wsl":
            raise RuntimeError("no such Linux")
        return "http://127.0.0.1:1/", "static", None, None

    monkeypatch.setattr(sys, "argv", ["netgeo"])
    monkeypatch.setattr(launcher, "_setup_diagnostics", lambda *_: None)
    monkeypatch.setattr(launcher, "_load_runtime_profile", lambda _a: {"mode": "native-wsl", "engineOrigin": "Ubuntu"})
    monkeypatch.setattr(launcher, "_start_runtime", start)
    monkeypatch.setattr(launcher, "_run_native_session", lambda _u: (True, None))
    monkeypatch.setattr(launcher, "_stop_runtime", lambda _r: None)
    monkeypatch.delenv("NETGEO_NO_WINDOW", raising=False)
    monkeypatch.delenv("NETGEO_NO_BROWSER", raising=False)
    monkeypatch.setenv("NETGEO_WSL_ERROR", "")
    launcher.main()
    assert started == ["native-wsl", "native-offline"]
    assert launcher.os.environ["NETGEO_WSL_ERROR"] == "no such Linux"


def test_switch_stops_the_old_engine_before_the_new_one_starts(monkeypatch, launcher):
    order = []
    monkeypatch.setattr(sys, "argv", ["netgeo"])
    monkeypatch.setattr(launcher, "_setup_diagnostics", lambda *_: None)
    monkeypatch.setattr(launcher, "_load_runtime_profile", lambda _a: {"mode": "native-offline", "engineOrigin": ""})
    monkeypatch.setattr(launcher, "_start_runtime", lambda *_a, **_k: order.append("start") or ("u", "static", None, None))
    monkeypatch.setattr(launcher, "_run_native_session", lambda _u: (True, {"mode": "native-wsl", "engineOrigin": "Ubuntu"}))
    monkeypatch.setattr(launcher, "_save_runtime_profile", lambda p: order.append(("save", p["mode"])))
    monkeypatch.setattr(launcher, "_stop_runtime", lambda _r: order.append("stop"))
    monkeypatch.setattr(launcher, "_relaunch", lambda _a: order.append("relaunch"))
    monkeypatch.delenv("NETGEO_NO_WINDOW", raising=False)
    monkeypatch.delenv("NETGEO_NO_BROWSER", raising=False)
    launcher.main()
    assert order == ["start", ("save", "native-wsl"), "stop", "relaunch"]

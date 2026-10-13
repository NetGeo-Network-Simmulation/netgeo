"""The ``srl`` kind: Nokia SR Linux as a bring-your-own-image (BYOI) NOS.

No podman and no SR Linux image on the authoring host: every container below is a recording
fake, so these tests prove NetGeo's own logic only. Whether a real SR Linux boots under rootless
podman, accepts the script and commits it is UNVERIFIED (see packaging/nos/srl/README.md).
"""
from __future__ import annotations

import io
import re
import tarfile
from dataclasses import replace
from pathlib import Path

import pytest

from app.models import Nos
from engine.emulation import podman_adaptor
from engine.emulation.kinds import KINDS, is_routing, routing_kinds
from engine.emulation.podman_adaptor import (
    PUSH_STRATEGIES,
    SRL_CLI,
    ImageNotLocal,
    PodmanAdaptor,
    QuotaExceeded,
    UnknownKind,
)
from engine.netstack.device import Device
from tests.test_byoi import (  # noqa: F401  (fixtures are used by name)
    IMAGE_ID,
    PING,
    lab,
    register,
    store,
)
from tests.test_configgen_golden import _GOLDEN
from tests.test_emul_quota import FakeClient, FakeContainer, adaptor_with
from tests.test_ovs_lab import _link, _node

PACKAGING = Path(__file__).resolve().parents[2] / "packaging" / "nos"
SET_LINES = ("set / system name host-name r1\n"
             "set / interface ethernet-1/1 admin-state enable\n"
             'set / network-instance default protocols bgp neighbor 10.0.0.2 description "to (r2)"\n')
COMMITTED = "All changes have been committed. Leaving candidate mode.\n"
SRL = Device(name="s1", node_id="s1", nos="srl", mode="emul")


# --- registry -----------------------------------------------------------------------
def test_srl_is_a_valid_nos_and_a_byoi_only_routing_kind():
    spec = KINDS["srl"]
    assert Nos("srl") is Nos.srl and is_routing("srl") and "srl" in routing_kinds()
    assert (spec.license_class, spec.bundlable, spec.requires_ack) == ("eula", False, True)
    assert spec.image == ""  # no tag in code: the user's registered image ID is the only image
    assert spec.push_strategy in PUSH_STRATEGIES and spec.console_cmd == ("sr_cli",)
    assert spec.config_format == "cli" and spec.capture_image is None


def test_srl_run_flags_are_the_ones_containerlab_and_nokia_use():
    spec = KINDS["srl"]
    assert spec.privileged and spec.user == "0:0" and spec.env == {"SRLINUX": "1"}
    assert spec.sysctls == {  # containerlab nodes/srl/srl.go `srlSysctl`
        "net.ipv4.ip_forward": "0",
        "net.ipv6.conf.all.disable_ipv6": "0",
        "net.ipv6.conf.all.accept_dad": "0",
        "net.ipv6.conf.default.accept_dad": "0",
        "net.ipv6.conf.all.autoconf": "0",
        "net.ipv6.conf.default.autoconf": "0",
    }
    assert spec.command[:3] == ("sudo", "-E", "bash") and spec.command[-1].endswith("/opt/srlinux/bin/sr_linux")
    assert "/.dockerenv" in spec.command[-1]  # containerlab: needed for non-docker runtimes (podman)
    assert not spec.devices  # containerlab hands SR Linux none
    assert spec.mem_limit_mb >= 2048 and spec.boot_timeout_s >= 300


def test_packaging_readme_ships_and_links_only_official_pages_with_no_download_command():
    text = (PACKAGING / "srl" / "README.md").read_text(encoding="utf-8")
    hosts = {m.group(1) for m in re.finditer(r"https?://([^/\s)>]+)", text)}
    assert hosts <= {"github.com", "documentation.nokia.com", "learn.srlinux.dev"}, hosts
    assert not re.search(r"(?i)\b(docker|podman)\s+pull\b|\bcurl\b|\bwget\b|ghcr\.io", text)
    assert "never downloads" in text.replace("**", "") and "pull" in text  # says it, gives no command
    assert not (PACKAGING / "srl" / "build.sh").exists()  # nothing here builds or fetches an image
    # the numbers the README quotes are the registry's
    assert str(KINDS["srl"].mem_limit_mb // 1024) in text and "EMUL_RAM_BUDGET_MB" in text


# --- spawn: BYOI only, never pulled -----------------------------------------------------
async def test_spawn_without_a_registered_image_is_refused_before_anything_is_created():
    client = FakeClient()
    client.images = type("I", (), {"exists": staticmethod(lambda _: pytest.fail("no image was registered")),
                                   "pull": staticmethod(lambda _: pytest.fail("SR Linux must never be pulled"))})()
    with pytest.raises(RuntimeError, match="user-registered image"):
        await adaptor_with(client, ram_budget_mb=4096).spawn(SRL)
    assert not client.store


async def test_a_registered_image_that_vanished_is_refused_and_never_pulled():
    client = FakeClient()
    client.images = type("I", (), {"exists": staticmethod(lambda _: False),
                                   "pull": staticmethod(lambda _: pytest.fail("SR Linux must never be pulled"))})()
    adaptor = adaptor_with(client, ram_budget_mb=4096, image_overrides={"srl": IMAGE_ID})
    with pytest.raises(ImageNotLocal, match="packaging/nos/srl/README.md"):
        await adaptor.spawn(SRL)
    assert not client.store


async def test_spawn_runs_the_pinned_image_id_with_the_documented_flags():
    seen = {}

    class Recording(FakeClient):
        def create(self, image, name, labels, **kw):
            seen.update(image=image, **kw)
            return super().create(image, name, labels)

    await adaptor_with(Recording(), ram_budget_mb=4096, image_overrides={"srl": IMAGE_ID}).spawn(SRL)
    spec = KINDS["srl"]
    assert seen["image"] == IMAGE_ID and seen["privileged"] is True and seen["user"] == "0:0"
    assert seen["sysctls"] == spec.sysctls and seen["environment"] == {"SRLINUX": "1"}
    assert seen["command"] == list(spec.command) and seen["mem_limit"] == "2048m"
    assert "devices" not in seen and "volumes" not in seen


async def test_the_default_ram_budget_refuses_srl_and_says_which_setting_to_raise():
    client = FakeClient()
    with pytest.raises(QuotaExceeded, match="EMUL_RAM_BUDGET_MB"):
        await adaptor_with(client, image_overrides={"srl": IMAGE_ID}).spawn(SRL)  # default budget 1536 MB
    assert not client.store


async def test_an_unregistered_kind_is_still_unknown():
    with pytest.raises(UnknownKind):
        await adaptor_with(FakeClient()).spawn(Device(name="x", node_id="x", nos="sros", mode="emul"))


# --- the lab gate (acceptance: refuses without an ack) ---------------------------------------
async def test_lab_refuses_srl_without_an_image_then_without_the_ack(client, store, lab):  # noqa: F811
    pid = (await client.post("/api/projects", json={"name": "Srl"})).json()["id"]
    a = await _node(client, pid, "s1", "router", "srl")
    b = await _node(client, pid, "s2", "router", "srl")
    await _link(client, pid, a["interfaces"][0]["id"], b["interfaces"][0]["id"])
    probe = lambda: client.post(PING.format(pid), json={"src": "s1", "dst": "s2", "count": 1})

    no_image = await probe()
    assert no_image.status_code == 422 and no_image.json()["error"]["code"] == "BYOI_IMAGE_REQUIRED"

    row = (await register(client, kind="srl")).json()
    assert (row["kind"], row["license_class"], row["eula_ack"]) == ("srl", "eula", None)
    no_ack = await probe()
    assert no_ack.status_code == 403 and no_ack.json()["error"]["code"] == "BYOI_ACK_REQUIRED"
    assert not lab.store and not lab.created_from  # refused before any container existed
    assert store.pulled == []


# --- config script ------------------------------------------------------------------------
def test_script_lines_keep_set_and_delete_and_drop_comments():
    lines = PodmanAdaptor._srl_lines("# Generated\n\n" + SET_LINES + "delete / interface ethernet-1/9\n")
    assert lines[0] == "set / system name host-name r1" and lines[-1] == "delete / interface ethernet-1/9"
    assert len(lines) == 4 and not any(ln.startswith("#") for ln in lines)


@pytest.mark.parametrize("bad", [
    "bash rm -rf /", "quit", "commit now", "enter candidate", "tools system configuration save",
    "info from running /", "set system name host-name x",  # no `/` root: not a flat line
    "set / system name host-name x | bash", "set / a; commit now", "set / a & b", "set / a `id`", "set / a $(id)",
    "set / a > /tmp/x", "set / a \\", 'set / description "open', "set / a\x07b",
])
def test_script_refuses_anything_but_plain_set_delete_lines(bad):
    with pytest.raises(ValueError, match="plain set/delete"):
        PodmanAdaptor._srl_lines(SET_LINES + bad + "\n")


def test_script_needs_at_least_one_line():
    with pytest.raises(ValueError, match="no set/delete"):
        PodmanAdaptor._srl_lines("# only a comment\n\n")


def test_the_generated_golden_passes_the_filter():
    PodmanAdaptor._srl_lines((_GOLDEN / "srl" / "pe1.cfg").read_text(encoding="utf-8"))


# --- push ------------------------------------------------------------------------------------
class SrlBox(FakeContainer):
    """Scriptable SR Linux: `runs` feeds the output of each `sr_cli -ed < file` run in order."""

    def __init__(self, runs=("", COMMITTED), ready=("running\n", "loaded initial configuration\n")):
        super().__init__("netgeo-s1", {"netgeo.managed": "true", "netgeo.project": "p",
                                       "netgeo.lab": "l", "netgeo.kind": "srl"})
        self.runs, self.ready = list(runs), ready
        self.boot_log = "Finish  Commit of initial factory configuration finished successfully in 5776 milliseconds"
        self.polls = 0
        self.execs: list[list[str]] = []
        self.files: dict[str, str] = {}
        self.scripts: list[list[str]] = []  # contents of every script that was run, in order

    def put_archive(self, path, data):
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            for m in tar.getmembers():
                assert m.mode == 0o600  # the script holds config: private to the container user
                self.files[f"{path}/{m.name}"] = tar.extractfile(m).read().decode()
        return True

    def exec_run(self, argv, demux=False):
        self.execs.append(list(argv))
        if argv[:2] == ["timeout", "10"] and argv[2] == SRL_CLI:  # mgmt_server state probe
            self.polls += 1
            return 0, (self.ready[0].encode() if self.polls > 1 else b"starting\n", None)
        if argv[0] == "cat":
            return 0, (self.ready[1].encode(), None)
        if argv[0] == "grep":  # the management server's log
            return 0, (self.boot_log.encode(), None)
        if argv[0] == "bash":
            command = argv[2]
            if "discard now" in command and "<" not in command:  # the cleanup run
                return 0, (b"", None)
            self.scripts.append(self.files[command.split("< ")[1]].splitlines())
            out = self.runs.pop(0)
            return (124 if out == "TIMEOUT" else 1 if out.startswith("EXIT") else 0), (out.encode(), None)
        return 0, (b"", None)


def pushed(box, config=SET_LINES):
    return adaptor_with(FakeClient([box]), lease_guard=lambda: True)._push_config("s1", config)


@pytest.fixture(autouse=True)
def _fast_sleep(monkeypatch):
    monkeypatch.setattr(podman_adaptor.time, "sleep", lambda _s: None)


def test_push_waits_for_ready_then_validates_before_it_commits():
    box = SrlBox()
    assert pushed(box) == {"applied": True, "validated": True}
    assert box.polls == 2  # first poll: not running yet
    lines = SET_LINES.splitlines()
    assert box.scripts == [[*lines, "commit validate", "discard now"], [*lines, "commit now"]]
    runs = [a for a in box.execs if a[0] == "bash"]
    assert all(a[1] == "-c" and re.fullmatch(rf"timeout 120 {SRL_CLI} -ed < /tmp/\.netgeo-[0-9a-f]{{32}}\.cli", a[2]) for a in runs)
    removed = [a for a in box.execs if a[:2] == ["rm", "-f"]]
    assert sorted(a[2] for a in removed) == sorted(box.files)  # no script is left behind
    assert box.execs.index(next(a for a in box.execs if a[0] == "cat")) < box.execs.index(runs[0])


def test_a_validation_error_never_reaches_the_commit():
    box = SrlBox(runs=["Error: Unknown token 'bogus'.\n"])
    with pytest.raises(RuntimeError, match="SR Linux rejected configuration"):
        pushed(box)
    assert len(box.scripts) == 1 and "commit now" not in "".join(box.scripts[0])
    assert [a for a in box.execs if a[:2] == ["rm", "-f"]]


@pytest.mark.parametrize("commit_out", ["Error: Validation failed\n", "", "EXIT nonzero"])
def test_a_failed_commit_raises_and_discards_the_candidate(commit_out):
    box = SrlBox(runs=["", commit_out])
    with pytest.raises(RuntimeError, match="SR Linux commit failed"):
        pushed(box)
    assert any(a[0] == "bash" and a[2] == f"timeout 30 {SRL_CLI} -ed discard now" for a in box.execs)


def test_a_hung_sr_cli_is_cut_off_with_a_clear_error_and_the_candidate_is_discarded():
    box = SrlBox(runs=["", "TIMEOUT"])
    with pytest.raises(RuntimeError, match=r"SR Linux commit failed: sr_cli did not return within 120 s"):
        pushed(box)
    assert any(a[0] == "bash" and a[2] == f"timeout 30 {SRL_CLI} -ed discard now" for a in box.execs)


def test_the_cli_error_line_is_part_of_the_rejection():
    box = SrlBox(runs=["At line 24: Parsing error: While parsing 'afi-safi': Wrong value\n"])
    with pytest.raises(RuntimeError, match=r"rejected configuration: At line 24: Parsing error: While parsing 'afi-safi'"):
        pushed(box)


def test_a_node_whose_own_first_commit_failed_is_refused_instead_of_hanging_later():
    box = SrlBox()
    box.boot_log = "Finish  Commit of initial factory configuration failed in 33016 milliseconds"
    with pytest.raises(RuntimeError, match="first commit failed while booting"):
        pushed(box)
    assert not box.scripts  # nothing was loaded into it


def test_push_gives_up_if_sr_linux_never_finishes_booting(monkeypatch):
    monkeypatch.setitem(KINDS, "srl", replace(KINDS["srl"], boot_timeout_s=1.0))
    box = SrlBox(ready=("starting\n", ""))
    with pytest.raises(RuntimeError, match="did not finish booting"):
        pushed(box)
    assert not box.files and all(a[0] in ("timeout", "cat") for a in box.execs)


def test_unsafe_config_is_refused_before_touching_the_container():
    box = SrlBox()
    with pytest.raises(ValueError, match="plain set/delete"):
        pushed(box, "set / a; bash")
    assert not box.execs and not box.files

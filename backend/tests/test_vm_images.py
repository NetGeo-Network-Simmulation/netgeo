"""User-supplied VM images are untrusted: every way to smuggle another file in is refused."""
from __future__ import annotations

import json
import os

import pytest

from engine.emulation.vm_images import (
    ImageRejected,
    check_disk,
    check_ios,
    resolve_path,
    still_same,
)
from tests.vm_fakes import (
    FAKE_IMG,
    ios_image,
    program,
    qcow2_image,
    raw_image,
    vmdk_image,
)


@pytest.fixture
def img(tmp_path):
    return program(tmp_path, "qemu-img", FAKE_IMG)


def bad(path, img, match, **kw):
    with pytest.raises(ImageRejected, match=match) as err:
        check_disk(str(path), img, **kw)
    assert str(os.path.dirname(path)) not in str(err.value)  # the folder is never echoed


@pytest.mark.parametrize("make,fmt", [(raw_image, "raw"), (qcow2_image, "qcow2"), (vmdk_image, "vmdk")])
def test_good_disks_are_accepted_and_pinned(tmp_path, img, make, fmt):
    path = make(tmp_path / "disk")
    facts = check_disk(str(path), img)
    assert (facts.path, facts.fmt) == (os.path.realpath(path), fmt)
    assert still_same(facts.path, facts.identity)
    with open(path, "ab") as fh:
        fh.write(b"x")
    assert not still_same(facts.path, facts.identity)


def test_a_path_swapped_for_a_link_is_noticed(tmp_path, img):
    path = raw_image(tmp_path / "disk")
    facts = check_disk(str(path), img)
    os.rename(path, tmp_path / "other")
    os.symlink(tmp_path / "other", path)  # same inode, size and time behind a link
    assert not still_same(facts.path, facts.identity)


@pytest.mark.parametrize("kw,match", [
    ({"backing": 200}, "depends on another file"),
    ({"features": 0b100}, "depends on another file"),
    ({"crypt": 1}, "encrypted"),
    ({"version": 9}, "not supported"),
])
def test_qcow2_header_attacks(tmp_path, img, kw, match):
    bad(qcow2_image(tmp_path / "d.qcow2", **kw), img, match)


@pytest.mark.parametrize("kw", [
    {"text": 'createType="monolithicFlat"\n'},
    {"text": 'createType="monolithicSparse"\nparentCID=abcd0123\n'},
    {"text": 'createType="monolithicSparse"\nparentCID=ffffffff\nparentFileNameHint="/etc/shadow"\n'},
    {"capacity": 0},  # QEMU would then read it as a descriptor that names other files
])
def test_vmdk_attacks(tmp_path, img, kw):
    bad(vmdk_image(tmp_path / "d.vmdk", **kw), img, "VMDK|depends on another file")


def test_vmdk_descriptor_text_file(tmp_path, img):
    path = tmp_path / "d.vmdk"
    path.write_text('# Disk DescriptorFile\ncreateType="monolithicFlat"\nRW 1 FLAT "/etc/passwd" 0\n')
    bad(path, img, "other files")


@pytest.mark.parametrize("info,match", [
    ({"format": "raw", "virtual-size": 1}, "format is not accepted"),  # disagrees with the header
    ({"format": "luks", "virtual-size": 1}, "format is not accepted"),
    ({"format": "qcow2", "virtual-size": 1, "backing-filename": "/etc/shadow"}, "depends"),
    ({"format": "qcow2", "virtual-size": 1, "full-backing-filename": "x"}, "depends"),
    ({"format": "qcow2", "virtual-size": 1, "format-specific": {"data": {"data-file": "/x"}}}, "depends"),
    ({"format": "qcow2", "virtual-size": 1, "encrypted": True}, "encrypted"),
    ({"format": "qcow2", "virtual-size": 1 << 60}, "size"),
    ({"format": "qcow2", "virtual-size": "1"}, "size"),
    ([], "format"),
])
def test_qemu_img_has_the_last_word(tmp_path, img, info, match):
    path = qcow2_image(tmp_path / "d")
    (tmp_path / "d.info").write_text(json.dumps(info))
    bad(path, img, match)


def test_vmdk_extent_in_another_file(tmp_path, img):
    path = vmdk_image(tmp_path / "d")
    (tmp_path / "d.info").write_text(json.dumps({
        "format": "vmdk", "virtual-size": 1, "format-specific": {"data": {"extents": [{"filename": "/etc/passwd"}]}}}))
    bad(path, img, "depends")


def test_qemu_img_missing_or_failing(tmp_path, img):
    path = raw_image(tmp_path / "d")
    bad(path, None, "not installed")
    bad(path, "/nonexistent/qemu-img", "could not read")
    (tmp_path / "d.info").write_text("not json")
    bad(path, img, "could not read")


@pytest.mark.parametrize("data,match", [
    (b"PK\x03\x04" + b"\0" * 600, "archive"), (b"\x1f\x8b" + b"\0" * 600, "archive"),
    (b"conectix" + b"\0" * 600, "VHD"), (b"-----BEGIN OPENSSH PRIVATE KEY-----" * 40, "not a bootable"),
    (b"", "not a bootable"), (b"QFI\xfb", "not a complete"),
])
def test_other_files_never_become_a_disk(tmp_path, img, data, match):
    path = tmp_path / "f"
    path.write_bytes(data)
    bad(path, img, match)


def test_path_rules(tmp_path, img):
    real = raw_image(tmp_path / "real")
    link = tmp_path / "link"
    link.symlink_to(real)
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    for path, match in (("rel.img", "full path"), ("", "not valid"), ("/x\n/y", "not valid"), ("/" + "a" * 2000, "not valid"),
                        (f"json:{real}", "full path"), (f"nbd://{real}", "full path"), (str(link), "symbolic link"),
                        (str(tmp_path), "regular file"), (str(fifo), "regular file"), (str(tmp_path / "none"), "no such"),
                        ("/dev/null", "regular file"), ("/proc/self/mem", "not accepted|regular|read")):
        with pytest.raises(ImageRejected, match=match):
            resolve_path(path)
    with pytest.raises(ImageRejected, match="not accepted"):
        resolve_path(str(real), forbidden=(str(tmp_path),))


def test_image_folder_of_a_server(tmp_path, img):
    inside, outside = tmp_path / "images", tmp_path / "other"
    inside.mkdir()
    outside.mkdir()
    good = raw_image(inside / "a")
    secret = raw_image(outside / "b")
    (inside / "dir").symlink_to(outside)  # a folder link must not lead out either
    assert check_disk(str(good), img, image_dir=str(inside)).fmt == "raw"
    for path in (secret, inside / "dir" / "b", inside / ".." / "other" / "b"):
        bad(path, img, "outside", image_dir=str(inside))


def test_unreadable_file(tmp_path, img, monkeypatch):
    path = raw_image(tmp_path / "d")
    monkeypatch.setattr(os, "access", lambda *a: False)
    bad(path, img, "cannot be read")


def test_ios_images(tmp_path):
    assert check_ios(str(ios_image(tmp_path / "i"))).fmt == "ios"
    for data, match in ((b"PK\x03\x04", "zip"), (b"\x7fELF\x02\x01" + b"\0" * 4096, "Dynamips"), (b"MZ" + b"\0" * 4096, "Dynamips"),
                        (b"\x7fELF\x01\x02", "Dynamips")):
        path = tmp_path / "x"
        path.write_bytes(data)
        with pytest.raises(ImageRejected, match=match):
            check_ios(str(path))

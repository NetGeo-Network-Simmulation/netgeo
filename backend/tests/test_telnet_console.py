from __future__ import annotations

import asyncio
import shutil

import pytest
import pytest_asyncio

from app.core.config import get_settings
from app.services.telnet_console import (
    DO,
    ECHO,
    IAC,
    SB,
    SE,
    WILL,
    TelnetNegotiator,
    get_telnet_console_manager,
)


@pytest_asyncio.fixture(autouse=True)
async def _close_telnet_listeners():
    yield
    await get_telnet_console_manager().close_all()


async def _project_with_router(client) -> tuple[str, dict]:
    pid = (await client.post("/api/projects", json={"name": "telnet"})).json()["id"]
    node = await client.post(
        "/api/nodes",
        json={
            "project_id": pid,
            "name": "R1",
            "kind": "router",
            "nos": "ios",
            "interfaces": [{"id": "", "node_id": "", "name": "eth0", "ip": []}],
        },
    )
    assert node.status_code == 201, node.text
    return pid, node.json()


async def _read_until(reader: asyncio.StreamReader, marker: bytes, timeout: float = 4.0) -> bytes:
    data = bytearray()
    while marker not in data:
        try:
            data.extend(await asyncio.wait_for(reader.read(4096), timeout))
        except TimeoutError as exc:
            raise AssertionError(f"missing {marker!r} in {bytes(data)!r}") from exc
    return bytes(data)


async def _line(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, command: str, marker: bytes) -> bytes:
    writer.write(command.encode() + b"\r\n")
    await writer.drain()
    return await _read_until(reader, marker)


def test_negotiator_strips_commands_across_chunks_and_answers_echo():
    parser = TelnetNegotiator()
    assert parser.feed(bytes((IAC, WILL)))[0] == b""
    data, replies = parser.feed(bytes((ECHO,)) + b"show" + bytes((IAC, SB, 31, 0, 80, 0, 24, IAC, SE)) + b" ver")
    assert data == b"show ver"
    assert replies == bytes((IAC, 254, ECHO))
    assert parser.server_echo is True

    assert parser.feed(bytes((IAC, DO)))[0] == b""
    data, _ = parser.feed(bytes((ECHO,)) + b"\r\n")
    assert data == b"\r\n"


def test_line_editor_edits_mid_line_and_preserves_telnet_history():
    from app.services.telnet_console import TelnetLineEditor

    line = TelnetLineEditor()
    line.insert("show ip")
    line.cursor = 5
    line.insert("verbose ")
    assert line.text == "show verbose ip"
    line.cursor = len(line.text)
    line.insert(" route")
    assert line.cursor == len(line.text)
    line.cursor = 9
    line.insert("short ")
    assert line.text == "show verbshort ose ip route"
    assert line.backspace() is None
    assert line.text == "show verbshortose ip route"
    line.replace(0, len(line.text), "show version")
    assert line.submitted() == "show version"
    line.history_up()
    assert line.text == "show version"
    line.history_down()
    assert line.text == ""


async def test_telnet_is_off_by_default(client):
    pid, _node = await _project_with_router(client)
    out = (await client.get(f"/api/lab/{pid}/telnet")).json()
    assert out["enabled"] is False
    assert out["host"] is None
    assert out["nodes"] == []


async def test_telnet_shares_the_web_cli_session_and_persists_config(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "NETGEO_TELNET_CONSOLE", True)
    pid, node = await _project_with_router(client)

    listing = await client.get(f"/api/lab/{pid}/telnet")
    assert listing.status_code == 200, listing.text
    port = listing.json()["nodes"][0]
    assert port["node_id"] == node["id"]
    assert port["host"] == "127.0.0.1"
    assert 0 < port["port"] < 65536

    reader, writer = await asyncio.open_connection(port["host"], port["port"])
    try:
        intro = await _read_until(reader, b"R1>")
        assert bytes((IAC, WILL, ECHO)) in intro
        assert b"loopback only, no authentication" in intro

        assert b"R1#" in await _line(reader, writer, "enable", b"R1#")

        writer.write(b"sh\t")
        await writer.drain()
        completed = await _read_until(reader, b"R1# show ")
        assert b"R1# show " in completed
        assert b"show " in completed

        writer.write(b"?")
        await writer.drain()
        help_ = await _read_until(reader, b"  version")
        assert b"  running-config" in help_
        assert b"R1# show " in help_
        writer.write(b"\x03")
        await writer.drain()

        # The REST console sees the mode change made by Telnet: it is the same session.
        shared = await client.post(
            f"/api/lab/{pid}/cli",
            json={"node": "R1", "command": "configure terminal"},
        )
        assert shared.status_code == 200, shared.text
        assert shared.json()["prompt"].endswith("(config)#")

        out = await _line(
            reader, writer, "interface eth0", b"(config-if)#"
        )
        assert b"%" not in out, out
        out = await _line(
            reader, writer, "ip address 10.0.0.1 255.255.255.252", b"(config-if)#"
        )
        assert b"%" not in out, out
        assert b"R1#" in await _line(reader, writer, "end", b"R1#")
    finally:
        writer.close()
        await writer.wait_closed()

    stored = (await client.get(f"/api/nodes/{node['id']}")).json()
    assert stored["interfaces"][0]["ip"] == ["10.0.0.1/30"], stored["interfaces"]


async def test_two_clients_are_serialized_and_closing_the_lab_closes_the_port(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "NETGEO_TELNET_CONSOLE", True)
    pid, _node = await _project_with_router(client)
    row = (await client.get(f"/api/lab/{pid}/telnet")).json()["nodes"][0]

    first_reader, first_writer = await asyncio.open_connection(row["host"], row["port"])
    await _read_until(first_reader, b"R1>")
    await _line(first_reader, first_writer, "enable", b"R1#")

    second_reader, second_writer = await asyncio.open_connection(row["host"], row["port"])
    try:
        # The second client reaches the same stateful session, already privileged.
        assert b"R1#" in await _read_until(second_reader, b"R1#")
        first_writer.write(b"show version\r\n")
        second_writer.write(b"show ip interface brief\r\n")
        await asyncio.gather(first_writer.drain(), second_writer.drain())
        first_out, second_out = await asyncio.gather(
            _read_until(first_reader, b"R1#"),
            _read_until(second_reader, b"R1#"),
        )
        assert first_out and second_out
        assert b"internal telnet console error" not in first_out + second_out
    finally:
        first_writer.close()
        second_writer.close()
        await first_writer.wait_closed()
        await second_writer.wait_closed()

    rebuilt = await client.post(f"/api/lab/{pid}/rebuild")
    assert rebuilt.status_code == 200, rebuilt.text
    with pytest.raises((ConnectionError, OSError)):
        await asyncio.wait_for(asyncio.open_connection(row["host"], row["port"]), timeout=1.0)


async def test_desktop_telnet_client_reaches_the_prompt(client, monkeypatch):
    executable = shutil.which("telnet")
    if executable is None:
        pytest.skip("desktop telnet client is not installed")
    monkeypatch.setattr(get_settings(), "NETGEO_TELNET_CONSOLE", True)
    pid, _node = await _project_with_router(client)
    row = (await client.get(f"/api/lab/{pid}/telnet")).json()["nodes"][0]

    process = await asyncio.create_subprocess_exec(
        executable,
        row["host"],
        str(row["port"]),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    assert process.stdin is not None
    assert process.stdout is not None
    process.stdin.write(b"enable\r\nshow version\r\n")
    await process.stdin.drain()
    output = bytearray()
    deadline = asyncio.get_running_loop().time() + 5.0
    while (
        not (b"Cisco IOS" in output and output.rstrip().endswith(b"R1#"))
        and asyncio.get_running_loop().time() < deadline
    ):
        output.extend(await asyncio.wait_for(process.stdout.read(4096), timeout=2.0))
    assert b"R1#" in output, output
    assert b"Cisco IOS" in output, output
    process.terminate()
    await asyncio.wait_for(process.wait(), timeout=2.0)

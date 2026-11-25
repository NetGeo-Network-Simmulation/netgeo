"""Loopback-only Telnet bridge for simulated device consoles.

This is deliberately a small RFC 854 subset rather than a Telnet daemon:

* one ephemeral listener per simulated node, bound to ``127.0.0.1``;
* ECHO, SUPPRESS-GO-AHEAD and optional NAWS negotiation;
* each line runs through :mod:`app.services.console`, the same locked
  ``CliSession`` path used by ``/ws/console`` and ``/api/lab/*/cli``;
* listeners are closed when their project's live lab is rebuilt or discarded.

There is no authentication. The loopback binding is the security boundary, so
any local process on the desktop can reach an enabled console port.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass, field

from app.core.config import get_settings
from app.models import Node, NodeMode, Topology
from app.services import console as console_service
from app.store import NotFound, get_repo

logger = logging.getLogger(__name__)

IAC = 255
DONT = 254
DO = 253
WONT = 252
WILL = 251
SB = 250
SE = 240
ECHO = 1
SGA = 3
NAWS = 31

_INTRO = bytes((IAC, WILL, ECHO, IAC, WILL, SGA, IAC, DO, NAWS))
_MAX_CLIENTS_PER_NODE = 8


def _text(value: str) -> bytes:
    """Normalise CLI text to Telnet CRLF without doubling existing CRLF."""
    return value.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n").encode("utf-8")


def _prompt_text(prompt: str) -> str:
    return prompt if prompt.endswith(" ") else f"{prompt} "


class TelnetNegotiator:
    """Incremental Telnet command stripper/negotiator.

    ``feed`` accepts arbitrarily split chunks and returns ``(clean_data,
    replies)``. It consumes IAC commands and subnegotiations instead of
    leaking their bytes into the device CLI.
    """

    def __init__(self) -> None:
        self._state = "data"
        self._command: int | None = None
        self._sub_iac = False
        self.server_echo = True

    def feed(self, chunk: bytes) -> tuple[bytes, bytes]:
        data = bytearray()
        replies = bytearray()
        for byte in chunk:
            if self._state == "data":
                if byte == IAC:
                    self._state = "iac"
                else:
                    data.append(byte)
                continue
            if self._state == "iac":
                if byte == IAC:
                    data.append(IAC)
                    self._state = "data"
                elif byte in (WILL, WONT, DO, DONT):
                    self._command = byte
                    self._state = "option"
                elif byte == SB:
                    self._state = "sub"
                    self._sub_iac = False
                else:
                    self._state = "data"
                continue
            if self._state == "option":
                command = self._command
                self._command = None
                self._state = "data"
                if command == DO and byte == ECHO:
                    self.server_echo = True
                elif command == DONT and byte == ECHO:
                    self.server_echo = False
                elif command == WILL and byte == ECHO:
                    # We own echo; refuse the peer's competing ECHO offer.
                    replies.extend((IAC, DONT, ECHO))
                continue
            # Subnegotiation: discard until IAC SE, including split IAC SE.
            if self._state == "sub":
                self._state = "sub_iac" if byte == IAC else "sub"
                continue
            if self._state == "sub_iac":
                if byte == SE:
                    self._state = "data"
                elif byte != IAC:
                    self._state = "sub"
        return bytes(data), bytes(replies)


@dataclass
class TelnetLineEditor:
    text: str = ""
    cursor: int = 0
    history: list[str] = field(default_factory=list)
    history_pos: int = -1
    draft: str = ""

    def __post_init__(self) -> None:
        self.cursor = max(0, min(self.cursor, len(self.text)))

    def insert(self, value: str) -> None:
        self.text = self.text[: self.cursor] + value + self.text[self.cursor :]
        self.cursor += len(value)
        self.history_pos = -1

    def backspace(self) -> None:
        if self.cursor:
            self.text = self.text[: self.cursor - 1] + self.text[self.cursor :]
            self.cursor -= 1

    def delete(self) -> None:
        self.text = self.text[: self.cursor] + self.text[self.cursor + 1 :]

    def kill_start(self) -> None:
        self.text, self.cursor = self.text[self.cursor :], 0

    def kill_word(self) -> None:
        end = self.cursor
        while end and self.text[end - 1].isspace():
            end -= 1
        while end and not self.text[end - 1].isspace():
            end -= 1
        self.text = self.text[:end] + self.text[self.cursor :]
        self.cursor = end

    def history_up(self) -> None:
        if not self.history:
            return
        if self.history_pos < 0:
            self.draft = self.text
            self.history_pos = len(self.history) - 1
        else:
            self.history_pos = max(0, self.history_pos - 1)
        self.text = self.history[self.history_pos]
        self.cursor = len(self.text)

    def history_down(self) -> None:
        if self.history_pos < 0:
            return
        self.history_pos += 1
        if self.history_pos >= len(self.history):
            self.history_pos = -1
            self.text = self.draft
        else:
            self.text = self.history[self.history_pos]
        self.cursor = len(self.text)

    def replace(self, start: int, end: int, value: str) -> None:
        start = max(0, min(start, len(self.text)))
        end = max(start, min(end, len(self.text)))
        self.text = self.text[:start] + value + self.text[end:]
        self.cursor = start + len(value)

    def submitted(self) -> str:
        command = self.text.strip()
        if command and (not self.history or self.history[-1] != command):
            self.history.append(command)
        self.text, self.cursor, self.history_pos, self.draft = "", 0, -1, ""
        return command


@dataclass(frozen=True)
class TelnetPort:
    node_id: str
    name: str
    nos: str
    host: str
    port: int

    def as_dict(self) -> dict:
        return {
            "node_id": self.node_id,
            "name": self.name,
            "nos": self.nos,
            "host": self.host,
            "port": self.port,
        }


class _TelnetListener:
    def __init__(self, manager: TelnetConsoleManager, project_id: str, node: Node) -> None:
        self.manager = manager
        self.project_id = project_id
        self.node = node
        self.server: asyncio.AbstractServer | None = None
        self.port: int | None = None
        self.clients: set[asyncio.StreamWriter] = set()
        self.command_lock = asyncio.Lock()

    async def start(self) -> None:
        self.server = await asyncio.start_server(
            self._handle,
            host="127.0.0.1",
            port=0,
            reuse_address=False,
            start_serving=True,
        )
        sock = self.server.sockets[0]
        self.port = int(sock.getsockname()[1])

    def snapshot(self) -> TelnetPort:
        assert self.port is not None
        return TelnetPort(
            node_id=self.node.id,
            name=self.node.name,
            nos=str(self.node.nos),
            host="127.0.0.1",
            port=self.port,
        )

    async def close(self) -> None:
        server, self.server = self.server, None
        if server is not None:
            server.close()
        clients, self.clients = list(self.clients), set()
        for writer in clients:
            writer.close()
        if server is not None:
            with contextlib.suppress(Exception):
                await server.wait_closed()
        for writer in clients:
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    async def _write(self, writer: asyncio.StreamWriter, value: bytes) -> None:
        writer.write(value)
        await writer.drain()

    async def _redraw(
        self, writer: asyncio.StreamWriter, prompt: str, editor: TelnetLineEditor
    ) -> None:
        tail = len(editor.text) - editor.cursor
        move = f"\x1b[{tail}D" if tail else ""
        await self._write(writer, _text(f"\r\x1b[K{_prompt_text(prompt)}{editor.text}{move}"))

    @staticmethod
    def _escape(sequence: bytes) -> str | None:
        return {
            b"\x1b[A": "up",
            b"\x1b[B": "down",
            b"\x1b[C": "right",
            b"\x1b[D": "left",
            b"\x1b[H": "home",
            b"\x1b[F": "end",
            b"\x1b[1~": "home",
            b"\x1b[3~": "delete",
            b"\x1b[4~": "end",
        }.get(sequence)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if len(self.clients) >= _MAX_CLIENTS_PER_NODE:
            with contextlib.suppress(Exception):
                await self._write(writer, b"Telnet console busy; close another client.\r\n")
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            return
        self.clients.add(writer)
        repo = get_repo()
        negotiator = TelnetNegotiator()
        editor = TelnetLineEditor()
        skip_lf = False
        escape = bytearray()
        current_prompt = f"{self.node.name}> "
        try:
            await self._write(writer, _INTRO)
            prompt = await console_service.prompt_for(repo, self.node)
            if prompt is None:
                await self._write(writer, b"% node not present in lab\r\n")
                return
            current_prompt = prompt
            await self._write(
                writer,
                b"NetGeo Telnet console - loopback only, no authentication\r\n"
                + _text(f"{self.node.name} ({self.node.nos}) console. Type ? for help.\r\n")
                + _text(_prompt_text(current_prompt)),
            )
            while True:
                chunk = await reader.read(1024)
                if not chunk:
                    return
                data, replies = negotiator.feed(chunk)
                if replies:
                    await self._write(writer, replies)
                for byte in data:
                    if skip_lf and byte == 10:
                        skip_lf = False
                        continue
                    skip_lf = False
                    if escape:
                        escape.append(byte)
                        if byte == 126 or (len(escape) >= 3 and byte in b"ABCDHFPQRS"):
                            key = self._escape(bytes(escape))
                            escape.clear()
                            if key == "left":
                                editor.cursor = max(0, editor.cursor - 1)
                            elif key == "right":
                                editor.cursor = min(len(editor.text), editor.cursor + 1)
                            elif key == "home":
                                editor.cursor = 0
                            elif key == "end":
                                editor.cursor = len(editor.text)
                            elif key == "delete":
                                editor.delete()
                            elif key == "up":
                                editor.history_up()
                            elif key == "down":
                                editor.history_down()
                            if key:
                                await self._redraw(writer, current_prompt, editor)
                        continue
                    if byte == 27:
                        escape.append(byte)
                        continue
                    if byte == 13:
                        skip_lf = True
                    if byte in (8, 127):
                        editor.backspace()
                        if negotiator.server_echo:
                            await self._redraw(writer, current_prompt, editor)
                        continue
                    if byte == 3:  # Ctrl-C discards the current line.
                        editor.text, editor.cursor, editor.history_pos = "", 0, -1
                        await self._write(writer, _text(f"^C\r\n{current_prompt}"))
                        continue
                    if byte == 1:
                        editor.cursor = 0
                        await self._redraw(writer, current_prompt, editor)
                        continue
                    if byte == 5:
                        editor.cursor = len(editor.text)
                        await self._redraw(writer, current_prompt, editor)
                        continue
                    if byte == 21:
                        editor.kill_start()
                        await self._redraw(writer, current_prompt, editor)
                        continue
                    if byte == 23:
                        editor.kill_word()
                        await self._redraw(writer, current_prompt, editor)
                        continue
                    if byte == 4 and not editor.text:  # Ctrl-D on an empty line.
                        return
                    if byte in (9, 63):
                        async with self.command_lock:
                            answer = await console_service.complete(
                                repo,
                                self.node.id,
                                editor.text,
                                editor.cursor,
                                "tab" if byte == 9 else "question",
                            )
                        if byte == 9:
                            editor.replace(
                                answer.replace_start,
                                answer.replace_end,
                                answer.insert_text,
                            )
                            if len(answer.items) > 1:
                                await self._write(
                                    writer,
                                    _text(
                                        "\r\n"
                                        + "\r\n".join(answer.items)
                                        + f"\r\n{answer.prompt}"
                                    ),
                                )
                        if answer.help_text:
                            await self._write(writer, _text("\r\n" + answer.help_text))
                        current_prompt = answer.prompt
                        await self._redraw(writer, current_prompt, editor)
                        continue
                    if byte not in (10, 13):
                        if 32 <= byte < 127 or byte >= 128:
                            editor.insert(chr(byte))
                            if negotiator.server_echo:
                                await self._redraw(writer, current_prompt, editor)
                        continue
                    command = editor.submitted()
                    await self._write(writer, b"\r\n")
                    async with self.command_lock:
                        try:
                            reply = await console_service.execute(repo, self.node.id, command)
                        except (KeyError, NotFound):
                            await self._write(writer, b"% node no longer belongs to the lab\r\n")
                            return
                        current_prompt = reply.prompt
                    await self._write(
                        writer,
                        _text(reply.output) + _text(_prompt_text(current_prompt)),
                    )
        except (ConnectionError, asyncio.CancelledError):
            return
        except Exception:
            logger.exception("telnet console failed for node=%s", self.node.id)
            with contextlib.suppress(Exception):
                await self._write(writer, b"% internal telnet console error\r\n")
        finally:
            self.clients.discard(writer)
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()


class TelnetConsoleManager:
    """Owns the enabled node listeners and their loopback port assignment."""

    def __init__(self) -> None:
        self._listeners: dict[tuple[str, str], _TelnetListener] = {}
        self._guard = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._registered = False

    @property
    def enabled(self) -> bool:
        return bool(get_settings().NETGEO_TELNET_CONSOLE)

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._register()

    def _register(self) -> None:
        if self._registered:
            return
        from app.services.netlab import get_lab_manager

        get_lab_manager().on_close(self._lab_closed)
        self._registered = True

    def _lab_closed(self, project_id: str) -> None:
        """Schedule closure from a possibly synchronous/worker lab-invalidate call."""
        if not any(pid == project_id for pid, _ in self._listeners):
            return
        loop = self._loop
        if loop is None or not loop.is_running():
            return

        def schedule() -> None:
            loop.create_task(self.close_project(project_id))

        loop.call_soon_threadsafe(schedule)

    async def sync(self, topo: Topology) -> dict:
        """Create/update this project's listeners and return the public map."""
        if self._loop is None:
            self.attach_loop(asyncio.get_running_loop())
        else:
            self._register()
        project_id = topo.project.id
        if not self.enabled:
            await self.close_project(project_id)
            return {
                "enabled": False,
                "host": None,
                "nodes": [],
                "security": "disabled; set NETGEO_TELNET_CONSOLE=1 to enable loopback-only Telnet",
            }

        wanted = {n.id: n for n in topo.nodes if n.mode == NodeMode.sim}
        async with self._guard:
            stale = [key for key in self._listeners if key[0] == project_id and key[1] not in wanted]
            for key in stale:
                listener = self._listeners.pop(key)
                await listener.close()
            for node_id, node in wanted.items():
                if (project_id, node_id) in self._listeners:
                    self._listeners[(project_id, node_id)].node = node
                    continue
                listener = _TelnetListener(self, project_id, node)
                try:
                    await listener.start()
                except Exception:
                    await listener.close()
                    raise
                self._listeners[(project_id, node_id)] = listener
            rows = [
                listener.snapshot().as_dict()
                for (pid, _node_id), listener in self._listeners.items()
                if pid == project_id
            ]
        rows.sort(key=lambda row: (str(row["name"]).lower(), row["node_id"]))
        return {
            "enabled": True,
            "host": "127.0.0.1",
            "nodes": rows,
            "security": "loopback only; no authentication, so any local process can connect",
        }

    async def close_project(self, project_id: str) -> None:
        async with self._guard:
            listeners = [
                self._listeners.pop(key)
                for key in list(self._listeners)
                if key[0] == project_id
            ]
        for listener in listeners:
            await listener.close()

    async def close_all(self) -> None:
        async with self._guard:
            listeners = list(self._listeners.values())
            self._listeners.clear()
        for listener in listeners:
            await listener.close()


_manager = TelnetConsoleManager()


def get_telnet_console_manager() -> TelnetConsoleManager:
    return _manager

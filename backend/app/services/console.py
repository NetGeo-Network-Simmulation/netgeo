"""Shared simulated-device console path for WebSocket and Telnet clients.

Both transports must operate on the same :class:`engine.netstack.cli.CliSession`
owned by the project's live ``Lab``. Keeping the lock, command execution and
write-back in one place prevents a browser console and a local Telnet client
from mutating the same state through subtly different paths.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from fastapi.concurrency import run_in_threadpool

from app.models import Node
from app.services import cliwriteback, netlab
from app.store import MemoryRepository


@dataclass(frozen=True)
class ConsoleReply:
    output: str
    prompt: str


@dataclass(frozen=True)
class ConsoleCompletion:
    prompt: str
    replace_start: int
    replace_end: int
    insert_text: str
    items: list[str]
    help_text: str


def powered_off(node: Node) -> str | None:
    """A dead chassis answers nothing; the console says so instead of running the command (N-68)."""
    return f"NetGeo: {node.name} is powered off; its console does not respond\n" if str(node.power_state) == "off" else None


async def prompt_for(repo: MemoryRepository, node: Node) -> str | None:
    """Return the shared session prompt, or ``None`` when the node is absent."""
    topo = await repo.topology(node.project_id)
    manager = netlab.get_lab_manager()

    def work():
        lab = manager.get(topo)
        session = lab.session_for(node.id)
        return session.prompt if session is not None else None

    return await run_in_threadpool(manager.call_locked, node.project_id, work)


async def complete(
    repo: MemoryRepository,
    node_id: str,
    line: str,
    cursor: int,
    trigger: str,
) -> ConsoleCompletion:
    """Complete one edited line on the shared session without executing it."""
    stored = await repo.get_node(node_id)
    topo = await repo.topology(stored.project_id)
    manager = netlab.get_lab_manager()

    def work():
        lab = manager.get(topo)
        session = lab.session_for(node_id)
        if session is None:
            raise KeyError(node_id)
        answer = session.complete(line, cursor, trigger)
        return ConsoleCompletion(prompt=session.prompt, **answer)

    return await run_in_threadpool(manager.call_locked, stored.project_id, work)


async def execute(repo: MemoryRepository, node_id: str, command: str) -> ConsoleReply:
    """Execute one line on the node's shared session and persist its write-back."""
    stored = await repo.get_node(node_id)
    if (down := powered_off(stored)) is not None:
        return ConsoleReply(output=down, prompt=f"{stored.name}> ")
    topo = await repo.topology(stored.project_id)
    manager = netlab.get_lab_manager()

    def work():
        lab = manager.get(topo)
        session = lab.session_for(node_id)
        if session is None:
            raise KeyError(node_id)
        output = session.execute(command)
        patch = cliwriteback.node_patch(stored, lab.net.find_device(node_id), session)
        return lab, ConsoleReply(output=output, prompt=session.prompt), patch

    lab, reply, patch = await run_in_threadpool(manager.call_locked, stored.project_id, work)
    note = await cliwriteback.persist(repo, stored.project_id, lab, stored, patch)
    return replace(reply, output=reply.output + note)

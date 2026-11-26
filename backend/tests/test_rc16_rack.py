"""RC16: device-pack RU spans are authoritative and overlapping placements are rejected."""
from __future__ import annotations

import asyncio

import pytest

from app.api import auto_rack
from app.api.nodes import update_node
from app.exceptions.base import Conflict
from app.models import Node, NodeUpdate, Project, Rack
from app.store.memory import MemoryRepository


def test_patch_uses_pack_ru_span_and_rejects_overlap_with_clear_message():
    async def scenario():
        repo = MemoryRepository(state_path="", flush_interval=0)
        repo._projects["p"] = Project(id="p", name="rc16-rack")
        await repo.add_rack(Rack(id="r", project_id="p", name="Plant", ru_height=42))
        await repo.add_node(Node(
            id="asr", project_id="p", name="ASR-9006", device_type_id="routers:cisco-asr9006-core",
        ))
        await repo.add_node(Node(
            id="x7", project_id="p", name="MA5800-X7", kind="olt",
            device_type_id="olt:huawei-ma5800-x7-chassis",
        ))

        placed = await update_node(
            "asr", NodeUpdate(rack_id="r", ru_start=1, ru_span=1), repo,
        )
        assert placed.ru_span == 10

        with pytest.raises(Conflict) as caught:
            await update_node("x7", NodeUpdate(rack_id="r", ru_start=6, ru_span=1), repo)
        assert caught.value.status_code == 409
        assert str(caught.value) == "RU 6-11 conflicts with 'ASR-9006' (U1-U10) in rack 'Plant'"

    asyncio.run(scenario())


def test_auto_rack_confirm_uses_pack_span_not_request_payload():
    async def scenario():
        repo = MemoryRepository(state_path="", flush_interval=0)
        repo._projects["p"] = Project(id="p", name="rc16-rack")
        await repo.add_rack(Rack(id="r", project_id="p", name="Plant", ru_height=42))
        await repo.add_node(Node(
            id="asr", project_id="p", name="ASR-9006", device_type_id="routers:cisco-asr9006-core",
        ))

        preview = await auto_rack.preview("p", repo, None)
        placement = next(p for p in preview["placements"] if p["node_id"] == "asr")
        assert placement["ru_span"] == 10

        confirmed = await auto_rack.confirm("p", auto_rack.ConfirmRequest(
            revision=preview["revision"],
            placements=[auto_rack.PlacementIn(
                node_id="asr", rack_id="r", ru_start=placement["ru_start"], ru_span=1,
            )],
        ), repo)
        assert confirmed["applied"][0]["ru_span"] == 10

    asyncio.run(scenario())

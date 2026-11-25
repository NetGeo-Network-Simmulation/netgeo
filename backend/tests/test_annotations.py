from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.api.projects import update_annotations
from app.models import Annotation, AnnotationsUpdate
from app.store.memory import MemoryRepository


ANNOTATIONS = [
    {
        "id": "zone-a",
        "kind": "rectangle",
        "x": 24.5,
        "y": -16,
        "width": 260,
        "height": 150,
        "label": "Campus",
        "color": "accent",
        "font_size": "medium",
    },
    {
        "id": "note-a",
        "kind": "text",
        "x": 400,
        "y": 120,
        "width": 220,
        "height": 48,
        "label": "Core uplink",
        "color": "info",
        "font_size": "large",
    },
]


async def test_annotations_api_round_trip_and_old_project_default():
    repo = MemoryRepository(state_path="")
    project = await repo.create_project("Annotated")
    before = await repo.topology(project.id)
    assert before.annotations == []
    assert before.nodes == [] and before.links == []

    body = AnnotationsUpdate.model_validate({"annotations": ANNOTATIONS})
    saved = await update_annotations(project.id, body, repo)
    assert [item.model_dump(mode="json") for item in saved] == ANNOTATIONS

    after = await repo.topology(project.id)
    assert [item.model_dump(mode="json") for item in after.annotations] == ANNOTATIONS
    assert after.nodes == [] and after.links == []

    await update_annotations(project.id, AnnotationsUpdate(annotations=[]), repo)
    assert (await repo.topology(project.id)).annotations == []


@pytest.mark.parametrize(
    "annotation",
    [
        {**ANNOTATIONS[0], "color": "purple"},
        {**ANNOTATIONS[0], "kind": "hexagon"},
        {**ANNOTATIONS[0], "x": 100_001},
        {**ANNOTATIONS[0], "height": 23},
        {**ANNOTATIONS[0], "label": "x" * 161},
        {**ANNOTATIONS[0], "id": ""},
    ],
)
def test_annotation_validation_rejects_bad_boundaries(annotation):
    with pytest.raises(ValidationError):
        AnnotationsUpdate.model_validate({"annotations": [annotation]})


def test_annotation_ids_must_be_unique():
    duplicate = [ANNOTATIONS[0], {**ANNOTATIONS[1], "id": ANNOTATIONS[0]["id"]}]
    with pytest.raises(ValidationError):
        AnnotationsUpdate.model_validate({"annotations": duplicate})


async def test_annotations_survive_repository_restart(tmp_path):
    state_file = tmp_path / "state.json"
    first = MemoryRepository(state_path=state_file)
    project = await first.create_project("Restart annotations")
    await first.update_annotations(project.id, [Annotation(**item) for item in ANNOTATIONS])

    restarted = MemoryRepository(state_path=state_file)
    topology = await restarted.topology(project.id)
    assert [item.model_dump(mode="json") for item in topology.annotations] == ANNOTATIONS


async def test_legacy_project_without_annotations_loads_unchanged(tmp_path):
    state_file = tmp_path / "legacy.json"
    state_file.write_text(
        json.dumps(
            {
                "_projects": [
                    {"id": "legacy", "name": "Legacy project", "description": "before annotations"}
                ]
            }
        ),
        encoding="utf-8",
    )

    repo = MemoryRepository(state_path=Path(state_file))
    topology = await repo.topology("legacy")
    assert topology.project.name == "Legacy project"
    assert topology.annotations == []
    assert topology.nodes == [] and topology.links == []


def test_annotations_do_not_change_the_lab_fingerprint():
    from app.models import Project, Topology
    from app.services.netlab import _fingerprint

    project = Project(id="p1", name="p")
    note = Annotation(id="a1", kind="text", x=0, y=0, width=80, height=40, label="DMZ")
    plain = Topology(project=project)
    noted = Topology(project=project.model_copy(update={"annotations": [note]}), annotations=[note])
    assert _fingerprint(plain) == _fingerprint(noted)


async def test_annotations_http_round_trip_and_validation(client):
    pid = (await client.post("/api/projects", json={"name": "notes"})).json()["id"]
    note = {"id": "a1", "kind": "rectangle", "x": 10, "y": 20, "width": 200, "height": 120, "label": "DMZ", "color": "info", "font_size": "large"}
    put = await client.put(f"/api/projects/{pid}/annotations", json={"annotations": [note]})
    assert put.status_code == 200
    topo = (await client.get(f"/api/projects/{pid}/topology")).json()
    assert topo["annotations"][0]["label"] == "DMZ" and topo["nodes"] == []
    bad = {**note, "color": "#ff0000"}
    assert (await client.put(f"/api/projects/{pid}/annotations", json={"annotations": [bad]})).status_code == 422
    assert (await client.put("/api/projects/missing/annotations", json={"annotations": []})).status_code == 404

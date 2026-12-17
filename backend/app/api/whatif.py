"""Saved what-if scenarios (NG-TW-05): CRUD plus a synchronous re-run against the current twin."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool

from app.api.deps import repo, translate_not_found
from app.exceptions.base import NotFound, ValidationError
from app.models import WhatIfRun, WhatIfScenario, WhatIfScenarioCreate
from app.services import whatif
from app.store import MemoryRepository
from app.store import NotFound as StoreNotFound
from app.utils.ids import new_id

router = APIRouter(tags=["whatif"])
Repo = Annotated[MemoryRepository, Depends(repo)]


async def _scenario(r, project_id: str, scenario_id: str) -> WhatIfScenario:
    try:
        s = await r.get_whatif(scenario_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    if s.project_id != project_id:
        raise NotFound("What-if scenario not found")
    return s


@router.get("/projects/{project_id}/whatif", response_model=list[WhatIfScenario])
async def list_whatif(project_id: str, r: Repo):
    try:
        await r.get_project(project_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    return await r.list_whatif(project_id)


@router.post("/projects/{project_id}/whatif", response_model=WhatIfScenario, status_code=201)
async def create_whatif(project_id: str, body: WhatIfScenarioCreate, r: Repo):
    try:
        topo = await r.topology(project_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    scenario = WhatIfScenario(id=new_id(), project_id=project_id, **body.model_dump())
    try:
        whatif.validate(topo, scenario)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    return await r.add_whatif(scenario)


@router.delete("/projects/{project_id}/whatif/{scenario_id}")
async def delete_whatif(project_id: str, scenario_id: str, r: Repo) -> dict:
    await _scenario(r, project_id, scenario_id)
    await r.delete_whatif(scenario_id)
    return {"deleted": scenario_id}


@router.post("/projects/{project_id}/whatif/{scenario_id}/run", response_model=WhatIfRun)
async def run_whatif(project_id: str, scenario_id: str, r: Repo):
    """Two isolated settles (current twin, then with the changes); nothing is stored."""
    scenario = await _scenario(r, project_id, scenario_id)
    topo = await r.topology(project_id)
    try:
        return await run_in_threadpool(whatif.run, topo, scenario)
    except ValueError as exc:  # the twin changed since saving: a target or probe end is gone
        raise ValidationError(str(exc)) from exc

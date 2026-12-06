"""BYOI endpoints: register a locally present NOS image and acknowledge its EULA.

JWT-guarded at router include. Every row belongs to the caller; there is no way
to list or acknowledge another user's image. NetGeo never downloads an image.
"""
from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import get_current_user
from app.services.byoi import ByoiRefused, ImageRow, get_registry

router = APIRouter(prefix="/emulation/images", tags=["emulation"])
User = Annotated[dict, Depends(get_current_user)]


class RegisterImage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image_ref: str = Field(min_length=1, max_length=1024)  # container reference, or full path of a VM image file
    kind: str = Field(min_length=1, max_length=32)


class AckEula(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accepted: bool
    text: str = Field(min_length=1)  # exactly what the dialog showed; only its hash is stored
    url: str = Field(min_length=1, max_length=2048)  # the vendor's official EULA page


@router.get("")
async def list_images(user: User) -> list[ImageRow]:
    return [r.public() for r in get_registry().list(user["sub"])]


@router.post("", status_code=201)
async def register_image(body: RegisterImage, user: User) -> ImageRow:
    # lookup talks to the podman socket: keep it off the event loop
    return (await asyncio.to_thread(get_registry().register, user["sub"], body.image_ref, body.kind)).public()


@router.delete("/{row_id}", status_code=204)
async def forget_image(row_id: str, user: User) -> Response:
    """Remove an image from the list; the file itself stays where it is."""
    get_registry().forget(user["sub"], row_id)
    return Response(status_code=204)


@router.post("/{row_id}/ack")
async def ack_eula(row_id: str, body: AckEula, user: User) -> ImageRow:
    if not body.accepted:
        raise ByoiRefused("the EULA was not accepted", code="BYOI_ACK_REQUIRED", status_code=403)
    return get_registry().ack(user["sub"], row_id, body.text, body.url).public()

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel

from ..core import i18n
from ..core.settings import SettingError, SettingsStore
from .deps import err, svc

router = APIRouter()


class SettingsPatch(BaseModel):
    values: dict[str, Any]


@router.get("/settings")
async def get_settings(request: Request):
    return {"values": svc(request).settings.all(), "overrides": sorted(svc(request).settings.overrides)}


@router.get("/settings/schema")
async def get_schema():
    return {"definitions": SettingsStore.schema()}


@router.put("/settings")
async def put_settings(request: Request, body: SettingsPatch):
    s = svc(request)
    try:
        s.settings.set_many(body.values)
    except SettingError as exc:
        raise err(422, exc.code, str(exc), key=exc.key)
    return {"values": s.settings.all()}


@router.delete("/settings/{key}")
async def reset_setting(request: Request, key: str):
    s = svc(request)
    from ..core.settings import BY_KEY
    if key not in BY_KEY:
        raise err(404, "unknown_key", key)
    s.settings.reset(key)
    return {"values": s.settings.all()}


@router.get("/i18n/{lang}")
async def get_i18n(request: Request, lang: str):
    if lang not in i18n.SUPPORTED_LANGS:
        raise err(404, "unknown_lang", lang)
    return i18n.load_lang(svc(request).cfg.i18n_dir, lang)

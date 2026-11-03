"""Выход из программы и состояние окна (кнопка «Выход» в интерфейсе, `start.py --quit`)."""
from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from ..core.tasks import ACTIVE_STATES
from .deps import svc

router = APIRouter(prefix="/app")


class ExitBody(BaseModel):
    action: Literal["quit", "close_window"]


@router.get("/state")
async def app_state(request: Request):
    s = svc(request)
    win = request.app.state.window
    active = [{"id": t["id"], "title": t["title"], "state": t["state"]}
              for t in s.tasks.snapshot(recent=0) if t["state"] in ACTIVE_STATES]
    return {"window_mode": win.mode, "background": win.background, "can_close_window": win.can_close,
            "close_action": s.settings.get("app.close_action"), "active_tasks": active}


@router.post("/exit")
async def app_exit(request: Request, body: ExitBody):
    """quit — остановить программу (идущие задачи станут «прервана», их можно продолжить);
    close_window — закрыть окно, оставив программу работать в фоне."""
    s = svc(request)
    win = request.app.state.window
    if body.action == "quit":
        win.choice = "quit"
        asyncio.get_running_loop().call_later(0.4, request.app.state.request_exit)   # успеть ответить клиенту
        return {"ok": True, "action": "quit", "closed": win.can_close}
    win.choice = "background"
    win.background = True
    s.cfg.idle_exit_s = 0          # в фоне не завершаемся по простою
    return {"ok": True, "action": "close_window", "closed": win.close()}

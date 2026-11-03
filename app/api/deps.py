from __future__ import annotations

from fastapi import HTTPException, Request

from ..services import Services


def svc(request: Request) -> Services:
    return request.app.state.svc


def err(status: int, code: str, message: str = "", **extra) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message, **extra})

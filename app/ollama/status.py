"""Минимальная проверка доступности Ollama (полный клиент — в M1)."""
from __future__ import annotations

import httpx


async def probe(url: str, timeout: float = 1.5) -> dict:
    """GET /api/version → {state: connected|down, version?, error?}."""
    base = url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            r = await client.get(f"{base}/api/version")
            r.raise_for_status()
            return {"state": "connected", "version": r.json().get("version", "?"), "url": base}
    except (httpx.HTTPError, ValueError) as exc:
        return {"state": "down", "error": type(exc).__name__, "url": base}

"""ASGI-защита: токен сессии, проверка Host, заголовки безопасности."""
from __future__ import annotations

import hmac
from html import escape
from urllib.parse import parse_qs

from . import APP_NAME
from .config import COOKIE_NAME, TOKEN_HEADER

# default-src 'self' + blob:/data: для просмотрщика PDF; 'wasm-unsafe-eval' нужен pdf.js для декодеров JPEG2000/JBIG2/ICC (только WebAssembly,
# обычный eval по-прежнему запрещён)
CSP = ("default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; img-src 'self' data: blob:; media-src 'self' blob:; worker-src 'self' blob:; "
       "frame-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
PUBLIC_PATHS = frozenset({"/api/ping"})
DENIED_HTML = (
    f"<!doctype html><meta charset=utf-8><title>{escape(APP_NAME)}</title>"
    "<body style='font-family:sans-serif;max-width:40em;margin:3em auto'>"
    f"<h1>{escape(APP_NAME)}</h1><p>Доступ закрыт: откройте программу через её запуск (Start.bat).</p>"
    "<p>Access denied: open the app through its launcher (Start.bat).</p></body>"
).encode("utf-8")


class SecurityMiddleware:
    def __init__(self, app, token: str):
        self.app = app
        self.token = token

    def _valid(self, candidate: str | None) -> bool:
        return bool(candidate) and hmac.compare_digest(candidate.encode(), self.token.encode())

    @staticmethod
    def _host_ok(host: str) -> bool:
        name = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
        return name in ("127.0.0.1", "localhost", "[::1]")

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        path = scope["path"]

        async def respond(status: int, body: bytes, ctype: str, extra: list[tuple[bytes, bytes]] | None = None):
            hs = [(b"content-type", ctype.encode()), (b"content-length", str(len(body)).encode()),
                  (b"cache-control", b"no-store"), (b"content-security-policy", CSP.encode())]
            hs += extra or []
            await send({"type": "http.response.start", "status": status, "headers": hs})
            await send({"type": "http.response.body", "body": body})

        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return

        if not self._host_ok(headers.get("host", "")):
            await respond(400, b'{"code":"bad_host"}', "application/json")
            return

        # обмен одноразового токена из URL на cookie
        if path == "/":
            qs = parse_qs(scope.get("query_string", b"").decode("latin-1"))
            if self._valid((qs.get("token") or [None])[0]):
                cookie = f"{COOKIE_NAME}={self.token}; Path=/; HttpOnly; SameSite=Strict"
                await respond(302, b"", "text/plain", [(b"location", b"/"), (b"set-cookie", cookie.encode())])
                return

        cookies = _parse_cookie(headers.get("cookie", ""))
        authorized = self._valid(cookies.get(COOKIE_NAME)) or self._valid(headers.get(TOKEN_HEADER))
        if not authorized and path not in PUBLIC_PATHS:
            if path.startswith("/api/"):
                await respond(403, b'{"code":"forbidden"}', "application/json")
            else:
                await respond(403, DENIED_HTML, "text/html; charset=utf-8")
            return

        async def send_wrapped(message):
            if message["type"] == "http.response.start":
                hs = list(message.get("headers", []))
                names = {k.lower() for k, _ in hs}
                if b"content-security-policy" not in names:
                    hs.append((b"content-security-policy", CSP.encode()))
                hs.append((b"x-content-type-options", b"nosniff"))
                hs.append((b"referrer-policy", b"no-referrer"))
                if b"cache-control" not in names:
                    hs.append((b"cache-control", b"no-store" if path.startswith("/api/") else b"no-cache"))
                message = {**message, "headers": hs}
            await send(message)

        await self.app(scope, receive, send_wrapped)


def _parse_cookie(header: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in header.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out

"""Асинхронный клиент Ollama: единственное место, где приложение говорит с сервером Ollama."""
from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx


class OllamaError(Exception):
    def __init__(self, code: str, message: str = "", status: int | None = None):
        super().__init__(message or code)
        self.code = code
        self.status = status


class OllamaDown(OllamaError):
    """Сервер недоступен (не запущен, неверный адрес, сеть)."""


class ModelMissing(OllamaError):
    """Модель не найдена (404)."""


@dataclass
class ChatStats:
    prompt_eval_count: int = 0
    eval_count: int = 0
    prompt_eval_duration: int = 0     # нс
    eval_duration: int = 0            # нс
    total_duration: int = 0           # нс
    load_duration: int = 0            # нс

    @property
    def tokens_per_s(self) -> float | None:
        return self.eval_count / (self.eval_duration / 1e9) if self.eval_duration > 0 else None

    @property
    def prompt_tokens_per_s(self) -> float | None:
        return self.prompt_eval_count / (self.prompt_eval_duration / 1e9) if self.prompt_eval_duration > 0 else None

    @classmethod
    def from_response(cls, d: dict[str, Any]) -> "ChatStats":
        return cls(**{f: int(d.get(f) or 0) for f in cls.__dataclass_fields__})


@dataclass
class ChatResult:
    content: str
    stats: ChatStats = field(default_factory=ChatStats)
    thinking: str = ""
    done_reason: str | None = None
    model: str = ""


@dataclass
class EmbedResult:
    vectors: list[list[float]]
    prompt_eval_count: int = 0


TokenCallback = Callable[[str], Awaitable[None] | None]


def _error_from(r: httpx.Response, model: str | None = None) -> OllamaError:
    try:
        msg = r.json().get("error") or r.text
    except ValueError:
        msg = r.text
    if r.status_code == 404 and ("not found" in msg.lower() or model):
        return ModelMissing("model_missing", msg, r.status_code)
    return OllamaError("http_error", msg or f"HTTP {r.status_code}", r.status_code)


class OllamaClient:
    def __init__(self, base_url: str, timeout_s: float = 1800.0, connect_timeout_s: float = 3.0,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self._http = httpx.AsyncClient(
            base_url=self.base_url, trust_env=False, transport=transport,
            timeout=httpx.Timeout(timeout_s, connect=connect_timeout_s, write=60.0, pool=30.0))

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(self, method: str, path: str, *, json_body: Any = None, timeout: float | None = None,
                       model: str | None = None) -> Any:
        try:
            r = await self._http.request(method, path, json=json_body,
                                         timeout=timeout if timeout is not None else httpx.USE_CLIENT_DEFAULT)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise OllamaDown("down", f"{self.base_url}: {type(exc).__name__}") from exc
        except httpx.TimeoutException as exc:
            raise OllamaError("timeout", f"таймаут запроса {path}") from exc
        except httpx.HTTPError as exc:
            raise OllamaDown("down", f"{self.base_url}: {type(exc).__name__}: {exc}") from exc
        if r.status_code >= 400:
            raise _error_from(r, model)
        try:
            return r.json()
        except ValueError as exc:
            raise OllamaError("bad_response", f"{path}: ответ не JSON") from exc

    # --- информация ----------------------------------------------------------
    async def version(self, timeout: float = 3.0) -> str:
        return str((await self._request("GET", "/api/version", timeout=timeout)).get("version", "?"))

    async def tags(self) -> list[dict[str, Any]]:
        return (await self._request("GET", "/api/tags", timeout=30)).get("models", [])

    async def show(self, model: str) -> dict[str, Any]:
        return await self._request("POST", "/api/show", json_body={"model": model}, timeout=30, model=model)

    async def ps(self) -> list[dict[str, Any]]:
        return (await self._request("GET", "/api/ps", timeout=15)).get("models", [])

    async def unload(self, model: str) -> None:
        """Выгрузить модель из памяти (`keep_alive: 0`)."""
        await self._request("POST", "/api/generate", json_body={"model": model, "keep_alive": 0}, timeout=60,
                            model=model)

    async def preload(self, model: str, keep_alive: str | int = "5m") -> None:
        await self._request("POST", "/api/generate", json_body={"model": model, "keep_alive": keep_alive},
                            timeout=600, model=model)

    # --- генерация -------------------------------------------------------------
    async def chat(self, model: str, messages: list[dict[str, str]], *, options: dict[str, Any] | None = None,
                   think: bool | None = None, keep_alive: str | int | None = None, stream: bool = False,
                   on_token: TokenCallback | None = None) -> ChatResult:
        body: dict[str, Any] = {"model": model, "messages": messages, "stream": stream}
        if options:
            body["options"] = options
        if think is not None:
            body["think"] = think
        if keep_alive is not None:
            body["keep_alive"] = keep_alive
        if not stream:
            d = await self._request("POST", "/api/chat", json_body=body, model=model)
            msg = d.get("message") or {}
            return ChatResult((msg.get("content") or "").strip(), ChatStats.from_response(d),
                              msg.get("thinking") or "", d.get("done_reason"), d.get("model", model))
        return await self._chat_stream(body, model, on_token)

    async def _chat_stream(self, body: dict[str, Any], model: str, on_token: TokenCallback | None) -> ChatResult:
        parts: list[str] = []
        thinking: list[str] = []
        final: dict[str, Any] = {}
        try:
            async with self._http.stream("POST", "/api/chat", json=body) as r:
                if r.status_code >= 400:
                    await r.aread()
                    raise _error_from(r, model)
                async for line in r.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except ValueError as exc:
                        raise OllamaError("bad_response", "поток: строка не JSON") from exc
                    if chunk.get("error"):
                        raise OllamaError("stream_error", str(chunk["error"]))
                    msg = chunk.get("message") or {}
                    if msg.get("content"):
                        parts.append(msg["content"])
                        if on_token is not None:
                            res = on_token(msg["content"])
                            if res is not None:
                                await res
                    if msg.get("thinking"):
                        thinking.append(msg["thinking"])
                    if chunk.get("done"):
                        final = chunk
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise OllamaDown("down", f"{self.base_url}: {type(exc).__name__}") from exc
        except httpx.TimeoutException as exc:
            raise OllamaError("timeout", "таймаут ответа модели") from exc
        except httpx.HTTPError as exc:
            raise OllamaError("connection_lost", f"{type(exc).__name__}: {exc}") from exc
        return ChatResult("".join(parts).strip(), ChatStats.from_response(final), "".join(thinking),
                          final.get("done_reason"), final.get("model", model))

    async def embed(self, model: str, inputs: list[str], *, keep_alive: str | int | None = None,
                    truncate: bool | None = None) -> EmbedResult:
        """`POST /api/embed` с `input` списком (формат проверяется V24 из verify_env)."""
        body: dict[str, Any] = {"model": model, "input": inputs}
        if keep_alive is not None:
            body["keep_alive"] = keep_alive
        if truncate is not None:
            body["truncate"] = truncate
        d = await self._request("POST", "/api/embed", json_body=body, timeout=max(self.timeout_s, 60), model=model)
        vectors = d.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(inputs):
            raise OllamaError("bad_response", "/api/embed: неожиданный формат ответа")
        return EmbedResult(vectors, int(d.get("prompt_eval_count") or 0))

#!/usr/bin/env python3
"""Поддельный сервер Ollama для разработки без GPU и моделей.

Только стандартная библиотека. Эндпоинты: /api/version, /api/tags, /api/show, /api/ps,
/api/chat (потоком и без), /api/embed, /api/generate (выгрузка модели), /__control (настройка).

  python tools/fake_ollama.py --port 0          # первая строка stdout: {"port": N}

Настройка поведения при запуске (флаги) и на ходу (POST /__control с JSON):
  tokens_per_s     скорость «генерации» (токенов/с), 0 = мгновенно
  latency_s        задержка перед ответом
  error_rate       доля запросов /api/chat с HTTP 500 (0..1)
  truncate         имитировать молчаливое усечение промпта по num_ctx (как Ollama 0.40.11: prompt_eval_count падает до ≈ num_ctx/2)
  always_none      всегда отвечать «НЕТ»
  chars_per_token  оценка числа токенов (по умолчанию 3.2)
  seed             зерно случайности для error_rate
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

VERSION = "0.0.0-fake"

MODELS: dict[str, dict[str, Any]] = {
    "qwen3:8b": {"size": 5_200_000_000, "family": "qwen3", "params": "8.2B", "quant": "Q4_K_M", "arch": "qwen3",
                 "layers": 36, "heads": 32, "heads_kv": 8, "emb": 4096, "ctx": 40960,
                 "caps": ["completion", "tools", "thinking"]},
    "gemma3:12b": {"size": 8_100_000_000, "family": "gemma3", "params": "12.2B", "quant": "Q4_K_M", "arch": "gemma3",
                   "layers": 48, "heads": 16, "heads_kv": 8, "emb": 3840, "ctx": 131072,
                   "caps": ["completion", "vision"]},
    "nomic-embed-text:latest": {"size": 274_000_000, "family": "nomic-bert", "params": "137M", "quant": "F16",
                                "arch": "nomic-bert", "layers": 12, "heads": 12, "heads_kv": 12, "emb": 768,
                                "ctx": 2048, "caps": ["embedding"]},
    "bge-m3:latest": {"size": 1_200_000_000, "family": "bert", "params": "567M", "quant": "F16", "arch": "bert",
                      "layers": 24, "heads": 16, "heads_kv": 16, "emb": 1024, "ctx": 8192, "caps": ["embedding"]},
}
EMBED_DIM = 256

STATE_LOCK = threading.Lock()
CONFIG: dict[str, Any] = {"tokens_per_s": 0.0, "latency_s": 0.0, "error_rate": 0.0, "truncate": False,
                          "always_none": False, "chars_per_token": 3.2, "seed": None}
LOADED: dict[str, dict[str, Any]] = {}   # имя -> {expires, size_vram, ctx}
RNG = random.Random()


def tokens_of(text: str) -> int:
    return max(1, int(math.ceil(len(text) / float(CONFIG["chars_per_token"]))))


# --- «Мозг» модели: достаточно умный, чтобы тесты скана/RAG были осмысленны ----------------
WORD_RE = re.compile(r"[\w\-]{4,}", re.UNICODE)
STOP = {"какие", "какой", "какая", "что", "где", "когда", "как", "для", "при", "или", "этот", "which", "what",
        "where", "when", "does", "with", "from", "that", "this", "have", "about"}


def keywords(question: str) -> list[str]:
    out = []
    for w in WORD_RE.findall(question.lower()):
        if w not in STOP:
            out.append(w[:6] if len(w) > 6 else w)   # грубый «стемминг» по префиксу
    return out


def brain_window(user: str) -> str:
    """Ответ по окну: цитирует строки, где встречаются слова вопроса, иначе «НЕТ»."""
    m = re.search(r"Вопрос:\s*(.*?)\n\n", user, re.S) or re.search(r"Question:\s*(.*?)\n\n", user, re.S)
    question = m.group(1) if m else ""
    body = user.split(":\n", 1)[1] if ":\n" in user else user
    kws = keywords(question)
    hits = []
    for line in body.splitlines():
        low = line.lower()
        if len(line.strip()) >= 12 and kws and any(k in low for k in kws):
            hits.append(line.strip())
        if len(hits) >= 3:
            break
    if not hits or CONFIG["always_none"]:
        return "НЕТ"
    return "Найдено:\n" + "\n".join(f"- «{h[:300]}»" for h in hits)


def brain_final(user: str) -> str:
    m = re.search(r"Найденные выдержки:\n(.*?)\n\n(?:Составь|Сведи)", user, re.S)
    extracts = m.group(1) if m else user
    refs = re.findall(r"\[[^\[\]]+\]", extracts)
    quotes = re.findall(r"«([^»]{8,})»", extracts)
    parts = [f"Итог (заглушка): найдено выдержек: {len(refs)}."]
    for q in quotes[:5]:
        parts.append(f"- «{q}»")
    if refs:
        parts.append("Источники: " + ", ".join(dict.fromkeys(refs[:5])))
    return "\n".join(parts)


def brain_rag(user: str) -> str:
    chunks = re.findall(r"\[[^\[\]]+, стр[^\]]*\]", user)
    return "Ответ (заглушка) по фрагментам. Источники: " + ", ".join(dict.fromkeys(chunks[:5])) if chunks else \
        "В приведённых фрагментах ответа нет."


def respond(messages: list[dict[str, str]]) -> str:
    system = next((m["content"] for m in messages if m["role"] == "system"), "")
    user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
    if "Найденные выдержки" in user or "Выдержки из документа" in user:
        return brain_final(user)
    if "Фрагменты:" in user and "Фрагмент документа" not in user:
        return brain_rag(user)
    if "Фрагмент документа" in user or "ищешь информацию" in system:
        return brain_window(user)
    return "Ответ заглушки: " + user[:80]


def embed_text(text: str) -> list[float]:
    """Детерминированный «эмбеддинг»: хеширование символьных триграмм слов в вектор фиксированной длины."""
    vec = [0.0] * EMBED_DIM
    for word in re.findall(r"\w+", text.lower()):
        w = f"^{word}$"
        for i in range(max(1, len(w) - 2)):
            h = int(hashlib.md5(w[i:i + 3].encode("utf-8")).hexdigest()[:8], 16)
            vec[h % EMBED_DIM] += 1.0 if (h >> 8) & 1 else -1.0
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def model_info(name: str) -> dict[str, Any] | None:
    spec = MODELS.get(name) or MODELS.get(name + ":latest")
    return spec


def show_payload(name: str, spec: dict[str, Any]) -> dict[str, Any]:
    a = spec["arch"]
    return {
        "modelfile": f"# fake modelfile for {name}", "parameters": "", "template": "",
        "details": {"parent_model": "", "format": "gguf", "family": spec["family"], "families": [spec["family"]],
                    "parameter_size": spec["params"], "quantization_level": spec["quant"]},
        "model_info": {"general.architecture": a, "general.parameter_count": 8_000_000_000,
                       f"{a}.block_count": spec["layers"], f"{a}.attention.head_count": spec["heads"],
                       f"{a}.attention.head_count_kv": spec["heads_kv"], f"{a}.embedding_length": spec["emb"],
                       f"{a}.context_length": spec["ctx"]},
        "capabilities": spec["caps"],
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:  # тишина в консоли
        pass

    # --- утилиты ---
    def _body(self) -> dict[str, Any]:
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            return {}

    def _json(self, obj: Any, status: int = 200) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # --- маршруты ---
    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if path == "/api/version":
            self._json({"version": VERSION})
        elif path == "/api/tags":
            self._json({"models": [
                {"name": n, "model": n, "modified_at": "2025-01-01T00:00:00Z", "size": s["size"],
                 "digest": hashlib.sha1(n.encode()).hexdigest(),
                 "details": show_payload(n, s)["details"]} for n, s in MODELS.items()]})
        elif path == "/api/ps":
            now = time.time()
            with STATE_LOCK:
                for k in [k for k, v in LOADED.items() if v["expires"] < now]:
                    del LOADED[k]
                items = [{"name": n, "model": n, "size": v["size"], "size_vram": v["size_vram"],
                          "expires_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(v["expires"])),
                          "context_length": v["ctx"]} for n, v in LOADED.items()]
            self._json({"models": items})
        elif path == "/__control":
            self._json({"config": CONFIG, "loaded": list(LOADED)})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        body = self._body()
        if path == "/__control":
            if body.get("reset"):          # вернуть начальное состояние: настройки по умолчанию, ничего не загружено
                CONFIG.update(tokens_per_s=0.0, latency_s=0.0, error_rate=0.0, truncate=False, always_none=False)
                with STATE_LOCK:
                    LOADED.clear()
            CONFIG.update({k: v for k, v in body.items() if k in CONFIG})
            if "seed" in body:
                RNG.seed(body["seed"])
            self._json({"config": CONFIG})
        elif path == "/api/show":
            name = body.get("model") or body.get("name") or ""
            spec = model_info(name)
            if spec is None:
                self._json({"error": f"model '{name}' not found"}, 404)
            else:
                self._json(show_payload(name, spec))
        elif path == "/api/chat":
            self._chat(body)
        elif path == "/api/generate":
            self._generate(body)
        elif path in ("/api/embed", "/api/embeddings"):
            self._embed(body)
        else:
            self._json({"error": "not found"}, 404)

    # --- загрузка/выгрузка моделей ---
    def _touch_model(self, name: str, keep_alive: Any, ctx: int) -> bool:
        spec = model_info(name)
        if spec is None:
            return False
        with STATE_LOCK:
            if keep_alive in (0, "0", "0s"):
                LOADED.pop(name, None)
            else:
                ttl = 300.0
                if isinstance(keep_alive, (int, float)) and keep_alive > 0:
                    ttl = float(keep_alive)
                elif isinstance(keep_alive, str) and keep_alive.endswith("m") and keep_alive[:-1].isdigit():
                    ttl = float(keep_alive[:-1]) * 60
                LOADED[name] = {"expires": time.time() + ttl, "size": spec["size"],
                                "size_vram": spec["size"], "ctx": ctx}
        return True

    def _generate(self, body: dict[str, Any]) -> None:
        name = body.get("model", "")
        if not self._touch_model(name, body.get("keep_alive"), 8192):
            self._json({"error": f"model '{name}' not found"}, 404)
            return
        done_reason = "unload" if body.get("keep_alive") in (0, "0") else "stop"
        self._json({"model": name, "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "response": "", "done": True, "done_reason": done_reason})

    # --- chat ---
    def _chat(self, body: dict[str, Any]) -> None:
        name = body.get("model", "")
        messages = body.get("messages") or []
        options = body.get("options") or {}
        if model_info(name) is None:
            self._json({"error": f"model '{name}' not found, try pulling it first"}, 404)
            return
        num_ctx = int(options.get("num_ctx") or 4096)
        if not messages:   # запрос на загрузку/выгрузку
            self._touch_model(name, body.get("keep_alive"), num_ctx)
            self._json({"model": name, "message": {"role": "assistant", "content": ""}, "done": True,
                        "done_reason": "unload" if body.get("keep_alive") in (0, "0") else "load"})
            return
        if CONFIG["latency_s"]:
            time.sleep(float(CONFIG["latency_s"]))
        if CONFIG["error_rate"] and RNG.random() < float(CONFIG["error_rate"]):
            self._json({"error": "fake_ollama: simulated server error"}, 500)
            return
        self._touch_model(name, body.get("keep_alive"), num_ctx)

        prompt_text = "\n".join(m.get("content", "") for m in messages)
        prompt_tokens = tokens_of(prompt_text)
        if CONFIG["truncate"] and prompt_tokens > num_ctx:
            prompt_tokens = num_ctx // 2 + 2  # Ollama молча обрезает промпт; на 0.40.11 (данные ПК) prompt_eval_count ≈ половина num_ctx
        text = respond(messages)
        limit = int(options.get("num_predict") or 0)
        out_tokens = tokens_of(text)
        if limit > 0 and out_tokens > limit:
            text = text[: int(limit * float(CONFIG["chars_per_token"]))]
            out_tokens = limit
        tps = float(CONFIG["tokens_per_s"])
        eval_ns = int(out_tokens / tps * 1e9) if tps > 0 else 1_000_000
        prompt_ns = int(prompt_tokens / (tps * 8) * 1e9) if tps > 0 else 1_000_000
        stats = {"total_duration": eval_ns + prompt_ns + 5_000_000, "load_duration": 5_000_000,
                 "prompt_eval_count": prompt_tokens, "prompt_eval_duration": prompt_ns,
                 "eval_count": out_tokens, "eval_duration": eval_ns}
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        done_reason = "length" if limit > 0 and tokens_of(respond(messages)) > limit else "stop"
        if body.get("stream", True):
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            pieces = [text[i:i + 12] for i in range(0, len(text), 12)] or [""]
            per = (eval_ns / 1e9) / len(pieces) if tps > 0 else 0
            try:
                for piece in pieces:
                    if per:
                        time.sleep(min(per, 0.5))
                    self._chunk({"model": name, "created_at": stamp, "message": {"role": "assistant", "content": piece},
                                 "done": False})
                self._chunk({"model": name, "created_at": stamp, "message": {"role": "assistant", "content": ""},
                             "done": True, "done_reason": done_reason, **stats})
                self.wfile.write(b"0\r\n\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            if tps > 0:
                time.sleep(min(eval_ns / 1e9, 2.0))
            self._json({"model": name, "created_at": stamp, "message": {"role": "assistant", "content": text},
                        "done": True, "done_reason": done_reason, **stats})

    def _chunk(self, obj: dict[str, Any]) -> None:
        data = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
        self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
        self.wfile.flush()

    # --- embed ---
    def _embed(self, body: dict[str, Any]) -> None:
        name = body.get("model", "")
        spec = model_info(name)
        if spec is None:
            self._json({"error": f"model '{name}' not found"}, 404)
            return
        inp = body.get("input", body.get("prompt", ""))
        texts = [inp] if isinstance(inp, str) else list(inp)
        limit = min(int(spec["ctx"]), 8192)
        if any(tokens_of(t) > limit for t in texts) and body.get("truncate", True) is False:
            self._json({"error": "the input length exceeds the context length"}, 400)
            return
        self._touch_model(name, body.get("keep_alive"), limit)
        self._json({"model": name, "embeddings": [embed_text(t) for t in texts], "total_duration": 1_000_000,
                    "load_duration": 500_000, "prompt_eval_count": sum(tokens_of(t) for t in texts)})


def main() -> int:
    ap = argparse.ArgumentParser(description="Поддельный Ollama")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=11434)
    ap.add_argument("--tokens-per-s", type=float, default=0.0)
    ap.add_argument("--latency", type=float, default=0.0)
    ap.add_argument("--error-rate", type=float, default=0.0)
    ap.add_argument("--truncate", action="store_true")
    ap.add_argument("--always-none", action="store_true")
    ap.add_argument("--seed", type=int, default=None)
    a = ap.parse_args()
    CONFIG.update(tokens_per_s=a.tokens_per_s, latency_s=a.latency, error_rate=a.error_rate,
                  truncate=a.truncate, always_none=a.always_none, seed=a.seed)
    if a.seed is not None:
        RNG.seed(a.seed)
    if a.host != "127.0.0.1":
        print("fake_ollama слушает только 127.0.0.1", file=sys.stderr)
        return 2
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    srv.daemon_threads = True
    print(json.dumps({"port": srv.server_address[1]}), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

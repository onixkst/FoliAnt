#!/usr/bin/env python3
"""Проверка окружения на ПК: запустите и пришлите файл отчёта (data/verify_report.txt и .json).

  python tools/verify_env.py
  python tools/verify_env.py --docling-python D:\\docling-env\\Scripts\\python.exe --artifacts D:\\docling-models
  python tools/verify_env.py --ollama-url http://127.0.0.1:11434 --skip-server

Только стандартная библиотека (программа подгружается, если доступна). Ничего не устанавливает, документы
не читает, конвертацию не запускает. Каждый пункт имеет код V-xx.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import APP_NAME, APP_SLUG  # noqa: E402
from app.config import TOKEN_HEADER  # noqa: E402

OK, WARN, FAIL, SKIP = "OK", "WARN", "FAIL", "SKIP"
RESULTS: list[dict[str, Any]] = []
if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def record(code: str, title: str, status: str, detail: str = "") -> None:
    RESULTS.append({"code": code, "title": title, "status": status, "detail": detail})


def check(code: str, title: str):
    """Декоратор: функция возвращает (status, detail); исключение = FAIL с текстом ошибки."""
    def wrap(fn: Callable[..., tuple[str, str]]):
        def run(*a, **kw):
            try:
                status, detail = fn(*a, **kw)
            except Exception as exc:  # noqa: BLE001
                status, detail = FAIL, f"исключение: {type(exc).__name__}: {exc}"
            record(code, title, status, detail)
        return run
    return wrap


def http(url: str, body: dict | None = None, timeout: float = 15, headers: dict | None = None) -> Any:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data, {"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        return json.loads(raw.decode("utf-8")) if raw else None


# --------------------------------------------------------------------------------------
@check("V01", "Python")
def c_python():
    v = sys.version_info
    detail = f"{platform.python_version()} {platform.architecture()[0]} ({sys.executable})"
    if v < (3, 11):
        return FAIL, detail + " — нужен 3.11+"
    return (OK if v < (3, 14) else WARN), detail


@check("V02", "ОС и кодировки (UTF-8)")
def c_encoding():
    import locale
    detail = (f"{platform.platform()}; utf8_mode={sys.flags.utf8_mode}; fs={sys.getfilesystemencoding()}; "
              f"locale={locale.getpreferredencoding(False)}; stdout={getattr(sys.stdout, 'encoding', None)}")
    return OK if sys.getfilesystemencoding().lower().replace("-", "") == "utf8" else WARN, detail


@check("V03", "SQLite: версия, FTS5, WAL")
def c_sqlite():
    con = sqlite3.connect(":memory:")
    try:
        con.execute("CREATE VIRTUAL TABLE t USING fts5(x, tokenize='unicode61 remove_diacritics 2')")
        con.execute("INSERT INTO t VALUES ('Регистр REG_0x1F задаёт режим')")
        hit = con.execute("SELECT count(*) FROM t WHERE t MATCH 'регистр'").fetchone()[0]
    except sqlite3.Error as exc:
        return FAIL, f"sqlite {sqlite3.sqlite_version}: FTS5 недоступен ({exc}) — ключевой поиск работать не будет"
    d = Path(tempfile.mkdtemp())
    wal = sqlite3.connect(d / "x.db").execute("PRAGMA journal_mode=WAL").fetchone()[0]
    return (OK if hit == 1 and wal == "wal" else WARN), f"sqlite {sqlite3.sqlite_version}; FTS5 ok (кириллица ищется: {hit}); journal={wal}"


@check("V04", "Библиотеки программы")
def c_modules():
    import importlib
    import importlib.metadata as md
    need = {"fastapi": "fastapi", "uvicorn": "uvicorn", "httpx": "httpx", "numpy": "numpy", "psutil": "psutil",
            "pypdfium2": "pypdfium2", "openpyxl": "openpyxl", "snowballstemmer": "snowballstemmer",
            "rapidfuzz": "rapidfuzz"}
    miss, have = [], []
    for mod, dist in need.items():
        try:
            importlib.import_module(mod)
            have.append(f"{dist} {md.version(dist)}")
        except Exception as exc:  # noqa: BLE001
            miss.append(f"{mod} ({type(exc).__name__})")
    hint = " → выполните Setup.bat (или python -m pip install -r requirements.txt)" if miss else ""
    return (FAIL if miss else OK), ("не хватает: " + ", ".join(miss) + hint + "; " if miss else "") + ", ".join(have)


@check("V05", "pywebview и WebView2")
def c_webview():
    wv2 = None
    try:
        from app import platform_win
        wv2 = platform_win.webview2_version()
    except Exception:  # noqa: BLE001
        pass
    try:
        import importlib.metadata as md

        import webview  # noqa: F401
        ver = md.version("pywebview")
    except Exception as exc:  # noqa: BLE001
        return WARN, (f"pywebview не импортируется ({type(exc).__name__}: {exc}); WebView2={wv2}. Запасной режим: Edge/Chrome --app "
                      "(без перетаскивания файлов). Установка: Setup.bat или python -m pip install -r requirements.txt")
    new = hasattr(webview, "FileDialog")
    detail = f"pywebview {ver}; WebView2={wv2}; API диалогов: {'FileDialog' if new else 'OPEN_DIALOG'}"
    return (OK if (wv2 or sys.platform != "win32") else WARN), detail


@check("V06", "Edge / Chrome для режима --app")
def c_browsers():
    from app import platform_win
    found = platform_win.find_browsers()
    return (OK if found else WARN), (", ".join(f"{b['name']}: {b['path']}" for b in found) or "не найдены (останется браузер по умолчанию)")


@check("V07", "Видеокарта (nvidia-smi)")
def c_gpu():
    exe = shutil.which("nvidia-smi")
    if not exe:
        return WARN, "nvidia-smi не найден: оценка VRAM потребует ручного ввода объёма"
    r = subprocess.run([exe, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
                       capture_output=True, text=True, timeout=20)
    dump("nvidia_smi.csv", r.stdout or r.stderr)
    if r.returncode:
        return WARN, f"код {r.returncode}: {(r.stderr or r.stdout).strip()[:200]}"
    return OK, "; ".join(line.strip() for line in r.stdout.strip().splitlines())


@check("V25", "Переменные OLLAMA_* в окружении (влияют на память и скорость)")
def c_ollama_env():
    from app import platform_win
    env = platform_win.read_env_vars("OLLAMA_")
    if not env:
        return OK, "не заданы — действуют значения Ollama по умолчанию"
    return OK, "; ".join(f"{k}={v['value']} ({v['source']})" for k, v in sorted(env.items()))


@check("V08", "Порт на 127.0.0.1")
def c_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return OK, f"свободный порт {s.getsockname()[1]}"


@check("V09", "Пути с кириллицей и пробелами, UTF-8 в дочерних процессах")
def c_cyrillic():
    base = Path(tempfile.mkdtemp(prefix="Тест "))
    sub = base / "папка с пробелом" / "вложенная"
    sub.mkdir(parents=True)
    f = sub / "файл — тест.md"
    f.write_text("[Стр. 1]\nПривет, мир! Ёё\n", encoding="utf-8")
    code = ("import sys;from pathlib import Path;p=Path(sys.argv[1]);t=p.read_text(encoding='utf-8');"
            "print(t.strip().splitlines()[1]);print('кириллица в stdout')")
    kw: dict = {}
    try:
        from app import platform_win
        kw = platform_win.hidden_popen_kwargs()
        env = platform_win.utf8_env()
    except Exception:  # noqa: BLE001
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([sys.executable, "-c", code, str(f)], capture_output=True, env=env, timeout=30, **kw)
    out = r.stdout.decode("utf-8", "replace")
    shutil.rmtree(base, ignore_errors=True)
    ok = r.returncode == 0 and "Привет, мир! Ёё" in out and "кириллица в stdout" in out
    return (OK if ok else FAIL), f"путь {f}; stdout={out.strip()!r}; stderr={r.stderr.decode('utf-8', 'replace')[:120]!r}"


@check("V10", "Завершение дерева процессов (taskkill /T /F)")
def c_killtree():
    from app import platform_win
    child_code = "import subprocess,sys,time;subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)']);print('ready',flush=True);time.sleep(120)"
    p = subprocess.Popen([sys.executable, "-c", child_code], stdout=subprocess.PIPE, text=True, **platform_win.hidden_popen_kwargs())
    p.stdout.readline()
    time.sleep(0.8)
    try:
        import psutil
        kids = psutil.Process(p.pid).children(recursive=True)
    except Exception:  # noqa: BLE001
        psutil, kids = None, []
    t0 = time.time()
    done = platform_win.kill_process_tree(p.pid)
    try:
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        return FAIL, "родитель не завершился"
    time.sleep(0.5)
    alive = [k.pid for k in kids if psutil and k.is_running() and k.status() != psutil.STATUS_ZOMBIE]
    detail = f"kill_process_tree={done}, потомков было {len(kids)}, живых после: {alive}, за {time.time() - t0:.2f} с"
    return (OK if done and not alive and (kids or psutil is None) else FAIL), detail


@check("V11", "Свободное место на диске")
def c_disk():
    free = shutil.disk_usage(ROOT).free / 1024 ** 3
    return (OK if free > 5 else WARN), f"{free:.1f} ГБ свободно на диске проекта"


@check("V12", f"Сервер {APP_NAME}: старт, API, MIME, SSE (демо-режим)")
def c_server():
    tmp = Path(tempfile.mkdtemp(prefix=f"{APP_SLUG}-verify-"))
    proc = subprocess.Popen([sys.executable, str(ROOT / "start.py"), "--demo", "--no-window", "--data-dir", str(tmp / "данные"),
                             "--idle-exit", "4"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        url = proc.stdout.readline().strip()
        if not url.startswith("http://127.0.0.1:"):
            return FAIL, f"нет адреса на stdout; stderr={proc.stderr.read()[:300]!r}"
        base, token = url.split("/?token=")
        h = {TOKEN_HEADER: token}
        info = http(f"{base}/api/system/info", headers=h)
        req = urllib.request.Request(f"{base}/js/main.js", headers=h)
        with urllib.request.urlopen(req, timeout=10) as r:
            mime = r.headers.get_content_type()
        req = urllib.request.Request(f"{base}/api/events", headers=h)
        with urllib.request.urlopen(req, timeout=10) as r:
            first = r.readline().decode("utf-8").strip()
        st = http(f"{base}/api/ollama/status", headers=h)
        bad = [x for x, c in (("MIME js", "javascript" in mime), ("SSE", first == "event: snapshot"),
                              ("demo-Ollama", st.get("state") == "connected")) if not c]
        detail = f"v{info['version']}; js MIME={mime}; SSE first={first!r}; fts5={info['fts5']}"
        return (FAIL if bad else OK), detail + (f"; ПРОБЛЕМА: {bad}" if bad else "")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


@check("V13", "Офлайн-аудит: сервер слушает только 127.0.0.1 и никуда не подключается (демо-режим)")
def c_offline_audit():
    """Запускает программу, выполняет типичные запросы и смотрит через psutil сокеты процесса и его потомков."""
    import ipaddress

    import psutil
    tmp = Path(tempfile.mkdtemp(prefix=f"{APP_SLUG}-audit-"))
    proc = subprocess.Popen([sys.executable, str(ROOT / "start.py"), "--demo", "--no-window", "--data-dir", str(tmp / "данные"),
                             "--idle-exit", "6"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        url = proc.stdout.readline().strip()
        if not url.startswith("http://127.0.0.1:"):
            return FAIL, f"нет адреса на stdout; stderr={proc.stderr.read()[:300]!r}"
        base, token = url.split("/?token=")
        h = {TOKEN_HEADER: token}
        for path in ("/api/system/info", "/api/ollama/status", "/api/models", "/api/docling/status", "/api/search/options", "/api/diagnostics/report",
                     "/api/system/licenses", "/api/profiles/suggest", "/api/system/memory"):
            try:
                http(f"{base}{path}", headers=h, timeout=30)
            except Exception:  # noqa: BLE001 — важны сокеты, а не успех каждого запроса
                pass
        time.sleep(0.5)
        ps = psutil.Process(proc.pid)
        procs = [ps] + ps.children(recursive=True)
        outbound, listening = [], []
        for p in procs:
            try:
                conns = p.net_connections(kind="inet")
            except (psutil.Error, AttributeError):
                conns = []
            for c in conns:
                if c.status == psutil.CONN_LISTEN:
                    listening.append(f"{c.laddr.ip}:{c.laddr.port}")
                elif c.raddr and not ipaddress.ip_address(c.raddr.ip).is_loopback:
                    outbound.append(f"{p.name()}→{c.raddr.ip}:{c.raddr.port}")
        bad = [a for a in listening if not a.startswith(("127.", "::1"))]
        detail = f"слушает: {sorted(set(listening)) or '—'}; исходящих соединений: {len(outbound)}"
        if bad:
            return FAIL, detail + f"; ПРОБЛЕМА: слушает не только loopback: {bad}"
        if outbound:
            return FAIL, detail + f"; ПРОБЛЕМА: {sorted(set(outbound))[:5]}"
        return OK, detail
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


# ------------------------------------- Ollama ----------------------------------------
SAMPLES_DIR: Path | None = None     # куда сохранять «сырые» ответы Ollama/nvidia-smi (--dump-samples)


def dump(name: str, data: Any) -> None:
    """Сохранить образец ответа (для тестов и сверки формата): без содержимого документов, векторы обрезаются."""
    if SAMPLES_DIR is None:
        return
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2)
    (SAMPLES_DIR / safe).write_text(text, encoding="utf-8")


def check_ollama(url: str) -> None:
    url = url.rstrip("/")
    try:
        v = http(f"{url}/api/version", timeout=5)
    except Exception as exc:  # noqa: BLE001
        record("V20", "Ollama: /api/version", FAIL, f"{url}: {type(exc).__name__}: {exc}. Запущена ли Ollama?")
        for code in ("V21", "V22", "V23", "V24"):
            record(code, "Ollama (пропущено)", SKIP, "Ollama недоступна")
        return
    dump("ollama_version.json", v)
    record("V20", "Ollama: /api/version", OK, f"{url}: {v.get('version')}")
    cli = shutil.which("ollama")
    if cli:
        r = subprocess.run([cli, "--version"], capture_output=True, text=True, timeout=15)
        record("V20b", "ollama --version (CLI)", OK, (r.stdout + r.stderr).strip()[:150])
    raw_tags = http(f"{url}/api/tags")
    dump("ollama_tags.json", raw_tags)
    tags = raw_tags.get("models", [])
    record("V21", "Ollama: /api/tags", OK if tags else WARN,
           f"{len(tags)} моделей: " + ", ".join(m["name"] for m in tags[:12]) if tags else "моделей нет")
    llm = emb = None
    caps_by_model: dict[str, Any] = {}
    for m in tags[:30]:
        try:
            show = http(f"{url}/api/show", {"model": m["name"]}, timeout=30)
        except Exception as exc:  # noqa: BLE001
            record("V22", f"Ollama: /api/show {m['name']}", FAIL, str(exc))
            continue
        dump(f"ollama_show_{m['name']}.json", show)
        caps = show.get("capabilities")
        caps_by_model[m["name"]] = caps
        info = show.get("model_info") or {}
        arch = info.get("general.architecture")
        if caps and "embedding" in caps and emb is None:
            emb = m["name"]
        elif llm is None and (not caps or "completion" in caps):
            llm = (m["name"], arch, {k: v for k, v in info.items() if any(s in k for s in ("block_count", "head_count", "embedding_length", "context_length", "key_length"))})
    no_caps = [k for k, v in caps_by_model.items() if v is None]
    record("V22", "Ollama: /api/show — поля capabilities и model_info", OK if not no_caps and caps_by_model else WARN,
           f"capabilities у {len(caps_by_model) - len(no_caps)} из {len(caps_by_model)}; "
           + (f"без capabilities: {no_caps[:5]} (будет эвристика по имени); " if no_caps else "")
           + (f"образец {llm[0]} arch={llm[1]} keys={llm[2]}" if llm else "LLM не найдена"))
    raw_ps = http(f"{url}/api/ps")
    dump("ollama_ps.json", raw_ps)
    ps = raw_ps.get("models", [])
    if ps:
        fields = sorted(ps[0])
        miss = [f for f in ("size", "size_vram", "expires_at") if f not in ps[0]]
        record("V23", "Ollama: /api/ps — size, size_vram, expires_at", FAIL if miss else OK,
               f"поля: {fields}; " + ", ".join(f"{m['name']}: {m.get('size_vram')}/{m.get('size')}" for m in ps))
    else:
        record("V23", "Ollama: /api/ps — size, size_vram, expires_at", SKIP,
               "в памяти нет моделей: выполните `ollama run <модель> \"hi\"` и повторите проверку (нужно для сверки поля size_vram)")
    if emb:
        try:
            r = http(f"{url}/api/embed", {"model": emb, "input": ["первый текст", "second text"]}, timeout=120)
            embs = r.get("embeddings")
            dump("ollama_embed.json", {**r, "embeddings": [e[:8] for e in (embs or [])]})
            ok = isinstance(embs, list) and len(embs) == 2 and isinstance(embs[0], list)
            record("V24", f"Ollama: /api/embed (input списком), модель {emb}", OK if ok else FAIL,
                   f"векторов: {len(embs) if embs else 0}, размерность: {len(embs[0]) if ok else '?'}; ключи ответа: {sorted(r)}")
        except Exception as exc:  # noqa: BLE001
            record("V24", f"Ollama: /api/embed, модель {emb}", FAIL, f"{type(exc).__name__}: {exc}")
    else:
        record("V24", "Ollama: /api/embed", SKIP, "эмбеддинг-модель не найдена: `ollama pull nomic-embed-text` и повторите")


def check_ollama_scan(url: str, model: str | None) -> None:
    """V40–V42: то, на что опирается полный скан и чего нельзя узнать без настоящей модели. Нужна загруженная LLM."""
    url = url.rstrip("/")
    try:
        if not model:
            tags = http(f"{url}/api/tags", timeout=10).get("models", [])
            for m in tags:
                caps = http(f"{url}/api/show", {"model": m["name"]}, timeout=30).get("capabilities")
                if not caps or "completion" in caps:
                    model = m["name"]
                    break
        if not model:
            raise RuntimeError("LLM не найдена (`ollama pull qwen3:8b`)")
    except Exception as exc:  # noqa: BLE001
        for code in ("V40", "V41", "V42"):
            record(code, "Ollama: проверки полного скана (пропущено)", SKIP, f"{type(exc).__name__}: {exc}")
        return

    def chat(text: str, ctx: int, predict: int = 8, think: bool | None = False, system: str = "Отвечай коротко."):
        body: dict[str, Any] = {"model": model, "stream": False, "options": {"num_ctx": ctx, "temperature": 0.0, "num_predict": predict},
                                "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}]}
        if think is not None:
            body["think"] = think
        return http(f"{url}/api/chat", body, timeout=900)

    ru = ("Узел связи предназначен для обмена данными между модулями измерения и контроллером. "
          "Питание осуществляется от источника напряжением 5 В; потребляемый ток не превышает 120 мА. ")
    cpt_measured = None
    try:
        text = ru * 12
        r = chat(f"Фрагмент:\n{text}\nСкажи: ок", 8192, 4)
        dump("ollama_chat_prompt_eval.json", {k: v for k, v in r.items() if k != "message"})
        n = int(r.get("prompt_eval_count") or 0)
        chars = len(text) + len("Отвечай коротко.") + len("Фрагмент:\nСкажи: ок")
        cpt_measured = chars / n if n > 0 else None
        record("V40", f"Ollama ({model}): prompt_eval_count и символов на токен для русского текста",
               OK if n > 0 else FAIL, f"{chars} симв. = {n} ток. → {chars / n:.2f} симв./ток." if n > 0
               else f"prompt_eval_count нет в ответе; ключи: {sorted(r)} — калибровка окон в токенах невозможна")
    except Exception as exc:  # noqa: BLE001
        record("V40", "Ollama: prompt_eval_count", FAIL, f"{type(exc).__name__}: {exc}")
    try:
        big = ru * 80                                     # ≈ 2800 токенов при num_ctx 1024
        body_text = f"Фрагмент:\n{big}\nСкажи: ок"
        r = chat(body_text, 1024, 4)
        dump("ollama_chat_truncation.json", {k: v for k, v in r.items() if k != "message"})
        n = int(r.get("prompt_eval_count") or 0)
        chars = len(body_text) + len("Отвечай коротко.")
        expected = chars / (cpt_measured or 3.0)
        if n <= 0:
            record("V41", "Ollama: молчаливое усечение промпта", WARN, "prompt_eval_count нет — признак усечения определить нельзя")
        elif n < expected * 0.8:
            record("V41", "Ollama: молчаливое усечение промпта", OK,
                   f"ожидалось ≈{expected:.0f} токенов при num_ctx 1024, Ollama насчитала {n}: усечение есть и определяется "
                   f"(признак: счёт ниже 80 % ожидаемого)")
        else:
            record("V41", "Ollama: молчаливое усечение промпта", WARN,
                   f"prompt_eval_count={n} при ожидаемых ≈{expected:.0f} токенах и num_ctx 1024: эта версия Ollama, похоже, не усекает "
                   f"(или считает иначе) — пришлите ollama_chat_truncation.json")
    except Exception as exc:  # noqa: BLE001
        record("V41", "Ollama: молчаливое усечение промпта", WARN, f"{type(exc).__name__}: {exc} (возможно, ошибка вместо усечения — тоже полезный результат)")
    try:
        r1 = chat("Сколько будет 2+2? Ответь числом.", 4096, 200, think=False, system="Отвечай коротко. /no_think")
        c1 = (r1.get("message") or {}).get("content", "").strip()
        th = (r1.get("message") or {}).get("thinking")
        record("V42", f"Ollama ({model}): think=false и /no_think", OK if c1 and not th else WARN,
               f"ответ={c1[:60]!r}; поле thinking {'есть (' + str(len(th)) + ' симв.)' if th else 'пусто'}"
               + ("" if c1 else " — ответ пустой: модель потратила лимит на размышления?"))
    except Exception as exc:  # noqa: BLE001
        record("V42", "Ollama: think=false", WARN, f"{type(exc).__name__}: {exc} (модель может не поддерживать think — тогда он не передаётся)")


def check_embedding_quality(url: str, model: str | None = None) -> None:
    """V43: пригодна ли эмбеддинг-модель для русского — близость осмысленной пары выше, чем у посторонней, и счёт токенов."""
    url = url.rstrip("/")
    try:
        if not model:
            for m in http(f"{url}/api/tags", timeout=10).get("models", []):
                caps = http(f"{url}/api/show", {"model": m["name"]}, timeout=30).get("capabilities") or []
                if "embedding" in caps:
                    model = m["name"]
                    break
        if not model:
            record("V43", "Эмбеддинг-модель: качество на русском", SKIP, "эмбеддинг-модель не найдена: `ollama pull bge-m3`")
            return
        query = "Какое напряжение питания у узла?"
        good = "Питание узла осуществляется от источника напряжением 5 В; потребляемый ток не превышает 120 мА."
        bad = "Гарантийный срок эксплуатации составляет 24 месяца со дня продажи изделия."
        r = http(f"{url}/api/embed", {"model": model, "input": [query, good, bad]}, timeout=300)
        import math
        q, g, b = r["embeddings"]
        cos = lambda x, y: sum(i * j for i, j in zip(x, y)) / (math.sqrt(sum(i * i for i in x)) * math.sqrt(sum(j * j for j in y)) or 1)
        cg, cb = cos(q, g), cos(q, b)
        record("V43", f"Эмбеддинг-модель ({model}): русский смысловой поиск", OK if cg > cb + 0.02 else WARN,
               f"близость вопроса к нужному {cg:.3f}, к постороннему {cb:.3f}, разница {cg - cb:+.3f}; размерность {len(q)}; "
               f"токенов на 3 текста: {r.get('prompt_eval_count')}"
               + ("" if cg > cb + 0.02 else " — модель не различает смысл по-русски: нужна многоязычная (bge-m3, qwen3-embedding)"))
    except Exception as exc:  # noqa: BLE001
        record("V43", "Эмбеддинг-модель: качество на русском", WARN, f"{type(exc).__name__}: {exc}")


# ------------------------------------- Docling ---------------------------------------
def check_docling(py: str, artifacts: str | None) -> None:
    probe = ROOT / "tools" / "docling_probe.py"
    env = {**os.environ, "PYTHONUTF8": "1", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    try:
        r = subprocess.run([py, str(probe)], capture_output=True, text=True, encoding="utf-8", timeout=300, env=env)
    except Exception as exc:  # noqa: BLE001
        record("V30", "Docling: запуск интерпретатора", FAIL, f"{py}: {type(exc).__name__}: {exc}")
        return
    try:
        d = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:  # noqa: BLE001
        record("V30", "Docling: запуск зонда", FAIL, f"код {r.returncode}; stdout={r.stdout[-200:]!r}; stderr={r.stderr[-300:]!r}")
        return
    dist = d.get("dist", {})
    record("V30", "Docling: интерпретатор и версии", OK if d.get("docling_importable") else FAIL,
           f"python {d.get('python')}; " + ", ".join(f"{k} {v}" for k, v in dist.items() if v) + "; "
           + ("; ".join(d.get("errors", [])) if d.get("errors") else "импорт ok"))
    if not d.get("docling_importable"):
        return
    record("V31", "Docling: page_range в convert()", OK if d.get("page_range") else WARN,
           f"параметры convert: {d.get('convert_params')}" + ("" if d.get("page_range") else " — детальный прогресс по страницам и «переделать страницы» будут недоступны"))
    record("V32", "Docling: export_to_markdown(page_no=…, page_break_placeholder=…)",
           OK if d.get("page_no_export") and d.get("page_break_placeholder") else WARN,
           f"page_no={d.get('page_no_export')}, page_break_placeholder={d.get('page_break_placeholder')}")
    record("V33", "Docling: OCR-классы и поля PdfPipelineOptions", OK if d.get("ocr_classes") else WARN,
           f"OCR: {d.get('ocr_classes')}; OcrMode={d.get('ocr_mode_values')}; поля классов: {d.get('ocr_class_fields')}; "
           f"PdfPipelineOptions: {d.get('pipeline_fields')}")
    record("V34", "Docling: форматы ввода и устройства", OK, f"форматы: {d.get('input_formats')}; устройства: {d.get('accelerator_devices')}")
    t = d.get("torch", {})
    if t.get("error"):
        record("V35", "torch и CUDA", WARN, f"torch не импортируется: {t['error']} — конвертация пойдёт на CPU")
    else:
        record("V35", "torch и CUDA", OK if t.get("cuda") else WARN, f"torch {t.get('version')}; cuda={t.get('cuda')}; GPU: {t.get('gpus')}")
    ocr = {k: v for k, v in dist.items() if k in ("easyocr", "rapidocr", "rapidocr-onnxruntime", "tesserocr", "onnxruntime") and v}
    record("V36", "OCR-движки", OK if (ocr or d.get("tesseract_cli")) else WARN,
           f"пакеты: {ocr}; tesseract CLI: {d.get('tesseract_cli')}")
    if artifacts:
        p = Path(artifacts)
        if p.is_dir():
            subs = sorted(x.name for x in p.iterdir())[:20]
            record("V37", "Docling: папка моделей (artifacts_path)", OK if subs else WARN, f"{p}: {subs}")
        else:
            record("V37", "Docling: папка моделей (artifacts_path)", FAIL, f"{p} не существует")
    else:
        record("V37", "Docling: папка моделей (artifacts_path)", SKIP, "не указана (--artifacts)")


def check_docling_convert(py: str, artifacts: str | None, worker: str | None = None) -> None:
    """Настоящая конвертация маленького тестового PDF через воркер: проверяет page_range и оригинальную нумерацию страниц.

    V38 — без OCR (нужны только модели раскладки); V39 — с OCR по умолчанию (ru, en). Первый запуск может идти минуты.
    """
    pdf = ROOT / "tests" / "data" / "pdf" / "ru_manual.pdf"
    worker = worker or str(ROOT / "workers" / "docling_worker.py")
    env = {**os.environ, "PYTHONUTF8": "1", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    for code, title, extra in (("V38", "Docling: конвертация PDF порциями (без OCR), нумерация страниц", {"do_ocr": False, "do_tables": False}),
                               ("V39", "Docling: конвертация PDF с OCR (ru, en)", {"do_ocr": True, "ocr_engine": "easyocr", "ocr_langs": ["ru", "en"]})):
        opts = {**extra, **({"artifacts_path": artifacts} if artifacts else {})}
        t0 = time.time()
        p = subprocess.Popen([py, worker], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             encoding="utf-8", env=env)
        try:
            def rpc(msg: dict) -> dict:
                p.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
                p.stdin.flush()
                return json.loads(p.stdout.readline())

            json.loads(p.stdout.readline())      # hello
            init = rpc({"cmd": "init", "options": opts})
            if init.get("type") != "initialized":
                record(code, title, FAIL, f"init: {init.get('message') or init}")
                continue
            a = rpc({"cmd": "convert", "id": "a", "path": str(pdf), "pages": [2, 3]})
            b = rpc({"cmd": "convert", "id": "b", "path": str(pdf), "pages": [6, 6]})
            if a.get("type") == "error" or b.get("type") == "error":
                err = a if a.get("type") == "error" else b
                record(code, title, FAIL, f"{err.get('message')}\n{(err.get('traceback') or '')[-400:]}")
                continue
            ka, kb = sorted(a["markdown_by_page"], key=int), sorted(b["markdown_by_page"], key=int)
            # Docling экранирует символы Markdown: `REG_0x1F` приходит как `REG\\_0x1F` — сравниваем без обратных косых
            p2 = a["markdown_by_page"].get("2", "").replace("\\", "")
            p6 = b["markdown_by_page"].get("6", "").replace("\\", "")
            ok = ka == ["2", "3"] and kb == ["6"] and "REG_0x1F" in p2 and "Гарантий" in p6
            record(code, title, OK if ok else FAIL,
                   f"страницы порции [2,3] → {ka}, порции [6,6] → {kb}; REG_0x1F на стр. 2: {'REG_0x1F' in p2}; «Гарантий» на стр. 6: {'Гарантий' in p6}; "
                   f"символов {a['stats']['chars_by_page']} / {b['stats']['chars_by_page']}; {time.time() - t0:.0f} с; "
                   f"page_range={init['capabilities'].get('page_range')}; не применено: {init.get('ignored_options')}")
        except Exception as exc:  # noqa: BLE001
            record(code, title, FAIL, f"{type(exc).__name__}: {exc}")
        finally:
            try:
                p.stdin.write('{"cmd":"shutdown"}\n')
                p.stdin.flush()
                p.wait(timeout=30)
            except Exception:  # noqa: BLE001
                p.kill()


# ------------------------------------------------------------------------------------
def render() -> str:
    marks = {OK: "[ OK ]", WARN: "[WARN]", FAIL: "[FAIL]", SKIP: "[skip]"}
    lines = [f"{APP_NAME} verify_env  {time.strftime('%Y-%m-%d %H:%M:%S')}  {platform.platform()}", ""]
    for r in RESULTS:
        lines.append(f"{marks[r['status']]} {r['code']:<4} {r['title']}")
        if r["detail"]:
            lines.append(f"         {r['detail']}")
    counts = {s: sum(1 for r in RESULTS if r["status"] == s) for s in (OK, WARN, FAIL, SKIP)}
    lines += ["", "Итого: " + ", ".join(f"{k}={v}" for k, v in counts.items())]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=f"Проверка окружения {APP_NAME}")
    ap.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    ap.add_argument("--docling-python", help="python.exe окружения Docling")
    ap.add_argument("--artifacts", help="папка моделей Docling (artifacts_path)")
    ap.add_argument("--docling-convert", action="store_true",
                    help="выполнить настоящую конвертацию тестового PDF (V38, V39): проверка порций страниц и нумерации; может занять минуты")
    ap.add_argument("--worker", help="путь к воркеру (для проверки заглушкой)")
    ap.add_argument("--scan-check", nargs="?", const="", default=None, metavar="МОДЕЛЬ",
                    help="проверки Ollama для полного скана (V40–V42): символы на токен, молчаливое усечение, think; грузит модель, может занять минуты")
    ap.add_argument("--skip-ollama", action="store_true")
    ap.add_argument("--skip-server", action="store_true", help=f"не запускать пробный сервер {APP_NAME}")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "verify_report")
    ap.add_argument("--dump-samples", nargs="?", const=str(ROOT / "data" / "verify_samples"), default=None,
                    help="сохранить сырые ответы Ollama и nvidia-smi в папку (по умолчанию data/verify_samples) — для сверки формата")
    a = ap.parse_args(argv)
    global SAMPLES_DIR
    SAMPLES_DIR = Path(a.dump_samples) if a.dump_samples else None
    for fn in (c_python, c_encoding, c_sqlite, c_modules, c_webview, c_browsers, c_gpu, c_ollama_env, c_port, c_cyrillic, c_killtree, c_disk):
        fn()
    if not a.skip_server:
        c_server()
        c_offline_audit()
    if not a.skip_ollama:
        check_ollama(a.ollama_url)
        if a.scan_check is not None:
            check_ollama_scan(a.ollama_url, a.scan_check or None)
            check_embedding_quality(a.ollama_url)
    if a.docling_python:
        check_docling(a.docling_python, a.artifacts)
        if a.docling_convert:
            check_docling_convert(a.docling_python, a.artifacts, a.worker)
    else:
        record("V30", "Docling", SKIP, "не указан --docling-python (путь к python.exe окружения Docling)")
    text = render()
    print(text)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.with_suffix(".txt").write_text(text + "\n", encoding="utf-8")
    a.out.with_suffix(".json").write_text(json.dumps({"results": RESULTS, "python": sys.version, "platform": platform.platform()},
                                                     ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nОтчёт сохранён: {a.out.with_suffix('.txt')} (и .json) — пришлите этот файл.")
    if SAMPLES_DIR is not None:
        print(f"Образцы ответов сохранены в {SAMPLES_DIR} — приложите эту папку архивом (содержимого документов в них нет).")
    return 1 if any(r["status"] == FAIL for r in RESULTS) else 0


if __name__ == "__main__":
    sys.exit(main())

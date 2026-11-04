"""Заглушки: fake_ollama (включая усечение промпта) и fake_docling_worker (протокол приложения E)."""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import urllib.error
import urllib.request

import pytest

from conftest import DATA, ROOT, post_json

WORKER = ROOT / "tools" / "fake_docling_worker.py"


def chat(base, user, system="Ты ищешь информацию в части документа.", **kw):
    body = {"model": "qwen3:8b", "stream": False, "messages": [
        {"role": "system", "content": system}, {"role": "user", "content": user}], **kw}
    return post_json(f"{base}/api/chat", body)


def window_prompt(question, text):
    return f"Вопрос: {question}\n\nФрагмент документа doc (часть 1 из 1):\n{text}\n\nВыпиши всё."


def control(base, **cfg):
    return post_json(f"{base}/__control", cfg)


@pytest.fixture(autouse=True)
def reset_fake(fake_ollama):
    control(fake_ollama, tokens_per_s=0, latency_s=0, error_rate=0, truncate=False, always_none=False)


def test_version_tags_show_ps(fake_ollama):
    assert json.load(urllib.request.urlopen(f"{fake_ollama}/api/version"))["version"]
    tags = json.load(urllib.request.urlopen(f"{fake_ollama}/api/tags"))["models"]
    assert {m["name"] for m in tags} >= {"qwen3:8b", "nomic-embed-text:latest"}
    show = post_json(f"{fake_ollama}/api/show", {"model": "qwen3:8b"})
    assert "completion" in show["capabilities"] and show["model_info"]["qwen3.block_count"] == 36
    assert show["details"]["quantization_level"]
    assert post_json(f"{fake_ollama}/api/show", {"model": "nomic-embed-text"})["capabilities"] == ["embedding"]
    with pytest.raises(urllib.error.HTTPError) as e:
        post_json(f"{fake_ollama}/api/show", {"model": "nope"})
    assert e.value.code == 404


def test_samples_match_fake_payloads(fake_ollama):
    sample = json.loads((DATA / "samples" / "ollama_show_qwen3.json").read_text(encoding="utf-8"))
    assert sample == post_json(f"{fake_ollama}/api/show", {"model": "qwen3:8b"})


def test_window_answer_quotes_matching_line_or_no(fake_ollama):
    text = "Общие сведения о приборе.\nРегистр REG_0x1F задаёт режим работы узла: значение 0 — ожидание.\nПрочее."
    out = chat(fake_ollama, window_prompt("Какой режим задаёт регистр REG_0x1F?", text))
    content = out["message"]["content"]
    assert "«Регистр REG_0x1F задаёт режим" in content
    none = chat(fake_ollama, window_prompt("Какой режим задаёт регистр REG_0x1F?", "Совсем другой текст про погоду.\nЕщё строка."))
    assert none["message"]["content"] == "НЕТ"
    control(fake_ollama, always_none=True)
    assert chat(fake_ollama, window_prompt("регистр", text))["message"]["content"] == "НЕТ"


def test_final_answer_keeps_source_refs(fake_ollama):
    user = "Вопрос: q\n\nНайденные выдержки:\n[doc, стр. 2] - «значение по умолчанию равно 200»\n\nСоставь полный ответ"
    content = chat(fake_ollama, user, system="Ты составляешь ответ только по найденным выдержкам.")["message"]["content"]
    assert "[doc, стр. 2]" in content and "«значение по умолчанию равно 200»" in content


def test_stats_fields_are_realistic(fake_ollama):
    out = chat(fake_ollama, window_prompt("регистр", "строка " * 100), options={"num_ctx": 8192})
    for k in ("prompt_eval_count", "eval_count", "prompt_eval_duration", "eval_duration", "total_duration", "done"):
        assert k in out
    assert out["prompt_eval_count"] >= math.ceil(700 / 3.2) and out["done_reason"] == "stop"


def test_silent_truncation_halves_prompt_eval_count_like_ollama_0_40_11(fake_ollama):
    big = window_prompt("регистр", "слово " * 6000)                   # ≈ 9400 токенов > 8192
    normal = chat(fake_ollama, big, options={"num_ctx": 8192})
    assert normal["prompt_eval_count"] > 8192                          # без режима усечения честный счёт
    control(fake_ollama, truncate=True)
    cut = chat(fake_ollama, big, options={"num_ctx": 8192})
    assert cut["prompt_eval_count"] == 8192 // 2 + 2                  # как на реальной Ollama 0.40.11 (данные ПК): счёт падает до ≈ половины num_ctx


def test_num_predict_limits_output_and_marks_length(fake_ollama):
    text = "\n".join(f"Регистр REG_{i} задаёт параметр номер {i} устройства." for i in range(50))
    out = chat(fake_ollama, window_prompt("регистр параметр", text), options={"num_predict": 20})
    assert out["eval_count"] == 20 and out["done_reason"] == "length"


def test_error_injection(fake_ollama):
    control(fake_ollama, error_rate=1.0)
    with pytest.raises(urllib.error.HTTPError) as e:
        chat(fake_ollama, "x")
    assert e.value.code == 500


def test_streaming_chat_ndjson(fake_ollama):
    body = {"model": "qwen3:8b", "stream": True, "messages": [{"role": "user", "content": window_prompt("регистр", "Регистр REG_1 задаёт режим работы устройства.")}]}
    req = urllib.request.Request(f"{fake_ollama}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        chunks = [json.loads(line) for line in r.read().decode("utf-8").splitlines() if line.strip()]
    assert chunks[-1]["done"] is True and "eval_count" in chunks[-1]
    assert "".join(c["message"]["content"] for c in chunks[:-1]).startswith("Найдено")


def test_models_load_and_unload(fake_ollama):
    post_json(f"{fake_ollama}/api/chat", {"model": "qwen3:8b", "messages": [], "keep_alive": "5m"})
    ps = json.load(urllib.request.urlopen(f"{fake_ollama}/api/ps"))["models"]
    assert [m["name"] for m in ps] == ["qwen3:8b"] and ps[0]["size_vram"] <= ps[0]["size"] and ps[0]["expires_at"]
    out = post_json(f"{fake_ollama}/api/chat", {"model": "qwen3:8b", "messages": [], "keep_alive": 0})
    assert out["done_reason"] == "unload"
    assert json.load(urllib.request.urlopen(f"{fake_ollama}/api/ps"))["models"] == []
    post_json(f"{fake_ollama}/api/generate", {"model": "gemma3:12b", "keep_alive": "5m"})
    post_json(f"{fake_ollama}/api/generate", {"model": "gemma3:12b", "keep_alive": 0})
    assert json.load(urllib.request.urlopen(f"{fake_ollama}/api/ps"))["models"] == []


def _cos(a, b):
    return sum(x * y for x, y in zip(a, b))


def test_embed_is_deterministic_normalized_and_semantic(fake_ollama):
    texts = ["регистр управления режимом работы", "регистр режима работы узла", "гарантийный срок двадцать четыре месяца"]
    out = post_json(f"{fake_ollama}/api/embed", {"model": "nomic-embed-text", "input": texts})
    vecs = out["embeddings"]
    assert len(vecs) == 3 and len(vecs[0]) == 256
    assert all(abs(math.sqrt(sum(x * x for x in v)) - 1) < 1e-6 for v in vecs)
    assert _cos(vecs[0], vecs[1]) > _cos(vecs[0], vecs[2]) + 0.1       # близкие тексты ближе
    again = post_json(f"{fake_ollama}/api/embed", {"model": "nomic-embed-text", "input": texts[0]})
    assert again["embeddings"][0] == vecs[0]                           # input строкой тоже принимается
    with pytest.raises(urllib.error.HTTPError):
        post_json(f"{fake_ollama}/api/embed", {"model": "nope", "input": "x"})


def test_fake_listens_only_on_loopback():
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "fake_ollama.py"), "--host", "0.0.0.0", "--port", "0"],
                       capture_output=True, timeout=10)
    assert r.returncode == 2


# ----------------------------- fake docling worker ---------------------------
class Worker:
    def __init__(self, opts=None):
        env = {**os.environ, "FAKE_DOCLING_OPTS": json.dumps(opts or {}), "PYTHONUTF8": "1"}
        self.p = subprocess.Popen([sys.executable, str(WORKER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, encoding="utf-8", env=env)

    def send(self, **msg):
        self.p.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.p.stdin.flush()

    def recv(self):
        return json.loads(self.p.stdout.readline())

    def close(self):
        self.send(cmd="shutdown")
        self.p.wait(timeout=10)
        return self.p.stderr.read()


@pytest.fixture
def worker():
    w = Worker({"delay_per_page": 0.0})
    yield w
    if w.p.poll() is None:
        w.p.kill()


def test_worker_protocol_hello_init_check(worker):
    assert worker.recv()["type"] == "hello"
    worker.send(cmd="check")
    r = worker.recv()
    assert r["type"] == "check_result" and {"python", "docling", "torch"} <= {i["id"] for i in r["items"]}
    worker.send(cmd="init", options={"ocr": True})
    caps = worker.recv()
    assert caps["type"] == "initialized" and caps["capabilities"]["page_range"] is True
    assert "pdf" in caps["capabilities"]["formats"]
    stderr = worker.close()
    assert worker.p.returncode == 0 and "shutdown" in stderr           # логи — в stderr, stdout только JSON


def test_worker_converts_page_range_with_real_pdf_text(worker):
    worker.recv()
    pdf = str(DATA / "pdf" / "ru_manual.pdf")
    worker.send(cmd="count_pages", path=pdf)
    assert worker.recv()["pages"] == 6
    worker.send(cmd="convert", id="j1", path=pdf, pages=[2, 3])
    r = worker.recv()
    assert r["type"] == "converted" and r["id"] == "j1" and r["pages"] == [2, 3]
    assert set(r["markdown_by_page"]) == {"2", "3"} and "REG_0x1F" in r["markdown_by_page"]["2"]
    assert r["stats"]["chars_by_page"]["3"] == len(r["markdown_by_page"]["3"])
    worker.close()


def test_worker_whole_document_when_no_pages(worker):
    worker.recv()
    worker.send(cmd="convert", id="j", path=str(DATA / "pdf" / "en_guide.pdf"), pages=None)
    r = worker.recv()
    assert r["pages"] == [1, 4] and len(r["markdown_by_page"]) == 4
    worker.close()


def test_worker_empty_pages_and_scanned_pdf(worker):
    worker.recv()
    worker.send(cmd="convert", id="j", path=str(DATA / "pdf" / "sub" / "mixed.pdf"))
    r = worker.recv()
    assert r["markdown_by_page"]["3"] == "" and r["stats"]["chars_by_page"]["3"] == 0
    worker.close()


def test_worker_error_event_keeps_running(worker):
    worker.recv()
    worker.send(cmd="convert", id="bad", path=str(DATA / "pdf" / "missing.pdf"))
    e = worker.recv()
    assert e["type"] == "error" and e["id"] == "bad" and "missing.pdf" in e["message"] and "Traceback" in e["traceback"]
    worker.send(cmd="convert", id="ok", path=str(DATA / "pdf" / "en_guide.pdf"), pages=[1, 1])
    assert worker.recv()["type"] == "converted"
    worker.close()


def test_worker_options_empty_pages_fail_pattern_and_no_page_range():
    w = Worker({"delay_per_page": 0, "empty_pages": [2], "fail_pattern": "boom", "page_range": False})
    w.recv()
    w.send(cmd="init")
    assert w.recv()["capabilities"]["page_range"] is False
    w.send(cmd="convert", id="1", path=str(DATA / "pdf" / "en_guide.pdf"), pages=[2, 3])
    r = w.recv()
    assert r["pages"] == [1, 4] and r["markdown_by_page"]["2"] == ""     # без page_range — документ целиком
    w.send(cmd="convert", id="2", path=str(DATA / "pdf" / "boom.pdf"))
    assert w.recv()["type"] == "error"
    w.close()


def test_worker_survives_garbage_input(worker):
    worker.recv()
    worker.p.stdin.write("this is not json\n")
    worker.send(cmd="nonsense")
    worker.send(cmd="check")
    seen = []
    while True:
        m = worker.recv()
        seen.append(m["type"])
        if m["type"] == "check_result":
            break
    assert seen.count("log") >= 2
    worker.close()


def test_worker_can_be_killed_mid_conversion():
    w = Worker({"delay_per_page": 5})
    w.recv()
    w.send(cmd="convert", id="slow", path=str(DATA / "pdf" / "ru_manual.pdf"))
    from app.platform_win import kill_process_tree
    assert kill_process_tree(w.p.pid)
    w.p.wait(timeout=5)
    assert w.p.returncode != 0

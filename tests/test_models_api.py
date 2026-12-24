"""HTTP API раздела «Модели» на заглушке Ollama."""
from __future__ import annotations

import asyncio

import pytest

from app.ollama import gpu as G
from conftest import DATA, post_json


@pytest.fixture
def mc(client, fake_ollama):
    """Клиент приложения (не демо), подключённый к заглушке Ollama; GPU: образец RTX 4060 (8 ГБ)."""
    post_json(f"{fake_ollama}/__control", dict(tokens_per_s=0, latency_s=0, error_rate=0, truncate=False))
    for m in ("qwen3:8b", "gemma3:12b", "bge-m3:latest", "nomic-embed-text:latest"):
        post_json(f"{fake_ollama}/api/generate", {"model": m, "keep_alive": 0})
    assert client.put("/api/settings", json={"values": {"ollama.url": fake_ollama}}).status_code == 200
    svc = client.app.state.svc
    smi = G.GpuResult("ok", G.parse_query_csv((DATA / "samples" / "nvidia_smi_8gb.csv").read_text()))
    svc.ollama._gpu_query = lambda: asyncio.sleep(0, smi)
    client.fake = fake_ollama
    return client


def load(mc, model):
    post_json(f"{mc.fake}/api/chat", {"model": model, "messages": [], "keep_alive": "5m"})


def test_status_and_models_list(mc):
    st = mc.get("/api/ollama/status").json()
    assert st["state"] == "connected" and st["version"] == "0.0.0-fake" and st["started_by_app"] is False
    d = mc.get("/api/models").json()
    by = {m["name"]: m for m in d["models"]}
    assert set(by) == {"qwen3:8b", "gemma3:12b", "nomic-embed-text:latest", "bge-m3:latest"}
    assert by["qwen3:8b"]["kind"] == "llm" and by["bge-m3:latest"]["kind"] == "embedding"
    assert by["qwen3:8b"]["layers"] == 36 and by["qwen3:8b"]["context_length"] == 40960 and by["qwen3:8b"]["loaded"] is None
    assert "thinking" in by["qwen3:8b"]["capabilities"]


def test_loaded_models_are_merged_and_unloaded(mc):
    load(mc, "qwen3:8b")
    d = mc.get("/api/models").json()
    loaded = next(m for m in d["models"] if m["name"] == "qwen3:8b")["loaded"]
    assert loaded["size_vram"] <= loaded["size"] and loaded["expires_at"] and len(d["ps"]) == 1
    r = mc.post("/api/models/unload", json={"model": "qwen3:8b"}).json()
    assert r["unloaded"] == ["qwen3:8b"] and r["ps"] == []
    load(mc, "qwen3:8b")
    load(mc, "gemma3:12b")
    r = mc.post("/api/models/unload", json={}).json()
    assert sorted(r["unloaded"]) == ["gemma3:12b", "qwen3:8b"] and r["ps"] == []
    assert mc.post("/api/models/unload", json={"model": "ghost"}).status_code == 404


def test_manual_kind_marking(mc):
    assert mc.put("/api/models/kind", json={"model": "gemma3:12b", "kind": "embedding"}).json()["overrides"] == {"gemma3:12b": "embedding"}
    m = next(m for m in mc.get("/api/models").json()["models"] if m["name"] == "gemma3:12b")
    assert m["kind"] == "embedding" and m["kind_source"] == "manual"
    m = next(m for m in mc.get("/api/models", params={"refresh": False}).json()["models"] if m["name"] == "gemma3:12b")
    assert m["kind"] == "embedding"                                       # пометка видна и без повторного опроса Ollama
    mc.put("/api/models/kind", json={"model": "gemma3:12b", "kind": None})
    m = next(m for m in mc.get("/api/models").json()["models"] if m["name"] == "gemma3:12b")
    assert m["kind"] == "llm" and m["kind_source"] == "capabilities"
    assert mc.put("/api/models/kind", json={"model": "x", "kind": "weird"}).status_code == 422


def test_models_when_ollama_down(mc):
    mc.put("/api/settings", json={"values": {"ollama.url": "http://127.0.0.1:1"}})
    d = mc.get("/api/models").json()
    assert d["models"] == [] and d["ollama"]["state"] in ("down", "not_found")
    assert mc.post("/api/models/unload", json={}).status_code == 503


def test_start_without_exe_is_conflict(mc):
    mc.put("/api/settings", json={"values": {"ollama.url": "http://127.0.0.1:1", "ollama.exe": "/definitely/missing/ollama"}})
    r = mc.post("/api/ollama/start")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "exe_not_found"
    assert mc.post("/api/ollama/stop").json() == {"stopped": False}


def test_gpu_endpoint(mc):
    d = mc.get("/api/gpu").json()
    assert d["state"] == "ok" and d["gpus"][0]["name"] == "NVIDIA GeForce RTX 4060" and d["gpus"][0]["used_mb"] == 1173
    assert d["available_gb"] == pytest.approx(7015 / 1024, abs=0.01) and d["held_by_ollama_gb"] == 0
    load(mc, "qwen3:8b")
    d = mc.get("/api/gpu", params={"fresh": True}).json()
    assert d["held_by_ollama_gb"] == pytest.approx(5.2e9 / 1024 ** 3, abs=0.01)


def test_gpu_unknown_uses_manual_vram(mc):
    mc.app.state.svc.ollama._gpu_query = lambda: asyncio.sleep(0, G.GpuResult("not_found", message="nvidia-smi не найден"))
    mc.app.state.svc.ollama._gpu_cache = None
    d = mc.get("/api/gpu").json()
    assert d["state"] == "not_found" and d["available_gb"] is None
    mc.put("/api/settings", json={"values": {"gpu.manual_vram_gb": 12}})
    assert mc.get("/api/gpu").json()["available_gb"] == 12


def test_vram_estimate_endpoint(mc):
    mc.get("/api/models")
    d = mc.post("/api/vram/estimate", json={"model": "qwen3:8b", "num_ctx": 8192}).json()
    e = d["estimate"]
    assert e["level"] == "yellow" and e["kv_gb"] == 1.12 and e["weights_gb"] == pytest.approx(4.84, abs=0.01)
    assert d["gpu_state"] == "ok" and d["fact"] is None and d["model_max_ctx"] == 40960
    assert mc.post("/api/vram/estimate", json={"model": "qwen3:8b", "num_ctx": 16384}).json()["estimate"]["level"] == "red"
    q = mc.post("/api/vram/estimate", json={"model": "qwen3:8b", "num_ctx": 8192, "kv_type": "q8_0"}).json()["estimate"]
    assert q["kv_gb"] < 0.7
    load(mc, "qwen3:8b")
    assert mc.post("/api/vram/estimate", json={"model": "qwen3:8b"}).json()["fact"]["gpu_fraction"] == 1.0   # оценка сверена с /api/ps
    assert mc.post("/api/vram/estimate", json={"model": "ghost"}).status_code == 404


def test_params_spec(mc):
    d = mc.get("/api/params/spec").json()
    assert {x["key"] for x in d["defs"]} >= {"num_ctx", "temperature", "top_p", "num_gpu", "keep_alive", "think", "stop"}
    assert d["presets"]["accurate"]["params"]["temperature"] == 0.0 and "OLLAMA_KV_CACHE_TYPE" in d["server_env"]
    assert next(x for x in d["defs"] if x["key"] == "top_p")["advanced"] is True


def test_model_params_persist_via_settings(mc):
    r = mc.put("/api/settings", json={"values": {"model.params": {"num_ctx": 12288, "top_k": 30}}})
    assert r.json()["values"]["model.params"]["num_ctx"] == 12288
    assert mc.put("/api/settings", json={"values": {"model.params": {"num_ctx": 10}}}).status_code == 422
    assert mc.put("/api/settings", json={"values": {"ollama.server_env": {"OLLAMA_KV_CACHE_TYPE": "q8_0"}}}).status_code == 200
    assert mc.put("/api/settings", json={"values": {"ollama.server_env": {"BAD": "1"}}}).status_code == 422


def codes(r):
    return [w["code"] for w in r.json()["warnings"]]


def test_warnings_check_scenarios(mc):
    mc.get("/api/models")
    mc.put("/api/settings", json={"values": {"models.llm": "qwen3:8b"}})
    r = mc.post("/api/warnings/check", json={"mode": "scan"})
    assert codes(r) == ["VRAM_TIGHT"] and r.json()["estimate"]["level"] == "yellow"
    r = mc.post("/api/warnings/check", json={"mode": "hybrid", "params": {"num_ctx": 16384, "think": True}})
    assert set(codes(r)) == {"EMBED_MODEL_NOT_SET", "VRAM_EXCEEDED", "THINK_ON_SLOW"}
    assert codes(mc.post("/api/warnings/check", json={"mode": "rag", "embed": "bge-m3"})) == ["VRAM_TIGHT"]
    assert codes(mc.post("/api/warnings/check", json={"mode": "scan", "llm": "ghost"})) == ["MODEL_MISSING"]
    r = mc.post("/api/warnings/check", json={"mode": "scan", "window": {"size": 30000, "unit": "chars"}, "params": {"num_ctx": 8192}})
    assert "WINDOW_GT_CTX" in codes(r)
    assert mc.post("/api/warnings/check", json={"params": {"num_ctx": 1}}).status_code == 422


def test_warnings_model_on_cpu_and_gpu_unknown(mc):
    mc.get("/api/models")
    mc.app.state.svc.ollama._gpu_query = lambda: asyncio.sleep(0, G.GpuResult("not_found"))
    mc.app.state.svc.ollama._gpu_cache = None
    mc.put("/api/settings", json={"values": {"models.llm": "qwen3:8b"}})
    assert codes(mc.post("/api/warnings/check", json={})) == ["GPU_UNKNOWN"]


def test_warnings_when_ollama_down(mc):
    mc.put("/api/settings", json={"values": {"ollama.url": "http://127.0.0.1:1"}})
    r = mc.post("/api/warnings/check", json={})
    assert codes(r) == ["OLLAMA_DOWN"] and r.json()["warnings"][0]["fix"] == {"kind": "start_ollama"}


def test_json_settings_hidden_from_generic_settings_page(mc):
    d = mc.get("/api/settings/schema").json()["definitions"]
    hidden = {x["key"] for x in d if x["hidden"]}
    assert {"model.params", "models.llm", "ollama.server_env", "gpu.manual_vram_gb"} <= hidden
    assert "ollama.exe" not in hidden and "ollama.timeout_s" not in hidden


def test_ollama_env_endpoint(mc, monkeypatch):
    monkeypatch.setenv("OLLAMA_KV_CACHE_TYPE", "q8_0")
    d = mc.get("/api/ollama/env").json()["vars"]
    assert d["OLLAMA_KV_CACHE_TYPE"]["value"] == "q8_0"

"""Готовые профили под VRAM + ОЗУ: состав, согласованность значений, наложение на настройки, определение железа."""
from __future__ import annotations

import pytest

from app import hardware_profiles as HW
from app.core.settings import coerce, BY_KEY
from app.ollama import params as P

WANTED = ["8-16", "8-32", "12-16", "12-32", "16-16", "16-32", "16-64", "24-32", "24-64"]


def test_catalog_has_exactly_the_requested_combinations():
    cat = HW.catalog()
    assert [p["id"] for p in cat] == WANTED and all(p["cores"] == 8 for p in cat)
    assert [(p["vram_gb"], p["ram_gb"]) for p in cat] == [(8, 16), (8, 32), (12, 16), (12, 32), (16, 16), (16, 32), (16, 64), (24, 32), (24, 64)]


@pytest.mark.parametrize("pid", WANTED)
def test_every_profile_passes_the_normal_validation_of_each_setting(pid):
    prof = HW.get(pid)
    for key, part in prof["settings"].items():
        merged = {**dict(BY_KEY[key].default), **part} if isinstance(part, dict) else part
        coerce(BY_KEY[key], merged)                                           # не бросает: значения в допустимых диапазонах
    s = prof["summary"]
    assert s["window_size"] > s["overlap"] and s["num_ctx"] >= 8192 and 1 <= s["docling_threads"] <= 8


def test_more_memory_never_gives_weaker_settings():
    by = {p["id"]: p["summary"] for p in HW.catalog()}
    for lo, hi in (("8-16", "12-16"), ("12-16", "16-16"), ("16-16", "24-32")):
        assert by[lo]["num_ctx"] < by[hi]["num_ctx"] and by[lo]["window_size"] < by[hi]["window_size"] and by[lo]["top_k"] <= by[hi]["top_k"]
    for lo, hi in (("8-16", "8-32"), ("16-32", "16-64"), ("24-32", "24-64")):
        assert by[lo]["embed_batch"] <= by[hi]["embed_batch"] and by[lo]["portion_pages"] <= by[hi]["portion_pages"] and by[lo]["num_ctx"] == by[hi]["num_ctx"]
    assert by["8-16"]["docling_threads"] == 4 and by["8-32"]["docling_threads"] == 8                      # при 16 ГБ ОЗУ Docling берёт меньше потоков


def test_the_window_always_fits_the_context_with_room_for_the_answer():
    for p in HW.catalog():
        s = p["summary"]
        window_tokens = s["window_size"] / 3.0                                                            # консервативно: 3 символа на токен
        assert window_tokens + 1200 + 800 < s["num_ctx"], p["id"]                                         # окно + ответ + промпты


def test_detect_picks_the_strongest_profile_that_fits():
    gib = 2**30
    assert HW.detect(8188, int(15.9 * gib)) == "8-16" and HW.detect(24564, int(31.8 * gib)) == "24-32"
    assert HW.detect(12288, 64 * gib) == "12-32" and HW.detect(16376, 16 * gib) == "16-16"
    assert HW.detect(24564, 128 * gib) == "24-64" and HW.detect(4096, 32 * gib) is None and HW.detect(None, 32 * gib) is None


def test_apply_merges_into_existing_settings_and_keeps_the_rest(client):
    client.put("/api/settings", json={"values": {"model.params": {"temperature": 0.3, "num_ctx": 4096}, "scan.options": {"glob": "*.txt", "overlap": 100},
                                                  "docling.output_dir": "X"}})
    r = client.post("/api/hardware-profiles/16-32/apply").json()
    assert r["id"] == "16-32" and "model.params" in r["applied"] and r["summary"]["num_ctx"] == 24576
    v = client.get("/api/settings").json()["values"]
    assert v["model.params"]["num_ctx"] == 24576 and v["model.params"]["temperature"] == 0.3 and v["model.params"]["num_thread"] == 8
    assert v["scan.options"]["window_size"] == 30000 and v["scan.options"]["glob"] == "*.txt" and v["scan.options"]["overlap"] == 4500
    assert v["rag.options"]["batch"] == 16 and v["docling.options"]["portion_pages"] == 10 and v["docling.keep_warm_min"] == 5
    assert v["ollama.server_env"] == {"OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "f16", "OLLAMA_NUM_PARALLEL": "1"}
    assert v["vram.kv_cache_type"] == "f16" and v["docling.output_dir"] == "X"                          # пути не затронуты
    assert client.post("/api/hardware-profiles/99-99/apply").status_code == 404


def test_list_endpoint_returns_catalog_without_raw_settings_and_the_detected_pc(client):
    r = client.get("/api/hardware-profiles").json()
    assert [p["id"] for p in r["profiles"]] == WANTED and "settings" not in r["profiles"][0] and r["profiles"][0]["summary"]["num_ctx"] == 8192
    assert r["detected"]["ram_gb"] > 0 and "recommended" in r["detected"]

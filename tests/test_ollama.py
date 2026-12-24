"""Параметры, клиент Ollama (на заглушке), классификация моделей, GPU, оценка VRAM, правила предупреждений."""
from __future__ import annotations

import asyncio
import json
import stat
import subprocess
import sys
import time

import httpx
import pytest

from app.core.settings import SettingsStore
from app.ollama import gpu as G
from app.ollama import params as P
from app.ollama import rules, vram
from app.ollama.client import ChatStats, ModelMissing, OllamaClient, OllamaDown, OllamaError
from app.ollama.models import ModelCatalog, classify, parse_model
from app.ollama.service import OllamaService
from conftest import DATA, ROOT, post_json

SAMPLES = DATA / "samples"


def sample(name):
    return json.loads((SAMPLES / name).read_text(encoding="utf-8"))


# --------------------------------- параметры -----------------------------------
def test_defaults_match_scan_all_script_behaviour():
    """«Сбалансировано» = scan_all.py: передаются только num_ctx и temperature (+ think=false), остальное — по умолчанию модели."""
    req = P.build_request(P.DEFAULTS)
    assert req["options"] == {"num_ctx": 8192, "temperature": 0.1, "num_predict": 1200}
    assert req["think"] is False and req["keep_alive"] == "5m"
    assert all(P.DEFAULTS[k] is None for k in ("top_p", "top_k", "min_p", "repeat_penalty", "seed", "num_gpu", "num_thread", "num_batch", "stop"))


def test_presets_match_tz_table():
    assert P.PRESETS["fast"]["params"] == {"num_ctx": 8192, "temperature": 0.1, "num_predict": 600}
    assert P.PRESETS["balanced"]["search"] == {"window_size": 10000, "overlap": 1500, "mode": "scan"}
    assert P.PRESETS["accurate"]["params"]["temperature"] == 0.0 and P.PRESETS["accurate"]["search"]["window_size"] == 6000
    assert P.PRESETS["fast"]["search"]["mode"] == "hybrid" and P.PRESETS["fast"]["search"]["overlap"] == 500


def test_detect_and_apply_preset():
    assert P.detect_preset(P.DEFAULTS) == "balanced"
    p = P.apply_preset(P.DEFAULTS, "accurate")
    assert P.detect_preset(p) == "accurate" and p["num_ctx"] == 8192
    assert P.detect_preset({**p, "temperature": 0.3}) == "custom"       # ручное изменение → «Свой»
    with pytest.raises(P.ParamError):
        P.apply_preset(P.DEFAULTS, "turbo")


@pytest.mark.parametrize("key,value,code", [
    ("num_ctx", 100, "out_of_range"), ("num_ctx", 8192.5, "bad_type"), ("temperature", 3, "out_of_range"),
    ("temperature", "x", "bad_type"), ("top_p", 1.5, "out_of_range"), ("num_ctx", None, "required"),
    ("think", "yes", "bad_type"), ("stop", [1], "bad_type"), ("keep_alive", 5, "bad_type"),
])
def test_param_validation_errors(key, value, code):
    with pytest.raises(P.ParamError) as e:
        P.validate_params({key: value})
    assert e.value.code == code and e.value.key == key


def test_validate_fills_defaults_drops_unknown_and_accepts_null():
    out = P.validate_params({"top_k": 20, "bogus": 1, "seed": None, "stop": "###\nEND"})
    assert out["top_k"] == 20 and "bogus" not in out and out["num_ctx"] == 8192
    assert out["stop"] == ["###", "END"] and out["seed"] is None


def test_build_request_think_only_when_model_supports_it():
    p = {**P.DEFAULTS, "think": True}
    assert P.build_request(p, capabilities=["completion", "thinking"])["think"] is True
    assert "think" not in P.build_request(p, capabilities=["completion"])        # Ollama ответил бы ошибкой
    assert P.build_request(p, capabilities=None)["think"] is True               # возможности неизвестны — как есть
    assert "think" not in P.build_request({**P.DEFAULTS, "think": None})


def test_build_request_advanced_options():
    req = P.build_request({**P.DEFAULTS, "top_k": 10, "repeat_penalty": 1.0, "num_gpu": 20, "stop": ["x"], "seed": 7})
    assert req["options"]["top_k"] == 10 and req["options"]["num_gpu"] == 20 and req["options"]["stop"] == ["x"]
    assert req["options"]["repeat_penalty"] == 1.0 and req["options"]["seed"] == 7


def test_server_env_validation():
    assert P.validate_server_env({"OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_NUM_PARALLEL": 2, "OLLAMA_MODELS": " D:\\m ",
                                  "OLLAMA_KV_CACHE_TYPE": ""}) == {
        "OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_NUM_PARALLEL": "2", "OLLAMA_MODELS": "D:\\m"}
    for bad in ({"OLLAMA_KV_CACHE_TYPE": "q2"}, {"OLLAMA_NUM_PARALLEL": "0"}, {"PATH": "x"}, {"OLLAMA_NUM_PARALLEL": "abc"}):
        with pytest.raises(P.ParamError):
            P.validate_server_env(bad)


def test_settings_store_validates_model_params(tmp_path):
    from app.core.db import Database
    s = SettingsStore(Database(tmp_path / "x.db"))
    s.set_many({"model.params": {"num_ctx": 4096, "top_k": 5}})
    assert s.get("model.params")["num_ctx"] == 4096 and s.get("model.params")["temperature"] == 0.1
    from app.core.settings import SettingError
    with pytest.raises(SettingError) as e:
        s.set_many({"model.params": {"num_ctx": 1}})
    assert e.value.code == "out_of_range"
    with pytest.raises(SettingError):
        s.set_many({"models.kind_overrides": {"a": "weird"}})


# ------------------------------------- клиент --------------------------------------
@pytest.fixture
async def client_for(fake_ollama):
    made = []

    def make(**kw):
        c = OllamaClient(kw.pop("url", fake_ollama), **kw)
        made.append(c)
        return c

    yield make
    await asyncio.gather(*(c.aclose() for c in made))


@pytest.fixture(autouse=True)
def reset_fake(fake_ollama):
    post_json(f"{fake_ollama}/__control", dict(tokens_per_s=0, latency_s=0, error_rate=0, truncate=False, always_none=False))
    post_json(f"{fake_ollama}/api/generate", {"model": "qwen3:8b", "keep_alive": 0})


async def test_client_info_endpoints(client_for):
    c = client_for()
    assert await c.version() == "0.0.0-fake"
    assert {m["name"] for m in await c.tags()} >= {"qwen3:8b", "bge-m3:latest"}
    show = await c.show("qwen3:8b")
    assert show["capabilities"] and show["model_info"]["general.architecture"] == "qwen3"
    assert await c.ps() == []


async def test_client_chat_stats_and_params(client_for):
    c = client_for()
    r = await c.chat("qwen3:8b", [{"role": "user", "content": "Вопрос: регистр\n\nФрагмент документа d (часть 1 из 1):\n"
                                                              "Регистр REG_1 задаёт режим работы устройства.\n\nВыпиши."}],
                     options={"num_ctx": 8192, "temperature": 0.1}, think=False, keep_alive="5m")
    assert "«Регистр REG_1" in r.content and r.stats.prompt_eval_count > 0 and r.stats.eval_count > 0
    assert r.done_reason == "stop" and r.stats.tokens_per_s is None or r.stats.tokens_per_s > 0
    assert [p["name"] for p in await c.ps()] == ["qwen3:8b"]
    await c.unload("qwen3:8b")
    assert await c.ps() == []


async def test_client_chat_stream_collects_text_and_calls_back(client_for):
    c = client_for()
    seen = []
    r = await c.chat("qwen3:8b", [{"role": "user", "content": "Вопрос: регистр\n\nФрагмент документа d (часть 1 из 1):\n"
                                                              "Регистр REG_1 задаёт режим работы устройства.\n\nВыпиши."}],
                     stream=True, on_token=lambda t: seen.append(t))
    assert len(seen) >= 2 and "".join(seen).strip() == r.content and r.content.startswith("Найдено")
    assert r.stats.eval_count > 0


async def test_client_async_token_callback(client_for):
    c = client_for()
    got = []

    async def cb(t):
        got.append(t)

    await c.chat("qwen3:8b", [{"role": "user", "content": "x"}], stream=True, on_token=cb)
    assert got


async def test_client_embed(client_for):
    c = client_for()
    r = await c.embed("nomic-embed-text", ["один", "два", "три"])
    assert len(r.vectors) == 3 and len(r.vectors[0]) == 256


async def test_client_errors(client_for, fake_ollama):
    c = client_for()
    with pytest.raises(ModelMissing):
        await c.show("nope")
    with pytest.raises(ModelMissing):
        await c.chat("nope", [{"role": "user", "content": "x"}])
    with pytest.raises(ModelMissing):
        await c.chat("nope", [{"role": "user", "content": "x"}], stream=True)
    post_json(f"{fake_ollama}/__control", {"error_rate": 1.0})
    with pytest.raises(OllamaError) as e:
        await c.chat("qwen3:8b", [{"role": "user", "content": "x"}])
    assert e.value.code == "http_error" and e.value.status == 500 and "simulated" in str(e.value)


async def test_client_down_and_timeout(client_for, fake_ollama):
    down = client_for(url="http://127.0.0.1:1")
    with pytest.raises(OllamaDown):
        await down.version()
    with pytest.raises(OllamaDown):
        await down.chat("m", [{"role": "user", "content": "x"}], stream=True)
    post_json(f"{fake_ollama}/__control", {"latency_s": 1.5})
    slow = client_for(timeout_s=0.3)
    with pytest.raises(OllamaError) as e:
        await slow.chat("qwen3:8b", [{"role": "user", "content": "x"}])
    assert e.value.code == "timeout"


async def test_client_stream_cancel_closes_connection_quickly(client_for, fake_ollama):
    post_json(f"{fake_ollama}/__control", {"tokens_per_s": 2})        # очень медленная «генерация»
    c = client_for()
    text = "\n".join(f"Регистр REG_{i} задаёт параметр номер {i} устройства." for i in range(40))
    prompt = f"Вопрос: регистр параметр\n\nФрагмент документа d (часть 1 из 1):\n{text}\n\nВыпиши."
    task = asyncio.create_task(c.chat("qwen3:8b", [{"role": "user", "content": prompt}], stream=True))
    await asyncio.sleep(0.5)
    t0 = time.monotonic()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert time.monotonic() - t0 < 1.0                                # отмена не ждёт конца генерации


async def test_client_bad_embed_response():
    def handler(request):
        return httpx.Response(200, json={"embeddings": [[1.0]]})

    c = OllamaClient("http://x", transport=httpx.MockTransport(handler))
    with pytest.raises(OllamaError) as e:
        await c.embed("m", ["a", "b"])                                  # векторов меньше, чем текстов
    assert e.value.code == "bad_response"
    await c.aclose()


def test_chat_stats_speed():
    s = ChatStats(prompt_eval_count=1000, eval_count=50, prompt_eval_duration=500_000_000, eval_duration=2_000_000_000)
    assert s.tokens_per_s == 25 and s.prompt_tokens_per_s == 2000
    assert ChatStats().tokens_per_s is None


# --------------------------- классификация и разбор моделей -------------------------
@pytest.mark.parametrize("name,caps,arch,family,expected", [
    ("qwen3:8b", ["completion", "tools", "thinking"], "qwen3", "qwen3", ("llm", "capabilities")),
    ("bge-m3:567m", ["embedding"], "bert", "bert", ("embedding", "capabilities")),
    ("embeddinggemma-2:270m", ["embedding"], "gemma", "gemma", ("embedding", "capabilities")),
    ("nomic-embed-text:latest", None, "nomic-bert", "nomic-bert", ("embedding", "heuristic")),
    ("mxbai-large:335m", None, "", "", ("embedding", "heuristic")),
    ("llama3:8b", None, "llama", "llama", ("llm", "default")),
    ("some-embed-llm:7b", ["completion"], "llama", "llama", ("llm", "capabilities")),   # возможности важнее имени
])
def test_classify(name, caps, arch, family, expected):
    assert classify(name, caps, arch, family) == expected


def test_classify_manual_override_wins():
    assert classify("qwen3:8b", ["completion"], "qwen3", "qwen3", override="embedding") == ("embedding", "manual")


def test_parse_model_from_samples():
    tags = sample("ollama_tags.json")["models"]
    tag = next(t for t in tags if t["name"] == "qwen3:8b")
    m = parse_model(tag, sample("ollama_show_qwen3.json"))
    assert (m.layers, m.heads, m.heads_kv, m.embedding_length, m.context_length) == (36, 32, 8, 4096, 40960)
    assert m.quantization == "Q4_K_M" and m.kind == "llm" and not m.kv_rough and m.capabilities == ["completion", "tools", "thinking"]
    emb = parse_model(next(t for t in tags if t["name"].startswith("nomic")), sample("ollama_show_nomic_embed_text.json"))
    assert emb.kind == "embedding" and emb.context_length == 2048


REAL = DATA / "real"          # реальные ответы Ollama 0.40.11 с ПК пользователя (verify_env --dump-samples)


def real_models():
    tags = {m["name"]: m for m in json.loads((REAL / "ollama_tags.json").read_text(encoding="utf-8"))["models"]}
    out = {}
    for name, tag in tags.items():
        fn = REAL / ("ollama_show_" + name.replace(":", "_") + ".json")
        if fn.exists():
            out[name] = parse_model(tag, json.loads(fn.read_text(encoding="utf-8")))
    return out


def test_real_models_parse_and_classify_like_the_users_ollama():
    ms = real_models()
    assert len(ms) == 13 or len(ms) == 12 or len(ms) >= 11
    llm = {"qwen3:8b", "qwen3:14b", "qwen3.5:9b-q4_K_M", "qwen3.5:35b-a3b", "gemma4:12b-it-qat", "gemma4:26b-a4b-it-qat"}
    emb = {"bge-m3:567m", "embeddinggemma-2:270m", "embeddinggemma-2:440m", "embeddinggemma-2:570m", "embeddinggemma-2:740m",
           "qwen3-embedding:0.6b", "qwen3-embedding:4b"}
    for name, m in ms.items():
        if name in llm:
            assert m.kind == "llm" and m.kind_source == "capabilities" and "completion" in m.capabilities, name
        if name in emb:
            assert m.kind == "embedding" and m.kind_source == "capabilities", name     # в т.ч. qwen3-embedding: есть tools+thinking, но нет completion
    assert ms["qwen3:8b"].context_length == 40960 and ms["bge-m3:567m"].context_length == 8192
    assert ms["embeddinggemma-2:440m"].capabilities == ["embedding", "vision"]


def test_real_gemma4_per_layer_kv_profile():
    """gemma4: 5 из 6 слоёв — скользящее окно 1024 (8 голов KV, K/V по 256), каждый 6-й — глобальный (1–2 головы, K/V по 512)."""
    m = real_models()["gemma4:12b-it-qat"]
    assert m.kv_profile == [[40, 8, 256, 256, 1024], [8, 1, 512, 512, None]] and not m.kv_rough
    kv8, _ = vram.kv_cache_bytes(m, 8192)
    expected = 40 * 8 * 512 * 1024 * 2 + 8 * 1 * 1024 * 8192 * 2       # SWA ограничен окном; глобальные — на весь контекст
    assert kv8 == expected and kv8 / GIB == pytest.approx(0.44, abs=0.01)
    assert vram.kv_cache_bytes(m, 4096)[0] < vram.kv_cache_bytes(m, 32768)[0] < 1.0 * GIB     # почти не растёт с контекстом
    m26 = real_models()["gemma4:26b-a4b-it-qat"]
    assert m26.kv_profile == [[25, 8, 256, 256, 1024], [5, 2, 512, 512, None]]


def test_real_qwen35_recurrent_layers_have_no_kv():
    """qwen3.5: `attention.recurrent_layers` — рекуррентные (SSM) слои без KV; KV только у каждого 4-го слоя."""
    m = real_models()["qwen3.5:9b-q4_K_M"]
    assert m.kv_profile == [[8, 4, 256, 256, None]] and not m.kv_rough
    kv, _ = vram.kv_cache_bytes(m, 8192)
    assert kv == 8 * 4 * 512 * 8192 * 2 + m.ssm_state_bytes and 40e6 < m.ssm_state_bytes < 80e6
    moe = real_models()["qwen3.5:35b-a3b"]
    assert moe.kv_profile == [[10, 2, 256, 256, None]] and (moe.layers, moe.heads_kv, moe.head_dim) == (40, 2, 256)


def test_real_qwen3_standard_profile_matches_classic_formula():
    m = real_models()["qwen3:8b"]
    assert m.kv_profile == [[36, 8, 128, 128, None]]
    assert vram.kv_cache_bytes(m, 8192)[0] == 2 * 36 * 8 * 128 * 2 * 8192          # формула KV-кэша


def test_vram_estimate_calibrated_against_real_ps_fact():
    """Факт с вашего ПК: qwen3:8b загружен с context_length=4096 → size = size_vram = 5 586 592 726 (5.20 ГиБ)."""
    ps = json.loads((REAL / "ollama_ps.json").read_text(encoding="utf-8"))["models"][0]
    assert ps["context_length"] == 4096 and ps["size"] == ps["size_vram"] and ps["runner"]
    m = real_models()["qwen3:8b"]
    est = vram.estimate(m, 4096, available_mb=6735)
    f = vram.compare_with_fact(est, ps)
    assert f["gpu_fraction"] == 1.0 and not f["partly_on_cpu"]
    assert 0 <= f["estimate_diff"] <= 0.25            # оценка консервативна (не занижает) и в пределах 25 % от факта
    # правило сверки молчит, пока расхождение в допуске
    assert "VRAM_ESTIMATE_OFF" not in codes(rules.check_run(rules.RunContext(
        True, {"qwen3:8b": m}, {**P.DEFAULTS, "num_ctx": 4096}, "scan", "qwen3:8b", estimate=est, gpu_known=True, ps=[ps])))


def test_real_gpu_sample_with_model_loaded():
    g = G.parse_query_csv((REAL / "nvidia_smi.csv").read_text(encoding="utf-8"))[0]
    assert (g.name, g.total_mb, g.free_mb) == ("NVIDIA GeForce RTX 4060", 8188, 1407)
    ps = json.loads((REAL / "ollama_ps.json").read_text(encoding="utf-8"))["models"]
    avail = vram.available_vram_mb(g.free_mb, g.total_mb, ps)
    assert avail == pytest.approx(1407 + 5586592726 / 1024 ** 2)      # свободная + занятая самой Ollama


def test_all_real_models_have_sane_estimates_on_8gb_card():
    levels = {name: vram.estimate(m, 8192, available_mb=7015).level for name, m in real_models().items() if m.kind == "llm"}
    assert levels["qwen3:8b"] in ("green", "yellow")
    assert levels["qwen3.5:9b-q4_K_M"] in ("yellow", "red")           # файл 6.1 ГиБ + буферы на карте с ~6.9 ГиБ свободных — на грани
    assert vram.estimate(real_models()["qwen3.5:9b-q4_K_M"], 4096, available_mb=7015).level == "yellow"
    # огромный контекст для gemma4 почти бесплатен по KV (скользящее окно) — ограничивает только размер весов
    g12 = real_models()["gemma4:12b-it-qat"]
    assert vram.estimate(g12, 65536, available_mb=11320).kv_gb < 1.5 and vram.estimate(g12, 65536, available_mb=11320).level == "green"
    assert levels["qwen3:14b"] == "red" and levels["qwen3.5:35b-a3b"] == "red" and levels["gemma4:26b-a4b-it-qat"] == "red"


def test_real_embed_response_format():
    d = json.loads((REAL / "ollama_embed.json").read_text(encoding="utf-8"))
    assert d["model"].startswith("bge-m3") and isinstance(d["embeddings"], list) and len(d["embeddings"]) == 2
    assert "load_duration" in d or "total_duration" in d


def test_sliding_window_without_layer_pattern_is_assumed_and_rough():
    show = {"model_info": {"general.architecture": "gemma3", "gemma3.block_count": 12, "gemma3.attention.head_count": 8,
                           "gemma3.attention.head_count_kv": 4, "gemma3.embedding_length": 512, "gemma3.attention.key_length": 64,
                           "gemma3.attention.sliding_window": 1024}}
    m = parse_model({"name": "g", "size": GIB}, show)
    assert m.kv_rough and sum(g[0] for g in m.kv_profile) == 12 and any(g[4] is None for g in m.kv_profile)


def test_parse_model_without_show_or_arch_is_rough():
    m = parse_model({"name": "x:1b", "size": 1_000_000_000, "details": {"family": "llama"}}, None)
    assert m.kv_rough and m.layers is None and m.capabilities is None and m.kind == "llm"


def test_parse_model_list_valued_head_counts():
    show = {"model_info": {"general.architecture": "foo", "foo.block_count": 4, "foo.attention.head_count": [8, 8, 16, 0],
                           "foo.attention.head_count_kv": [2, 2, 4, 0], "foo.embedding_length": 64}}
    m = parse_model({"name": "foo"}, show)
    assert m.heads == 16 and m.heads_kv == 4


def test_sliding_window_arch_marked_rough():
    show = {"model_info": {"general.architecture": "gemma3", "gemma3.block_count": 4, "gemma3.attention.head_count": 8,
                           "gemma3.attention.head_count_kv": 4, "gemma3.embedding_length": 64,
                           "gemma3.attention.sliding_window": 1024}}
    assert parse_model({"name": "g"}, show).kv_rough


async def test_catalog_refresh_caches_show_by_digest(client_for, fake_ollama):
    c = client_for()
    calls = []
    orig = c.show

    async def counting_show(m):
        calls.append(m)
        return await orig(m)

    c.show = counting_show
    cat = ModelCatalog()
    models = await cat.refresh(c, {"gemma3:12b": "embedding"})
    assert len(calls) == 4 and [m.name for m in models] == sorted((m.name for m in models), key=str.lower)
    assert cat.get("gemma3:12b").kind_source == "manual" and cat.get("bge-m3").name == "bge-m3:latest"
    await cat.refresh(c)
    assert len(calls) == 4                                              # повторно /api/show не вызывается
    assert cat.get("gemma3:12b").kind == "llm"                          # а пометки применяются заново


async def test_catalog_survives_show_failure(client_for):
    c = client_for()

    async def broken(m):
        raise OllamaError("http_error", "boom")

    c.show = broken
    models = await ModelCatalog().refresh(c)
    assert len(models) == 4 and all(m.show_error == "boom" and m.layers is None for m in models)


# ------------------------------------ GPU -----------------------------------------
@pytest.mark.parametrize("fname,expected", [
    ("nvidia_smi_8gb.csv", [("NVIDIA GeForce RTX 4060", 8188, 7015)]),
    ("nvidia_smi_12gb.csv", [("NVIDIA RTX A2000 12GB", 12282, 11320)]),
    ("nvidia_smi_two_gpus.csv", [("NVIDIA GeForce RTX 4060", 8188, 7015), ("NVIDIA RTX A2000 12GB", 12282, 11320)]),
])
def test_gpu_parse_samples(fname, expected):
    got = G.parse_query_csv((SAMPLES / fname).read_text(encoding="utf-8"))
    assert [(g.name, g.total_mb, g.free_mb) for g in got] == expected and got[0].used_mb == got[0].total_mb - got[0].free_mb


def test_gpu_name_with_comma():
    assert G.parse_query_csv("NVIDIA RTX, Special Edition, 8000, 7000\n")[0].name == "NVIDIA RTX, Special Edition"


def _runner(stdout="", stderr="", code=0, exc=None):
    def run(cmd, **kw):
        if exc:
            raise exc
        return subprocess.CompletedProcess(cmd, code, stdout, stderr)
    return run


def test_gpu_query_states():
    ok = G.query_gpus_sync(runner=_runner((SAMPLES / "nvidia_smi_8gb.csv").read_text()), exe="nvidia-smi")
    assert ok.state == "ok" and ok.to_dict()["gpus"][0]["used_mb"] == 1173
    failed = G.query_gpus_sync(runner=_runner((SAMPLES / "nvidia_smi_failed.txt").read_text(), code=9), exe="nvidia-smi")
    assert failed.state == "failed" and "NVIDIA-SMI has failed" in failed.message
    garbage = G.query_gpus_sync(runner=_runner("hello world"), exe="nvidia-smi")
    assert garbage.state == "failed"
    assert G.query_gpus_sync(runner=_runner(exc=subprocess.TimeoutExpired("x", 1)), exe="nvidia-smi").state == "failed"
    assert G.query_gpus_sync(runner=_runner(exc=FileNotFoundError("x")), exe="nvidia-smi").state == "failed"


def test_gpu_not_found(monkeypatch):
    monkeypatch.setattr(G, "find_nvidia_smi", lambda *a, **k: None)
    assert G.query_gpus_sync().state == "not_found"


def test_find_nvidia_smi_windows_fallback(monkeypatch):
    monkeypatch.setattr(G.platform_win, "is_windows", lambda: True)
    path = r"C:\Windows\System32\nvidia-smi.exe"
    assert G.find_nvidia_smi(which=lambda n: None, exists=lambda p: p == path) == path
    assert G.find_nvidia_smi(which=lambda n: None, exists=lambda p: False) is None


def test_gpu_usage():
    assert G.read_usage_sync(runner=_runner("37, 2048\n"), exe="x") == {"gpu_util": 37, "vram_used_mb": 2048}
    assert G.read_usage_sync(runner=_runner("junk"), exe="x") is None


# ------------------------------------ VRAM ----------------------------------------
GIB = 1024 ** 3


def qwen8b(size=5_200_000_000):
    return parse_model({"name": "qwen3:8b", "size": size}, sample("ollama_show_qwen3.json"))


def test_kv_cache_matches_manual_calculation():
    m = qwen8b()
    kv, reasons = vram.kv_cache_bytes(m, 8192)
    assert reasons == [] and kv == 2 * 36 * 8 * 128 * 2 * 8192            # 2 × слои × голов_KV × голова × байт × ctx
    assert kv / GIB == pytest.approx(1.125)
    kv8, _ = vram.kv_cache_bytes(m, 8192, "q8_0")
    kv4, _ = vram.kv_cache_bytes(m, 8192, "q4_0")
    assert kv8 / kv == pytest.approx(34 / 64) and kv4 / kv == pytest.approx(18 / 64)    # q8_0 почти вдвое меньше
    assert vram.kv_cache_bytes(m, 8192, "f16", parallel=2)[0] == 2 * kv


def test_estimate_8gb_card_is_yellow_and_larger_ctx_is_red():
    m = qwen8b()
    avail = 7015                                                          # свободно на RTX 4060
    e = vram.estimate(m, 8192, available_mb=avail)
    assert e.weights_gb == pytest.approx(5_200_000_000 / GIB) and e.overhead_gb == 0.5
    assert e.total_gb == pytest.approx(5_200_000_000 / GIB + 1.125 + 0.5, abs=1e-6)
    assert e.level == "yellow" and 0 <= e.margin_gb <= 1 and not e.rough
    assert vram.estimate(m, 1024, available_mb=avail).level == "green"    # на 8 ГБ «зелёный» только при крошечном контексте
    assert vram.estimate(m, 4096, available_mb=avail).level == "yellow"
    assert vram.estimate(m, 16384, available_mb=avail).level == "red"
    assert vram.estimate(m, 8192, available_mb=11320).level == "green"    # на 12 ГБ карте — зелёный запас


def test_estimate_unknown_gpu_and_rough_without_arch():
    e = vram.estimate(qwen8b(), 8192, available_mb=None)
    assert e.level == "unknown" and e.rough and "no_gpu" in e.reasons
    bare = parse_model({"name": "x", "size": 4 * GIB}, None)
    e2 = vram.estimate(bare, 8192, available_mb=20000)
    assert e2.rough and "rough_no_arch" in e2.reasons and e2.kv_gb > 0


def test_available_vram_counts_what_ollama_holds_and_manual_input():
    ps = [{"size_vram": 5 * GIB}]
    assert vram.available_vram_mb(2000, 8188, ps) == min(2000 + 5 * 1024, 8188)   # занятое Ollama не вычитается дважды
    assert vram.available_vram_mb(7000, 8188, []) == 7000
    assert vram.available_vram_mb(None, None, [], manual_gb=12) == 12 * 1024
    assert vram.available_vram_mb(None, None, [], manual_gb=0) is None


def test_compare_with_fact():
    e = vram.estimate(qwen8b(), 8192, available_mb=7015)
    ps = sample("ollama_ps_partial_cpu.json")["models"][0]
    f = vram.compare_with_fact(e, ps)
    assert f["partly_on_cpu"] is True and f["gpu_fraction"] == pytest.approx(7_400_000_000 / 11_000_000_000, abs=1e-3)
    full = vram.compare_with_fact(e, sample("ollama_ps_gpu.json")["models"][0])
    assert full["partly_on_cpu"] is False and full["gpu_fraction"] == 1.0


# ----------------------------- правила предупреждений ------------------------------
def ctx(**kw):
    m = qwen8b()
    base = dict(ollama_up=True, models={"qwen3:8b": m, "bge-m3:latest": parse_model({"name": "bge-m3:latest", "size": 1}, None)},
                params=dict(P.DEFAULTS), mode="scan", llm="qwen3:8b", gpu_known=True,
                estimate=vram.estimate(m, 8192, available_mb=11320))
    base.update(kw)
    return rules.RunContext(**base)


def codes(ws):
    return [w["code"] for w in ws]


def test_healthy_run_has_no_warnings():
    assert rules.check_run(ctx()) == []


def test_ollama_down_is_only_warning_and_offers_start():
    ws = rules.check_run(ctx(ollama_up=False))
    assert codes(ws) == ["OLLAMA_DOWN"] and ws[0]["level"] == "error" and ws[0]["fix"] == {"kind": "start_ollama"}


def test_model_missing_and_embed_rules():
    assert codes(rules.check_run(ctx(llm="nope"))) == ["MODEL_MISSING"]
    assert codes(rules.check_run(ctx(llm=""))) == ["MODEL_MISSING"]
    assert "EMBED_MODEL_NOT_SET" in codes(rules.check_run(ctx(mode="rag")))
    assert "EMBED_MODEL_NOT_SET" in codes(rules.check_run(ctx(mode="hybrid")))
    assert "EMBED_MODEL_NOT_SET" not in codes(rules.check_run(ctx(mode="rag", embed="bge-m3")))
    assert codes(rules.check_run(ctx(mode="rag_only", llm="", embed="bge-m3"))) == []        # без LLM — не нужна
    assert codes(rules.check_run(ctx(llm_final="ghost"))) == ["MODEL_MISSING"]


def test_ctx_greater_than_model_max_offers_fix():
    ws = rules.check_run(ctx(params={**P.DEFAULTS, "num_ctx": 100_000}))
    w = next(w for w in ws if w["code"] == "CTX_GT_MODEL_MAX")
    assert w["params"]["max"] == 40960 and w["fix"] == {"kind": "set_param", "key": "num_ctx", "value": 40960}


def test_vram_rules_and_context_fix():
    m = qwen8b()
    tight = rules.check_run(ctx(estimate=vram.estimate(m, 8192, available_mb=7015)))
    assert codes(tight) == ["VRAM_TIGHT"] and tight[0]["level"] == "warn"
    red_est = vram.estimate(m, 16384, available_mb=7015)
    red = rules.check_run(ctx(params={**P.DEFAULTS, "num_ctx": 16384}, estimate=red_est))
    assert "VRAM_EXCEEDED" in codes(red)
    fix = next(w for w in red if w["code"] == "VRAM_EXCEEDED")["fix"]
    assert fix["kind"] == "set_param" and fix["key"] == "num_ctx" and fix["value"] % 1024 == 0 and 2048 <= fix["value"] < 16384
    assert vram.estimate(m, fix["value"], available_mb=7015).level in ("green", "yellow")   # предложенный контекст реально влезает
    assert vram.estimate(m, fix["value"], available_mb=7015).level == "green"       # на 8 ГБ «зелёный» есть при небольшом контексте
    est12 = vram.estimate(m, 40960, available_mb=11320)
    f12 = rules._ctx_fix(est12, 40960)
    assert f12 and vram.estimate(m, f12["value"], available_mb=11320).level == "green"   # на 12 ГБ — зелёный


def test_no_vram_fix_when_weights_alone_do_not_fit():
    big = parse_model({"name": "big", "size": 20 * GIB}, sample("ollama_show_qwen3.json"))
    e = vram.estimate(big, 8192, available_mb=7015)
    ws = rules.check_run(ctx(models={"big": big}, llm="big", estimate=e))
    w = next(w for w in ws if w["code"] == "VRAM_EXCEEDED")
    assert "fix" not in w                                              # уменьшением контекста не спасти


def test_gpu_unknown_info():
    ws = rules.check_run(ctx(gpu_known=False, estimate=None))
    assert codes(ws) == ["GPU_UNKNOWN"] and ws[0]["level"] == "info"


def test_model_on_cpu_from_ps_sample():
    ws = rules.check_run(ctx(ps=sample("ollama_ps_partial_cpu.json")["models"]))
    w = next(w for w in ws if w["code"] == "MODEL_ON_CPU")
    assert w["params"]["percent"] == 67 and w["fix"] == {"kind": "unload_models"}
    assert "MODEL_ON_CPU" not in codes(rules.check_run(ctx(ps=sample("ollama_ps_gpu.json")["models"])))


def test_estimate_vs_fact_discrepancy_only_for_same_context():
    m = qwen8b()
    est = vram.estimate(m, 8192, available_mb=11320)                       # ≈ 6.7 ГБ
    far = {"name": "qwen3:8b", "size": 12_000_000_000, "size_vram": 12_000_000_000, "context_length": 8192}
    ws = rules.check_run(ctx(estimate=est, ps=[far]))
    w = next(w for w in ws if w["code"] == "VRAM_ESTIMATE_OFF")
    assert w["level"] == "info" and w["params"]["diff"] < -30
    assert "VRAM_ESTIMATE_OFF" not in codes(rules.check_run(ctx(estimate=est, ps=[{**far, "context_length": 4096}])))   # другой контекст
    close = {**far, "size": int(est.total_gb * GIB), "size_vram": int(est.total_gb * GIB)}
    assert "VRAM_ESTIMATE_OFF" not in codes(rules.check_run(ctx(estimate=est, ps=[close])))


def test_think_and_parallel_info():
    ws = rules.check_run(ctx(params={**P.DEFAULTS, "think": True}, parallel=3))
    assert {"THINK_ON_SLOW", "PARALLEL_NO_EFFECT"} <= set(codes(ws))
    assert all(w["level"] == "info" for w in ws if w["code"] in ("THINK_ON_SLOW", "PARALLEL_NO_EFFECT"))


def test_window_budget_rules():
    ok = rules.check_run(ctx(window={"size": 10000, "unit": "chars"}))
    assert "WINDOW_GT_CTX" not in codes(ok)                            # 10000/3 + 250 + 1200 = 4783 < 8192
    warn = rules.check_run(ctx(window={"size": 21000, "unit": "chars"}))
    w = next(w for w in warn if w["code"] == "WINDOW_GT_CTX")
    assert w["level"] == "warn" and w["params"]["over"] > 0              # окно влезает, а с ответом — нет
    err = rules.check_run(ctx(window={"size": 9000, "unit": "tokens"}))
    assert next(w for w in err if w["code"] == "WINDOW_GT_CTX")["level"] == "error"
    b = rules.window_budget({"size": 6000, "unit": "tokens"}, 8192, 1500, 3.0)
    assert b == {"window_tokens": 6000, "need": 6000 + 250 + 1500, "num_ctx": 8192, "over": -442}


def test_warnings_sorted_by_severity_and_catalog_complete():
    from app.core.warnings import CATALOG, make
    ws = rules.check_run(ctx(llm="nope", params={**P.DEFAULTS, "think": True}))
    assert [w["level"] for w in ws] == sorted((w["level"] for w in ws), key=["error", "warn", "info"].index)
    base_codes = {"OLLAMA_DOWN", "MODEL_MISSING", "WINDOW_GT_CTX", "PROMPT_TRUNCATED", "CTX_GT_MODEL_MAX", "VRAM_TIGHT",
                "VRAM_EXCEEDED", "MODEL_ON_CPU", "GPU_UNKNOWN", "EMBED_MODEL_NOT_SET", "EMBED_CHUNK_TOO_LONG",
                "EMBED_ENGLISH_ONLY", "INDEX_STALE", "NO_PAGE_MARKERS", "MD_NEWER_THAN_SRC", "SRC_CHANGED",
                "DOCLING_MISSING", "DOCLING_MODELS_MISSING", "OCR_LANG_MISSING", "DOCLING_NO_GPU", "VRAM_SHARED",
                "PAGES_EMPTY", "THINK_ON_SLOW", "PARALLEL_NO_EFFECT", "DISK_LOW"}
    assert base_codes <= set(CATALOG)                                    # все основные коды каталога заведены
    with pytest.raises(KeyError):
        make("NO_SUCH_CODE")


# ----------------------------------- сервис ---------------------------------------
@pytest.fixture
def svc_env(tmp_path, fake_ollama):
    from app.core.db import Database
    settings = SettingsStore(Database(tmp_path / "s.db"), overrides={"ollama.url": fake_ollama})
    return OllamaService(settings, gpu_query=lambda: asyncio.sleep(0, G.GpuResult("not_found")))


async def test_service_status_connected_and_down(svc_env):
    st = await svc_env.status()
    assert st["state"] == "connected" and st["version"] == "0.0.0-fake"
    svc_env.settings.overrides["ollama.url"] = "http://127.0.0.1:1"
    st = await svc_env.status()
    assert st["state"] in ("down", "not_found") and st["error"]
    await svc_env.aclose()


async def test_service_state_not_found_vs_down(svc_env, monkeypatch):
    svc_env.settings.overrides["ollama.url"] = "http://127.0.0.1:1"
    monkeypatch.setattr(svc_env, "find_exe", lambda **k: None)
    assert (await svc_env.status())["state"] == "not_found"
    monkeypatch.setattr(svc_env, "find_exe", lambda **k: "/usr/bin/ollama")
    st = await svc_env.status()
    assert st["state"] == "down" and st["can_start"] is True
    await svc_env.aclose()


def test_find_exe_priority(svc_env, tmp_path):
    exe = tmp_path / "myollama.exe"
    exe.write_text("x")
    svc_env.settings.overrides["ollama.exe"] = str(exe)
    assert svc_env.find_exe() == str(exe)
    svc_env.settings.overrides["ollama.exe"] = str(tmp_path / "missing.exe")
    assert svc_env.find_exe() is None                                   # заданный путь неверен — не подменяем «умно»
    svc_env.settings.overrides["ollama.exe"] = ""
    assert svc_env.find_exe(which=lambda n: "/opt/ollama") == "/opt/ollama"


def test_server_env_contains_host_utf8_and_selected_vars(svc_env):
    svc_env.settings.overrides["ollama.url"] = "http://127.0.0.1:12345"
    svc_env.settings.overrides["ollama.server_env"] = {"OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "q8_0"}
    env = svc_env.server_env()
    assert env["OLLAMA_HOST"] == "127.0.0.1:12345" and env["OLLAMA_FLASH_ATTENTION"] == "1"
    assert env["OLLAMA_KV_CACHE_TYPE"] == "q8_0" and env["PYTHONUTF8"] == "1"


@pytest.mark.skipif(sys.platform == "win32", reason="обёртка — shell-скрипт")
async def test_service_start_and_stop_server_with_stub_exe(svc_env, tmp_path):
    """`ollama serve` подменён скриптом, который поднимает заглушку на порту из OLLAMA_HOST и проверяет переменные окружения."""
    from conftest import free_port
    port = free_port()
    marker = tmp_path / "env.txt"
    exe = tmp_path / "ollama"
    exe.write_text(f'#!/bin/sh\n[ "$1" = "serve" ] || exit 9\necho "$OLLAMA_FLASH_ATTENTION|$OLLAMA_HOST" > {marker}\n'
                   f'exec {sys.executable} {ROOT / "tools" / "fake_ollama.py"} --port "${{OLLAMA_HOST##*:}}"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    svc_env.settings.overrides.update({"ollama.url": f"http://127.0.0.1:{port}", "ollama.exe": str(exe),
                                       "ollama.server_env": {"OLLAMA_FLASH_ATTENTION": "1"}})
    assert (await svc_env.status())["state"] == "down"
    st = await svc_env.start_server(wait_s=15)
    assert st["state"] == "connected" and svc_env.started_by_app
    assert marker.read_text().strip() == f"1|127.0.0.1:{port}"
    assert (await svc_env.start_server())["state"] == "connected"        # уже работает — просто статус
    assert await svc_env.stop_server() is True and not svc_env.started_by_app
    await asyncio.sleep(0.3)
    assert (await svc_env.status())["state"] == "down"
    await svc_env.aclose()


@pytest.mark.skipif(sys.platform == "win32", reason="shell-скрипт")
async def test_service_start_failures(svc_env, tmp_path):
    svc_env.settings.overrides.update({"ollama.url": "http://127.0.0.1:1", "ollama.exe": ""})
    svc_env.find_exe = lambda **k: None
    with pytest.raises(OllamaError) as e:
        await svc_env.start_server()
    assert e.value.code == "exe_not_found"
    bad = tmp_path / "ollama"
    bad.write_text("#!/bin/sh\nexit 3\n")
    bad.chmod(0o755)
    svc_env.find_exe = lambda **k: str(bad)
    with pytest.raises(OllamaError) as e:
        await svc_env.start_server(wait_s=5)
    assert e.value.code == "exited" and "3" in str(e.value) and not svc_env.started_by_app
    await svc_env.aclose()


async def test_service_available_vram_uses_gpu_index_and_manual(svc_env):
    two = G.GpuResult("ok", G.parse_query_csv((SAMPLES / "nvidia_smi_two_gpus.csv").read_text()))
    svc_env._gpu_query = lambda: asyncio.sleep(0, two)
    avail, _ = await svc_env.available_vram_mb(ps=[])
    assert avail == 7015
    svc_env.settings.overrides["gpu.index"] = 1
    svc_env._gpu_cache = None
    assert (await svc_env.available_vram_mb(ps=[]))[0] == 11320
    svc_env._gpu_query = lambda: asyncio.sleep(0, G.GpuResult("not_found"))
    svc_env._gpu_cache = None
    svc_env.settings.overrides["gpu.manual_vram_gb"] = 8
    assert (await svc_env.available_vram_mb(ps=[]))[0] == 8192
    await svc_env.aclose()


async def test_ollama_serve_breaks_away_from_job_only_when_it_must_survive(svc_env, tmp_path, monkeypatch):
    """Если «Останавливать Ollama при выходе» выключено, сервер запускается вне задания «убить всех при выходе»."""
    import app.ollama.service as svc_mod
    seen = []

    class FakeProc:
        returncode = None
        pid = 1

        def poll(self): return None

    def fake_popen(cmd, **kw):
        seen.append(kw)
        if seen[-1].get("fail_breakaway") or len(seen) == 1 and BREAKAWAY_DENIED[0]:
            raise OSError("access denied")
        return FakeProc()

    BREAKAWAY_DENIED = [False]
    monkeypatch.setattr(svc_mod.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(svc_mod.platform_win, "hidden_popen_kwargs", lambda breakaway=False: {"creationflags": 1 if breakaway else 0})
    exe = tmp_path / "ollama"
    exe.write_text("x")
    svc_env.settings.overrides.update({"ollama.url": "http://127.0.0.1:1", "ollama.exe": str(exe), "ollama.stop_on_exit": False})

    async def never_up():
        return {"state": "down", "url": "", "exe": str(exe), "started_by_app": False, "can_start": True}

    monkeypatch.setattr(svc_env, "status", never_up)
    with pytest.raises(OllamaError):
        await svc_env.start_server(wait_s=0.3)
    assert seen[0]["creationflags"] == 1 and seen[0]["cwd"]                    # вне задания; рабочая папка — не папка программы
    svc_env._proc = None
    seen.clear()
    BREAKAWAY_DENIED[0] = True                                                  # система запретила выход из задания → запасной вариант
    with pytest.raises(OllamaError):
        await svc_env.start_server(wait_s=0.3)
    assert [k["creationflags"] for k in seen] == [1, 0]
    svc_env._proc = None
    seen.clear()
    BREAKAWAY_DENIED[0] = False
    svc_env.settings.overrides["ollama.stop_on_exit"] = True
    with pytest.raises(OllamaError):
        await svc_env.start_server(wait_s=0.3)
    assert seen[0]["creationflags"] == 0                                        # по умолчанию сервер умирает вместе с программой
    await svc_env.aclose()

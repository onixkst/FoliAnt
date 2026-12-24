"""Движок задач: жизненный цикл, очередь, пауза, отмена, продолжение, ошибки шагов."""
from __future__ import annotations

import asyncio

import pytest

from app.core.tasks import TaskContext, TaskError, TaskKind
from app.demo.task import KIND as DEMO


async def wait_state(engine, tid, states, timeout=5.0):
    states = {states} if isinstance(states, str) else set(states)
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        v = engine.get(tid)
        if v["state"] in states:
            return v
        await asyncio.sleep(0.01)
    raise AssertionError(f"state {states} not reached: {engine.get(tid)['state']}")


@pytest.fixture
async def eng(engine):
    engine.register(DEMO)
    await engine.start()
    yield engine
    await engine.stop()


def demo(eng, **params):
    base = {"steps": 6, "step_seconds": 0.01, "seed": 1, "found_every": 2}
    return eng.create("demo.fake", {**base, **params})["id"]


async def test_full_lifecycle(eng):
    tid = demo(eng, fail_steps=[3], warn_steps=[2])
    v = await wait_state(eng, tid, "done")
    assert v["progress"]["done"] == 6 and v["progress"]["total"] == 6
    assert v["counters"]["found"] >= 1
    assert [e["key"] for e in v["errors"]] == ["3"] and v["warnings"][0]["code"] == "DEMO_NOTICE"
    assert v["eta"]["elapsed"] > 0 and v["finished"] is not None
    assert len(eng.steps(tid)) == 6                      # длительность каждого шага сохранена
    assert any("step 1/6 done" in r["message"] for r in eng.log_tail(tid))


async def test_failed_task_records_error_and_traceback(eng):
    tid = demo(eng, crash_at=2)
    v = await wait_state(eng, tid, "failed")
    assert "demo crash at step 2" in v["error"]
    assert any(r["level"] == "error" and "Traceback" in r["message"] for r in eng.log_tail(tid))


async def test_only_one_heavy_task_at_a_time(eng):
    a = demo(eng, steps=20, step_seconds=0.02)
    b = demo(eng)
    await asyncio.sleep(0.05)
    assert eng.get(a)["state"] == "running" and eng.get(b)["state"] == "queued"
    reason = eng.get(b)["queue_reason"]
    assert reason["code"] == "busy" and reason["task_id"] == a and reason["position"] == 1
    await wait_state(eng, b, "done", timeout=10)
    assert eng.get(a)["state"] == "done"


async def test_light_task_bypasses_queue(eng):
    async def light(ctx):
        await asyncio.sleep(0)

    eng.register(TaskKind("light", light, heavy=False))
    a = demo(eng, steps=30, step_seconds=0.05)
    await asyncio.sleep(0.05)
    tid = eng.create("light")["id"]
    await wait_state(eng, tid, "done", timeout=1)
    assert eng.get(a)["state"] == "running"


async def test_pause_waits_for_step_boundary_then_resume(eng):
    tid = demo(eng, steps=30, step_seconds=0.03)
    await asyncio.sleep(0.1)
    v = eng.pause(tid)
    assert v["pausing"] is True and v["state"] == "running"
    v = await wait_state(eng, tid, "paused")
    elapsed1 = v["eta"]["elapsed"]
    done1 = v["progress"]["done"]
    await asyncio.sleep(0.3)                             # на паузе ничего не происходит, время заморожено
    v = eng.get(tid)
    assert v["progress"]["done"] == done1 and v["eta"]["elapsed"] == pytest.approx(elapsed1, abs=0.01)
    eng.resume(tid)
    v = await wait_state(eng, tid, "done", timeout=10)
    assert v["progress"]["done"] == 30
    assert v["eta"]["elapsed"] < 5                       # пауза 0.3 с не раздула итоговое время сверх нормы


async def test_resume_cancels_pending_pause_request(eng):
    tid = demo(eng, steps=30, step_seconds=0.03)
    await asyncio.sleep(0.05)
    eng.pause(tid)
    v = eng.resume(tid)
    assert v["pausing"] is False
    await asyncio.sleep(0.2)
    assert eng.get(tid)["state"] == "running"
    eng.cancel(tid)
    await wait_state(eng, tid, "canceled")


async def test_cancel_running_and_paused(eng):
    a = demo(eng, steps=50, step_seconds=0.05)
    await asyncio.sleep(0.1)
    v = eng.cancel(a)
    assert v["state"] == "cancelling"
    v = await wait_state(eng, a, "canceled")
    assert v["progress"]["done"] < 50

    b = demo(eng, steps=50, step_seconds=0.05)
    await asyncio.sleep(0.1)
    eng.pause(b)
    await wait_state(eng, b, "paused")
    eng.cancel(b)
    await wait_state(eng, b, "canceled")


async def test_cancel_queued_task(eng):
    a = demo(eng, steps=50, step_seconds=0.05)
    b = demo(eng)
    await asyncio.sleep(0.05)
    assert eng.cancel(b)["state"] == "canceled"
    eng.cancel(a)
    await wait_state(eng, a, "canceled")


async def test_cancel_right_after_create_never_runs_runner(eng):
    ran = []

    async def runner(ctx):
        ran.append(1)

    eng.register(TaskKind("x", runner))
    tid = eng.create("x")["id"]
    eng.cancel(tid)
    await asyncio.sleep(0.1)
    assert ran == [] and eng.get(tid)["state"] == "canceled"


async def test_invalid_commands(eng):
    tid = demo(eng)
    await wait_state(eng, tid, "done")
    for fn in (eng.pause, eng.resume, eng.cancel):
        with pytest.raises(TaskError) as e:
            fn(tid)
        assert e.value.code == "bad_state"
    with pytest.raises(TaskError) as e:
        eng.get("nope")
    assert e.value.code == "not_found"
    with pytest.raises(TaskError):
        eng.create("unknown.kind")


async def test_retry_creates_new_task_with_same_params(eng):
    a = demo(eng, steps=3)
    await wait_state(eng, a, "done")
    b = eng.retry(a)
    assert b["id"] != a and b["params"]["steps"] == 3 and b["parent_id"] == a
    await wait_state(eng, b["id"], "done")


async def test_retry_failed_only_reruns_failed_steps(eng):
    a = demo(eng, steps=5, fail_steps=[2, 4])
    v = await wait_state(eng, a, "done")
    assert len(v["errors"]) == 2
    b = eng.retry_failed(a)
    assert b["params"]["only_keys"] == ["2", "4"]
    v = await wait_state(eng, b["id"], "done")
    assert v["progress"]["done"] == 5                    # прогресс полный: остальные шаги пропущены
    assert len(eng.steps(b["id"])) == 2                  # реально выполнены только 2 ошибочных шага
    assert [e["key"] for e in v["errors"]] == ["2", "4"]  # (в демо они падают детерминированно)


async def test_retry_failed_requires_errors(eng):
    a = demo(eng, steps=2, fail_steps=[])
    await wait_state(eng, a, "done")
    with pytest.raises(TaskError) as e:
        eng.retry_failed(a)
    assert e.value.code == "no_errors"


async def test_interrupted_on_stop_and_continue_from_checkpoints(tmp_path):
    from app.core.db import Database
    from app.core.events import EventBus
    from app.core.settings import SettingsStore
    from app.core.tasks import TaskManager

    db = Database(tmp_path / "r.db")
    bus = EventBus()
    m1 = TaskManager(db, bus, SettingsStore(db, bus), tmp_path / "logs")
    m1.register(DEMO)
    await m1.start()
    tid = m1.create("demo.fake", {"steps": 40, "step_seconds": 0.02, "seed": 1})["id"]
    await asyncio.sleep(0.35)
    done_before = m1.get(tid)["progress"]["done"]
    assert 0 < done_before < 40
    await m1.stop()                                       # «закрытие программы»
    v = m1.get(tid)
    assert v["state"] == "interrupted" and v["error"] == "code:app_closed"
    prior = v["eta"]["elapsed"]
    assert prior > 0
    saved = len(m1.db.query("SELECT 1 FROM task_checkpoints WHERE task_id=?", (tid,)))
    assert saved >= done_before - 1

    # новый запуск программы на той же БД
    m2 = TaskManager(db, EventBus(), SettingsStore(db, EventBus()), tmp_path / "logs")
    m2.register(DEMO)
    await m2.start()
    cont = m2.continue_task(tid)
    assert cont["id"] == tid
    v = await wait_state(m2, tid, "done", timeout=15)
    assert v["progress"]["done"] == 40
    executed = [r for r in m2.log_tail(tid, limit=1000) if "done" in r["message"] and r["message"].startswith("step")]
    assert len(executed) == 40                            # каждый шаг выполнен ровно один раз (до+после)
    assert v["eta"]["elapsed"] > prior                      # время предыдущего запуска учтено в итоге
    await m2.stop()


async def test_crash_recovery_marks_leftover_tasks_interrupted(tmp_path):
    from app.core.db import Database
    from app.core.events import EventBus
    from app.core.settings import SettingsStore
    from app.core.tasks import TaskManager

    db = Database(tmp_path / "c.db")
    db.execute("INSERT INTO tasks(id,kind,title,state,created) VALUES('t1','demo.fake','x','running',1)")
    db.execute("INSERT INTO tasks(id,kind,title,state,created) VALUES('t2','demo.fake','x','queued',2)")
    m = TaskManager(db, EventBus(), SettingsStore(db, EventBus()), None)
    await m.start()
    assert {m.get("t1")["state"], m.get("t2")["state"]} == {"interrupted"}
    await m.stop()


async def test_continue_rejects_non_interrupted(eng):
    a = demo(eng, steps=2)
    await wait_state(eng, a, "done")
    with pytest.raises(TaskError) as e:
        eng.continue_task(a)
    assert e.value.code == "bad_state"


async def test_events_are_published_in_order(eng):
    sub = eng.bus.subscribe()
    tid = demo(eng, steps=3)
    await wait_state(eng, tid, "done")
    await asyncio.sleep(0.05)
    types = []
    while not sub.queue.empty():
        types.append(sub.queue.get_nowait()["type"])
    assert types[0] == "task.created"
    assert "task.progress" in types and "task.log" in types and "task.item" in types
    assert types.index("task.created") < types.index("task.state")


async def test_progress_events_are_throttled(eng):
    sub = eng.bus.subscribe()

    async def burst(ctx: TaskContext):
        ctx.set_total(1000)
        for _ in range(1000):
            ctx.advance(1)

    eng.register(TaskKind("burst", burst))
    tid = eng.create("burst")["id"]
    await wait_state(eng, tid, "done")
    n = 0
    last = None
    while not sub.queue.empty():
        ev = sub.queue.get_nowait()
        if ev["type"] == "task.progress":
            n += 1
            last = ev["data"]["progress"]["done"]
    assert n < 200 and last == 1000                       # не 1000 событий, но финальное значение доставлено


async def test_task_log_is_mirrored_to_file(eng, tmp_path):
    tid = demo(eng, steps=2)
    await wait_state(eng, tid, "done")
    text = (tmp_path / "logs" / f"{tid}.log").read_text(encoding="utf-8")
    assert "demo task started" in text


async def test_eta_window_comes_from_settings(eng):
    eng.settings.set_many({"tasks.eta_window": 4})
    tid = demo(eng, steps=2)
    v = await wait_state(eng, tid, "done")
    assert v["eta"]["steps"] == 2

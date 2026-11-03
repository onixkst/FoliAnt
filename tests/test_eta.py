"""ETA (п. 4.2): скользящее среднее, взвешивание, паузы, пересчёт при смене объёма."""
from __future__ import annotations

import pytest

from app.core.eta import EtaEstimator


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


@pytest.fixture
def clock():
    return Clock()


def test_no_data_means_no_estimate(clock):
    e = EtaEstimator(clock=clock)
    e.set_total(10)
    e.start()
    clock.advance(5)
    s = e.snapshot()
    assert s.remaining is None and s.total is None
    assert s.elapsed == pytest.approx(5)


def test_uniform_steps(clock):
    e = EtaEstimator(clock=clock)
    e.set_total(10)
    e.start()
    for _ in range(4):
        clock.advance(2)
        e.step(1)
    s = e.snapshot()
    assert s.remaining == pytest.approx(12)           # 6 шагов по 2 с
    assert s.total == pytest.approx(20)
    assert s.elapsed == pytest.approx(8)


def test_refining_flag_for_first_three_steps(clock):
    e = EtaEstimator(clock=clock)
    e.set_total(20)
    e.start()
    flags = []
    for _ in range(5):
        clock.advance(1)
        e.step(1)
        flags.append(e.snapshot().refining)
    assert flags == [True, True, True, False, False]


def test_sliding_window_forgets_old_speed(clock):
    e = EtaEstimator(window=3, clock=clock)
    e.set_total(100)
    e.start()
    for _ in range(5):          # медленно: 10 с/шаг
        clock.advance(10)
        e.step(1)
    for _ in range(3):          # затем быстро: 1 с/шаг
        clock.advance(1)
        e.step(1)
    assert e.rate() == pytest.approx(1.0)               # в окне только быстрые шаги
    assert e.remaining() == pytest.approx(92)


def test_weighted_by_volume_short_tail_does_not_distort(clock):
    e = EtaEstimator(window=10, clock=clock)
    e.set_total(10_000 + 10_000 + 10_000 + 100)
    e.start()
    for _ in range(3):
        clock.advance(10)       # окна по 10000 символов — 10 с, скорость 1000 симв/с
        e.step(10_000)
    clock.advance(0.1)          # короткий кусок 100 символов — 0.1 с
    e.step(100)
    # без взвешивания среднее время шага было бы (30+0.1)/4≈7.5 с; с весом скорость остаётся ≈1000
    assert e.rate() == pytest.approx(1000, rel=0.01)
    assert e.remaining() == pytest.approx(0.0)


def test_pause_is_excluded_from_elapsed_and_step_time(clock):
    e = EtaEstimator(clock=clock)
    e.set_total(4)
    e.start()
    clock.advance(2)
    e.step(1)
    clock.advance(1)
    e.pause()
    clock.advance(600)          # 10 минут паузы
    assert e.snapshot().elapsed == pytest.approx(3)     # «прошло» заморожено
    rem_during_pause = e.remaining()
    clock.advance(30)
    assert e.remaining() == rem_during_pause             # «осталось» не меняется
    e.resume()
    clock.advance(1)
    e.step(1)                    # шаг занял 1+1=2 с активного времени, а не 602
    assert e.rate() == pytest.approx(0.5)
    assert e.snapshot().elapsed == pytest.approx(4)


def test_set_total_recalculates_on_file_change(clock):
    e = EtaEstimator(clock=clock)
    e.set_total(5)
    e.start()
    for _ in range(3):
        clock.advance(2)
        e.step(1)
    assert e.remaining() == pytest.approx(4)
    e.set_total(11)              # открыт следующий файл: добавилось 6 страниц
    assert e.remaining() == pytest.approx(16)


def test_skipped_work_does_not_change_speed(clock):
    e = EtaEstimator(clock=clock)
    e.set_total(10)
    e.start()
    e.add_done(4)                # 4 шага уже выполнены ранее (продолжение)
    clock.advance(2)
    e.step(1)
    assert e.rate() == pytest.approx(0.5)
    assert e.remaining() == pytest.approx(10)            # 5 осталось × 2 с


def test_finish_freezes_total_time(clock):
    e = EtaEstimator(clock=clock)
    e.set_total(2)
    e.start()
    clock.advance(3)
    e.step(1)
    clock.advance(3)
    e.step(1)
    total = e.finish()
    clock.advance(100)
    s = e.snapshot()
    assert total == pytest.approx(6) and s.elapsed == pytest.approx(6)
    assert s.remaining == 0 and s.total == pytest.approx(6) and not s.refining


def test_carry_adds_previous_runs(clock):
    e = EtaEstimator(clock=clock, carry=100)
    e.set_total(2)
    e.start()
    clock.advance(5)
    assert e.elapsed() == pytest.approx(105)
    e.step(1)
    assert e.rate() == pytest.approx(0.2)                # carry не попадает в длительность шага

"""Оценка времени (ETA) по п. 4.2 ТЗ.

Модель: каждый завершённый шаг имеет вес (объём работы: символы окна, страницы…)
и длительность в секундах. Скорость = сумма весов / сумма секунд по последним N
шагам (взвешенное скользящее среднее — короткий последний кусок не искажает
оценку). Осталось = оставшийся вес / скорость.

* пока завершено не больше `warmup` шагов (по умолчанию 3), оценка помечается
  `refining` («≈ уточняется»); при N >= warmup скользящее и кумулятивное среднее на
  этом отрезке совпадают по построению;
* время паузы не входит ни в «прошло», ни в длительность шагов;
* общий объём можно менять на ходу (`set_total`), например при смене файла.
"""
from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass


@dataclass
class EtaSnapshot:
    elapsed: float                  # активное время, с (без пауз)
    remaining: float | None         # осталось, с (None — пока нет данных)
    total: float | None             # прошло + осталось (оценка) либо итоговое время
    refining: bool                  # «≈ уточняется»
    rate: float | None              # вес/с
    steps: int                      # завершено измеренных шагов

    def to_dict(self) -> dict:
        return asdict(self)


class EtaEstimator:
    def __init__(self, window: int = 10, warmup: int = 3, clock: Callable[[], float] = time.monotonic,
                 carry: float = 0.0):
        self.carry = max(0.0, float(carry))   # активное время предыдущих запусков (после «продолжить»)
        self.window = max(1, int(window))
        self.warmup = max(0, int(warmup))
        self._clock = clock
        self._samples: deque[tuple[float, float]] = deque(maxlen=self.window)
        self._steps = 0
        self.total_weight: float | None = None
        self.done_weight = 0.0
        self._started_at: float | None = None
        self._paused_at: float | None = None
        self._paused_total = 0.0
        self._finished_active: float | None = None
        self._last_step_active = self.carry

    # --- управление временем ---------------------------------------------
    def start(self) -> None:
        if self._started_at is None:
            self._started_at = self._clock()

    def pause(self) -> None:
        if self._started_at is not None and self._paused_at is None and self._finished_active is None:
            self._paused_at = self._clock()

    def resume(self) -> None:
        if self._paused_at is not None:
            self._paused_total += self._clock() - self._paused_at
            self._paused_at = None

    def finish(self) -> float:
        """Зафиксировать итоговое активное время."""
        if self._finished_active is None:
            self._finished_active = self.elapsed()
        return self._finished_active

    @property
    def paused(self) -> bool:
        return self._paused_at is not None

    def elapsed(self) -> float:
        """Активное время с момента старта, без пауз."""
        if self._finished_active is not None:
            return self._finished_active
        if self._started_at is None:
            return self.carry
        now = self._paused_at if self._paused_at is not None else self._clock()
        return self.carry + max(0.0, now - self._started_at - self._paused_total)

    # --- объём работы -----------------------------------------------------
    def set_total(self, total_weight: float | None) -> None:
        self.total_weight = None if total_weight is None else max(0.0, float(total_weight))

    def add_done(self, weight: float) -> None:
        """Работа выполнена без измерения времени (пропуск, возобновление)."""
        self.done_weight += max(0.0, float(weight))

    def step(self, weight: float, seconds: float | None = None) -> float:
        """Шаг завершён. `seconds` по умолчанию — активное время с прошлого шага. Возвращает длительность шага."""
        active = self.elapsed()
        if seconds is None:
            seconds = max(0.0, active - self._last_step_active)
        self._last_step_active = active
        weight = max(0.0, float(weight))
        self.done_weight += weight
        if weight > 0 and seconds >= 0:
            self._samples.append((weight, float(seconds)))
            self._steps += 1
        return float(seconds)

    # --- оценка -----------------------------------------------------------
    def rate(self) -> float | None:
        if not self._samples:
            return None
        w = sum(s[0] for s in self._samples)
        t = sum(s[1] for s in self._samples)
        if t <= 0 or w <= 0:
            return None
        return w / t

    def remaining(self) -> float | None:
        if self.total_weight is None:
            return None
        left = max(0.0, self.total_weight - self.done_weight)
        if left <= 0:
            return 0.0
        r = self.rate()
        return None if r is None else left / r

    def snapshot(self) -> EtaSnapshot:
        elapsed = self.elapsed()
        if self._finished_active is not None:
            return EtaSnapshot(elapsed, 0.0, elapsed, False, self.rate(), self._steps)
        rem = self.remaining()
        return EtaSnapshot(
            elapsed=elapsed,
            remaining=rem,
            total=None if rem is None else elapsed + rem,
            refining=self._steps <= self.warmup,
            rate=self.rate(),
            steps=self._steps,
        )

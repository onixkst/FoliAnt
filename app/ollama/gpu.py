"""Видеокарта через `nvidia-smi` (п. 5.5 ТЗ): имя, всего и свободно VRAM. Права администратора не нужны."""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from .. import platform_win

QUERY = "--query-gpu=name,memory.total,memory.free"
USAGE_QUERY = "--query-gpu=utilization.gpu,memory.used"
WINDOWS_PATHS = (r"C:\Windows\System32\nvidia-smi.exe", r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe")


@dataclass
class GpuInfo:
    index: int
    name: str
    total_mb: int
    free_mb: int

    @property
    def used_mb(self) -> int:
        return max(0, self.total_mb - self.free_mb)


@dataclass
class GpuResult:
    state: str                    # ok | not_found | failed
    gpus: list[GpuInfo] = field(default_factory=list)
    message: str = ""

    def to_dict(self) -> dict:
        return {"state": self.state, "message": self.message, "gpus": [{**asdict(g), "used_mb": g.used_mb} for g in self.gpus]}


def parse_query_csv(text: str) -> list[GpuInfo]:
    """`name, memory.total, memory.free` (noheader, nounits). Имя может содержать запятые — берём числа с конца."""
    gpus: list[GpuInfo] = []
    for i, line in enumerate(l for l in text.splitlines() if l.strip()):
        parts = [p.strip() for p in line.rsplit(",", 2)]
        if len(parts) != 3 or not (parts[1].isdigit() and parts[2].isdigit()):
            raise ValueError(f"не удалось разобрать строку nvidia-smi: {line!r}")
        gpus.append(GpuInfo(i, parts[0], int(parts[1]), int(parts[2])))
    return gpus


def find_nvidia_smi(which: Callable[[str], str | None] = shutil.which,
                    exists: Callable[[str], bool] = os.path.exists) -> str | None:
    exe = which("nvidia-smi")
    if exe:
        return exe
    if platform_win.is_windows():
        for p in WINDOWS_PATHS:
            if exists(p):
                return p
    return None


def query_gpus_sync(*, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
                    exe: str | None = None, timeout: float = 10.0) -> GpuResult:
    exe = exe or find_nvidia_smi()
    if not exe:
        return GpuResult("not_found", message="nvidia-smi не найден")
    kw = {"creationflags": platform_win.CREATE_NO_WINDOW} if platform_win.is_windows() else {}
    try:
        r = runner([exe, QUERY, "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=timeout,
                   encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, **kw)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return GpuResult("failed", message=f"{type(exc).__name__}: {exc}")
    if r.returncode != 0:
        return GpuResult("failed", message=((r.stdout or "") + (r.stderr or "")).strip()[:300])
    try:
        gpus = parse_query_csv(r.stdout)
    except ValueError as exc:
        return GpuResult("failed", message=str(exc))
    if not gpus:
        return GpuResult("failed", message="nvidia-smi не вернул ни одной карты")
    return GpuResult("ok", gpus)


async def query_gpus(**kw) -> GpuResult:
    return await asyncio.to_thread(query_gpus_sync, **kw)


def read_usage_sync(*, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
                    exe: str | None = None, index: int = 0) -> dict[str, int] | None:
    """Загрузка GPU и занятая VRAM для метрик карточки задачи (None — недоступно)."""
    exe = exe or find_nvidia_smi()
    if not exe:
        return None
    try:
        r = runner([exe, USAGE_QUERY, "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5,
                   encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
        row = [x.strip() for x in r.stdout.splitlines()[index].split(",")]
        return {"gpu_util": int(row[0]), "vram_used_mb": int(row[1])}
    except (OSError, subprocess.TimeoutExpired, IndexError, ValueError):
        return None

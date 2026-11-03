"""Конфигурация запуска и константы (значения, которых нет в ТЗ, собраны здесь)."""
from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# --- Константы движка задач -------------------------------------------------
TICK_S = 1.0                    # период «тика» (elapsed/ETA) для идущих задач
PROGRESS_MIN_INTERVAL_S = 0.1   # троттлинг событий task.progress (<= 10/с на задачу)
STREAM_MIN_INTERVAL_S = 0.1     # троттлинг потока ответа модели
LOG_RING = 2000                 # строк лога задачи в памяти (на задачу)
STREAM_TAIL_CHARS = 4000        # сколько символов потока ответа модели хранить для UI
RECENT_MAX = 20                 # сколько последних путей помнить
FS_LIST_LIMIT = 5000            # максимум записей в одном листинге папки
SSE_QUEUE_SIZE = 2000           # очередь событий на одного клиента
SSE_PING_S = 15.0               # keep-alive комментарий в SSE
DEFAULT_IDLE_EXIT_S = 45.0      # автозавершение без клиентов (режим «браузер по умолчанию»)

COOKIE_NAME = "doclens_session"
TOKEN_HEADER = "x-doclens-token"


@dataclass
class AppConfig:
    """Параметры одного запуска сервера."""

    data_dir: Path
    root: Path = PROJECT_ROOT
    demo: bool = False
    dev: bool = False
    host: str = "127.0.0.1"          # менять нельзя: сервер слушает только loopback
    port: int = 0                    # 0 = выбрать свободный
    token: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    window_mode: str = "none"        # none | pywebview | app | browser (заполняет запуск)
    idle_exit_s: float = 0.0         # 0 = не завершаться из-за отсутствия клиентов
    instance_id: str = field(default_factory=lambda: secrets.token_hex(6))

    @property
    def static_dir(self) -> Path:
        return self.root / "static"

    @property
    def i18n_dir(self) -> Path:
        return self.root / "i18n"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.logs_dir, self.data_dir / "exports", self.data_dir / "profiles"):
            d.mkdir(parents=True, exist_ok=True)

"""Контейнер сервисов приложения (создаётся в lifespan, доступен как `app.state.svc`)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .config import AppConfig
from .core.db import Database
from .core.events import EventBus
from .core.settings import SettingsStore
from .core.tasks import TaskManager
from .docling.service import DoclingService
from .ollama.service import OllamaService


@dataclass
class Services:
    cfg: AppConfig
    db: Database
    bus: EventBus
    settings: SettingsStore
    tasks: TaskManager
    ollama: OllamaService
    docling: DoclingService
    demo: Any = None                         # DemoRuntime | None
    ui_activity: dict = field(default_factory=dict)

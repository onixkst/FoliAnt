"""Выбор способа показа окна: pywebview → Edge/Chrome `--app` → браузер по умолчанию."""
from __future__ import annotations

import logging
import subprocess
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path

from . import APP_NAME, platform_win
from .config import DEFAULT_IDLE_EXIT_S, AppConfig
from .desktop import run_webview
from .window import WindowControl

log = logging.getLogger("foliant.launcher")
MODES = ("auto", "pywebview", "app", "browser")
QUICK_EXIT_S = 3.0   # если `--app`-процесс завершился быстрее, он передал окно другому экземпляру


def app_mode_command(browser_path: str, url: str, profile_dir: Path) -> list[str]:
    """Командная строка Edge/Chrome в режиме окна приложения (отдельный профиль → отдельный процесс)."""
    return [browser_path, f"--app={url}", f"--user-data-dir={profile_dir}", "--no-first-run",
            "--no-default-browser-check", "--window-size=1280,800"]


def open_window(url: str, cfg: AppConfig, requested: str = "auto", *,
                control: WindowControl | None = None, on_quit: Callable[[], None] | None = None,
                close_action: Callable[[], str] | None = None,
                run_pywebview: Callable[..., bool] = run_webview,
                popen: Callable[..., subprocess.Popen] = subprocess.Popen,
                open_browser: Callable[[str], bool] = webbrowser.open,
                browsers: Callable[[], list[dict[str, str]]] = platform_win.find_browsers) -> str:
    """Показать окно. Блокируется, пока окно открыто (pywebview, `--app` с отдельным профилем).

    Возвращает фактический режим: pywebview | app | app-detached | browser | none.
    """
    if requested not in MODES:
        raise ValueError(requested)
    control = control or WindowControl()
    order = ["pywebview", "app", "browser"] if requested == "auto" else [requested]

    for mode in order:
        if mode == "pywebview":
            if platform_win.is_windows() and platform_win.webview2_version() is None:
                log.info("WebView2 не найден — пропускаю pywebview")
                continue
            cfg.window_mode = "pywebview"
            if run_pywebview(url, APP_NAME, cfg.data_dir / "webview", debug=cfg.dev, control=control,
                             on_quit=on_quit, close_action=close_action, icon=cfg.icon_path):
                return "pywebview"
            cfg.window_mode = "none"
        elif mode == "app":
            found = browsers()
            if not found:
                continue
            profile = cfg.data_dir / "browser_profile"
            profile.mkdir(parents=True, exist_ok=True)
            cfg.window_mode = "app"
            t0 = time.monotonic()
            try:
                proc = popen(app_mode_command(found[0]["path"], url, profile))
                control.attach("app", close=lambda p=proc: p.terminate())
                proc.wait()
            except OSError:
                log.exception("не удалось запустить %s", found[0]["name"])
                cfg.window_mode = "none"
                continue
            finally:
                control.detach()
            return "app" if time.monotonic() - t0 >= QUICK_EXIT_S else "app-detached"
        elif mode == "browser":
            cfg.window_mode = "browser"
            control.attach("browser")        # вкладку закрыть из программы нельзя
            if open_browser(url):
                return "browser"
            cfg.window_mode = "none"
    return "none"


def idle_policy(mode: str, cfg: AppConfig) -> float:
    """Через сколько секунд простоя завершаться после закрытия/без окна (0 — никогда)."""
    if mode in ("browser", "app-detached"):
        return cfg.idle_exit_s or DEFAULT_IDLE_EXIT_S
    if mode in ("pywebview", "app"):
        return 10.0     # окно закрыто: ждём окончания активных задач и выходим
    return cfg.idle_exit_s

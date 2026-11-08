"""Запуск программы: сервер + окно.

  python start.py                 # обычный запуск
  python start.py --demo          # демо-режим: заглушки Ollama и Docling, данные в data/demo
  python start.py --no-window     # только сервер (печатает адрес)
  python start.py --window browser|app|pywebview
  python start.py --quit          # остановить уже запущенную программу

На Windows `Start.bat` запускает программу через pythonw.exe — без окна консоли, которое можно закрыть случайно
(`Start.bat --console` — с консолью, для отладки). Сообщения об ошибках при этом показываются окном и пишутся в
data/logs/start.log.
"""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import platform
import sys
import threading
import time
import urllib.request
from pathlib import Path

os.environ.setdefault("PYTHONUTF8", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
for _s in (sys.stdout, sys.stderr):
    if _s is not None and hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass

# pythonw.exe (запуск без консоли) оставляет sys.stdout/stderr/stdin равными None — библиотеки (uvicorn, tqdm, …)
# обращаются к ним без проверок и падают. Подставляем пустые потоки.
for _name, _mode in (("stdout", "w"), ("stderr", "w"), ("stdin", "r")):
    if getattr(sys, _name) is None:
        setattr(sys, _name, open(os.devnull, _mode, encoding="utf-8"))

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from app import APP_NAME, APP_TAG, exitguard, get_logger, instance, launcher, platform_win  # noqa: E402
from app.config import APP_USER_MODEL_ID, TOKEN_HEADER, AppConfig, python_matches_target, target_python_version  # noqa: E402
from app.console import ConsoleFormatter, file_formatter, say  # noqa: E402
from app.tray import TrayIcon, spawn_window  # noqa: E402
from app.window import WindowControl  # noqa: E402

HARD_EXIT_S = 25.0          # столько секунд даётся на остановку после запроса выхода, затем процесс завершается принудительно
REQUIRED_MODULES = ("fastapi", "uvicorn", "httpx", "numpy", "psutil")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="start.py", description=APP_TAG)
    ap.add_argument("--demo", action="store_true", help="демо-режим с заглушками (данные в data/demo)")
    ap.add_argument("--dev", action="store_true", help="режим разработки (API docs, лаборатория)")
    ap.add_argument("--no-window", action="store_true", help="не открывать окно, только сервер")
    ap.add_argument("--window", choices=launcher.MODES, default="auto", help="способ показа окна")
    ap.add_argument("--quit", action="store_true", help="остановить уже запущенную программу и выйти")
    ap.add_argument("--console", action="store_true", help="(для Start.bat) запуск с видимой консолью; здесь ни на что не влияет")
    ap.add_argument("--port", type=int, default=0, help="порт (0 = свободный)")
    ap.add_argument("--data-dir", type=Path, default=None, help="папка данных (по умолчанию ./data)")
    ap.add_argument("--idle-exit", type=float, default=0.0, help="завершаться после N с без клиентов и задач")
    return ap.parse_args(argv)


def setup_logging(logs_dir: Path) -> None:
    """Журнал: файл `start.log` (время, программа@версия, уровень, источник) и консоль в виде «Название@Версия: текст»."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    file_handler = logging.handlers.RotatingFileHandler(logs_dir / "start.log", maxBytes=1_000_000, backupCount=3,
                                                        encoding="utf-8")
    file_handler.setFormatter(file_formatter())
    handlers: list[logging.Handler] = [file_handler]
    if sys.stderr is not None:
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(ConsoleFormatter())
        handlers.append(console)
    logging.basicConfig(level=logging.INFO, handlers=handlers, force=True)


def fatal(message: str) -> None:
    """Серьёзная ошибка запуска: в stderr, в журнал и (на Windows без консоли) окном — иначе её никто не увидит."""
    say(message, file=sys.stderr)
    get_logger().error(message)
    if platform_win.is_windows() and (sys.stderr is None or not sys.stderr.isatty()):
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, message, APP_NAME, 0x10)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass


def start_exit_watchdog(seconds: float = 20.0, exit_fn=None) -> threading.Timer:
    """Страховка завершения (запасная, после остановки сервера): если процесс ещё жив — завершить его жёстко.

    Основной сторож включается раньше — при запросе выхода (`ServerThread.hard_exit_s`, см. app/exitguard.py).
    """
    timer = threading.Timer(seconds, exit_fn or exitguard.hard_exit)
    timer.daemon = True
    timer.start()
    return timer


def missing_modules() -> list[str]:
    import importlib.util
    return [m for m in REQUIRED_MODULES if importlib.util.find_spec(m) is None]


def http_quit(info: dict, timeout: float = 5.0) -> bool:
    """Попросить работающий экземпляр завершиться (POST /api/app/exit)."""
    req = urllib.request.Request(
        f"http://127.0.0.1:{info['port']}/api/app/exit", json.dumps({"action": "quit"}).encode(),
        {"Content-Type": "application/json", TOKEN_HEADER: info["token"]})
    try:
        with urllib.request.urlopen(req, timeout=timeout):
            return True
    except OSError:
        return False


def quit_running(data_dir: Path) -> int:
    info = instance.find_running(data_dir)
    if not info:
        say("запущенная программа не найдена.")
        return 0
    if not http_quit(info):
        say("не удалось отправить команду выхода.")
        return 1
    for _ in range(100):
        if instance.find_running(data_dir, timeout=0.3) is None:
            say("остановлена.")
            return 0
        time.sleep(0.1)
    say("команда отправлена, программа ещё завершается.")
    return 0


def decide_after_close(control: WindowControl, setting: str) -> str:
    """Что делать после закрытия окна: quit | background | legacy (подождать конца задач и выйти по простою)."""
    if control.choice in ("quit", "background"):
        return control.choice
    if setting in ("quit", "background"):
        return setting
    return "legacy"


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    base = args.data_dir or (ROOT / "data")
    data_dir = base / "demo" if args.demo and args.data_dir is None else base
    if args.quit:
        return quit_running(data_dir)
    missing = missing_modules()
    if missing:
        fatal(f"не установлены библиотеки: {', '.join(missing)}.\nЗапустите Setup.bat "
              f"(или: {sys.executable} -m pip install -r requirements.txt)")
        return 3
    from app.server import ServerThread

    cfg = AppConfig(data_dir=data_dir, root=ROOT, demo=args.demo, dev=args.dev, port=args.port,
                    idle_exit_s=args.idle_exit)
    setup_logging(cfg.logs_dir)
    log = get_logger()
    if not python_matches_target(sys.version_info):
        log.warning("Python %s: программа рассчитана на %s (файл PYTHON_VERSION); часть библиотек может не работать",
                    platform.python_version(), target_python_version())

    running = instance.find_running(cfg.data_dir)
    if running:
        log.info("экземпляр уже запущен — открываю окно к нему")
        if args.no_window:
            print(instance.url_for(running))
            return 0
        control = WindowControl()
        launcher.open_window(instance.url_for(running), cfg, args.window, control=control,
                             on_quit=lambda: http_quit(running))
        if control.choice == "quit":          # окно закрыто с выбором «выйти полностью»
            http_quit(running)
        return 0

    try:
        server = ServerThread(cfg)
        server.hard_exit_s = HARD_EXIT_S
        server.start()
    except Exception:  # noqa: BLE001
        log.exception("не удалось запустить сервер")
        fatal("не удалось запустить сервер, подробности в data/logs/start.log")
        return 2
    platform_win.set_app_user_model_id(APP_USER_MODEL_ID)
    job = platform_win.kill_children_on_exit()      # Windows: воркеры и ollama serve завершаются вместе с программой при любом выходе
    log.info("задание «убить потомков при выходе»: %s", "создано" if job else "не создано (потомки завершаются явно при выходе)")
    instance.write(cfg.data_dir, port=server.port, token=cfg.token, instance_id=cfg.instance_id,
                   pid=os.getpid())
    log.info("сервер на порту %s (demo=%s)", server.port, cfg.demo)
    control: WindowControl = server.app.state.window
    tray: TrayIcon | None = None

    def show_tray() -> None:
        """В фоновом режиме окна нет, поэтому без значка в трее незаметно, что программа ещё работает."""
        nonlocal tray
        if tray is not None or not server.app.state.svc.settings.get("app.tray"):
            return
        tray = TrayIcon(APP_NAME, cfg.icon_path, lang=str(server.app.state.svc.settings.get("ui.language")),
                        on_open=lambda: spawn_window(ROOT), on_quit=server.request_exit)
        if not tray.start():
            tray = None
    try:
        if args.no_window:
            print(server.url, flush=True)
            server.join()
        else:
            mode = launcher.open_window(
                server.url, cfg, args.window, control=control, on_quit=server.request_exit,
                close_action=lambda: server.app.state.svc.settings.get("app.close_action"))
            log.info("режим окна: %s", mode)
            if mode == "none":
                fatal(f"Не удалось открыть окно. Откройте вручную: {server.url}")
            if mode in ("pywebview", "app"):
                setting = server.app.state.svc.settings.get("app.close_action")
                action = decide_after_close(control, setting)
                log.info("окно закрыто, действие: %s", action)
                if action == "quit":
                    server.request_exit()
                elif action == "background":
                    control.background = True
                    cfg.idle_exit_s = 0
                    show_tray()
                    log.info("окно закрыто, программа работает в фоне (вернуть окно: значок в трее или Start.bat; выйти: Start.bat --quit)")
                else:
                    cfg.idle_exit_s = launcher.idle_policy(mode, cfg)
            else:
                cfg.idle_exit_s = launcher.idle_policy(mode, cfg)
            server.join()
    except KeyboardInterrupt:
        log.info("остановка по Ctrl+C")
    finally:
        if tray is not None:
            tray.stop()
        start_exit_watchdog()
        try:                                       # читаем до остановки сервера: потом база закрыта
            keep = not server.app.state.svc.settings.get("ollama.stop_on_exit")
        except Exception:  # noqa: BLE001
            keep = False
        server.stop()
        instance.remove(cfg.data_dir, cfg.instance_id)
        try:
            left = exitguard.terminate_children(keep_ollama=keep)
            log.info("выход; оставшиеся дочерние процессы завершены: %s", left or "нет")
        except Exception:  # noqa: BLE001 — завершение не должно падать из-за диагностики
            log.exception("не удалось завершить дочерние процессы")
    return 0


def run() -> int:
    try:
        return main()
    except SystemExit as exc:
        return int(exc.code or 0) if isinstance(exc.code, int) or exc.code is None else 1
    except Exception:  # noqa: BLE001 — без консоли иначе исключение пропало бы бесследно
        get_logger().exception("необработанная ошибка")
        fatal("необработанная ошибка, подробности в data/logs/start.log")
        return 1


if __name__ == "__main__":
    code = run()
    logging.shutdown()
    os._exit(code)      # жёсткий выход: никакие брошенные потоки не должны оставить процесс в памяти

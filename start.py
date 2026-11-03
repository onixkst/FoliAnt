"""Запуск DocLens: сервер + окно.

  python start.py                 # обычный запуск
  python start.py --demo          # демо-режим: заглушки Ollama и Docling, данные в data/demo
  python start.py --no-window     # только сервер (печатает адрес)
  python start.py --window browser|app|pywebview
  python start.py --quit          # остановить уже запущенную программу
"""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import subprocess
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

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from app import APP_NAME, __version__, instance, launcher, platform_win  # noqa: E402
from app.config import AppConfig  # noqa: E402
from app.window import WindowControl  # noqa: E402

REQUIRED_MODULES = ("fastapi", "uvicorn", "httpx", "numpy", "psutil")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="start.py", description=f"{APP_NAME} {__version__}")
    ap.add_argument("--demo", action="store_true", help="демо-режим с заглушками (данные в data/demo)")
    ap.add_argument("--dev", action="store_true", help="режим разработки (API docs, лаборатория)")
    ap.add_argument("--no-window", action="store_true", help="не открывать окно, только сервер")
    ap.add_argument("--window", choices=launcher.MODES, default="auto", help="способ показа окна")
    ap.add_argument("--quit", action="store_true", help="остановить уже запущенную программу и выйти")
    ap.add_argument("--port", type=int, default=0, help="порт (0 = свободный)")
    ap.add_argument("--data-dir", type=Path, default=None, help="папка данных (по умолчанию ./data)")
    ap.add_argument("--idle-exit", type=float, default=0.0, help="завершаться после N с без клиентов и задач")
    return ap.parse_args(argv)


def setup_logging(logs_dir: Path) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        logging.handlers.RotatingFileHandler(logs_dir / "start.log", maxBytes=1_000_000, backupCount=3,
                                              encoding="utf-8")]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=handlers, force=True)


def missing_modules() -> list[str]:
    import importlib.util
    return [m for m in REQUIRED_MODULES if importlib.util.find_spec(m) is None]


def http_quit(info: dict, timeout: float = 5.0) -> bool:
    """Попросить работающий экземпляр завершиться (POST /api/app/exit)."""
    req = urllib.request.Request(
        f"http://127.0.0.1:{info['port']}/api/app/exit", json.dumps({"action": "quit"}).encode(),
        {"Content-Type": "application/json", "X-DocLens-Token": info["token"]})
    try:
        with urllib.request.urlopen(req, timeout=timeout):
            return True
    except OSError:
        return False


def quit_running(data_dir: Path) -> int:
    info = instance.find_running(data_dir)
    if not info:
        print(f"{APP_NAME}: запущенная программа не найдена.")
        return 0
    if not http_quit(info):
        print(f"{APP_NAME}: не удалось отправить команду выхода.")
        return 1
    for _ in range(100):
        if instance.find_running(data_dir, timeout=0.3) is None:
            print(f"{APP_NAME}: остановлена.")
            return 0
        time.sleep(0.1)
    print(f"{APP_NAME}: команда отправлена, программа ещё завершается.")
    return 0


def spawn_window_client(cfg: AppConfig, requested: str) -> None:
    """Открыть новое окно к уже работающей программе отдельным процессом (pywebview нельзя запустить дважды)."""
    cmd = [sys.executable, str(ROOT / "start.py"), "--data-dir", str(cfg.data_dir), "--window", requested]
    if cfg.demo:
        cmd.append("--demo")
    if cfg.dev:
        cmd.append("--dev")
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     env=platform_win.utf8_env(), **platform_win.hidden_popen_kwargs())


def console_loop(server, cfg: AppConfig, control: WindowControl, requested: str) -> None:
    """Команды в консоли: Enter — открыть окно, q — выйти (только если консоль интерактивная)."""
    if sys.stdin is None or not sys.stdin.isatty():
        return
    print(f"{APP_NAME}: Enter — открыть окно, q + Enter — выйти из программы полностью.", flush=True)
    while server.alive:
        try:
            line = sys.stdin.readline()
        except (OSError, ValueError):
            return
        if line == "":
            return
        cmd = line.strip().lower()
        if cmd in ("q", "quit", "exit", "в", "выход"):
            server.request_exit()
            return
        if control.background:
            control.background = False
            spawn_window_client(cfg, requested)
            print(f"{APP_NAME}: открываю окно…", flush=True)
        else:
            print(f"{APP_NAME}: окно уже открыто. q + Enter — выйти.", flush=True)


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
        print(f"{APP_NAME}: не установлены библиотеки: {', '.join(missing)}.\n"
              f"Выполните: {sys.executable} -m pip install -r requirements.txt", file=sys.stderr)
        return 3
    from app.server import ServerThread

    cfg = AppConfig(data_dir=data_dir, root=ROOT, demo=args.demo, dev=args.dev, port=args.port,
                    idle_exit_s=args.idle_exit)
    setup_logging(cfg.logs_dir)
    log = logging.getLogger("doclens")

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
        server.start()
    except Exception:  # noqa: BLE001
        log.exception("не удалось запустить сервер")
        print("ERROR: не удалось запустить сервер, подробности в data/logs/start.log", file=sys.stderr)
        return 2
    instance.write(cfg.data_dir, port=server.port, token=cfg.token, instance_id=cfg.instance_id,
                   pid=os.getpid())
    log.info("%s %s: сервер на порту %s (demo=%s)", APP_NAME, __version__, server.port, cfg.demo)
    control: WindowControl = server.app.state.window
    try:
        if args.no_window:
            print(server.url, flush=True)
            server.join()
        else:
            threading.Thread(target=console_loop, args=(server, cfg, control, args.window), daemon=True).start()
            mode = launcher.open_window(
                server.url, cfg, args.window, control=control, on_quit=server.request_exit,
                close_action=lambda: server.app.state.svc.settings.get("app.close_action"))
            log.info("режим окна: %s", mode)
            if mode == "none":
                print(f"Не удалось открыть окно. Откройте вручную: {server.url}")
            elif mode == "browser" and not cfg.idle_exit_s:
                print(f"{APP_NAME}: открыто в браузере. Закройте вкладку — программа завершится сама.")
            if mode in ("pywebview", "app"):
                setting = server.app.state.svc.settings.get("app.close_action")
                action = decide_after_close(control, setting)
                log.info("окно закрыто, действие: %s", action)
                if action == "quit":
                    server.request_exit()
                elif action == "background":
                    control.background = True
                    cfg.idle_exit_s = 0
                    print(f"{APP_NAME}: окно закрыто, программа работает в фоне. Вернуться: Enter в этой консоли "
                          f"или Start.bat; выйти: q + Enter или Start.bat --quit.", flush=True)
                else:
                    cfg.idle_exit_s = launcher.idle_policy(mode, cfg)
            else:
                cfg.idle_exit_s = launcher.idle_policy(mode, cfg)
            server.join()
    except KeyboardInterrupt:
        log.info("остановка по Ctrl+C")
    finally:
        server.stop()
        instance.remove(cfg.data_dir, cfg.instance_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())

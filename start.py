"""Запуск DocLens: сервер + окно.

  python start.py                 # обычный запуск
  python start.py --demo          # демо-режим: заглушки Ollama и Docling, данные в data/demo
  python start.py --no-window     # только сервер (печатает адрес)
  python start.py --window browser|app|pywebview
"""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import sys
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

from app import APP_NAME, __version__, instance, launcher  # noqa: E402
from app.config import AppConfig  # noqa: E402
from app.server import ServerThread  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="start.py", description=f"{APP_NAME} {__version__}")
    ap.add_argument("--demo", action="store_true", help="демо-режим с заглушками (данные в data/demo)")
    ap.add_argument("--dev", action="store_true", help="режим разработки (API docs, лаборатория)")
    ap.add_argument("--no-window", action="store_true", help="не открывать окно, только сервер")
    ap.add_argument("--window", choices=launcher.MODES, default="auto", help="способ показа окна")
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


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    base = args.data_dir or (ROOT / "data")
    data_dir = base / "demo" if args.demo and args.data_dir is None else base
    cfg = AppConfig(data_dir=data_dir, root=ROOT, demo=args.demo, dev=args.dev, port=args.port,
                    idle_exit_s=args.idle_exit)
    setup_logging(cfg.logs_dir)
    log = logging.getLogger("doclens")

    running = instance.find_running(cfg.data_dir)
    if running:
        url = instance.url_for(running)
        log.info("экземпляр уже запущен — открываю окно к нему")
        if not args.no_window:
            launcher.open_window(url, cfg, args.window)
        else:
            print(url)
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
    try:
        if args.no_window:
            print(server.url, flush=True)
            server.join()
        else:
            # watcher окна не должен блокировать выход: окно открываем в главном потоке
            mode = launcher.open_window(server.url, cfg, args.window)
            log.info("режим окна: %s", mode)
            if mode == "browser" and not cfg.idle_exit_s:
                print(f"{APP_NAME}: открыто в браузере. Закройте вкладку — программа завершится сама.")
            cfg.idle_exit_s = launcher.idle_policy(mode, cfg)
            if mode == "none":
                print(f"Не удалось открыть окно. Откройте вручную: {server.url}")
            server.join()
    except KeyboardInterrupt:
        log.info("остановка по Ctrl+C")
    finally:
        server.stop()
        instance.remove(cfg.data_dir, cfg.instance_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())

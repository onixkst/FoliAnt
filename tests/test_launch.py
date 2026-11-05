"""Запуск окна: порядок запасных режимов, pywebview-обёртка с подменой модуля, единственный экземпляр, start.py."""
from __future__ import annotations

import json
import subprocess
import sys
import time
import types
import urllib.request
from pathlib import Path

import pytest

from app import desktop, instance, launcher, platform_win
from app.config import DEFAULT_IDLE_EXIT_S, AppConfig
from conftest import ROOT


@pytest.fixture
def lcfg(tmp_path):
    return AppConfig(data_dir=tmp_path / "d")


class FakeProc:
    def __init__(self, lifetime=0.0):
        self.lifetime = lifetime

    def wait(self):
        time.sleep(self.lifetime)


def test_auto_prefers_pywebview(lcfg, monkeypatch):
    monkeypatch.setattr(platform_win, "is_windows", lambda: False)
    calls = []
    mode = launcher.open_window("http://x", lcfg, run_pywebview=lambda *a, **k: calls.append("wv") or True,
                                popen=lambda *a, **k: calls.append("app"), open_browser=lambda u: calls.append("br"),
                                browsers=lambda: [{"name": "edge", "path": "/e"}])
    assert mode == "pywebview" and calls == ["wv"] and lcfg.window_mode == "pywebview"


def test_falls_back_to_app_mode_then_browser(lcfg, monkeypatch):
    monkeypatch.setattr(platform_win, "is_windows", lambda: False)
    monkeypatch.setattr(launcher, "QUICK_EXIT_S", 0.0)
    seen = {}
    mode = launcher.open_window("http://x", lcfg, run_pywebview=lambda *a, **k: False,
                                popen=lambda cmd, **k: seen.setdefault("cmd", cmd) and FakeProc(),
                                open_browser=lambda u: pytest.fail("браузер не нужен"),
                                browsers=lambda: [{"name": "edge", "path": "/usr/bin/msedge"}])
    assert mode == "app" and seen["cmd"][0] == "/usr/bin/msedge" and "--app=http://x" in seen["cmd"]
    assert any(a.startswith("--user-data-dir=") for a in seen["cmd"])
    opened = []
    mode = launcher.open_window("http://x", lcfg, run_pywebview=lambda *a, **k: False, popen=lambda *a, **k: pytest.fail(),
                                open_browser=lambda u: opened.append(u) or True, browsers=lambda: [])
    assert mode == "browser" and opened == ["http://x"] and lcfg.window_mode == "browser"


def test_quick_exit_of_app_process_means_detached(lcfg, monkeypatch):
    monkeypatch.setattr(platform_win, "is_windows", lambda: False)
    mode = launcher.open_window("http://x", lcfg, run_pywebview=lambda *a, **k: False,
                                popen=lambda *a, **k: FakeProc(0), open_browser=lambda u: True,
                                browsers=lambda: [{"name": "chrome", "path": "/c"}])
    assert mode == "app-detached"
    assert launcher.idle_policy(mode, lcfg) == DEFAULT_IDLE_EXIT_S       # слежение через простой, как для браузера


def test_oserror_from_browser_falls_through(lcfg, monkeypatch):
    monkeypatch.setattr(platform_win, "is_windows", lambda: False)

    def boom(*a, **k):
        raise OSError("no exec")

    mode = launcher.open_window("http://x", lcfg, run_pywebview=lambda *a, **k: False, popen=boom,
                                open_browser=lambda u: True, browsers=lambda: [{"name": "edge", "path": "/e"}])
    assert mode == "browser"


def test_nothing_available_returns_none(lcfg, monkeypatch):
    monkeypatch.setattr(platform_win, "is_windows", lambda: False)
    mode = launcher.open_window("http://x", lcfg, run_pywebview=lambda *a, **k: False, popen=lambda *a, **k: None,
                                open_browser=lambda u: False, browsers=lambda: [])
    assert mode == "none" and lcfg.window_mode == "none"


def test_pywebview_skipped_on_windows_without_webview2(lcfg, monkeypatch):
    monkeypatch.setattr(platform_win, "is_windows", lambda: True)
    monkeypatch.setattr(platform_win, "webview2_version", lambda: None)
    called = []
    mode = launcher.open_window("http://x", lcfg, run_pywebview=lambda *a, **k: called.append(1) or True,
                                popen=lambda *a, **k: None, open_browser=lambda u: True, browsers=lambda: [])
    assert mode == "browser" and called == []


def test_explicit_mode_is_respected_and_validated(lcfg):
    with pytest.raises(ValueError):
        launcher.open_window("http://x", lcfg, "nonsense")
    assert launcher.open_window("http://x", lcfg, "browser", open_browser=lambda u: True) == "browser"


def test_idle_policy():
    c = AppConfig(data_dir=Path("x"))
    assert launcher.idle_policy("browser", c) == DEFAULT_IDLE_EXIT_S
    assert launcher.idle_policy("pywebview", c) == 10.0 and launcher.idle_policy("app", c) == 10.0
    assert launcher.idle_policy("none", c) == 0


# ------------------------------ pywebview -------------------------------------
class EventList:
    """Подобие pywebview.event.Event: поддерживает `+=`."""

    def __init__(self):
        self.items = []

    def __iadd__(self, fn):
        self.items.append(fn)
        return self


def make_fake_webview(new_api: bool, fail_start=False):
    wv = types.ModuleType("webview")
    wv.created = {}
    calls = {"evaluated": [], "destroyed": 0}

    class Window:
        def __init__(self):
            self.events = types.SimpleNamespace(closing=EventList(), loaded=EventList())
            self.dom = types.SimpleNamespace(document=types.SimpleNamespace(events=types.SimpleNamespace(drop=EventList())))

        def create_file_dialog(self, kind, **kw):
            calls["dialog"] = (kind, kw)
            return ["/a.pdf", "/b.pdf"]

        def evaluate_js(self, script):
            calls["evaluated"].append(script)

        def destroy(self):
            calls["destroyed"] += 1

    def create_window(title, url, **kw):
        wv.created.update(title=title, url=url, **kw)
        wv.window = Window()
        return wv.window

    def start(debug=False, private_mode=True, storage_path=None):
        if fail_start:
            raise RuntimeError("no webview2")
        calls["start"] = dict(debug=debug, private_mode=private_mode, storage_path=storage_path)

    wv.create_window, wv.start = create_window, start
    if new_api:
        class FileDialog:
            OPEN, FOLDER, SAVE = "NEW_OPEN", "NEW_FOLDER", "NEW_SAVE"
        wv.FileDialog = FileDialog
    else:
        wv.OPEN_DIALOG, wv.FOLDER_DIALOG, wv.SAVE_DIALOG = "OLD_OPEN", "OLD_FOLDER", "OLD_SAVE"
    wv.calls = calls
    return wv


@pytest.mark.parametrize("new_api,expected", [(True, "NEW_OPEN"), (False, "OLD_OPEN")])
def test_run_webview_and_dialog_api_detection(monkeypatch, tmp_path, new_api, expected):
    wv = make_fake_webview(new_api)
    monkeypatch.setitem(sys.modules, "webview", wv)
    api = desktop.DesktopApi()
    assert desktop.run_webview("http://127.0.0.1:1/?token=t", "FoliAnt", tmp_path / "wv", api=api) is True
    assert wv.created["min_size"] == (1100, 700) and wv.created["js_api"] is api
    assert wv.calls["start"]["private_mode"] is False and wv.calls["start"]["storage_path"] == str(tmp_path / "wv")
    assert api.pick_files(["pdf", "md"]) == ["/a.pdf", "/b.pdf"]
    kind, kw = wv.calls["dialog"]
    assert kind == expected and kw["allow_multiple"] is True and "*.pdf;*.md" in kw["file_types"][0]
    api.pick_folder()
    assert wv.calls["dialog"][0] == expected.replace("OPEN", "FOLDER")


def test_run_webview_passes_only_supported_start_kwargs(monkeypatch, tmp_path):
    wv = make_fake_webview(True)
    wv.start = lambda debug=False: wv.calls.setdefault("kw", {"debug": debug})      # старая версия без private_mode
    monkeypatch.setitem(sys.modules, "webview", wv)
    assert desktop.run_webview("http://x", "t", tmp_path / "w") is True
    assert wv.calls["kw"] == {"debug": False}


def test_run_webview_false_when_missing_or_failing(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "webview", None)                  # import вызывает ImportError
    assert desktop.run_webview("http://x", "t", tmp_path / "w") is False
    monkeypatch.setitem(sys.modules, "webview", make_fake_webview(True, fail_start=True))
    assert desktop.run_webview("http://x", "t", tmp_path / "w") is False


def test_pick_folder_cancelled_returns_none(monkeypatch):
    wv = make_fake_webview(True)
    api = desktop.DesktopApi()

    class W:
        def create_file_dialog(self, *a, **k):
            return None

    api._bind(wv, W())
    assert api.pick_folder() is None and api.pick_files() == []


# --------------------------- единственный экземпляр ---------------------------
def test_instance_lock_roundtrip(tmp_path):
    assert instance.read(tmp_path) is None and instance.find_running(tmp_path) is None
    instance.write(tmp_path, port=1, token="tok", instance_id="abc", pid=1)
    assert instance.url_for(instance.read(tmp_path)) == "http://127.0.0.1:1/?token=tok"
    assert instance.find_running(tmp_path, timeout=0.3) is None          # порт 1 не отвечает → «протухший» lock
    instance.remove(tmp_path, "other")
    assert instance.read(tmp_path) is not None                           # чужой lock не удаляем
    instance.remove(tmp_path, "abc")
    assert instance.read(tmp_path) is None


def test_second_launch_finds_running_instance(tmp_path):
    from app.server import ServerThread
    cfg = AppConfig(data_dir=tmp_path / "d")
    srv = ServerThread(cfg)
    srv.start()
    try:
        instance.write(cfg.data_dir, port=srv.port, token=cfg.token, instance_id=cfg.instance_id, pid=1)
        info = instance.find_running(cfg.data_dir)
        assert info and info["port"] == srv.port
        instance.write(cfg.data_dir, port=srv.port, token=cfg.token, instance_id="stale-id", pid=1)
        assert instance.find_running(cfg.data_dir) is None               # другой instance id → не наш сервер
    finally:
        srv.stop()


# ----------------------------------- start.py ---------------------------------
def test_start_py_args():
    sys.path.insert(0, str(ROOT))
    import start
    a = start.parse_args(["--demo", "--no-window", "--window", "browser", "--port", "5000"])
    assert a.demo and a.no_window and a.window == "browser" and a.port == 5000
    with pytest.raises(SystemExit):
        start.parse_args(["--window", "nonsense"])


def test_start_py_end_to_end_no_window_idle_exit(tmp_path):
    """Реальный запуск `start.py --demo --no-window`: адрес на stdout, API отвечает, процесс сам завершается."""
    proc = subprocess.Popen([sys.executable, str(ROOT / "start.py"), "--demo", "--no-window", "--data-dir",
                             str(tmp_path / "данные с кириллицей"), "--idle-exit", "2"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        url = proc.stdout.readline().strip()
        assert url.startswith("http://127.0.0.1:") and "token=" in url
        port = url.split(":")[2].split("/")[0]
        token = url.split("token=")[1]
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/system/info", headers={"X-FoliAnt-Token": token})
        info = json.load(urllib.request.urlopen(req, timeout=5))
        assert info["demo"] is True
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/ollama/status", headers={"X-FoliAnt-Token": token})
        assert json.load(urllib.request.urlopen(req, timeout=5))["state"] == "connected"   # демо поднял заглушку
        assert proc.wait(timeout=20) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
    assert (tmp_path / "данные с кириллицей" / "logs" / "start.log").exists()
    assert not (tmp_path / "данные с кириллицей" / "instance.json").exists()   # lock убран при выходе


# --------------------------- значок окна ---------------------------
def test_webview_window_gets_the_application_icon(monkeypatch, tmp_path):
    wv = make_fake_webview(True)
    seen = {}
    monkeypatch.setitem(sys.modules, "webview", wv)
    monkeypatch.setattr(desktop.platform_win, "set_window_icon", lambda icon, **kw: seen.update(icon=icon, **kw) or True)
    icon = tmp_path / "icon.ico"
    api = desktop.DesktopApi(icon=icon, title="FoliAnt")
    assert desktop.run_webview("http://x", "FoliAnt", tmp_path / "w", api=api, icon=icon) is True
    api._on_loaded()
    assert seen == {"icon": icon, "hwnd": None, "title": "FoliAnt"}


def test_app_config_points_to_the_packaged_icon(tmp_path):
    cfg = AppConfig(data_dir=tmp_path)
    assert cfg.icon_path.is_file() and cfg.icon_path.read_bytes()[:4] == b"\x00\x00\x01\x00"      # заголовок ICO
    assert (cfg.static_dir / "img" / "logo.svg").is_file() and (cfg.static_dir / "img" / "icon.png").is_file()


def test_desktop_api_set_progress_uses_the_window_handle():
    class Backend:
        calls: list = []

        def set_state(self, hwnd, flag):
            self.calls.append((hwnd, flag))

        def set_value(self, hwnd, done, total):
            self.calls.append((hwnd, done, total))

    class Native:
        class Handle:
            @staticmethod
            def ToInt64():
                return 1234
    api = desktop.DesktopApi(title="FoliAnt")
    assert api.set_progress("normal", 50) is False or platform_win.is_windows()           # не Windows и нет подмены — ничего не делаем
    api = desktop.DesktopApi(title="FoliAnt")
    api._taskbar_backend = Backend
    api._taskbar = platform_win.TaskbarProgress(backend_factory=Backend, threaded=False)
    api._window = types.SimpleNamespace(native=Native)
    assert api.set_progress("normal", 50) is True and Backend.calls == [(1234, 2), (1234, 500, 1000)]

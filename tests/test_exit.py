"""Выход из программы (закрыть полностью / только окно) и перетаскивание файлов в pywebview."""
from __future__ import annotations

import json
import subprocess
import sys
import time
import types
import urllib.request

import pytest
from fastapi.testclient import TestClient

from app import desktop
from app.config import COOKIE_NAME, AppConfig
from app.main import create_app
from app.window import WindowControl
from conftest import ROOT
from test_launch import make_fake_webview


def wait_for(cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


# ------------------------------- WindowControl --------------------------------
def test_window_control_close_and_ask():
    c = WindowControl()
    assert not c.can_close and c.close() is False and c.ask() is False
    seen = []
    c.attach("pywebview", close=lambda: seen.append("close"), ask=lambda: seen.append("ask"))
    assert c.can_close and c.close() and c.ask() and seen == ["close", "ask"]
    c.detach()
    assert not c.can_close


def test_window_control_close_swallows_errors():
    c = WindowControl()

    def boom():
        raise RuntimeError("already closed")

    c.attach("app", close=boom)
    assert c.close() is False


# --------------------------------- DesktopApi ---------------------------------
@pytest.fixture
def api_env(monkeypatch, tmp_path):
    wv = make_fake_webview(True)
    monkeypatch.setitem(sys.modules, "webview", wv)
    dom = types.ModuleType("webview.dom")

    class DOMEventHandler:
        def __init__(self, callback, prevent_default=False, stop_propagation=False, *a, **k):
            self.callback, self.prevent_default, self.stop_propagation = callback, prevent_default, stop_propagation

    dom.DOMEventHandler = DOMEventHandler
    monkeypatch.setitem(sys.modules, "webview.dom", dom)
    control = WindowControl()
    quits = []
    setting = {"v": "ask"}
    api = desktop.DesktopApi(control, on_quit=lambda: quits.append(1), close_action=lambda: setting["v"])
    assert desktop.run_webview("http://x", "t", tmp_path / "w", api=api) is True
    assert control.can_close is False                            # start() вернулся = окно закрыто → control отсоединён
    api._bind(wv, wv.window)                                      # дальше имитируем «окно открыто»
    return types.SimpleNamespace(wv=wv, api=api, control=control, quits=quits, setting=setting)


def test_run_webview_wires_events_and_control(api_env):
    w = api_env.wv.window
    assert api_env.api._on_closing in w.events.closing.items and api_env.api._on_loaded in w.events.loaded.items
    assert api_env.control.mode == "pywebview"


def test_closing_ask_cancels_and_asks_page(api_env):
    assert api_env.api._on_closing() is False                      # × → закрытие отменено
    assert wait_for(lambda: any("foliant-exit-request" in s for s in api_env.wv.calls["evaluated"]))
    assert api_env.control.choice is None


def test_second_click_on_x_while_dialog_open_closes_window_only(api_env):
    assert api_env.api._on_closing() is False
    assert api_env.api._on_closing() is True
    assert api_env.control.choice == "background" and api_env.control.background is True


def test_closing_with_remembered_choices(api_env):
    api_env.setting["v"] = "quit"
    assert api_env.api._on_closing() is True
    assert api_env.control.choice == "quit" and wait_for(lambda: api_env.quits == [1])


def test_closing_background_setting(api_env):
    api_env.setting["v"] = "background"
    assert api_env.api._on_closing() is True and api_env.control.choice == "background" and api_env.quits == []


def test_exit_quit_and_close_window_from_js(api_env):
    assert api_env.api.exit("close_window") is True
    assert api_env.control.choice == "background" and wait_for(lambda: api_env.wv.calls["destroyed"] == 1)
    assert api_env.api._on_closing() is True                       # destroy() → повторный × пропускается без диалога
    api_env.control.choice = None
    assert api_env.api.exit("quit") is True and wait_for(lambda: api_env.quits == [1])
    assert api_env.api.exit("nonsense") is False


def test_drop_handler_registered_once_with_prevent_default(api_env):
    drop = api_env.wv.window.dom.document.events.drop
    api_env.api._on_loaded()
    api_env.api._on_loaded()                                       # loaded может сработать ещё раз
    assert len(drop.items) == 1
    h = drop.items[0]
    assert h.callback == api_env.api._on_drop and h.prevent_default is True


def test_drop_forwards_full_paths_to_page(api_env):
    event = {"type": "drop", "dataTransfer": {"files": [
        {"name": "файл.pdf", "pywebviewFullPath": r"D:\Документы\файл.pdf"},
        {"name": "x.md", "pywebviewFullPath": r"D:\x.md"}, {"name": "no-path"}]}}
    api_env.api._on_drop(event)
    script = api_env.wv.calls["evaluated"][-1]
    assert script.startswith("window.__foliantDrop && window.__foliantDrop(")
    payload = json.loads(script[script.index("(", 30) + 1:-1])
    assert payload == ["D:\\Документы\\файл.pdf", "D:\\x.md"]      # кириллица и обратные слеши не портятся


def test_drop_without_paths_reports_empty_list(api_env):
    api_env.api._on_drop({"type": "drop", "dataTransfer": {"files": [{"name": "a"}]}})
    assert api_env.wv.calls["evaluated"][-1].endswith("([])")


def test_old_pywebview_without_dom_api_does_not_break_window(monkeypatch, tmp_path):
    wv = make_fake_webview(False)
    monkeypatch.setitem(sys.modules, "webview", wv)
    monkeypatch.setitem(sys.modules, "webview.dom", None)         # импорт DOMEventHandler падает
    api = desktop.DesktopApi()
    assert desktop.run_webview("http://x", "t", tmp_path / "w", api=api) is True
    api._on_loaded()                                               # не бросает
    assert api._drop_registered is False


def test_missing_pywebview_prints_install_hint(monkeypatch, tmp_path, capsys):
    monkeypatch.setitem(sys.modules, "webview", None)
    assert desktop.run_webview("http://x", "t", tmp_path / "w") is False
    out = capsys.readouterr().out
    assert "pip install -r requirements.txt" in out


# ------------------------------------ HTTP API ---------------------------------
@pytest.fixture
def app_client(tmp_path):
    cfg = AppConfig(data_dir=tmp_path / "d", dev=True, idle_exit_s=30)
    app = create_app(cfg)
    exits = []
    app.state.request_exit = lambda: exits.append(1)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        c.cookies.set(COOKIE_NAME, cfg.token)
        yield c, app, cfg, exits


def test_app_state_reports_active_tasks_and_window(app_client):
    c, app, cfg, _ = app_client
    app.state.window.attach("app", close=lambda: None)
    c.post("/api/tasks", json={"kind": "demo.fake", "params": {"steps": 50, "step_seconds": 0.1}, "title": "Скан"})
    time.sleep(0.2)
    d = c.get("/api/app/state").json()
    assert d["window_mode"] == "app" and d["can_close_window"] is True and d["close_action"] == "ask"
    assert [t["title"] for t in d["active_tasks"]] == ["Скан"]


def test_exit_quit_interrupts_tasks_and_requests_shutdown(app_client):
    c, app, cfg, exits = app_client
    r = c.post("/api/app/exit", json={"action": "quit"})
    assert r.json()["ok"] is True and app.state.window.choice == "quit"
    assert wait_for(lambda: exits == [1])                         # завершение запрошено с задержкой 0.4 с


def test_exit_close_window_keeps_server_and_disables_idle_exit(app_client):
    c, app, cfg, exits = app_client
    closed = []
    app.state.window.attach("app", close=lambda: closed.append(1))
    r = c.post("/api/app/exit", json={"action": "close_window"}).json()
    assert r["closed"] is True and closed == [1]
    assert app.state.window.background is True and cfg.idle_exit_s == 0 and exits == []
    assert c.get("/api/app/state").json()["background"] is True


def test_exit_close_window_in_browser_tab_cannot_close(app_client):
    c, app, cfg, _ = app_client
    app.state.window.attach("browser")
    assert c.post("/api/app/exit", json={"action": "close_window"}).json()["closed"] is False


def test_exit_rejects_unknown_action_and_requires_auth(app_client, tmp_path):
    c, *_ = app_client
    assert c.post("/api/app/exit", json={"action": "reboot"}).status_code == 422
    c.cookies.clear()
    assert c.post("/api/app/exit", json={"action": "quit"}).status_code == 403


def test_close_action_setting_validated(app_client):
    c, *_ = app_client
    assert c.put("/api/settings", json={"values": {"app.close_action": "background"}}).status_code == 200
    assert c.put("/api/settings", json={"values": {"app.close_action": "explode"}}).status_code == 422


def test_server_request_exit_closes_window_first(tmp_path):
    from app.server import ServerThread
    srv = ServerThread(AppConfig(data_dir=tmp_path / "d"))
    srv.start()
    closed = []
    srv.app.state.window.attach("pywebview", close=lambda: closed.append(1))
    srv.stop()
    assert closed == [1] and not srv.alive


# ----------------------------------- start.py ---------------------------------
def test_decide_after_close():
    sys.path.insert(0, str(ROOT))
    import start
    c = WindowControl()
    assert start.decide_after_close(c, "ask") == "legacy"
    assert start.decide_after_close(c, "quit") == "quit" and start.decide_after_close(c, "background") == "background"
    c.choice = "background"
    assert start.decide_after_close(c, "quit") == "background"    # явный выбор в диалоге сильнее настройки
    c.choice = "quit"
    assert start.decide_after_close(c, "ask") == "quit"


def _spawn_server(tmp_path, *extra):
    return subprocess.Popen([sys.executable, str(ROOT / "start.py"), "--demo", "--no-window", "--data-dir",
                             str(tmp_path / "d"), *extra], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8")


def test_start_quit_stops_running_instance(tmp_path):
    proc = _spawn_server(tmp_path)
    try:
        url = proc.stdout.readline().strip()
        port = url.split(":")[2].split("/")[0]
        assert json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=5))["app"] == "foliant"
        r = subprocess.run([sys.executable, str(ROOT / "start.py"), "--demo", "--quit", "--data-dir", str(tmp_path / "d")],
                           capture_output=True, text=True, encoding="utf-8", timeout=30)
        assert r.returncode == 0 and "остановлена" in r.stdout
        assert proc.wait(timeout=15) == 0                         # процесс сервера завершился штатно
        assert not (tmp_path / "d" / "instance.json").exists()
    finally:
        if proc.poll() is None:
            proc.kill()


def test_start_quit_without_running_instance(tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "start.py"), "--quit", "--data-dir", str(tmp_path / "none")],
                       capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r.returncode == 0 and "не найдена" in r.stdout


def test_start_reports_missing_libraries(monkeypatch, capsys):
    sys.path.insert(0, str(ROOT))
    import start
    monkeypatch.setattr(start, "missing_modules", lambda: ["fastapi"])
    assert start.main(["--no-window", "--data-dir", "x"]) == 3
    err = capsys.readouterr().err
    assert "pip install -r requirements.txt" in err and "fastapi" in err


def test_console_loop_and_window_client_spawner_are_gone():
    """Консоль больше не управляет программой (закрытие консоли не должно ронять её, а чтение stdin вешало выход на Windows)."""
    sys.path.insert(0, str(ROOT))
    import start
    assert not hasattr(start, "console_loop") and not hasattr(start, "spawn_window_client")
    assert start.parse_args(["--console"]).console is True                 # флаг принимается (его читает Start.bat)


def test_exit_watchdog_fires_if_process_would_hang():
    sys.path.insert(0, str(ROOT))
    import start
    fired = []
    timer = start.start_exit_watchdog(0.1, exit_fn=lambda: fired.append(1))
    assert wait_for(lambda: fired == [1]) and timer.daemon


def test_fatal_reports_to_stderr_and_message_box(monkeypatch, capsys):
    sys.path.insert(0, str(ROOT))
    import start
    boxes = []

    class FakeUser32:
        @staticmethod
        def MessageBoxW(h, text, title, flags):
            boxes.append((text, title, flags))

    fake_ctypes = types.SimpleNamespace(windll=types.SimpleNamespace(user32=FakeUser32))
    monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)
    monkeypatch.setattr(start.platform_win, "is_windows", lambda: True)
    monkeypatch.setattr(start.sys, "stderr", types.SimpleNamespace(isatty=lambda: False, write=lambda s: None, flush=lambda: None))
    start.fatal("что-то сломалось")
    assert boxes == [("что-то сломалось", "FoliAnt", 0x10)]                  # без консоли ошибку показывает окно


def test_process_really_exits_even_with_a_stray_non_daemon_thread(tmp_path):
    """Жёсткий выход `os._exit`: брошенный поток не должен оставить процесс в памяти (на Windows он держал папку программы)."""
    code = ("import sys, threading, time, importlib.util\n"
            f"sys.path.insert(0, r'{ROOT}')\n"
            "t = threading.Thread(target=lambda: time.sleep(3600)); t.start()\n"          # недемонический поток «навсегда»
            "import os; os._exit(0)\n")
    t0 = time.time()
    r = subprocess.run([sys.executable, "-c", code], timeout=15)
    assert r.returncode == 0 and time.time() - t0 < 10
    src = (ROOT / "start.py").read_text(encoding="utf-8")
    assert "os._exit(code)" in src and "start_exit_watchdog()" in src       # start.py именно так и завершается


def test_server_starts_without_any_standard_streams_like_pythonw(tmp_path):
    """Регрессия с ПК: у pythonw.exe нет sys.stdout/stderr/stdin (None), а uvicorn вызывал sys.stdout.isatty() и сервер не стартовал."""
    data = tmp_path / "d"
    code = ("import sys, runpy\n"
            "sys.stdout = sys.stderr = sys.stdin = None\n"
            f"sys.argv = [r'{ROOT / 'start.py'}', '--demo', '--no-window', '--data-dir', r'{data}', '--idle-exit', '3']\n"
            f"runpy.run_path(r'{ROOT / 'start.py'}', run_name='__main__')\n")
    proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        assert wait_for(lambda: (data / "instance.json").exists(), 20), proc.poll()
        info = json.loads((data / "instance.json").read_text(encoding="utf-8"))
        r = urllib.request.urlopen(f"http://127.0.0.1:{info['port']}/api/ping", timeout=5)
        assert json.load(r)["app"] == "foliant"
        assert proc.wait(timeout=25) == 0                                  # и штатно завершается по простою
    finally:
        if proc.poll() is None:
            proc.kill()
    log = (data / "logs" / "start.log").read_text(encoding="utf-8")
    assert "ERROR" not in log and "Traceback" not in log


def pywebview_exposed_functions(obj, base="", seen=None, out=None):
    """Точная копия правила обхода из pywebview (webview/util.py, inject_pywebview.get_functions, 6.2.1):
    пропускает имена с `_`, рекурсивно заходит в любой публичный нефункциональный атрибут, у которого есть `__module__`."""
    import inspect
    seen = [] if seen is None else seen
    out = {} if out is None else out
    if id(obj) in seen:
        return out
    seen.append(id(obj))
    for name in dir(obj):
        if name.startswith("_"):
            continue
        attr = getattr(obj, name)
        full = f"{base}.{name}" if base else name
        if inspect.ismethod(attr) or inspect.isfunction(attr):
            out[full] = inspect.getfullargspec(attr).args[1:]
        elif inspect.isclass(attr) or (not callable(attr) and hasattr(attr, "__module__")):
            pywebview_exposed_functions(attr, full, seen, out)
    return out


def test_js_api_exposes_only_intended_methods_and_never_walks_the_window(api_env):
    """Регрессия с ПК: окно висело 15–20 с («Not Responding»), потому что pywebview обходил публичные атрибуты DesktopApi,
    а среди них был объект окна (граф WinForms/.NET). Теперь публичны только методы для JS."""
    touched = []

    class Tripwire:
        """Любое обращение к атрибутам «окна» при обходе — это и есть та самая медленная прогулка по .NET-объектам."""
        def __getattribute__(self, name):
            touched.append(name)
            raise AssertionError(f"pywebview обошёл объект окна: {name}")

    api = api_env.api
    api._window = Tripwire()
    api._webview = Tripwire()
    exposed = pywebview_exposed_functions(api)
    assert touched == []
    assert set(exposed) == {"ping", "pick_files", "pick_folder", "exit", "set_progress"}, exposed
    assert exposed["exit"] == ["action"] and exposed["pick_files"] == ["exts", "multiple"]


def test_desktop_api_has_no_public_non_method_attributes():
    api = desktop.DesktopApi()
    public = [n for n in dir(api) if not n.startswith("_")]
    assert sorted(public) == ["exit", "pick_files", "pick_folder", "ping", "set_progress"]


# ------------------------------- надёжное завершение (python.exe не должен оставаться в памяти) -------------------------
def _in_clean_process(body: str) -> subprocess.CompletedProcess:
    """`terminate_children` убивает ВСЕХ потомков процесса — в тестовом процессе это снесло бы общие заглушки, поэтому проверяем в отдельном."""
    code = f"import sys, subprocess, time, os\nsys.path.insert(0, r'{ROOT}')\nfrom app import exitguard\n" + body
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)


def test_terminate_children_kills_stray_child_processes_and_reports_them():
    r = _in_clean_process(
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "killed = exitguard.terminate_children(wait_s=2)\n"
        "assert any(str(child.pid) in k for k in killed), killed\n"
        "assert child.wait(5) is not None\n"
        "assert exitguard.terminate_children() == []\n"
        "print('OK')\n")
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout + r.stderr


def test_terminate_children_can_spare_ollama(tmp_path):
    if sys.platform.startswith("win"):
        pytest.skip("имя процесса подменяется только на POSIX")
    fake = tmp_path / "ollama-fake"
    fake.symlink_to(sys.executable)
    r = _in_clean_process(
        f"keeper = subprocess.Popen([r'{fake}', '-c', 'import time; time.sleep(60)'])\n"
        "other = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "time.sleep(0.3)\n"
        "killed = exitguard.terminate_children(keep_ollama=True, wait_s=2)\n"
        "assert other.wait(5) is not None and keeper.poll() is None, (killed, keeper.poll())\n"
        "assert any(str(other.pid) in k for k in killed) and not any(str(keeper.pid) in k for k in killed)\n"
        "keeper.kill()\n"
        "print('OK')\n")
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout + r.stderr


def test_arm_is_one_shot_and_fires_the_exit_function():
    from app import exitguard
    exitguard.disarm()
    fired = []
    try:
        assert exitguard.arm(0.2, lambda: fired.append(1)) is True
        assert exitguard.arm(0.2, lambda: fired.append(2)) is False   # повторный запрос выхода сторож не дублирует
        assert wait_for(lambda: fired == [1], 2)
    finally:
        exitguard.disarm()


def test_request_exit_arms_the_watchdog_immediately_not_after_the_server_stopped(tmp_path, monkeypatch):
    """Регрессия: сторож раньше включался только после server.join(); если зависала сама остановка — процесс жил вечно."""
    from app import exitguard
    from app.server import ServerThread
    armed = []
    monkeypatch.setattr(exitguard, "arm", lambda seconds, *a, **k: armed.append(seconds) or True)
    srv = ServerThread(AppConfig(data_dir=tmp_path / "d", demo=False))
    srv.hard_exit_s = 7.0
    srv.start()
    try:
        srv.request_exit()
        assert armed == [7.0]
    finally:
        srv.stop()


def test_server_thread_without_hard_exit_does_not_arm_the_watchdog(tmp_path, monkeypatch):
    from app import exitguard
    from app.server import ServerThread
    armed = []
    monkeypatch.setattr(exitguard, "arm", lambda *a, **k: armed.append(1) or True)
    srv = ServerThread(AppConfig(data_dir=tmp_path / "d", demo=False))
    srv.start()
    srv.stop()
    assert armed == []                                                 # в тестах сторож не должен убивать pytest


async def test_shutdown_steps_are_time_limited_and_do_not_block_exit(caplog):
    import asyncio
    import logging

    from app.main import _step
    caplog.set_level(logging.INFO, logger="foliant.exit")
    async def hang():
        await asyncio.sleep(60)
    t0 = time.monotonic()
    await _step("docling", hang(), 0.2)
    assert time.monotonic() - t0 < 2 and "не уложилась" in caplog.text
    async def boom():
        raise RuntimeError("x")
    await _step("ollama", boom(), 1)                                   # ошибка шага не мешает остальным
    assert "завершилась ошибкой" in caplog.text


def test_start_py_main_uses_the_exit_guard():
    src = (ROOT / "start.py").read_text(encoding="utf-8")
    assert "server.hard_exit_s = HARD_EXIT_S" in src and "exitguard.terminate_children" in src


def test_watchdog_decision_about_ollama_is_taken_when_armed_not_when_fired():
    from app import exitguard
    exitguard.disarm()
    calls = []

    def closed_db():
        calls.append(1)
        raise RuntimeError("database is closed")                      # такое было бы при вызове в момент срабатывания
    try:
        assert exitguard.arm(30, lambda: None, keep_ollama=closed_db) is True
        assert calls == [1]                                            # прочитано сразу, ошибка не вышла наружу
    finally:
        exitguard.disarm()

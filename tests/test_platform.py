"""Платформенный код: Windows-ветки проверяются подменой sys.platform."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import PureWindowsPath

import pytest

from app import fs, platform_win as pw


@pytest.fixture
def as_windows(monkeypatch):
    monkeypatch.setattr(pw.sys, "platform", "win32")


def test_hidden_popen_kwargs_windows(as_windows, monkeypatch):
    class SI:
        dwFlags = 0
        wShowWindow = 1

    monkeypatch.setattr(subprocess, "STARTUPINFO", SI, raising=False)
    monkeypatch.setattr(subprocess, "STARTF_USESHOWWINDOW", 1, raising=False)
    kw = pw.hidden_popen_kwargs()
    assert kw["creationflags"] & pw.CREATE_NO_WINDOW and kw["creationflags"] & pw.CREATE_NEW_PROCESS_GROUP
    assert kw["startupinfo"].wShowWindow == 0 and kw["startupinfo"].dwFlags & 1


def test_hidden_popen_kwargs_posix(monkeypatch):
    monkeypatch.setattr(pw.sys, "platform", "linux")
    assert pw.hidden_popen_kwargs() == {"start_new_session": True}


def test_utf8_env():
    env = pw.utf8_env({"A": "1"}, {"HF_HUB_OFFLINE": "1"})
    assert env == {"A": "1", "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "HF_HUB_OFFLINE": "1"}


def test_kill_tree_uses_taskkill_on_windows(as_windows):
    calls = []

    class R:
        returncode = 0

    def runner(cmd, **kw):
        calls.append((cmd, kw))
        return R()

    assert pw.kill_process_tree(4321, runner=runner) is True
    cmd, kw = calls[0]
    assert cmd == ["taskkill", "/PID", "4321", "/T", "/F"] and kw["creationflags"] == pw.CREATE_NO_WINDOW


def test_kill_tree_falls_back_to_psutil_when_taskkill_fails(as_windows):
    killed = []

    class P:
        def __init__(self, pid): self.pid = pid
        def children(self, recursive): return [type("C", (), {"kill": lambda s: killed.append("child")})()]
        def kill(self): killed.append("parent")

    class PS:
        Process = P

    class R:
        returncode = 128

    assert pw.kill_process_tree(1, runner=lambda *a, **k: R(), psutil_module=PS) is True
    assert killed == ["child", "parent"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX-проверка")
def test_kill_tree_really_kills_children_posix():
    proc = subprocess.Popen([sys.executable, "-c",
                             "import subprocess,sys,time;subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);time.sleep(60)"],
                            **pw.hidden_popen_kwargs())
    import psutil
    import time
    time.sleep(0.6)
    children = psutil.Process(proc.pid).children(recursive=True)
    assert children
    assert pw.kill_process_tree(proc.pid)
    proc.wait(timeout=5)
    time.sleep(0.3)
    assert not any(c.is_running() and c.status() != psutil.STATUS_ZOMBIE for c in children)


def test_list_drives_from_bitmask(as_windows):
    assert pw.list_drives(bitmask=0b1101) == ["A:\\", "C:\\", "D:\\"]
    assert pw.list_drives(bitmask=(1 << 2) | (1 << 25)) == ["C:\\", "Z:\\"]


def test_list_drives_posix(monkeypatch):
    monkeypatch.setattr(pw.sys, "platform", "linux")
    assert pw.list_drives() == ["/"]


def test_is_hidden():
    import stat
    st = os.stat_result((0,) * 10)
    assert pw.is_hidden(".git", st, windows=False) and not pw.is_hidden("a.md", st, windows=False)

    class S:
        st_file_attributes = stat.FILE_ATTRIBUTE_HIDDEN

    class N:
        st_file_attributes = 0

    assert pw.is_hidden("desktop.ini", S(), windows=True)
    assert not pw.is_hidden(".gitignore", N(), windows=True)     # на Windows точка ничего не значит


def test_find_browsers_windows_prefers_edge(as_windows):
    existing = {r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Chrome\chrome.exe"}
    found = pw.find_browsers(env={"ProgramFiles": r"C:\Program Files", "ProgramFiles(x86)": r"C:\Program Files (x86)"},
                             exists=lambda p: p in existing,
                             registry_lookup=lambda exe: r"C:\Chrome\chrome.exe" if exe == "chrome.exe" else None)
    assert [b["name"] for b in found] == ["edge", "chrome"]
    assert found[0]["path"].endswith("msedge.exe")


def test_find_browsers_none(as_windows):
    assert pw.find_browsers(env={}, exists=lambda p: False, registry_lookup=lambda e: None) == []


def test_find_browsers_posix(monkeypatch):
    monkeypatch.setattr(pw.sys, "platform", "linux")
    table = {"google-chrome": "/usr/bin/google-chrome"}
    found = pw.find_browsers(which=table.get)
    assert found == [{"name": "chrome", "path": "/usr/bin/google-chrome"}]


def test_webview2_version_not_windows(monkeypatch):
    monkeypatch.setattr(pw.sys, "platform", "linux")
    assert pw.webview2_version() is None


# --- логика путей Windows (чистые функции, на PureWindowsPath) ---------------
def test_breadcrumbs_windows_cyrillic():
    crumbs = fs.breadcrumbs(r"D:\Документы\проект Альфа", windows=True)
    assert [c["name"] for c in crumbs] == ["D:", "Документы", "проект Альфа"]
    assert [c["path"] for c in crumbs] == ["D:\\", r"D:\Документы", r"D:\Документы\проект Альфа"]


def test_breadcrumbs_posix():
    crumbs = fs.breadcrumbs("/home/u/docs", windows=False)
    assert [c["name"] for c in crumbs] == ["/", "home", "u", "docs"]
    assert crumbs[-1]["path"] == "/home/u/docs"


def test_parent_of_windows_root_is_none():
    assert fs.parent_of("D:\\", windows=True) is None
    assert fs.parent_of(r"D:\a\b", windows=True) == r"D:\a"
    assert fs.parent_of("/", windows=False) is None


def test_normalize_drive_letter_and_quotes():
    assert fs.normalize("D:", windows=True) == "D:\\"
    assert fs.normalize('  "D:\\папка"  ', windows=True) == "D:\\папка"
    assert fs.normalize("~").startswith(str(os.path.expanduser("~")))
    with pytest.raises(fs.FsError):
        fs.normalize("   ")


def test_pure_windows_path_semantics_used_by_naming():
    # D:\docs\a\b.pdf → a__b.md считается по относительным частям
    rel = PureWindowsPath(r"D:\docs\a\b.pdf").relative_to(PureWindowsPath(r"D:\docs")).with_suffix("")
    assert "__".join(rel.parts) == "a__b"


def test_read_env_vars_process_and_windows_registry():
    class Key:
        def __init__(self, items): self.items = items
        def __enter__(self): return self
        def __exit__(self, *a): return False

    class FakeWinreg:
        HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE = "HKCU", "HKLM"
        data = {("HKCU", "Environment"): [("Path", "x", 1), ("OLLAMA_KV_CACHE_TYPE", "q8_0", 1), ("ollama_num_parallel", "2", 1)],
                ("HKLM", r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"): [("OLLAMA_MODELS", r"D:\Модели", 1)]}

        @classmethod
        def OpenKey(cls, hive, path):
            if (hive, path) not in cls.data:
                raise OSError
            return Key(cls.data[(hive, path)])

        @staticmethod
        def EnumValue(key, i):
            if i >= len(key.items):
                raise OSError
            return key.items[i]

    env = pw.read_env_vars("OLLAMA_", environ={"OLLAMA_HOST": "0.0.0.0", "PATH": "x"}, winreg_module=FakeWinreg, windows=True)
    assert env == {"OLLAMA_HOST": {"value": "0.0.0.0", "source": "process"},
                   "OLLAMA_KV_CACHE_TYPE": {"value": "q8_0", "source": "user"},
                   "OLLAMA_NUM_PARALLEL": {"value": "2", "source": "user"},
                   "OLLAMA_MODELS": {"value": r"D:\Модели", "source": "machine"}}
    assert pw.read_env_vars("OLLAMA_", environ={"OLLAMA_X": "1"}, windows=False) == {"OLLAMA_X": {"value": "1", "source": "process"}}


def test_job_object_kill_on_close_calls_in_order(as_windows):
    calls = []

    class K32:
        def CreateJobObjectW(self, a, b):
            calls.append("create")
            return 77

        def SetInformationJobObject(self, job, cls, ref, size):
            calls.append(("set", job, cls, size))
            info = ref._obj
            calls.append(("flags", info.BasicLimitInformation.LimitFlags))
            return 1

        def GetCurrentProcess(self):
            return -1

        def AssignProcessToJobObject(self, job, proc):
            calls.append(("assign", job, proc))
            return 1

    assert pw.kill_children_on_exit(kernel32=K32()) is True
    assert calls[0] == "create" and calls[1][0] == "set" and calls[1][1] == 77 and calls[1][2] == 9
    assert calls[1][3] > 100                                                  # размер структуры JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    assert calls[2] == ("flags", pw.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | pw.JOB_OBJECT_LIMIT_BREAKAWAY_OK)
    assert calls[3] == ("assign", 77, -1)                                     # ТЕКУЩИЙ процесс помещён в задание


@pytest.mark.parametrize("fail_at", ["create", "set", "assign"])
def test_job_object_failures_are_not_fatal(as_windows, fail_at):
    class K32:
        def CreateJobObjectW(self, a, b): return 0 if fail_at == "create" else 5
        def SetInformationJobObject(self, *a): return 0 if fail_at == "set" else 1
        def GetCurrentProcess(self): return -1
        def AssignProcessToJobObject(self, *a): return 0 if fail_at == "assign" else 1

    assert pw.kill_children_on_exit(kernel32=K32()) is False


def test_job_object_noop_on_posix(monkeypatch):
    monkeypatch.setattr(pw.sys, "platform", "linux")
    assert pw.kill_children_on_exit() is False


def test_breakaway_flag_only_on_request(as_windows, monkeypatch):
    monkeypatch.setattr(subprocess, "STARTUPINFO", type("SI", (), {"dwFlags": 0, "wShowWindow": 1}), raising=False)
    assert not pw.hidden_popen_kwargs()["creationflags"] & pw.CREATE_BREAKAWAY_FROM_JOB
    assert pw.hidden_popen_kwargs(breakaway=True)["creationflags"] & pw.CREATE_BREAKAWAY_FROM_JOB


# --------------------------- значок приложения ---------------------------
class FakeUser32:
    def __init__(self, hwnd=77):
        self.hwnd, self.sent, self.loaded = hwnd, [], []

    def FindWindowW(self, cls, title):
        self.title = title
        return self.hwnd

    def LoadImageW(self, inst, path, kind, w, h, flags):
        self.loaded.append((path, w, h))
        return 1000 + w

    def SendMessageW(self, hwnd, msg, wparam, lparam):
        self.sent.append((hwnd, msg, wparam, lparam))


def test_set_window_icon_sends_small_and_big_icons(tmp_path):
    ico = tmp_path / "icon.ico"
    ico.write_bytes(b"ico")
    u = FakeUser32()
    assert pw.set_window_icon(ico, title="FoliAnt", user32=u) is True
    assert u.title == "FoliAnt" and [(w, h) for _, w, h in u.loaded] == [(16, 16), (32, 32)]
    assert u.sent == [(77, pw.WM_SETICON, pw.ICON_SMALL, 1016), (77, pw.WM_SETICON, pw.ICON_BIG, 1032)]


def test_set_window_icon_prefers_the_handle_and_fails_quietly(tmp_path):
    ico = tmp_path / "icon.ico"
    ico.write_bytes(b"ico")
    u = FakeUser32()
    assert pw.set_window_icon(ico, hwnd=5, title="x", user32=u) and not hasattr(u, "title") and u.sent[0][0] == 5
    assert pw.set_window_icon(tmp_path / "нет.ico", hwnd=5, user32=FakeUser32()) is False          # нет файла
    assert pw.set_window_icon(ico, user32=FakeUser32(hwnd=0), title="x") is False                  # окно не найдено
    assert pw.set_window_icon(ico, hwnd=5) is False or pw.is_windows()                   # не Windows — ничего не делаем


def test_set_app_user_model_id():
    class Shell:
        def SetCurrentProcessExplicitAppUserModelID(self, app_id):
            self.app_id = app_id
            return 0
    shell = Shell()
    assert pw.set_app_user_model_id("FoliAnt.App", shell32=shell) is True and shell.app_id == "FoliAnt.App"
    assert pw.set_app_user_model_id("x", shell32=object()) is False


def test_open_in_system_uses_startfile_on_windows_and_xdg_open_elsewhere(monkeypatch, tmp_path):
    f = tmp_path / "a.pdf"
    started, popen_calls = [], []
    monkeypatch.setattr(pw, "is_windows", lambda: True)
    assert pw.open_in_system(f, startfile=started.append) is True and started == [str(f)]
    monkeypatch.setattr(pw, "is_windows", lambda: False)
    monkeypatch.setattr(sys, "platform", "linux")
    assert pw.open_in_system(f, popen=lambda cmd, **kw: popen_calls.append(cmd)) is True and popen_calls == [["xdg-open", str(f)]]

    def boom(cmd, **kw):
        raise OSError("no xdg-open")
    assert pw.open_in_system(f, popen=boom) is False


# --------------------------- прогресс на панели задач ---------------------------
class FakeTaskbar:
    def __init__(self):
        self.calls = []

    def set_state(self, hwnd, flag):
        self.calls.append(("state", hwnd, flag))

    def set_value(self, hwnd, done, total):
        self.calls.append(("value", hwnd, done, total))


def test_taskbar_progress_translates_states_and_percentages():
    fake = FakeTaskbar()
    tp = pw.TaskbarProgress(backend_factory=lambda: fake, threaded=False)
    assert tp.update(7, "normal", 42.3) and fake.calls == [("state", 7, 2), ("value", 7, 423, 1000)]
    fake.calls.clear()
    tp.update(7, "paused", 150)
    assert fake.calls == [("state", 7, 8), ("value", 7, 1000, 1000)]
    fake.calls.clear()
    tp.update(7, "none")
    assert fake.calls == [("state", 7, 0)]                         # у «none» значения нет
    assert tp.update(0, "normal", 1) is False and tp.update(7, "bogus", 1) is False


def test_taskbar_progress_turns_itself_off_after_an_error():
    class Broken:
        def set_state(self, hwnd, flag):
            raise OSError("no COM")
    tp = pw.TaskbarProgress(backend_factory=Broken, threaded=False)
    assert tp.update(7, "normal", 5) is False and tp.update(7, "normal", 6) is False


def test_taskbar_progress_worker_thread_applies_the_latest_state():
    import time
    fake = FakeTaskbar()
    tp = pw.TaskbarProgress(backend_factory=lambda: fake)
    tp.update(7, "normal", 10)
    tp.update(7, "normal", 20)
    for _ in range(100):
        if ("value", 7, 200, 1000) in fake.calls:
            break
        time.sleep(0.02)
    tp.close()
    assert ("value", 7, 200, 1000) in fake.calls


def test_find_window_by_title():
    class U:
        def FindWindowW(self, cls, title):
            return 99 if title == "FoliAnt" else 0
    assert pw.find_window("FoliAnt", user32=U()) == 99 and pw.find_window("x", user32=U()) == 0 and pw.find_window("") == 0

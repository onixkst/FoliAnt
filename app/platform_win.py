"""Платформенно-зависимый код (Windows) в одном месте.

Все функции проверяют платформу через `is_windows()`, поэтому в тестах её
можно подменить (monkeypatch) и проверить Windows-ветки на Linux. Реальное
поведение на Windows проверяется на ПК (docs/CHECKLIST.md, tools/verify_env.py).
"""
from __future__ import annotations

import os
import queue
import shutil
import stat
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path, PureWindowsPath

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
JOB_OBJECT_LIMIT_BREAKAWAY_OK = 0x00000800
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_job_handle: object | None = None       # дескриптор задания живёт, пока жив процесс
WEBVIEW2_CLIENT_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
WM_SETICON = 0x0080
ICON_SMALL, ICON_BIG = 0, 1
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010


def is_windows() -> bool:
    return sys.platform == "win32"


# --- Дочерние процессы -------------------------------------------------------

def hidden_popen_kwargs(*, breakaway: bool = False) -> dict:
    """Аргументы Popen/asyncio.create_subprocess_exec: без окна консоли.

    На Windows: CREATE_NO_WINDOW + скрытый STARTUPINFO + новая группа процессов. `breakaway=True` выводит процесс из
    задания «убить всё при выходе» (см. `kill_children_on_exit`) — для тех, кто должен пережить программу (Ollama).
    На остальных ОС: новая сессия (чтобы можно было убить всю группу).
    """
    if not is_windows():
        return {"start_new_session": True}
    flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP | (CREATE_BREAKAWAY_FROM_JOB if breakaway else 0)
    kwargs: dict = {"creationflags": flags}
    startupinfo_cls = getattr(subprocess, "STARTUPINFO", None)
    if startupinfo_cls is not None:
        si = startupinfo_cls()
        si.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 1)
        si.wShowWindow = 0  # SW_HIDE
        kwargs["startupinfo"] = si
    return kwargs


def kill_children_on_exit(*, kernel32: object | None = None) -> bool:
    """Windows: поместить ТЕКУЩИЙ процесс в задание (Job Object) «убить всех при закрытии».

    Все дочерние процессы (воркер Docling, ollama serve, окно Edge/WebView2) входят в то же задание и завершаются вместе
    с программой при ЛЮБОМ её завершении — в том числе принудительном (закрыли консоль, убили из диспетчера задач, сбой).
    Иначе брошенный воркер остаётся в памяти и держит папку программы. Возвращает True, если задание создано.
    """
    global _job_handle
    if not is_windows() and kernel32 is None:
        return False
    import ctypes

    class IoCounters(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in ("ro", "wo", "oo", "rb", "wb", "ob")]

    class BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", ctypes.c_uint32), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", ctypes.c_uint32),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", ctypes.c_uint32), ("SchedulingClass", ctypes.c_uint32)]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BasicLimits), ("IoInfo", IoCounters), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k = kernel32 if kernel32 is not None else ctypes.windll.kernel32  # type: ignore[attr-defined]
    try:
        job = k.CreateJobObjectW(None, None)
        if not job:
            return False
        info = ExtendedLimits()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_BREAKAWAY_OK
        if not k.SetInformationJobObject(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info)):
            return False
        if not k.AssignProcessToJobObject(job, k.GetCurrentProcess()):
            return False
        _job_handle = job
        return True
    except (OSError, AttributeError):
        return False


def utf8_env(base: dict[str, str] | None = None, extra: dict[str, str] | None = None) -> dict[str, str]:
    """Окружение для дочерних процессов: UTF-8 везде."""
    env = dict(os.environ if base is None else base)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if extra:
        env.update(extra)
    return env


def kill_process_tree(
    pid: int,
    *,
    runner: Callable[..., object] = subprocess.run,
    psutil_module: object | None = None,
) -> bool:
    """Завершить процесс вместе с потомками. Возвращает True, если попытка сделана.

    Windows: `taskkill /PID <pid> /T /F`, затем запасной путь через psutil.
    Прочие ОС: psutil (рекурсивно), затем killpg.
    """
    if is_windows():
        try:
            res = runner(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                creationflags=CREATE_NO_WINDOW,
                check=False,
            )
            if getattr(res, "returncode", 1) == 0:
                return True
        except (OSError, ValueError):
            pass
    return _kill_with_psutil(pid, psutil_module)


def _kill_with_psutil(pid: int, psutil_module: object | None) -> bool:
    ps = psutil_module
    if ps is None:
        try:
            import psutil as ps  # type: ignore[no-redef]
        except ImportError:
            ps = None
    if ps is not None:
        try:
            proc = ps.Process(pid)  # type: ignore[attr-defined]
            victims = proc.children(recursive=True) + [proc]
            for p in victims:
                try:
                    p.kill()
                except Exception:  # процесс мог уже завершиться
                    pass
            return True
        except Exception:
            return False
    if not is_windows():
        import signal
        try:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
            return True
        except OSError:
            return False
    return False


# --- Файловая система --------------------------------------------------------

def list_drives(*, bitmask: int | None = None) -> list[str]:
    """Корни дисков. Windows: GetLogicalDrives; иначе просто `/`."""
    if not is_windows() and bitmask is None:
        return ["/"]
    if bitmask is None:
        import ctypes
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()  # type: ignore[attr-defined]
    return [f"{chr(ord('A') + i)}:\\" for i in range(26) if bitmask & (1 << i)]


def is_hidden(name: str, st: os.stat_result | None, *, windows: bool | None = None) -> bool:
    """Скрытый/системный объект (по атрибутам на Windows, по точке в имени иначе)."""
    win = is_windows() if windows is None else windows
    if win:
        attrs = getattr(st, "st_file_attributes", 0) if st is not None else 0
        return bool(attrs & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM))
    return name.startswith(".")


def common_places() -> list[tuple[str, Path]]:
    """Быстрые места: домашняя папка и стандартные подпапки, если существуют."""
    home = Path.home()
    out: list[tuple[str, Path]] = [("home", home)]
    for key, sub in (("desktop", "Desktop"), ("documents", "Documents"), ("downloads", "Downloads")):
        p = home / sub
        if p.is_dir():
            out.append((key, p))
    return out


# --- Переменные окружения (Ollama для Windows читает пользовательские переменные) ---------

def read_env_vars(prefix: str = "OLLAMA_", *, environ: dict[str, str] | None = None, winreg_module: object | None = None,
                  windows: bool | None = None) -> dict[str, dict[str, str]]:
    """Переменные с заданным префиксом: процесс, пользовательские и системные (реестр Windows).

    Возвращает {имя: {"value": …, "source": process|user|machine}}; значение из реестра приоритетнее переменной процесса не считается:
    для сервера Ollama, запущенного из трея, важны именно пользовательские/системные переменные.
    """
    out: dict[str, dict[str, str]] = {}
    for k, v in (os.environ if environ is None else environ).items():
        if k.upper().startswith(prefix):
            out[k.upper()] = {"value": v, "source": "process"}
    win = is_windows() if windows is None else windows
    if win:
        wr = winreg_module
        if wr is None:
            try:
                import winreg as wr  # type: ignore[no-redef]
            except ImportError:
                return out
        places = (("user", wr.HKEY_CURRENT_USER, "Environment"),  # type: ignore[attr-defined]
                  ("machine", wr.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"))  # type: ignore[attr-defined]
        for source, hive, path in places:
            try:
                with wr.OpenKey(hive, path) as key:  # type: ignore[attr-defined]
                    i = 0
                    while True:
                        name, value, _ = wr.EnumValue(key, i)  # type: ignore[attr-defined]
                        i += 1
                        if name.upper().startswith(prefix):
                            out[name.upper()] = {"value": str(value), "source": source}
            except OSError:
                continue
    return out


# --- Браузеры и WebView2 -----------------------------------------------------

def find_browsers(
    *,
    env: dict[str, str] | None = None,
    exists: Callable[[str], bool] = os.path.exists,
    which: Callable[[str], str | None] = shutil.which,
    registry_lookup: Callable[[str], str | None] | None = None,
) -> list[dict[str, str]]:
    """Найти Edge/Chrome для режима `--app=URL`. Порядок: Edge, Chrome."""
    found: list[dict[str, str]] = []
    if is_windows():
        e = os.environ if env is None else env
        reg = registry_lookup or _registry_app_path
        for name, exe in (("edge", "msedge.exe"), ("chrome", "chrome.exe")):
            path = reg(exe)
            if not path:
                bases = [e.get("ProgramFiles", r"C:\Program Files"),
                         e.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                         e.get("LocalAppData", "")]
                rel = (r"Microsoft\Edge\Application\msedge.exe" if name == "edge"
                       else r"Google\Chrome\Application\chrome.exe")
                for b in bases:
                    cand = str(PureWindowsPath(b) / rel)
                    if b and exists(cand):
                        path = cand
                        break
            if path and exists(path):
                found.append({"name": name, "path": path})
        return found
    for name, candidates in (("edge", ("microsoft-edge", "microsoft-edge-stable")),
                             ("chrome", ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"))):
        for c in candidates:
            p = which(c)
            if p:
                found.append({"name": name, "path": p})
                break
    return found


def _registry_app_path(exe: str) -> str | None:
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return None
    key_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):  # type: ignore[attr-defined]
        try:
            with winreg.OpenKey(hive, key_path) as k:  # type: ignore[attr-defined]
                value, _ = winreg.QueryValueEx(k, "")  # type: ignore[attr-defined]
                if value:
                    return str(value)
        except OSError:
            continue
    return None


def webview2_version() -> str | None:
    """Версия WebView2 Runtime из реестра (None — не найден или не Windows)."""
    if not is_windows():
        return None
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return None
    paths = (
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT_GUID}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT_GUID}"),
        (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT_GUID}"),
    )
    for hive, p in paths:
        try:
            with winreg.OpenKey(hive, p) as k:  # type: ignore[attr-defined]
                value, _ = winreg.QueryValueEx(k, "pv")  # type: ignore[attr-defined]
                if value and value != "0.0.0.0":
                    return str(value)
        except OSError:
            continue
    return None


# --- Открытие файлов -----------------------------------------------------------

def open_in_system(path: Path, *, startfile: Callable[[str], None] | None = None,
                   popen: Callable[..., object] = subprocess.Popen) -> bool:
    """Открыть файл программой по умолчанию (Windows — `os.startfile`, macOS — `open`, прочие — `xdg-open`)."""
    try:
        if is_windows():
            (startfile or os.startfile)(str(path))  # type: ignore[attr-defined]
        else:
            popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                  start_new_session=True)
        return True
    except OSError:
        return False


# --- Значок приложения ---------------------------------------------------------

def set_app_user_model_id(app_id: str, *, shell32: object | None = None) -> bool:
    """Windows: отдельный идентификатор приложения, чтобы на панели задач окно не сливалось со значком python.exe."""
    if shell32 is None:
        if not is_windows():
            return False
        import ctypes
        shell32 = ctypes.windll.shell32  # type: ignore[attr-defined]
    try:
        return shell32.SetCurrentProcessExplicitAppUserModelID(app_id) == 0  # type: ignore[attr-defined]
    except (OSError, AttributeError):
        return False


def find_window(title: str, *, user32: object | None = None) -> int:
    """Дескриптор окна верхнего уровня по точному заголовку (0 — не найдено или не Windows)."""
    if not title:
        return 0
    if user32 is None:
        if not is_windows():
            return 0
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.FindWindowW.restype = wintypes.HWND
        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    try:
        return int(user32.FindWindowW(None, title) or 0)  # type: ignore[attr-defined]
    except (OSError, AttributeError):
        return 0


def set_window_icon(icon_path: Path, *, hwnd: int | None = None, title: str | None = None, user32: object | None = None) -> bool:
    """Windows: задать значок окна (заголовок и панель задач) из `.ico`; окно — по дескриптору или по точному заголовку."""
    if user32 is None:
        if not is_windows():
            return False
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.FindWindowW.restype = wintypes.HWND
        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    try:
        handle = hwnd or (user32.FindWindowW(None, title) if title else 0)  # type: ignore[attr-defined]
        if not handle or not icon_path.is_file():
            return False
        done = False
        for kind, size in ((ICON_SMALL, 16), (ICON_BIG, 32)):
            icon = user32.LoadImageW(None, str(icon_path), IMAGE_ICON, size, size, LR_LOADFROMFILE)  # type: ignore[attr-defined]
            if icon:
                user32.SendMessageW(handle, WM_SETICON, kind, icon)  # type: ignore[attr-defined]
                done = True
        return done
    except (OSError, AttributeError):
        return False


# --- Прогресс на кнопке панели задач (ITaskbarList3) -----------------------------

TBPF = {"none": 0, "indeterminate": 1, "normal": 2, "error": 4, "paused": 8}
_CLSID_TASKBAR_LIST = "{56FDF344-FD6D-11D0-958A-006097C9A090}"
_IID_TASKBAR_LIST3 = "{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}"


class _ComTaskbar:
    """Вызовы ITaskbarList3 через ctypes (таблица виртуальных методов): HrInit=3, SetProgressValue=9, SetProgressState=10."""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort), ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]

        ole32 = ctypes.OleDLL("ole32")
        ole32.CoInitialize(None)
        clsid, iid = GUID(), GUID()
        ole32.CLSIDFromString(_CLSID_TASKBAR_LIST, ctypes.byref(clsid))
        ole32.CLSIDFromString(_IID_TASKBAR_LIST3, ctypes.byref(iid))
        ptr = ctypes.c_void_p()
        ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(ptr))   # 1 = CLSCTX_INPROC_SERVER
        vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        self._ptr = ptr
        ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p)(vtbl[3])(ptr)
        self._set_value = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, wintypes.HWND, ctypes.c_ulonglong, ctypes.c_ulonglong)(vtbl[9])
        self._set_state = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, wintypes.HWND, ctypes.c_int)(vtbl[10])

    def set_state(self, hwnd: int, flag: int) -> None:
        self._set_state(self._ptr, hwnd, flag)

    def set_value(self, hwnd: int, done: int, total: int) -> None:
        self._set_value(self._ptr, hwnd, done, total)


class TaskbarProgress:
    """Прогресс активной задачи на значке программы в панели задач Windows. Все вызовы идут из одного потока:
    COM-объект создаётся и используется там, где он был создан. Любая ошибка отключает прогресс, окно от этого не страдает."""

    def __init__(self, *, backend_factory: Callable[[], object] | None = None, threaded: bool = True) -> None:
        self._factory = backend_factory or _ComTaskbar
        self._threaded = threaded
        self._queue: queue.Queue | None = None
        self._backend: object | None = None
        self._failed = False

    def update(self, hwnd: int, state: str, percent: float = 0.0) -> bool:
        """state: none | indeterminate | normal | paused | error; percent — 0..100 (для normal/paused/error)."""
        if self._failed or not hwnd or state not in TBPF:
            return False
        if not self._threaded:
            self._apply(hwnd, state, percent)
            return not self._failed
        if self._queue is None:
            self._queue = queue.Queue()
            threading.Thread(target=self._loop, name="taskbar-progress", daemon=True).start()
        self._queue.put((hwnd, state, percent))
        return True

    def _loop(self) -> None:
        assert self._queue is not None
        while True:
            item = self._queue.get()
            if item is None or self._failed:
                return
            while not self._queue.empty():            # до окна доходит только последнее состояние
                nxt = self._queue.get()
                if nxt is None:
                    return
                item = nxt
            self._apply(*item)

    def _apply(self, hwnd: int, state: str, percent: float) -> None:
        try:
            if self._backend is None:
                self._backend = self._factory()
            self._backend.set_state(hwnd, TBPF[state])  # type: ignore[attr-defined]
            if state in ("normal", "paused", "error"):
                self._backend.set_value(hwnd, int(max(0.0, min(100.0, percent)) * 10), 1000)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 — нет COM или явная ошибка: прогресс больше не трогаем
            self._failed = True

    def close(self) -> None:
        if self._queue is not None:
            self._queue.put(None)

"""Значок в трее и открытие окна из него — на подменённой библиотеке pystray."""
from __future__ import annotations

from pathlib import Path

from app import tray as T


class FakeBackend:
    class Icon:
        instances: list = []

        def __init__(self, name, image, title, menu):
            self.name, self.image, self.title, self.menu, self.running, self.stopped = name, image, title, menu, False, False
            FakeBackend.Icon.instances.append(self)

        def run_detached(self):
            self.running = True

        def stop(self):
            self.stopped = True

    class MenuItem:
        def __init__(self, text, action, default=False):
            self.text, self.action, self.default = text, action, default

    class Menu:
        def __init__(self, *items):
            self.items = items


def make(**kw):
    FakeBackend.Icon.instances.clear()
    calls = {"open": 0, "quit": 0}
    icon = T.TrayIcon("FoliAnt", Path("icon.png"), on_open=lambda: calls.__setitem__("open", calls["open"] + 1),
                      on_quit=lambda: calls.__setitem__("quit", calls["quit"] + 1), backend=FakeBackend, image_loader=lambda p: f"img:{p}", **kw)
    return icon, calls


def test_tray_menu_opens_the_window_and_quits_in_the_chosen_language():
    icon, calls = make(lang="en")
    assert icon.start() is True
    fake = FakeBackend.Icon.instances[0]
    assert fake.running and fake.image == "img:icon.png" and fake.title == "FoliAnt: running in the background"
    open_item, quit_item = fake.menu.items
    assert (open_item.text, quit_item.text) == ("Open window", "Quit") and open_item.default
    open_item.action(None, None)
    quit_item.action(None, None)
    assert calls == {"open": 1, "quit": 1}
    assert icon.start() is True and len(FakeBackend.Icon.instances) == 1          # повторный запуск значок не дублирует
    icon.stop()
    assert fake.stopped


def test_russian_labels_by_default():
    icon, _ = make()
    icon.start()
    assert [i.text for i in FakeBackend.Icon.instances[0].menu.items] == ["Открыть окно", "Выход"]


def test_missing_library_means_no_icon_but_no_crash():
    icon = T.TrayIcon("FoliAnt", Path("icon.png"), on_open=lambda: None, on_quit=lambda: None, backend=None,
                      image_loader=lambda p: (_ for _ in ()).throw(ImportError("no PIL")))
    assert icon.start() is False
    icon.stop()


def test_spawn_window_starts_a_new_start_py_process(tmp_path):
    seen = []
    assert T.spawn_window(tmp_path, popen=lambda cmd, **kw: seen.append((cmd, kw))) is True
    cmd, kw = seen[0]
    assert cmd[-1] == str(tmp_path / "start.py") and "-X" in cmd and kw["cwd"] == str(tmp_path)

    def boom(cmd, **kw):
        raise OSError("x")
    assert T.spawn_window(tmp_path, popen=boom) is False

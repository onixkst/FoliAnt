"""tools/check_wheels.py: разбор requirements и формирование команд pip (сеть подменена)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import check_wheels as cw  # noqa: E402


def test_read_requirements_strips_markers_comments_and_pywebview(tmp_path):
    p = tmp_path / "r.txt"
    p.write_text("# c\nfastapi==1.0  # x\nnumpy>=2.2,<3   # y\n\n-r other.txt\npywebview>=5.0; sys_platform == \"win32\"\n"
                 "psutil==7.0; python_version>'3'\n", encoding="utf-8")
    assert cw.read_requirements(p) == ["fastapi==1.0", "numpy>=2.2,<3", "psutil==7.0"]


def test_real_requirements_are_parseable_and_pinned():
    reqs = cw.read_requirements(cw.ROOT / "requirements.txt")
    names = {r.split("=")[0].split(">")[0].split("<")[0] for r in reqs}
    assert {"fastapi", "uvicorn", "httpx", "numpy", "psutil"} <= names
    assert "pywebview" not in names and not any(r.startswith("docling") or r.startswith("torch") for r in reqs)


def test_download_command_targets_windows_python312(tmp_path):
    cmd = cw.pip_download_cmd("3.12", tmp_path, ["a", "b"], no_deps=True)
    assert cmd[cmd.index("--platform") + 1] == "win_amd64" and cmd[cmd.index("--python-version") + 1] == "3.12"
    assert cmd[cmd.index("--abi") + 1] == "cp312" and "--only-binary=:all:" in cmd and "--no-deps" in cmd
    assert cmd[-2:] == ["a", "b"]


def test_check_uses_runner_and_reports_failures(tmp_path):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        bad = "pythonnet" in cmd
        return subprocess.CompletedProcess(cmd, 1 if bad else 0, "", "ERROR: nope" if bad else "")

    rows = cw.check(["3.12"], cw.ROOT / "requirements.txt", run=fake_run)
    failed = [r["group"] for r in rows if not r["ok"]]
    assert failed == ["Windows: pythonnet"]
    assert len(calls) >= 1 + len(cw.WIN_EXTRAS)

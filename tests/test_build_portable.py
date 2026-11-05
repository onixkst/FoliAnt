"""Сборка комплекта установки (tools/build_portable.py), установщик (tools/installer) и gen_licenses.py — сеть и pip подменены."""
from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from conftest import ROOT

sys.path.insert(0, str(ROOT / "tools"))
import build_portable as bp  # noqa: E402
import gen_licenses as gl  # noqa: E402


def make_wheel(dirpath: Path, name: str, version: str = "1.0", *, tag: str = "py3-none-any", license_text: str | None = "MIT License text") -> Path:
    dist = f"{name}-{version}"
    w = dirpath / f"{dist}-{tag}.whl"
    with zipfile.ZipFile(w, "w") as z:
        z.writestr(f"{name}/__init__.py", "")
        z.writestr(f"{dist}.dist-info/METADATA", f"Name: {name}\nVersion: {version}\n")
        if license_text:
            z.writestr(f"{dist}.dist-info/licenses/LICENSE", license_text)
    return w


@pytest.fixture
def parts(tmp_path):
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    for n in bp.REQUIRED_PACKAGES:
        binary = n in bp.BINARY_PACKAGES
        make_wheel(wheels, n.replace("-", "_"), tag="cp312-cp312-win_amd64" if binary else "py3-none-any")
    installer = tmp_path / "python-installer.exe"
    installer.write_bytes(b"MZ")
    return {"wheels": wheels, "installer": installer}


def build(tmp_path, parts, name="out", **kw):
    return bp.build(tmp_path / name, python_installer=parts["installer"], wheels_dir=parts["wheels"], log=lambda s: None, **kw)


# ---------------------------------- состав -------------------------------------------------------------------
def test_collect_files_includes_the_program_and_excludes_tests_reports_data():
    files = {p.as_posix() for p in bp.collect_files()}
    assert {"start.py", "Start.bat", "PYTHON_VERSION", "app/main.py", "static/index.html", "static/img/icon.ico", "i18n/ru.json",
            "workers/docling_worker.py", "requirements.txt", "static/vendor/pdfjs/pdf.min.mjs", "tools/verify_env.py"} <= files
    assert not any(f.startswith(("tests/", "reports/", "data/", ".venv/", "node_modules/")) or "__pycache__" in f or f.endswith((".pyc", ".db")) for f in files)
    assert not any(f.startswith("tools/") and f not in {"tools/" + n for n in bp.INCLUDE_TOOLS} for f in files)       # заглушки и генераторы не нужны


@pytest.mark.parametrize("name", ["Start.bat", "Setup.bat", "tools/installer/Install.bat"])
def test_bat_files_are_ascii_only(name):
    (ROOT / name).read_bytes().decode("ascii")                               # cmd.exe портит не-ASCII в .bat


def test_start_bat_prefers_the_venv_and_runs_python_in_utf8_mode():
    text = (ROOT / "Start.bat").read_text()
    assert ".venv\\Scripts\\python.exe" in text and ".venv\\Scripts\\pythonw.exe" in text and text.count("-X utf8") >= 2
    assert text.index(".venv\\Scripts") < text.index("where py")             # сначала venv, потом системный Python


def test_setup_bat_creates_the_venv_for_the_version_from_python_version_file():
    text = (ROOT / "Setup.bat").read_text()
    assert "PYTHON_VERSION" in text and "-m venv .venv" in text and "requirements.txt" in text


def test_install_bat_reads_the_version_and_installs_python_when_missing():
    text = (ROOT / "tools" / "installer" / "Install.bat").read_text()
    assert "PYTHON_VERSION" in text and 'python-%PYVER%-amd64.exe' in text and "start \"\" /wait" in text and "install.py" in text
    assert "InstallAllUsers=0" in text                                       # без прав администратора


def test_python_version_file_is_the_single_source_of_the_target_version():
    from app.config import python_matches_target, target_python_version
    version = (ROOT / "PYTHON_VERSION").read_text(encoding="utf-8").strip()
    assert version == target_python_version() and version.count(".") == 2
    major, minor = (int(x) for x in version.split(".")[:2])
    assert python_matches_target((major, minor, 99)) and not python_matches_target((major, minor + 1, 0))


# ---------------------------------- колёса ----------------------------------------------------------------------
def test_fetch_wheels_downloads_for_windows_and_builds_pure_sdists(tmp_path):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        if "proxy_tools" in cmd and "download" in cmd:                    # у чистого пакета колеса нет — собираем
            return subprocess.CompletedProcess(cmd, 1, "", "no wheel")
        if "wheel" in cmd:
            make_wheel(tmp_path / "w", "proxy_tools")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    (tmp_path / "w").mkdir()
    req = tmp_path / "r.txt"
    req.write_text("fastapi==1\nnumpy>=2\npywebview>=5; sys_platform == 'win32'\n", encoding="utf-8")
    wheels = bp.fetch_wheels("3.12", tmp_path / "w", req, run)
    first = calls[0]
    assert first[first.index("--platform") + 1] == "win_amd64" and "--only-binary=:all:" in first and first[-2:] == ["fastapi==1", "numpy>=2"]
    pkgs = {c[-1] for c in calls[1:] if "download" in c}
    assert {"pywebview", "pythonnet", "clr_loader", "proxy_tools"} <= pkgs
    assert any("wheel" in c and "--no-deps" in c for c in calls) and [w.name.split("-")[0] for w in wheels] == ["proxy_tools"]


def test_fetch_wheels_reports_the_failed_package(tmp_path):
    def run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1 if "pythonnet" in cmd else 0, "", "ERROR: no matching distribution")
    req = tmp_path / "r.txt"
    req.write_text("fastapi==1\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="pythonnet"):
        bp.fetch_wheels("3.12", tmp_path / "w", req, run)


def test_collect_licenses_reads_the_wheels_directly(tmp_path):
    wheels = [make_wheel(tmp_path, "withlic"), make_wheel(tmp_path, "nolic", license_text=None)]
    dst = tmp_path / "LICENSES"
    assert bp.collect_licenses(wheels, dst) == 2
    assert (dst / "withlic-1.0" / "LICENSE").read_text() == "MIT License text"
    assert "nolic-1.0" in (dst / "nolic-1.0" / "LICENSE-from-METADATA.txt").read_text()


# ---------------------------------- сборка и проверка ----------------------------------------------------------------
def test_build_produces_a_complete_verified_package(tmp_path, parts):
    out = build(tmp_path, parts, "FoliAnt-setup")
    assert bp.verify_bundle(out) == []
    version = (ROOT / "PYTHON_VERSION").read_text(encoding="utf-8").strip()
    assert (out / "python" / f"python-{version}-amd64.exe").is_file() and (out / "PYTHON_VERSION").read_text().strip() == version
    assert (out / "program" / "PYTHON_VERSION").read_text().strip() == version
    assert (out / "Install.bat").is_file() and (out / "install.py").is_file() and len(list((out / "wheels").glob("*.whl"))) == len(bp.REQUIRED_PACKAGES)
    assert not (out / "program" / "data").exists() and "install.py" not in {p.name for p in (out / "program").iterdir()}
    assert (out / "program" / "LICENSES" / "fastapi-1.0" / "LICENSE").read_text() == "MIT License text"
    assert (out / "README-INSTALL.txt").read_text(encoding="utf-8").count("Install.bat") >= 3
    mf = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert mf["python"] == version and mf["version"] and any(f["path"] == "program/start.py" for f in mf["files"])


def test_build_uses_the_requested_python_version(tmp_path, parts):
    with pytest.raises(RuntimeError, match="cp313"):                           # колёса cp312 не подходят для Python 3.13
        build(tmp_path, parts, py_version="3.13.1")
    for w in parts["wheels"].glob("*cp312*"):
        w.rename(w.with_name(w.name.replace("cp312", "cp313")))
    out = build(tmp_path, parts, py_version="3.13.1")
    assert (out / "python" / "python-3.13.1-amd64.exe").is_file() and (out / "PYTHON_VERSION").read_text().strip() == "3.13.1"


def test_verify_detects_tampering_missing_packages_and_junk(tmp_path, parts):
    out = build(tmp_path, parts)
    (out / "program" / "app" / "main.py").write_text("# tampered\n", encoding="utf-8")
    assert any("файл изменён: program/app/main.py" in p for p in bp.verify_bundle(out))
    (out / "program" / "i18n" / "ru.json").unlink()
    assert any("нет файла program/i18n/ru.json" in p for p in bp.verify_bundle(out))
    (out / "program" / "tests").mkdir()
    (out / "program" / "app" / "__pycache__").mkdir()
    probs = bp.verify_bundle(out)
    assert any("лишняя папка tests" in p for p in probs) and any("__pycache__" in p for p in probs)
    next((out / "wheels").glob("numpy-*")).unlink()
    assert any("нет пакета numpy" in p for p in bp.verify_bundle(out))


def test_verify_requires_windows_binary_wheels_and_the_python_installer(tmp_path, parts):
    out = build(tmp_path, parts)
    next((out / "python").iterdir()).unlink()
    assert any("установщика python" in p for p in bp.verify_bundle(out))
    for w in parts["wheels"].glob("numpy-*"):
        w.unlink()
    make_wheel(parts["wheels"], "numpy", "2.0", tag="cp312-cp312-manylinux_2_17_x86_64")
    with pytest.raises(RuntimeError, match="не для Windows"):
        build(tmp_path, parts, "o2")


def test_build_fails_loudly_on_an_incomplete_wheel_set(tmp_path, parts):
    for w in parts["wheels"].glob("httpx-*"):
        w.unlink()
    with pytest.raises(RuntimeError, match="нет пакета httpx"):
        build(tmp_path, parts)


def test_zip_contains_the_folder_with_installer_python_and_wheels(tmp_path, parts):
    out = build(tmp_path, parts, "FoliAnt-setup")
    with zipfile.ZipFile(bp.make_zip(out)) as zf:
        names = zf.namelist()
    version = (ROOT / "PYTHON_VERSION").read_text(encoding="utf-8").strip()
    assert {"FoliAnt-setup/Install.bat", "FoliAnt-setup/install.py", f"FoliAnt-setup/python/python-{version}-amd64.exe",
            "FoliAnt-setup/program/start.py"} <= set(names)


def test_main_verify_mode_and_error_exit_code(tmp_path, parts, capsys):
    out = build(tmp_path, parts)
    assert bp.main(["--verify", str(out)]) == 0 and "цел" in capsys.readouterr().out
    (out / "program" / "start.py").unlink()
    assert bp.main(["--verify", str(out)]) == 1
    assert bp.main(["--out", str(tmp_path / "x"), "--python-installer", str(parts["installer"]), "--wheels-dir", str(tmp_path / "empty")]) == 1


# ---------------------------------- установщик ----------------------------------------------------------------------
@pytest.fixture
def inst():
    sys.path.insert(0, str(ROOT / "tools" / "installer"))
    import install
    yield install
    sys.path.remove(str(ROOT / "tools" / "installer"))


def make_package(tmp_path: Path, wheel_name="fakelib") -> Path:
    """Крошечный комплект: программа с start.py/app/, одно настоящее колесо и manifest.json."""
    pkg = tmp_path / "pkg"
    (pkg / "program" / "app").mkdir(parents=True)
    (pkg / "program" / "start.py").write_text("print('start')\n", encoding="utf-8")
    (pkg / "program" / "app" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "program" / "requirements.txt").write_text(f"{wheel_name}==1.0\n", encoding="utf-8")
    (pkg / "wheels").mkdir()
    w = pkg / "wheels" / f"{wheel_name}-1.0-py3-none-any.whl"
    with zipfile.ZipFile(w, "w") as z:
        z.writestr(f"{wheel_name}.py", "VALUE = 1\n")
        z.writestr(f"{wheel_name}-1.0.dist-info/METADATA", f"Metadata-Version: 2.1\nName: {wheel_name}\nVersion: 1.0\n")
        z.writestr(f"{wheel_name}-1.0.dist-info/WHEEL", "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        z.writestr(f"{wheel_name}-1.0.dist-info/RECORD", f"{wheel_name}.py,,\n{wheel_name}-1.0.dist-info/METADATA,,\n{wheel_name}-1.0.dist-info/WHEEL,,\n{wheel_name}-1.0.dist-info/RECORD,,\n")
    major, minor = sys.version_info[:2]
    (pkg / "manifest.json").write_text(json.dumps({"name": "FoliAnt-setup", "version": "1.2.3", "python": f"{major}.{minor}.0"}), encoding="utf-8")
    return pkg


def test_installer_creates_a_venv_and_installs_the_wheels_offline(tmp_path, inst, capsys):
    pkg = make_package(tmp_path)
    target = tmp_path / "Мой каталог" / "FoliAnt"
    smoke_ran = []

    def runner(cmd, **kw):
        if "-c" in cmd:                                                    # проверку импорта FastAPI и др. на Linux не выполнить: подменяем
            smoke_ran.append(cmd)
            return subprocess.CompletedProcess(cmd, 0)
        return subprocess.run(cmd, **kw)
    rc = inst.main(["--target", str(target), "--no-shortcuts"], input_fn=lambda q: "", runner=runner, package=pkg)
    assert rc == 0, capsys.readouterr().out
    py = inst.venv_python(target / ".venv")
    assert py.is_file() and (target / "start.py").is_file() and (target / "app" / "__init__.py").is_file() and (target / "data").is_dir()
    assert subprocess.run([str(py), "-c", "import fakelib; assert fakelib.VALUE == 1"]).returncode == 0       # колесо поставлено без сети
    assert smoke_ran and "import app.main" in smoke_ran[0][-1]


def test_installer_keeps_user_data_and_replaces_old_program_files_on_update(tmp_path, inst):
    pkg = make_package(tmp_path)
    target = tmp_path / "app"
    (target / "app").mkdir(parents=True)
    (target / "app" / "old_module.py").write_text("x", encoding="utf-8")
    (target / "start.py").write_text("old", encoding="utf-8")
    (target / "data").mkdir()
    (target / "data" / "app.db").write_text("мои данные", encoding="utf-8")
    inst.copy_program(pkg / "program", target)
    assert not (target / "app" / "old_module.py").exists() and (target / "start.py").read_text(encoding="utf-8").startswith("print")
    assert (target / "data" / "app.db").read_text(encoding="utf-8") == "мои данные"


def test_installer_asks_for_the_folder_and_rejects_the_package_folder(tmp_path, inst, capsys):
    pkg = make_package(tmp_path)
    answers = iter([str(pkg / "inside"), str(tmp_path / "good")])               # внутрь комплекта нельзя → вторая попытка
    args = inst.argparse.Namespace(target=None, yes=False)
    assert inst.choose_target(args, lambda q: next(answers), pkg) == tmp_path / "good"
    assert "внутрь папки самого комплекта" in capsys.readouterr().out
    assert inst.check_target(pkg / "wheels", pkg) is not None and inst.check_target(tmp_path / "other", pkg) is None


def test_installer_refuses_a_foreign_python_and_a_missing_manifest(tmp_path, inst, capsys):
    pkg = make_package(tmp_path)
    (pkg / "manifest.json").write_text(json.dumps({"version": "1", "python": "2.7.18"}), encoding="utf-8")
    assert inst.main(["--target", str(tmp_path / "t"), "--yes"], package=pkg) == 1 and "нужен Python 2.7" in capsys.readouterr().out
    assert inst.main(["--target", str(tmp_path / "t")], package=tmp_path / "empty") == 1 and "manifest.json" in capsys.readouterr().out


def test_installer_stops_when_a_step_fails(tmp_path, inst, capsys):
    pkg = make_package(tmp_path)
    rc = inst.main(["--target", str(tmp_path / "t"), "--no-shortcuts"], input_fn=lambda q: "",
                   runner=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 3), package=pkg)
    assert rc == 1 and "завершилась с кодом 3" in capsys.readouterr().out


def test_shortcut_script_targets_pythonw_in_the_venv_and_escapes_quotes(inst, tmp_path):
    script = inst.shortcut_script("FoliAnt", Path(r"C:\Users\O'Neil\FoliAnt\.venv\Scripts\pythonw.exe"), "-X utf8 start.py",
                                  Path(r"C:\Users\O'Neil\FoliAnt"), Path(r"C:\Users\O'Neil\FoliAnt\static\img\icon.ico"))
    assert "O''Neil" in script and "pythonw.exe" in script and "icon.ico" in script and "GetFolderPath('Desktop')" in script and "GetFolderPath('Programs')" in script


# ---------------------------------- лицензии -------------------------------------------------------------------------
def test_gen_licenses_collects_python_packages_and_vendor_files(tmp_path):
    lic = tmp_path / "LICENSES"
    (lic / "fastapi-1.0").mkdir(parents=True)
    (lic / "fastapi-1.0" / "LICENSE").write_text("MIT text", encoding="utf-8")
    text = gl.render(lic, ROOT / "static" / "vendor")
    assert "fastapi-1.0" in text and "MIT text" in text and "pdfjs-dist 6.5.438" in text and "preact" in text.lower()
    assert "Apache License" in text                                          # лицензия pdf.js
    out = tmp_path / "T.txt"
    assert gl.main(["--from", str(lic), "--out", str(out)]) == 0 and out.read_text(encoding="utf-8").startswith("FoliAnt")
    assert gl.main(["--from", str(tmp_path / "нет")]) == 1


def test_committed_third_party_licenses_cover_the_runtime_dependencies():
    text = (ROOT / "THIRD_PARTY_LICENSES.txt").read_text(encoding="utf-8")
    for name in ("fastapi", "uvicorn", "httpx", "numpy", "psutil", "pypdfium2", "openpyxl", "snowballstemmer", "rapidfuzz", "pywebview", "pystray", "pillow", "pdfjs-dist"):
        assert name.lower() in text.lower(), name


def test_licenses_api_serves_the_full_text(client):
    r = client.get("/api/system/licenses").json()
    assert r["text_available"] and "THIRD_PARTY_LICENSES.txt" in r["files"]
    assert "third-party licenses" in client.get("/api/system/licenses/text").json()["text"]

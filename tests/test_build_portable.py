"""M7: tools/build_portable.py и gen_licenses.py — состав комплекта, встроенный Python, колёса, манифест, проверка (сеть подменена)."""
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


def make_wheel(dirpath: Path, name: str, version: str = "1.0", *, binary: bool = False, license_text: str | None = "MIT License text") -> Path:
    dist = f"{name}-{version}"
    w = dirpath / f"{dist}-py3-none-any.whl"
    with zipfile.ZipFile(w, "w") as z:
        z.writestr(f"{name}/__init__.py", "")
        if binary:
            z.writestr(f"{name}/core.cp312-win_amd64.pyd", b"MZ")
        z.writestr(f"{dist}.dist-info/METADATA", f"Name: {name}\nVersion: {version}\n")
        if license_text:
            z.writestr(f"{dist}.dist-info/licenses/LICENSE", license_text)
    return w


def make_embed(dirpath: Path) -> Path:
    z = dirpath / "embed.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("python.exe", b"MZ")
        zf.writestr("pythonw.exe", b"MZ")
        zf.writestr("python312.zip", b"PK")
        zf.writestr("python312._pth", "python312.zip\n.\n\n# Uncomment to run site.main() automatically\n#import site\n")
    return z


@pytest.fixture
def parts(tmp_path):
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    for n in bp.REQUIRED_PACKAGES:
        make_wheel(wheels, n, binary=(n == "numpy"))
    return {"wheels": wheels, "embed": make_embed(tmp_path)}


# ---------------------------------- состав -------------------------------------------------------------------
def test_collect_files_includes_the_program_and_excludes_tests_reports_data():
    files = {p.as_posix() for p in bp.collect_files()}
    assert {"start.py", "Start.bat", "app/main.py", "static/index.html", "i18n/ru.json", "workers/docling_worker.py", "requirements.txt",
            "static/vendor/pdfjs/pdf.min.mjs", "tools/verify_env.py", "tools/build_portable.py"} <= files
    assert not any(f.startswith(("tests/", "reports/", "data/", ".venv/", "node_modules/")) or "__pycache__" in f or f.endswith((".pyc", ".db")) for f in files)
    assert not any(f.startswith("tools/") and f not in {"tools/" + n for n in bp.INCLUDE_TOOLS} for f in files)       # заглушки и генераторы не нужны


def test_start_bat_is_ascii_only_and_uses_the_portable_python_in_utf8_mode():
    raw = (ROOT / "Start.bat").read_bytes()
    raw.decode("ascii")                                                  # cmd.exe портит не-ASCII в .bat
    text = raw.decode()
    assert 'python\\python.exe' in text and "-X utf8" in text and text.count("-X utf8") >= 2     # у встроенного Python переменные окружения игнорируются


# ---------------------------------- встроенный Python и колёса --------------------------------------------------
def test_patch_pth_enables_site_packages_and_import_site(tmp_path):
    py = tmp_path / "py"
    py.mkdir()
    (py / "python312._pth").write_text("python312.zip\n.\n\n#import site\n", encoding="utf-8")
    bp.patch_pth(py)
    lines = (py / "python312._pth").read_text(encoding="utf-8").splitlines()
    assert lines == ["python312.zip", ".", "Lib\\site-packages", "import site"]
    bp.patch_pth(py)                                                      # повторный вызов ничего не дублирует
    assert (py / "python312._pth").read_text(encoding="utf-8").splitlines() == lines
    with pytest.raises(FileNotFoundError):
        bp.patch_pth(tmp_path)


def test_unpack_wheel_is_equivalent_to_installing_it(tmp_path):
    w = make_wheel(tmp_path, "somepkg", binary=True)
    site = tmp_path / "site"
    top = bp.unpack_wheel(w, site)
    assert (site / "somepkg" / "__init__.py").exists() and (site / "somepkg" / "core.cp312-win_amd64.pyd").exists()
    assert (site / "somepkg-1.0.dist-info" / "METADATA").exists() and top == ["somepkg"]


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


# ---------------------------------- сборка и проверка ----------------------------------------------------------------
def test_build_produces_a_complete_verified_bundle(tmp_path, parts):
    out = bp.build(tmp_path / "out" / "DocLens-portable", embed_zip=parts["embed"], wheels_dir=parts["wheels"], log=lambda s: None)
    assert bp.verify_bundle(out) == []
    site = out / "python" / "Lib" / "site-packages"
    assert (site / "fastapi" / "__init__.py").exists() and (site / "numpy" / "core.cp312-win_amd64.pyd").exists()
    assert (out / "data").is_dir() and (out / "README-PORTABLE.txt").read_text(encoding="utf-8").count("Start.bat") >= 3
    assert (out / "LICENSES" / "fastapi-1.0" / "LICENSE").read_text() == "MIT License text"          # лицензия лежит по имени пакета (без «.dist»)
    mf = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert mf["python"] == bp.DEFAULT_PY and mf["version"] and any(f["path"] == "start.py" for f in mf["files"]) and not any(f["path"].startswith("data/") for f in mf["files"])
    assert any(f["path"] == "python/Lib/site-packages/fastapi/__init__.py" for f in mf["files"])


def test_verify_detects_tampering_missing_packages_and_junk(tmp_path, parts):
    out = bp.build(tmp_path / "o", embed_zip=parts["embed"], wheels_dir=parts["wheels"], log=lambda s: None)
    (out / "app" / "main.py").write_text("# tampered\n", encoding="utf-8")
    assert any("файл изменён: app/main.py" in p for p in bp.verify_bundle(out))
    (out / "i18n" / "ru.json").unlink()
    assert any("нет файла i18n/ru.json" in p for p in bp.verify_bundle(out))
    (out / "tests").mkdir()
    (out / "app" / "__pycache__").mkdir()
    probs = bp.verify_bundle(out)
    assert any("лишняя папка tests" in p for p in probs) and any("__pycache__" in p for p in probs)
    import shutil
    shutil.rmtree(out / "python" / "Lib" / "site-packages" / "numpy")
    shutil.rmtree(next((out / "python" / "Lib" / "site-packages").glob("numpy-*.dist-info")))
    assert any("нет пакета numpy" in p for p in bp.verify_bundle(out))


def test_verify_requires_site_packages_in_pth_and_windows_binaries(tmp_path, parts):
    out = bp.build(tmp_path / "o", embed_zip=parts["embed"], wheels_dir=parts["wheels"], log=lambda s: None)
    (out / "python" / "python312._pth").write_text("python312.zip\n.\n", encoding="utf-8")
    assert any("site-packages" in p for p in bp.verify_bundle(out))
    out2 = bp.build(tmp_path / "o2", embed_zip=parts["embed"], wheels_dir=parts["wheels"], log=lambda s: None)
    for pyd in (out2 / "python" / "Lib" / "site-packages" / "numpy").glob("*.pyd"):
        pyd.unlink()
    assert any("numpy" in p and ".pyd" in p for p in bp.verify_bundle(out2))


def test_build_fails_loudly_on_an_incomplete_wheel_set(tmp_path, parts):
    for w in parts["wheels"].glob("httpx-*"):
        w.unlink()
    with pytest.raises(RuntimeError, match="нет пакета httpx"):
        bp.build(tmp_path / "o", embed_zip=parts["embed"], wheels_dir=parts["wheels"], log=lambda s: None)


def test_zip_contains_the_folder_and_smoke_command_targets_embedded_python(tmp_path, parts):
    out = bp.build(tmp_path / "DocLens-portable", embed_zip=parts["embed"], wheels_dir=parts["wheels"], log=lambda s: None)
    z = bp.make_zip(out)
    with zipfile.ZipFile(z) as zf:
        names = zf.namelist()
    assert "DocLens-portable/Start.bat" in names and "DocLens-portable/python/python.exe" in names
    cmd = bp.smoke_command(out)
    assert cmd[0].endswith("python.exe") and "-X" in cmd and "import fastapi" in cmd[-1] and "import app.main" in cmd[-1]


def test_main_verify_mode_and_error_exit_code(tmp_path, parts, capsys):
    out = bp.build(tmp_path / "o", embed_zip=parts["embed"], wheels_dir=parts["wheels"], log=lambda s: None)
    assert bp.main(["--verify", str(out)]) == 0 and "цел" in capsys.readouterr().out
    (out / "start.py").unlink()
    assert bp.main(["--verify", str(out)]) == 1
    assert bp.main(["--out", str(tmp_path / "x"), "--embed-zip", str(parts["embed"]), "--wheels-dir", str(tmp_path / "empty")]) == 1


# ---------------------------------- лицензии -------------------------------------------------------------------------
def test_gen_licenses_collects_python_packages_and_vendor_files(tmp_path):
    lic = tmp_path / "LICENSES"
    (lic / "fastapi-1.0").mkdir(parents=True)
    (lic / "fastapi-1.0" / "LICENSE").write_text("MIT text", encoding="utf-8")
    text = gl.render(lic, ROOT / "static" / "vendor")
    assert "fastapi-1.0" in text and "MIT text" in text and "pdfjs-dist 6.5.438" in text and "preact" in text.lower()
    assert "Apache License" in text                                          # лицензия pdf.js
    out = tmp_path / "T.txt"
    assert gl.main(["--from", str(lic), "--out", str(out)]) == 0 and out.read_text(encoding="utf-8").startswith("DocLens")
    assert gl.main(["--from", str(tmp_path / "нет")]) == 1


def test_committed_third_party_licenses_cover_the_runtime_dependencies():
    text = (ROOT / "THIRD_PARTY_LICENSES.txt").read_text(encoding="utf-8")
    for name in ("fastapi", "uvicorn", "httpx", "numpy", "psutil", "pypdfium2", "openpyxl", "snowballstemmer", "rapidfuzz", "pywebview", "pdfjs-dist"):
        assert name.lower() in text.lower(), name


def test_licenses_api_serves_the_full_text(client):
    r = client.get("/api/system/licenses").json()
    assert r["text_available"] and "THIRD_PARTY_LICENSES.txt" in r["files"]
    assert "third-party licenses" in client.get("/api/system/licenses/text").json()["text"]

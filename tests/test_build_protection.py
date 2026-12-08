import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def build_module(monkeypatch):
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    monkeypatch.syspath_prepend(str(scripts))
    spec = importlib.util.spec_from_file_location(
        "build_protection_script", scripts / "build_protection.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("build_failure", [False, True])
def test_fresh_protection_build_keeps_original_gui_and_worker_and_uses_separate_uac_host(
    build_module, tmp_path, monkeypatch, build_failure
):
    environment_before = {name: os.environ.get(name) for name in ("PATH", "PYINSTALLER_CONFIG_DIR")}
    directory_before = Path.cwd()
    source = tmp_path / "dist/old/GazeMouse"
    source.mkdir(parents=True)
    (tmp_path / "work").mkdir()
    (source / "GazeMouse.exe").write_bytes(b"original unelevated GUI")
    (source / "GazeMouse-CameraWorker").mkdir()
    (source / "GazeMouse-CameraWorker/worker.exe").write_bytes(b"original worker")
    (source / "_internal").mkdir()
    (source / "_internal/model.task").write_bytes(b"original model")
    monkeypatch.setattr(build_module, "__file__", str(tmp_path / "scripts/build_protection.py"))
    inspections, calls = [], []
    monkeypatch.setattr(build_module, "inspect_package", inspections.append)
    helper_inspections = []
    monkeypatch.setattr(
        build_module,
        "inspect_helper",
        lambda directory: helper_inspections.append(directory) or {"helper_executed": False},
    )

    def run(arguments):
        calls.append(arguments)
        if build_failure:
            raise RuntimeError("synthetic build failure")
        helper = Path(arguments[arguments.index("--distpath") + 1]) / "GazeMouse-Protection"
        helper.mkdir(parents=True)
        (helper / "GazeMouse-Protection.exe").write_bytes(b"never executed helper")
        (helper / "_protection").mkdir()
        (helper / "_protection/host.dll").write_bytes(b"never loaded")

    monkeypatch.setitem(sys.modules, "PyInstaller.__main__", SimpleNamespace(run=run))
    output = tmp_path / "dist/new/Protection"
    if build_failure:
        with pytest.raises(RuntimeError, match="synthetic build failure"):
            build_module.build(source, output)
        assert list((tmp_path / "work").glob("protection-build-*"))
        assert {name: os.environ.get(name) for name in environment_before} == environment_before
        assert Path.cwd() == directory_before
        return
    build_module.build(source, output)
    assert {name: os.environ.get(name) for name in environment_before} == environment_before
    assert Path.cwd() == directory_before
    assert inspections == [source]
    assert (output / "GazeMouse.exe").read_bytes() == (source / "GazeMouse.exe").read_bytes()
    assert (output / "GazeMouse-CameraWorker/worker.exe").read_bytes() == b"original worker"
    assert (output / "_internal/model.task").read_bytes() == b"original model"
    assert (output / "GazeMouse-Protection.exe").read_bytes() == b"never executed helper"
    assert "--uac-admin" in calls[0] and "--windowed" in calls[0]
    assert len(helper_inspections) == 2 and helper_inspections[-1] == output
    assert calls[0][calls[0].index("--contents-directory") + 1] == "_protection"
    with pytest.raises(FileExistsError):
        build_module.build(source, output)
    assert len(calls) == 1


def test_protection_build_rejects_arbitrary_install_path_before_build_or_writes(
    build_module, tmp_path, monkeypatch
):
    monkeypatch.setattr(build_module, "__file__", str(tmp_path / "scripts/build_protection.py"))
    monkeypatch.setattr(build_module, "inspect_package", lambda source: None)
    with pytest.raises(ValueError, match="dist subdirectory"):
        build_module.build(tmp_path, tmp_path / "outside/Protection")
    assert not (tmp_path / "outside").exists()


def test_protection_installer_compiles_synthetic_payload_without_installing(tmp_path):
    compiler = Path(os.environ["LOCALAPPDATA"]) / "Programs/Inno Setup 6/ISCC.exe"
    if not compiler.is_file():
        pytest.skip("Existing Inno Setup compiler required; never installs one")
    payload = tmp_path / "synthetic-protection"
    payload.mkdir()
    (payload / "GazeMouse-Protection.exe").write_bytes(b"never executed")
    output = tmp_path / "compile-only"
    output.mkdir()
    script = Path(__file__).resolve().parents[1] / "scripts/installer-protection.iss"
    result = subprocess.run(
        [
            str(compiler),
            "/Qp",
            "/O" + str(output),
            "/DProtectionDirectory=" + str(payload),
            str(script),
        ],
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout.decode(errors="replace") + result.stderr.decode(
        errors="replace"
    )
    assert len(list(output.glob("*.exe"))) == 1

"""Build storage guards; saved for execution after the user lifts the test hold."""

import importlib.util
import json
from pathlib import Path

import pytest


@pytest.fixture
def storage():
    path = Path(__file__).resolve().parents[1] / "scripts/build.py"
    spec = importlib.util.spec_from_file_location("build_storage_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("keep", [False, True])
def test_completed_workspace_cleanup_preserves_outputs_and_other_work(storage, tmp_path, keep):
    work = tmp_path / "work" / ("application-build-" + "1" * 32)
    work.mkdir(parents=True)
    (work / "intermediate.bin").write_bytes(b"regenerable")
    other = tmp_path / "work" / ("application-build-" + "2" * 32)
    other.mkdir()
    output = tmp_path / "dist/current/GazeMouse"
    output.mkdir(parents=True)
    (output / "GazeMouse.exe").write_bytes(b"preserve completed output")
    storage.finish_build_work(tmp_path, work, output, keep=keep)
    assert work.exists() is keep
    assert other.is_dir()
    assert (output / "GazeMouse.exe").read_bytes() == b"preserve completed output"
    record = tmp_path / "work/build-history" / (work.name + ".json")
    assert json.loads(record.read_text()) == {
        "output": str(output),
        "build_succeeded": True,
        "work_removed": not keep,
    }


@pytest.mark.parametrize("relative", ["work/python-3.14.7", "dist/current/GazeMouse"])
def test_cleanup_rejects_runtime_or_package_directories(storage, tmp_path, relative):
    target = tmp_path / relative
    target.mkdir(parents=True)
    content = target / "preserved.bin"
    content.write_bytes(b"preserve")
    with pytest.raises(ValueError, match="Only a newly created"):
        storage.finish_build_work(tmp_path, target, tmp_path / "dist", keep=False)
    assert content.read_bytes() == b"preserve"


def test_linked_descendant_aborts_before_any_workspace_removal(storage, tmp_path, monkeypatch):
    work = tmp_path / "work" / ("protection-build-" + "3" * 32)
    work.mkdir(parents=True)
    linked = work / "linked-entry"
    linked.write_bytes(b"preserve")
    monkeypatch.setattr(Path, "is_symlink", lambda path: path == linked)
    with pytest.raises(ValueError, match="Linked build workspace entry"):
        storage.finish_build_work(tmp_path, work, tmp_path / "dist", keep=False)
    assert linked.read_bytes() == b"preserve"


def test_package_cap_preserves_existing_builds_and_ignores_source_kits(storage, tmp_path):
    current = tmp_path / "dist/current/GazeMouse"
    current.mkdir(parents=True)
    source = tmp_path / "dist/source-kit"
    source.mkdir()
    output = tmp_path / "dist/new/Protection"
    storage.check_package_limit(tmp_path, output, 2)
    rollback = tmp_path / "dist/rollback/Protection"
    rollback.mkdir(parents=True)
    with pytest.raises(ValueError, match="package folders"):
        storage.check_package_limit(tmp_path, output, 2)
    # Completing the helper within an existing version root adds no new group.
    storage.check_package_limit(tmp_path, current.parent / "Protection", 2)
    assert current.is_dir() and rollback.is_dir() and source.is_dir()
    assert not output.exists()


def test_archive_limit_refuses_new_output_and_preserves_previous_zip(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[1] / "scripts/package_preview.py"
    spec = importlib.util.spec_from_file_location("bounded_preview_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "inspect_package", lambda package: [])
    package = tmp_path / "GazeMouse"
    package.mkdir()
    folder = tmp_path / "portable"
    folder.mkdir()
    old = folder / "old.zip"
    old.write_bytes(b"preserve older output")
    output = folder / "new.zip"
    with pytest.raises(ValueError, match="ZIP limit"):
        module.create_archive(package, output, max_archives=1)
    assert old.read_bytes() == b"preserve older output"
    assert not output.exists() and not output.with_suffix(".zip.sha256").exists()

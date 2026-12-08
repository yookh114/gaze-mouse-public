import hashlib
import importlib.util
import zipfile
from pathlib import Path

import pytest


@pytest.fixture
def packager():
    spec = importlib.util.spec_from_file_location(
        "package_preview", Path(__file__).resolve().parents[1] / "scripts/package_preview.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def package(tmp_path, packager, monkeypatch):
    root = tmp_path / "package with spaces"
    for relative in packager.REQUIRED:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic artifact")
    monkeypatch.setattr(packager, "MODEL_SHA256", hashlib.sha256(b"synthetic artifact").hexdigest())
    return root


@pytest.mark.parametrize("filename", ["preview.zip", "새 프리뷰.zip"])
def test_roundtrip_and_checksum_include_worker_and_model(tmp_path, package, packager, filename):
    archive = tmp_path / filename
    checksum = packager.create_archive(package, archive)
    with zipfile.ZipFile(archive) as bundle:
        assert bundle.testzip() is None
        assert set(bundle.namelist()) == {
            "PREVIEW-README.txt",
            *("GazeMouse/" + name for name in packager.REQUIRED),
        }
        for name in packager.REQUIRED:
            assert bundle.read("GazeMouse/" + name) == (package / name).read_bytes()
    assert checksum.read_text(encoding="utf-8") == (
        f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {filename}\n"
    )


@pytest.mark.parametrize(
    "missing",
    [
        "GazeMouse.exe",
        "GazeMouse-CameraWorker/GazeMouse-CameraWorker.exe",
        "_internal/models/face_landmarker.task",
        "THIRD-PARTY-NOTICES.md",
        "LICENSE",
        "USER-GUIDE.md",
    ],
)
def test_missing_component_creates_no_archive(tmp_path, package, packager, missing):
    (package / missing).unlink()
    archive = tmp_path / "new-output/preview.zip"
    with pytest.raises(ValueError, match="Incomplete package"):
        packager.create_archive(package, archive)
    assert not archive.parent.exists()


@pytest.mark.parametrize("empty", ["THIRD-PARTY-NOTICES.md", "LICENSE", "USER-GUIDE.md"])
def test_empty_notice_creates_no_archive_or_checksum(tmp_path, package, packager, empty):
    (package / empty).write_bytes(b"")
    archive = tmp_path / "new-output/preview.zip"
    with pytest.raises(ValueError, match=f"Empty package notice: {empty}"):
        packager.create_archive(package, archive)
    assert not archive.parent.exists()


def test_bad_model_creates_no_archive(tmp_path, package, packager):
    (package / packager.REQUIRED[2]).write_bytes(b"changed")
    archive = tmp_path / "preview.zip"
    with pytest.raises(ValueError, match="Model checksum"):
        packager.create_archive(package, archive)
    assert not archive.exists()


@pytest.mark.parametrize("existing", ["preview.zip", "preview.zip.sha256"])
def test_existing_artifacts_are_preserved(tmp_path, package, packager, existing):
    artifact = tmp_path / existing
    artifact.write_bytes(b"earlier build")
    with pytest.raises(FileExistsError):
        packager.create_archive(package, tmp_path / "preview.zip")
    assert artifact.read_bytes() == b"earlier build"


def test_output_inside_package_is_rejected(package, packager):
    with pytest.raises(ValueError, match="outside"):
        packager.create_archive(package, package / "recursive.zip")


@pytest.mark.parametrize(
    "private_path",
    [
        "profile.json",
        "settings.local.json",
        "profiles/person.json",
        "logs/app.log",
        "recordings/video.mp4",
        ".env.local",
        "credentials/token.key",
        "identity.pem",
        "calibration-1.json",
    ],
)
def test_private_content_is_never_archived(tmp_path, package, packager, private_path):
    secret = package / private_path
    secret.parent.mkdir(parents=True, exist_ok=True)
    secret.write_bytes(b"private")
    archive = tmp_path / "preview.zip"
    with pytest.raises(ValueError, match="Private content"):
        packager.create_archive(package, archive)
    assert not archive.exists()


def test_bundled_public_ca_certificate_is_allowed(tmp_path, package, packager):
    certificate = package / "_internal/certifi/cacert.pem"
    certificate.parent.mkdir(parents=True, exist_ok=True)
    certificate.write_bytes(b"public test CA bundle")
    archive = tmp_path / "preview.zip"
    packager.create_archive(package, archive)
    with zipfile.ZipFile(archive) as bundle:
        assert bundle.read("GazeMouse/_internal/certifi/cacert.pem") == certificate.read_bytes()


@pytest.mark.parametrize("operation", ["inspect", "archive"])
def test_linked_package_root_is_rejected_before_resolution(
    tmp_path, package, packager, monkeypatch, operation
):
    original = Path.is_junction
    monkeypatch.setattr(Path, "is_junction", lambda path: path == package or original(path))
    with pytest.raises(ValueError, match="Linked package"):
        if operation == "inspect":
            packager.inspect_package(package)
        else:
            packager.create_archive(package, tmp_path / "linked.zip")
    assert not (tmp_path / "linked.zip").exists()


@pytest.mark.parametrize("operation", ["inspect", "archive"])
@pytest.mark.parametrize("link_method", ["is_symlink", "is_junction"])
def test_linked_package_ancestor_is_rejected_without_creating_output(
    tmp_path, package, packager, monkeypatch, operation, link_method
):
    original = getattr(Path, link_method)
    monkeypatch.setattr(Path, link_method, lambda path: path == package.parent or original(path))
    archive = tmp_path / "new-output/linked.zip"
    with pytest.raises(ValueError, match="Linked package"):
        if operation == "inspect":
            packager.inspect_package(package)
        else:
            packager.create_archive(package, archive)
    assert not archive.parent.exists()


@pytest.mark.parametrize("location", ["archive", "checksum", "ancestor"])
@pytest.mark.parametrize("link_method", ["is_symlink", "is_junction"])
def test_linked_output_is_rejected_without_creating_archive_or_checksum(
    tmp_path, package, packager, monkeypatch, location, link_method
):
    archive = tmp_path / "new-output/linked.zip"
    checksum = archive.with_suffix(".zip.sha256")
    linked = {"archive": archive, "checksum": checksum, "ancestor": archive.parent}[location]
    original = getattr(Path, link_method)
    monkeypatch.setattr(Path, link_method, lambda path: path == linked or original(path))
    with pytest.raises(ValueError, match="Linked archive"):
        packager.create_archive(package, archive)
    assert not archive.parent.exists()

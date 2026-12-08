import shutil
import subprocess
import sys
from pathlib import Path

import pytest


def run_preflight(package, *, linked_path=None):
    shell = shutil.which("pwsh")
    if not shell:
        pytest.skip("PowerShell 7 is required for the Windows package verifier")
    root = Path(__file__).resolve().parents[1]
    arguments = [shell, "-NoProfile", "-File"]
    if linked_path is None:
        arguments += [str(root / "scripts/verify-build.ps1"), "-PreflightOnly"]
    else:
        arguments += [
            str(root / "tests/fixtures/package-preflight-links.ps1"),
            "-Verifier",
            str(root / "scripts/verify-build.ps1"),
            "-LinkedPath",
            str(linked_path),
        ]
    return subprocess.run(
        [*arguments, "-PackageDirectory", str(package)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )


@pytest.fixture
def synthetic_package(tmp_path):
    package = tmp_path / "package with spaces"
    for relative in (
        "GazeMouse.exe",
        "GazeMouse-CameraWorker/GazeMouse-CameraWorker.exe",
        "_internal/models/face_landmarker.task",
        "THIRD-PARTY-NOTICES.md",
        "LICENSE",
        "USER-GUIDE.md",
    ):
        path = package / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"invalid artifact that must never be executed")
    return package


@pytest.mark.parametrize(
    "missing",
    [
        "main",
        "worker",
        "model",
        "notices",
        "license",
        "guide",
        "checksum",
        "empty-notices",
        "empty-license",
        "empty-guide",
    ],
)
def test_incomplete_or_changed_package_is_rejected_before_execution(tmp_path, missing):
    package = tmp_path / "package with spaces"
    package.mkdir()
    files = {
        "main": "GazeMouse.exe",
        "worker": "GazeMouse-CameraWorker/GazeMouse-CameraWorker.exe",
        "model": "_internal/models/face_landmarker.task",
        "notices": "THIRD-PARTY-NOTICES.md",
        "license": "LICENSE",
        "guide": "USER-GUIDE.md",
    }
    for name, relative in files.items():
        if name != missing:
            path = package / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(
                b""
                if missing == f"empty-{name}"
                else b"invalid artifact that must never be executed"
            )
    result = run_preflight(package)
    assert result.returncode != 0
    expected = (
        "Model checksum mismatch"
        if missing == "checksum"
        else files[missing.removeprefix("empty-")]
    )
    assert expected in result.stderr
    if missing.startswith("empty-"):
        assert "Empty package notice" in result.stderr
    assert "smoke-test passed" not in result.stdout


@pytest.mark.parametrize(
    "private_path",
    [
        "profile.json",
        "settings.local.json",
        "_internal/PrOfIlEs/person.json",
        "LoGs/app.log",
        ".env",
        ".ENV.local",
        "identity.pem",
        "access.KEY",
        "calibration-session.JSON",
        "recordings/video.mp4",
        "credentials/token",
        "secrets/session",
        "_internal/certifi/private.pem",
        "personal-training/samples.json",
        "_internal/PeRsOnAl-TrAiNiNg/comparison.json",
        "personal-training-backup.JSON",
        "personal-model.json",
        "_internal/PeRsOnAl-MoDeL-backup.JSON",
    ],
)
def test_private_package_content_rejected_before_hash_or_execution(synthetic_package, private_path):
    private = synthetic_package / private_path
    private.parent.mkdir(parents=True, exist_ok=True)
    private.write_bytes(b"synthetic private content")
    result = run_preflight(synthetic_package)
    assert result.returncode != 0
    assert "Private content is not allowed" in result.stderr
    assert "Model checksum mismatch" not in result.stderr
    assert "Package preflight passed" not in result.stdout


@pytest.mark.parametrize("location", ["root", "ancestor", "child"])
def test_linked_package_content_rejected_before_hash_or_execution(synthetic_package, location):
    linked_path = {
        "root": synthetic_package,
        "ancestor": synthetic_package.parent,
        "child": synthetic_package / "_internal",
    }[location]
    result = run_preflight(synthetic_package, linked_path=linked_path)
    assert result.returncode != 0
    assert "Linked" in result.stderr
    assert "Model checksum mismatch" not in result.stderr
    assert "Package preflight passed" not in result.stdout

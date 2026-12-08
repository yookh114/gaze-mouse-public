import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SHELL = shutil.which("pwsh")
pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or SHELL is None, reason="Windows and PowerShell 7 are required"
)


def run_trial(tmp_path, scenario="pass", mode="local"):
    trial = tmp_path / "f's t"
    (trial / "scripts").mkdir(parents=True)
    (trial / "installer").mkdir()
    (trial / "work").mkdir()
    (trial / "payload/_internal").mkdir(parents=True)
    for name in ("GazeMouse.exe", "_internal/library.dll", "LICENSE"):
        (trial / "payload" / name).write_bytes(b"fixture bytes, never executed")
    if scenario == "source-uninstaller":
        (trial / "payload/unins000.exe").write_bytes(b"must not become cleanup authority")
    if scenario == "path-budget":
        leaf_length = 245 - len(str(trial / "payload")) - 1
        assert 5 <= leaf_length <= 255
        (trial / "payload" / ("x" * (leaf_length - 4) + ".dll")).write_bytes(b"fixture")
    executable = trial / "installer/GazeMouse-Setup-Test.exe"
    executable.write_bytes(b"never executed")
    checksum = hashlib.sha256(executable.read_bytes()).hexdigest()
    if scenario != "missing-checksum":
        if scenario == "changed-installer":
            executable.write_bytes(b"tampered after checksum generation, never executed")
        name = "wrong.exe" if scenario == "checksum-filename" else executable.name
        text = f"{checksum}  {name}\n"
        if scenario == "uppercase-checksum":
            text = text.upper()
        if scenario == "checksum-extra-line":
            text += "unexpected extra checksum\n"
        executable.with_suffix(".exe.sha256").write_text(text, encoding="ascii")
    shutil.copy2(ROOT / "scripts/verify-installer.ps1", trial / "scripts/verify-installer.ps1")
    shutil.copy2(
        ROOT / "tests/fixtures/installer-build-check.ps1", trial / "scripts/verify-build.ps1"
    )
    result = subprocess.run(
        [
            SHELL,
            "-NoProfile",
            "-File",
            str(ROOT / "tests/fixtures/installer-lifecycle.ps1"),
            "-Root",
            str(trial),
            "-Scenario",
            scenario,
            "-Mode",
            mode,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        creationflags=subprocess.CREATE_NO_WINDOW,
        env=os.environ.copy(),
    )
    assert result.returncode == 0, result.stderr
    line = next(line for line in result.stdout.splitlines() if line.startswith("FIXTURE_RESULT="))
    return json.loads(line.removeprefix("FIXTURE_RESULT="))


@pytest.mark.parametrize(
    "mode,scenario", [("local", "pass"), ("ci", "pass"), ("local", "uppercase-checksum")]
)
def test_installer_payload_and_cleanup_contract_with_no_real_installation(tmp_path, mode, scenario):
    result = run_trial(tmp_path, scenario, mode)
    assert result["succeeded"], result["message"]
    assert result["calls"] == ["install", "camera-free-checks", "uninstall"]
    report = result["report"]
    assert report["local_trial_explicitly_approved"] is (mode == "local")
    assert report["source_payload_files"] == 3
    assert all(
        report[name] is True
        for name in (
            "passed",
            "installer_checksum_verified",
            "installed_payload_verified",
            "registration_verified",
            "shortcuts_verified",
            "camera_free_package_checks_passed",
            "cleanup_verified",
        )
    )
    assert not any(
        report[name]
        for name in (
            "camera_capture_requested",
            "mediapipe_inference_requested",
            "network_probe_requested",
            "real_input_requested",
            "network_privacy_verified",
            "release_acceptance_verified",
        )
    )


@pytest.mark.parametrize(
    "scenario",
    ["existing-registration", "existing-shortcuts", "existing-directory", "existing-process"],
)
def test_existing_installation_and_user_processes_are_never_touched(tmp_path, scenario):
    result = run_trial(tmp_path, scenario)
    assert not result["succeeded"]
    assert "must be preserved" in result["message"]
    assert result["calls"] == [] and result["report"] is None


@pytest.mark.parametrize("case", ["authority", "source-preflight"])
def test_approval_and_source_checks_run_before_any_installation(tmp_path, case):
    result = run_trial(tmp_path, case, "unauthorized" if case == "authority" else "local")
    assert not result["succeeded"] and result["calls"] == []
    assert result["report"] is None
    assert ("explicitly approve" if case == "authority" else "source package rejected") in result[
        "message"
    ]


@pytest.mark.parametrize(
    "case", ["linked-installer", "linked-checksum", "linked-trial-ancestor", "source-uninstaller"]
)
def test_linked_paths_and_payload_uninstallers_never_start_the_installer(tmp_path, case):
    result = run_trial(tmp_path, case)
    assert not result["succeeded"] and result["calls"] == []
    assert result["report"] is None
    assert (
        "must not contain an uninstaller" if case == "source-uninstaller" else "Linked"
    ) in result["message"]


@pytest.mark.parametrize(
    "scenario",
    ["missing-checksum", "changed-installer", "checksum-filename", "checksum-extra-line"],
)
def test_installer_checksum_is_verified_before_any_installation(tmp_path, scenario):
    result = run_trial(tmp_path, scenario)
    assert not result["succeeded"] and result["calls"] == []
    assert result["report"] is None and "SHA256 file" in result["message"]


@pytest.mark.parametrize(
    "scenario,stage",
    [
        ("setup-exit", "install"),
        ("changed-payload", "installed_payload"),
        ("extra-payload", "installed_payload"),
        ("wrong-registration", "registration_and_shortcuts"),
        ("wrong-shortcut", "registration_and_shortcuts"),
        ("smoke-failure", "camera_free_package_checks"),
    ],
)
def test_failed_verification_still_removes_the_owned_installation(tmp_path, scenario, stage):
    result = run_trial(tmp_path, scenario)
    assert not result["succeeded"]
    assert result["calls"][0] == "install" and result["calls"][-1] == "uninstall"
    assert result["report"]["failure_stage"] == stage
    assert result["report"]["cleanup_verified"] is True
    assert result["report"]["passed"] is False


def test_overlong_trial_paths_are_rejected_before_installation_without_policy_changes(tmp_path):
    result = run_trial(tmp_path, "path-budget")
    assert not result["succeeded"] and result["calls"] == []
    assert result["report"] is None
    assert "Trial path exceeds legacy Windows installer limits" in result["message"]


@pytest.mark.parametrize(
    "scenario",
    ["missing-uninstaller", "uninstall-exit", "registration-residue", "linked-uninstaller"],
)
def test_uncertain_cleanup_is_preserved_as_failure_not_success(tmp_path, scenario):
    result = run_trial(tmp_path, scenario)
    assert not result["succeeded"]
    assert result["report"]["cleanup_verified"] is False
    assert result["report"]["passed"] is False

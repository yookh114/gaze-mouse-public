import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
COMPILER = next(
    (
        path
        for path in (
            shutil.which("ISCC.exe"),
            str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Inno Setup 6/ISCC.exe"),
            str(Path(os.environ.get("ProgramFiles(x86)", "")) / "Inno Setup 6/ISCC.exe"),
        )
        if path and Path(path).is_file()
    ),
    None,
)
pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or COMPILER is None, reason="Windows and Inno Setup 6 are required"
)


@pytest.mark.parametrize(
    "files,empty_directories,use_default_package",
    [
        (["GazeMouse.exe"], [], False),
        (
            [
                "GazeMouse.exe",
                "GazeMouse-CameraWorker/_internal/mediapipe/tasks/python/metadata/"
                "metadata_writers/model_asset_bundle_utils.py",
                "z/last.txt",
            ],
            [],
            False,
        ),
        (["GazeMouse.exe", "한글 😀/이름.txt"], ["empty/" + "d" * 80], False),
        (["GazeMouse.exe", "x" * 100 + ".dll"], [], False),
        (["GazeMouse.exe", "worker/_internal/library.dll"], [], True),
    ],
)
def test_compiled_installer_guard_uses_its_actual_payload_and_never_installs(
    tmp_path, files, empty_directories, use_default_package
):
    payload = tmp_path / ("dist/GazeMouse" if use_default_package else "p's payload")
    payload.mkdir(parents=True)
    for relative in files:
        target = payload / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"never executed")
    for relative in empty_directories:
        (payload / relative).mkdir(parents=True)

    def units(value):
        return len(value.encode("utf-16-le")) // 2

    max_file = max(units(relative) + 1 for relative in files)
    max_directory = max(
        (units(str(path.relative_to(payload))) + 1 for path in payload.rglob("*") if path.is_dir()),
        default=0,
    )
    budget = min(259 - max_file, 248 - max_directory)
    boundary = "C:\\" + "x" * (budget - 3)
    template = (ROOT / "scripts/installer.iss").read_text(encoding="utf-8")
    preamble = template.split("[Setup]", 1)[0]
    code = template.split("[Code]", 1)[1]
    # Only the real preprocessor and guard are reused. No files, shortcuts, application
    # registration, or postinstall actions are present in this abort-only executable.
    fixture = tmp_path / "scripts/guard.iss"
    fixture.parent.mkdir()
    fixture.write_text(
        preamble + "\n[Setup]\nAppName=Gaze Mouse path guard check\nAppVersion=0.1\n"
        f"DefaultDirName={tmp_path / 'GazeMousePathGuardUnused'}\nPrivilegesRequired=lowest\n"
        "CreateAppDir=no\nCreateUninstallRegKey=no\nUninstallable=no\n"
        "Compression=none\nOutputBaseFilename=guard\n"
        "[Code]\n" + code + "\nfunction InitializeSetup: Boolean;\nbegin\n"
        f"  if ({{#MaxPackageFileSuffix}} <> {max_file}) or\n"
        f"     ({{#MaxPackageDirectorySuffix}} <> {max_directory}) then\n"
        "    RaiseException('Payload path enumeration mismatch');\n"
        f"  if (InstallPathError('{boundary}') <> '') or\n"
        f"     (InstallPathError('{boundary}\\') <> '') or\n"
        f"     (InstallPathError('{boundary}x') = '') or\n"
        "     (InstallPathError('C:\\short') <> '') then\n"
        "    RaiseException('Install path boundary mismatch');\n"
        "  Log('GAZE_PATH_GUARD_CHECK_PASSED_NO_INSTALL');\n"
        "  Result := False;\nend;\n",
        encoding="utf-8",
    )
    compiler_arguments = [COMPILER, f"/O{tmp_path}", str(fixture)]
    if not use_default_package:
        compiler_arguments.insert(1, f"/DPackageDirectory={payload}")
    compiled = subprocess.run(
        compiler_arguments,
        capture_output=True,
        timeout=30,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert compiled.returncode == 0, compiled.stdout.decode(
        errors="replace"
    ) + compiled.stderr.decode(errors="replace")
    log = tmp_path / "guard.log"
    checked = subprocess.run(
        [
            str(tmp_path / "guard.exe"),
            "/VERYSILENT",
            "/SUPPRESSMSGBOXES",
            "/NORESTART",
            f"/LOG={log}",
        ],
        capture_output=True,
        timeout=20,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    contents = log.read_text(encoding="utf-8-sig")
    assert checked.returncode == 1 and "GAZE_PATH_GUARD_CHECK_PASSED_NO_INSTALL" in contents, (
        contents
    )
    assert not (tmp_path / "GazeMousePathGuardUnused").exists()

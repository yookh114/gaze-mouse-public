import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_WRAPPER = Path(__file__).resolve().parents[1] / "scripts/check-job-readonly.ps1"


def shell(mode):
    executable = shutil.which("powershell.exe" if mode == "windows51" else "pwsh.exe")
    if executable is None:
        pytest.skip(f"{mode} shell is not installed")
    return executable


@pytest.mark.parametrize("mode", ["windows51", "pwsh_default", "pwsh_legacy"])
def test_wrapper_native_arguments_survive_both_powershell_generations(tmp_path, mode):
    executable = shell(mode)
    project = tmp_path / "고정 소스 ' 경로"
    source = project / "src"
    source.mkdir(parents=True)
    script = project / "diagnostic.py"
    script.write_text(
        "import json, sys\n"
        "print(json.dumps({'run_name': __name__, 'arguments': sys.argv[1:], "
        "'source': sys.path[0], 'isolated': sys.flags.isolated, 'no_site': sys.flags.no_site}))\n",
        encoding="utf-8",
    )
    report = project / "결과 ' 파일.json"
    environment = dict(
        os.environ,
        GAZE_TEST_PYTHON=str(Path(sys.base_prefix) / "python.exe"),
        GAZE_TEST_SOURCE=str(source),
        GAZE_TEST_SCRIPT=str(script),
        GAZE_TEST_REPORT=str(report),
    )
    lines = _WRAPPER.read_text(encoding="utf-8").splitlines()
    # Exercise the actual launch expressions, not another quoting implementation.
    bootstrap = next(line for line in lines if line.startswith("$gazeBootstrap = "))
    invoke = next(line for line in lines if line.startswith("& $gazePython "))
    command = "\n".join(
        (["$PSNativeCommandArgumentPassing = 'Legacy'"] if mode == "pwsh_legacy" else [])
        + [
            "$gazePython = $env:GAZE_TEST_PYTHON",
            "$gazeSource = $env:GAZE_TEST_SOURCE",
            "$gazeScript = $env:GAZE_TEST_SCRIPT",
            "$gazeReport = $env:GAZE_TEST_REPORT",
            bootstrap,
            invoke,
            "exit $LASTEXITCODE",
        ]
    )
    result = subprocess.run(
        [executable, "-NoProfile", "-NonInteractive", "-Command", command],
        env=environment,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == {
        "run_name": "__main__",
        "arguments": ["--read-only-job-check", "--report", str(report)],
        "source": str(source),
        "isolated": 1,
        "no_site": 1,
    }
    assert not report.exists()  # This fixture never performs job queries or writes a report.


@pytest.mark.parametrize("mode", ["windows51", "pwsh_default"])
@pytest.mark.parametrize("created", [False, True])
def test_wrapper_never_announces_a_report_that_was_not_created(tmp_path, mode, created):
    executable = shell(mode)
    report = tmp_path / "report.json"
    if created:
        report.write_text("existing diagnostic evidence", encoding="utf-8")
    lines = _WRAPPER.read_text(encoding="utf-8").splitlines()
    after_native = lines[lines.index("$gazeResult = $LASTEXITCODE") + 1 :]
    command = "\n".join(
        [
            "$ErrorActionPreference = 'Stop'",
            "$gazeResult = 1",
            "$gazeReport = $env:GAZE_TEST_REPORT",
            *after_native,
        ]
    )
    result = subprocess.run(
        [executable, "-NoProfile", "-NonInteractive", "-Command", command],
        env=dict(os.environ, GAZE_TEST_REPORT=str(report)),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert result.returncode != 0
    assert ("Report: " in result.stdout) is created
    if created:
        assert report.read_text() == "existing diagnostic evidence"
        assert "Preserve the report" in result.stderr
    else:
        assert not report.exists()
        assert "No report was created" in result.stderr

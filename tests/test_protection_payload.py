import importlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def payload(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    module = importlib.import_module("protection_payload")
    monkeypatch.setattr(module, "version", lambda name: "6.22.3")
    directory = tmp_path / "Protection"
    directory.mkdir()
    (directory / "GazeMouse-Protection.exe").write_bytes(b"never executed")
    (directory / "_protection").mkdir()
    (directory / "_protection/python314.dll").write_bytes(b"never loaded")
    archive = SimpleNamespace(
        options=["pyi-contents-directory _protection"],
        toc={"protection_launch": (0, 1, 1, 0, "s"), "PYZ.pyz": (1, 1, 1, 0, "z")},
    )
    modules = {"gaze_mouse.protection_host": (0, 0, 1)}
    archive.open_embedded_archive = lambda name: SimpleNamespace(toc=modules)
    state = SimpleNamespace(
        manifest=b'<assembly xmlns="urn:schemas-microsoft-com:asm.v1"><trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges><requestedExecutionLevel level="requireAdministrator" uiAccess="false"/></requestedPrivileges></security></trustInfo></assembly>',
        closed=0,
    )
    resource = SimpleNamespace(OffsetToData=100, Size=len(state.manifest))
    manifest_entry = SimpleNamespace(
        id=1,
        directory=SimpleNamespace(entries=[SimpleNamespace(data=SimpleNamespace(struct=resource))]),
    )
    resources = [SimpleNamespace(id=24, directory=SimpleNamespace(entries=[manifest_entry]))]
    binary = SimpleNamespace(
        FILE_HEADER=SimpleNamespace(Machine=0x8664, Characteristics=2),
        OPTIONAL_HEADER=SimpleNamespace(Subsystem=2),
        DIRECTORY_ENTRY_RESOURCE=SimpleNamespace(entries=resources),
        parse_data_directories=lambda **kwargs: None,
        get_data=lambda offset, size: state.manifest,
        close=lambda: setattr(state, "closed", state.closed + 1),
    )
    monkeypatch.setitem(sys.modules, "pefile", SimpleNamespace(PE=lambda *args, **kwargs: binary))
    readers = importlib.import_module("PyInstaller.archive.readers")
    monkeypatch.setattr(readers, "CArchiveReader", lambda name: archive)
    return SimpleNamespace(
        module=module,
        directory=directory,
        archive=archive,
        binary=binary,
        state=state,
        resource=resource,
        resources=resources,
        modules=modules,
    )


def test_static_helper_shape_is_not_execution_or_privacy_evidence(payload):
    report = payload.module.inspect_helper(payload.directory)
    assert report == {
        "check_kind": "protection-helper-static-inspection",
        "reviewed_pyinstaller_version": "6.22.3",
        "onedir_verified": True,
        "contents_directory": "_protection",
        "x64_windowed_verified": True,
        "administrator_manifest_verified": True,
        "privileged_import_boundary_verified": True,
        "helper_executed": False,
        "uac_requested": False,
        "installed_acl_verified": False,
        "network_privacy_verified": False,
    }
    assert payload.state.closed == 1


@pytest.mark.parametrize(
    "module", ["mediapipe", "cv2", "PySide6.QtWidgets", "httpx._client", "matplotlib.pyplot"]
)
def test_privileged_helper_cannot_include_capture_inference_ui_or_jev_modules(payload, module):
    payload.modules[module] = (0, 0, 1)
    with pytest.raises(ValueError, match="must not run in the privileged helper"):
        payload.module.inspect_helper(payload.directory)


def test_unreviewed_startup_hook_cannot_run_before_helper_checks(payload):
    payload.archive.toc["pyi_rth_mplconfig"] = (0, 1, 1, 0, "s")
    with pytest.raises(ValueError, match="startup hook"):
        payload.module.inspect_helper(payload.directory)


@pytest.mark.parametrize("kind", ["b", "x", "Z", "n", "d", "l", "unknown"])
def test_extractable_or_splash_entries_cannot_pass_as_onedir(payload, kind):
    payload.archive.toc["unexpected"] = (0, 1, 1, 0, kind)
    with pytest.raises(ValueError, match="onedir without"):
        payload.module.inspect_helper(payload.directory)
    assert payload.state.closed == 0  # rejected before even parsing PE


@pytest.mark.parametrize(
    "options",
    [
        [],
        ["pyi-contents-directory _internal"],
        ["pyi-contents-directory _protection", "pyi-contents-directory _protection"],
        ["pyi-contents-directory _protection", "pyi-runtime-tmpdir C:/untrusted"],
    ],
)
def test_runtime_directory_override_or_duplicate_options_are_rejected(payload, options):
    payload.archive.options = options
    with pytest.raises(ValueError, match="contents-directory"):
        payload.module.inspect_helper(payload.directory)


@pytest.mark.parametrize(
    "fault",
    [
        "x86",
        "dll",
        "console",
        "missing_manifest",
        "multiple_manifest",
        "as_invoker",
        "ui_access",
        "duplicate_level",
        "truncated_manifest",
    ],
)
def test_wrong_executable_or_privilege_manifest_closes_pe_before_rejection(payload, fault):
    if fault == "x86":
        payload.binary.FILE_HEADER.Machine = 0x14C
    elif fault == "dll":
        payload.binary.FILE_HEADER.Characteristics |= 0x2000
    elif fault == "console":
        payload.binary.OPTIONAL_HEADER.Subsystem = 3
    elif fault == "missing_manifest":
        payload.resources.clear()
    elif fault == "multiple_manifest":
        payload.resources.append(payload.resources[0])
    elif fault == "as_invoker":
        payload.state.manifest = payload.state.manifest.replace(
            b"requireAdministrator", b"asInvoker"
        )
        payload.resource.Size = len(payload.state.manifest)
    elif fault == "ui_access":
        payload.state.manifest = payload.state.manifest.replace(
            b'uiAccess="false"', b'uiAccess="true"'
        )
        payload.resource.Size = len(payload.state.manifest)
    elif fault == "duplicate_level":
        payload.state.manifest = payload.state.manifest.replace(
            b"</requestedPrivileges>",
            b'<requestedExecutionLevel level="requireAdministrator" uiAccess="false"/></requestedPrivileges>',
        )
        payload.resource.Size = len(payload.state.manifest)
    else:
        payload.resource.Size += 1
    with pytest.raises(ValueError):
        payload.module.inspect_helper(payload.directory)
    assert payload.state.closed == 1


def test_unreviewed_toolchain_cannot_be_reported_as_reviewed(payload, monkeypatch):
    monkeypatch.setattr(payload.module, "version", lambda name: "6.99.0")
    with pytest.raises(ValueError, match="reviewed PyInstaller"):
        payload.module.inspect_helper(payload.directory)
    assert payload.state.closed == 0

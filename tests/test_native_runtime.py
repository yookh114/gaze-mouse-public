import ctypes
import hashlib
import importlib.util
import io
import json
import re
import sys
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def candidate(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "native_runtime_test", Path(__file__).resolve().parents[1] / "scripts/native_runtime.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    binding_root = tmp_path / "bindings"
    for relative, name in (
        ("mediapipe/tasks/python/vision/core/image.py", "MpImageCreateFromUint8Data"),
        ("mediapipe/tasks/python/vision/face_landmarker.py", "MpFaceLandmarkerCreate"),
    ):
        path = binding_root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"_CTYPES_SIGNATURES = (Signature({name!r}, []),)\n", encoding="utf-8")
    monkeypatch.setattr(module, "version", lambda _: "0.10.35")
    monkeypatch.setattr(
        module,
        "distribution",
        lambda _: SimpleNamespace(locate_file=lambda relative: binding_root / relative),
    )
    library = tmp_path / "mediapipe_gaze.dll"
    library.write_bytes(b"synthetic native candidate")
    notice_assets = tmp_path / "source-notices"
    notice_assets.mkdir()
    (notice_assets / "LICENSE").write_bytes(b"synthetic source-native license")
    (notice_assets / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "native_library_sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
                "files": [
                    {
                        "path": "LICENSE",
                        "sha256": hashlib.sha256(b"synthetic source-native license").hexdigest(),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(module, "SOURCE_NOTICE_DIRECTORY", notice_assets)
    sdk = tmp_path / "sdk/build"
    (sdk / "x64/vc16/bin").mkdir(parents=True)
    opencv = sdk / "x64/vc16/bin/opencv_world4120.dll"
    opencv.write_bytes(b"synthetic OpenCV candidate")
    (sdk / "LICENSE").write_bytes(b"synthetic OpenCV license")
    (sdk / "etc/licenses").mkdir(parents=True)
    (sdk / "etc/licenses/dependency.txt").write_bytes(b"synthetic dependency license")
    closed = []

    def binary(names, imports=()):
        return SimpleNamespace(
            FILE_HEADER=SimpleNamespace(Machine=0x8664, Characteristics=0x2000),
            DIRECTORY_ENTRY_EXPORT=SimpleNamespace(
                symbols=[
                    SimpleNamespace(name=name, ordinal=index) for index, name in enumerate(names)
                ]
            ),
            DIRECTORY_ENTRY_IMPORT=imports,
            parse_data_directories=lambda **_: None,
            close=lambda: closed.append(True),
        )

    images = {
        str(library): binary(
            [b"MpErrorFree", b"MpImageCreateFromUint8Data", b"MpFaceLandmarkerCreate"],
            [
                SimpleNamespace(
                    dll=b"opencv_world4120.dll",
                    imports=[SimpleNamespace(name=b"cv_operation", ordinal=None)],
                )
            ],
        ),
        str(opencv): binary([b"cv_operation"]),
    }
    monkeypatch.setitem(sys.modules, "pefile", SimpleNamespace(PE=lambda path, **_: images[path]))
    monkeypatch.setattr(ctypes, "CDLL", lambda *_args, **_kwargs: pytest.fail("No DLL loading"))
    return SimpleNamespace(
        module=module,
        library=library,
        opencv=opencv,
        images=images,
        closed=closed,
        bindings=binding_root,
        notice_assets=notice_assets,
    )


def expected_report(candidate):
    return {
        "mediapipe_bindings_version": "0.10.35",
        "binding_sha256": {
            path.relative_to(candidate.bindings).as_posix(): hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
            for path in sorted(candidate.bindings.rglob("*.py"))
        },
        "required_exports": ["MpErrorFree", "MpFaceLandmarkerCreate", "MpImageCreateFromUint8Data"],
        "native_imports": ["opencv_world4120.dll"],
        "library_sha256": hashlib.sha256(candidate.library.read_bytes()).hexdigest(),
        "opencv_sha256": hashlib.sha256(candidate.opencv.read_bytes()).hexdigest(),
        "native_library_loaded": False,
        "runtime_compatibility_verified": False,
        "network_privacy_verified": False,
        "camera_opened": False,
        "real_input_sent": False,
        "release_acceptance_verified": False,
    }


def test_static_inspection_records_bindings_and_binary_identity_without_loading(candidate):
    assert candidate.module.inspect_candidate(
        candidate.library, candidate.opencv
    ) == expected_report(candidate)
    assert candidate.closed == [True, True]


@pytest.mark.parametrize("damage", ["x86", "executable", "missing_export", "opencv_mismatch"])
def test_incompatible_binary_is_rejected_and_metadata_handles_are_closed(candidate, damage):
    native = candidate.images[str(candidate.library)]
    if damage == "x86":
        native.FILE_HEADER.Machine = 0x14C
    elif damage == "executable":
        native.FILE_HEADER.Characteristics = 0
    elif damage == "missing_export":
        native.DIRECTORY_ENTRY_EXPORT.symbols.pop()
    else:
        candidate.images[str(candidate.opencv)].DIRECTORY_ENTRY_EXPORT.symbols.clear()
    with pytest.raises(ValueError):
        candidate.module.inspect_candidate(candidate.library, candidate.opencv)
    assert candidate.closed == ([True, True] if damage == "opencv_mismatch" else [True])


def test_wrong_binding_version_is_rejected_before_binary_inspection(candidate, monkeypatch):
    monkeypatch.setattr(candidate.module, "version", lambda _: "0.10.21")
    with pytest.raises(ValueError, match="matching MediaPipe"):
        candidate.module.inspect_candidate(candidate.library, candidate.opencv)
    assert candidate.closed == []


def owned_package(candidate, tmp_path, monkeypatch):
    package = tmp_path / "new-package"
    targets = [
        runtime / "_internal/mediapipe/tasks/c/libmediapipe.dll"
        for runtime in (package / "GazeMouse-CameraWorker",)
    ]
    for target in targets:
        target.parent.mkdir(parents=True)
        target.write_bytes(b"old wheel DLL in new build")
    monkeypatch.setattr(candidate.module, "inspect_package", lambda path: None)
    return package, targets


def test_staging_uses_only_the_worker_loader_path_and_preserves_existing_app(
    candidate, tmp_path, monkeypatch
):
    package, targets = owned_package(candidate, tmp_path, monkeypatch)
    original = tmp_path / "existing-app.dll"
    original.write_bytes(b"existing installed runtime")
    candidate.module.stage_candidate(package, candidate.library, candidate.opencv)
    assert [path.read_bytes() for path in targets] == [candidate.library.read_bytes()]
    assert [path.with_name("opencv_world4120.dll").read_bytes() for path in targets] == [
        candidate.opencv.read_bytes()
    ]
    assert original.read_bytes() == b"existing installed runtime"
    assert json.loads((package / "NATIVE-RUNTIME-CANDIDATE.json").read_text()) == {
        "check_kind": "native-runtime-candidate-staging",
        **expected_report(candidate),
        "opencv_notice_sha256": {
            "LICENSE": hashlib.sha256(b"synthetic OpenCV license").hexdigest(),
            "third-party/dependency.txt": hashlib.sha256(
                b"synthetic dependency license"
            ).hexdigest(),
        },
        "source_native_notice_sha256": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(candidate.notice_assets.iterdir())
        },
        "native_dependency_license_audit_complete": False,
    }
    assert (
        package / "native-notices/OpenCV-4.12/LICENSE"
    ).read_bytes() == b"synthetic OpenCV license"
    assert (
        package / "native-notices/OpenCV-4.12/third-party/dependency.txt"
    ).read_bytes() == b"synthetic dependency license"
    assert (
        package / "native-notices/MediaPipe-source-0.10.35/LICENSE"
    ).read_bytes() == b"synthetic source-native license"


@pytest.mark.parametrize(
    "damage",
    [
        "invalid_binary",
        "duplicate_loader",
        "gui_loader",
        "existing_opencv",
        "existing_manifest",
        "missing_sdk_notice",
    ],
)
def test_validation_failure_does_not_replace_any_runtime(candidate, tmp_path, monkeypatch, damage):
    package, targets = owned_package(candidate, tmp_path, monkeypatch)
    if damage == "invalid_binary":
        candidate.images[str(candidate.library)].DIRECTORY_ENTRY_EXPORT.symbols.clear()
    elif damage == "duplicate_loader":
        duplicate = package / "GazeMouse-CameraWorker/_internal/extra/libmediapipe.dll"
        duplicate.parent.mkdir()
        duplicate.write_bytes(b"unexpected DLL")
    elif damage == "gui_loader":
        gui_copy = package / "_internal/mediapipe/tasks/c/libmediapipe.dll"
        gui_copy.parent.mkdir(parents=True)
        gui_copy.write_bytes(b"GUI must not load MediaPipe")
    elif damage == "existing_opencv":
        targets[-1].with_name("opencv_world4120.dll").write_bytes(b"preserve OpenCV")
    elif damage == "missing_sdk_notice":
        (candidate.opencv.parent.parent.parent.parent / "LICENSE").unlink()
    else:
        (package / "NATIVE-RUNTIME-CANDIDATE.json").write_text("preserve existing evidence")
    with pytest.raises((ValueError, FileExistsError)):
        candidate.module.stage_candidate(package, candidate.library, candidate.opencv)
    assert [path.read_bytes() for path in targets] == [b"old wheel DLL in new build"]


def test_package_privacy_preflight_runs_before_any_replacement(candidate, tmp_path, monkeypatch):
    package, targets = owned_package(candidate, tmp_path, monkeypatch)

    def reject_private_package(path):
        raise ValueError("Private content is not allowed")

    monkeypatch.setattr(candidate.module, "inspect_package", reject_private_package)
    with pytest.raises(ValueError, match="Private content"):
        candidate.module.stage_candidate(package, candidate.library, candidate.opencv)
    assert [path.read_bytes() for path in targets] == [b"old wheel DLL in new build"]


@pytest.mark.parametrize(
    "damage",
    ["wrong_binary", "wrong_schema", "changed", "empty", "missing", "traversal", "duplicate"],
)
def test_invalid_source_notices_cannot_replace_runtime(candidate, tmp_path, monkeypatch, damage):
    package, targets = owned_package(candidate, tmp_path, monkeypatch)
    manifest_path = candidate.notice_assets / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    asset = candidate.notice_assets / "LICENSE"
    if damage == "wrong_binary":
        manifest["native_library_sha256"] = "0" * 64
    elif damage == "wrong_schema":
        manifest["schema_version"] = 2
    elif damage == "changed":
        asset.write_bytes(b"changed license")
    elif damage == "empty":
        manifest["files"] = []
    elif damage == "missing":
        asset.unlink()
    elif damage == "traversal":
        manifest["files"][0]["path"] = "../LICENSE"
    else:
        manifest["files"].append({**manifest["files"][0], "path": "license"})
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="native|Native"):
        candidate.module.stage_candidate(package, candidate.library, candidate.opencv)
    assert [path.read_bytes() for path in targets] == [b"old wheel DLL in new build"]
    assert not (package / "native-notices").exists()


def test_reviewed_assets_cover_link_inputs_and_exclude_local_machine_paths(candidate, monkeypatch):
    assets = Path(__file__).resolve().parents[1] / "third_party/native-runtime"
    monkeypatch.setattr(candidate.module, "SOURCE_NOTICE_DIRECTORY", assets)
    manifest = json.loads((assets / "manifest.json").read_bytes())
    notices = candidate.module.source_notice_files(manifest["native_library_sha256"])
    assert len(notices) == len(manifest["files"]) + 1
    assert set(manifest["linked_external_repositories"]) <= {
        "windows_opencv",
        *(component["name"] for component in manifest["components"]),
    }
    for source, _, _ in notices:
        assert not re.search(rb"[A-Za-z]:[/\\]Users[/\\]", source.read_bytes())


@pytest.mark.parametrize("tamper", [False, True])
def test_pinned_source_archive_is_staged_verbatim_without_extraction(
    candidate, tmp_path, monkeypatch, tamper
):
    package, targets = owned_package(candidate, tmp_path, monkeypatch)
    archive_path = candidate.notice_assets / "source.tar.gz"
    with tarfile.open(archive_path, "w:gz") as archive:
        member = tarfile.TarInfo("upstream/source.h")
        contents = b"synthetic source with original notice\n"
        member.size = len(contents)
        archive.addfile(member, io.BytesIO(contents))
    guide = candidate.notice_assets / "SOURCE-ACCESS.md"
    guide.write_text("Sources are in source.tar.gz.\n", encoding="utf-8")
    manifest_path = candidate.notice_assets / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    for path in (archive_path, guide):
        manifest["files"].append(
            {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        )
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    if tamper:
        archive_path.write_bytes(b"changed after review")
        with pytest.raises(ValueError, match="Native notice asset"):
            candidate.module.stage_candidate(package, candidate.library, candidate.opencv)
        assert [target.read_bytes() for target in targets] == [b"old wheel DLL in new build"]
        assert not (package / "native-notices").exists()
        return
    candidate.module.stage_candidate(package, candidate.library, candidate.opencv)
    output = package / "native-notices/MediaPipe-source-0.10.35"
    assert (output / archive_path.name).read_bytes() == archive_path.read_bytes()
    assert (output / guide.name).read_bytes() == guide.read_bytes()
    assert not (output / "upstream").exists()
    staged = json.loads((package / "NATIVE-RUNTIME-CANDIDATE.json").read_bytes())
    assert (
        staged["source_native_notice_sha256"][archive_path.name]
        == hashlib.sha256(archive_path.read_bytes()).hexdigest()
    )
    assert staged["native_library_loaded"] is False
    assert staged["native_dependency_license_audit_complete"] is False

"""Inspect and stage a source-built C API into a new package, without loading it."""

import ast
import hashlib
import json
import shutil
from importlib.metadata import distribution, version
from pathlib import Path

from gaze_mouse.package_validation import inspect_package

SOURCE_NOTICE_DIRECTORY = Path(__file__).resolve().parents[1] / "third_party/native-runtime"


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _pe_symbols(path: Path) -> tuple[set[bytes | int], dict[bytes, set[bytes | int]]]:
    import pefile

    if any(item.is_symlink() or item.is_junction() for item in (path, *path.parents)):
        raise ValueError("Native candidate must not contain linked paths")
    binary = pefile.PE(str(path), fast_load=True)
    try:
        if binary.FILE_HEADER.Machine != 0x8664 or not binary.FILE_HEADER.Characteristics & 0x2000:
            raise ValueError("Native candidate must be an x64 Windows DLL")
        binary.parse_data_directories(directories=[0, 1])
        exports = (
            {
                symbol.name if symbol.name is not None else symbol.ordinal
                for symbol in getattr(binary, "DIRECTORY_ENTRY_EXPORT", ()).symbols
            }
            if hasattr(binary, "DIRECTORY_ENTRY_EXPORT")
            else set()
        )
        imports = {
            entry.dll.lower(): {
                symbol.name if symbol.name is not None else symbol.ordinal
                for symbol in entry.imports
            }
            for entry in getattr(binary, "DIRECTORY_ENTRY_IMPORT", ())
        }
        return exports, imports
    finally:
        binary.close()


def inspect_candidate(library: Path, opencv: Path) -> dict:
    """Check binary shape/exports against installed bindings, not runtime or privacy."""
    if version("mediapipe") != "0.10.35":
        raise ValueError("Native candidate requires the matching MediaPipe 0.10.35 bindings")
    if opencv.name.casefold() != "opencv_world4120.dll":
        raise ValueError("Use the OpenCV 4.12 release DLL from the approved build SDK")
    required = {b"MpErrorFree"}
    bindings = {}
    installed = distribution("mediapipe")
    for relative in (
        "mediapipe/tasks/python/vision/core/image.py",
        "mediapipe/tasks/python/vision/face_landmarker.py",
    ):
        path = Path(installed.locate_file(relative))
        signatures = next(
            (
                node.value
                for node in ast.parse(path.read_bytes()).body
                if isinstance(node, ast.Assign)
                and any(
                    isinstance(target, ast.Name) and target.id == "_CTYPES_SIGNATURES"
                    for target in node.targets
                )
            ),
            None,
        )
        if signatures is None:
            raise ValueError("Cannot inspect the installed MediaPipe C API signatures")
        names = {
            node.args[0].value.encode("ascii")
            for node in ast.walk(signatures)
            if isinstance(node, ast.Call)
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
            and node.args[0].value.startswith("Mp")
        }
        if not names:
            raise ValueError("The installed MediaPipe C API signatures are empty")
        required.update(names)
        bindings[relative] = _sha256(path)
    exports, imports = _pe_symbols(library)
    missing = required - exports
    if missing:
        raise ValueError(
            "Native candidate is missing C API exports: "
            + ", ".join(sorted(name.decode("ascii") for name in missing))
        )
    opencv_exports, _ = _pe_symbols(opencv)
    if imports.get(b"opencv_world4120.dll", set()) - opencv_exports:
        raise ValueError("The OpenCV DLL does not provide the candidate's imported symbols")
    return {
        "mediapipe_bindings_version": "0.10.35",
        "binding_sha256": bindings,
        "required_exports": sorted(name.decode("ascii") for name in required),
        "native_imports": sorted(name.decode("ascii") for name in imports),
        "library_sha256": _sha256(library),
        "opencv_sha256": _sha256(opencv),
        "native_library_loaded": False,
        "runtime_compatibility_verified": False,
        "network_privacy_verified": False,
        "camera_opened": False,
        "real_input_sent": False,
        "release_acceptance_verified": False,
    }


def source_notice_files(library_sha256: str) -> list[tuple[Path, Path, str]]:
    """Use only notice assets reviewed for this exact source-built binary."""
    manifest_path = SOURCE_NOTICE_DIRECTORY / "manifest.json"
    if any(
        item.is_symlink() or item.is_junction() for item in (manifest_path, *manifest_path.parents)
    ):
        raise ValueError("Linked native notice assets are not allowed")
    manifest = json.loads(manifest_path.read_bytes())
    if manifest["schema_version"] != 1 or manifest["native_library_sha256"] != library_sha256:
        raise ValueError("Native notice inventory does not match this source-built DLL")
    if not manifest["files"]:
        raise ValueError("Native notice inventory must not be empty")
    result = [(manifest_path, Path("manifest.json"), _sha256(manifest_path))]
    seen = {"manifest.json"}
    for entry in manifest["files"]:
        relative = Path(entry["path"])
        if (
            relative.anchor
            or ".." in relative.parts
            or "\\" in entry["path"]
            or ":" in entry["path"]
            or relative.as_posix() != entry["path"]
            or relative.as_posix().casefold() in seen
        ):
            raise ValueError("Unsafe or duplicate native notice path")
        source = SOURCE_NOTICE_DIRECTORY / relative
        if any(item.is_symlink() or item.is_junction() for item in (source, *source.parents)):
            raise ValueError("Linked native notice assets are not allowed")
        if not source.is_file() or not source.stat().st_size or _sha256(source) != entry["sha256"]:
            raise ValueError("Native notice asset is missing, empty or changed")
        seen.add(relative.as_posix().casefold())
        result.append((source, relative, entry["sha256"]))
    return result


def stage_candidate(package: Path, library: Path, opencv: Path) -> None:
    """Called only for the build script's newly owned, separate output directory."""
    report = inspect_candidate(library, opencv)
    inspect_package(package)
    manifest = package / "NATIVE-RUNTIME-CANDIDATE.json"
    if manifest.exists():
        raise FileExistsError("Preserving an existing native candidate manifest")
    source_notices = source_notice_files(report["library_sha256"])
    source_notice_output = package / "native-notices/MediaPipe-source-0.10.35"
    if source_notice_output.exists():
        raise FileExistsError("Preserving existing source-native license notices")
    sdk = opencv.parent.parent.parent.parent
    sdk_license = sdk / "LICENSE"
    sdk_notices = sdk / "etc/licenses"
    if not sdk_license.is_file() or not sdk_notices.is_dir():
        raise ValueError("Keep the release DLL in its OpenCV SDK with the bundled license notices")
    notices = [(sdk_license, Path("LICENSE"))]
    for source in sorted(sdk_notices.rglob("*")):
        if source.is_symlink() or source.is_junction():
            raise ValueError("Linked OpenCV notices are not allowed")
        if source.is_file():
            notices.append((source, Path("third-party") / source.relative_to(sdk_notices)))
    for path in (sdk_license, sdk_notices):
        if any(item.is_symlink() or item.is_junction() for item in (path, *path.parents)):
            raise ValueError("Linked OpenCV notices are not allowed")
    notice_output = package / "native-notices/OpenCV-4.12"
    if notice_output.exists():
        raise FileExistsError("Preserving existing native license notices")
    # Only the camera worker loads MediaPipe; the GUI bundle must not carry a copy.
    if list(package.joinpath("_internal").rglob("libmediapipe.dll")):
        raise ValueError("The GUI bundle must not contain a MediaPipe DLL")
    runtime = package / "GazeMouse-CameraWorker"
    target = runtime / "_internal/mediapipe/tasks/c/libmediapipe.dll"
    if list(runtime.joinpath("_internal").rglob("libmediapipe.dll")) != [target]:
        raise ValueError("Expected exactly one MediaPipe DLL at the loader's package path")
    cv_target = target.parent / "opencv_world4120.dll"
    if cv_target.exists():
        raise FileExistsError("Preserving an unexpected existing OpenCV runtime")
    destinations = ((library, target, "library_sha256"), (opencv, cv_target, "opencv_sha256"))
    for source, target, hash_key in destinations:
        shutil.copyfile(source, target)
        if _sha256(target) != report[hash_key]:
            raise ValueError("Native candidate changed while staging; preserve the partial output")
    report["opencv_notice_sha256"] = {}
    for source, relative in notices:
        target = notice_output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        report["opencv_notice_sha256"][relative.as_posix()] = _sha256(target)
    report["source_native_notice_sha256"] = {}
    for source, relative, expected in source_notices:
        target = source_notice_output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        if _sha256(target) != expected:
            raise ValueError("Native notice changed while staging; preserve the partial output")
        report["source_native_notice_sha256"][relative.as_posix()] = expected
    report["native_dependency_license_audit_complete"] = False
    inspect_package(package)
    with manifest.open("x", encoding="utf-8") as stream:
        json.dump({"check_kind": "native-runtime-candidate-staging", **report}, stream, indent=2)

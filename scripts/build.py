"""Build with an isolated native-library search path, regardless of the parent shell."""

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path
from uuid import uuid4


def check_package_limit(root: Path, output: Path, maximum: int) -> None:
    if type(maximum) is not int or maximum < 1:
        raise ValueError("Package folder limit must be a positive integer")
    directory = root / "dist"
    if directory.is_symlink() or directory.is_junction():
        raise ValueError("Linked dist directory is not allowed")
    if output.exists() or not directory.exists():
        return
    packages = [
        child
        for child in directory.iterdir()
        if child.is_dir()
        and (
            (child / "GazeMouse").is_dir()
            or (child / "Protection").is_dir()
            or (child / "GazeMouse.exe").is_file()
        )
    ]
    if len(packages) >= maximum and not any(output.is_relative_to(p) for p in packages):
        raise ValueError(
            f"dist already contains {len(packages)} package folders (limit {maximum}). "
            "Review obsolete builds before creating another; no package was deleted. "
            "Use --max-package-folders only when more builds must be retained."
        )


def finish_build_work(root: Path, work: Path, output: Path, *, keep: bool) -> None:
    """Called only after a successful build; remove this invocation's own scratch directory."""
    root, work = root.absolute(), work.absolute()
    if work.parent != root / "work" or not re.fullmatch(
        r"(?:application|protection)-build-[0-9a-f]{32}", work.name
    ):
        raise ValueError("Only a newly created build workspace may be cleaned")
    history = root / "work/build-history"
    for path in (work, history, *work.parents):
        if path.is_symlink() or path.is_junction():
            raise ValueError("Linked build workspace/history is not allowed")
    history.mkdir(parents=True, exist_ok=True)
    record = {"output": str(output), "build_succeeded": True, "work_removed": False}
    receipt = history / (work.name + ".json")
    with receipt.open("x", encoding="utf-8") as stream:
        json.dump(record, stream, indent=2)
    if keep:
        print(f"Build workspace retained by --keep-build-work: {work}")
        return
    # Inspect the whole tree before any removal; never follow linked descendants.
    pending = [work]
    while pending:
        for path in pending.pop().iterdir():
            if path.is_symlink() or path.is_junction():
                raise ValueError("Linked build workspace entry; preserve workspace for review")
            if path.is_dir():
                pending.append(path)
    shutil.rmtree(work)
    record["work_removed"] = True
    receipt.write_text(json.dumps(record, indent=2), encoding="utf-8")
    print(f"Removed completed build workspace: {work}")


# The GUI only reads tracking.CAMERA_PRIVACY_BLOCK; capture, inference and preview
# encoding run in the camera worker, which imports these lazily inside its own bundle.
GUI_EXCLUDED_MODULES = ("cv2", "mediapipe", "matplotlib", "PIL")
# MediaPipe's vision package imports matplotlib.pyplot (and through it PIL) at import
# time, so the worker keeps both; the audio-only and Qt bindings are never imported.
WORKER_EXCLUDED_MODULES = (
    "PySide6",
    "shiboken6",
    "httpx",
    "keyring",
    "uiautomation",
    "sounddevice",
)
# Capture only uses the MSMF/DirectShow backends; OpenCV loads the FFmpeg plugin lazily.
UNUSED_WORKER_BINARIES = ("_internal/cv2/opencv_videoio_ffmpeg*.dll",)


def remove_unused_worker_binaries(worker: Path) -> list[str]:
    """Called on the newly built worker only; returns the removed relative paths."""
    removed = []
    for pattern in UNUSED_WORKER_BINARIES:
        for path in sorted(worker.glob(pattern)):
            if path.is_symlink() or path.is_junction() or not path.is_file():
                raise ValueError(f"Unexpected worker binary entry: {path}")
            path.unlink()
            removed.append(path.relative_to(worker).as_posix())
    return removed


def check_gui_excludes_camera_runtime(package: Path) -> None:
    internal = package / "_internal"
    bundled = [name for name in GUI_EXCLUDED_MODULES if (internal / name).exists()]
    if bundled or list(internal.rglob("libmediapipe.dll")):
        raise ValueError(f"GUI bundle must not carry the camera runtime: {bundled}")


def build_path(system_root: Path, executable: Path, base_prefix: Path) -> str:
    return os.pathsep.join(
        str(path)
        for path in (executable.parent, base_prefix, system_root / "System32", system_root)
    )


def camera_build_arguments(
    *,
    package_directory: Path = Path("dist/GazeMouse"),
    work_directory: Path = Path("build/camera-worker"),
    spec_directory: Path = Path("work"),
) -> list[str]:
    return [
        "--clean",
        "--noconfirm",
        "--onedir",
        "--console",
        "--name",
        "GazeMouse-CameraWorker",
        "--distpath",
        str(package_directory),
        "--workpath",
        str(work_directory),
        "--specpath",
        str(spec_directory),
        "--paths",
        "src",
        "--collect-all",
        "mediapipe",
        *(item for module in WORKER_EXCLUDED_MODULES for item in ("--exclude-module", module)),
        "camera_launch.py",
    ]


def main(
    *,
    package_directory: Path | None = None,
    native_library: Path | None = None,
    opencv_library: Path | None = None,
    keep_build_work: bool = False,
    max_package_folders: int = 8,
):
    if (native_library is None) != (opencv_library is None):
        raise ValueError("Provide both the native MediaPipe and OpenCV candidate libraries")
    if native_library is not None:
        if package_directory is None:
            raise ValueError("A native candidate requires a new --package-directory")
        native_library = native_library.absolute()
        opencv_library = opencv_library.absolute()
        from native_runtime import inspect_candidate

        inspect_candidate(native_library, opencv_library)
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    from check_version import check_version

    check_version(root / "pyproject.toml", root / "scripts/installer.iss")
    if not (root / "models/face_landmarker.task").is_file():
        raise SystemExit("Run scripts/download_model.py first.")
    user_guide = root / "docs/USER-GUIDE.md"
    if not user_guide.is_file():
        raise SystemExit("Missing docs/USER-GUIDE.md; keep the offline guide in the package.")
    project_license = root / "LICENSE"
    if not project_license.is_file():
        raise SystemExit("Missing LICENSE; keep the project copyright and license in the package.")
    isolated_output = package_directory is not None
    if isolated_output:
        package_directory = (root / package_directory).absolute()
        if (
            ".." in package_directory.parts
            or package_directory.name != "GazeMouse"
            or any(
                path.is_symlink() or path.is_junction()
                for path in (package_directory, *package_directory.parents)
            )
            or not package_directory.resolve().is_relative_to(root / "dist")
        ):
            raise ValueError("Use a new, unlinked dist subdirectory ending in GazeMouse")
        if package_directory.exists():
            raise FileExistsError("Build output already exists; choose a new GazeMouse directory")
        check_package_limit(root, package_directory, max_package_folders)
        # Own the output before PyInstaller's overwrite mode can run. A distinct
        # workspace also leaves prior successful builds and their specs untouched.
        package_directory.mkdir(parents=True)
    else:
        package_directory = root / "dist/GazeMouse"
        check_package_limit(root, package_directory, max_package_folders)
    build_work = root / "work" / ("application-build-" + uuid4().hex)
    build_work.mkdir(parents=True)
    # Apply inside Python too: launch hosts may reconstruct a child's environment.
    os.environ["PATH"] = build_path(
        Path(os.environ["SystemRoot"]), Path(sys.executable), Path(sys.base_prefix)
    )
    os.environ["PYINSTALLER_CONFIG_DIR"] = str(build_work / "pyinstaller-cache")
    from PyInstaller.__main__ import run

    run(
        [
            "--clean",
            "--noconfirm",
            "--onedir",
            "--windowed",
            "--name",
            "GazeMouse",
            "--distpath",
            str(package_directory.parent),
            "--workpath",
            str(build_work / "main"),
            "--specpath",
            str(build_work),
            "--paths",
            "src",
            "--additional-hooks-dir",
            str(root / "scripts/hooks"),
            *(item for module in GUI_EXCLUDED_MODULES for item in ("--exclude-module", module)),
            "--collect-all",
            "uiautomation",
            "--hidden-import",
            "keyring.backends.Windows",
            "--hidden-import",
            "anyio._backends._asyncio",
            "--add-data",
            f"{root / 'models/face_landmarker.task'};models",
            str(root / "launch.py"),
        ]
    )
    run(
        camera_build_arguments(
            package_directory=package_directory,
            work_directory=build_work / "camera-worker",
            spec_directory=build_work,
        )
    )
    check_gui_excludes_camera_runtime(package_directory)
    for removed in remove_unused_worker_binaries(package_directory / "GazeMouse-CameraWorker"):
        print(f"Removed unused worker binary: {removed}")
    from collect_notices import collect, runtime_distributions

    collect(package_directory, runtime_distributions())
    shutil.copyfile(user_guide, package_directory / "USER-GUIDE.md")
    shutil.copyfile(project_license, package_directory / "LICENSE")
    if native_library is not None:
        from native_runtime import stage_candidate

        stage_candidate(package_directory, native_library, opencv_library)
    finish_build_work(root, build_work, package_directory, keep=keep_build_work)
    print(f"Built package: {package_directory}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--package-directory",
        type=Path,
        help="New dist subdirectory ending in GazeMouse; never overwrites an earlier package",
    )
    parser.add_argument(
        "--native-library",
        type=Path,
        help="Source-built C API candidate; requires a separate new package directory",
    )
    parser.add_argument(
        "--opencv-library",
        type=Path,
        help="Matching OpenCV 4.12 release DLL; used only with --native-library",
    )
    parser.add_argument("--keep-build-work", action="store_true")
    parser.add_argument("--max-package-folders", type=int, default=8)
    args = parser.parse_args()
    main(
        package_directory=args.package_directory,
        native_library=args.native_library,
        opencv_library=args.opencv_library,
        keep_build_work=args.keep_build_work,
        max_package_folders=args.max_package_folders,
    )

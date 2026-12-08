"""Build a separate synthetic-only process for future network-isolation experiments."""

import argparse
import os
import sys
from pathlib import Path
from uuid import uuid4

from build import build_path


def build_arguments(
    root: Path, *, package_directory: Path | None = None, build_work: Path | None = None
) -> list[str]:
    return [
        "--clean",
        "--noconfirm",
        "--onedir",
        "--console",
        "--name",
        "GazeMouse-CameraProbe",
        "--distpath",
        str(package_directory.parent if package_directory else root / "dist/network-probe"),
        "--workpath",
        str(build_work if build_work else root / "build/network-probe"),
        "--specpath",
        str(build_work if build_work else root / "work"),
        "--paths",
        str(root / "src"),
        "--collect-all",
        "mediapipe",
        "--exclude-module",
        "PySide6",
        "--exclude-module",
        "httpx",
        "--exclude-module",
        "keyring",
        "--add-data",
        str(root / "models/face_landmarker.task") + ";models",
        str(root / "scripts/verify_tracking_runtime.py"),
    ]


def main(*, package_directory: Path | None = None):
    root = Path(__file__).resolve().parents[1]
    if not (root / "models/face_landmarker.task").is_file():
        raise SystemExit("Run scripts/download_model.py first.")
    build_work = None
    if package_directory is not None:
        package_directory = (root / package_directory).absolute()
        if (
            ".." in package_directory.parts
            or package_directory.name != "GazeMouse-CameraProbe"
            or not package_directory.resolve().is_relative_to(root / "dist")
            or any(
                path.is_symlink() or path.is_junction()
                for path in (package_directory, *package_directory.parents)
            )
        ):
            raise ValueError(
                "Use a new, unlinked dist subdirectory ending in GazeMouse-CameraProbe"
            )
        # Claim fresh output before PyInstaller's overwrite mode; prior probes stay untouched.
        package_directory.mkdir(parents=True)
        build_work = root / "work" / ("camera-probe-build-" + uuid4().hex)
        build_work.mkdir(parents=True)
    os.chdir(root)
    os.environ["PATH"] = build_path(
        Path(os.environ["SystemRoot"]), Path(sys.executable), Path(sys.base_prefix)
    )
    os.environ["PYINSTALLER_CONFIG_DIR"] = str(
        build_work / "pyinstaller-cache" if build_work else root / "work/pyinstaller-cache"
    )
    from PyInstaller.__main__ import run

    run(build_arguments(root, package_directory=package_directory, build_work=build_work))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--package-directory", type=Path, help="Preserve old probes in a new output"
    )
    main(package_directory=parser.parse_args().package_directory)

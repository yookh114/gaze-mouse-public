"""Build a separate experimental protection payload. Never installs or elevates it."""

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from uuid import uuid4

from build import build_path, check_package_limit, finish_build_work
from gaze_mouse.package_validation import inspect_package
from protection_payload import HELPER_EXCLUDED_MODULES, inspect_helper, require_reviewed_toolchain


def helper_build_arguments(work):
    arguments = [
        "--clean",
        "--noconfirm",
        "--onedir",
        "--windowed",
        "--uac-admin",
        "--contents-directory",
        "_protection",
        "--name",
        "GazeMouse-Protection",
        "--distpath",
        str(work / "dist"),
        "--workpath",
        str(work / "build"),
        "--specpath",
        str(work),
        "--paths",
        "src",
    ]
    for module in HELPER_EXCLUDED_MODULES:
        arguments.extend(("--exclude-module", module))
    return [*arguments, "protection_launch.py"]


def build(source, output, *, keep_build_work=False, max_package_folders=8):
    require_reviewed_toolchain()
    root = Path(__file__).resolve().parents[1]
    source, output = source.absolute(), output.absolute()
    inspect_package(source)
    if (source / "GazeMouse-Protection.exe").exists() or (source / "_protection").exists():
        raise ValueError("Source already contains a protection payload")
    if (
        ".." in output.parts
        or output.name != "Protection"
        or any(path.is_symlink() or path.is_junction() for path in (output, *output.parents))
        or not output.resolve().is_relative_to(root / "dist")
        or output.resolve().is_relative_to(source.resolve())
    ):
        raise ValueError("Use a new unlinked dist subdirectory ending in Protection")
    if output.exists():
        raise FileExistsError("Protection output already exists")
    check_package_limit(root, output, max_package_folders)
    # Reserve a fresh output before invoking any overwrite-capable build tool.
    output.mkdir(parents=True)
    for path in source.iterdir():
        destination = output / path.name
        if path.is_dir():
            shutil.copytree(path, destination)
        else:
            shutil.copy2(path, destination)
    work = root / "work" / ("protection-build-" + uuid4().hex)
    work.mkdir()
    previous = Path.cwd()
    previous_environment = {
        name: os.environ.get(name) for name in ("PATH", "PYINSTALLER_CONFIG_DIR")
    }
    from PyInstaller.__main__ import run

    try:
        os.chdir(root)
        os.environ["PATH"] = build_path(
            Path(os.environ["SystemRoot"]), Path(sys.executable), Path(sys.base_prefix)
        )
        os.environ["PYINSTALLER_CONFIG_DIR"] = str(work / "cache")
        run(helper_build_arguments(work))
    finally:
        os.chdir(previous)
        for name, value in previous_environment.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
    helper = work / "dist/GazeMouse-Protection"
    inspection = inspect_helper(helper)
    for path in helper.iterdir():
        destination = output / path.name
        if destination.exists():
            raise FileExistsError("Helper payload would overwrite an existing runtime file")
        if path.is_dir():
            shutil.copytree(path, destination)
        else:
            shutil.copy2(path, destination)
    # Verify the merged result, not just the intermediate executable.
    if inspect_helper(output) != inspection:
        raise ValueError("Protection helper inspection changed after copying")
    hashes = {}
    for path in sorted(output.rglob("*")):
        if path.is_file():
            with path.open("rb") as stream:
                hashes[path.relative_to(output).as_posix()] = hashlib.file_digest(
                    stream, "sha256"
                ).hexdigest()
    report = {
        **inspection,
        "camera_preview_protocol": 1,
        "source_package_rebuilt": False,
        "release_ready": False,
        "file_sha256": hashes,
    }
    with (output / "PROTECTION-BUILD.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
    finish_build_work(root, work, output, keep=keep_build_work)
    print(f"Statically inspected {len(hashes)} files; helper was not executed")
    print(f"Built experimental internal protection payload: {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-package", required=True, type=Path)
    parser.add_argument("--output-directory", required=True, type=Path)
    parser.add_argument("--keep-build-work", action="store_true")
    parser.add_argument("--max-package-folders", type=int, default=8)
    arguments = parser.parse_args()
    build(
        arguments.source_package,
        arguments.output_directory,
        keep_build_work=arguments.keep_build_work,
        max_package_folders=arguments.max_package_folders,
    )

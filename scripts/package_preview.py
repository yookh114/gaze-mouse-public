"""Create a portable preview ZIP and checksum without installing or running the app."""

import argparse
import hashlib
import tomllib
import zipfile
from pathlib import Path

from gaze_mouse.package_validation import MODEL_SHA256 as MODEL_SHA256
from gaze_mouse.package_validation import REQUIRED as REQUIRED
from gaze_mouse.package_validation import inspect_package as validate_package

NOTICE = """Gaze Mouse - DEVELOPMENT PREVIEW ONLY
Extract the entire GazeMouse folder before starting GazeMouse.exe --preview.
Read Korean instructions at GazeMouse/USER-GUIDE.md.
The project's MIT terms are in GazeMouse/LICENSE; third-party terms remain separate.
Real camera capture remains disabled pending privacy verification.
No live gaze accuracy, Jev service, installer or code-signing approval is implied.
MediaPipe inference checks require separate, explicitly authorized isolation tests.
The adjacent SHA256 file detects corruption, not publisher authenticity.
"""


def inspect_package(package: Path) -> list[Path]:
    return validate_package(package, expected_model_hash=MODEL_SHA256)


def create_archive(package: Path, archive: Path, *, max_archives: int = 3) -> Path:
    files = inspect_package(package)
    package = package.resolve(strict=True)
    archive = archive.absolute()
    checksum = archive.with_suffix(archive.suffix + ".sha256")
    if any(
        path.is_symlink() or path.is_junction() for path in (archive, checksum, *archive.parents)
    ):
        raise ValueError("Linked archive or checksum path is not allowed")
    archive = archive.resolve()
    checksum = archive.with_suffix(archive.suffix + ".sha256")
    if archive.is_relative_to(package):
        raise ValueError("Archive must be outside the package directory")
    if archive.exists() or checksum.exists():
        raise FileExistsError("Archive or checksum already exists; choose a new filename")
    if type(max_archives) is not int or max_archives < 1:
        raise ValueError("Archive limit must be a positive integer")
    if len(list(archive.parent.glob("*.zip"))) >= max_archives:
        raise ValueError(
            f"Archive folder reached its {max_archives}-ZIP limit. Review obsolete archives "
            "before adding another, or explicitly change --max-archives. No ZIP was deleted."
        )
    archive.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation preserves earlier release artifacts, even on concurrent runs.
    with archive.open("xb") as output:
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as bundle:
            bundle.writestr("PREVIEW-README.txt", NOTICE)
            for path in files:
                bundle.write(path, "GazeMouse/" + path.relative_to(package).as_posix())
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    with checksum.open("x", encoding="utf-8") as output:
        output.write(f"{digest}  {archive.name}\n")
    return checksum


def main():
    root = Path(__file__).resolve().parents[1]
    with (root / "pyproject.toml").open("rb") as stream:
        version = tomllib.load(stream)["project"]["version"]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, default=root / "dist/GazeMouse")
    parser.add_argument("--check-only", action="store_true", help="Validate without writing a ZIP")
    parser.add_argument("--max-archives", type=int, default=3)
    parser.add_argument(
        "--output",
        type=Path,
        default=root / f"dist/portable/GazeMouse-{version}-Windows-Preview.zip",
    )
    args = parser.parse_args()
    if args.check_only:
        print(f"Package check passed: {len(inspect_package(args.package))} files")
        return
    checksum = create_archive(args.package, args.output, max_archives=args.max_archives)
    print(f"Portable archive: {args.output.resolve()}")
    print(f"SHA256: {checksum}")


if __name__ == "__main__":
    main()

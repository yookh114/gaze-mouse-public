"""Read-only portable runtime validation shared by staging and ZIP packaging."""

import hashlib
from pathlib import Path

MODEL_SHA256 = "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"
REQUIRED = (
    "GazeMouse.exe",
    "GazeMouse-CameraWorker/GazeMouse-CameraWorker.exe",
    "_internal/models/face_landmarker.task",
    "THIRD-PARTY-NOTICES.md",
    "LICENSE",
    "USER-GUIDE.md",
)
PRIVATE_DIRECTORIES = frozenset(
    {
        "profiles",
        "calibration_data",
        "recordings",
        "logs",
        "secrets",
        "credentials",
        "personal-training",
    }
)
PRIVATE_FILES = frozenset({"profile.json", "settings.json", "settings.local.json"})
PRIVATE_SUFFIXES = frozenset({".log", ".pem", ".key"})
PUBLIC_CERTIFICATE = ("_internal", "certifi", "cacert.pem")


def inspect_package(package: Path, *, expected_model_hash: str = MODEL_SHA256) -> list[Path]:
    package = package.absolute()
    if any(path.is_symlink() or path.is_junction() for path in (package, *package.parents)):
        raise ValueError("Linked package directory is not allowed")
    package = package.resolve(strict=True)
    for relative in REQUIRED:
        artifact = package / relative
        if not artifact.is_file():
            raise ValueError(f"Incomplete package: missing {relative}")
        if relative in {"THIRD-PARTY-NOTICES.md", "LICENSE", "USER-GUIDE.md"}:
            if artifact.stat().st_size == 0:
                raise ValueError(f"Empty package notice: {relative}")
    files = []
    for path in sorted(package.rglob("*")):
        if path.is_symlink() or path.is_junction():
            raise ValueError("Linked files and directories are not allowed in a package")
        parts = tuple(part.casefold() for part in path.relative_to(package).parts)
        name = parts[-1]
        if (
            any(part in PRIVATE_DIRECTORIES for part in parts)
            or name in PRIVATE_FILES
            or name == ".env"
            or name.startswith(".env.")
            or (name.startswith("calibration") and name.endswith(".json"))
            or (name.startswith(("personal-training", "personal-model")) and name.endswith(".json"))
            or (path.suffix.casefold() in PRIVATE_SUFFIXES and parts[-3:] != PUBLIC_CERTIFICATE)
        ):
            raise ValueError(
                f"Private content is not allowed in a package: {path.relative_to(package)}"
            )
        if path.is_file():
            files.append(path)
    with (package / REQUIRED[2]).open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected_model_hash:
            raise ValueError("Model checksum mismatch")
    return files

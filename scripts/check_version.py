"""Reject preview builds whose installer and project versions disagree."""

import argparse
import re
import tomllib
from pathlib import Path


def check_version(project: Path, installer: Path) -> str:
    with project.open("rb") as stream:
        version = tomllib.load(stream)["project"]["version"]
    source = installer.read_text(encoding="utf-8-sig")
    matches = re.findall(r'^#define\s+AppVersion\s+"([^"]+)"\s*$', source, re.MULTILINE)
    if len(matches) != 1:
        raise ValueError("Installer must define AppVersion exactly once")
    if matches[0] != version:
        raise ValueError(f"Installer version {matches[0]} does not match project version {version}")
    return version


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=root / "pyproject.toml")
    parser.add_argument("--installer", type=Path, default=root / "scripts/installer.iss")
    args = parser.parse_args()
    print(f"Version check passed: {check_version(args.project, args.installer)}")


if __name__ == "__main__":
    main()

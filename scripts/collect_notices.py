"""Copy installed runtime wheel notices into a frozen preview package.

This inventory is a review aid, not a determination of license compliance.
"""

import argparse
import hashlib
import importlib.metadata as metadata
import json
import re
import shutil
import sys
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

SUPPLEMENT_DIRECTORY = Path(__file__).resolve().parents[1] / "third_party/licenses"


def runtime_distributions(project: str = "gaze-mouse") -> list[metadata.Distribution]:
    pending = [project]
    seen: set[str] = set()
    result = []
    while pending:
        name = pending.pop()
        key = canonicalize_name(name)
        if key in seen:
            continue
        distribution = metadata.distribution(name)
        seen.add(key)
        if key != canonicalize_name(project):
            result.append(distribution)
        for item in distribution.requires or ():
            requirement = Requirement(item)
            # Development extras must not appear in the runtime distribution.
            if requirement.marker and not requirement.marker.evaluate({"extra": ""}):
                continue
            pending.append(requirement.name)
    # The frozen EXE includes PyInstaller's bootloader even though PyInstaller is
    # a build dependency, not an imported application dependency.
    result.append(metadata.distribution("pyinstaller"))
    return sorted(result, key=lambda item: canonicalize_name(item.metadata["Name"]))


def wheel_notice_files(distribution: metadata.Distribution) -> list[tuple[Path, Path]]:
    notices = []
    for item in distribution.files or ():
        recorded_path = Path(str(item))
        parts = recorded_path.parts
        if not parts or recorded_path.anchor:
            continue
        if any(part in {"", ".", ".."} for part in parts):
            continue
        if not re.search(
            r"(?:^|[_-])(licen[cs]e|copying|copyright|notice)(?:$|[._-])", parts[-1], re.I
        ):
            continue
        if recorded_path.suffix.casefold() not in {
            "",
            ".txt",
            ".md",
            ".rst",
            ".html",
            ".apache",
            ".bsd",
            ".gpl",
            ".lgpl",
            ".lesser",
            ".mit",
            ".external",
        }:
            continue
        # Qt's commercial-license reference is not an open-source license grant.
        if parts[-1].casefold() == "licenseref-qt-commercial.txt":
            continue
        source = Path(distribution.locate_file(item))
        if source.is_file() and not source.is_symlink():
            # Keep existing metadata notice paths stable. Notices accompanying
            # bundled fonts/native code have a distinct namespace to avoid collisions.
            relative = (
                Path(*parts[1:]) if parts[0].endswith(".dist-info") else Path("bundled", *parts)
            )
            notices.append((source, relative))
    return notices


def upstream_notice_files(distribution: metadata.Distribution) -> list[tuple[Path, Path, str]]:
    manifest = json.loads((SUPPLEMENT_DIRECTORY / "manifest.json").read_text(encoding="utf-8"))
    if manifest["schema_version"] != 1:
        raise ValueError("Unsupported upstream license manifest version")
    notices = []
    name = canonicalize_name(distribution.metadata["Name"])
    for supplement in manifest["supplements"]:
        if name not in supplement["packages"] or distribution.version != supplement["version"]:
            continue
        for entry in supplement["files"]:
            relative = Path(entry["path"])
            if relative.anchor or ".." in relative.parts or relative.suffix != ".txt":
                raise ValueError("Unsafe upstream license path")
            source = SUPPLEMENT_DIRECTORY / relative
            if (
                source.is_symlink()
                or source.is_junction()
                or not source.resolve(strict=True).is_relative_to(SUPPLEMENT_DIRECTORY.resolve())
            ):
                raise ValueError("Linked upstream license is not allowed")
            if not source.is_file() or source.stat().st_size == 0:
                raise ValueError(f"Missing or empty upstream license: {relative}")
            if hashlib.sha256(source.read_bytes()).hexdigest() != entry["sha256"]:
                raise ValueError(f"Upstream license checksum mismatch: {relative}")
            notices.append((source, Path("upstream", relative.name), entry["source"]))
    return notices


def collect(package: Path, distributions: list[metadata.Distribution]) -> list[str]:
    if not package.is_dir():
        raise ValueError(f"Missing package directory: {package}")
    destination = package / "THIRD_PARTY_LICENSES"
    if destination.exists():
        raise FileExistsError(f"Refusing to overwrite existing notices: {destination}")
    # Check pinned assets before producing a partial or misleading notice inventory.
    inventory = [
        (distribution, wheel_notice_files(distribution), upstream_notice_files(distribution))
        for distribution in distributions
    ]
    destination.mkdir()
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if python_license.is_file():
        shutil.copyfile(python_license, destination / "Python-LICENSE.txt")
        python_notice = "Python runtime license: THIRD_PARTY_LICENSES/Python-LICENSE.txt."
    else:
        python_notice = "Python runtime license: MISSING - review required."
    lines = [
        "# Third-party runtime notice inventory",
        "",
        "Development preview only. This inventory follows Python package dependency metadata;",
        "bundled native/indirect components and final redistribution terms still need review.",
        "Qt/PySide6 is included. Supplied license texts are listed below; source access and",
        "library replacement obligations are not yet verified; this is not public-release approval.",
        python_notice,
        "",
        "| Package | Version | Declared license | Included notice files |",
        "| --- | --- | --- | --- |",
    ]
    supplemented = []
    for distribution, wheel_notices, upstream_notices in inventory:
        name = distribution.metadata["Name"]
        version = distribution.version
        license_name = distribution.metadata.get("License-Expression") or distribution.metadata.get(
            "License", "Not declared"
        )
        license_name = " ".join(license_name.split())
        if len(license_name) > 120:
            license_name = license_name[:117] + "..."
        folder = destination / f"{canonicalize_name(name)}-{version}"
        copied = []
        for source, relative in [
            *wheel_notices,
            *((source, path) for source, path, _ in upstream_notices),
        ]:
            target = folder / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            copied.append((target.relative_to(package)).as_posix())
        for _, relative, url in upstream_notices:
            supplemented.append((name, version, (folder / relative).relative_to(package), url))

        def safe(value: str) -> str:
            return value.replace("|", "\\|")

        lines.append(
            f"| {safe(name)} | {safe(version)} | {safe(license_name)} | "
            f"{safe(', '.join(copied) if copied else 'MISSING - review required')} |"
        )
    if supplemented:
        shutil.copyfile(
            SUPPLEMENT_DIRECTORY / "manifest.json", destination / "UPSTREAM-SOURCES.json"
        )
        lines.extend(
            [
                "",
                "## Version-matched upstream license text supplements",
                "",
                "Original source URLs and SHA256 pins are in THIRD_PARTY_LICENSES/UPSTREAM-SOURCES.json.",
                "These texts supplement missing wheel notices; they do not prove full redistribution compliance.",
                "",
                "| Package | Version | Included text | Original upstream source |",
                "| --- | --- | --- | --- |",
            ]
        )
        for name, version, relative, url in supplemented:
            lines.append(f"| {name} | {version} | {relative.as_posix()} | {url} |")
        if any(
            relative.name == "qtbase-freetype-license.txt" for _, _, relative, _ in supplemented
        ):
            lines.extend(
                [
                    "",
                    "Qt's font support uses the FreeType project. FreeType copyright and license",
                    "texts are included in the version-matched qtbase-freetype notice files above.",
                ]
            )
    (package / "THIRD-PARTY-NOTICES.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    args = parser.parse_args()
    distributions = runtime_distributions()
    collect(args.package, distributions)
    print(f"Collected notices for {len(distributions)} distributions and the Python runtime.")


if __name__ == "__main__":
    main()

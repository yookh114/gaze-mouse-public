"""Read-only Qt DLL import check. Never load or replace application libraries."""

import argparse
import hashlib
import json
from pathlib import Path

REPLACEMENTS = {
    "bin/Qt6Core.dll": "_internal/PySide6/Qt6Core.dll",
    "bin/Qt6Gui.dll": "_internal/PySide6/Qt6Gui.dll",
    "bin/Qt6Widgets.dll": "_internal/PySide6/Qt6Widgets.dll",
    "bin/Qt6Network.dll": "_internal/PySide6/Qt6Network.dll",
    "plugins/platforms/qwindows.dll": "_internal/PySide6/plugins/platforms/qwindows.dll",
    "plugins/platforms/qoffscreen.dll": "_internal/PySide6/plugins/platforms/qoffscreen.dll",
    "plugins/imageformats/qjpeg.dll": "_internal/PySide6/plugins/imageformats/qjpeg.dll",
}


def _regular_file(path: Path) -> None:
    if any(item.is_symlink() or item.is_junction() for item in (path, *path.parents)):
        raise ValueError(f"Linked paths are not allowed: {path}")
    if not path.is_file():
        raise ValueError(f"Required file is missing: {path}")


def _symbols(path: Path, *, replacement: bool) -> tuple[set[bytes], dict[str, set[bytes | int]]]:
    import pefile

    _regular_file(path)
    with pefile.PE(str(path), fast_load=True, max_symbol_exports=65536) as binary:
        if replacement and binary.FILE_HEADER.Machine != 0x8664:
            raise ValueError(f"Expected an x64 PE binary: {path}")
        if replacement and not binary.FILE_HEADER.Characteristics & 0x2000:
            raise ValueError(f"Expected a replacement DLL: {path}")
        binary.parse_data_directories(directories=[0, 1, 13] if replacement else [1, 13])
        exports = set()
        if replacement:
            table = getattr(binary, "DIRECTORY_ENTRY_EXPORT", None)
            if table is None:
                raise ValueError(f"Replacement DLL has no export table: {path}")
            exports = {symbol.name for symbol in table.symbols if symbol.name is not None}
            if len(exports) != table.struct.NumberOfNames:
                raise ValueError(f"Incomplete or duplicate export names: {path}")
        imports: dict[str, set[bytes | int]] = {}
        for entry in [
            *getattr(binary, "DIRECTORY_ENTRY_IMPORT", []),
            *getattr(binary, "DIRECTORY_ENTRY_DELAY_IMPORT", []),
        ]:
            names = imports.setdefault(entry.dll.decode("ascii").casefold(), set())
            names.update(
                symbol.name if symbol.name is not None else symbol.ordinal
                for symbol in entry.imports
            )
        qt_libraries = {
            Path(name).name.casefold() for name in REPLACEMENTS if name.startswith("bin/")
        }
        if binary.FILE_HEADER.Machine != 0x8664 and qt_libraries.intersection(imports):
            raise ValueError(f"Qt replacement consumer is not an x64 PE binary: {path}")
        return exports, imports


def inspect_replacements(package: Path, build: Path) -> dict:
    """Check all packaged consumers of the four Qt DLLs, including delay imports."""
    if not package.is_dir() or not build.is_dir():
        raise ValueError("Package and build directories must exist")
    exports = {}
    replacements = {}
    identities = {}
    replacement_imports = {}
    for source_name, destination in REPLACEMENTS.items():
        source = build / source_name
        _regular_file(package / destination)
        names, imports = _symbols(source, replacement=True)
        if source_name.startswith("plugins/"):
            if not {b"qt_plugin_instance", b"qt_plugin_query_metadata_v2"} <= names:
                raise ValueError(f"Qt plugin entry points are missing: {source_name}")
        else:
            exports[source.name.casefold()] = names
        with source.open("rb") as stream:
            identities[source_name] = {
                "bytes": source.stat().st_size,
                "sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
            }
        replacements[destination] = source
        replacement_imports[destination] = imports
    required: dict[str, set[bytes | int]] = {name: set() for name in exports}
    consumers = {name: set() for name in exports}
    files_checked = 0
    # Reject directory links before walking so a junction cannot add external consumers.
    for directory, subdirectories, filenames in package.walk(follow_symlinks=False):
        for name in subdirectories:
            path = directory / name
            if path.is_symlink() or path.is_junction():
                raise ValueError(f"Linked package directory is not allowed: {path}")
        for name in filenames:
            path = directory / name
            if path.suffix.casefold() not in {".exe", ".dll", ".pyd"}:
                continue
            relative = path.relative_to(package).as_posix()
            _regular_file(path)
            if relative in replacements:
                imports = replacement_imports[relative]
            else:
                _, imports = _symbols(path, replacement=False)
            files_checked += 1
            for library, symbols in imports.items():
                if library in required:
                    consumers[library].add(relative)
                    required[library].update(symbols)
    checks = {
        name: {
            "consumer_files": len(consumers[name]),
            "required_named_exports": sum(isinstance(symbol, bytes) for symbol in required[name]),
            "missing_exports": sorted(
                symbol.decode("ascii")
                for symbol in required[name]
                if isinstance(symbol, bytes) and symbol not in names
            ),
            "unsupported_ordinal_imports": sorted(
                symbol for symbol in required[name] if isinstance(symbol, int)
            ),
        }
        for name, names in exports.items()
    }
    return {
        "check_kind": "qt-replacement-static-import-compatibility",
        "replacement_files": identities,
        "consumer_binaries_checked": files_checked,
        "libraries": checks,
        "normal_and_delay_imports_checked": True,
        "replacement_dlls_applied": False,
        "application_executed": False,
        "runtime_compatibility_verified": False,
        "passed": all(
            not item["missing_exports"] and not item["unsupported_ordinal_imports"]
            for item in checks.values()
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    arguments = parser.parse_args()
    if arguments.report.exists():
        parser.error("Preserve the existing report; choose a new path")
    report = inspect_replacements(arguments.package, arguments.build)
    with arguments.report.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
    print(json.dumps({"passed": report["passed"], "libraries": report["libraries"]}, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

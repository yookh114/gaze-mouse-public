import hashlib
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def trial(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "check_qt_replacement",
        Path(__file__).resolve().parents[1] / "scripts/check_qt_replacement.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    build, package = tmp_path / "build", tmp_path / "app"
    images = {}
    reads = []

    class Binary:
        def __init__(self, names=(), normal=(), delay=()):
            self.FILE_HEADER = SimpleNamespace(Machine=0x8664, Characteristics=0x2000)
            self.DIRECTORY_ENTRY_EXPORT = SimpleNamespace(
                symbols=[SimpleNamespace(name=name) for name in names],
                struct=SimpleNamespace(NumberOfNames=len(names)),
            )
            self.DIRECTORY_ENTRY_IMPORT = list(normal)
            self.DIRECTORY_ENTRY_DELAY_IMPORT = list(delay)
            self.closed = False

        def parse_data_directories(self, **kwargs):
            reads.append(kwargs["directories"])

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.closed = True

    def import_entry(*symbols):
        return SimpleNamespace(
            dll=b"QT6CORE.DLL",
            imports=[
                SimpleNamespace(
                    name=symbol if isinstance(symbol, bytes) else None,
                    ordinal=symbol if isinstance(symbol, int) else None,
                )
                for symbol in symbols
            ],
        )

    for source, destination in module.REPLACEMENTS.items():
        path = build / source
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(source.encode())
        target = package / destination
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"original DLL")
        names = (
            [b"qt_plugin_instance", b"qt_plugin_query_metadata_v2"]
            if source.startswith("plugins/")
            else [b"ordinary", b"delayed"]
        )
        images[str(path)] = Binary(names)
    executable = package / "App.exe"
    executable.write_bytes(b"original EXE")
    images[str(executable)] = Binary(
        normal=[import_entry(b"ordinary")], delay=[import_entry(b"delayed")]
    )

    def read(path, **kwargs):
        assert kwargs == {"fast_load": True, "max_symbol_exports": 65536}
        return images[path]

    monkeypatch.setitem(sys.modules, "pefile", SimpleNamespace(PE=read))
    return SimpleNamespace(
        module=module,
        package=package,
        build=build,
        images=images,
        executable=executable,
        reads=reads,
        import_entry=import_entry,
    )


def test_checks_normal_and_delay_imports_without_replacing_original_files(trial):
    before = {path: path.read_bytes() for path in trial.package.rglob("*") if path.is_file()}
    report = trial.module.inspect_replacements(trial.package, trial.build)
    assert report == {
        "check_kind": "qt-replacement-static-import-compatibility",
        "replacement_files": {
            source: {
                "bytes": len(source.encode()),
                "sha256": hashlib.sha256(source.encode()).hexdigest(),
            }
            for source in trial.module.REPLACEMENTS
        },
        "consumer_binaries_checked": 8,
        "libraries": {
            name: {
                "consumer_files": 1 if name == "qt6core.dll" else 0,
                "required_named_exports": 2 if name == "qt6core.dll" else 0,
                "missing_exports": [],
                "unsupported_ordinal_imports": [],
            }
            for name in ("qt6core.dll", "qt6gui.dll", "qt6widgets.dll", "qt6network.dll")
        },
        "normal_and_delay_imports_checked": True,
        "replacement_dlls_applied": False,
        "application_executed": False,
        "runtime_compatibility_verified": False,
        "passed": True,
    }
    assert before == {path: path.read_bytes() for path in before}
    assert trial.reads == [[0, 1, 13]] * 7 + [[1, 13]]
    assert all(binary.closed for binary in trial.images.values())


@pytest.mark.parametrize("symbol", [b"missing_delayed", 27])
def test_missing_delay_import_or_unchecked_ordinal_prevents_success(trial, symbol):
    trial.images[str(trial.executable)].DIRECTORY_ENTRY_DELAY_IMPORT.append(
        trial.import_entry(symbol)
    )
    report = trial.module.inspect_replacements(trial.package, trial.build)
    assert report["passed"] is False
    check = report["libraries"]["qt6core.dll"]
    assert check["missing_exports"] == (["missing_delayed"] if isinstance(symbol, bytes) else [])
    assert check["unsupported_ordinal_imports"] == ([27] if isinstance(symbol, int) else [])


@pytest.mark.parametrize("damage", ["truncated", "x86", "executable", "plugin"])
def test_invalid_replacement_is_rejected_and_handle_closed(trial, damage):
    name = "plugins/platforms/qwindows.dll" if damage == "plugin" else "bin/Qt6Core.dll"
    binary = trial.images[str(trial.build / name)]
    if damage == "truncated":
        binary.DIRECTORY_ENTRY_EXPORT.struct.NumberOfNames = 9000
    elif damage == "x86":
        binary.FILE_HEADER.Machine = 0x14C
    elif damage == "executable":
        binary.FILE_HEADER.Characteristics = 0
    else:
        binary.DIRECTORY_ENTRY_EXPORT.symbols.pop()
        binary.DIRECTORY_ENTRY_EXPORT.struct.NumberOfNames -= 1
    with pytest.raises(ValueError):
        trial.module.inspect_replacements(trial.package, trial.build)
    assert binary.closed is True


def test_replacement_imports_are_checked_instead_of_stock_dll_imports(trial):
    trial.images[str(trial.build / "bin/Qt6Gui.dll")].DIRECTORY_ENTRY_IMPORT.append(
        trial.import_entry(b"replacement_only_missing")
    )
    report = trial.module.inspect_replacements(trial.package, trial.build)
    assert report["passed"] is False
    assert report["libraries"]["qt6core.dll"]["missing_exports"] == ["replacement_only_missing"]


def test_absent_packaged_replacement_destination_is_rejected(trial):
    (trial.package / "_internal/PySide6/Qt6Core.dll").rename(trial.package / "preserved.dll")
    with pytest.raises(ValueError, match="missing"):
        trial.module.inspect_replacements(trial.package, trial.build)


def test_x86_auxiliary_binary_is_allowed_only_when_it_does_not_import_replaced_qt(trial):
    binary = trial.images[str(trial.executable)]
    binary.FILE_HEADER.Machine = 0x14C
    with pytest.raises(ValueError, match="consumer is not an x64"):
        trial.module.inspect_replacements(trial.package, trial.build)
    binary.DIRECTORY_ENTRY_IMPORT.clear()
    binary.DIRECTORY_ENTRY_DELAY_IMPORT.clear()
    assert trial.module.inspect_replacements(trial.package, trial.build)["passed"] is True


def test_linked_package_directory_is_rejected_without_traversal(trial, monkeypatch):
    linked = trial.package / "linked-runtime"
    linked.mkdir()
    original = Path.is_junction
    monkeypatch.setattr(Path, "is_junction", lambda path: path == linked or original(path))
    with pytest.raises(ValueError, match="Linked package directory"):
        trial.module.inspect_replacements(trial.package, trial.build)


def test_cli_preserves_existing_report_before_inspecting_binaries(trial, monkeypatch):
    report = trial.package / "previous-report.json"
    report.write_bytes(b"preserved report")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "check_qt_replacement.py",
            "--package",
            str(trial.package),
            "--build",
            str(trial.build),
            "--report",
            str(report),
        ],
    )
    with pytest.raises(SystemExit) as error:
        trial.module.main()
    assert error.value.code == 2
    assert report.read_bytes() == b"preserved report"
    assert trial.reads == []

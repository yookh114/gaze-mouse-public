import importlib.util
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


def test_build_search_path_excludes_parent_tools(monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "build_script", Path(__file__).resolve().parents[1] / "scripts/build.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setenv("PATH", "unrelated/poppler/bin")
    result = module.build_path(Path("Windows"), Path("venv/python.exe"), Path("Python"))
    assert result.split(os.pathsep) == [
        str(Path("venv")),
        "Python",
        str(Path("Windows/System32")),
        "Windows",
    ]


@pytest.mark.parametrize("native_candidate", [False, True])
def test_fresh_build_includes_backend_used_by_offline_jev_self_test(
    monkeypatch, tmp_path, native_candidate
):
    spec = importlib.util.spec_from_file_location(
        "build_script", Path(__file__).resolve().parents[1] / "scripts/build.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "__file__", str(tmp_path / "scripts/build.py"))
    (tmp_path / "models").mkdir()
    (tmp_path / "models/face_landmarker.task").write_bytes(b"synthetic model placeholder")
    (tmp_path / "docs").mkdir()
    guide = "Synthetic offline user guide"
    license_notice = "Synthetic project copyright and license notice"
    (tmp_path / "docs/USER-GUIDE.md").write_text(guide, encoding="utf-8")
    (tmp_path / "LICENSE").write_text(license_notice, encoding="utf-8")
    package = tmp_path / ("dist/native/GazeMouse" if native_candidate else "dist/GazeMouse")
    if not native_candidate:
        package.mkdir(parents=True)
    calls = []
    monkeypatch.setitem(sys.modules, "PyInstaller.__main__", SimpleNamespace(run=calls.append))
    monkeypatch.setitem(
        sys.modules, "check_version", SimpleNamespace(check_version=lambda *_: None)
    )
    monkeypatch.setitem(
        sys.modules,
        "collect_notices",
        SimpleNamespace(
            runtime_distributions=lambda: [],
            collect=lambda *_: None,
        ),
    )
    candidate_calls = []
    monkeypatch.setitem(
        sys.modules,
        "native_runtime",
        SimpleNamespace(
            inspect_candidate=lambda *args: candidate_calls.append(("inspect", *args)),
            stage_candidate=lambda *args: candidate_calls.append(("stage", *args)),
        ),
    )
    caller = tmp_path / "caller"
    caller.mkdir()
    monkeypatch.chdir(caller)
    monkeypatch.setenv("SystemRoot", str(tmp_path / "Windows"))
    monkeypatch.setenv("PATH", "synthetic-parent-path")
    monkeypatch.setenv("PYINSTALLER_CONFIG_DIR", "synthetic-parent-cache")
    if native_candidate:
        module.main(
            package_directory=package,
            native_library=Path("candidate.dll"),
            opencv_library=Path("opencv_world4120.dll"),
        )
        assert candidate_calls == [
            ("inspect", caller / "candidate.dll", caller / "opencv_world4120.dll"),
            ("stage", package, caller / "candidate.dll", caller / "opencv_world4120.dll"),
        ]
    else:
        module.main()
        assert candidate_calls == []
    assert len(calls) == 2
    imports = [calls[0][i + 1] for i, arg in enumerate(calls[0][:-1]) if arg == "--hidden-import"]
    assert "anyio._backends._asyncio" in imports

    def options(arguments, flag):
        return {arguments[i + 1] for i, arg in enumerate(arguments[:-1]) if arg == flag}

    assert options(calls[0], "--collect-all") == {"uiautomation"}
    assert {"cv2", "mediapipe", "matplotlib", "PIL"} <= options(calls[0], "--exclude-module")
    assert options(calls[1], "--collect-all") == {"mediapipe"}
    worker_excludes = options(calls[1], "--exclude-module")
    assert {"PySide6", "shiboken6", "sounddevice"} <= worker_excludes
    assert not {"cv2", "mediapipe", "matplotlib", "PIL"} & worker_excludes
    hook_index = calls[0].index("--additional-hooks-dir")
    assert calls[0][hook_index + 1] == str(tmp_path / "scripts/hooks")
    assert (package / "USER-GUIDE.md").read_text(encoding="utf-8") == guide
    assert (package / "LICENSE").read_text(encoding="utf-8") == license_notice


@pytest.mark.parametrize(
    "arguments",
    [
        {"native_library": Path("candidate.dll")},
        {"opencv_library": Path("opencv_world4120.dll")},
        {"native_library": Path("candidate.dll"), "opencv_library": Path("opencv_world4120.dll")},
    ],
)
def test_native_candidate_cannot_use_default_overwrite_build(arguments):
    spec = importlib.util.spec_from_file_location(
        "build_script", Path(__file__).resolve().parents[1] / "scripts/build.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with pytest.raises(ValueError):
        module.main(**arguments)


def load_build_script():
    spec = importlib.util.spec_from_file_location(
        "build_script", Path(__file__).resolve().parents[1] / "scripts/build.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_worker_drops_only_the_unused_ffmpeg_capture_plugin(tmp_path):
    module = load_build_script()
    cv2 = tmp_path / "_internal/cv2"
    cv2.mkdir(parents=True)
    for name in ("opencv_videoio_ffmpeg4140_64.dll", "cv2.pyd", "config.py"):
        (cv2 / name).write_bytes(b"synthetic")
    assert module.remove_unused_worker_binaries(tmp_path) == [
        "_internal/cv2/opencv_videoio_ffmpeg4140_64.dll"
    ]
    assert sorted(path.name for path in cv2.iterdir()) == ["config.py", "cv2.pyd"]
    assert module.remove_unused_worker_binaries(tmp_path) == []


@pytest.mark.parametrize(
    "bundled", [None, "cv2/cv2.pyd", "mediapipe/__init__.py", "other/libmediapipe.dll"]
)
def test_gui_bundle_must_not_carry_camera_runtime(tmp_path, bundled):
    module = load_build_script()
    (tmp_path / "_internal/numpy").mkdir(parents=True)
    if bundled is None:
        module.check_gui_excludes_camera_runtime(tmp_path)
        return
    path = tmp_path / "_internal" / bundled
    path.parent.mkdir(parents=True)
    path.write_bytes(b"synthetic")
    with pytest.raises(ValueError, match="camera runtime"):
        module.check_gui_excludes_camera_runtime(tmp_path)


def test_qt_gui_hook_retains_used_formats_without_unused_plugins(monkeypatch):
    qt_dependencies = (
        ["PySide6.QtCore"],
        [
            ("plugins/platforms/qwindows.dll", "PySide6/plugins/platforms"),
            ("plugins/platforms/qoffscreen.dll", "PySide6/plugins/platforms"),
            ("plugins/imageformats/qjpeg.dll", "PySide6/plugins/imageformats"),
            ("plugins/imageformats/qsvg.dll", "PySide6/plugins/imageformats"),
            ("plugins/imageformats/qico.dll", "PySide6/plugins/imageformats"),
            ("plugins/imageformats/qtiff.dll", "PySide6/plugins/imageformats"),
            ("plugins/imageformats/qwebp.dll", "PySide6/plugins/imageformats"),
            ("plugins/imageformats/qgif.dll", "PySide6/plugins/imageformats"),
            ("plugins/imageformats/qpdf.dll", "PySide6/plugins/imageformats"),
            (
                "plugins/platforminputcontexts/QtVirtualKeyboardPlugin.dll",
                "PySide6/plugins/platforminputcontexts",
            ),
        ],
        [("translations/qtbase_ko.qm", "PySide6/translations")],
    )
    requested_hooks = []

    def standard_dependencies(hook_file):
        requested_hooks.append(Path(hook_file).name)
        return qt_dependencies

    monkeypatch.setitem(
        sys.modules,
        "PyInstaller.utils.hooks.qt",
        SimpleNamespace(add_qt6_dependencies=standard_dependencies),
    )
    spec = importlib.util.spec_from_file_location(
        "qt_gui_hook",
        Path(__file__).resolve().parents[1] / "scripts/hooks/hook-PySide6.QtGui.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert requested_hooks == ["hook-PySide6.QtGui.py"]
    assert (module.hiddenimports, module.binaries, module.datas) == (
        qt_dependencies[0],
        qt_dependencies[1][:5],
        qt_dependencies[2],
    )


def test_qt_core_hook_keeps_only_korean_and_english_translations(monkeypatch):
    kept = [
        ("translations/qt_ko.qm", "PySide6/translations"),
        ("translations/qtbase_ko.qm", "PySide6/translations"),
        ("translations/qt_en.qm", "PySide6/translations"),
    ]
    other = [("plugins/tls/qschannelbackend.dll", "PySide6/plugins/tls")]
    dropped = [
        ("translations/qt_ja.qm", "PySide6/translations"),
        ("translations/qtbase_de.qm", "PySide6/translations"),
        ("translations/qt_help_ko.qm", "PySide6/translations"),
        ("translations/qt_pt_BR.qm", "PySide6/translations"),
    ]
    monkeypatch.setitem(
        sys.modules,
        "PyInstaller.utils.hooks.qt",
        SimpleNamespace(
            add_qt6_dependencies=lambda hook_file: (["PySide6.QtCore"], [], kept + dropped + other)
        ),
    )
    spec = importlib.util.spec_from_file_location(
        "qt_core_hook",
        Path(__file__).resolve().parents[1] / "scripts/hooks/hook-PySide6.QtCore.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert (module.hiddenimports, module.binaries, module.datas) == (
        ["PySide6.QtCore"],
        [],
        kept + other,
    )


@pytest.mark.parametrize("available", [False, True])
def test_qt_binding_hook_preserves_upstream_checks_and_only_excludes_software_opengl(
    monkeypatch, tmp_path, available
):
    import PyInstaller

    upstream_hook = tmp_path / "PyInstaller/hooks/hook-PySide6.py"
    calls = []
    binaries = [
        ("Qt/opengl32sw.dll", "PySide6"),
        ("Qt/OPENGL32SW.DLL", "PySide6"),
        ("Qt/other_opengl32sw.dll", "PySide6"),
        ("Qt/libEGL.dll", "PySide6"),
        ("Qt/icudt73.dll", "PySide6"),
    ]
    expected = (
        {
            "hiddenimports": ["shiboken6", "inspect", "PySide6.support.deprecated"],
            "binaries": binaries,
            "datas": [("Qt/data.dat", "PySide6")],
        }
        if available
        else {}
    )

    def run_upstream(path):
        assert path == upstream_hook
        calls.append("upstream_hook_with_its_binding_guards")
        return expected

    monkeypatch.setattr(PyInstaller, "__file__", str(tmp_path / "PyInstaller/__init__.py"))
    monkeypatch.setattr("runpy.run_path", run_upstream)
    spec = importlib.util.spec_from_file_location(
        "qt_binding_hook",
        Path(__file__).resolve().parents[1] / "scripts/hooks/hook-PySide6.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert calls == ["upstream_hook_with_its_binding_guards"]
    if not available:
        assert all(not hasattr(module, name) for name in ("hiddenimports", "binaries", "datas"))
        return
    assert (module.hiddenimports, module.binaries, module.datas) == (
        expected["hiddenimports"],
        binaries[2:],
        expected["datas"],
    )
    assert expected["binaries"] == binaries

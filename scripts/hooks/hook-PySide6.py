"""Reuse PyInstaller's binding checks and dependencies, without unused software OpenGL."""

import runpy
from pathlib import Path

import PyInstaller

upstream = runpy.run_path(Path(PyInstaller.__file__).parent / "hooks/hook-PySide6.py")
for name in ("hiddenimports", "binaries", "datas"):
    if name in upstream:
        globals()[name] = upstream[name]
if "binaries" in upstream:
    # QWidget raster painting never requests an OpenGL context. Reconsider this
    # exclusion if Qt Quick, QOpenGLWidget or QOpenGLWindow is introduced.
    binaries = [
        (source, destination)
        for source, destination in upstream["binaries"]
        if Path(source).name.casefold() != "opengl32sw.dll"
    ]

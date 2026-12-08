"""Keep used GUI dependencies without virtual keyboard or PDF image decoding."""

from pathlib import Path

from PyInstaller.utils.hooks.qt import add_qt6_dependencies

hiddenimports, binaries, datas = add_qt6_dependencies(__file__)
# This QWidget-only app has no virtual keyboard. Exclude its GPL-only plugin
# before binary dependency analysis can pull Qt6VirtualKeyboard into the bundle.
# PDF image decoding is also unused. The preview decodes JPEG and icons are drawn
# from SVG; keep JPEG/SVG/ICO and drop image formats the app never reads.
_UNUSED_PLUGINS = {
    "qtvirtualkeyboardplugin",
    "qpdf",
    "qgif",
    "qicns",
    "qtga",
    "qtiff",
    "qwbmp",
    "qwebp",
}
binaries = [
    (source, destination)
    for source, destination in binaries
    if Path(source).stem.casefold() not in _UNUSED_PLUGINS
]

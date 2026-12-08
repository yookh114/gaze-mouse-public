"""Keep QtCore dependencies, with Qt translations limited to Korean and English."""

import re
from pathlib import Path

from PyInstaller.utils.hooks.qt import add_qt6_dependencies

hiddenimports, binaries, datas = add_qt6_dependencies(__file__)
# The app's own strings are Korean and it installs no QTranslator; keep only the
# ko/en catalogs of Qt's own dialogs instead of every shipped locale and Qt Help.
_KEPT_TRANSLATION = re.compile(r"qt(?:base)?_(?:ko|en)", re.IGNORECASE)
datas = [
    (source, destination)
    for source, destination in datas
    if Path(source).suffix.casefold() != ".qm" or _KEPT_TRANSLATION.fullmatch(Path(source).stem)
]

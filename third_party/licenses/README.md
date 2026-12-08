# Upstream license text supplements

The initial files are verbatim license texts fetched over certificate-verified HTTPS on 2026-10-04.
Their byte hashes match the sources listed in `manifest.json`. They supplement missing license
texts in the installed PySide 6.11.2 and FlatBuffers 25.12.19 wheels without changing the
project's MIT license. Qt6Core.dll's local product version was also 6.11.2.0.

`scripts/collect_notices.py` uses them offline only for the exact named versions and verifies
SHA256 before generating the inventory. A version upgrade needs a reviewed manifest/asset
update; unrelated versions remain marked missing. Missing, changed, empty, linked or unsafe
matching assets must not produce a notice inventory. Builds never download these files.

The PySide LGPLv3 text is accompanied by its incorporated GPLv3 text. This does not relicense
Gaze Mouse under GPL or replace the need to review each bundled Qt/native component.
The manifest's source archive links are references, not proof that corresponding sources,
build instructions or library replacement obligations have been provided or verified.
The binary remains a development preview; public redistribution is not approved by this inventory.

## Qt source attribution supplement (2026-10-17)

The 19 files under `qt-6.11.2` were copied byte-for-byte from four official source archives,
after checking their exact sizes and upstream SHA256 pins. The manifest records each archive
hash and original member path. File extensions were normalized to .txt only; JSON attribution
records and the libshiboken Python-adapted header are retained as raw notice data, not executable
application code. No source tree or build script was executed.

This curated set adds double-conversion, libpng, PCRE2/SLJIT, zlib, XSVG, libtiff, libwebp and
the two Python-adapted Shiboken notices. Essentials, Addons and Shiboken receive their own
version-matched assets; other versions never inherit these pins. This is not an exhaustive
Qt native attribution list, proof of exact wheel build options, a complete corresponding-source
kit or a library replacement test. Missing indirect components and final review remain open.

The reviewed source archives are separate local artifacts in
`dist/qt-source-review-6.11.2-20261017`, not installed dependencies and not part of earlier ZIPs.

## JPEG plugin supplement (2026-10-27)

Four additional Qt 6.11.2 source files now supply the LibJPEG-turbo attribution,
LICENSE, IJG license and copyright text identified by Qt's own `qt_attribution.json`.
They are copied verbatim from the pinned qtbase archive, including the original
bytes of JSON attribution renamed to .txt. The manifest records exact member paths
and hashes; the existing collector applies them only to PySide6 Essentials 6.11.2.

The current experimental qjpeg.dll reports Qt 6.11.2 and imports no separate JPEG
DLL. The source identifies LibJPEG-turbo as used by that plugin. This is a conservative
notice supplement, not proof of every build option or the full binary dependency tree.
Previously built and installed candidates do not acquire these files automatically.
Earlier previews and their notice inventories remain unchanged.

Original upstream references:

The source-built MediaPipe DLL has a separate, binary-pinned
[native notice inventory](../native-runtime/manifest.json). Python wheel metadata is not
used to infer the native libraries' revisions. See [its scope](../../docs/NATIVE-NOTICES.md).

- [PySide 6.11.2 LGPLv3](https://github.com/pyside/pyside-setup/blob/v6.11.2/LICENSES/LGPL-3.0-only.txt)
- [PySide 6.11.2 GPLv3](https://github.com/pyside/pyside-setup/blob/v6.11.2/LICENSES/GPL-3.0-only.txt)
- [FlatBuffers 25.12.19 Apache 2.0](https://github.com/google/flatbuffers/blob/v25.12.19/LICENSE)

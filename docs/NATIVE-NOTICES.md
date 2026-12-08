# Source-built native runtime notices

The build-14 MediaPipe 0.10.35 candidate has SHA256
31c283f440d26ca5873b0b4c99962d646352e9633cd5983e738ceff8b48aa926.
Its offline supplement is [third_party/native-runtime](../third_party/native-runtime/manifest.json).
It contains 42 notice/provenance files covering 20 source components, plus the Eigen source
archive and access guide added on 2026-10-19 (44 files plus the manifest). The saved link
response names 15 external repositories; OpenCV's notices remain in its separate SDK supplement.
Header dependencies are included conservatively, not claimed to be a complete binary SBOM.

License texts were copied verbatim from the actual cached build sources. Bazel runfiles'
original copyright/licensing headers are preserved in copies of its source/header files,
alongside the canonical Apache 2.0 text already held in the FlatBuffers supplement.
Only one local SDK path in the non-license MediaPipe WORKSPACE evidence was replaced with
LOCAL_OPENCV_SDK; the manifest identifies that transformation and both byte hashes.
The source-built FlatBuffers revision is distinct from the Python wheel's version.

New source-native packages verify the DLL identity and every notice checksum before replacing
any DLL in the newly owned package. They include the supplement under
native-notices/MediaPipe-source-0.10.35. A missing, changed, linked, duplicate or mismatched
inventory is rejected. A different DLL build requires a reviewed inventory update.
No network download or DLL execution is performed by the notice collector.

This closes the source-native notice packaging gap, not the entire redistribution review.
Qt/PySide source access and replacement conditions, actual publication/source access, indirect
components and other bundled runtimes still require final review against the actual release.
native_dependency_license_audit_complete remains false. Existing candidate packages are
preserved and do not acquire these new notices retroactively. Public release is not authorized.

## Qt package inspection, 2026-10-16

The candidate's Qt6Core.dll file/product version and PySide/Shiboken notice metadata are
6.11.2. The 02 candidate excludes the unused PDF image plugin at collection time; the two
removed files are Qt6Pdf.dll and qpdf.dll. It retains Qt Core/Gui/Network/Svg/Widgets and the
used platform/image plugins. All bundled project code, four pinned native DLLs and 43
source-native notice/manifest files match the saved checks. These checks do not prove
complete corresponding-source provision or library replacement compliance.

Qt's own guidance lists corresponding-source access, replacement/relinking and prominent
license notices among LGPL obligations: https://www.qt.io/development/open-source-lgpl-obligations.
Qt for Python's additional third-party notices are described at
https://doc.qt.io/qtforpython-6/licenses.html. This is an engineering checklist, not a legal
determination that this release meets every condition. The actual publication/source-access
and replacement arrangements still require final review; audit flags stay false.

Official 6.11.2 archive locations were inspected, not downloaded or packaged in this step:
https://download.qt.io/archive/qt/6.11/6.11.2/submodules/.
The official mirror metadata records qtbase-everywhere-src-6.11.2.tar.xz as 50582668 bytes,
SHA256 5b2e00eccaf5a4d8c14134ffa0ea8dfd0a35ae1ffc7f8d87fa4305a1ed23cf22;
qtsvg-everywhere-src-6.11.2.tar.xz as 2341860 bytes,
SHA256 d594337feca84c26fb67fe87b85e6a5c12fda404b611d905f9d138210c311876;
qtimageformats-everywhere-src-6.11.2.tar.xz as 2050424 bytes,
SHA256 cecd8900f34b6550076309bc94f62f828008b633a4239e0a08c86788f41001f8.
These are upstream source locators, not a verified complete source kit for the Qt/PySide
wheel or the application. PySide/Shiboken source and bundled indirect components remain in
the release review; no contractual written source offer or commercial license was selected.

## Portable notice review, 2026-10-17

The portable review uses the unchanged 02 executables in a new staging directory. The
installed-runtime collector produced a fresh reference for 38 distribution metadata entries
and Python, without downloading anything. The comparison covers exact notice paths and
bytes, the source-native manifest, SDK notice checksums and both packaged DLL copies.
See [the candidate-specific dependency review](DEPENDENCY-REVIEW.md) for the scope and gaps.
This is not a complete native dependency inventory or a completed redistribution audit.

Qt's official PySide/Shiboken 6.11.2 archive index and mirror metadata were checked on
2026-10-17. pyside-setup-everywhere-src-6.11.2.tar.xz is listed as 18053248 bytes,
SHA256 cba47efbaad1bedd529725cbc14e21f156c7a19366f07b3edfbb076ffd7afdf8:
https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.11.2-src/pyside-setup-everywhere-src-6.11.2.tar.xz.mirrorlist.
The archive was not downloaded or included, and is not claimed to be a verified complete
corresponding-source kit. The native audit and public-release flags remain false.

## Curated Qt source notices, follow-up on 2026-10-17

The four upstream 6.11.2 archives were subsequently downloaded as data into the separate
dist/qt-source-review-6.11.2-20261017 review bundle. Exact sizes and SHA256 values match
the official metadata; SOURCES.json and SHA256SUMS preserve their source locations/pins.
No source tree, configuration script or build script was executed.

Nineteen curated raw files add double-conversion, libpng, PCRE2/SLJIT, zlib, XSVG,
libtiff, libwebp and the Python-adapted Shiboken notices. Source attribution JSON and
the relevant Python header were renamed to .txt without changing any bytes. The existing
collector includes them only for matching Essentials/Addons/Shiboken 6.11.2 versions and
checks each asset checksum. Archive member paths are retained in the supplement manifest.
This is a selected attribution supplement, not an assertion that the complete binary's
indirect components or build configuration have been identified.

The new portable 02 has 90 Python/wheel notice files and an unchanged runtime. Prior 01
and native candidates are preserved. Source/asset/package comparisons and 78 focused tests
passed; the extracted package's five camera-free checks passed as a standard Windows user.
Complete corresponding sources, a replacement procedure, unreviewed indirect components
and the overall redistribution audit remain open. No public release was made.

## Qt font and Markdown notices, 2026-10-28 follow-up

The Qtbase source-build configuration enables bundled FreeType, HarfBuzz and MD4C.
The original Qt6Gui DLL also exports FreeType font-engine symbols; that indicator
does not independently identify every bundled version or build option.
Nine verbatim source files now supplement the matching PySide6 Essentials 6.11.2
notice set: the FreeType attribution, combined license and zlib/BDF/PCF notices,
HarfBuzz attribution/license, and MD4C attribution/license. Archive member paths
and SHA256 pins are retained in `third_party/licenses/manifest.json`.

The package notice inventory also credits the FreeType project when its matching
notice is included. A different wheel version receives neither these assets nor
that version-specific credit. Focused notice tests and an actual 38-distribution
collection verified the source bytes and provenance copy. This changes future
packaging inputs; existing installed and frozen packages are unchanged.
The complete native dependency review remains open.

## Eigen source access supplement, 2026-10-19

The source archive pinned by the cached TensorFlow/XLA Eigen repository rule was already
available locally. Its SHA256 is
`1a432ccbd597ea7b9faa1557b1752328d6adc1a3db8969f6fe793ff704be3bf0`, revision
`4c38131a16803130b66266a912029504f2cf23cd`, 2,891,457 bytes. The archive retains all 1,890
regular files. All 755 files in the cache's `Eigen` and `unsupported` trees match it exactly.
No archive extraction, source/build execution or network download was performed.

The unchanged archive and [source-access guide](../third_party/native-runtime/eigen_archive/SOURCE-ACCESS.md)
are now part of the existing binary-pinned supplement manifest. The same native staging path
copies them verbatim and verifies checksums before replacing any candidate DLL. A changed
archive fails before replacement; staging does not extract or run sources. Related native,
notice, build and portable tests: 101 passed in 3.71s. The offline preparation comparison is
`work/eigen-source-20261019/verification.json`.

This prepares the source-access materials referenced by [MPL 2.0 section 3.2](https://www.mozilla.org/en-US/MPL/2.0/),
not a legal finding or a completed public source provision. Existing EXEs, DLLs, ZIPs and
installers were not changed and do not contain this supplement retroactively. A new package
and its actual public source access still need final verification, as do Qt/PySide, other
native components and the full product's privacy/real-use acceptance. Audit flags remain false.

## Raster-only candidate follow-up, 2026-10-19

The new `native-candidate-20261019-01` build now includes the above source archive and
access guide, and its portable ZIP/extraction match all 1,257 package files. Both copies
passed five camera-free execution checks. The bundled project modules/entries (31 main,
16 worker), four native DLLs and 45 source supplement files match the source/assets.
The previous source-preparation paragraph describes its earlier state, not this new build.

The QWidget-only application does not request an OpenGL context. Its new PySide6 hook
reuses the installed PyInstaller hook and excludes only the unused 20,639,544-byte
`opengl32sw.dll`; other extra libraries/imports/binding checks and raster image/platform
plugins remain. This removes that software renderer from this candidate, not from older
preserved packages. Future OpenGL/Qt Quick usage must reconsider the exclusion.
[Qt's dynamic OpenGL behavior](https://doc.qt.io/qt-6/windows-graphics.html).

The related 103 build/native/notice/portable tests and the actual package checks do not
prove complete source availability or modified-Qt library replacement, all indirect native
terms, camera inference/privacy, input accuracy or release acceptance. No new installer or
public release was made. See [release evidence](RELEASE.md) and
`work/qt-raster-20261019/verification.json`. All full audit/acceptance flags remain false.

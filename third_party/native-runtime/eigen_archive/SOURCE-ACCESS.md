# Eigen source access

The adjacent `eigen-4c38131a16803130b66266a912029504f2cf23cd.tar.gz` is the unchanged
upstream source archive used by the source-built MediaPipe 0.10.35 candidate identified
in the parent `manifest.json`. Its SHA256 is
`1a432ccbd597ea7b9faa1557b1752328d6adc1a3db8969f6fe793ff704be3bf0` (2,891,457 bytes).

The archive was copied from the existing content-addressed build cache, not downloaded
again. Its checksum matches the Eigen repository rule used by that build. All 755 files
in the cached `Eigen` and `unsupported` source trees match the archive byte-for-byte.
The archive contains 1,890 regular source and supporting files, including its notices.
This comparison covers Eigen sources, not every dependency or the full binary build.

To read or modify the source, copy the archive into an empty working directory and run:

```powershell
tar -xzf eigen-4c38131a16803130b66266a912029504f2cf23cd.tar.gz
```

Sources are under `eigen-4c38131a16803130b66266a912029504f2cf23cd/Eigen` and
`eigen-4c38131a16803130b66266a912029504f2cf23cd/unsupported`. The archive retains
`LICENSE`, `COPYING.MPL2`, `COPYING.README` and the other per-component notices. Eigen's
terms apply to these sources; Gaze Mouse's MIT license does not replace those terms.

- [Upstream revision](https://gitlab.com/libeigen/eigen/-/tree/4c38131a16803130b66266a912029504f2cf23cd)
- [Upstream archive](https://gitlab.com/libeigen/eigen/-/archive/4c38131a16803130b66266a912029504f2cf23cd/eigen-4c38131a16803130b66266a912029504f2cf23cd.tar.gz)
- [Mozilla Public License 2.0, including source-access provisions](https://www.mozilla.org/en-US/MPL/2.0/)

New native packages copy this archive unchanged alongside this guide and verify its
checksum before staging. No source/build scripts are executed by packaging. Older
packages do not contain this supplement retroactively. Actual public source access,
Qt/PySide source and replacement arrangements, the full native dependency review and
product release acceptance remain separate, unfinished requirements.

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest


@pytest.fixture
def collector():
    spec = importlib.util.spec_from_file_location(
        "collect_notices", Path(__file__).resolve().parents[1] / "scripts/collect_notices.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeDistribution:
    def __init__(self, root, name, requirements=()):
        self.root = root
        self.metadata = {"Name": name, "License": "Apache-2.0"}
        self.version = "1.0"
        self.requires = requirements
        self.files = [Path(f"{name}-1.0.dist-info/licenses/LICENSE.txt")]

    def locate_file(self, item):
        return self.root / item


def test_runtime_inventory_excludes_dev_extras(monkeypatch, tmp_path, collector):
    packages = {
        "gaze-mouse": FakeDistribution(
            tmp_path, "gaze-mouse", ["runtime>=1", 'dev-only; extra == "dev"']
        ),
        "runtime": FakeDistribution(tmp_path, "runtime"),
        "pyinstaller": FakeDistribution(tmp_path, "pyinstaller"),
    }
    monkeypatch.setattr(collector.metadata, "distribution", packages.__getitem__)
    assert [item.metadata["Name"] for item in collector.runtime_distributions()] == [
        "pyinstaller",
        "runtime",
    ]


def test_notices_copy_and_report_missing_license(tmp_path, collector):
    package = tmp_path / "package"
    package.mkdir()
    present = FakeDistribution(tmp_path, "present")
    source = present.locate_file(present.files[0])
    source.parent.mkdir(parents=True)
    source.write_text("license text", encoding="utf-8")
    absent = FakeDistribution(tmp_path, "absent")
    lines = collector.collect(package, [absent, present])
    target = package / "THIRD_PARTY_LICENSES/present-1.0/licenses/LICENSE.txt"
    assert target.read_text(encoding="utf-8") == "license text"
    assert "MISSING - review required" in "\n".join(lines)
    assert "present-1.0/licenses/LICENSE.txt" in (package / "THIRD-PARTY-NOTICES.md").read_text(
        encoding="utf-8"
    )
    with pytest.raises(FileExistsError):
        collector.collect(package, [present])


def test_qt_commercial_reference_is_not_copied(tmp_path, collector):
    distribution = FakeDistribution(tmp_path, "pyside6")
    distribution.files = [Path("pyside6-1.0.dist-info/licenses/LicenseRef-Qt-Commercial.txt")]
    source = distribution.locate_file(distribution.files[0])
    source.parent.mkdir(parents=True)
    source.write_text("commercial", encoding="utf-8")
    assert collector.wheel_notice_files(distribution) == []


def test_notice_path_cannot_escape_package(tmp_path, collector):
    distribution = FakeDistribution(tmp_path, "unsafe")
    distribution.files = [Path("unsafe-1.0.dist-info/../../LICENSE.txt")]
    assert collector.wheel_notice_files(distribution) == []


def test_python_runtime_license_is_copied(tmp_path, monkeypatch, collector):
    installation = tmp_path / "python"
    installation.mkdir()
    (installation / "LICENSE.txt").write_text("Python license", encoding="utf-8")
    monkeypatch.setattr(collector.sys, "base_prefix", str(installation))
    package = tmp_path / "package"
    package.mkdir()
    collector.collect(package, [])
    assert (package / "THIRD_PARTY_LICENSES/Python-LICENSE.txt").read_text(
        encoding="utf-8"
    ) == "Python license"


def test_prefixed_and_bundled_notices_are_preserved(tmp_path, collector):
    distribution = FakeDistribution(tmp_path, "native")
    texts = {
        "native-1.0.dist-info/licenses/native/dragon4_LICENSE.txt": "Dragon4 copyright",
        "native/fonts/LICENSE_DEJAVU": "Font copyright",
        "native/LICENSE-3RD-PARTY.txt": "Native component copyrights",
    }
    distribution.files = [Path(item) for item in texts]
    for item, text in texts.items():
        source = distribution.locate_file(item)
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(text, encoding="utf-8")
    package = tmp_path / "package"
    package.mkdir()
    collector.collect(package, [distribution])
    expected = {
        "licenses/native/dragon4_LICENSE.txt": "Dragon4 copyright",
        "bundled/native/fonts/LICENSE_DEJAVU": "Font copyright",
        "bundled/native/LICENSE-3RD-PARTY.txt": "Native component copyrights",
    }
    notice_root = package / "THIRD_PARTY_LICENSES/native-1.0"
    assert {
        path.relative_to(notice_root).as_posix(): path.read_text(encoding="utf-8")
        for path in notice_root.rglob("*")
        if path.is_file()
    } == expected
    inventory = (package / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
    assert all(f"THIRD_PARTY_LICENSES/native-1.0/{path}" in inventory for path in expected)


@pytest.mark.parametrize(
    "recorded",
    [
        "native-1.0.dist-info/../../LICENSE.txt",
        "../native/LICENSE.txt",
        "/LICENSE.txt",
        "C:LICENSE.txt",
        "native/license_helpers.py",
        "native/haarcascade_license_plate.xml",
    ],
)
def test_non_notices_and_unsafe_paths_are_excluded(tmp_path, collector, recorded):
    distribution = FakeDistribution(tmp_path, "native")
    distribution.files = [Path(recorded)]

    def unexpected_read(_):
        pytest.fail("Rejected entries must not resolve installed or external files")

    distribution.locate_file = unexpected_read
    assert collector.wheel_notice_files(distribution) == []


@pytest.fixture
def supplement(tmp_path, monkeypatch, collector):
    root = tmp_path / "supplements"
    asset = root / "runtime-1.0/LICENSE.txt"
    asset.parent.mkdir(parents=True)
    text = b"Synthetic upstream copyright and license\n"
    asset.write_bytes(text)
    manifest = {
        "schema_version": 1,
        "supplements": [
            {
                "packages": ["runtime"],
                "version": "1.0",
                "files": [
                    {
                        "path": "runtime-1.0/LICENSE.txt",
                        "sha256": hashlib.sha256(text).hexdigest(),
                        "source": "https://example.test/upstream/v1.0/LICENSE",
                    }
                ],
            }
        ],
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(collector, "SUPPLEMENT_DIRECTORY", root)
    return root, asset, manifest, text


def test_missing_wheel_license_is_supplemented_with_exact_bytes_and_provenance(
    tmp_path, collector, supplement
):
    root, _, manifest, text = supplement
    package = tmp_path / "package"
    package.mkdir()
    distribution = FakeDistribution(tmp_path, "runtime")
    lines = collector.collect(package, [distribution])
    notices = package / "THIRD_PARTY_LICENSES"
    assert (notices / "runtime-1.0/upstream/LICENSE.txt").read_bytes() == text
    assert (notices / "UPSTREAM-SOURCES.json").read_bytes() == (root / "manifest.json").read_bytes()
    assert "MISSING - review required" not in "\n".join(lines)
    assert manifest["supplements"][0]["files"][0]["source"] in "\n".join(lines)
    assert "do not prove full redistribution compliance" in "\n".join(lines)


def test_supplement_is_never_reused_for_an_unreviewed_version(tmp_path, collector, supplement):
    _, asset, _, _ = supplement
    asset.write_bytes(b"would fail checksum if read")
    distribution = FakeDistribution(tmp_path, "runtime")
    distribution.version = "2.0"
    package = tmp_path / "package"
    package.mkdir()
    lines = collector.collect(package, [distribution])
    assert collector.upstream_notice_files(distribution) == []
    assert "MISSING - review required" in "\n".join(lines)
    assert not (package / "THIRD_PARTY_LICENSES/UPSTREAM-SOURCES.json").exists()


@pytest.mark.parametrize("problem", ["changed", "empty", "missing", "linked", "schema"])
def test_bad_pinned_asset_produces_no_partial_inventory(
    tmp_path, monkeypatch, collector, supplement, problem
):
    root, asset, manifest, _ = supplement
    if problem == "changed":
        asset.write_bytes(b"altered terms")
    elif problem == "empty":
        asset.write_bytes(b"")
    elif problem == "missing":
        asset.unlink()
    elif problem == "linked":
        original = Path.is_symlink
        monkeypatch.setattr(Path, "is_symlink", lambda path: path == asset or original(path))
    else:
        manifest["schema_version"] = 2
        (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    package = tmp_path / "package"
    package.mkdir()
    with pytest.raises((ValueError, FileNotFoundError)):
        collector.collect(package, [FakeDistribution(tmp_path, "runtime")])
    assert list(package.iterdir()) == []


@pytest.mark.parametrize("unsafe", ["../LICENSE.txt", "/LICENSE.txt", "C:LICENSE.txt"])
def test_supplement_path_cannot_read_outside_asset_directory(
    tmp_path, collector, supplement, unsafe
):
    root, _, manifest, _ = supplement
    manifest["supplements"][0]["files"][0]["path"] = unsafe
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="Unsafe upstream license path"):
        collector.upstream_notice_files(FakeDistribution(tmp_path, "runtime"))


@pytest.mark.parametrize(
    "name, version, filenames",
    [
        ("PySide6", "6.11.2", {"GPL-3.0-only.txt", "LGPL-3.0-only.txt"}),
        (
            "PySide6_Addons",
            "6.11.2",
            {
                "GPL-3.0-only.txt",
                "LGPL-3.0-only.txt",
                "qtsvg-xsvg-attribution.txt",
                "qtsvg-xsvg-license.txt",
                "qtimageformats-libtiff-attribution.txt",
                "qtimageformats-libtiff-license.txt",
                "qtimageformats-libwebp-attribution.txt",
                "qtimageformats-libwebp-license.txt",
            },
        ),
        (
            "PySide6_Essentials",
            "6.11.2",
            {
                "GPL-3.0-only.txt",
                "LGPL-3.0-only.txt",
                "qtbase-doubleconversion-attribution.txt",
                "qtbase-doubleconversion-license.txt",
                "qtbase-libpng-attribution.txt",
                "qtbase-libpng-license.txt",
                "qtbase-pcre2-attribution.txt",
                "qtbase-pcre2-license.txt",
                "qtbase-pcre2-sljit-license.txt",
                "qtbase-zlib-attribution.txt",
                "qtbase-zlib-license.txt",
                "qtbase-libjpeg-attribution.txt",
                "qtbase-libjpeg-license.txt",
                "qtbase-libjpeg-ijg-license.txt",
                "qtbase-libjpeg-copyright.txt",
                "qtbase-freetype-attribution.txt",
                "qtbase-freetype-license.txt",
                "qtbase-freetype-zlib-license.txt",
                "qtbase-freetype-bdf-license.txt",
                "qtbase-freetype-pcf-license.txt",
                "qtbase-harfbuzz-attribution.txt",
                "qtbase-harfbuzz-license.txt",
                "qtbase-md4c-attribution.txt",
                "qtbase-md4c-license.txt",
            },
        ),
        (
            "shiboken6",
            "6.11.2",
            {
                "GPL-3.0-only.txt",
                "LGPL-3.0-only.txt",
                "pyside-setup-libshiboken-python-attribution.txt",
                "pyside-setup-libshiboken-python-notice.txt",
                "pyside-setup-signature-python-attribution.txt",
                "pyside-setup-signature-python-license.txt",
            },
        ),
        ("flatbuffers", "25.12.19", {"LICENSE.txt"}),
    ],
)
def test_checked_in_supplements_match_installed_version_pins(
    tmp_path, collector, name, version, filenames
):
    distribution = FakeDistribution(tmp_path, name)
    distribution.version = version
    files = collector.upstream_notice_files(distribution)
    assert {relative.name for _, relative, _ in files} == filenames
    assert all(source.stat().st_size > 0 for source, _, _ in files)


@pytest.mark.parametrize(
    "name, filename",
    [
        ("PySide6_Addons", "qtsvg-xsvg-license.txt"),
        ("PySide6_Addons", "qtimageformats-libtiff-attribution.txt"),
        ("PySide6_Essentials", "qtbase-pcre2-sljit-license.txt"),
        ("PySide6_Essentials", "qtbase-libjpeg-attribution.txt"),
        ("PySide6_Essentials", "qtbase-libjpeg-license.txt"),
        ("PySide6_Essentials", "qtbase-libjpeg-ijg-license.txt"),
        ("PySide6_Essentials", "qtbase-libjpeg-copyright.txt"),
        ("PySide6_Essentials", "qtbase-freetype-attribution.txt"),
        ("PySide6_Essentials", "qtbase-freetype-license.txt"),
        ("PySide6_Essentials", "qtbase-freetype-zlib-license.txt"),
        ("PySide6_Essentials", "qtbase-freetype-bdf-license.txt"),
        ("PySide6_Essentials", "qtbase-freetype-pcf-license.txt"),
        ("PySide6_Essentials", "qtbase-harfbuzz-attribution.txt"),
        ("PySide6_Essentials", "qtbase-harfbuzz-license.txt"),
        ("PySide6_Essentials", "qtbase-md4c-attribution.txt"),
        ("PySide6_Essentials", "qtbase-md4c-license.txt"),
        ("shiboken6", "pyside-setup-libshiboken-python-notice.txt"),
    ],
)
def test_qt_source_notices_reach_the_package_without_changing_their_bytes(
    tmp_path, collector, name, filename
):
    distribution = FakeDistribution(tmp_path, name)
    distribution.version = "6.11.2"
    package = tmp_path / "package"
    package.mkdir()
    collector.collect(package, [distribution])
    target = (
        package
        / "THIRD_PARTY_LICENSES"
        / f"{collector.canonicalize_name(name)}-6.11.2"
        / "upstream"
        / filename
    )
    assert (
        target.read_bytes()
        == (collector.SUPPLEMENT_DIRECTORY / "qt-6.11.2" / filename).read_bytes()
    )
    inventory = (package / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
    assert target.relative_to(package).as_posix() in inventory


@pytest.mark.parametrize("name", ["PySide6_Addons", "PySide6_Essentials", "shiboken6"])
def test_qt_source_notices_are_not_applied_to_a_different_wheel_version(tmp_path, collector, name):
    distribution = FakeDistribution(tmp_path, name)
    distribution.version = "6.11.3"
    assert collector.upstream_notice_files(distribution) == []


@pytest.mark.parametrize("version, expected_credit", [("6.11.2", True), ("6.11.3", False)])
def test_freetype_credit_requires_version_matched_source_notice(
    tmp_path, collector, version, expected_credit
):
    distribution = FakeDistribution(tmp_path, "PySide6_Essentials")
    distribution.version = version
    package = tmp_path / "package"
    package.mkdir()
    inventory = "\n".join(collector.collect(package, [distribution]))
    assert ("Qt's font support uses the FreeType project." in inventory) is expected_credit
    license_path = (
        package
        / f"THIRD_PARTY_LICENSES/pyside6-essentials-{version}/upstream/qtbase-freetype-license.txt"
    )
    assert license_path.exists() is expected_credit

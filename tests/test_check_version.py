import importlib.util
import tomllib
from pathlib import Path

import pytest


@pytest.fixture
def checker():
    spec = importlib.util.spec_from_file_location(
        "check_version", Path(__file__).resolve().parents[1] / "scripts/check_version.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.check_version


def test_current_project_and_installer_agree(checker):
    root = Path(__file__).resolve().parents[1]
    with (root / "pyproject.toml").open("rb") as stream:
        expected = tomllib.load(stream)["project"]["version"]
    assert checker(root / "pyproject.toml", root / "scripts/installer.iss") == expected


def test_new_matching_version_is_accepted(tmp_path, checker):
    project = tmp_path / "pyproject.toml"
    installer = tmp_path / "installer.iss"
    project.write_text('[project]\nversion = "0.2.0"\n', encoding="utf-8")
    installer.write_text('#define AppVersion "0.2.0"\n', encoding="utf-8")
    assert checker(project, installer) == "0.2.0"


@pytest.mark.parametrize(
    ("definition", "message"),
    [
        ('#define AppVersion "0.2.0"', "does not match"),
        ("", "exactly once"),
        ('#define AppVersion "0.1.0"\n#define AppVersion "0.1.0"', "exactly once"),
    ],
)
def test_mismatch_is_rejected_before_build(tmp_path, checker, definition, message):
    project = tmp_path / "pyproject.toml"
    installer = tmp_path / "installer.iss"
    project.write_text('[project]\nversion = "0.1.0"\n', encoding="utf-8")
    installer.write_text(definition, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        checker(project, installer)

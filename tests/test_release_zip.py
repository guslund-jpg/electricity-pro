"""The release ZIP must install the committed integration, and nothing else."""

import importlib.util
import json
from pathlib import Path
import subprocess
import zipfile

import pytest

ROOT = Path(__file__).parents[1]
COMPONENT = Path("custom_components/electricity_pro")

_SPEC = importlib.util.spec_from_file_location(
    "build_release_zip", ROOT / "scripts/build_release_zip.py"
)
release_zip = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(release_zip)


def git(root, *args):
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid")
    subprocess.run(["git", *identity, *args], cwd=root, check=True, capture_output=True)


def commit(root, version, **settings):
    """Commit a minimal integration with the repository's real HACS settings."""
    component = root / COMPONENT
    (component / "translations").mkdir(parents=True, exist_ok=True)
    (component / "manifest.json").write_text(
        json.dumps({"domain": "electricity_pro", "version": version})
    )
    (component / "__init__.py").write_text(f'"""Version {version}."""\n')
    (component / "translations/sv.json").write_text('{"name": "Elpris åäö"}')
    hacs = json.loads((ROOT / "hacs.json").read_text()) | settings
    (root / "hacs.json").write_text(json.dumps(hacs))
    git(root, "add", ".")
    git(root, "commit", "-m", version)


@pytest.fixture
def repository(tmp_path):
    root = tmp_path / "repository"
    root.mkdir()
    git(root, "init")
    commit(root, "1.2.3")
    git(root, "tag", "v1.2.3")
    return root


def test_hacs_settings_offer_only_releases_with_a_zip():
    """Installing the default branch would look for a ZIP that cannot exist."""
    settings = json.loads((ROOT / "hacs.json").read_text())

    assert settings["zip_release"] is True
    assert settings["filename"] == "electricity_pro.zip"
    assert settings["hide_default_branch"] is True


def test_zip_installs_the_tagged_files(repository, tmp_path):
    """Extract as HACS and Marketplace do: straight into the component folder."""
    (repository / COMPONENT / "__init__.py").write_text("uncommitted change")
    (repository / COMPONENT / "local.log").write_text("private")
    installed = tmp_path / "config" / COMPONENT

    package = release_zip.build(repository, "v1.2.3", tmp_path)
    with zipfile.ZipFile(package) as archive:
        archive.extractall(installed)

    assert package.name == "electricity_pro.zip"
    assert {
        path.relative_to(installed).as_posix()
        for path in installed.rglob("*")
        if path.is_file()
    } == {"__init__.py", "manifest.json", "translations/sv.json"}
    assert (installed / "__init__.py").read_text() == '"""Version 1.2.3."""\n'
    assert json.loads((installed / "translations/sv.json").read_text()) == {
        "name": "Elpris åäö"
    }


def test_repeated_builds_are_identical(repository, tmp_path):
    first = release_zip.build(repository, "v1.2.3", tmp_path / "a")
    second = release_zip.build(repository, "v1.2.3", tmp_path / "b")

    assert first.read_bytes() == second.read_bytes()


def test_tag_must_match_the_manifest(repository, tmp_path):
    git(repository, "tag", "v1.2.4")

    with pytest.raises(ValueError, match=r"manifest version 1\.2\.3"):
        release_zip.build(repository, "v1.2.4", tmp_path)


def test_releases_from_before_the_zip_are_refused(repository, tmp_path):
    commit(repository, "1.2.2", zip_release=False)

    with pytest.raises(ValueError, match="does not use a release ZIP"):
        release_zip.build(repository, "HEAD", tmp_path)

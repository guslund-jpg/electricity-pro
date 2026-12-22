"""Exercise repository policy using synthetic files and isolated Git repositories."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

CHECK = Path(__file__).resolve().parents[1] / "scripts" / "check_repository.py"
FORBIDDEN_NAMES = (
    "secrets.yaml",
    "home-assistant_v2.db",
    "home-assistant.log",
    "core.entity_registry",
    "core.config_entries",
)


def run_check(cwd, *args, env=None):
    return subprocess.run(
        [sys.executable, str(CHECK), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)


def init_repository(tmp_path):
    git(tmp_path, "init", "--quiet")
    (tmp_path / ".gitignore").write_text(
        "/test-results/\nsecrets.yaml\n.storage/\n", encoding="utf-8"
    )
    (tmp_path / "README.md").write_text("# Synthetic repository\n", encoding="utf-8")
    git(tmp_path, "add", ".gitignore", "README.md")


def write_artifact(tmp_path, relative):
    path = tmp_path / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("synthetic fixture only\n", encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "source",
    ["sensor.nordpool_price", "sensor.tibber_price", "sensor.tibber_pulse_power"],
)
@pytest.mark.parametrize("tracked", [False, True])
def test_maintained_dashboard_rejects_provider_entities(tmp_path, source, tracked):
    init_repository(tmp_path)
    dashboard = write_artifact(tmp_path, "examples/dashboards/nested/test.yaml")
    dashboard.write_text(f"entity: {source}\n", encoding="utf-8")
    if tracked:
        git(tmp_path, "add", "examples/dashboards/nested/test.yaml")

    result = run_check(tmp_path)

    assert result.returncode == 1
    assert "Provider entity outside source layer" in result.stdout
    assert "examples/dashboards/nested/test.yaml" in result.stdout


def test_ignored_maintained_dashboard_still_rejects_provider_entity(tmp_path):
    init_repository(tmp_path)
    (tmp_path / ".gitignore").write_text("examples/dashboards/\n", encoding="utf-8")
    dashboard = write_artifact(tmp_path, "examples/dashboards/test.yaml")
    dashboard.write_text("entity: sensor.tibber_price\n", encoding="utf-8")

    assert run_check(tmp_path).returncode == 1


def test_clean_repository_accepts_canonical_dashboard(tmp_path):
    init_repository(tmp_path)
    dashboard = write_artifact(tmp_path, "examples/dashboards/test.yaml")
    dashboard.write_text(
        "entity: sensor.electricity_pro_current_power\n", encoding="utf-8"
    )
    git(tmp_path, "add", "examples/dashboards/test.yaml")

    result = run_check(tmp_path)

    assert result.returncode == 0
    assert "Repository policy checks passed." in result.stdout


@pytest.mark.parametrize("name", FORBIDDEN_NAMES)
def test_tracked_forbidden_file_in_ignored_area_is_rejected(tmp_path, name):
    init_repository(tmp_path)
    write_artifact(tmp_path, f"test-results/candidate/{name}")
    git(tmp_path, "add", "--force", f"test-results/candidate/{name}")

    result = run_check(tmp_path)

    assert result.returncode == 1
    assert f"Forbidden file: test-results/candidate/{name}" in result.stdout


@pytest.mark.parametrize("name", FORBIDDEN_NAMES)
def test_new_non_ignored_forbidden_file_is_rejected(tmp_path, name):
    init_repository(tmp_path)
    (tmp_path / ".gitignore").write_text("/test-results/\n", encoding="utf-8")
    write_artifact(tmp_path, f"config/{name}")

    result = run_check(tmp_path)

    assert result.returncode == 1
    assert f"Forbidden file: config/{name}" in result.stdout


@pytest.mark.parametrize("relative", ["secrets.yaml", ".storage/core.config_entries"])
def test_ignored_private_file_outside_verification_area_is_rejected(tmp_path, relative):
    init_repository(tmp_path)
    write_artifact(tmp_path, relative)

    result = run_check(tmp_path)

    assert result.returncode == 1
    assert f"Forbidden file: {relative}" in result.stdout


def test_ignored_verification_is_explicitly_excluded_and_preserved(tmp_path):
    init_repository(tmp_path)
    artifact = write_artifact(tmp_path, "test-results/candidate/core.config_entries")
    before = artifact.read_bytes()

    result = run_check(tmp_path)

    assert result.returncode == 0
    assert "Excluded Git-ignored test-results/" in result.stdout
    assert "--include-verification" in result.stdout
    assert "does not establish" in result.stdout
    assert artifact.read_bytes() == before

    full_result = run_check(tmp_path, "--include-verification")

    assert full_result.returncode == 1
    assert (
        "Forbidden file: test-results/candidate/core.config_entries"
        in full_result.stdout
    )
    assert artifact.read_bytes() == before


@pytest.mark.parametrize("git_mode", ["not_ignored", "not_repository", "unavailable"])
def test_no_verified_git_exclusion_falls_back_to_full_scan(tmp_path, git_mode):
    env = None
    if git_mode == "not_ignored":
        init_repository(tmp_path)
        (tmp_path / ".gitignore").write_text("", encoding="utf-8")
    elif git_mode == "unavailable":
        init_repository(tmp_path)
        env = {**os.environ, "PATH": str(tmp_path / "no-executables")}
    write_artifact(tmp_path, "test-results/core.config_entries")

    result = run_check(tmp_path, env=env)

    assert result.returncode == 1
    assert "Checking all local files" in result.stdout
    assert "Forbidden file: test-results/core.config_entries" in result.stdout


def test_failures_are_reported_on_individual_lines(tmp_path):
    write_artifact(tmp_path, "secrets.yaml")
    write_artifact(tmp_path, "core.entity_registry")

    result = run_check(tmp_path)

    assert result.returncode == 1
    assert [
        line for line in result.stdout.splitlines() if line.startswith("Forbidden")
    ] == [
        "Forbidden file: core.entity_registry",
        "Forbidden file: secrets.yaml",
    ]

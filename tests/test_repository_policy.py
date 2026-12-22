"""Exercise the policy check against maintained and local-artifact paths."""

from pathlib import Path
import subprocess
import sys

import pytest


CHECK = Path(__file__).resolve().parents[1] / "scripts" / "check_repository.py"


def run_check(cwd, *args):
    return subprocess.run(
        [sys.executable, str(CHECK), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def git(cwd, *args):
    subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )


def init_repository(tmp_path):
    git(tmp_path, "init", "--quiet")
    (tmp_path / ".gitignore").write_text(
        "/output/\n/artifacts/\n/.artifacts/\n", encoding="utf-8"
    )
    (tmp_path / "README.md").write_text("# Test\n", encoding="utf-8")
    git(tmp_path, "add", ".gitignore", "README.md")


@pytest.mark.parametrize(
    "source",
    ["sensor.nordpool_price", "sensor.tibber_price", "sensor.tibber_pulse_power"],
)
def test_dashboard_policy_rejects_provider_entities(tmp_path, source):
    dashboard = tmp_path / "examples" / "dashboards" / "nested" / "test.yaml"
    dashboard.parent.mkdir(parents=True)
    dashboard.write_text(f"entity: {source}\n", encoding="utf-8")

    result = run_check(tmp_path)

    assert result.returncode == 1
    assert "Provider entity outside source layer" in result.stdout
    assert "examples/dashboards/nested/test.yaml" in result.stdout


def test_dashboard_policy_accepts_canonical_entities_without_legacy_folders(
    tmp_path,
):
    dashboard = tmp_path / "examples" / "dashboards" / "test.yaml"
    dashboard.parent.mkdir(parents=True)
    dashboard.write_text(
        "entity: sensor.electricity_pro_current_power\n", encoding="utf-8"
    )

    result = run_check(tmp_path)

    assert result.returncode == 0
    assert "Repository policy checks passed." in result.stdout


def test_repository_policy_still_rejects_private_configuration(tmp_path):
    (tmp_path / "secrets.yaml").write_text("example: not-a-secret\n", encoding="utf-8")

    result = run_check(tmp_path)

    assert result.returncode == 1
    assert "Forbidden file: secrets.yaml" in result.stdout


def test_clean_repository_passes(tmp_path):
    init_repository(tmp_path)

    result = run_check(tmp_path)

    assert result.returncode == 0
    assert "Repository policy checks passed." in result.stdout


def test_tracked_forbidden_file_in_ignored_area_is_rejected(tmp_path):
    init_repository(tmp_path)
    artifact = tmp_path / "output" / "secrets.yaml"
    artifact.parent.mkdir()
    artifact.write_text("example: not-a-secret\n", encoding="utf-8")
    git(tmp_path, "add", "--force", "output/secrets.yaml")

    result = run_check(tmp_path)

    assert result.returncode == 1
    assert "Forbidden file: output/secrets.yaml" in result.stdout


def test_new_non_ignored_forbidden_file_is_rejected(tmp_path):
    init_repository(tmp_path)
    (tmp_path / "secrets.yaml").write_text("example: not-a-secret\n", encoding="utf-8")

    result = run_check(tmp_path)

    assert result.returncode == 1
    assert "Forbidden file: secrets.yaml" in result.stdout


@pytest.mark.parametrize("area", ["output", "artifacts", ".artifacts"])
def test_ignored_local_verification_artifacts_do_not_fail(tmp_path, area):
    init_repository(tmp_path)
    artifact = tmp_path / area / "secrets.yaml"
    artifact.parent.mkdir()
    artifact.write_text("example: not-a-secret\n", encoding="utf-8")

    result = run_check(tmp_path)

    assert result.returncode == 0
    assert "Repository policy checks passed." in result.stdout


def test_include_ignored_explicitly_inspects_local_artifacts(tmp_path):
    init_repository(tmp_path)
    artifact = tmp_path / "output" / "secrets.yaml"
    artifact.parent.mkdir()
    artifact.write_text("example: not-a-secret\n", encoding="utf-8")

    result = run_check(tmp_path, "--include-ignored")

    assert result.returncode == 1
    assert "Forbidden file: output/secrets.yaml" in result.stdout


def test_maintained_dashboard_provider_entity_is_rejected_in_repository(
    tmp_path,
):
    init_repository(tmp_path)
    dashboard = tmp_path / "examples" / "dashboards" / "test.yaml"
    dashboard.parent.mkdir(parents=True)
    dashboard.write_text("entity: sensor.tibber_price\n", encoding="utf-8")
    git(tmp_path, "add", "examples/dashboards/test.yaml")

    result = run_check(tmp_path)

    assert result.returncode == 1
    assert "Provider entity outside source layer" in result.stdout
    assert "examples/dashboards/test.yaml" in result.stdout

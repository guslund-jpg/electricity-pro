"""Exercise the CI line gate and real whole-package source discovery."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "scripts" / "check_coverage.py"


def run_gate(path):
    return subprocess.run(
        [sys.executable, str(CHECK), str(path)],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("covered", "statements", "covered_branches", "branches", "expected"),
    [
        (95, 100, 0, 100, 0),  # Exactly 95%, despite low combined coverage.
        (94999, 100000, 100, 100, 1),  # Rounds to 95.00%, but must fail.
        (0, 100, 0, 0, 1),
        (100, 100, 0, 0, 0),  # Straight-line code has no branches.
    ],
)
def test_line_gate_uses_exact_counts_independently_of_branches(
    tmp_path, covered, statements, covered_branches, branches, expected
):
    report = tmp_path / "coverage.json"
    report.write_text(
        json.dumps(
            {
                "meta": {"branch_coverage": True},
                "totals": {
                    "covered_lines": covered,
                    "num_statements": statements,
                    "covered_branches": covered_branches,
                    "num_branches": branches,
                },
            }
        ),
        encoding="utf-8",
    )

    result = run_gate(report)

    assert result.returncode == expected
    assert "Line coverage:" in result.stdout
    assert "Branch coverage baseline:" in result.stdout
    assert "informational, no threshold" in result.stdout


@pytest.mark.parametrize(
    "content",
    [
        None,  # Missing report, e.g. coverage never ran.
        "not json",
        "{}",
        '{"meta": {"branch_coverage": false}}',
        json.dumps(
            {
                "meta": {"branch_coverage": True},
                "totals": dict.fromkeys(
                    (
                        "covered_lines",
                        "num_statements",
                        "covered_branches",
                        "num_branches",
                    ),
                    0,
                ),
            }
        ),
    ],
)
def test_missing_invalid_or_empty_report_fails_closed(tmp_path, content):
    report = tmp_path / "coverage.json"
    if content is not None:
        report.write_text(content, encoding="utf-8")

    result = run_gate(report)

    assert result.returncode == 2
    assert "Invalid coverage report:" in result.stderr


def test_real_coverage_config_counts_every_unimported_integration_module(tmp_path):
    """An empty program must not hide unexecuted source from the denominator."""
    program = tmp_path / "empty.py"
    program.write_text("pass\n", encoding="utf-8")
    report = tmp_path / "coverage.json"
    env = {
        **os.environ,
        "COVERAGE_FILE": str(tmp_path / ".coverage"),
        "COVERAGE_RCFILE": str(ROOT / ".coveragerc"),
    }
    for args in (("run", str(program)), ("json", "-o", str(report))):
        subprocess.run(
            [sys.executable, "-m", "coverage", *args],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )

    data = json.loads(report.read_text(encoding="utf-8"))
    expected = {
        str(path.relative_to(ROOT))
        for path in (ROOT / "custom_components" / "electricity_pro").rglob("*.py")
    }
    assert set(data["files"]) == expected
    assert data["totals"]["covered_lines"] == 0
    assert data["totals"]["num_statements"] > 0
    assert run_gate(report).returncode == 1

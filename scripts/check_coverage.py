"""Enforce line coverage independently of the informational branch baseline."""

import argparse
import json
from pathlib import Path
import sys


MINIMUM_LINE_PERCENT = 95


def check_report(path: Path) -> int:
    """Check exact statement counts, without rounding into a passing result."""
    report = json.loads(path.read_text(encoding="utf-8"))
    if report["meta"]["branch_coverage"] is not True:
        raise ValueError("Report must include the branch-coverage baseline")
    totals = report["totals"]
    covered, statements, covered_branches, branches = (
        totals[key]
        for key in (
            "covered_lines",
            "num_statements",
            "covered_branches",
            "num_branches",
        )
    )
    counts = (covered, statements, covered_branches, branches)
    if any(type(value) is not int or value < 0 for value in counts):
        raise ValueError("Coverage counts must be non-negative integers")
    if statements == 0 or covered > statements or covered_branches > branches:
        raise ValueError("Empty or inconsistent coverage report")

    print(
        f"Line coverage: {100 * covered / statements:.2f}% "
        f"({covered}/{statements}); required: {MINIMUM_LINE_PERCENT}%"
    )
    branch_percent = f"{100 * covered_branches / branches:.2f}%" if branches else "n/a"
    print(
        f"Branch coverage baseline: {branch_percent} "
        f"({covered_branches}/{branches}); informational, no threshold"
    )
    if covered * 100 < statements * MINIMUM_LINE_PERCENT:
        print("FAIL: line coverage is below the required minimum.")
        return 1
    return 0


def main() -> int:
    """Read coverage.py JSON and fail closed if the report is unavailable."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    try:
        return check_report(args.report)
    except (OSError, ValueError, KeyError, TypeError) as err:
        print(f"Invalid coverage report: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

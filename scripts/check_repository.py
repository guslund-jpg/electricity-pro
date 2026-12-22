#!/usr/bin/env python3
"""Check repository policy; optionally inspect ignored local verification files."""

import argparse
import os
from pathlib import Path
import subprocess

FORBIDDEN_NAMES = {
    "secrets.yaml",
    "home-assistant_v2.db",
    "home-assistant.log",
    "core.entity_registry",
    "core.config_entries",
}
PROVIDER_TOKENS = ("sensor.nordpool_", "sensor.tibber_", "sensor.tibber_pulse_")
VERIFICATION_AREA = "test-results"


def tracked_verification_files() -> set[Path] | None:
    """Allow an exclusion only when Git confirms it; retain tracked files."""
    try:
        tracked = subprocess.run(
            ["git", "ls-files", "--cached", "-z"], capture_output=True, check=False
        )
        ignored = subprocess.run(
            [
                "git",
                "check-ignore",
                "--quiet",
                "--no-index",
                "--",
                VERIFICATION_AREA + "/",
            ],
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if tracked.returncode != 0 or ignored.returncode != 0:
        return None
    return {
        Path(os.fsdecode(name))
        for name in tracked.stdout.split(b"\0")
        if name and Path(os.fsdecode(name)).parts[0] == VERIFICATION_AREA
    }


def local_files(exclude_verification: bool) -> set[Path]:
    """Walk local files without traversing Git metadata or excluded artifacts."""
    files = set()
    for directory, directories, names in os.walk("."):
        directories[:] = [name for name in directories if name != ".git"]
        if exclude_verification and Path(directory) == Path("."):
            directories[:] = [name for name in directories if name != VERIFICATION_AREA]
        files.update(Path(directory) / name for name in names if name != ".git")
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--include-verification",
        action="store_true",
        help="also inspect Git-ignored test-results/ (read-only; no cleanup)",
    )
    args = parser.parse_args()
    tracked = None if args.include_verification else tracked_verification_files()
    files = local_files(exclude_verification=tracked is not None)
    if tracked is not None:
        files.update(tracked)
        print(
            "Excluded Git-ignored test-results/; tracked files remain checked. "
            "Use --include-verification to inspect this area too."
        )
    else:
        print("Checking all local files, including verification artifacts.")
    print(
        "A policy pass does not establish that local files contain no sensitive data."
    )

    errors = []
    for path in sorted(files):
        if path.is_file() and path.name in FORBIDDEN_NAMES:
            errors.append(f"Forbidden file: {path}")

    directory = Path("examples/dashboards")
    for path in sorted(directory.rglob("*.yaml")) if directory.exists() else []:
        text = path.read_text(encoding="utf-8")
        for token in PROVIDER_TOKENS:
            if token in text:
                errors.append(f"Provider entity outside source layer: {path}: {token}")

    if errors:
        print("\n".join(errors))
        return 1
    print("Repository policy checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

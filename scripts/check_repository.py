#!/usr/bin/env python3
"""Check maintained repository files, excluding ignored local artifacts.

By default this checks tracked files plus new, non-ignored files, so local
verification artifacts covered by ``.gitignore`` do not fail the normal
repository-policy check. Tracked files are checked even when an ignore rule
also matches them. Pass ``--include-ignored`` to explicitly inspect every
local file, including ignored artifacts.
"""

import argparse
import subprocess
from pathlib import Path

FORBIDDEN_NAMES = {
    "secrets.yaml",
    "home-assistant_v2.db",
    "home-assistant.log",
    "core.entity_registry",
    "core.config_entries",
}
PROVIDER_TOKENS = ("sensor.nordpool_", "sensor.tibber_", "sensor.tibber_pulse_")


def local_files(root: Path) -> list[Path]:
    """Return every local file below *root*, including ignored artifacts."""
    return sorted(path for path in root.rglob("*") if path.is_file())


def repository_files(root: Path) -> list[Path] | None:
    """Return tracked and new non-ignored files, or ``None`` outside Git."""
    try:
        result = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "ls-files",
                "--cached",
                "--others",
                "--exclude-standard",
                "-z",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    return sorted({Path(name) for name in result.stdout.split("\0") if name})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--include-ignored",
        action="store_true",
        help="also inspect ignored local verification artifacts",
    )
    args = parser.parse_args()

    root = Path(".")
    if args.include_ignored:
        files = local_files(root)
    else:
        files = repository_files(root)
        if files is None:
            files = local_files(root)

    errors = []
    for path in files:
        if (
            path.is_file()
            and ".git" not in path.parts
            and path.name in FORBIDDEN_NAMES
        ):
            errors.append(f"Forbidden file: {path}")

    dashboards = [
        path
        for path in files
        if path.parts[:2] == ("examples", "dashboards")
        and path.suffix == ".yaml"
        and path.is_file()
    ]
    for path in dashboards:
        text = path.read_text(encoding="utf-8")
        for token in PROVIDER_TOKENS:
            if token in text:
                errors.append(
                    f"Provider entity outside source layer: {path}: {token}"
                )

    if errors:
        print("\n".join(errors))
        return 1
    print("Repository policy checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

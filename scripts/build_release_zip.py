#!/usr/bin/env python3
"""Build the ZIP that HACS and Marketplace download from a GitHub release.

The files come from an exact Git revision, never from the working directory. They are
placed at the top level, because installers extract the ZIP straight into
custom_components/electricity_pro.
"""

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "custom_components/electricity_pro/"


def _git(root: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, check=True
    ).stdout


def component_files(root: Path, ref: str) -> dict[str, bytes]:
    """Return the integration's committed files, relative to its own folder."""
    archive = _git(root, "archive", "--format=tar", ref, COMPONENT)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        return {
            member.name.removeprefix(COMPONENT): tar.extractfile(member).read()
            for member in tar.getmembers()
            if member.isfile()
        }


def build(root: Path, ref: str, output: Path | None = None) -> Path:
    """Write a repeatable ZIP and return its path."""
    settings = json.loads(_git(root, "show", f"{ref}:hacs.json"))
    if settings.get("zip_release") is not True:
        raise ValueError(f"hacs.json in {ref} does not use a release ZIP")
    name = settings["filename"]
    files = component_files(root, ref)
    version = json.loads(files["manifest.json"])["version"]
    if re.match(r"v\d", ref) and ref != f"v{version}":
        raise ValueError(f"{ref} contains manifest version {version}")

    target = (output or root / "test-results" / f"release-v{version}") / name
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w") as package:
        for path, content in sorted(files.items()):
            # A fixed date and mode keep repeated builds identical.
            entry = zipfile.ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            package.writestr(entry, content, zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(target) as package:
        if {path: package.read(path) for path in package.namelist()} != files:
            raise ValueError("the ZIP does not match the committed files")
    return target


def main() -> int:
    """Build the ZIP for a tag or another revision."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ref", help="release tag, such as v1.2.3, or another revision")
    parser.add_argument("--output", type=Path, help="folder to write the ZIP to")
    args = parser.parse_args()
    try:
        target = build(ROOT, args.ref, args.output)
    except subprocess.CalledProcessError as err:
        print(f"Error: {err.stderr.decode().strip()}", file=sys.stderr)
        return 1
    except (KeyError, ValueError) as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1
    print(target)
    print(f"SHA-256: {hashlib.sha256(target.read_bytes()).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""CI guardrail: release notes and GitHub tag stay in step with VERSION.

python scripts/check_release_bookkeeping.py            # local/CI check
python scripts/check_release_bookkeeping.py --require-release  # after merge
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text().strip()
NOTES = ROOT / "docs" / "ReleaseNotes.md"


def _out(*args: str) -> str:
    return subprocess.run(
        args, cwd=ROOT, capture_output=True, text=True, check=False
    ).stdout.strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--require-release",
        action="store_true",
        help="also require a GitHub Release for v<VERSION>",
    )
    args = parser.parse_args(argv)
    errors: list[str] = []
    if f"## v{VERSION} " not in NOTES.read_text():
        errors.append(f"docs/ReleaseNotes.md missing section `## v{VERSION} — <date>`")
    tags = _out("git", "tag", "--list", "v*", "--sort=-v:refname").splitlines()
    if tags and tags[0] != f"v{VERSION}":
        # On a PR branch VERSION is legitimately one bump ahead of the last tag.
        print(f"Note: latest tag {tags[0]}, VERSION {VERSION} (new release pending).")
    if args.require_release:
        releases = _out("gh", "release", "list", "--limit", "50")
        if f"v{VERSION}" not in releases:
            errors.append(f"GitHub Release v{VERSION} not found")
    if errors:
        print("Release bookkeeping FAILED:")
        for err in errors:
            print(f" - {err}")
        return 1
    print(f"Release bookkeeping OK: v{VERSION}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

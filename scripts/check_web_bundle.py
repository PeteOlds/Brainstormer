"""Guardrail: the served Flutter web bundle must match the backend VERSION.

``flutter/build/`` is git-ignored, so pulling a release, bumping VERSION or
restarting containers does NOT update ``main.dart.js`` served at ``/``. A stale
bundle leaves users seeing ``Brainstormer v<old>`` after a hard refresh even
though the backend is on the new version. Run ``./scripts/build_web.sh`` first,
then this check (``--require`` fails when the bundle is missing or stale).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = ROOT / "VERSION"
BUNDLE_JS = ROOT / "flutter/build/web/main.dart.js"
VERSION_RE = re.compile(r"Brainstormer v(\d+\.\d+\.\d+)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--require",
        action="store_true",
        help="fail when the built web bundle is missing (for deploy/CI)",
    )
    args = parser.parse_args(argv)
    backend = VERSION_FILE.read_text().strip()
    if not BUNDLE_JS.is_file():
        if args.require:
            print(
                f"Web bundle missing ({BUNDLE_JS}). "
                "Run ./scripts/build_web.sh before deploying."
            )
            return 1
        print(f"Web bundle not built; skipping v{backend} check.")
        return 0
    text = BUNDLE_JS.read_text(encoding="utf-8", errors="replace")
    found = set(VERSION_RE.findall(text))
    expected = f"Brainstormer v{backend}"
    if expected not in text:
        stale = ", ".join(sorted(found)) or "none"
        print(
            f"Stale web bundle: served JS shows Brainstormer v{stale} "
            f"but VERSION is {backend}. Run ./scripts/build_web.sh."
        )
        return 1
    if found - {backend}:
        print(
            f"Stale version string(s) in web bundle: {', '.join(sorted(found - {backend}))}. "
            "Run ./scripts/build_web.sh."
        )
        return 1
    print(f"Web bundle OK: {expected}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

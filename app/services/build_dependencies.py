"""Mechanical dependency sanity checks for generated requirements files.

The generator sometimes pairs an old Flask pin with a modern Werkzeug.
That combination fails at import time with a confusing ``url_quote``
error. These helpers are deterministic, cheap, and run before a preview is
stored and again before files are written (D-09).
"""

from __future__ import annotations

import re
from typing import List, Tuple

_BAD_FLASK = re.compile(
    r"^\s*flask\s*(?:==|~=)\s*(\d+)\.(\d+)", re.IGNORECASE | re.MULTILINE
)
_WERKZEUG_LINE = re.compile(r"^\s*werkzeug\s*[^\n]*$", re.IGNORECASE | re.MULTILINE)


def _flask_pair(text: str) -> Tuple[int, int] | None:
    match = _BAD_FLASK.search(text or "")
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2))


def check_requirements(text: str) -> List[str]:
    """Return human-readable problems found in a pip requirements file."""
    problems: List[str] = []
    pair = _flask_pair(text or "")
    if pair is not None and pair <= (2, 1):
        line = _WERKZEUG_LINE.search(text or "")
        if (
            line is None
            or re.search(r">=\s*3|<3", line.group(0), re.IGNORECASE) is None
        ):
            problems.append(
                "Flask %d.%d requires Werkzeug <3; the generated requirements "
                "leave Werkzeug 3.x allowed." % pair
            )
    if re.search(r"sqlalchemy\s*==\s*1\.4\.", text or "", re.IGNORECASE):
        problems.append(
            "SQLAlchemy 1.4.x builds from source on Python 3.12; use 2.x for a "
            "faster and supported install."
        )
    return problems


def repair_requirements(text: str) -> Tuple[str, List[str]]:
    """Return repaired text and the warnings that should be shown to users."""
    warnings = check_requirements(text)
    if not warnings:
        return text, []
    lines = (text or "").splitlines()
    pair = _flask_pair(text)
    repaired: List[str] = []
    werkzeug_seen = False
    for line in lines:
        if _WERKZEUG_LINE.match(line):
            werkzeug_seen = True
            if pair is not None and pair <= (2, 1):
                repaired.append("Werkzeug>=2.0,<3")
                continue
        repaired.append(line)
    if pair is not None and pair <= (2, 1) and not werkzeug_seen:
        repaired.append("Werkzeug>=2.0,<3")
    return "\n".join(repaired) + "\n", warnings

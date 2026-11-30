"""Compare two stored BUILD_CODE versions without touching the repo.

Manifest files live in ``SecondaryActionResult.result_data['files']``.
The diff is deliberately capped so a generated app cannot flood the UI.
"""

from __future__ import annotations

import difflib
from typing import Any

MAX_DIFF_LINES = 200
MAX_FILES = 200


def _files(row: Any) -> dict[str, str]:
    data = row.result_data or {}
    out: dict[str, str] = {}
    for entry in data.get("files") or []:
        if not isinstance(entry, dict):
            continue
        path = entry.get("path")
        content = entry.get("content")
        if isinstance(path, str) and isinstance(content, str):
            out[path] = content
    return out


def compare_versions(from_row: Any, to_row: Any) -> dict[str, Any]:
    """Return a bounded summary of what changed between two versions."""
    left = _files(from_row)
    right = _files(to_row)
    added = sorted(set(right) - set(left))[:MAX_FILES]
    removed = sorted(set(left) - set(right))[:MAX_FILES]
    changed = sorted(p for p in set(left) & set(right) if left[p] != right[p])[
        :MAX_FILES
    ]
    diffs = []
    for path in changed:
        lines = list(
            difflib.unified_diff(
                left[path].splitlines(),
                right[path].splitlines(),
                fromfile=f"v{from_row.version}/{path}",
                tofile=f"v{to_row.version}/{path}",
                lineterm="",
            )
        )
        diffs.append({"path": path, "lines": lines[:MAX_DIFF_LINES]})
    return {
        "from_version": from_row.version,
        "to_version": to_row.version,
        "added": added,
        "removed": removed,
        "changed": changed,
        "diffs": diffs,
        "truncated": len(set(right) - set(left)) > MAX_FILES
        or len(set(left) - set(right)) > MAX_FILES
        or len(changed) > MAX_FILES,
    }

"""Idempotent GitHub labels and milestones for the issue-driven roadmap.

Run once per repository (and whenever the taxonomy changes):

    python scripts/setup_github.py

Type and status are orthogonal: `hold` is a STATUS, never a type.
"""

from __future__ import annotations

import subprocess
import sys

REPO = "PeteOlds/Brainstormer"

# name, colour, description
LABELS = [
    ("type:bug", "d73a4a", "Something isn't working"),
    ("type:enhancement", "a2eeef", "New feature or improvement"),
    ("type:task", "0075ca", "Maintenance, tooling or operational work"),
    ("type:question", "d876e3", "Clarification needed before work can start"),
    ("status:planned", "c5def5", "Accepted and queued"),
    ("status:in-progress", "fbca04", "Actively being worked on"),
    ("status:blocked", "b60205", "Blocked; blocker noted in the issue"),
    ("status:hold", "ededed", "Intentionally parked with a revival trigger"),
    ("status:deferred", "e4e669", "Parked with no active revival plan"),
    ("phase:R1", "c2e0c6", "R1 — Stabilisation and quality"),
    ("phase:R2", "c2e0c6", "R2 — User-visible bug sweep"),
    ("phase:R3", "c2e0c6", "R3 — Features"),
    ("phase:R4", "c2e0c6", "R4 — Platform follow-through"),
    ("phase:R5", "c2e0c6", "R5 — Agentic-ready code"),
    ("phase:R6", "c2e0c6", "R6 — Non-technical app path"),
    ("phase:R7", "c2e0c6", "R7 — Remove agentic gate stalls"),
    ("phase:R8", "c2e0c6", "R8 — Checkpoint isolation and agent hardening"),
    ("phase:R9", "c2e0c6", "R9 — First-install self-service"),
    ("phase:Backlog", "f1e05a", "No assigned phase yet"),
    ("phase:Deferred", "ededed", "Deferred / HOLD items"),
    ("priority:P0", "b60205", "Blocks the primary non-technical user goal"),
    ("priority:P1", "fbca04", "High impact"),
    ("priority:P2", "0e8a16", "Normal / optional"),
    (
        "design-required",
        "7057ff",
        "Needs docs/design/REQ.xxx-*.md before implementation",
    ),
    ("api-only-exemption", "5319e7", "D-13 exemption: API-only delivery accepted"),
    ("needs-scope", "d93f0b", "Description too vague to implement yet"),
    (
        "non-technical-impact",
        "1d76db",
        "Directly affects the Idea → working app journey",
    ),
]

MILESTONES = [
    "R1",
    "R2",
    "R3",
    "R4",
    "R5",
    "R6",
    "R7",
    "R8",
    "R9",
    "Backlog",
    "Deferred",
]


def _gh(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=check)


def _existing_labels() -> set[str]:
    out = _gh("label", "list", "--limit", "200", "--json", "name").stdout
    import json

    return {item["name"] for item in json.loads(out or "[]")}


def _existing_milestones() -> set[str]:
    out = _gh("api", f"repos/{REPO}/milestones", "--jq", ".[].title").stdout
    return set(out.splitlines())


def main() -> int:
    labels = _existing_labels()
    created = 0
    for name, colour, description in LABELS:
        if name in labels:
            continue
        _gh(
            "label",
            "create",
            name,
            "--color",
            colour,
            "--description",
            description,
        )
        created += 1
    print(f"Labels: {created} created, {len(LABELS) - created} already present.")

    milestones = _existing_milestones()
    m_created = 0
    for title in MILESTONES:
        if title in milestones:
            continue
        _gh("api", "-X", "POST", f"repos/{REPO}/milestones", "-f", f"title={title}")
        m_created += 1
    print(
        f"Milestones: {m_created} created, {len(MILESTONES) - m_created} already present."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

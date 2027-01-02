"""One-off, idempotent migration of outstanding roadmap rows to GitHub issues.

    python scripts/migrate_roadmap_to_issues.py

Re-running will not duplicate issues: existing issues are matched by their
`<LEGACY-ID> —` title prefix. Writes docs/roadmap-issue-map.json (ID -> #N).
Reserve IDs (REQ.159, BUG.199) are intentionally not turned into issues.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP_FILE = ROOT / "docs" / "roadmap-issue-map.json"
REPO = "PeteOlds/Brainstormer"

# id, title, type, status, phase, priority, extra labels, design file, body
INVENTORY: list[tuple[str, str, str, str, str, str, list[str], str | None, str]] = [
    (
        "RM-002",
        "Coverage ratchet to 85%",
        "task",
        "in-progress",
        "R1",
        "P2",
        [],
        None,
        "Gate restored to 75% with tests for release and supervision wrappers; the ratchet to 85% remains.",
    ),
    (
        "RM-004",
        "OpenCode attach-mode auth",
        "bug",
        "planned",
        "R4",
        "P1",
        ["non-technical-impact"],
        None,
        "Investigate and fix LAN attach-mode auth: `OPENCODE_PASSWORD`/server password from "
        "`~/.config/opencode/service.json` is rejected by the v2 CLI client. Replace the current "
        "Ollama workaround for SHIP/SCALE once verified.",
    ),
    (
        "RM-051",
        "Live Stripe billing loop",
        "task",
        "hold",
        "Deferred",
        "P2",
        [],
        None,
        "DEFERRED — design recorded only; no Stripe work planned now. Revival trigger: if paid "
        "billing is prioritised, map products/prices to entitlement keys, Checkout + Customer "
        "Portal + idempotent webhook grant -> gate -> revoke, metered usage, prepaid credits, "
        "dunning and NZD/GST invoices.",
    ),
    (
        "REQ.050",
        "Railway deployment adapter",
        "enhancement",
        "hold",
        "Deferred",
        "P2",
        [],
        None,
        "DEFERRED — design recorded only; no Railway work planned now. Revival trigger: if "
        "Railway deployment is adopted, add health-gated promotion, automatic rollback, "
        "backup-before-upgrade, expand/contract migrations and spend limits.",
    ),
    (
        "REQ.053",
        "GitHub deploy hardening",
        "task",
        "planned",
        "R4",
        "P2",
        [],
        None,
        "Optional hardening, not required for current PAT-based pushes. If enacted: replace "
        "per-instance PATs with short-lived App/OIDC credentials, add generated-repo CI "
        "workflows, gate pushes on `custom_deploy`, and record an immutable deploy audit row.",
    ),
    (
        "RM-040.1",
        "Default Guides",
        "enhancement",
        "hold",
        "Deferred",
        "P2",
        ["needs-scope"],
        None,
        "Site Administrator should be able to configure default Guides for each phase, applied "
        "across all instances and copied to all instances on first configuration. Previous "
        "description was truncated — clarify instance-admin scope before implementation.",
    ),
    (
        "RM050",
        "Updated README",
        "task",
        "hold",
        "Deferred",
        "P2",
        [],
        None,
        "HOLD — refresh README to match the current Flutter web app and deployment process.",
    ),
    (
        "BUG.010",
        "Spend/budget tab duplication",
        "bug",
        "hold",
        "Deferred",
        "P2",
        [],
        None,
        "If AI Provider Spend tab is different from AI Providers / Configure / Monthly budgets, "
        "remove the duplication. (Note: budget line was dropped from Spend tab in v0.96.0 — "
        "confirm whether anything remains before work starts.)",
    ),
    (
        "BUG.070",
        "System settings tile wording",
        "bug",
        "hold",
        "Deferred",
        "P2",
        [],
        None,
        'On the Admin Panel, update the System settings tile to read "System Settings Platform, '
        'location, build location".',
    ),
    (
        "REQ.073",
        "Guardrails",
        "enhancement",
        "planned",
        "Backlog",
        "P2",
        ["needs-scope"],
        None,
        'Placeholder row from the legacy roadmap ("Guardrails."). Define concrete scope — most '
        "guardrail scripts are already shipped; close as not planned if superseded.",
    ),
    (
        "BUG.115",
        "Review poor success in generating working apps",
        "bug",
        "in-progress",
        "Backlog",
        "P0",
        ["non-technical-impact"],
        None,
        "Measurement gate only: `scripts/build_funnel_report.py` computes `rolling_first_verify` "
        "over the 10 newest written builds (`--window`); close when >=10 new written builds reach "
        ">80% healthy on first verify. Current live: 6/10 = 60% (NOT MET).",
    ),
    (
        "REQ.130",
        "Tags on Ideas",
        "enhancement",
        "planned",
        "Backlog",
        "P2",
        ["design-required"],
        "docs/design/REQ.130-tags-on-ideas.md",
        "Many-to-many tags on Ideas: select from existing or create new; search by tag; group "
        "ideas by customer, forecasted release, priority, capability or any other dimension.",
    ),
    (
        "BUG.159",
        "Consistent button formatting",
        "bug",
        "hold",
        "Deferred",
        "P2",
        [],
        None,
        "Format of all buttons should be consistent — e.g. Reverify, tail logs, enable one-click "
        "run are not the same as the other buttons.",
    ),
    (
        "REQ.136",
        "AI-assisted prompt and job tuning",
        "enhancement",
        "hold",
        "Deferred",
        "P2",
        [],
        None,
        "Option for Instance Administrators to run an AI that assists tuning and setup of "
        "prompts and jobs (failed, optimal engine, rejection rates, too many similar results).",
    ),
    (
        "BUG.188",
        "Chat answer lost on IDEA-11892",
        "bug",
        "planned",
        "Backlog",
        "P1",
        ["non-technical-impact"],
        None,
        "Using Chat to ask AI a question on IDEA-11892 resulted in an answer being generated "
        "and then lost without a trace.",
    ),
    (
        "QST.001",
        "Clarify value question",
        "question",
        "planned",
        "Backlog",
        "P2",
        ["needs-scope"],
        None,
        'Legacy row contained only "What is the value of" — incomplete. Clarify the intended '
        "question with the user, or close as not planned.",
    ),
]


def _gh(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=check)


def existing_issue_numbers() -> dict[str, int]:
    proc = _gh(
        "issue",
        "list",
        "--state",
        "all",
        "--limit",
        "300",
        "--json",
        "number,title",
    )
    found: dict[str, int] = {}
    for issue in json.loads(proc.stdout or "[]"):
        title = issue.get("title", "")
        if " — " in title:
            found[title.split(" — ", 1)[0].strip()] = issue["number"]
    return found


def main() -> int:
    existing = existing_issue_numbers()
    mapping: dict[str, int] = {}
    created = 0
    for (
        legacy_id,
        title,
        kind,
        status,
        phase,
        priority,
        extra_labels,
        design_file,
        body,
    ) in INVENTORY:
        if legacy_id in existing:
            mapping[legacy_id] = existing[legacy_id]
            print(f"skip {legacy_id}: already #{existing[legacy_id]}")
            continue
        labels = [
            f"type:{kind}",
            f"status:{status}",
            f"phase:{phase}",
            f"priority:{priority}",
            *extra_labels,
        ]
        issue_body = (
            f"Legacy ID: `{legacy_id}`\n\n"
            "## User impact / context\n\n" + body + "\n\n"
            "## Acceptance criteria\n\n- [ ]\n"
        )
        if design_file:
            issue_body += f"\n## Design file\n\n`{design_file}`\n"
        if status in ("hold", "deferred"):
            issue_body += (
                "\n## Hold reason / revival trigger\n\n"
                "See User impact / context above; do not start work until revived.\n"
            )
        proc = _gh(
            "issue",
            "create",
            "--title",
            f"{legacy_id} — {title}",
            "--body",
            issue_body,
            "--milestone",
            phase,
            *[arg for label in labels for arg in ("--label", label)],
        )
        url = proc.stdout.strip()
        number = int(url.rstrip("/").rsplit("/", 1)[-1])
        mapping[legacy_id] = number
        created += 1
        print(f"created {legacy_id}: #{number}")
    MAP_FILE.write_text(json.dumps(mapping, indent=2, sort_keys=True) + "\n")
    print(f"Done: {created} created, {len(mapping)} mapped in {MAP_FILE}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

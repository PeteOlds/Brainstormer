"""Generate docs/ROADMAP.md from open GitHub issues (single source of truth).

    python scripts/generate_roadmap.py            # write the file
    python scripts/generate_roadmap.py --check    # fail if stale (CI)

Open issues titled `<LEGACY-ID> — <Title>` make up the phased tables. Shipped
work lives in docs/ReleaseNotes.md and GitHub Releases; standing decisions and
design principles stay in this file as static sections.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROADMAP = ROOT / "docs" / "ROADMAP.md"
VERSION_FILE = ROOT / "VERSION"
REPO = "PeteOlds/Brainstormer"
PHASE_ORDER = [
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
LEGACY_RE = re.compile(
    r"^((?:RM-?\d+(?:\.\d+)?|REQ\.\d+|BUG\.\d+|QST\.\d+))\s+—\s+(.+)$"
)

DESIGN_NOTES = """Guidance applied to both generated apps and brainstormer itself. These are standing principles, not work items; outstanding work is tracked in the tables above.

- **Small, single-purpose files** — roughly 150–300 lines where practical, with clear entry and exit points.
- **Organise by feature/domain slice** for generated apps; keep brainstormer's existing layer layout (see RM-058).
- **Typed contracts at boundaries** — schemas for LLM output, API payloads, DB records and UI props; derived run instructions, never model prose.
- **Pure logic separate from side effects** — network, file I/O, DB and global state stay at the edges.
- **Fast automated checks** — lint, typecheck, unit tests, manifest lint; quick feedback lets the model self-correct.
- **Concise `AGENTS.md`** in both targets; no repetition of conventions in every prompt.
- **Plan separately from implementation** — read-only planning first, fresh sessions per task, small commits on a branch.
- **Right-size context** — match context window and model to hardware; scope prompts to one slice, name target files, state inputs/outputs/invariants, anchor on an existing pattern, and require a plan before multi-file edits.
- **`main` is an always-working sanctuary** — no direct commits or pushes; every change arrives through a PR with passing checks.
- **One slice = one branch** — short-lived `feat/`, `fix/` or `agent/` branches, atomic commits at verified checkpoints, squash merge on green CI.
- **Isolate agent work with worktrees** — one directory per task, primary checkout stays stable for dev servers, DB and venv.
- **Drive sessions from GitHub Issues** — acceptance criteria in the issue, `Closes #N` in the PR, small diffs, stable tags before risky work."""

DECISIONS = """Standing decisions that constrain delivery (do not relitigate without cause). Historical context lives in git history and prior release notes.

- **D-01 Tenancy:** single database with `instance_id`; server-side scoping enforces access, Postgres RLS is a defence-in-depth failsafe.
- **D-02 Provisioning:** copy-on-create from the template instance for config only; never copy keys or content.
- **D-03 Tokens:** JWT `instance_id` remains optional for legacy compatibility until the Flutter client is the only client; treat unscoped traffic as legacy.
- **D-04 Lifecycle:** skip-level moves allowed, no gates; Archive is reversible (restore to prior stage) and read-only for secondary actions.
- **D-05 Providers:** LiteLLM-based routing; budgets refuse-fast by default with explicit queue/degrade options where configured.
- **D-06 Backups:** backup before upgrades and prove by restore; no silent auto-pruning. The accepted policy in `docs/backup-policy.md` sets daily/monthly retention, quarterly drills and RPO/RTO targets.
- **D-07 UI strategy:** retire legacy Jinja once Flutter parity is proven; avoid long-lived dual maintenance.
- **D-08 Integrations:** GitHub uses a per-instance PAT with direct push; Slack messaging is two-way.
- **D-09 Agentic builds:** generated apps ship a server-authored `AGENTS.md`, pass manifest lint, and derive run instructions in code; model prose never defines how to run a build.
- **D-10 Refactor strategy:** keep brainstormer's layer-based Flask layout; decompose oversized modules incrementally, never reorganise into feature folders.
- **D-11 GitHub flow:** `main` is protected and PR-only; work happens on short-lived issue-scoped branches in worktrees and lands via squash merge. The project Git rules override the global agent defaults.
- **D-12 Deployment safety:** deploy credentials are short-lived and per-instance, never baked into repos or images; data volumes stay outside deployed artefacts. Every upgrade requires a verified backup and restore, health-gated promotion, automatic rollback, and expand/contract migrations. Spend is capped with soft and hard limits.
- **D-13 UI completeness:** a feature is not done until the relevant user can use it through the app. API-only delivery is acceptable only when the item explicitly records an exemption."""


def fetch_issues() -> list[dict]:
    """Read open issues from GitHub; safe offline when gh is unavailable."""
    proc = subprocess.run(
        [
            "gh",
            "issue",
            "list",
            "--state",
            "open",
            "--limit",
            "200",
            "--json",
            "number,title,labels,milestone,body",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"gh issue list failed: {proc.stderr.strip()[:300]}")
    return json.loads(proc.stdout or "[]")


def _label_prefix(issue: dict, prefix: str) -> str:
    for label in issue.get("labels") or []:
        name = label.get("name", "") if isinstance(label, dict) else str(label)
        if name.startswith(prefix):
            return name[len(prefix) :]
    return "—"


def render(issues: list[dict]) -> str:
    version = VERSION_FILE.read_text().strip()
    rows: list[tuple[str, int, str, str, str, str, str]] = []
    for issue in issues:
        match = LEGACY_RE.match(issue.get("title", "").strip())
        if not match:
            continue
        legacy_id, title = match.group(1), match.group(2)
        milestone = (issue.get("milestone") or {}).get("title") or "Unphased"
        phase_label = _label_prefix(issue, "phase:")
        if milestone in PHASE_ORDER:
            phase = milestone
        elif phase_label in PHASE_ORDER:
            phase = phase_label
        else:
            phase = "Unphased"
        status = _label_prefix(issue, "status:")
        priority = _label_prefix(issue, "priority:")
        design = "—"
        body = issue.get("body") or ""
        design_match = re.search(r"docs/design/[A-Za-z0-9._-]+\.md", body)
        if design_match or "design-required" in [
            (l.get("name", "") if isinstance(l, dict) else str(l))
            for l in (issue.get("labels") or [])
        ]:
            design = design_match.group(0) if design_match else "required"
        rows.append(
            (phase, issue["number"], legacy_id, title, status, priority, design)
        )

    rows.sort(
        key=lambda r: (
            PHASE_ORDER.index(r[0]) if r[0] in PHASE_ORDER else len(PHASE_ORDER),
            r[2],
        )
    )

    lines = [
        "# Brainstormer — Roadmap",
        "",
        "**Generated from GitHub issues** by `scripts/generate_roadmap.py`. Do not hand-edit the table; open or close an issue instead. Shipped work is in [docs/ReleaseNotes.md](docs/ReleaseNotes.md) and GitHub Releases.",
        f"**Version:** {version} · [Open issues](https://github.com/{REPO}/issues)",
        "",
        "Spec baselines: `docs/Design.md`, `Guardrail.md`. Standing decisions: see **Decisions** below.",
        "",
        "## How to use this roadmap",
        "",
        "- **One item = one GitHub issue** titled `<ID> — Short title`, with type/status/phase/priority labels and a milestone.",
        "- **One slice = one branch = one PR** with `Closes #N`; squash merge on green CI closes the issue automatically.",
        '- **Status is orthogonal to type.** `status:hold` means intentionally parked with a revival trigger; abandon with `gh issue close N --reason "not planned"` rather than leaving it on hold.',
        "- **Design record:** a requirement touching schema/migrations, a new screen or a cross-cutting flow gets `docs/design/REQ.xxx-<slug>.md` *before* implementation (template: `docs/design/README.md`) and the `design-required` label.",
        "- **UI completeness (D-13):** an item is not done until usable in the app; API-only delivery needs an explicit `api-only-exemption` label.",
        "- **ID reserves** are recorded below and never reused; run `python scripts/setup_github.py` to keep labels/milestones in sync.",
        "",
        "## Outstanding work by phase",
        "",
        "| Phase | Issue | ID | Title | Status | Priority | Design |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for phase, number, legacy_id, title, status, priority, design in rows:
        lines.append(
            f"| {phase} | [#{number}](https://github.com/{REPO}/issues/{number}) "
            f"| {legacy_id} | {title} | {status} | {priority} | {design} |"
        )
    if not rows:
        lines.append("| — | — | — | _No open issues_ | — | — | — |")
    lines += [
        "",
        "## ID reserve register",
        "",
        "| Next REQ | Next BUG |",
        "| --- | --- |",
        "| REQ.159 | BUG.199 |",
        "",
        "## Agentic-readiness design notes",
        "",
        DESIGN_NOTES,
        "",
        "## Decisions",
        "",
        DECISIONS,
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="fail if the file is stale"
    )
    args = parser.parse_args(argv)
    content = render(fetch_issues())
    if args.check:
        current = ROADMAP.read_text() if ROADMAP.is_file() else ""
        if current != content:
            print("Stale docs/ROADMAP.md — run `python scripts/generate_roadmap.py`.")
            return 1
        print("Roadmap OK: matches open GitHub issues.")
        return 0
    ROADMAP.write_text(content)
    print(f"Wrote {ROADMAP} from open GitHub issues.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

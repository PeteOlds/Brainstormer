"""CI guardrail: PRs link issues, issues are labelled, designs exist.

    python scripts/check_issue_traceability.py          # check all open issues
    python scripts/check_issue_traceability.py --pr N   # also check PR #N body

Uses `gh` with the GitHub Actions GITHUB_TOKEN/GH_TOKEN environment.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEGACY_RE = re.compile(r"^((?:RM-?\d+(?:\.\d+)?|REQ\.\d+|BUG\.\d+|QST\.\d+))\s+—")
PREFIXES = ("type:", "status:", "priority:")
CLOSES_RE = re.compile(r"(?:Closes|Fixes|Resolves)\s+#(\d+)", re.I)
REFS_RE = re.compile(r"\bRefs\s+#(\d+)", re.I)


def _gh(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=check)


def _label_names(issue: dict) -> list[str]:
    return [
        (l.get("name", "") if isinstance(l, dict) else str(l))
        for l in (issue.get("labels") or [])
    ]


def check_issues() -> list[str]:
    proc = _gh(
        "issue",
        "list",
        "--state",
        "open",
        "--limit",
        "300",
        "--json",
        "number,title,labels,body",
    )
    if proc.returncode != 0:
        return [f"gh issue list failed: {proc.stderr.strip()[:200]}"]
    issues = json.loads(proc.stdout or "[]")
    errors: list[str] = []
    seen_ids: dict[str, int] = {}
    for issue in issues:
        num = issue["number"]
        title = issue.get("title", "")
        match = LEGACY_RE.match(title)
        if match:
            legacy_id = match.group(1)
            if legacy_id in seen_ids:
                errors.append(
                    f"Duplicate legacy ID {legacy_id} in #{seen_ids[legacy_id]} and #{num}"
                )
            seen_ids[legacy_id] = num
        labels = _label_names(issue)
        for prefix in PREFIXES:
            count = sum(1 for name in labels if name.startswith(prefix))
            if count != 1:
                errors.append(
                    f"#{num} must have exactly one `{prefix}*` label (found {count})"
                )
        if "design-required" in labels:
            body = issue.get("body") or ""
            found = re.search(r"docs/design/[A-Za-z0-9._-]+\.md", body)
            if not found:
                errors.append(
                    f"#{num} has design-required but no docs/design/*.md link in its body"
                )
            elif (
                "status:in-progress" in labels and not (ROOT / found.group(0)).is_file()
            ):
                # Design-before-implementation: planned issues may name their
                # future design file; it must exist before work starts.
                errors.append(
                    f"#{num} is in-progress but links missing design file {found.group(0)}"
                )
    return errors


def check_pr(number: int) -> list[str]:
    proc = _gh("pr", "view", str(number), "--json", "body")
    if proc.returncode != 0:
        return [f"gh pr view {number} failed: {proc.stderr.strip()[:200]}"]
    body = json.loads(proc.stdout or "{}").get("body") or ""
    closes = CLOSES_RE.findall(body)
    refs = REFS_RE.findall(body)
    if not closes and not refs:
        return [f"PR #{number} needs `Closes #N` (or `Refs #N` for docs-only PRs)"]
    errors: list[str] = []
    for ref in closes + refs:
        check = _gh("issue", "view", ref, "--json", "state", check=False)
        if check.returncode != 0:
            errors.append(f"PR #{number} references missing issue #{ref}")
        else:
            state = json.loads(check.stdout or "{}").get("state")
            if state != "OPEN":
                errors.append(
                    f"PR #{number} references issue #{ref} which is {state}, not OPEN"
                )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pr", type=int, help="Also validate a PR body")
    args = parser.parse_args(argv)
    errors = check_issues()
    if args.pr is not None:
        errors += check_pr(args.pr)
    if errors:
        print("Issue traceability FAILED:")
        for err in errors:
            print(f" - {err}")
        return 1
    print("Issue traceability OK.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

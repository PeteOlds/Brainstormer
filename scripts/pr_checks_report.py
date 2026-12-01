"""Print PR check status and annotations in the GitHub UI style.

Uses the authenticated `gh` CLI, so it needs no extra Python dependencies:

    python scripts/pr_checks_report.py            # current branch's PR
    python scripts/pr_checks_report.py 98         # explicit PR
    python scripts/pr_checks_report.py --sha HEAD # checks for a commit
"""

from __future__ import annotations

import argparse
import json
import subprocess
from datetime import datetime, timezone
from typing import Any


def gh_json(endpoint: str) -> Any:
    out = subprocess.run(
        ["gh", "api", endpoint],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(out)


def _duration(run: dict) -> str:
    started = run.get("started_at")
    completed = run.get("completed_at")
    if not started or not completed:
        return "pending"
    a = datetime.fromisoformat(started.replace("Z", "+00:00"))
    b = datetime.fromisoformat(completed.replace("Z", "+00:00"))
    seconds = max(0, int((b - a).total_seconds()))
    minutes, secs = divmod(seconds, 60)
    return f"{minutes} minute{'s' if minutes != 1 else ''} and {secs} second{'s' if secs != 1 else ''}"


def status_of(run: dict) -> str:
    conclusion = run.get("conclusion")
    if conclusion:
        return "Succeeded" if conclusion == "success" else "Failed"
    if run.get("status") == "in_progress":
        return "Running"
    return "Queued"


def is_failed(run: dict) -> bool:
    conclusion = run.get("conclusion")
    return conclusion not in (None, "success", "neutral", "skipped")


def format_report(runs: list[dict], annotations: dict[int, list[dict]]) -> str:
    lines = ["Status\tJob\tAnnotations", "-\t-\t-"]
    failed = []
    for run in runs:
        notes = annotations.get(run["id"], [])
        lines.append(
            f"{status_of(run)}\t{run['name']}\t{len(notes)}"
        )
        if is_failed(run):
            failed.append((run, notes))
    if not failed:
        return "\n".join(lines)

    lines.extend(["", "## Failed jobs", ""])
    for run, notes in failed:
        lines.append(f"### {run['name']} — {_duration(run)}")
        lines.append(f"View workflow run: {run.get('html_url', '')}")
        for note in notes:
            location = ""
            if note.get("path"):
                location = f" ({note['path']}"
                if note.get("start_line"):
                    location += f":{note['start_line']}"
                location += ")"
            lines.append(f"- {note.get('message', '')}{location}")
        lines.append("")
    return "\n".join(lines)


def resolve_sha(pr: int | None, sha: str | None) -> str:
    if sha:
        return sha
    if pr is None:
        try:
            out = subprocess.run(
                ["gh", "pr", "view", "--json", "number,headRefOid"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout
        except subprocess.CalledProcessError:
            out = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
            print(
                "No PR for the current branch; using HEAD. "
                "Pass a PR number or --sha to target another run."
            )
            return out
        data = json.loads(out)
        print(f"PR #{data['number']}")
        return data["headRefOid"]
    try:
        out = subprocess.run(
            ["gh", "pr", "view", str(pr), "--json", "headRefOid"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    except subprocess.CalledProcessError:
        raise SystemExit(f"No pull request #{pr} found in this repository.")
    return json.loads(out)["headRefOid"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pr", nargs="?", type=int, help="PR number")
    parser.add_argument("--sha", help="checks for a specific commit")
    args = parser.parse_args()

    repo = gh_json("repos/{owner}/{repo}")["full_name"]
    sha = resolve_sha(args.pr, args.sha)
    runs = gh_json(f"repos/{repo}/commits/{sha}/check-runs")["check_runs"]
    runs.sort(key=lambda r: r["name"])
    annotations = {
        run["id"]: gh_json(f"repos/{repo}/check-runs/{run['id']}/annotations")
        for run in runs
    }
    print(format_report(runs, annotations))


if __name__ == "__main__":
    main()

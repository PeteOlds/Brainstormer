"""Build funnel report (BUG.115, measure-first).

Read-only report over BUILD_CODE history: run outcomes by provider /
model, failure taxonomy, preview → written funnel, written-build
verification presence, managed-app states, and test outcomes for
written ideas. Run inside the web container (DATABASE_URL → Postgres):

    python scripts/build_funnel_report.py [--days 30] [--window 10] [--json] [--idea IDEA-4794]

The taxonomy buckets below are the BUG.115 investigation categories;
keep them in sync with the failure strings the pipeline actually emits.
"""

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app  # noqa: E402
from app.extensions import db  # noqa: E402
from app.models import Idea, ManagedApp, PromptRun, SecondaryActionResult  # noqa: E402
from app.models.idea_test import IdeaTest  # noqa: E402
from app.models.types import ensure_aware  # noqa: E402


def failure_category(error: str) -> str:
    """Bucket one BUILD_CODE run error (BUG.115 taxonomy)."""
    text = error or ""
    low = text.lower()
    if "opencode" in low or "ProviderError" in text:
        return "provider/opencode env"
    if "timed out" in low or "Timeout" in text or "SoftTimeLimit" in text:
        return "timeout"
    if "TODO/FIXME/placeholder" in text:
        return "lint: placeholder"
    if "rejected" in low:
        return "lint: other"
    if "Validation" in text or "validation error" in low:
        return "validation"
    if "no runnable" in low or "entry point" in low:
        return "no runnable entrypoint"
    if "no pending preview" in low:
        return "confirm without preview"
    if "Errno 13" in text or "Permission denied" in text:
        return "write permission"
    if "unknown build target" in low or "unknown supervised" in low:
        return "target/state"
    if "worker restarted" in low or "orphaned" in low:
        return "worker restart orphan"
    if "enum" in low or "DataError" in text:
        return "db/enum"
    if "not installed" in low or "was not found" in low:
        return "provider env missing"
    return text[:60] or "(no message)"


def _status(run) -> str:
    return str(run.status).split(".")[-1]


FIRST_VERIFY_GATE_PCT = 80.0


def _verification_state(row) -> str:
    """Verification outcome recorded on a written BUILD_CODE version."""
    data = row.result_data or {}
    verification = data.get("verification")
    if isinstance(verification, dict) and verification.get("state"):
        return str(verification["state"])
    if data.get("verification_status") or data.get("boot_status"):
        return "recorded"
    return "none"


def _execute_sort_key(row):
    value = getattr(row, "executed_at", None)
    if value is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    return ensure_aware(value)


def rolling_first_verify(written: list, window: int = 10) -> dict:
    """BUG.115 gate: first-verify boot rate over the latest N written builds.

    Each written BUILD_CODE version carries the verification recorded for
    that exact version (``result_data.verification.state``); ``healthy``
    means it booted on first verify. Versions with ``none``/``pending``/
    ``starting`` count as not booting. The gate requires a full window and
    >80% healthy.
    """
    latest = sorted(written, key=_execute_sort_key, reverse=True)[:window]
    samples = []
    for row in latest:
        executed = getattr(row, "executed_at", None)
        samples.append(
            {
                "reference_code": (
                    getattr(getattr(row, "idea", None), "reference_code", None)
                    or str(getattr(row, "idea_id", ""))
                ),
                "executed_at": (
                    ensure_aware(executed).isoformat() if executed is not None else None
                ),
                "state": _verification_state(row),
            }
        )
    total = len(samples)
    healthy = sum(1 for s in samples if s["state"] == "healthy")
    rate = round(healthy / total * 100, 1) if total else None
    return {
        "window": window,
        "total": total,
        "healthy": healthy,
        "rate_pct": rate,
        "gate_pct": FIRST_VERIFY_GATE_PCT,
        "gate_met": total >= window
        and rate is not None
        and rate > FIRST_VERIFY_GATE_PCT,
        "samples": samples,
    }


def collect_report(
    days: int | None = None, idea_ref: str | None = None, window: int = 10
) -> dict:
    """Assemble the funnel dict (also the integration-test entry point)."""
    from app.services.model_routing import role_for_action

    cutoff = (
        datetime.now(timezone.utc) - timedelta(days=days) if days is not None else None
    )
    idea = Idea.query.filter_by(reference_code=idea_ref).first() if idea_ref else None
    all_q = PromptRun.query
    if cutoff is not None:
        all_q = all_q.filter(PromptRun.created_at >= cutoff)
    all_runs = all_q.all()
    if idea_ref:
        all_runs = [r for r in all_runs if idea and r.idea_id == idea.id]
    runs = [r for r in all_runs if r.action_type == "BUILD_CODE"]

    # REQ.134: duration/success per model role (code/analysis/chat/utility).
    role_stats: dict[str, dict] = {}
    for run in all_runs:
        role = role_for_action(run.action_type)
        slot = role_stats.setdefault(
            role,
            {
                "total": 0,
                "success": 0,
                "failed": 0,
                "duration_total": 0.0,
                "duration_count": 0,
            },
        )
        slot["total"] += 1
        status = _status(run)
        if status == "SUCCESS":
            slot["success"] += 1
        elif status == "FAILED":
            slot["failed"] += 1
        if run.duration_seconds is not None:
            slot["duration_total"] += float(run.duration_seconds)
            slot["duration_count"] += 1
    runs_by_role = {}
    for role, slot in role_stats.items():
        avg = (
            round(slot["duration_total"] / slot["duration_count"], 1)
            if slot["duration_count"]
            else None
        )
        runs_by_role[role] = {
            "total": slot["total"],
            "success": slot["success"],
            "failed": slot["failed"],
            "avg_seconds": avg,
        }

    failed = [r for r in runs if _status(r) == "FAILED"]
    by_provider: dict[str, dict] = {}
    for r in runs:
        slot = by_provider.setdefault(
            str(r.provider or "unknown"), {"success": 0, "total": 0}
        )
        slot["total"] += 1
        if _status(r) == "SUCCESS":
            slot["success"] += 1

    results = SecondaryActionResult.query.filter_by(action_type="BUILD_CODE").all()
    written = [r for r in results if (r.result_data or {}).get("written")]

    verification_by_state = Counter(_verification_state(r) for r in written)
    with_verification = sum(
        count
        for state, count in verification_by_state.items()
        if state not in ("none", "pending", "starting")
    )

    apps = ManagedApp.query.all()
    tests = IdeaTest.query.all()
    return {
        "runs_total": len(runs),
        "runs_by_status": dict(Counter(_status(r) for r in runs)),
        "runs_by_provider": by_provider,
        "runs_by_role": runs_by_role,
        "failure_categories": dict(
            Counter(
                failure_category(str(getattr(r, "error", None) or "")) for r in failed
            )
        ),
        "results_total": len(results),
        "written_total": len(written),
        "written_with_verification": with_verification,
        "written_verification_by_state": dict(verification_by_state),
        "rolling_first_verify": rolling_first_verify(written, window=window),
        "managed_apps_by_state": dict(Counter(a.state for a in apps)),
        "idea_tests_by_status": dict(Counter(t.status.value for t in tests)),
        "worst_ideas_by_failed_builds": [
            {"idea_id": str(k), "failed": v}
            for k, v in Counter(str(r.idea_id) for r in failed).most_common(5)
        ],
    }


def format_report(report: dict) -> str:
    lines = ["BUILD_CODE funnel report", "========================"]
    lines.append(f"Runs: {report['runs_total']} {report['runs_by_status']}")
    lines.append(f"Providers (success/total): {report['runs_by_provider']}")
    lines.append(f"By role: {report.get('runs_by_role', {})}")
    lines.append(f"Failure categories: {report['failure_categories']}")
    lines.append(
        f"Results: {report['results_total']} total, {report['written_total']} written, "
        f"{report['written_with_verification']} with recorded verification "
        f"(by state: {report.get('written_verification_by_state', {})})"
    )
    gate = report.get("rolling_first_verify")
    if gate:
        lines.append(
            f"Rolling first-verify boot (last {gate['window']} written): "
            f"{gate['healthy']}/{gate['total']} = {gate['rate_pct']}% "
            f"(gate >{gate['gate_pct']}%: {'MET' if gate['gate_met'] else 'NOT MET'})"
        )
        lines.append(
            "  samples: "
            + ", ".join(f"{s['reference_code']}={s['state']}" for s in gate["samples"])
        )
    lines.append(f"Managed apps by state: {report['managed_apps_by_state']}")
    lines.append(f"Idea tests by status: {report['idea_tests_by_status']}")
    lines.append(
        f"Worst ideas by failed builds: {report['worst_ideas_by_failed_builds']}"
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--days", type=int, default=None, help="Only last N days of runs"
    )
    parser.add_argument("--idea", help="Only this reference code (e.g. IDEA-4794)")
    parser.add_argument(
        "--window",
        type=int,
        default=10,
        help="Rolling first-verify window (BUG.115 gate; default 10)",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON")
    args = parser.parse_args()

    app = create_app(init_celery_app=False)
    with app.app_context():
        report = collect_report(days=args.days, idea_ref=args.idea, window=args.window)
        db.session.remove()
    print(json.dumps(report, indent=2) if args.json else format_report(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

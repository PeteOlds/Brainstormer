"""PR check report formatting (no GitHub calls in tests)."""

import subprocess
from unittest.mock import patch

from scripts.pr_checks_report import format_report, resolve_sha, status_of


def _run(name, conclusion, run_id=1):
    return {
        "id": run_id,
        "name": name,
        "conclusion": conclusion,
        "status": "completed",
        "html_url": "https://github.com/example/run",
        "started_at": "2026-12-01T00:00:00Z",
        "completed_at": "2026-12-01T00:09:53Z",
    }


def test_status_labels():
    assert status_of(_run("a", "success")) == "Succeeded"
    assert status_of(_run("b", "failure")) == "Failed"
    assert status_of({"status": "in_progress", "conclusion": None}) == "Running"


def test_all_green_report_is_a_table():
    report = format_report([_run("guardrails", "success")], {1: []})
    assert "Status\tJob\tAnnotations" in report
    assert "Succeeded\tguardrails\t0" in report
    assert "Failed jobs" not in report


def test_resolve_sha_falls_back_to_head_without_a_pr():
    def _run(cmd, **kwargs):
        if cmd[:2] == ["gh", "pr"]:
            raise subprocess.CalledProcessError(1, cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="abc123\n")

    with patch("scripts.pr_checks_report.subprocess.run", side_effect=_run):
        assert resolve_sha(None, None) == "abc123"


def test_resolve_sha_reports_unknown_pr():
    with patch(
        "scripts.pr_checks_report.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, ["gh"]),
    ):
        try:
            resolve_sha(999, None)
        except SystemExit as exc:
            assert "999" in str(exc)
        else:
            raise AssertionError("expected SystemExit")


def test_running_jobs_do_not_create_failed_section():
    runs = [
        {"id": 1, "name": "guardrails", "status": "in_progress", "conclusion": None}
    ]
    report = format_report(runs, {1: []})
    assert "Running\tguardrails\t0" in report
    assert "Failed jobs" not in report


def test_failed_report_includes_annotations_and_duration():
    runs = [_run("guardrails", "failure")]
    notes = [
        {
            "message": "FAILED tests/test_x.py::test_y",
            "path": "tests/test_x.py",
            "start_line": 12,
        }
    ]
    report = format_report(runs, {1: notes})
    assert "Failed\tguardrails\t1" in report
    assert "View workflow run: https://github.com/example/run" in report
    assert "9 minutes and 53 seconds" in report
    assert "tests/test_x.py:12" in report

"""PR check report formatting (no GitHub calls in tests)."""

from scripts.pr_checks_report import format_report, status_of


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

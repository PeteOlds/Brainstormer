"""One-click supervision for generated builds (Slice 1: start/stop).

start_managed_app runs the recorded spec (venv setup first, then the app)
as a supervised subprocess on this host. stop_managed_app signals the
process group — it must run on a worker because pids are
container-local (a kill from the web container could hit an unrelated
process). Status/tail stay in the routes (health-first, file-based).
"""

import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any

import structlog

from app.extensions import db
from app.models import ManagedApp
from app.tasks import BaseTask, celery

logger = structlog.get_logger()


def _now():
    return datetime.now(timezone.utc)


def _port_answering(port: int) -> bool:
    """True when a process already accepts TCP connections on ``port``."""
    import socket

    if not port:
        return False
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=0.5):
            return True
    except OSError:
        return False


@celery.task(
    base=BaseTask,
    bind=True,
    name="app.tasks.supervision_tasks.start_managed_app",
    max_retries=3,
    default_retry_delay=30,
    acks_late=True,
    reject_on_worker_lost=True,
)
def start_managed_app(self, app_id: str, run_id: str | None = None):
    """Bring one managed app up. Slow path (venv+pip+boot): generous
    limits, generous logging. All failures land on the row in plain
    language — the UI never has to interpret tracebacks."""
    from app.services.runner import RunnerError, get_runner

    try:
        row_id = uuid.UUID(str(app_id))
    except (ValueError, TypeError, AttributeError):
        logger.warning("supervise_bad_id", app_id=str(app_id)[:40])
        return
    app_row = db.session.get(ManagedApp, row_id)
    if app_row is None:
        logger.warning("supervise_missing", app_id=str(app_id)[:40])
        return
    import uuid as _uuid

    from app.models import PromptRun, PromptRunStatus

    run = None
    if run_id:
        try:
            run = db.session.get(PromptRun, _uuid.UUID(str(run_id)))
        except (ValueError, TypeError):
            run = None
    runner = get_runner()
    app_row.state = "starting"
    app_row.last_error = None
    if run is not None and run.status == PromptRunStatus.PENDING:
        run.mark_running()
    db.session.commit()

    def _fail(message: str):
        app_row.state = "failed"
        app_row.last_error = message
        app_row.stopped_at = _now()
        if run is not None:
            run.mark_failed(message)
        db.session.commit()
        logger.warning("supervise_failed", app_id=str(app_row.id), error=message[:200])

    spec = dict(app_row.spec or {})
    if not spec.get("run_argv"):
        _fail(
            "The recorded start command cannot be run safely — confirm the build again."
        )
        return
    if not spec.get("workdir"):
        spec["workdir"] = app_row.workdir
    if not spec.get("health_url"):
        spec["health_url"] = app_row.health_url
    if not spec.get("log_path"):
        _fail("No log file recorded for this app — press Start again after reloading.")
        return
    # BUG.143: an already-live process is a no-op. A busy port for a
    # stopped app is NOT a failure — the mandatory preflight below
    # allocates a free port and rewrites source/argv/URLs instead. The
    # old early "port in use — press Start again" check made that
    # preflight unreachable and falsely failed every app on port 5000.
    live = runner.status(app_row.pid, None)
    if live["state"] == "running" and live["pid"] == app_row.pid:
        app_row.state = "running"
        app_row.last_error = None
        if run is not None:
            run.mark_success()
        db.session.commit()
        return
    # BUG.132: validate the app's real port on EVERY start — the machine
    # may have new listeners since the build was written (Brainstormer
    # itself owns 8000). Derive the port from source/argv/spec, prefer a
    # free one, rewrite source + argv + health/open URLs, and never
    # launch into a known conflict.
    from app.services.build_service import (
        allocate_port,
        app_source_port,
        argv_port,
    )

    workdir = spec.get("workdir") or app_row.workdir or ""
    for url_key in ("health_url", "open_url"):
        if not spec.get(url_key) and getattr(app_row, url_key, None):
            spec[url_key] = getattr(app_row, url_key)
    entry = next(
        (
            a
            for a in (spec.get("run_argv") or [])
            if isinstance(a, str) and a.endswith(".py")
        ),
        None,
    )
    source_path = None
    source_text = ""
    if entry:
        source_path = entry if os.path.isabs(entry) else os.path.join(workdir, entry)
        try:
            with open(source_path, encoding="utf-8", errors="replace") as fh:
                source_text = fh.read()
        except OSError:
            source_path = None
    declared = (
        argv_port(spec.get("run_argv") or [])
        or app_source_port(source_text)
        or app_row.port
    )
    preferred = int(declared) if declared else int(app_row.port or 8000)
    new_port, changed = allocate_port(preferred)
    changed = bool(changed) or int(new_port) != preferred
    if changed:
        if source_path and declared == preferred:
            with open(source_path, "w", encoding="utf-8") as fh:
                fh.write(
                    re.sub(
                        r"(\bport\s*=\s*)" + str(preferred) + r"\b",
                        lambda m: m.group(1) + str(new_port),
                        source_text,
                    )
                )
        # BUG.144: `--port 5000` takes its value as the NEXT argument.
        # The previous rewrite replaced the `--port` flag itself and left
        # the old number behind (`flask run ... 5002 5000`).
        argv: list = []
        source_argv = list(spec.get("run_argv") or [])
        index = 0
        while index < len(source_argv):
            item = source_argv[index]
            text = str(item)
            if text in ("--port", "-p") and index + 1 < len(source_argv):
                argv.extend([text, str(new_port)])
                index += 2
                continue
            if re.match(r"--port=\d+$", text):
                argv.append(f"--port={new_port}")
            else:
                argv.append(item)
            index += 1
        spec["run_argv"] = argv
        for key in ("health_url", "open_url"):
            if spec.get(key):
                spec[key] = re.sub(
                    r":\d+(/|$)", f":{new_port}\\1", str(spec[key]), count=1
                )
        spec["port_note"] = (
            f"Port {preferred} was in use (Brainstormer or another "
            f"program); moved the app to {new_port}."
        )
        # Keep the human-readable command in step with the moved port so
        # the managed-app list does not show a stale --port value.
        command = app_row.command or ""
        if isinstance(command, str) and command:
            rewritten = re.sub(
                r"(--port[\s=]+)" + str(preferred) + r"\b",
                lambda m: m.group(1) + str(new_port),
                command,
            )
            rewritten = re.sub(
                r"(\bport\s*=\s*)" + str(preferred) + r"\b",
                lambda m: m.group(1) + str(new_port),
                rewritten,
            )
            if rewritten != command:
                app_row.command = rewritten
    app_row.port = new_port
    app_row.health_url = spec.get("health_url") or app_row.health_url
    app_row.open_url = spec.get("open_url") or app_row.open_url
    app_row.spec = spec
    db.session.commit()
    try:
        launched = runner.start(spec)
    except RunnerError as exc:
        _fail(str(exc))
        return
    except Exception as exc:  # never leak a traceback to the row
        _fail(f"Could not start the app: {exc}")
        return
    if run is not None:
        run.mark_success()
    app_row.pid = launched["pid"]
    spec = dict(app_row.spec or {})
    spec["pids"] = launched.get("pids") or [launched["pid"]]
    if launched.get("frontend_pid") is not None:
        spec["frontend_pid"] = launched["frontend_pid"]
    app_row.spec = spec
    app_row.state = "running"
    app_row.last_error = None
    app_row.started_at = _now()
    app_row.stopped_at = None
    db.session.commit()
    logger.info("supervise_started", app_id=str(app_row.id), pid=launched["pid"])


@celery.task(
    base=BaseTask,
    bind=True,
    name="app.tasks.supervision_tasks.stop_managed_app",
    max_retries=3,
    default_retry_delay=30,
    acks_late=True,
    reject_on_worker_lost=True,
)
def stop_managed_app(self, app_id: str, run_id: str | None = None):
    """Stop one managed app. Runs on a worker so the pid resolves in the
    spawner's PID namespace. Verifies the port went quiet afterwards."""
    from app.services.runner import get_runner, poll_health

    try:
        row_id = uuid.UUID(str(app_id))
    except (ValueError, TypeError, AttributeError):
        logger.warning("supervise_bad_id", app_id=str(app_id)[:40])
        return
    app_row = db.session.get(ManagedApp, row_id)
    if app_row is None:
        logger.warning("supervise_missing", app_id=str(app_id)[:40])
        return
    from app.models import PromptRun, PromptRunStatus

    run = None
    if run_id:
        try:
            run = db.session.get(PromptRun, uuid.UUID(str(run_id)))
        except (ValueError, TypeError):
            run = None
    runner = get_runner()
    if run is not None and run.status == PromptRunStatus.PENDING:
        run.mark_running()
        db.session.commit()
    pids = [app_row.pid]
    spec = app_row.spec or {}
    if spec.get("frontend_pid") is not None:
        pids.append(spec["frontend_pid"])
    for pid in spec.get("pids") or []:
        if pid not in pids:
            pids.append(pid)
    had_pid = any(pid is not None for pid in pids)
    for pid in pids:
        try:
            runner.stop(pid)
        except Exception as exc:  # stop never raises, but never trust that here
            logger.warning(
                "supervise_stop_error", app_id=str(app_id)[:40], error=str(exc)[:200]
            )
    app_row.state = "stopped"
    app_row.pid = None
    # Container pids are namespace-local and go stale when a worker is
    # recreated; clear them so Start can re-derive a live spec.
    if spec.get("frontend_pid") is not None or spec.get("pids"):
        app_row.spec = {**spec, "frontend_pid": None, "pids": []}
    app_row.stopped_at = _now()
    if poll_health(app_row.health_url) is True:
        app_row.state = "failed"
        port = app_row.port
        if had_pid:
            app_row.last_error = (
                f"The app did not shut down — port {port} is still answering "
                "after stopping its process group. Press Stop again, or stop "
                "the program using that port."
            )
        else:
            app_row.last_error = (
                f"Port {port} is still answering from a process outside this "
                "app's supervision (a leftover process on the host or another "
                "app). Press Start to move this app to a free port, or stop "
                "that program first."
            )
        if run is not None:
            run.mark_failed(app_row.last_error)
    else:
        if run is not None:
            run.mark_success()
    db.session.commit()
    logger.info("supervise_stopped", app_id=str(app_row.id), state=app_row.state)


_REPAIRABLE_FAILURE_KINDS = {
    "missing_module",
    "native_build_dep",
    "dependency_conflict",
    "missing_config",
    "bad_dependency",
    "sqlite_type",
}


def _maybe_queue_boot_repair(
    idea: Any, target: Any, version_row: Any, verification: dict
) -> None:
    """BUG.115 slice 3: one bounded auto-repair generation per failed
    version, fed the boot log. The repaired preview still needs a
    human confirm-write, so this cannot loop unattended."""
    try:
        if verification.get("repair_attempted"):
            return
        if verification.get("failure_kind") not in _REPAIRABLE_FAILURE_KINDS:
            return
        status = (
            idea.status.value if hasattr(idea.status, "value") else str(idea.status)
        )
        if status not in ("SHIP", "SCALE"):
            return
        verification["repair_attempted"] = True
        version_row.result_data = {
            **(version_row.result_data or {}),
            "verification": verification,
        }
        db.session.commit()
        feedback = str(
            verification.get("log_tail") or verification.get("message") or ""
        )[:4000]
        try:
            stage = int((version_row.result_data or {}).get("build_stage") or 1)
        except (TypeError, ValueError):
            stage = 1
        from app.services.idea_helpers import _enqueue_action

        _enqueue_action(
            idea,
            "BUILD_CODE",
            {
                "target_id": str(target.id),
                "build_stage": stage,
                "repair_feedback": feedback,
                "repair_failure_kind": verification.get("failure_kind"),
            },
            triggered_by="auto-repair",
        )
        logger.info(
            "boot_repair_queued",
            idea_id=str(idea.id),
            failure_kind=verification.get("failure_kind"),
        )
    except Exception:
        logger.exception("boot_repair_queue_failed", idea_id=str(idea.id))


@celery.task(
    base=BaseTask,
    bind=True,
    name="app.tasks.supervision_tasks.verify_build",
    max_retries=1,
    default_retry_delay=30,
    acks_late=True,
)
def verify_build(self: Any, idea_id: str, target_id: str) -> str:
    """Boot a written build, check its health, record the outcome.

    The verification result lives on the written BUILD_CODE version so it
    survives navigation and is tied to the exact files that were written.
    """
    from app.models import Idea, InstanceBuildTarget, SecondaryActionResult
    from app.services.instance_helpers import _spec_from_build_version
    from app.services.runner import poll_health

    try:
        idea = db.session.get(Idea, uuid.UUID(str(idea_id)))
        target = db.session.get(InstanceBuildTarget, uuid.UUID(str(target_id)))
    except (ValueError, TypeError, AttributeError):
        return "invalid"
    version_row = (
        SecondaryActionResult.query.filter_by(
            idea_id=idea.id if idea else None,
            action_type="BUILD_CODE",
            is_current=True,
        ).first()
        if idea is not None
        else None
    )
    if (
        idea is None
        or target is None
        or version_row is None
        or not (version_row.result_data or {}).get("written")
    ):
        logger.warning("verify_build_no_version", idea_id=str(idea_id)[:40])
        return "no-version"

    # BUG.115 slice 3: a re-verify must not lose the repair-attempted
    # flag (each run rewrites the verification dict from scratch).
    prior_repair_attempted = bool(
        ((version_row.result_data or {}).get("verification") or {}).get(
            "repair_attempted"
        )
    )
    verification = {
        "state": "starting",
        "message": "Starting the app for verification…",
        "log_tail": None,
        "checked_at": _now().isoformat(),
    }
    version_row.result_data = {
        **(version_row.result_data or {}),
        "verification": verification,
    }
    db.session.commit()

    try:
        spec, display, spec_err = _spec_from_build_version(
            version_row, target, idea.reference_code
        )
    except Exception as exc:  # BUG.115 slice 2: never strand "starting"
        spec, display, spec_err = None, "", f"Could not derive start command: {exc}"
    if spec_err:
        from app.services.verification_guide import classify_failure

        verification = {
            "state": "failed",
            "message": spec_err,
            "log_tail": None,
            "checked_at": _now().isoformat(),
            **({"repair_attempted": True} if prior_repair_attempted else {}),
        }
        verification.update(classify_failure(str(spec_err)))
        version_row.result_data = {
            **(version_row.result_data or {}),
            "verification": verification,
        }
        db.session.commit()
        try:
            from app.services.notifications import emit

            emit(
                idea.instance_id,
                "verification_failed",
                "idea",
                idea.id,
                {
                    "reference_code": idea.reference_code,
                    "failure_kind": verification.get("failure_kind"),
                    "message": str(spec_err)[:200],
                },
            )
        except Exception:
            logger.warning("verification_notify_failed", idea_id=str(idea.id))
        _maybe_queue_boot_repair(idea, target, version_row, verification)
        return "failed"

    # REQ.146: a generated JS frontend is not ready until its bundle
    # exists. Build it when Node is available; otherwise fail with the
    # exact manual step instead of a vague "no reachable screen route".
    from app.services.build_boot_checks import ensure_frontend_built

    frontend_ok, frontend_note = ensure_frontend_built(spec.get("workdir") or "")
    if not frontend_ok:
        from app.services.verification_guide import classify_failure

        verification = {
            "state": "failed",
            "message": frontend_note,
            "log_tail": None,
            "checked_at": _now().isoformat(),
            "screen_paths": [],
            **({"repair_attempted": True} if prior_repair_attempted else {}),
        }
        verification.update(classify_failure(frontend_note))
        version_row.result_data = {
            **(version_row.result_data or {}),
            "verification": verification,
        }
        db.session.commit()
        _maybe_queue_boot_repair(idea, target, version_row, verification)
        return "failed"

    app_row = ManagedApp.query.filter_by(idea_id=idea.id, target_id=target.id).first()
    created = app_row is None
    if created:
        app_row = ManagedApp(
            instance_id=idea.instance_id,
            idea_id=idea.id,
            target_id=target.id,
            state="stopped",
        )
        db.session.add(app_row)
    app_row.target_name = target.name
    app_row.build_version = version_row.version
    app_row.port = int((version_row.result_data or {}).get("port") or 0) or None
    app_row.workdir = spec["workdir"]
    app_row.command = display
    app_row.health_url = spec["health_url"]
    app_row.open_url = spec.get("open_url") or spec["health_url"]
    app_row.log_path = spec["log_path"]
    app_row.spec = spec
    db.session.commit()

    port_busy = _port_answering(app_row.port)
    try:
        start_managed_app.run(str(app_row.id), None)
    except Exception as exc:  # never leave the build marked as starting
        logger.warning("verify_build_start_error", error=str(exc)[:200])
    db.session.refresh(app_row)

    try:
        healthy = poll_health(app_row.health_url)
    except Exception:
        healthy = None
    # BUG.143: any 200 on the stored URL is not proof THIS app started —
    # two apps both recorded port 5000, so one failed to launch while the
    # other answered the health probe and verification falsely said
    # healthy. Require the managed app itself to be running.
    if app_row.state == "failed":
        healthy = False

    # REQ.145: a healthy root is still not proof the designed screen is
    # reachable. Probe the GET routes the runnable app uses to render UI.
    screen_paths: list[str] = []
    screen_problem: str | None = None
    if healthy is True:
        try:
            from app.services.build_manifest_checks import design_requires_ui
            from app.services.build_service import existing_repo_files
            from app.services.build_ui_paths import (
                designed_ui_paths,
                screen_probe_urls,
            )

            design_row = SecondaryActionResult.query.filter_by(
                idea_id=idea.id, action_type="DESIGN_DOC", is_current=True
            ).first()
            design = design_row.result_data if design_row is not None else None
            files = list((version_row.result_data or {}).get("files") or [])
            try:
                files += list(existing_repo_files(spec.get("workdir") or ""))
            except Exception:  # noqa: BLE001
                pass
            screen_paths = designed_ui_paths(
                files, design, workdir=spec.get("workdir") or ""
            )
            if design_requires_ui(design) and not screen_paths:
                screen_problem = (
                    "the Design describes screens but this build has no "
                    "reachable screen route"
                )
            from app.services.runner import probe_screen

            base_url = app_row.open_url or app_row.health_url
            for url in screen_probe_urls(base_url, screen_paths):
                if not probe_screen(url):
                    screen_problem = f"designed screen did not respond at {url}"
                    break
        except Exception as exc:  # noqa: BLE001
            logger.warning("screen_probe_error", error=str(exc)[:200])
    if screen_problem is not None:
        healthy = False

    state = "healthy" if healthy is True else "failed"
    # REQ.146: a stale process holding the port looks like a failed app.
    port_problem = (
        f"port {app_row.port} is already in use by another process — "
        "stop it or relocate the app before Re-verify"
        if port_busy and app_row.state == "failed" and screen_problem is None
        else None
    )
    message = (
        "App started and answered its health check."
        if healthy is True
        else (
            port_problem
            or screen_problem
            or (
                app_row.last_error
                if app_row.state == "failed" and app_row.last_error
                else "The app did not answer its health check."
            )
        )
    )
    log_tail = ""
    try:
        with open(app_row.log_path, encoding="utf-8", errors="replace") as fh:
            log_tail = fh.read()[-2000:]
    except OSError:
        pass
    verification = {
        "state": state,
        "message": message,
        "log_tail": log_tail,
        "checked_at": _now().isoformat(),
        "screen_paths": screen_paths,
        **({"repair_attempted": True} if prior_repair_attempted else {}),
    }
    if state == "failed":
        from app.services.verification_guide import classify_failure

        verification.update(classify_failure(str(message), log_tail))
    version_row.result_data = {
        **(version_row.result_data or {}),
        "verification": verification,
    }
    db.session.commit()
    logger.info("build_verified", idea_id=str(idea.id), state=state)
    if state == "failed":
        try:
            from app.services.notifications import emit

            emit(
                idea.instance_id,
                "verification_failed",
                "idea",
                idea.id,
                {
                    "reference_code": idea.reference_code,
                    "failure_kind": verification.get("failure_kind"),
                    "message": str(message)[:200],
                },
            )
        except Exception:
            logger.warning("verification_notify_failed", idea_id=str(idea.id))
        _maybe_queue_boot_repair(idea, target, version_row, verification)
    if state == "healthy":
        # REQ.152: tag the healthy tree so failures can roll back to it.
        from app.services.build_git import tag_verified, verified_tag_name

        safe_root = None
        try:
            from app.services.build_service import resolve_target

            safe_root = resolve_target(target)
        except Exception:
            logger.warning("build_tag_invalid_root", target_id=str(target.id))
        if safe_root:
            tid = str(target.id)
            tag_verified(safe_root, version_row.version or 1, target_id=tid)
            verification["last_verified"] = verified_tag_name(safe_root, target_id=tid)
            version_row.result_data = {
                **(version_row.result_data or {}),
                "verification": verification,
            }
            db.session.commit()
        # BUG.122: tests are seeded on write but were only ever run when a
        # user pressed Run. Enqueue exactly one auto run per written
        # version, so the Test tab fills in without manual action.
        try:
            from app.models import TestRun
            from app.models.types import ensure_aware
            from app.tasks.test_tasks import run_idea_tests

            already = TestRun.query.filter_by(
                idea_id=idea.id,
                triggered_by="auto-verify",
                build_version_id=version_row.id,
            ).count()
            # Legacy auto-verify rows have no build_version_id; honour one
            # whose started_at is newer than this written version.
            legacy = TestRun.query.filter(
                TestRun.idea_id == idea.id,
                TestRun.triggered_by == "auto-verify",
                TestRun.build_version_id.is_(None),
            ).all()
            written_at = ensure_aware(version_row.executed_at)
            legacy_covers = any(
                r.started_at is None or ensure_aware(r.started_at) >= written_at
                for r in legacy
            )
            if already == 0 and not legacy_covers:
                run_idea_tests.apply_async(
                    args=[str(idea.id), []],
                    kwargs={
                        "triggered_by": "auto-verify",
                        "build_version_id": str(version_row.id),
                    },
                    queue="default",
                )
                verification["auto_tests_queued"] = True
                version_row.result_data = {
                    **(version_row.result_data or {}),
                    "verification": verification,
                }
                db.session.commit()
                logger.info(
                    "auto_tests_queued",
                    idea_id=str(idea.id),
                    build_version_id=str(version_row.id),
                )
        except Exception:
            logger.exception("auto_tests_enqueue_failed", idea_id=str(idea.id))
    return state

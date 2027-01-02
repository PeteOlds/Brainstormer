import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import structlog
from celery.exceptions import Retry, SoftTimeLimitExceeded
from pydantic import ValidationError

from app.extensions import db
from app.models import Idea, IdeaStatus, PromptConfig, SecondaryActionResult
from app.schemas.ollama_schemas import validate_ollama_output
from app.services.build_runtime import (
    _allocate_build_port,
    _derive_runbook,
    _ensure_requirements,
    _extract_runtime_info,
    _host_network_ip,
    _infer_entry_command,
    _inject_root_route,
    _merge_files,
    _pretty_cmd,
    _rewrite_compose_host_port,
    _rewrite_source_port,
)
from app.services.internal_prompts import get_internal_prompt
from app.services.ollama_client import OllamaClient, OllamaError
from app.services.prompt_templates import get_base_prompt, get_prompt_template
from app.tasks import BaseTask, celery, enqueue_generation
from app.utils.crypto import decrypt

logger = structlog.get_logger()
SECONDARY_SOFT_TIME_LIMIT = int(os.environ.get("SECONDARY_SOFT_TIME_LIMIT", "1800"))
SECONDARY_TIME_LIMIT = int(os.environ.get("SECONDARY_TIME_LIMIT", "1860"))
from app.services.task_helpers import (  # noqa: F401
    BUILD_STAGE_INSTRUCTIONS,
    _accumulate_answers,
    _answer_question,
    _drop_answered_questions,
    _generate_reference_code,
    _generation_options,
    _idea_pitch,
    _prompt_memory,
    build_stage_instruction,
)


class _AbortAction(Exception):
    """Run already marked failed inside; unwind without Celery retry."""


class _PipelineStepFailed(Exception):
    """A child step aborted before storing its result (full pipeline only)."""


def _raise_if_pipeline(run_id: str | None, message: str) -> None:
    """A child called with no run of its own must not fail in silence.

    UI-triggered actions pass their own ``run_id`` and record the failure
    there. The full pipeline calls children with ``run_id=None``, so without
    this the parent would mark the whole run SUCCESS after a skipped step.
    """
    if not run_id:
        raise _PipelineStepFailed(str(message))


def _required_json_keys_skeleton(action_type: str) -> str:
    """BUG.164: compact required-key map for the strict validation retry.

    Local models occasionally answer ``{}`` to a schema prompt. Showing
    only the Pydantic error text is not enough — the retry prompt also
    spells out every key that must be present.
    """
    from app.schemas.ollama_schemas import _ACTION_SCHEMAS

    schema = _ACTION_SCHEMAS.get(action_type)
    if schema is None:
        return ""
    fields = getattr(schema, "model_fields", {})
    return json.dumps({key: "" for key in fields})


def _record_failure(
    run_id: str | None, error, error_category: str | None = None
) -> None:
    """Mark a run FAILED even if the session was poisoned by a failed flush.

    A failed flush (e.g. duplicate reference_code) puts the session into a
    state where any further commit raises PendingRollbackError. Rolling back
    first lets mark_failed persist instead of orphaning the run as RUNNING.

    Pass the exception object (not str): exceptions with empty messages
    (e.g. httpx ConnectTimeout) otherwise record a useless "Unknown error".
    Include Ollama response body if available for diagnosis.
    ``error_category`` (REQ.144) lets a pipeline step copy the child's
    category onto the parent instead of re-deriving it from the text.
    """
    from app.models import PromptRun

    if isinstance(error, BaseException):
        text = (
            f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
        )
        # Include Ollama response body if available
        if isinstance(error, OllamaError) and error.response_body:
            text += f" | Body: {error.response_body[:500]}"
    else:
        text = str(error) if error else "Unknown error"
    if not run_id:
        # A full-pipeline child has no run row of its own. Log the reason so
        # the failure is diagnosable even before the parent run is marked.
        logger.warning("action_failure_without_run", error=text)
    db.session.rollback()
    run = None
    if run_id:
        try:
            run = db.session.get(PromptRun, uuid.UUID(str(run_id)))
        except (ValueError, TypeError):
            run = None
    if run is not None:
        run.mark_failed(text, error_category=error_category)
        db.session.commit()


def max_build_lint_retries(provider: str | None) -> int:
    """Bounded lint regeneration budget (1 for slow OpenCode, 2 otherwise)."""
    return 1 if str(provider or "").lower() == "opencode" else 2


def check_scaffold_file_cap(app_file_count: int) -> None:
    """BUG.195: model files plus required scaffold must fit BUILD_MAX_FILES."""
    from app.schemas.ollama_schemas import BUILD_MAX_FILES
    from app.services.build_manifest_checks import BuildManifestError
    from app.services.build_opencode_config import SCAFFOLD_FILES

    reserved = len(SCAFFOLD_FILES) + 1  # AGENTS.md + deterministic guardrails
    if app_file_count + reserved > BUILD_MAX_FILES:
        raise BuildManifestError(
            f"too many app files ({app_file_count}); "
            f"maximum is {BUILD_MAX_FILES - reserved} after "
            "required guardrail files — combine or omit files"
        )


def _audit_fail_open(idea, extra_context, run_id, model, provider, reason):
    """REQ.151 / REQ.156: surface audit config/provider failure honestly.

    Never mark a failed audit as SUCCESS; record ``verdict=unavailable`` on
    the preview and FAILED on the audit PromptRun so the UI offers a retry.
    """
    from app.models import PromptRun, SecondaryActionResult

    db.session.rollback()
    note = f"Audit check did not run: {str(reason)[:220]}"
    logger.warning("build_audit_fail_open", idea_id=str(idea.id), error=note)
    preview_id = (extra_context or {}).get("preview_id")
    try:
        preview = (
            db.session.get(SecondaryActionResult, uuid.UUID(str(preview_id)))
            if preview_id
            else SecondaryActionResult.query.filter_by(
                idea_id=idea.id, action_type="BUILD_CODE", is_current=True
            ).first()
        )
        if preview is not None:
            from app.services.build_audit import store_audit_findings

            store_audit_findings(
                preview,
                {
                    "verdict": "unavailable",
                    "regressions": [],
                    "hazards": [],
                    "test_gaps": [],
                    "summary": note,
                },
                model,
                provider,
            )
    except Exception:
        logger.warning("build_audit_fail_open_store_failed", idea_id=str(idea.id))
    if run_id:
        try:
            run = db.session.get(PromptRun, uuid.UUID(str(run_id)))
            if run is not None:
                run.mark_failed(note)
                db.session.commit()
        except Exception:
            db.session.rollback()
    return None


@celery.task(
    bind=True,
    base=BaseTask,
    name="app.tasks.ollama_tasks.generate_idea",
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
    max_retries=3,
)
def generate_idea(
    self,
    prompt_config_id: str,
    run_id: str | None = None,
    instance_id: str | None = None,
):
    """Generate an idea from a prompt configuration.

    instance_id scopes the run to one instance: the prompt must belong to
    it, and the run, idea and follow-on rows inherit it. None keeps the
    legacy unscoped behaviour.
    """
    from app.models import PromptRun

    def _get_run():
        if not run_id:
            return None
        try:
            return db.session.get(PromptRun, uuid.UUID(str(run_id)))
        except (ValueError, TypeError):
            return None

    prompt_config = PromptConfig.query.get(prompt_config_id)
    if not prompt_config or not prompt_config.is_active:
        logger.warning(
            "prompt_not_found_or_inactive", prompt_config_id=prompt_config_id
        )
        run = _get_run()
        if run is not None:
            run.mark_failed("Prompt not found or inactive")
            db.session.commit()
        return
    if (
        instance_id is not None
        and prompt_config.instance_id is not None
        and str(prompt_config.instance_id) != str(instance_id)
    ):
        logger.warning(
            "prompt_instance_mismatch",
            prompt_config_id=prompt_config_id,
            instance_id=instance_id,
        )
        run = _get_run()
        if run is not None:
            run.mark_failed("Prompt belongs to another instance")
            db.session.commit()
        return
    run = _get_run()
    if (
        run is not None
        and run.instance_id is None
        and prompt_config.instance_id is not None
    ):
        run.instance_id = prompt_config.instance_id

    if run is not None:
        run.mark_running()
        db.session.commit()

    def _final_attempt():
        max_retries = self.max_retries if self.max_retries is not None else 0
        return self.request.retries >= max_retries

    client = OllamaClient(timeout=600.0)
    model = prompt_config.model_name
    provider = (prompt_config.provider or "ollama").lower()
    # Spark stage config wins over the prompt; absent rows change nothing.
    from app.models import resolve_stage as _resolve_stage

    spark_cfg = _resolve_stage(prompt_config.instance_id, "SPARK")
    if spark_cfg.get("model_name"):
        model = spark_cfg["model_name"]
    if spark_cfg.get("provider"):
        provider = spark_cfg["provider"].lower()
    hosted = provider != "ollama"
    logger.info(
        "ollama_task_start",
        task="generate_idea",
        base_url=None if hosted else client.base_url,
        model=model,
        provider=provider,
        prompt_id=prompt_config_id,
    )

    # Pre-flight: verify model exists in this Ollama instance (local only;
    # hosted keys prove themselves at call time).
    if not hosted and not client.is_model_available(model):
        err_msg = f"Model '{model}' not installed at {client.base_url}"
        logger.error(
            "ollama_model_missing",
            base_url=client.base_url,
            model=model,
            prompt_id=prompt_config_id,
        )
        run = _get_run()
        if run is not None:
            run.mark_failed(err_msg)
            db.session.commit()
        return

    try:
        # Render prompt
        base_prompt = get_base_prompt()
        refine_template = get_prompt_template("REFINE")
        user_prompt = refine_template.render(
            ORIGINAL_IDEA_CONTENT=""
        )  # Initial generation has no original idea

        # For initial generation, we use a different prompt.
        # The admin's prompt_body is the theme: without it every prompt
        # generates generic ideas (the body used to be silently ignored).
        from app.services.prompt_templates import PromptTemplate

        initial_prompt = PromptTemplate("initial")
        avoid, explore = _prompt_memory(prompt_config)
        prompt_text = initial_prompt.render(
            PROMPT_CONTEXT=prompt_config.prompt_body or "",
            MEMORY_AVOID=avoid,
            MEMORY_EXPLORE=explore,
        )

        # Hosted providers route via LiteLLM (budget gates, spend log);
        # Ollama keeps the exact legacy call sequence.
        if hosted:
            from types import SimpleNamespace

            from app.services.llm_backends import (
                BudgetExhausted,
                ProviderError,
                generate_for_prompt,
            )

            options = _generation_options(prompt_config, spark_cfg)
            route = SimpleNamespace(
                provider=provider,
                model_name=model,
                instance_id=prompt_config.instance_id,
            )
            try:
                result = generate_for_prompt(
                    route,
                    prompt_text,
                    system=base_prompt,
                    options=options,
                    keep_alive=prompt_config.keep_alive or "2h",
                    timeout=600.0,
                    run_id=str(run.id) if run is not None else None,
                )
            except BudgetExhausted as e:
                # Queue cutoff: explicit per-instance choice to retry later
                # (visible countdown) instead of failing the run.
                retry_after = getattr(e, "retry_after", None)
                if retry_after and not _final_attempt():
                    logger.info(
                        "ai_budget_queued",
                        prompt_id=prompt_config_id,
                        retry_after=retry_after,
                    )
                    raise self.retry(exc=e, countdown=retry_after)
                logger.error("ai_budget_exhausted", prompt_id=prompt_config_id)
                run = _get_run()
                if run is not None:
                    run.mark_failed(str(e))
                    db.session.commit()
                return
            except ProviderError as e:
                if not e.retryable:
                    run = _get_run()
                    if run is not None:
                        run.mark_failed(str(e))
                        db.session.commit()
                    return
                raise
            raw_text = result.text
        else:
            # Call Ollama with the prompt's generation params.
            try:
                response = client.generate_sync(
                    model=model,
                    prompt=prompt_text,
                    system=base_prompt,
                    format="json",
                    options=_generation_options(prompt_config, spark_cfg),
                    keep_alive=prompt_config.keep_alive or "2h",
                )
            except OllamaError as e:
                logger.error(
                    "ollama_generate_failed",
                    base_url=client.base_url,
                    model=model,
                    status=e.status_code,
                    body=e.response_body,
                )
                raise
            # Local generations: Ollama reports token usage in the response
            # body; log a zero-cost spend row so local usage reaches the
            # ledger (per-idea / per-release / per-model breakdowns).
            from app.services.llm_backends import record_spend

            record_spend(
                prompt_config.instance_id,
                None,
                provider,
                model,
                int(response.get("prompt_eval_count") or 0),
                int(response.get("eval_count") or 0),
                0,
                run_id=str(run.id) if run is not None else None,
            )
            raw_text = response["response"]

        # Validate response
        structured = validate_ollama_output("REFINE", raw_text)

        # Create idea
        idea = Idea(
            reference_code=_generate_reference_code(),
            prompt_title=prompt_config.title,
            raw_content=raw_text,
            structured_content=structured.model_dump(),
            prompt_config_id=prompt_config.id,
            instance_id=prompt_config.instance_id,
            status="SPARK",
        )
        db.session.add(idea)

        # Update prompt config
        prompt_config.last_run_at = datetime.now(timezone.utc)
        if prompt_config.cron_expression:
            # TODO: Use croniter
            prompt_config.next_run_at = datetime.now(timezone.utc) + timedelta(
                minutes=prompt_config.interval_minutes
            )
        else:
            prompt_config.next_run_at = datetime.now(timezone.utc) + timedelta(
                minutes=prompt_config.interval_minutes
            )

        db.session.flush()  # assign idea.id before linking the run
        if run is not None:
            run.mark_success(idea.id)
        db.session.commit()

        logger.info(
            "idea_generated", idea_id=str(idea.id), prompt_id=str(prompt_config.id)
        )
        try:
            from app.services.notifications import emit

            emit(
                idea.instance_id,
                "new_idea",
                "idea",
                idea.id,
                {
                    "reference_code": idea.reference_code,
                    "title": idea.prompt_title,
                },
            )
        except Exception:
            logger.warning("idea_notification_failed", idea_id=str(idea.id))

        # Generate and store embedding for the new idea (Phase 9.3),
        # then auto-discard near-duplicates so users are never asked
        # about the same idea twice.
        duplicate_of = None
        duplicate_score = None
        try:
            from app.services.embedding_service import (
                embedding_text,
                get_embedding_service,
            )

            embedding_service = get_embedding_service()
            embedding = embedding_service.generate_embedding_sync(
                embedding_text(idea), instance_id=idea.instance_id
            )
            embedding_service.store_embedding(idea.id, embedding)
            try:
                dedup_threshold = float(os.getenv("DEDUP_SIMILARITY_THRESHOLD", "0.97"))
            except ValueError:
                dedup_threshold = 0.97
            matches = embedding_service.find_similar_to_embedding(
                embedding,
                threshold=dedup_threshold,
                limit=1,
                exclude_id=idea.id,
                instance_id=idea.instance_id,
            )
            if matches:
                duplicate_of, duplicate_score = matches[0]
                idea.status = "DROP"
                db.session.commit()
                logger.info(
                    "idea_auto_discarded",
                    idea_id=str(idea.id),
                    reference_code=idea.reference_code,
                    duplicate_of=duplicate_of.reference_code,
                    score=round(float(duplicate_score), 4),
                )
        except Exception as e:
            logger.warning(
                "embedding_generation_failed", idea_id=str(idea.id), error=str(e)
            )

        if duplicate_of is None:
            # Slack Phase 3a: best-effort post, never blocks generation.
            # Duplicates stay silent: nothing new to announce.
            try:
                from flask import current_app

                from app.services import slack_service

                channel = (prompt_config.slack_channel or "").strip()
                if channel:
                    slack_service.post_idea(
                        channel,
                        idea.to_dict(),
                        current_app.config.get("APP_BASE_URL", "http://localhost:8000"),
                    )
            except Exception as e:
                logger.warning(
                    "slack_hook_failed", error=f"{type(e).__name__}: {str(e)[:200]}"
                )

    except json.JSONDecodeError as e:
        # One retry with stricter prompt
        if self.request.retries == 0:
            logger.warning(
                "json_decode_failed_retrying", prompt_id=prompt_config_id, error=str(e)
            )
            raise self.retry(exc=e, countdown=5)
        logger.error(
            "json_decode_failed_final", prompt_id=prompt_config_id, error=str(e)
        )
        if run is not None:
            run.mark_failed(f"Invalid model output: {e}")
            db.session.commit()
        raise
    except OllamaError:
        # Re-raise OllamaError so autoretry can handle it; _record_failure will include body on final attempt
        raise
    except Retry:
        # Budget-queue self.retry(): not a failure, hand back to Celery.
        raise
    except Exception as e:
        logger.error("ollama_error", prompt_id=prompt_config_id, error=str(e))
        # Only record FAILED on the final attempt; intermediate failures
        # keep the run in RUNNING while autoretry keeps trying.
        # _record_failure rolls back first so a poisoned session (failed
        # flush) cannot orphan the run as RUNNING via PendingRollbackError.
        # NOTE: _final_attempt() is checked before touching the session:
        # any query (even re-fetching the run) on a poisoned session raises.
        if _final_attempt():
            _record_failure(run_id, e)
        raise
    finally:
        if not hosted:
            client.close()


def _write_confirmed_build(idea, build_target, build_root, run_id):
    """Write a previewed manifest to its target (confirm run, no LLM).

    Loads the current unwritten BUILD_CODE preview for this target, derives
    the runbook, then writes its stored files and appends a new version
    carrying the write report. A build with no runnable command is refused
    before anything is written, so "Built" always means runnable. Every
    failure marks the run failed with a plain message and returns.
    """
    from pydantic import ValidationError

    from app.models import SecondaryActionResult
    from app.schemas.ollama_schemas import BuildCodeOutput
    from app.services.build_service import (
        BuildError,
        existing_repo_files,
        join_target_path,
        server_path,
        write_manifest,
    )

    preview = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="BUILD_CODE", is_current=True
    ).first()
    if (
        preview is None
        or preview.result_data.get("written")
        or str(preview.target_id or "") != str(build_target.id)
    ):
        _record_failure(
            run_id,
            "No pending preview for this target — run the build preview first.",
        )
        return
    try:
        manifest = BuildCodeOutput.model_validate(preview.result_data)
    except ValidationError as exc:
        _record_failure(run_id, f"Stored preview is corrupt: {exc}")
        return
    from app.services.build_audit import audit_block_reasons, findings_for_preview

    findings = findings_for_preview(preview)
    if (preview.result_data or {}).get("audit_blocked") or (
        findings and findings.get("verdict") == "block"
    ):
        reasons = audit_block_reasons(findings) or ["audit blocked this preview"]
        _record_failure(run_id, "<BUILD_AUDIT>: " + "; ".join(reasons[:5]))
        return
    try:
        manifest_files = [f.model_dump() for f in manifest.files]
        manifest_paths = [f["path"] for f in manifest_files]
        # BUG.198: apply deletions from an agentic worktree slice inside the
        # target build root and exclude them from runtime derivation.
        deleted_paths = set(getattr(manifest, "deleted_paths", None) or [])
        for rel in sorted(deleted_paths):
            full = join_target_path(str(build_root), rel)
            if os.path.isfile(full):
                os.remove(full)
        # The preview is usually incremental: it only contains files the
        # model changed. Merge it over the repo on disk so runtime and
        # runbook derivation see the Dockerfile/compose/entry points that
        # already exist. The manifest still wins on conflicts.
        existing = [
            entry
            for entry in existing_repo_files(str(build_root))
            if str(entry.get("path") or "") not in deleted_paths
        ]
        context = _merge_files(existing, manifest_files)
        runtime = _extract_runtime_info(context, preferred_paths=manifest_paths)
        # Port check + compose/source rewrite happen BEFORE writing so the
        # on-disk files already publish a free host port. Ports already
        # assigned to other written builds count as busy even while those
        # apps are stopped, so new apps do not all claim 5000/8000.
        from app.services.build_service import claimed_ports

        runtime, manifest_files, port_report = _allocate_build_port(
            runtime, manifest_files, avoid=claimed_ports(exclude_idea_id=idea.id)
        )
    except BuildError as exc:
        _record_failure(run_id, str(exc))
        return
    # Re-check the final file set (including port/root-route rewrites that
    # happen later) and make sure older stored previews gain an AGENTS.md.
    from app.services.build_agents import render_agents_md
    from app.services.build_manifest_checks import (
        BuildManifestError,
        ensure_manifest_files,
    )

    if not any(f.get("path") == "AGENTS.md" for f in manifest_files):
        manifest_files.append(
            {
                "path": "AGENTS.md",
                "content": render_agents_md(manifest_files, build_target.name),
            }
        )
    # BUG.115: auto-add missing import packages before lint (preview
    # finalise does the same); warnings flow into the write report.
    write_warnings = _ensure_requirements(manifest_files) or []
    # BUG.120: deterministic SQLAlchemy config-key repair before lint.
    from app.services.build_dependencies import (
        repair_create_all,
        repair_create_engine_calls,
        repair_duplicate_app_assignments,
        repair_init_db_call,
        repair_missing_os_import,
        repair_model_to_dict,
        repair_sqlalchemy_config,
        repair_sqlite_column_types,
        repair_sqlite_row_usage,
        sanitize_known_bad_packages,
    )

    write_warnings += repair_sqlalchemy_config(manifest_files)
    write_warnings += repair_create_engine_calls(manifest_files)
    write_warnings += repair_duplicate_app_assignments(manifest_files)
    write_warnings += repair_create_all(manifest_files)
    write_warnings += repair_model_to_dict(manifest_files)
    write_warnings += repair_missing_os_import(manifest_files)
    write_warnings += repair_init_db_call(manifest_files)
    write_warnings += repair_sqlite_row_usage(manifest_files)
    write_warnings += repair_sqlite_column_types(manifest_files)
    write_warnings += sanitize_known_bad_packages(manifest_files)
    from app.services.build_boot_checks import start_command_context
    from app.services.build_file_helpers import (
        repair_late_routes,
        repair_package_local_imports,
    )

    write_warnings += repair_late_routes(manifest_files)
    # BUG.181 / REQ.146: module-style launches resolve from the repo root,
    # so a generated `from models import ...` cannot resolve. Make sibling
    # imports package-relative before the lint sees them.
    _, module_form = start_command_context(str(runtime.get("start_command") or ""))
    write_warnings += repair_package_local_imports(
        manifest_files,
        module_form=module_form,
    )
    # BUG.127: imports of files already in the target repo are local.
    # `context` merges on-disk repo files with this incremental preview.
    existing_modules = {
        str(f.get("path") or "").rsplit("/", 1)[-1][:-3]
        for f in context
        if isinstance(f, dict)
        and str(f.get("path") or "").endswith(".py")
        and not str(f.get("path") or "").endswith("__init__.py")
    }
    # REQ.144: the confirm-write applies the same completeness lint as the
    # preview. UI already on disk (merged context) satisfies the UI gate
    # for incremental manifests.
    from app.services.build_manifest_checks import manifest_has_ui

    design_row = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="DESIGN_DOC", is_current=True
    ).first()
    from app.services.build_tests import _routes

    existing_files = existing_repo_files(str(build_root))
    contract_routes = [
        (str(e.get("method") or ""), str(e.get("path") or ""))
        for e in (
            (design_row.result_data if design_row is not None else None) or {}
        ).get("endpoint_specs")
        or []
        if isinstance(e, dict)
    ]
    try:
        ensure_manifest_files(
            manifest_files,
            require_agents_md=True,
            existing_modules=existing_modules,
            design=design_row.result_data if design_row is not None else None,
            existing_ui=manifest_has_ui(context),
            start_command=runtime.get("start_command"),
            contract_routes=contract_routes,
            existing_routes=_routes(existing_files),
            existing_files=existing_files,
        )
    except BuildManifestError as exc:
        _record_failure(run_id, f"Build rejected: {exc}")
        return
    # Derive the runbook BEFORE writing: a build with no runnable command
    # is not runnable, so it must fail here rather than write files, report
    # success, and only refuse later at one-click run time.
    try:
        runbook = _derive_runbook(
            context,
            runtime.get("start_command"),
            server_path(str(build_root)),
            str(build_root),
            start_dir=runtime.get("start_dir"),
        )
    except Exception:
        runbook = None
    if not runbook or not runbook.get("run_argv"):
        _record_failure(
            run_id,
            "This build has no runnable entry point — no Dockerfile CMD, "
            "package.json start script, or recognised app file (app.py, "
            "main.py, …) to run. Nothing was written. Re-run the preview "
            "and ask for a runnable app with an entry point.",
        )
        return
    if runbook.get("command"):
        runtime["start_command"] = runbook["command"]
    # REQ.149: refresh AGENTS.md with the derived runbook and assigned port,
    # then add only missing scaffold files (existing user edits are kept).
    from app.services.build_agents import render_agents_md
    from app.services.build_opencode_config import (
        SCAFFOLD_FILES,
        add_missing_scaffold,
        scaffold_paths_on_disk,
    )

    scaffolded = [
        f
        for f in manifest_files
        if f["path"] != "AGENTS.md" and f["path"] not in SCAFFOLD_FILES
    ]
    scaffolded.append(
        {
            "path": "AGENTS.md",
            "content": render_agents_md(
                scaffolded,
                build_target.name,
                design=design_row.result_data if design_row is not None else None,
                runbook=runbook,
                runtime=runtime,
            ),
        }
    )
    added_scaffold = add_missing_scaffold(
        scaffolded, scaffold_paths_on_disk(str(build_root))
    )
    scaffold_note = (
        "guardrails: added " + ", ".join(added_scaffold) if added_scaffold else ""
    )
    manifest_files = scaffolded
    # Ensure the app has a root route so "Open app" doesn't 404 for
    # non-technical users. Only inject if no existing root route.
    # REQ.145: only API-only builds get Brainstormer's generic home page;
    # a screen design must ship its own reachable screen.
    _inject_root_route(
        manifest_files,
        design=design_row.result_data if design_row is not None else None,
    )
    # (requirements already ensured above, before lint)
    try:
        written, skipped = write_manifest(
            build_root,
            manifest_files,
        )
    except BuildError as exc:
        _record_failure(run_id, str(exc))
        return
    # REQ.152: local Git checkpoint of the exact files just written. Git
    # absence degrades to a warning rather than failing the build.
    from app.services.build_git import checkpoint_write

    checkpoint_sha = checkpoint_write(
        str(build_root), build_target.name, preview.version
    )
    checkpoint_note = (
        f"local git checkpoint: {checkpoint_sha}"
        if checkpoint_sha
        else "local git checkpoint unavailable (git not installed or repo unusable)"
    )
    report = [f"wrote {w['path']} ({w['bytes']} B)" for w in written]
    report += [f"skipped {s['path']}: {s['reason']}" for s in skipped]
    report += port_report
    if scaffold_note:
        report.append(scaffold_note)
    report.append(checkpoint_note)
    report += [f"dependency warning: {warning}" for warning in write_warnings]
    # REQ.146: a JS frontend is not complete until its bundle exists. Build
    # it when Node is available; otherwise record the exact manual step.
    from app.services.build_boot_checks import ensure_frontend_built

    frontend_ok, frontend_note = ensure_frontend_built(str(build_root))
    if frontend_note:
        report.append(frontend_note)
    # Seed the Test tab from what was actually written (the model's checks
    # plus deterministic UI/endpoint coverage). Nested transaction: a
    # seeding failure must never roll back a good build.
    try:
        from app.services.build_contract import current_contract
        from app.services.build_tests import derive_build_tests, seed_idea_tests

        with db.session.begin_nested():
            seeded = seed_idea_tests(
                idea,
                derive_build_tests(
                    manifest_files,
                    runtime,
                    [t.model_dump() for t in manifest.tests],
                    runbook,
                    contract=current_contract(idea),
                ),
            )
        report.append(
            "tests: "
            f"{seeded['created']} added, {seeded['updated']} updated, "
            f"{seeded['removed']} removed"
        )
    except Exception:
        logger.exception("build_test_seed_failed", idea_id=str(idea.id))
    current = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="BUILD_CODE", is_current=True
    ).all()
    next_version = max([r.version for r in current], default=0) + 1
    for r in current:
        r.is_current = False
    db.session.add(
        SecondaryActionResult(
            idea_id=idea.id,
            action_type="BUILD_CODE",
            model_used=preview.model_used,
            provider_used=preview.provider_used,
            result_data={
                **preview.result_data,
                # BUG.140: record the files actually written (after
                # deterministic repairs and root-route injection).
                "files": manifest_files,
                "written": True,
                # BUG.115 slice 2: every written build starts life with a
                # verification record (pending) so the outcome is always
                # queryable, even if verify_build never runs.
                "verification": {
                    "state": "pending",
                    "message": "Verification queued…",
                    "log_tail": None,
                    "checked_at": None,
                },
                "target_name": build_target.name,
                "target_path": str(build_root),
                "target_host_path": server_path(str(build_root)),
                "frontend_built": frontend_ok,
                "runbook": runbook,
                "write_report": report,
                **{k: v for k, v in runtime.items() if v is not None},
            },
            version=next_version,
            is_current=True,
            skills_used=list(preview.skills_used or []) or None,
            guidelines_used=list(preview.guidelines_used or []) or None,
            target_id=str(build_target.id),
            target_name=build_target.name,
            instance_id=idea.instance_id,
        )
    )
    db.session.commit()
    logger.info(
        "build_written",
        idea_id=str(idea.id),
        target=build_target.name,
        files=len(written),
    )
    # Refresh the idea's exported documents from what was actually written.
    try:
        from app.services.idea_documents import seed_documents

        seed_documents(idea, runbook)
    except Exception:
        logger.warning("idea_documents_seed_failed", idea_id=str(idea.id))
    try:
        from app.services.embedding_service import index_artefact

        written_row = SecondaryActionResult.query.filter_by(
            idea_id=idea.id, action_type="BUILD_CODE", is_current=True
        ).first()
        if written_row is not None:
            index_artefact(
                idea, "BUILD_CODE", written_row.version, written_row.result_data
            )
    except Exception:
        logger.warning(
            "artefact_index_failed", idea_id=str(idea.id), action_type="BUILD_CODE"
        )
    # Every write triggers a release-wide review. Queue it as a normal
    # secondary action so it appears in Activity and uses the right queue.
    # A review failure must never roll back a successful write.
    try:
        from flask import current_app

        if not current_app.config.get("AUTO_BUILD_REVIEW", True):
            raise RuntimeError("auto review disabled")
        from app.models import PromptRun, PromptRunStatus

        # REQ.134: skip the automatic review while another BUILD_CODE run
        # is already queued/running for this idea (exclude the current
        # confirm run writing this version).
        active_q = PromptRun.query.filter(
            PromptRun.idea_id == idea.id,
            PromptRun.action_type == "BUILD_CODE",
            PromptRun.status.in_([PromptRunStatus.PENDING, PromptRunStatus.RUNNING]),
        )
        if run_id:
            try:
                active_q = active_q.filter(PromptRun.id != uuid.UUID(str(run_id)))
            except (ValueError, TypeError):
                pass
        if active_q.count():
            logger.info("build_review_skipped_busy", idea_id=str(idea.id))
        else:
            from app.services.idea_helpers import _enqueue_action

            _enqueue_action(
                idea,
                "BUILD_REVIEW",
                {"target_id": str(build_target.id), "auto": True},
                triggered_by="auto",
            )
            logger.info("build_review_queued", idea_id=str(idea.id))
    except Exception:
        logger.exception("build_review_enqueue_failed", idea_id=str(idea.id))
    # Verify the written app: boot it, check health and record the outcome
    # on this exact build version. Never block a successful write.
    try:
        from app.tasks.supervision_tasks import verify_build

        verify_build.apply_async(
            args=[str(idea.id), str(build_target.id)], queue="default"
        )
        logger.info("build_verification_queued", idea_id=str(idea.id))
    except Exception:
        logger.exception("build_verification_enqueue_failed", idea_id=str(idea.id))
        # BUG.115 slice 2: an enqueue failure must still leave a recorded
        # outcome, not a silent "pending" forever.
        try:
            written_row = SecondaryActionResult.query.filter_by(
                idea_id=idea.id, action_type="BUILD_CODE", is_current=True
            ).first()
            if written_row is not None:
                written_row.result_data = {
                    **(written_row.result_data or {}),
                    "verification": {
                        "state": "failed",
                        "message": (
                            "Verification could not be queued. "
                            "Press Re-verify to try again."
                        ),
                        "log_tail": None,
                        "checked_at": datetime.now(timezone.utc).isoformat(),
                    },
                }
                db.session.commit()
        except Exception:
            logger.exception(
                "build_verification_failure_record_failed", idea_id=str(idea.id)
            )
    run = None
    if run_id:
        from app.models import PromptRun

        try:
            run = db.session.get(PromptRun, uuid.UUID(str(run_id)))
        except (ValueError, TypeError):
            run = None
    if run is not None:
        run.mark_success()
        db.session.commit()


# REQ.144: the full pipeline is a chain of per-step tasks, not one long
# synchronous call. Order is fixed; each step skips itself when its
# artefact already exists.
PIPELINE_STEPS = ("PRD_DOC", "DESIGN_DOC", "BUILD_CODE")


def _has_current_result(idea_id: Any, action_type: str) -> bool:
    return (
        SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type=action_type, is_current=True
        ).first()
        is not None
    )


def _next_pipeline_step(idea_id: Any) -> str | None:
    """First artefact the idea still lacks, in pipeline order."""
    for step in PIPELINE_STEPS:
        if not _has_current_result(idea_id, step):
            return step
    return None


def _enqueue_pipeline_step(
    idea: Any, step: str, parent_run_id: Any, model_override: str | None = None
) -> Any:
    """Queue one pipeline step on its resolved role queue (REQ.144).

    BUILD_CODE resolves to the code role (serial ``code`` queue, or
    ``opencode`` when that provider is configured); Brief/Design stay on
    the fast ``ollama`` lane. Never ``.delay()`` directly here.
    """
    from app.services.model_routing import resolve_model

    route = resolve_model(idea=idea, action_type=step, model_override=model_override)
    return enqueue_generation(
        run_pipeline_step,
        [str(idea.id), step],
        {
            "parent_run_id": str(parent_run_id) if parent_run_id else None,
            "model_override": model_override,
        },
        route.provider,
        queue=route.queue,
    )


def _advance_pipeline(
    idea: Any, parent_run_id: Any, model_override: str | None = None
) -> None:
    """Enqueue the next missing step, or mark the parent SUCCESS."""
    from app.models import PromptRun

    next_step = _next_pipeline_step(idea.id)
    if next_step is None:
        if parent_run_id:
            parent = db.session.get(PromptRun, uuid.UUID(str(parent_run_id)))
            if parent is not None:
                parent.mark_success()
                db.session.commit()
        return
    _enqueue_pipeline_step(idea, next_step, parent_run_id, model_override)


@celery.task(
    bind=True,
    base=BaseTask,
    name="app.tasks.ollama_tasks.run_full_pipeline",
    # REQ.144: the coordinator only resolves and enqueues the first missing
    # step. No aggregate timer, no autoretry — each step owns its own time
    # limit and reports its own failure on the parent tracking run.
    max_retries=0,
)
def run_full_pipeline(
    self,
    idea_id: str,
    model_override: str | None = None,
    run_id: str | None = None,
):
    """Run an idea from Spark all the way to a Build preview (admin only).

    ``run_id`` is the optional tracking row created by the API before the
    task is queued. It lets the shell show a persistent status while the
    Celery task is still queued or running. The coordinator marks it
    RUNNING and hands off to ``run_pipeline_step``; the step chain marks
    it SUCCESS/FAILED.
    """
    from app.models import Idea, PromptRun, PromptRunStatus

    run = None
    if run_id:
        try:
            run = db.session.get(PromptRun, uuid.UUID(str(run_id)))
        except (ValueError, TypeError):
            run = None
    if run is not None:
        run.mark_running()
        db.session.commit()

    try:
        idea = Idea.query.get(idea_id)
        if not idea:
            if run is not None:
                run.mark_failed("Idea not found")
                db.session.commit()
            return
        step = _next_pipeline_step(idea.id)
        if step is None:
            if run is not None:
                # REQ.145: do not present a no-op as if work was done.
                existing = [
                    name
                    for name in PIPELINE_STEPS
                    if _has_current_result(idea.id, name)
                ]
                run.error = (
                    "skipped: "
                    + ", ".join(existing)
                    + " already generated; nothing was regenerated."
                )
                run.error_category = "skipped"
                run.mark_success()
                db.session.commit()
            return
        _enqueue_pipeline_step(
            idea, step, run.id if run is not None else None, model_override
        )
    except Exception as exc:
        # A step failure is already recorded on the parent by the step
        # task (eager execution inlines it here). Never overwrite that
        # report with a generic coordinator error.
        db.session.rollback()
        parent = None
        if run_id:
            try:
                parent = db.session.get(PromptRun, uuid.UUID(str(run_id)))
            except (ValueError, TypeError):
                parent = None
        if parent is None or parent.status not in (
            PromptRunStatus.FAILED,
            PromptRunStatus.SUCCESS,
        ):
            _record_failure(run_id, exc)
        raise


@celery.task(
    bind=True,
    base=BaseTask,
    name="app.tasks.ollama_tasks.run_pipeline_step",
    # REQ.144: one artefact per task, on the queue its role resolved to.
    # No autoretry: a failed step marks the parent FAILED immediately with
    # the child's reason instead of re-running completed work.
    max_retries=0,
    soft_time_limit=SECONDARY_SOFT_TIME_LIMIT,
    time_limit=SECONDARY_TIME_LIMIT,
)
def run_pipeline_step(
    self: Any,
    idea_id: str,
    step: str,
    parent_run_id: str | None = None,
    model_override: str | None = None,
) -> None:
    """Run one full-pipeline step, then chain the next (REQ.144).

    Owns the skip-existing check, the lifecycle transition, the linked
    child ``PromptRun`` and honest failure reporting: the parent is marked
    FAILED with ``"<STEP>: <child reason>"`` and the child's error
    category. Soft time limits become readable wording ("timed out after
    N minutes"), never a raw exception name.
    """
    from app.models import Idea, IdeaStatus, PromptRun, PromptRunStatus
    from app.models.lifecycle import can_transition

    parent_id = str(parent_run_id) if parent_run_id else None

    def _fail_parent(reason, category=None):
        if parent_id:
            _record_failure(parent_id, f"{step}: {reason}", error_category=category)

    build_transition_from = None

    def _undo_build_transition():
        """BUG.176: a failed Build step must not strand the idea in SHIP."""
        if step != "BUILD_CODE" or build_transition_from is None:
            return
        try:
            db.session.refresh(idea)
        except Exception:  # noqa: BLE001
            pass
        if idea.status != IdeaStatus.SHIP or build_transition_from == IdeaStatus.SHIP:
            return
        idea.status = build_transition_from
        if idea.created_by_id is not None:
            from app.models import IdeaStatusHistory

            db.session.add(
                IdeaStatusHistory(
                    idea_id=idea.id,
                    old_status=IdeaStatus.SHIP,
                    new_status=build_transition_from,
                    changed_by_id=idea.created_by_id,
                )
            )
        db.session.commit()
        logger.warning(
            "pipeline_build_failed_status_restored",
            idea_id=str(idea.id),
            status=build_transition_from.value,
        )

    idea = Idea.query.get(idea_id)
    if not idea:
        _fail_parent("Idea not found")
        raise _PipelineStepFailed(f"{step}: Idea not found")

    # Re-check on entry: a duplicate enqueue must not regenerate an
    # artefact that already exists.
    if _has_current_result(idea.id, step):
        _advance_pipeline(idea, parent_id, model_override)
        return

    child_id = None
    if parent_id:
        child = PromptRun(
            instance_id=idea.instance_id,
            idea_id=idea.id,
            action_type=step,
            parent_run_id=uuid.UUID(parent_id),
            triggered_by="full_pipeline",
            status=PromptRunStatus.PENDING,
            job_type="ai",
            job_id=self.request.id,
        )
        db.session.add(child)
        db.session.commit()
        child_id = str(child.id)

    def _child_row():
        if not child_id:
            return None
        return db.session.get(PromptRun, uuid.UUID(child_id))

    def _fail_child(reason, category=None):
        row = _child_row()
        if row is not None and row.status != PromptRunStatus.FAILED:
            row.mark_failed(f"{step}: {reason}", error_category=category)
            db.session.commit()

    extra_context: dict = {}
    try:
        if step == "PRD_DOC":
            if idea.status != IdeaStatus.SCOPE and can_transition(
                idea.status, IdeaStatus.SCOPE
            ):
                idea.status = IdeaStatus.SCOPE
                db.session.commit()
        elif step == "DESIGN_DOC":
            if can_transition(idea.status, IdeaStatus.MAP):
                idea.status = IdeaStatus.MAP
                db.session.commit()
        elif step == "BUILD_CODE":
            written = any(
                (row.result_data or {}).get("written")
                for row in SecondaryActionResult.query.filter_by(
                    idea_id=idea.id, action_type="BUILD_CODE"
                ).all()
            )
            if idea.status == IdeaStatus.SHIP and not written:
                # BUG.179: SHIP with no written build is a label from an
                # earlier stage, not a completed Build. A failed step must
                # return it to MAP (the Design stage).
                build_transition_from = IdeaStatus.MAP
            elif can_transition(idea.status, IdeaStatus.SHIP):
                # Remember the pre-build stage; a failed step restores it.
                build_transition_from = idea.status
                idea.status = IdeaStatus.SHIP
                db.session.commit()
            # The Build route normally resolves (and lazily creates) a
            # repo; do it here so the step fails honestly when none can
            # be resolved instead of silently skipping the build.
            from app.services.build_targets import resolve_build_target

            target, reason = resolve_build_target(idea, allow_create=True)
            if target is None:
                msg = "No build repo selected. " + (reason or "Add one in Settings.")
                logger.warning(
                    "full_pipeline_no_build_target",
                    idea_id=idea_id,
                    reason=reason,
                )
                _fail_child(msg, category="configuration")
                _fail_parent(msg, category="configuration")
                raise _PipelineStepFailed(f"{step}: {msg}")
            # Commit so a fresh session (the child's own app context on
            # Postgres) can see a newly created repo.
            db.session.commit()
            extra_context["target_id"] = str(target.id)

        run_secondary_action(
            idea_id,
            step,
            model_override=model_override,
            run_id=child_id,
            extra_context=extra_context,
            provider_override=None,
        )
    except SoftTimeLimitExceeded:
        limit = SECONDARY_SOFT_TIME_LIMIT
        timelimit = getattr(self.request, "timelimit", None)
        if timelimit and timelimit[1]:
            limit = int(timelimit[1])
        reason = f"timed out after {max(1, limit // 60)} minutes"
        db.session.rollback()
        _undo_build_transition()
        _fail_child(reason, category="timeout")
        _fail_parent(reason, category="timeout")
        raise _PipelineStepFailed(f"{step}: {reason}")
    except Exception as exc:
        db.session.rollback()
        _undo_build_transition()
        parent_row = (
            db.session.get(PromptRun, uuid.UUID(parent_id)) if parent_id else None
        )
        if parent_row is not None and parent_row.status == PromptRunStatus.FAILED:
            # Already reported (e.g. target resolution aborted above).
            raise
        # The child usually recorded its own failure; prefer its reason
        # and category so the parent reports exactly what Activity shows.
        child_row = _child_row()
        if (
            child_row is not None
            and child_row.status == PromptRunStatus.FAILED
            and child_row.error
        ):
            reason, category = child_row.error, child_row.error_category
        else:
            reason = str(exc) or type(exc).__name__
            category = None
            _fail_child(reason)
        _fail_parent(reason, category=category)
        raise _PipelineStepFailed(f"{step}: {reason}")

    # Verify the artefact actually stored before chaining onward: a child
    # that returned without storing (or recorded its own failure) must
    # fail the whole run, not leave a SUCCESS parent with missing work.
    db.session.expire_all()
    child_row = _child_row()
    if child_row is not None and child_row.status == PromptRunStatus.FAILED:
        reason = child_row.error or "step failed"
        _undo_build_transition()
        _fail_parent(reason, category=child_row.error_category)
        raise _PipelineStepFailed(f"{step}: {reason}")
    if not _has_current_result(idea.id, step):
        reason = (
            "step finished without a stored result; "
            "the full run cannot be marked successful."
        )
        _undo_build_transition()
        _fail_child(reason)
        _fail_parent(reason)
        raise _PipelineStepFailed(f"{step}: {reason}")
    _advance_pipeline(idea, parent_id, model_override)


@celery.task(
    bind=True,
    base=BaseTask,
    name="app.tasks.ollama_tasks.run_secondary_action",
    autoretry_for=(Exception,),
    dont_autoretry_for=(SoftTimeLimitExceeded, _AbortAction),
    retry_backoff=True,
    max_retries=2,
    # Code builds on a CPU-only host routinely exceed the 600 s global
    # default (a single qwen2.5-coder:3b write can take 10+ minutes).
    # Give secondary actions their own generous ceiling; the global
    # default stays short so a stuck idea-generation task still fails fast.
    soft_time_limit=SECONDARY_SOFT_TIME_LIMIT,
    time_limit=SECONDARY_TIME_LIMIT,
)
def run_secondary_action(
    self,
    idea_id: str,
    action_type: str,
    model_override: str = None,
    run_id: str | None = None,
    extra_context: dict | None = None,
    provider_override: str | None = None,
):
    """Run a secondary action on an existing idea."""
    from app.models import PromptRun

    def _get_run():
        if not run_id:
            return None
        try:
            return db.session.get(PromptRun, uuid.UUID(str(run_id)))
        except (ValueError, TypeError):
            return None

    def _final_attempt():
        max_retries = self.max_retries if self.max_retries is not None else 0
        # BUG.163: a full-pipeline child is called directly (not through
        # Celery), so self.request.retries stays 0 forever. Without this,
        # every pipeline child failure is left RUNNING until the 45-minute
        # orphan reconciler mislabels it as a lost worker job.
        if run is not None and (run.triggered_by or "") == "full_pipeline":
            return True
        return self.request.retries >= max_retries

    idea = Idea.query.get(idea_id)
    if not idea:
        logger.warning("idea_not_found", idea_id=idea_id)
        run = _get_run()
        if run is not None:
            run.mark_failed("Idea not found")
            db.session.commit()
        return

    run = _get_run()
    if run is not None:
        run.mark_running()
        db.session.commit()
    is_pipeline_child = bool(
        run is not None and (run.triggered_by or "") == "full_pipeline"
    )

    # Per-request ceiling for write-type actions (builds/code generation).
    # Must stay below the task's soft limit so the task reports a clean
    # timeout instead of being killed mid-request.
    client = OllamaClient(timeout=1500.0)
    # REQ.134: capability-role routing (code/analysis/chat/utility).
    # Explicit per-run overrides > release config > role config > stage
    # config (legacy fallback) > prompt config > default.
    from app.services.model_routing import resolve_model

    provider_cfg = idea.prompt_config
    route = resolve_model(
        idea=idea,
        action_type=action_type,
        model_override=model_override,
        provider_override=provider_override,
    )
    model = route.model
    provider = route.provider
    merged_cfg = route.config
    # OpenCode model ids are "provider/model". A stored display name
    # ("Beam Free") or stale cached selection would make the CLI reject the
    # run; normalise to the id form.
    if provider == "opencode" and model and "/" not in str(model):
        model = "opencode/" + str(model).strip().lower().replace(" ", "-")
    # REQ.137: child runs must carry the resolved provider/model/queue so
    # the Activity stream can show what each full-pipeline phase used.
    if run is not None:
        run.provider = provider
        run.model = model
        run.queue = route.queue
        db.session.commit()
    hosted = provider != "ollama"
    # A model override on a hosted idea is a litellm model id; on a
    # prompt-less idea the override alone cannot imply a provider — unless
    # the caller explicitly chose one via provider_override.
    if model_override and not provider_cfg and not provider_override:
        hosted = False
        provider = "ollama"
    logger.info(
        "ollama_task_start",
        task="run_secondary_action",
        base_url=None if hosted else client.base_url,
        model=model,
        provider=provider,
        action_type=action_type,
        idea_id=idea_id,
    )

    # Pre-flight: verify model exists in this Ollama instance (local only).
    # Skipped for BUILD_CODE confirms: they write a stored manifest and
    # never touch a model.
    _build_confirm = action_type == "BUILD_CODE" and bool(
        (extra_context or {}).get("confirm_build", False)
    )
    try:
        _model_available = hosted or _build_confirm or client.is_model_available(model)
    except Exception as exc:
        # Unreachable Ollama fails the run with a clear message instead of
        # orphaning it as RUNNING through silent autoretry exhaustion.
        logger.error(
            "ollama_unreachable",
            base_url=client.base_url,
            model=model,
            action_type=action_type,
            idea_id=idea_id,
        )
        run = _get_run()
        if run is not None:
            run.mark_failed(f"Ollama unreachable at {client.base_url}: {exc}")
            db.session.commit()
        _raise_if_pipeline(run_id, f"Ollama unreachable at {client.base_url}: {exc}")
        return
    # REQ.134 slice 2: role fallback model when the primary local model
    # is not installed (e.g. qwen14b missing -> 7b-instruct fallback).
    if not _model_available and not hosted and route.fallback_model:
        fallback = str(route.fallback_model).strip()
        if fallback and fallback != str(model):
            try:
                if client.is_model_available(fallback):
                    logger.warning(
                        "model_fallback_used",
                        primary=model,
                        fallback=fallback,
                        role=route.role,
                        idea_id=idea_id,
                    )
                    model = fallback
                    merged_cfg["model_name"] = model
                    _model_available = True
                    fallback_run = _get_run()
                    if fallback_run is not None:
                        fallback_run.model = model
                        db.session.commit()
            except Exception:
                pass
    if not _model_available:
        err_msg = f"Model '{model}' not installed at {client.base_url}"
        if "/" in (model or "") and provider == "ollama":
            # Classic stale-dialog shape: a hosted model id (e.g.
            # 'opencode/...') sent without its provider_override, so the
            # run fell back to the local engine. Say so plainly.
            err_msg += (
                " — the model name looks like a hosted-provider model; "
                "re-run with that provider selected, not local Ollama."
            )
        logger.error(
            "ollama_model_missing",
            base_url=client.base_url,
            model=model,
            action_type=action_type,
            idea_id=idea_id,
        )
        run = _get_run()
        if run is not None:
            run.mark_failed(err_msg)
            db.session.commit()
        _raise_if_pipeline(run_id, err_msg)
        return

    # BUG.115 slice 4: OpenCode preflight — binary/catalog checks fail
    # fast in plain language instead of minutes into a doomed run.
    if provider == "opencode" and not _build_confirm:
        from app.models import InstanceAIConfig
        from app.services.opencode_backend import opencode_preflight

        gh_cfg = InstanceAIConfig.query.filter_by(
            instance_id=idea.instance_id, provider="opencode"
        ).first()
        preflight_err = opencode_preflight(
            model, endpoint=gh_cfg.endpoint if gh_cfg is not None else None
        )
        if preflight_err:
            logger.error(
                "opencode_preflight_failed",
                model=model,
                action_type=action_type,
                idea_id=idea_id,
                error=preflight_err[:200],
            )
            run = _get_run()
            if run is not None:
                run.mark_failed(preflight_err)
                db.session.commit()
            _raise_if_pipeline(run_id, preflight_err)
            return

    def _retries_so_far():
        try:
            return self.request.retries or 0
        except AttributeError:
            return 0  # direct call outside a worker (tests)

    last_raw = {"text": ""}

    def _call_and_validate(prompt_text, use_json_mode=True):
        import re

        if hosted:
            from types import SimpleNamespace

            from app.services.llm_backends import (
                BudgetExhausted,
                ProviderError,
                generate_for_prompt,
            )

            shim = SimpleNamespace(
                provider=provider,
                model_name=model,
                instance_id=idea.instance_id,
            )
            try:
                result = generate_for_prompt(
                    shim,
                    prompt_text,
                    system=base_prompt,
                    options=options,
                    timeout=600.0,
                    run_id=run_id,
                    action_type=action_type,
                    build_root=build_root if action_type == "BUILD_CODE" else None,
                )
            except BudgetExhausted as e:
                retry_after = getattr(e, "retry_after", None)
                if retry_after and _retries_so_far() == 0:
                    logger.info(
                        "ai_budget_queued",
                        idea_id=idea_id,
                        action_type=action_type,
                        retry_after=retry_after,
                    )
                    raise self.retry(exc=e, countdown=retry_after)
                run = _get_run()
                if run is not None:
                    run.mark_failed(str(e))
                    db.session.commit()
                raise _AbortAction(str(e))
            except ProviderError as e:
                if not e.retryable:
                    run = _get_run()
                    if run is not None:
                        run.mark_failed(str(e))
                        db.session.commit()
                    raise _AbortAction(str(e))
                raise
            text = (result.text or "").strip()
        else:
            try:
                generation_kwargs = {
                    "model": model,
                    "prompt": prompt_text,
                    "system": base_prompt,
                    "options": options,
                    "keep_alive": keep_alive,
                }
                # BUG.165: some local models (gemma3 with an injected
                # guideline) emit only `{}` in Ollama JSON mode. The strict
                # retry drops JSON mode; the template still demands JSON and
                # markdown fences are stripped below.
                if use_json_mode:
                    generation_kwargs["format"] = "json"
                response = client.generate_sync(**generation_kwargs)
            except OllamaError as e:
                logger.error(
                    "ollama_generate_failed",
                    base_url=client.base_url,
                    model=model,
                    action_type=action_type,
                    status=e.status_code,
                    body=e.response_body,
                )
                raise
            # Local generations: Ollama reports token usage in the response
            # body; log a zero-cost spend row so local usage reaches the
            # ledger (per-idea / per-release / per-model breakdowns).
            from app.services.llm_backends import record_spend

            record_spend(
                idea.instance_id,
                None,
                provider,
                model,
                int(response.get("prompt_eval_count") or 0),
                int(response.get("eval_count") or 0),
                0,
                run_id=run_id,
            )
            text = (response["response"] or "").strip()
        last_raw["text"] = text
        # Strip markdown fences small models love to add.
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        return validate_ollama_output(action_type, text)

    try:
        # Get prompt template
        prompt_template = get_prompt_template(action_type)

        # BUILD_CODE target resolution happens before the prompt is built:
        # an existing app repo is context the model must see, and a confirm
        # run never reaches generation at all.
        build_target = None
        build_root = None
        build_confirm = False
        if action_type == "BUILD_CODE":
            import uuid as uuid_mod

            from app.models import InstanceBuildTarget
            from app.services.build_service import BuildError, resolve_target

            build_confirm = bool((extra_context or {}).get("confirm_build", False))
            try:
                build_target = InstanceBuildTarget.query.filter_by(
                    id=uuid_mod.UUID(str((extra_context or {}).get("target_id"))),
                    instance_id=idea.instance_id,
                ).first()
            except (ValueError, TypeError, AttributeError):
                build_target = None
            if build_target is None:
                # A preview can fall back to an unambiguous single repo (the
                # UI often has no target to send). A confirm never guesses:
                # it writes a stored manifest, which must match its repo.
                candidates = InstanceBuildTarget.query.filter_by(
                    instance_id=idea.instance_id
                ).all()
                if not build_confirm and len(candidates) == 1:
                    build_target = candidates[0]
                else:
                    names = ", ".join(sorted(t.name for t in candidates)) or "none"
                    reason = (
                        "No build repo matched this run's target. Registered "
                        f"repos for this instance: {names}. Pick one on the "
                        "Build tab or add one in Settings."
                    )
                    _record_failure(run_id, reason)
                    _raise_if_pipeline(run_id, reason)
                    return
            try:
                build_root = resolve_target(build_target)
            except BuildError as exc:
                _record_failure(run_id, str(exc))
                _raise_if_pipeline(run_id, str(exc))
                return
            if build_confirm:
                _write_confirmed_build(idea, build_target, build_root, run_id)
                return

        # A review reads the already-written repo, if we can resolve its target.
        # Failure here must not fail the review — the manifest alone is enough.
        if action_type == "BUILD_REVIEW":
            import uuid as uuid_mod

            from app.models import (
                InstanceBuildTarget,
            )
            from app.models import SecondaryActionResult as _ReviewResult
            from app.services.build_service import resolve_target

            preview = _ReviewResult.query.filter_by(
                idea_id=idea.id, action_type="BUILD_CODE", is_current=True
            ).first()
            target_id = (extra_context or {}).get("target_id") or (
                preview.target_id if preview is not None else None
            )
            if target_id is not None:
                try:
                    target = InstanceBuildTarget.query.filter_by(
                        id=uuid_mod.UUID(str(target_id)),
                        instance_id=idea.instance_id,
                    ).first()
                    if target is not None:
                        build_root = resolve_target(target)
                except Exception:
                    build_root = None

        # Build supporting material for all secondary actions (they all now use it)
        from app.services.action_context import build_idea_context
        from app.services.model_routing import context_chars_for

        supporting_material = build_idea_context(
            idea, max_chars=context_chars_for(route.role)
        )
        if action_type == "DESIGN_DOC":
            # Child ideas write into an existing repo. Without its layout and
            # working routes at design time, the Design plans a conflicting
            # file_plan / endpoint_specs that BUILD_CODE cannot satisfy.
            from app.services.build_service import repo_map_context, resolve_target
            from app.services.build_targets import resolve_build_target

            target, _reason = resolve_build_target(idea, allow_create=False)
            if target is not None:
                try:
                    repo_map = repo_map_context(resolve_target(target))
                    if repo_map:
                        supporting_material += (
                            "\n\n### EXISTING REPO (read-only context — match its "
                            "layout and keep its working routes intact)\n" + repo_map
                        )
                        logger.info(
                            "design_repo_map_injected",
                            idea_id=idea_id,
                            chars=len(repo_map),
                        )
                except Exception:
                    logger.warning("design_repo_map_failed", idea_id=idea_id)
        if action_type == "BUILD_REVIEW":
            from app.services.build_review_context import build_review_context

            supporting_material = build_review_context(idea, build_root)
        if action_type == "BUILD_AUDIT":
            # REQ.151: fresh, bounded reviewer context supplied by the caller.
            supporting_material = str((extra_context or {}).get("audit_context") or "")
        if action_type == "BUILD_CODE":
            # The current Design doc is the build contract. Render its typed
            # specs (or legacy strings) into the prompt instead of relying
            # on the generic "Prior Analyses" key list.
            from app.models import ActionType
            from app.models import SecondaryActionResult as _Result
            from app.services.design_contract import render_design_contract

            design = (
                _Result.query.filter_by(
                    idea_id=idea.id,
                    action_type=ActionType.DESIGN_DOC,
                    is_current=True,
                )
                .order_by(_Result.executed_at.desc())
                .first()
            )
            design_data = (
                design.result_data
                if design is not None and isinstance(design.result_data, dict)
                else None
            )
            if design_data is not None:
                contract = render_design_contract(design_data)
                if contract:
                    supporting_material += "\n\n### Design contract\n" + contract
                    logger.info(
                        "build_design_contract_injected",
                        idea_id=idea_id,
                        chars=len(contract),
                    )
            # REQ.150: targeted repo context from the design's file_plan,
            # with the legacy full snapshot as fallback.
            from app.services.build_service import scoped_repo_context

            snapshot = scoped_repo_context(build_root, design=design_data)
            if snapshot:
                supporting_material += "\n\n" + snapshot
                logger.info(
                    "build_repo_context_injected",
                    idea_id=idea_id,
                    target=build_target.name,
                    chars=len(snapshot),
                )

        # REQ.140: user comments are requirements, not decoration. They
        # already appear in build_idea_context; an explicit block makes
        # them harder for a small model to skip on code/document runs.
        requirement_block = ""
        if action_type in ("PRD_DOC", "DESIGN_DOC", "BUILD_CODE", "BUILD_AUDIT"):
            from app.models import Comment

            requirements = [
                str(c.body or "").strip()
                for c in Comment.query.filter_by(
                    idea_id=idea.id,
                    is_deleted=False,
                    is_ignored=False,
                    scope="idea",
                )
                .order_by(Comment.created_at.asc())
                .all()
                if str(c.body or "").strip()
            ]
            if requirements:
                requirement_block = (
                    "\n\n### USER REQUIREMENTS (from comments — address every one, "
                    "keep what already works):\n"
                    + "\n".join(f"- {r[:600]}" for r in requirements[:20])
                )
        user_prompt = prompt_template.render(
            ORIGINAL_IDEA_CONTENT=idea.raw_content,
            SUPPORTING_MATERIAL=supporting_material,
            BUILD_STAGE_INSTRUCTION=(
                build_stage_instruction((extra_context or {}).get("build_stage"))
                if action_type == "BUILD_CODE"
                else ""
            ),
        )
        if requirement_block:
            user_prompt += requirement_block
        # Rerun answers (PRD_DOC open questions): appended verbatim so the
        # model regenerates with the human's input. Ignored if empty.
        answers = (extra_context or {}).get("answers") or []
        if answers:
            numbered = "\n".join(f"{i + 1}. {a}" for i, a in enumerate(answers))
            user_prompt += (
                "\n\n### USER ANSWERS (use these to resolve open questions):\n"
                + numbered
            )
        # Selected opencode skills + guideline docs (admin run dialog).
        # Injected after the brief so they steer generation; capped so a
        # large selection cannot blow the context window.
        skill_names = (
            (extra_context or {}).get("skills") or merged_cfg.get("skills") or []
        )
        guideline_names = (
            (extra_context or {}).get("guidelines")
            or merged_cfg.get("guidelines")
            or []
        )
        if skill_names or guideline_names:
            from app.services.discovery import read_guideline, read_skill_body

            injection_budget = 6000
            chunks = []
            for name in list(dict.fromkeys(skill_names))[:20]:
                body = (read_skill_body(name) or "")[:injection_budget]
                if not body:
                    continue
                chunks.append(f"Skill '{name}':\n{body}")
                injection_budget -= len(chunks[-1])
                if injection_budget <= 0:
                    break
            for name in list(dict.fromkeys(guideline_names))[:20]:
                if injection_budget <= 0:
                    break
                body = (read_guideline(name) or "")[:injection_budget]
                if not body:
                    continue
                chunks.append(f"Guideline '{name}':\n{body}")
                injection_budget -= len(chunks[-1])
            if chunks:
                user_prompt += (
                    "\n\n### SELECTED SKILLS & GUIDELINES "
                    "(follow these while generating):\n" + "\n\n".join(chunks)
                )
            logger.info(
                "action_context_injected",
                idea_id=idea_id,
                action_type=action_type,
                skills=skill_names,
                guidelines=guideline_names,
            )
        # BUG.115 slice 3: boot-repair regeneration — the previous written
        # version failed verification; feed its boot log back so the new
        # manifest fixes that exact failure.
        repair_feedback = (extra_context or {}).get("repair_feedback")
        if repair_feedback:
            failure_kind = (extra_context or {}).get(
                "repair_failure_kind"
            ) or "boot failure"
            heading = (
                "PREVIOUS BUILD FAILED TESTS"
                if failure_kind == "test_failure"
                else "PREVIOUS BUILD FAILED TO BOOT"
            )
            fix_hint = (
                "Fix the generated source and requirements so the failing "
                "checks pass; do not rewrite the generated tests."
                if failure_kind == "test_failure"
                else "Fix the root cause of that failure in this manifest "
                "(missing dependencies belong in requirements.txt; "
                "keep everything that already worked)."
            )
            user_prompt += (
                f"\n\n### {heading} ({failure_kind}):\n"
                f"{str(repair_feedback)[:4000]}\n{fix_hint}"
            )
        # REQ.151: feed ordered adversarial blockers into the single allowed
        # BUILD_CODE regeneration.
        audit_feedback = (extra_context or {}).get("audit_feedback")
        if audit_feedback:
            user_prompt += (
                "\n\n### PREVIOUS BUILD FAILED ADVERSARIAL AUDIT (ordered blockers):\n"
                + str(audit_feedback)[:3000]
                + "\nFix every blocker while keeping the contracted routes and "
                "non-goals intact, then return the complete manifest."
            )
        base_prompt = get_base_prompt()
        # Model/provider/prompt_config come from the canonical resolution
        # above (explicit run args win); do NOT re-derive them here — a
        # duplicate ternary once silently discarded model_override for
        # prompt-less ideas while the log line above showed the right values.
        prompt_config = provider_cfg

        # Analytical actions run cold: precision over creativity. Cap the
        # prompt's temperature at 0.3 (a lower setting is respected).
        # Stage config overrides the prompt values before the cap.
        options = (
            _generation_options(prompt_config, merged_cfg) if prompt_config else None
        )
        if options is None:
            options = {"temperature": 0.3}
            # Prompt-less ideas (children, manual ideas) still honour the
            # release/stage panel for params.
            for key in ("top_p", "num_predict", "num_ctx"):
                if merged_cfg.get(key) is not None:
                    options[key] = merged_cfg[key]
        chosen_temp = merged_cfg.get("temperature")
        if chosen_temp is None:
            chosen_temp = options.get("temperature", 0.3)
        options["temperature"] = min(chosen_temp, 0.3)
        # Secondary outputs (competitor lists, 7-section PRDs) are far longer
        # than ideas: floor output tokens at 4000 so generation isn't cut off
        # mid-object (truncated JSON fails validation unrecoverably). A higher
        # per-prompt setting is respected.
        # Complex actions (BMC, GTM, Hypothesis, Market Sizing, Competitors)
        # need more tokens. Five Forces and PESTEL also run long on verbose
        # models (truncated JSON observed in prod) — same floor.
        complex_actions = {
            "BUSINESS_MODEL_CANVAS",
            "GTM_STRATEGY",
            "HYPOTHESIS_TEST",
            "MARKET_SIZING",
            "COMPETITORS",
            "FIVE_FORCES",
            "PESTEL",
        }
        min_tokens = 8000 if action_type in complex_actions else 4000
        if action_type == "BUILD_CODE":
            # Manifests dwarf other outputs: raise the floor so file
            # contents are not cut off mid-object (schema caps apply too).
            min_tokens = 16000
        if route.role == "utility":
            min_tokens = 800
        options["num_predict"] = max(options.get("num_predict") or 0, min_tokens)
        # REQ.134: heavy code models unload sooner after a build; other
        # roles keep the prompt/default residency (2h).
        if route.role == "code":
            keep_alive = os.getenv("CODE_MODEL_KEEP_ALIVE", "15m")
        else:
            keep_alive = (
                prompt_config.keep_alive
                if prompt_config and prompt_config.keep_alive
                else "2h"
            )

        # Call Ollama (same generation params as scheduled runs when known).
        try:
            validated = _call_and_validate(user_prompt)
        except ValidationError as e:
            # One strict retry: show the model its schema errors. Blind
            # autoretry below would just repeat the identical prompt.
            if _retries_so_far() > 0:
                raise
            logger.warning(
                "validation_failed_retrying",
                idea_id=idea_id,
                action_type=action_type,
                error=str(e)[:500],
                raw_snippet=last_raw["text"][:120],
            )
            strict_prompt = (
                user_prompt
                + "\n\n"
                + get_internal_prompt("strict_retry").render(
                    ERRORS=str(e)[:1500],
                    SKELETON=_required_json_keys_skeleton(action_type),
                )
            )
            # One retry without JSON mode before giving up. Plain mode is
            # validated exactly like JSON mode after fence stripping.
            validated = _call_and_validate(strict_prompt, use_json_mode=False)

        # BUILD_CODE gets a deterministic contract before a preview is stored:
        # a server-authored AGENTS.md plus mechanical lint. A model-produced
        # AGENTS.md is never trusted — it is replaced with the derived one.
        dep_warnings: list[str] = []
        if action_type == "BUILD_CODE":
            from app.schemas.ollama_schemas import BuildFile
            from app.services.build_agents import render_agents_md
            from app.services.build_dependencies import repair_requirements
            from app.services.build_manifest_checks import (
                BuildManifestError,
                ensure_manifest_files,
            )

            def _finalise_build(draft):  # type: ignore[no-untyped-def]
                """Repair deps, inject AGENTS.md, lint. Returns warnings;
                raises BuildManifestError with every problem found."""
                warnings: list[str] = []
                draft_files = [f.model_dump() for f in draft.files]
                for f in draft.files:
                    if str(f.path).endswith("requirements.txt"):
                        fixed, file_warnings = repair_requirements(f.content or "")
                        f.content = fixed
                        warnings.extend(file_warnings)
                # BUG.115 slice 1: auto-add requirements for known imports
                # (e.g. flask_cors -> Flask-Cors) before lint; unmapped
                # imports stay as lint problems for the retry loop.
                from app.services.build_dependencies import (
                    add_missing_import_packages,
                )
                from app.services.build_service import existing_repo_files

                repo_files = (
                    existing_repo_files(str(build_root))
                    if build_root is not None
                    else []
                )
                for package in add_missing_import_packages(
                    draft.files, existing_files=repo_files
                ):
                    warnings.append(
                        f"Added missing dependency {package} "
                        "(imported but not in requirements)."
                    )
                # BUG.120: deterministic SQLAlchemy config-key repair.
                from app.services.build_dependencies import (
                    repair_create_all,
                    repair_create_engine_calls,
                    repair_duplicate_app_assignments,
                    repair_init_db_call,
                    repair_missing_os_import,
                    repair_model_to_dict,
                    repair_sqlalchemy_config,
                    repair_sqlite_column_types,
                    repair_sqlite_row_usage,
                    sanitize_known_bad_packages,
                )

                warnings.extend(repair_sqlalchemy_config(draft.files))
                warnings.extend(repair_create_engine_calls(draft.files))
                warnings.extend(repair_duplicate_app_assignments(draft.files))
                warnings.extend(repair_create_all(draft.files))
                warnings.extend(repair_model_to_dict(draft.files))
                warnings.extend(repair_missing_os_import(draft.files))
                warnings.extend(repair_init_db_call(draft.files))
                warnings.extend(repair_sqlite_row_usage(draft.files))
                warnings.extend(repair_sqlite_column_types(draft.files))
                warnings.extend(sanitize_known_bad_packages(draft.files))
                from app.services.build_file_helpers import repair_late_routes

                warnings.extend(repair_late_routes(draft.files))
                draft.files = [
                    (
                        f
                        if isinstance(f, BuildFile)
                        else BuildFile(path=f["path"], content=f["content"])
                    )
                    for f in draft.files
                ]
                try:
                    draft.build_stage = int(
                        (extra_context or {}).get("build_stage") or 1
                    )
                except (TypeError, ValueError):
                    draft.build_stage = 1
                # REQ.149: contract-backed AGENTS.md and deterministic
                # OpenCode guardrails; any model-authored copy is replaced.
                from app.services.build_opencode_config import SCAFFOLD_FILES

                app_files = [
                    f
                    for f in draft.files
                    if f.path != "AGENTS.md" and f.path not in SCAFFOLD_FILES
                ]
                # BUG.195: cap model files before appending server scaffold.
                check_scaffold_file_cap(len(app_files))
                draft.files = (
                    app_files
                    + [
                        BuildFile(
                            path="AGENTS.md",
                            content=render_agents_md(
                                [f.model_dump() for f in app_files],
                                build_target.name if build_target is not None else None,
                                design=(
                                    design.result_data if design is not None else None
                                ),
                            ),
                        )
                    ]
                    + [
                        BuildFile(path=path, content=content)
                        for path, content in SCAFFOLD_FILES.items()
                    ]
                )
                # REQ.144: completeness lint sees the current Design (UI
                # gate) and any UI the repo already provides (incremental
                # builds need not restate existing screens).
                from app.services.build_manifest_checks import manifest_has_ui
                from app.services.build_service import existing_repo_files

                existing_files = repo_files
                repo_ui = manifest_has_ui(existing_files)
                # REQ.150: reject incremental previews that drop working
                # contracted routes.
                from app.services.build_tests import _routes

                existing_routes = _routes(existing_files)
                existing_modules = {
                    str(f.get("path") or "").rsplit("/", 1)[-1][:-3]
                    for f in existing_files
                    if isinstance(f, dict)
                    and str(f.get("path") or "").endswith(".py")
                    and not str(f.get("path") or "").endswith("__init__.py")
                }
                contract_routes = [
                    (str(e.get("method") or ""), str(e.get("path") or ""))
                    for e in (
                        (design.result_data if design is not None else None) or {}
                    ).get("endpoint_specs")
                    or []
                    if isinstance(e, dict)
                ]
                ensure_manifest_files(
                    [f.model_dump() for f in draft.files],
                    require_agents_md=True,
                    existing_modules=existing_modules,
                    design=design.result_data if design is not None else None,
                    existing_ui=repo_ui,
                    contract_routes=contract_routes,
                    existing_routes=existing_routes,
                    existing_files=existing_files,
                )
                # REQ.142: the Design contract is enforceable, not advisory.
                from app.services.build_contract import (
                    contract_endpoints,
                    contract_violations,
                )

                required = contract_endpoints(
                    design.result_data if design is not None else {}
                )
                missing = contract_violations(
                    [f.model_dump() for f in draft.files], required
                )
                if missing:
                    raise BuildManifestError(
                        "missing contracted routes: " + ", ".join(missing)
                    )
                return warnings

            # Lint-feedback regenerations (BUG.110, strengthened BUG.118):
            # up to two retries showing the deterministic problems plus
            # the offending lines, escalating on the second. Dec 15
            # evidence: gemma3 re-emitted stubs after a single retry.
            # BUG.172: lint messages, retry prompts and retry logs all
            # share the same narrowed placeholder report.
            from app.services.build_manifest_checks import (
                placeholder_offending_lines,
            )

            lint_attempt = 0
            max_lint_retries = max_build_lint_retries(provider)
            while True:
                try:
                    dep_warnings = _finalise_build(validated)
                    break
                except BuildManifestError as exc:
                    if _retries_so_far() > 0 or lint_attempt >= max_lint_retries:
                        if (extra_context or {}).get("repair_feedback"):
                            logger.warning(
                                "boot_repair_regeneration_failed",
                                idea_id=idea_id,
                                error=str(exc)[:200],
                            )
                        reason = f"Build preview rejected: {exc}"
                        _record_failure(run_id, reason)
                        _raise_if_pipeline(run_id, reason)
                        return
                    lint_attempt += 1
                    offending = placeholder_offending_lines(validated.files)
                    logger.warning(
                        "build_manifest_retrying",
                        idea_id=idea_id,
                        attempt=lint_attempt,
                        error=str(exc)[:500],
                        offending=offending,
                    )
                    escalation = (
                        "\nThis is the second rejection. Do not leave any "
                        "function, route or file as a stub: write simple, "
                        "complete implementations even if they are minimal, "
                        "rather than TODO comments or `pass` bodies."
                        if lint_attempt >= max_lint_retries
                        else ""
                    )
                    retry_prompt = (
                        user_prompt
                        + "\n\nYour previous build manifest was rejected by "
                        "deterministic checks:\n"
                        + str(exc)[:2000]
                        + (
                            "\nOffending lines:\n" + "\n".join(offending)
                            if offending
                            else ""
                        )
                        + "\nFix every problem and regenerate the complete "
                        "manifest. No TODO/FIXME/placeholder text anywhere."
                        + escalation
                    )
                    validated = _call_and_validate(retry_prompt)

        # Drop re-asked questions: anything already answered on a prior
        # version must not come back (models repeat them despite prompt
        # instructions). Deterministic, independent of model compliance.
        if action_type in ("PRD_DOC", "DESIGN_DOC"):
            validated = _drop_answered_questions(validated, idea.id, action_type)

        # Store result. PRD/DESIGN_DOC/BUILD_CODE are versioned: supersede the
        # current version instead of deleting history, so per-document
        # comment threads stay pinned to their version.
        if action_type == "BUILD_CODE" and build_target is not None:
            validated.target_name = build_target.name
            validated.target_path = str(build_root)
            from app.services.build_service import server_path

            validated.target_host_path = server_path(str(build_root))
        current = SecondaryActionResult.query.filter_by(
            idea_id=idea.id, action_type=action_type, is_current=True
        ).all()
        next_version = max([r.version for r in current], default=0) + 1
        for r in current:
            r.is_current = False
        result_data = validated.model_dump()
        if action_type == "BUILD_CODE" and dep_warnings:
            result_data["dependency_warnings"] = dep_warnings
        result = SecondaryActionResult(
            idea_id=idea.id,
            action_type=action_type,
            model_used=model,
            provider_used=provider,
            result_data=result_data,
            version=next_version,
            is_current=True,
            answers=(
                _accumulate_answers(idea.id, action_type, answers) or None
                if action_type in ("PRD_DOC", "DESIGN_DOC")
                else answers or None
            ),
            skills_used=list(dict.fromkeys(skill_names)) or None,
            guidelines_used=list(dict.fromkeys(guideline_names)) or None,
            target_id=(
                str(build_target.id)
                if action_type == "BUILD_CODE" and build_target is not None
                else None
            ),
            target_name=(
                build_target.name
                if action_type == "BUILD_CODE" and build_target is not None
                else None
            ),
            instance_id=idea.instance_id,
        )
        db.session.add(result)

        # If feasibility score, update idea
        if action_type == "FEASIBILITY_SCORE":
            idea.feasibility_score = validated.overall_score

        db.session.commit()
        if run is not None:
            run.mark_success()
            db.session.commit()
        logger.info(
            "secondary_action_completed", idea_id=idea_id, action_type=action_type
        )
        if action_type == "BUILD_AUDIT":
            from app.services.build_audit import (
                audit_block_reasons,
                store_audit_findings,
            )

            preview_id = (extra_context or {}).get("preview_id")
            try:
                preview = (
                    db.session.get(SecondaryActionResult, uuid.UUID(str(preview_id)))
                    if preview_id
                    else None
                )
            except (ValueError, TypeError):
                preview = None
            if preview is None:
                preview = SecondaryActionResult.query.filter_by(
                    idea_id=idea.id, action_type="BUILD_CODE", is_current=True
                ).first()
            if preview is not None:
                findings = store_audit_findings(preview, validated, model, provider)
                data = dict(preview.result_data or {})
                if findings["verdict"] == "block":
                    reasons = audit_block_reasons(findings)
                    # REQ.156: when the release pipeline supplies audit_context
                    # it owns the single regeneration cap (entry["audit_retries"]);
                    # do not also regenerate inside the audit task.
                    if (
                        (extra_context or {}).get("audit_final")
                        or (extra_context or {}).get("audit_retry")
                        or (extra_context or {}).get("audit_context")
                    ):
                        data["audit_blocked"] = True
                        preview.result_data = data
                        db.session.commit()
                        _record_failure(
                            run_id, "<BUILD_AUDIT>: " + "; ".join(reasons[:5])
                        )
                    else:
                        # One regeneration with the ordered blockers fed back.
                        from app.services.idea_helpers import _enqueue_action

                        _enqueue_action(
                            idea,
                            "BUILD_CODE",
                            {
                                "target_id": (extra_context or {}).get("target_id")
                                or str(preview.target_id or ""),
                                "build_stage": (extra_context or {}).get(
                                    "build_stage", 1
                                ),
                                "audit_feedback": "\n".join(reasons[:8]),
                                "audit_retry": True,
                                "auto_audit": True,
                                "audit_final": True,
                            },
                            triggered_by="auto",
                        )
                else:
                    data["audit_blocked"] = False
                    preview.result_data = data
                    db.session.commit()
        if (
            action_type == "BUILD_CODE"
            and build_root
            and (extra_context or {}).get("auto_audit")
        ):
            from app.services.build_audit import enqueue_build_audit

            try:
                enqueue_build_audit(
                    idea,
                    result,
                    build_root,
                    final=bool((extra_context or {}).get("audit_final")),
                )
            except Exception as exc:
                logger.warning(
                    "build_audit_enqueue_failed",
                    idea_id=idea_id,
                    error=str(exc)[:200],
                )
        if action_type in ("PRD_DOC", "DESIGN_DOC", "BUILD_CODE"):
            try:
                from app.services.embedding_service import index_artefact

                index_artefact(idea, action_type, result.version, result.result_data)
            except Exception:
                logger.warning(
                    "artefact_index_failed",
                    idea_id=str(idea.id),
                    action_type=action_type,
                )
        if action_type == "USER_STORIES":
            try:
                from app.services.idea_documents import store_user_stories

                store_user_stories(idea, result.result_data)
            except Exception:
                logger.warning("user_stories_document_failed", idea_id=str(idea.id))
        try:
            from app.services.notifications import emit

            emit(
                idea.instance_id,
                "new_analysis",
                "idea",
                idea.id,
                {"reference_code": idea.reference_code, "action_type": action_type},
            )
        except Exception:
            logger.warning("analysis_notification_failed", idea_id=str(idea.id))

    except json.JSONDecodeError as e:
        if self.request.retries == 0 and not is_pipeline_child:
            logger.warning(
                "json_decode_failed_retrying",
                idea_id=idea_id,
                action_type=action_type,
                error=str(e),
            )
            raise self.retry(exc=e, countdown=5)
        logger.error(
            "json_decode_failed_final",
            idea_id=idea_id,
            action_type=action_type,
            error=str(e),
        )
        _record_failure(run_id, f"Invalid model output: {e}")
        raise
    except OllamaError as exc:
        if action_type == "BUILD_AUDIT":
            return _audit_fail_open(
                idea, extra_context, run_id, model, provider, str(exc)
            )
        # Re-raise OllamaError so autoretry can handle it; _record_failure will include body on final attempt
        raise
    except Retry:
        # Budget-queue self.retry(): not a failure, hand back to Celery.
        raise
    except _AbortAction as e:
        # Budget/config failures are already recorded on the run; just
        # propagate to the pipeline so the parent also fails.
        _raise_if_pipeline(run_id, str(e))
        return
    except _PipelineStepFailed:
        # Already carries the child's reason; do not record it twice.
        raise
    except Exception as e:
        logger.error(
            "secondary_action_error",
            idea_id=idea_id,
            action_type=action_type,
            error=str(e),
        )
        if action_type == "BUILD_AUDIT":
            return _audit_fail_open(
                idea, extra_context, run_id, model, provider, str(e)
            )
        # Roll back first: a failed commit above poisons the session, and
        # without this mark_failed raises PendingRollbackError, orphaning
        # the run as RUNNING. _final_attempt() is checked before touching
        # the session: any query on a poisoned session raises.
        if _final_attempt():
            _record_failure(run_id, e)
        raise
    finally:
        if not hosted:
            client.close()


@celery.task(base=BaseTask, name="app.tasks.ollama_tasks.check_due_prompts")
def check_due_prompts():
    """Check for due prompts and enqueue generation tasks."""
    from datetime import datetime, timedelta, timezone

    from app.models import PromptRun, PromptRunStatus

    now = datetime.now(timezone.utc)

    # Reconcile orphans: runs whose worker died or whose job was lost stay
    # PENDING/RUNNING forever and lie on the dashboard. BUG.193: attached
    # OpenCode runs need the long ceiling (60 min by default). BUG.200:
    # ollama/code/default runs finish in minutes, so use a much shorter
    # threshold for them — a deploy-interrupted BUILD_REVIEW must not sit
    # as RUNNING for an hour.
    from flask import current_app

    from app.models.types import ensure_aware

    opencode_after = max(
        3600, int(current_app.config.get("OPENCODE_TIME_LIMIT", 2820)) + 600
    )
    fast_after = int(current_app.config.get("ORPHAN_FAST_QUEUE_SECONDS", 1200))
    try:
        stale_pending = []
        for run in PromptRun.query.filter(
            PromptRun.status.in_([PromptRunStatus.PENDING, PromptRunStatus.RUNNING])
        ).all():
            if run.created_at is None:
                continue
            limit = (
                opencode_after
                if (run.queue == "opencode" or run.provider == "opencode")
                else fast_after
            )
            if ensure_aware(run.created_at) < now - timedelta(seconds=limit):
                stale_pending.append(run)
        for stale in stale_pending:
            stale.mark_failed(
                "Orphaned: no live job (worker restarted or queue purged)"
            )
            # BUG.125: an orphaned auto-repair never actually attempted a
            # repair — release its one-shot flag so Re-verify can retry.
            if str(stale.triggered_by or "") == "auto-repair":
                from app.models import SecondaryActionResult

                for row in SecondaryActionResult.query.filter_by(
                    idea_id=stale.idea_id, is_current=True
                ).all():
                    verification = (row.result_data or {}).get("verification")
                    if isinstance(verification, dict) and verification.get(
                        "repair_attempted"
                    ):
                        verification.pop("repair_attempted", None)
                        row.result_data = {
                            **(row.result_data or {}),
                            "verification": verification,
                        }
        if stale_pending:
            db.session.commit()
            logger.info("reconciled_orphaned_runs", count=len(stale_pending))
    except Exception as e:
        logger.warning("orphan_reconcile_failed", error=str(e))
        db.session.rollback()

    due_prompts = PromptConfig.query.filter(
        PromptConfig.is_active == True,
        PromptConfig.next_run_at <= now,
    ).all()

    from app.models import PromptRun, PromptRunStatus

    enqueued = 0
    for prompt in due_prompts:
        # Expired/suspended instances stop generating (reads stay open).
        from app.utils.tenancy import instance_expired

        if prompt.instance_id is not None and instance_expired(prompt.instance_id):
            continue
        # Skip prompts that already have a live run: without this, every
        # 60s tick re-enqueues them and the queue grows without bound.
        live = PromptRun.query.filter(
            PromptRun.prompt_config_id == prompt.id,
            PromptRun.status.in_([PromptRunStatus.PENDING, PromptRunStatus.RUNNING]),
        ).count()
        if live:
            continue
        run = PromptRun(
            prompt_config_id=prompt.id,
            triggered_by="schedule",
            instance_id=prompt.instance_id,
        )
        db.session.add(run)
        db.session.commit()
        job = enqueue_generation(
            generate_idea,
            [str(prompt.id)],
            {
                "run_id": str(run.id),
                "instance_id": str(prompt.instance_id) if prompt.instance_id else None,
            },
            prompt.provider,
        )
        run.job_id = job.id
        # Advance the schedule at enqueue time, not only on success. A run
        # whose worker died never completes, and the prompt would otherwise
        # stay due: every reconcile (45 min) would queue another run.
        prompt.next_run_at = datetime.now(timezone.utc) + timedelta(
            minutes=prompt.interval_minutes
        )
        db.session.commit()
        enqueued += 1

    logger.info("checked_due_prompts", due=len(due_prompts), enqueued=enqueued)


@celery.task(
    bind=True,
    base=BaseTask,
    name="app.tasks.ollama_tasks.backfill_embeddings",
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=600,
    max_retries=3,
)
def backfill_embeddings(self, batch_size: int = 10) -> dict:
    """Generate embeddings for all ideas that don't have them.

    Returns stats: {"processed": int, "succeeded": int, "failed": int}
    """
    import asyncio

    from app.services.embedding_service import get_embedding_service

    svc = get_embedding_service()
    return asyncio.run(svc.backfill_embeddings(batch_size=batch_size))


@celery.task(
    bind=True,
    base=BaseTask,
    name="app.tasks.ollama_tasks.backfill_artefact_embeddings",
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=600,
    max_retries=2,
)
def backfill_artefact_embeddings(self: Any, batch_size: int = 50) -> dict:
    """Vectorise stored Brief/Design/Build results that have no embedding.

    Idempotent: rows that already have an ArtefactEmbedding row for their
    (idea, action_type, version) are skipped, so the task can be re-run
    after a partial failure. Returns processed/succeeded/failed counts.
    """
    from sqlalchemy import and_

    from app.models import ArtefactEmbedding, SecondaryActionResult
    from app.services.embedding_service import index_artefact

    stats = {"processed": 0, "succeeded": 0, "failed": 0}
    rows = (
        db.session.query(SecondaryActionResult)
        .outerjoin(
            ArtefactEmbedding,
            and_(
                ArtefactEmbedding.idea_id == SecondaryActionResult.idea_id,
                db.cast(ArtefactEmbedding.action_type, db.String)
                == db.cast(SecondaryActionResult.action_type, db.String),
                ArtefactEmbedding.version == SecondaryActionResult.version,
            ),
        )
        .filter(
            ArtefactEmbedding.id.is_(None),
            db.cast(SecondaryActionResult.action_type, db.String).in_(
                ("PRD_DOC", "DESIGN_DOC", "BUILD_CODE")
            ),
        )
        .order_by(SecondaryActionResult.executed_at.desc())
        .limit(batch_size)
        .all()
    )
    for row in rows:
        idea = db.session.get(Idea, row.idea_id)
        if idea is None:
            continue
        stats["processed"] += 1
        try:
            if index_artefact(
                idea, row.action_type, row.version, row.result_data or {}
            ):
                stats["succeeded"] += 1
            else:
                stats["failed"] += 1
        except Exception as exc:
            stats["failed"] += 1
            logger.warning(
                "artefact_backfill_failed",
                idea_id=str(idea.id),
                action_type=str(row.action_type),
                error=str(exc)[:200],
            )
    logger.info("artefact_backfill_complete", **stats)
    return stats

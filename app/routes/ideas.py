import json
import os
import random
import string
import uuid
from datetime import datetime, timedelta, timezone

from flask import Blueprint, Response, current_app, g, request, stream_with_context
from flask_jwt_extended import get_jwt_identity
from flask_limiter.util import get_remote_address
from sqlalchemy import and_, asc, desc, func, or_

from app.extensions import db, limiter
from app.models import (
    Comment,
    Idea,
    IdeaEdit,
    IdeaStatusHistory,
    PromptRun,
    PromptRunStatus,
    SecondaryActionResult,
    User,
    Vote,
)
from app.models.enums import IdeaStatus
from app.services.internal_prompts import get_internal_prompt
from app.services.structured_fields import (
    STRUCTURED_FIELD_ALIASES,
    StructuredFieldError,
    normalize_structured_fields,
)
from app.utils.decorators import (
    _membership_allows_admin,
    admin_required,
    require_permission,
    token_required,
)
from app.utils.responses import api_accepted, api_created, api_error, api_ok
from app.utils.tenancy import apply_scope, check_access, current_instance_role, stamp

bp = Blueprint("ideas", __name__)
from app.services.idea_helpers import (  # noqa: F401
    _chat_enabled_for,
    _chat_gate,
    _chat_provider_error,
    _chat_rate_key,
    _check_action_allowed,
    _enqueue_action,
    _get_user_vote,
    _maybe_push_on_scale,
    _resolve_build_target,
)


@bp.route("/search/semantic", methods=["POST"])
@token_required
def semantic_search(user):
    """Search ideas and stored artefacts by meaning, scoped to the instance."""
    from app.services.embedding_service import (
        artefact_text,
        find_similar_artefacts,
        get_embedding_service,
    )
    from app.utils.tenancy import current_instance_id

    data = request.get_json(silent=True) or {}
    query = str(data.get("query") or "").strip()
    if not query:
        return api_error("query is required.", status_code=400)
    try:
        limit = max(1, min(int(data.get("limit") or 10), 30))
    except (TypeError, ValueError):
        limit = 10
    types = data.get("types")
    types = [str(t) for t in types] if isinstance(types, list) else None
    instance_id = current_instance_id()
    svc = get_embedding_service()
    vector = svc.generate_embedding_sync(query, instance_id=instance_id)

    hits = []
    for idea, score in svc.find_similar_to_embedding(
        vector, threshold=0.75, limit=limit, instance_id=instance_id
    ):
        hits.append(
            {
                "kind": "idea",
                "idea_id": str(idea.id),
                "reference_code": idea.reference_code,
                "title": idea.prompt_title,
                "snippet": (idea.excerpt(limit=200) or ""),
                "score": round(float(score), 3),
            }
        )
    for idea, row, score in find_similar_artefacts(
        vector, threshold=0.75, limit=limit, instance_id=instance_id, types=types
    ):
        hits.append(
            {
                "kind": row.action_type,
                "idea_id": str(idea.id),
                "reference_code": idea.reference_code,
                "title": idea.prompt_title,
                "version": row.version,
                "snippet": artefact_text(row.action_type, row.result_data)[:200],
                "score": round(float(score), 3),
            }
        )
    hits.sort(key=lambda hit: hit["score"], reverse=True)
    return api_ok({"hits": hits[:limit]})


@bp.route("/ideas", methods=["GET"])
@token_required
def list_ideas(user):
    """List ideas with pagination, filtering, and sorting."""
    page = request.args.get("page", 1, type=int)
    limit = request.args.get("limit", 20, type=int)
    status = request.args.get("status")
    sort_by = request.args.get("sort_by", "created_at")
    search = request.args.get("search")
    prompt_config_id = request.args.get(
        "prompt_config_id", type=lambda x: uuid.UUID(x) if x else None
    )
    model = request.args.get("model")

    query = apply_scope(Idea.query, Idea)

    if status and status.upper() in ("ACTIVE", "ACTIVE_ONLY"):
        # ACTIVE_ONLY is a frontend-only filter - exclude dropped/archived ideas
        query = query.filter(Idea.status.notin_(["DROP", "ARCHIVE"]))
    elif status and status.upper() != "ALL":
        query = query.filter(Idea.status == status.upper())
    # 'ALL' (or absent) means no status filter.
    if search:
        like = f"%{search}%"
        query = query.filter(
            or_(
                Idea.reference_code.ilike(like),
                Idea.prompt_title.ilike(like),
                Idea.raw_content.ilike(like),
            )
        )
    if prompt_config_id:
        query = query.filter(Idea.prompt_config_id == prompt_config_id)
    if model:
        from app.models import PromptConfig

        query = query.join(
            PromptConfig, Idea.prompt_config_id == PromptConfig.id
        ).filter(PromptConfig.model_name == model)

    # Sorting (matches the dashboard sort dropdown values)
    if sort_by == "votes":
        query = query.order_by(desc(Idea.net_score), desc(Idea.created_at))
    elif sort_by == "-votes":
        query = query.order_by(asc(Idea.net_score), desc(Idea.created_at))
    elif sort_by == "comments":
        query = query.order_by(desc(Idea.comments_count), desc(Idea.created_at))
    elif sort_by == "-created_at":
        query = query.order_by(asc(Idea.created_at))
    else:
        query = query.order_by(desc(Idea.created_at))

    if (request.args.get("mine") or "").strip().lower() in ("1", "true", "yes"):
        # My ideas: created, voted, or commented by me.
        from app.models import Comment as _Comment
        from app.models import Vote as _Vote

        query = query.filter(
            or_(
                Idea.created_by_id == user.id,
                Idea.id.in_(
                    db.session.query(_Vote.idea_id).filter(_Vote.user_id == user.id)
                ),
                Idea.id.in_(
                    db.session.query(_Comment.idea_id).filter(
                        _Comment.user_id == user.id
                    )
                ),
            )
        )

    pagination = query.paginate(page=page, per_page=limit, error_out=False)

    ideas_data = []
    from app.models import PromptRun, PromptRunStatus

    for idea in pagination.items:
        user_vote = _get_user_vote(user.id, idea.id)
        d = idea.to_dict(user_vote=user_vote)
        pending = PromptRun.query.filter(
            PromptRun.idea_id == idea.id,
            PromptRun.status.in_([PromptRunStatus.PENDING, PromptRunStatus.RUNNING]),
        ).count()
        d["pending_runs"] = pending
        ideas_data.append(d)

    return api_ok(
        {
            "ideas": ideas_data,
            "total": pagination.total,
            "page": pagination.page,
            "pages": pagination.pages,
        }
    )


@bp.route("/dashboard", methods=["GET"])
@token_required
def dashboard(user):
    """Summary data for the role-based dashboard."""
    from sqlalchemy import func

    from app.models import Idea, PromptRun

    iid_scope = None
    from app.utils.tenancy import current_instance_id

    iid = current_instance_id()
    idea_q = Idea.query
    if iid is not None:
        idea_q = idea_q.filter(Idea.instance_id == iid)

    # Ideas by status
    by_status = {}
    q = db.session.query(Idea.status, func.count(Idea.id))
    if iid is not None:
        q = q.filter(Idea.instance_id == iid)
    for status, count in q.group_by(Idea.status).all():
        key = status.value if hasattr(status, "value") else str(status)
        by_status[key] = count

    # Most voted (top 5)
    most_voted = (
        idea_q.order_by(Idea.net_score.desc(), Idea.created_at.desc()).limit(5).all()
    )
    most_voted_data = [
        {
            "id": str(i.id),
            "reference_code": i.reference_code,
            "prompt_title": i.prompt_title,
            # REQ.126: content line in the dashboard list.
            "summary": i.excerpt(),
            "net_score": i.net_score,
            "upvotes_count": i.upvotes_count,
            "downvotes_count": i.downvotes_count,
            "status": i.status.value if hasattr(i.status, "value") else str(i.status),
        }
        for i in most_voted
    ]

    most_commented = (
        idea_q.order_by(Idea.comments_count.desc(), Idea.created_at.desc())
        .limit(5)
        .all()
    )
    from app.models import Comment as _Comment

    most_commented_data = []
    for i in most_commented:
        latest = (
            _Comment.query.filter_by(idea_id=i.id)
            .order_by(_Comment.created_at.desc())
            .first()
        )
        latest_comment = None
        if latest is not None:
            latest_comment = {
                "id": str(latest.id),
                "body": latest.body,
                "created_at": (
                    latest.created_at.isoformat() if latest.created_at else None
                ),
                "author": (
                    latest.user.name or latest.user.email if latest.user else None
                ),
            }
            upvotes = (
                db.session.query(func.count(Vote.id))
                .filter(Vote.comment_id == latest.id, Vote.value == 1)
                .scalar()
            )
            downvotes = (
                db.session.query(func.count(Vote.id))
                .filter(Vote.comment_id == latest.id, Vote.value == -1)
                .scalar()
            )
            latest_comment["user_vote"] = (
                db.session.query(Vote.value)
                .filter(Vote.comment_id == latest.id, Vote.user_id == user.id)
                .scalar()
                or 0
            )
            latest_comment["upvotes_count"] = upvotes or 0
            latest_comment["downvotes_count"] = downvotes or 0
            latest_comment["net_votes"] = (upvotes or 0) - (downvotes or 0)
        most_commented_data.append(
            {
                "id": str(i.id),
                "reference_code": i.reference_code,
                "prompt_title": i.prompt_title,
                # REQ.127: content line above the latest comment.
                "summary": i.excerpt(),
                "comment_count": i.comments_count,
                "latest_comment": latest_comment,
                "status": (
                    i.status.value if hasattr(i.status, "value") else str(i.status)
                ),
            }
        )

    # Recent runs (last 10)
    run_q = PromptRun.query
    if iid is not None:
        run_q = run_q.filter(PromptRun.instance_id == iid)
    recent_runs = run_q.order_by(PromptRun.created_at.desc()).limit(10).all()
    recent_runs_data = []
    for r in recent_runs:
        idea = r.idea
        prompt = r.prompt_config
        recent_runs_data.append(
            {
                "id": str(r.id),
                "status": (
                    r.status.value if hasattr(r.status, "value") else str(r.status)
                ),
                "action_type": r.action_type,
                "provider": r.provider,
                "model": r.model,
                "duration_seconds": r.duration_seconds,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "idea_id": str(r.idea_id) if r.idea_id else None,
                "idea_reference": idea.reference_code if idea else None,
                "idea_title": idea.prompt_title if idea else None,
                # REQ.128: idea status goes in the title template.
                "idea_status": (
                    idea.status.value
                    if idea and hasattr(idea.status, "value")
                    else (str(idea.status) if idea else None)
                ),
                "prompt_title": prompt.title if prompt else None,
            }
        )

    from app.models import Bookmark

    bookmark_rows = Bookmark.query.filter_by(user_id=user.id)
    if iid is not None:
        bookmark_rows = bookmark_rows.filter_by(instance_id=iid)
    bookmark_rows = bookmark_rows.order_by(Bookmark.created_at.desc()).limit(10).all()
    bookmarked_ids = [row.idea_id for row in bookmark_rows]
    bookmarked_ideas = (
        {
            str(i.id): i
            for i in Idea.query.filter(Idea.id.in_(bookmarked_ids)).all()
            if check_access(i) is None
        }
        if bookmarked_ids
        else {}
    )
    bookmarks_data = []
    for row in bookmark_rows:
        idea = bookmarked_ideas.get(str(row.idea_id))
        if idea is None:
            continue
        bookmarks_data.append(
            {
                "id": str(idea.id),
                "reference_code": idea.reference_code,
                "prompt_title": idea.prompt_title,
                # REQ.133: content line in the shared dashboard template.
                "summary": idea.excerpt(),
                "status": (
                    idea.status.value
                    if hasattr(idea.status, "value")
                    else str(idea.status)
                ),
                "bookmarked_at": (
                    row.created_at.isoformat() if row.created_at else None
                ),
            }
        )

    return api_ok(
        {
            "by_status": by_status,
            "most_voted": most_voted_data,
            "most_commented": most_commented_data,
            "recent_runs": recent_runs_data,
            "bookmarks": bookmarks_data,
            "total_ideas": idea_q.count(),
        }
    )


@bp.route("/ideas", methods=["POST"])
@token_required
def create_idea(user):
    """Create a new idea manually.

    Available to all users with can_create_ideas=True (default).
    Format matches generated ideas: prompt_title, raw_content, structured_content (optional).
    """
    if not user.can_create_ideas:
        return api_error(
            "Manual idea creation is disabled for your account.", status_code=403
        )

    data = request.get_json() or {}

    from pydantic import ValidationError

    from app.schemas.api_schemas import IdeaCreateRequest

    try:
        IdeaCreateRequest.model_validate(data)
    except ValidationError as exc:
        return api_error("Invalid idea payload.", status_code=400, errors=exc.errors())

    prompt_title = (data.get("prompt_title") or "").strip()
    raw_content = (data.get("raw_content") or "").strip()
    structured_content = data.get("structured_content")

    # Child-idea fields (Scale-phase: Report a problem / Suggest an improvement)
    parent_id = data.get("parent_id")
    child_kind = (data.get("child_kind") or "").strip().lower() or None
    parent_idea = None
    if parent_id:
        try:
            parent_idea = Idea.query.get(uuid.UUID(str(parent_id)))
        except (ValueError, TypeError):
            parent_idea = None
        if parent_idea is None:
            return api_error("Parent idea not found.", status_code=404)
    if parent_idea is not None:
        denied = check_access(parent_idea)
        if denied is not None:
            return denied
        parent_status = (
            parent_idea.status.value
            if hasattr(parent_idea.status, "value")
            else str(parent_idea.status)
        )
        if parent_idea.child_kind:
            return api_error("Child ideas cannot have children.", status_code=400)
        if parent_status != "SCALE":
            return api_error(
                "Children can only be added to Scale-phase ideas.", status_code=400
            )
    if parent_idea is not None and not child_kind:
        return api_error("child_kind is required for child ideas.", status_code=400)
    if child_kind and child_kind not in ("enhancement", "bugfix"):
        return api_error(
            "child_kind must be 'enhancement' or 'bugfix'.", status_code=400
        )
    if child_kind and not parent_idea:
        return api_error("child_kind requires a parent_id.", status_code=400)

    if not prompt_title:
        return api_error("prompt_title is required.", status_code=400)
    if len(prompt_title) > 200:
        return api_error(
            "prompt_title must be 200 characters or fewer.", status_code=400
        )
    if not raw_content:
        return api_error("raw_content is required.", status_code=400)

    # Validate structured_content if provided (shared rules with PATCH/chat)
    if structured_content is not None:
        try:
            structured_content = normalize_structured_fields(structured_content)
        except StructuredFieldError as exc:
            return api_error(str(exc), status_code=400)

    # Generate reference code (IDEA-XXXX format)
    import random
    import string

    while True:
        ref_code = f"IDEA-{''.join(random.choices(string.digits, k=4))}"
        if not Idea.query.filter_by(reference_code=ref_code).first():
            break

    idea = Idea(
        reference_code=ref_code,
        prompt_title=prompt_title,
        raw_content=raw_content,
        structured_content=structured_content,
        status="SPARK",
        prompt_config_id=None,  # Manual ideas have no associated prompt config
        created_by_id=user.id,  # Authorship drives edit-own permissions.
        parent_id=parent_idea.id if parent_idea else None,
        child_kind=child_kind if parent_idea else None,
    )
    # A child stays in its parent's instance so scoping keeps them together.
    if parent_idea and parent_idea.instance_id:
        idea.instance_id = parent_idea.instance_id
    else:
        stamp(idea)

    db.session.add(idea)
    db.session.commit()

    return api_created(idea.to_dict(include_content=True, user_vote=None))


@bp.route("/ideas/upload", methods=["POST"])
@token_required
def upload_idea_file(user):
    """Create a new idea from an uploaded markdown or text file.

    The filename (without extension) becomes the title; the file body
    becomes the idea content. Only .md/.txt text files up to 10 MB are accepted.
    """
    if not user.can_create_ideas:
        return api_error(
            "Manual idea creation is disabled for your account.", status_code=403
        )

    if "file" not in request.files:
        return api_error("No file uploaded.", status_code=400)
    file = request.files["file"]
    if not file or not file.filename:
        return api_error("No file selected.", status_code=400)

    filename = file.filename
    if not (filename.lower().endswith(".md") or filename.lower().endswith(".txt")):
        return api_error(
            "Only .md (Markdown) or .txt (text) files are accepted.", status_code=400
        )

    # Size check (10 MB).
    file.seek(0, 2)
    size = file.tell()
    file.seek(0)
    if size > 10 * 1024 * 1024:
        return api_error("File must be under 10 MB.", status_code=413)
    if size == 0:
        return api_error("File is empty.", status_code=400)

    raw = file.read()
    if b"\x00" in raw:
        return api_error("File must be text, not binary.", status_code=400)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return api_error("File must be UTF-8 text.", status_code=400)

    title = os.path.splitext(filename)[0].strip() or filename
    if len(title) > 200:
        title = title[:200]
    content = text.strip()
    if not content:
        return api_error("File content is empty.", status_code=400)

    # Generate reference code
    import random
    import string

    while True:
        ref_code = f"IDEA-{''.join(random.choices(string.digits, k=4))}"
        if not Idea.query.filter_by(reference_code=ref_code).first():
            break

    idea = Idea(
        reference_code=ref_code,
        prompt_title=title,
        raw_content=content,
        status="SPARK",
        prompt_config_id=None,
        created_by_id=user.id,
    )
    stamp(idea)
    db.session.add(idea)
    db.session.commit()

    return api_created(idea.to_dict(include_content=True, user_vote=None))


@bp.route("/ideas/<uuid:idea_id>/build/check-overwrite", methods=["POST"])
@token_required
def check_build_overwrite(user, idea_id):
    """Report which preview files already exist in the target repo."""
    import uuid as _uuid

    from app.models import Idea, InstanceBuildTarget

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    data = request.get_json() or {}
    target_id = data.get("target_id")
    bt = None
    if target_id:
        try:
            bt = InstanceBuildTarget.query.filter_by(
                id=_uuid.UUID(str(target_id)), instance_id=idea.instance_id
            ).first()
        except (ValueError, TypeError):
            bt = None
    if bt is None:
        candidates = InstanceBuildTarget.query.filter_by(
            instance_id=idea.instance_id
        ).all()
        if len(candidates) == 1:
            bt = candidates[0]
    if bt is None:
        return api_error("No build target.", status_code=400)

    from app.services.build_service import join_target_path, resolve_target

    try:
        root = resolve_target(bt)
    except Exception as exc:
        return api_error(str(exc), status_code=400)

    from app.models import ActionType, SecondaryActionResult

    preview = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type=ActionType.BUILD_CODE, is_current=True
    ).first()
    if not preview or preview.result_data.get("written"):
        return api_ok({"existing": []})

    files = preview.result_data.get("files") or []
    existing = []
    for f in files:
        rel = f.get("path") if isinstance(f, dict) else None
        if not rel:
            continue
        try:
            full = join_target_path(root, rel)
            if os.path.exists(full):
                existing.append(rel)
        except Exception:
            pass
    return api_ok({"existing": existing})


@bp.route("/ideas/<uuid:idea_id>/build-versions/diff", methods=["GET"])
@token_required
def diff_build_versions(user, idea_id):
    """Compare two stored build manifests."""
    from app.models import SecondaryActionResult
    from app.services.build_version_diff import compare_versions

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    from_version = request.args.get("from", type=int)
    to_version = request.args.get("to", type=int)
    rows = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="BUILD_CODE"
    ).all()
    by_version = {row.version: row for row in rows}
    if (
        from_version not in by_version
        or to_version not in by_version
        or from_version == to_version
    ):
        return api_error("Unknown or identical build versions.", status_code=404)
    return api_ok(compare_versions(by_version[from_version], by_version[to_version]))


@bp.route(
    "/ideas/<uuid:idea_id>/build-versions/<int:version>/promote", methods=["POST"]
)
@token_required
def promote_build_version(user, idea_id, version):
    """Restore an older written build, then verify it again."""
    import os

    from app.models import SecondaryActionResult
    from app.services.build_service import (
        join_target_path,
        resolve_target,
        write_manifest,
    )
    from app.services.build_targets import resolve_build_target
    from app.utils.decorators import _membership_allows_admin

    if not _membership_allows_admin(user):
        return api_error("Admin access required.", status_code=403)
    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    row = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="BUILD_CODE", version=version
    ).first()
    if row is None or not (row.result_data or {}).get("written"):
        return api_error("That build version is not runnable.", status_code=404)
    target, reason = resolve_build_target(
        idea, explicit_id=row.target_id, allow_create=False
    )
    if target is None:
        return api_error(reason or "Build repo not found.", status_code=404)
    build_root = resolve_target(target)
    data = dict(row.result_data or {})
    manifest = [
        {"path": f["path"], "content": f.get("content", "")}
        for f in data.get("files") or []
        if isinstance(f, dict) and isinstance(f.get("path"), str)
    ]
    if not manifest:
        return api_error("That version has no stored files.", status_code=400)
    # Remove only files that some stored build version wrote and that the
    # restored version no longer contains — never touch unrelated user files.
    known_paths = set()
    for other in SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="BUILD_CODE"
    ).all():
        for entry in (other.result_data or {}).get("files") or []:
            if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                known_paths.add(entry["path"])
    wanted = {entry["path"] for entry in manifest}
    removed = []
    for path in sorted(known_paths - wanted):
        full = join_target_path(build_root, path)
        if os.path.isfile(full):
            os.remove(full)
            removed.append(path)
    written, skipped = write_manifest(build_root, manifest)
    current = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="BUILD_CODE", is_current=True
    ).all()
    for other in current:
        other.is_current = False
    restored = dict(data)
    restored["rollback_from"] = version
    restored["verification"] = {
        "state": "queued",
        "message": "Restored version is being verified.",
        "log_tail": None,
    }
    restored["write_report"] = (
        [f"restored v{version}"]
        + [f"wrote {w['path']}" for w in written]
        + [f"removed {path}" for path in removed]
    )
    new_version = max([r.version for r in current], default=0) + 1
    db.session.add(
        SecondaryActionResult(
            idea_id=idea.id,
            action_type="BUILD_CODE",
            model_used=row.model_used,
            provider_used=row.provider_used,
            result_data=restored,
            version=new_version,
            is_current=True,
            target_id=str(target.id),
            target_name=target.name,
            instance_id=idea.instance_id,
        )
    )
    db.session.commit()
    try:
        from app.tasks.supervision_tasks import verify_build

        verify_build.apply_async(args=[str(idea.id), str(target.id)], queue="default")
    except Exception:
        current_app.logger.exception(
            "rollback_verify_enqueue_failed", extra={"idea_id": str(idea.id)}
        )
    return api_ok({"version": new_version, "written": len(written), "removed": removed})


@bp.route("/ideas/<uuid:idea_id>/documents", methods=["GET"])
@token_required
def list_idea_documents(user, idea_id):
    """Current generated documents for an idea."""
    from app.models import IdeaDocument

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    rows = (
        IdeaDocument.query.filter_by(idea_id=idea.id, is_current=True)
        .order_by(IdeaDocument.kind)
        .all()
    )
    return api_ok({"documents": [row.to_dict() for row in rows]})


@bp.route("/ideas/<uuid:idea_id>/documents/<kind>", methods=["GET", "PUT"])
@token_required
def idea_document(user, idea_id, kind):
    """Read or edit a document. Edits append a version."""
    from app.models import IdeaDocument

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    row = IdeaDocument.query.filter_by(
        idea_id=idea.id, kind=kind.upper(), is_current=True
    ).first()
    if row is None:
        return api_error("Unknown document.", status_code=404)
    if request.method == "GET":
        return api_ok({"document": row.to_dict()})
    body = request.get_json(silent=True) or {}
    content = body.get("content")
    if not isinstance(content, dict) or not str(content.get("markdown") or "").strip():
        return api_error("content.markdown is required.", status_code=400)
    previous = IdeaDocument.query.filter_by(
        idea_id=idea.id, kind=row.kind, version=row.version
    ).first()
    if previous is not None:
        previous.is_current = False
    db.session.add(
        IdeaDocument(
            instance_id=idea.instance_id,
            idea_id=idea.id,
            kind=row.kind,
            version=row.version + 1,
            is_current=True,
            content={"markdown": str(content["markdown"])[:60000]},
            created_by_id=user.id,
            updated_by_id=user.id,
        )
    )
    db.session.commit()
    return api_ok({"version": row.version + 1})


@bp.route("/ideas/<uuid:idea_id>/documents/<kind>/versions", methods=["GET"])
@token_required
def idea_document_versions(user, idea_id, kind):
    from app.models import IdeaDocument

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    rows = (
        IdeaDocument.query.filter_by(idea_id=idea.id, kind=kind.upper())
        .order_by(IdeaDocument.version.desc())
        .all()
    )
    return api_ok({"versions": [row.to_dict() for row in rows]})


@bp.route("/ideas/<uuid:idea_id>/documents/<kind>/export", methods=["GET"])
@token_required
def export_idea_document(user, idea_id, kind):
    from app.services.idea_documents import document_markdown

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    from app.models import IdeaDocument

    row = IdeaDocument.query.filter_by(
        idea_id=idea.id, kind=kind.upper(), is_current=True
    ).first()
    if row is None:
        return api_error("Unknown document.", status_code=404)
    return api_ok({"markdown": document_markdown(row), "kind": row.kind})


@bp.route("/ideas/<uuid:idea_id>/build-verification/verify", methods=["POST"])
@token_required
def reverify_build(user, idea_id):
    """Re-run health verification for the currently written build."""
    from app.models import SecondaryActionResult
    from app.services.build_targets import resolve_build_target
    from app.utils.decorators import _membership_allows_admin

    if not _membership_allows_admin(user):
        return api_error("Admin access required.", status_code=403)
    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    row = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="BUILD_CODE", is_current=True
    ).first()
    if row is None or not (row.result_data or {}).get("written"):
        return api_error("No written build to verify.", status_code=404)
    target, reason = resolve_build_target(
        idea, explicit_id=row.target_id, allow_create=False
    )
    if target is None:
        return api_error(reason or "Build repo not found.", status_code=404)
    # BUG.126: apply known deterministic fixes to the written repo before
    # re-verifying — no model call, no user edits needed.
    from app.services.build_repair import repair_written_build
    from app.services.build_service import resolve_target

    warnings, repaired_paths = repair_written_build(resolve_target(target))
    if repaired_paths:
        data = dict(row.result_data or {})
        data["dependency_warnings"] = list(
            dict.fromkeys(list(data.get("dependency_warnings") or []) + warnings)
        )
        data["repair_history"] = list(data.get("repair_history") or []) + [
            {"paths": repaired_paths, "warnings": warnings}
        ]
        row.result_data = data
        db.session.commit()
    from app.tasks.supervision_tasks import verify_build

    task = verify_build.apply_async(
        args=[str(idea.id), str(target.id)], queue="default"
    )
    return api_ok({"task_id": task.id, "repaired": repaired_paths})


@bp.route("/ideas/<uuid:idea_id>/build-verification/fix", methods=["POST"])
@token_required
def fix_build_verification(user, idea_id):
    """Apply the suggested dependency fix and re-verify the written build."""
    from app.models import SecondaryActionResult
    from app.services.build_dependencies import repair_requirements
    from app.services.build_service import resolve_target, write_manifest
    from app.services.build_targets import resolve_build_target
    from app.utils.decorators import _membership_allows_admin

    if not _membership_allows_admin(user):
        return api_error("Admin access required.", status_code=403)
    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    row = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="BUILD_CODE", is_current=True
    ).first()
    if row is None or not (row.result_data or {}).get("written"):
        return api_error("No written build to fix.", status_code=404)
    verification = (row.result_data or {}).get("verification") or {}
    if verification.get("failure_kind") != "dependency_conflict":
        return api_error("No automatic fix is available for this failure.", 400)
    target, reason = resolve_build_target(
        idea, explicit_id=row.target_id, allow_create=False
    )
    if target is None:
        return api_error(reason or "Build repo not found.", status_code=404)
    build_root = resolve_target(target)
    data = dict(row.result_data or {})
    files = data.get("files") or []
    requirements = [
        f
        for f in files
        if isinstance(f, dict) and str(f.get("path", "")).endswith("requirements.txt")
    ]
    if not requirements:
        return api_error("No requirements.txt in this build.", status_code=404)
    for entry in requirements:
        fixed, _ = repair_requirements(entry.get("content") or "")
        entry["content"] = fixed
    written, _ = write_manifest(build_root, requirements)
    data["files"] = files
    data["verification"] = {
        "state": "queued",
        "message": "Compatible requirements applied; re-verifying.",
        "checked_at": None,
    }
    row.result_data = data
    db.session.commit()
    from app.tasks.supervision_tasks import verify_build

    task = verify_build.apply_async(
        args=[str(idea.id), str(target.id)], queue="default"
    )
    return api_ok({"task_id": task.id, "updated": len(written)})


@bp.route("/ideas/<uuid:idea_id>/build-verification", methods=["GET"])
@token_required
def build_verification(user, idea_id):
    """Verification state for the currently written build preview."""
    from app.models import ManagedApp, SecondaryActionResult

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    row = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="BUILD_CODE", is_current=True
    ).first()
    if row is None or not (row.result_data or {}).get("written"):
        return api_ok({"state": "none"})
    payload = dict((row.result_data or {}).get("verification") or {})
    payload.setdefault("state", "queued")
    payload["version"] = row.version
    app_row = ManagedApp.query.filter_by(idea_id=idea.id).first()
    payload["app_id"] = str(app_row.id) if app_row is not None else None
    payload["open_url"] = app_row.open_url if app_row is not None else None
    try:
        from app.services.build_git import verified_tag_name
        from app.services.build_service import resolve_target
        from app.services.build_targets import resolve_build_target

        target, _reason = resolve_build_target(
            idea, explicit_id=row.target_id, allow_create=False
        )
        if target is not None:
            root = resolve_target(target)
            payload["last_verified"] = verified_tag_name(
                root, target_id=str(target.id)
            ) or verified_tag_name(root)
    except Exception:
        payload["last_verified"] = None
    return api_ok(payload)


@bp.route("/ideas/<uuid:idea_id>/build-rollback", methods=["POST"])
@token_required
def rollback_build(user, idea_id):
    """Restore the last verified local git checkpoint for this build repo."""
    from app.models import SecondaryActionResult
    from app.services.build_git import (
        rollback_to_verified,
        verified_tag_name,
        verified_versions,
    )
    from app.services.build_service import BuildError, resolve_target
    from app.services.build_targets import resolve_build_target
    from app.utils.decorators import _membership_allows_admin

    if not _membership_allows_admin(user):
        return api_error("Admin access required.", status_code=403)
    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    row = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="BUILD_CODE", is_current=True
    ).first()
    if row is None or not (row.result_data or {}).get("written"):
        return api_error("No written build to roll back.", status_code=404)
    target, reason = resolve_build_target(
        idea, explicit_id=row.target_id, allow_create=False
    )
    if target is None:
        return api_error(reason or "Build repo not found.", status_code=404)
    try:
        build_root = resolve_target(target)
    except BuildError as exc:
        return api_error(str(exc), status_code=400)
    tid = str(target.id)
    versions = verified_versions(build_root, target_id=tid)
    scoped = bool(versions)
    if not versions:
        # Legacy verified-vN checkpoints from before REQ.157.
        versions = verified_versions(build_root)
    if not versions:
        return api_error(
            "No verified checkpoint yet — verify a healthy build first.",
            status_code=400,
        )
    tag = (
        verified_tag_name(build_root, target_id=tid)
        if scoped
        else f"verified-v{versions[0]}"
    )
    restored = (
        rollback_to_verified(build_root, target_id=tid)
        if scoped
        else rollback_to_verified(build_root)
    )
    if not restored:
        return api_error(
            "Rollback failed — check that git is available on the worker.",
            status_code=500,
        )
    return api_ok(
        {
            "message": (
                f"Restored {tag}. Unverified edits made after that checkpoint "
                "were discarded."
            ),
            "tag": tag,
        }
    )


@bp.route("/ideas/similar", methods=["POST"])
@token_required
def find_similar_to_text(user):
    """Near-duplicate check for text before an idea is created."""
    from app.services.embedding_service import get_embedding_service
    from app.utils.tenancy import current_instance_id

    data = request.get_json(silent=True) or {}
    text = str(data.get("text") or "").strip()
    if not text:
        return api_error("text is required.", status_code=400)
    limit = request.args.get("limit", 5, type=int)
    instance_id = current_instance_id()
    svc = get_embedding_service()
    embedding = svc.generate_embedding_sync(text, instance_id=instance_id)
    matches = svc.find_similar_to_embedding(
        embedding, threshold=0.85, limit=limit, instance_id=instance_id
    )
    return api_ok(
        {
            "ideas": [
                {
                    "idea_id": str(idea.id),
                    "reference_code": idea.reference_code,
                    "title": idea.prompt_title,
                    "similarity_score": round(float(score), 3),
                }
                for idea, score in matches
            ]
        }
    )


@bp.route("/ideas/<uuid:idea_id>/embed", methods=["POST"])
@token_required
def reembed_idea(user, idea_id):
    """Regenerate a missing embedding for one idea."""
    from app.services.embedding_service import embedding_text, get_embedding_service

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    svc = get_embedding_service()
    embedding = svc.generate_embedding_sync(
        embedding_text(idea), instance_id=idea.instance_id
    )
    svc.store_embedding(idea.id, embedding)
    return api_ok({"stored": True})


# GET is kept alongside POST: browsers still running a pre-fix bundle
# call this with GET, and the SPA fallback would otherwise answer those
# requests with index.html (ApiException(200)) instead of JSON.
@bp.route("/ideas/<uuid:idea_id>/similar", methods=["GET", "POST"])
@token_required
def find_similar_ideas(user, idea_id):
    """Find ideas similar to the given idea using embedding similarity."""
    from app.services.embedding_service import get_embedding_service

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    if not idea.embedding:
        return api_error(
            "This idea has no embedding yet. Try again later.", status_code=404
        )

    threshold = request.args.get("threshold", 0.85, type=float)
    limit = request.args.get("limit", 10, type=int)

    from app.utils.tenancy import current_instance_id

    svc = get_embedding_service()
    similar = svc.find_similar_ideas(
        idea.id, threshold=threshold, limit=limit, instance_id=current_instance_id()
    )

    similar_data = []
    for similar_idea, score in similar:
        data = similar_idea.to_dict()
        data["similarity_score"] = round(score, 3)
        similar_data.append(data)

    return api_ok({"ideas": similar_data})


@bp.route("/ideas/<uuid:idea_id>", methods=["GET"])
@token_required
def get_idea(user, idea_id):
    """Get a single idea with full details."""
    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    # Build parent context (parent breadcrumb)
    parent_context_data = None
    if idea.parent_id:
        parent = Idea.query.get(idea.parent_id)
        if parent:
            parent_context_data = {
                "id": str(parent.id),
                "reference_code": parent.reference_code,
                "prompt_title": parent.prompt_title,
                "status": parent.status.value,
            }

    # Full secondary action results (with output/runbook) for the detail
    # view's Build tab: the frontend expects payload.actions to render
    # "How to run" instructions, file preview, and write report.
    actions = [
        a.to_dict()
        for a in idea.actions.order_by(SecondaryActionResult.executed_at.desc()).all()
    ]

    # REQ.138: derive staleness of pipeline artefacts from content edits.
    from app.models.types import ensure_aware
    from app.services.idea_staleness import (
        annotate_action_staleness,
        latest_content_edit,
    )

    content_edit = latest_content_edit(idea.id)
    content_edited_at = (
        ensure_aware(content_edit.edited_at) if content_edit is not None else None
    )
    annotate_action_staleness(actions, content_edited_at)

    # Running actions (PENDING/RUNNING PromptRuns) so the UI can show
    # "Running..." instead of "No results yet".
    from app.models import PromptRun, PromptRunStatus

    running = [
        r.action_type
        for r in PromptRun.query.filter(
            PromptRun.idea_id == idea.id,
            PromptRun.status.in_([PromptRunStatus.PENDING, PromptRunStatus.RUNNING]),
        ).all()
        if r.action_type
    ]

    # Child count for parent ideas (used by the detail view).
    child_count = Idea.query.filter_by(parent_id=idea.id).count()

    from app.models import Bookmark, IdeaEdit

    edit_history = [
        e.to_dict()
        for e in IdeaEdit.query.filter_by(idea_id=idea.id)
        .order_by(IdeaEdit.edited_at.desc())
        .all()
    ]
    bookmarked = (
        Bookmark.query.filter_by(user_id=user.id, idea_id=idea.id).first() is not None
    )

    from app.services.action_errors import action_failures_for_idea

    payload = {
        "idea": idea.to_dict(
            user_vote=_get_user_vote(user.id, idea.id), include_content=True
        ),
        "actions": actions,
        "running_actions": running,
        "action_failures": action_failures_for_idea(idea),
        "parent": parent_context_data,
        "child_count": child_count,
        "edit_history": edit_history,
        "bookmarked": bookmarked,
    }

    # Per-idea generation time is an operational metric: admins only.
    # `duration_seconds` is recorded on the PromptRun that produced the idea.
    from app.utils.decorators import _membership_allows_admin

    if _membership_allows_admin(user):
        last_run = (
            PromptRun.query.filter_by(idea_id=idea.id)
            .order_by(PromptRun.started_at.desc())
            .first()
        )
        if last_run is not None and last_run.duration_seconds is not None:
            payload["idea"]["generation_seconds"] = last_run.duration_seconds

    payload["idea"]["content_edited_at"] = (
        content_edited_at.isoformat() if content_edited_at else None
    )

    return api_ok(payload)


@bp.route("/ideas/<uuid:idea_id>/status", methods=["PATCH"])
@require_permission("change_status")
def update_idea_status(user, idea_id):
    """Move an idea to a new lifecycle stage (admin/member gated)."""
    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    data = request.get_json() or {}
    new_status = (data.get("status") or "").strip().upper()
    if new_status not in [s.value for s in IdeaStatus]:
        return api_error(
            f"Invalid status. Must be one of: {', '.join(s.value for s in IdeaStatus)}.",
            status_code=400,
        )

    old_status = idea.status
    from app.models.lifecycle import can_transition

    if not can_transition(old_status, IdeaStatus[new_status]):
        return api_error(
            f"Illegal transition {old_status.value} -> {new_status}.",
            status_code=400,
        )
    idea.status = IdeaStatus[new_status]

    # Record status transition
    from app.models import IdeaStatusHistory

    history = IdeaStatusHistory(
        idea_id=idea.id,
        old_status=old_status,
        new_status=idea.status,
        changed_by_id=user.id,
    )
    db.session.add(history)
    db.session.commit()
    try:
        from app.services.notifications import emit

        emit(
            idea.instance_id,
            "idea_update",
            "idea",
            idea.id,
            {
                "reference_code": idea.reference_code,
                "old_status": old_status.value,
                "new_status": idea.status.value,
            },
            actor_id=user.id,
        )
    except Exception:
        current_app.logger.exception("idea_status_notification_failed")

    return api_ok(
        {
            "idea": idea.to_dict(user_vote=_get_user_vote(user.id, idea.id)),
            "status": idea.status.value,
            "previous_status": old_status.value,
            "new_status": idea.status.value,
        }
    )


@bp.route("/ideas/bulk-status", methods=["PATCH"])
@require_permission("change_status")
def bulk_update_idea_status(user):
    """Bulk move multiple ideas to a new status (admin only)."""
    from app.models import IdeaStatus

    data = request.get_json() or {}
    idea_ids = data.get("idea_ids", [])
    status = data.get("status")

    if not idea_ids or not isinstance(idea_ids, list):
        return api_error("Missing required field: idea_ids.", status_code=400)
    if not status:
        return api_error("Missing required field: status.", status_code=400)

    try:
        new_status = IdeaStatus[status.upper()]
    except KeyError:
        return api_error(
            f"Invalid status: {status}. Must be one of: "
            f"{', '.join(s.value for s in IdeaStatus)}.",
            status_code=400,
        )

    from app.models.lifecycle import can_transition

    moved = 0
    skipped = []
    for raw_id in idea_ids:
        try:
            idea = Idea.query.get(uuid.UUID(str(raw_id)))
        except (ValueError, TypeError):
            continue
        if idea is None:
            continue
        denied = check_access(idea)
        if denied is not None:
            continue
        old_status = idea.status
        if not can_transition(old_status, new_status):
            skipped.append(
                {
                    "reference_code": idea.reference_code,
                    "reason": f"Illegal transition {old_status.value} -> {new_status.value}.",
                }
            )
            continue
        idea.status = new_status

        # Record status transition
        from app.models import IdeaStatusHistory

        history = IdeaStatusHistory(
            idea_id=idea.id,
            old_status=old_status,
            new_status=new_status,
            changed_by_id=user.id,
        )
        db.session.add(history)
        moved += 1

    db.session.commit()
    return api_ok(
        {
            "moved": moved,
            "updated_count": moved,
            "status": new_status.value,
            "skipped": skipped,
            "skipped_illegal": len(skipped),
        }
    )


@bp.route("/ideas/phase-counts", methods=["GET"])
@token_required
def phase_counts(user):
    """Ideas per lifecycle phase (homepage pie + admin analytics)."""
    from sqlalchemy import func

    rows = (
        apply_scope(db.session.query(Idea.status, func.count(Idea.id)), Idea)
        .group_by(Idea.status)
        .all()
    )
    counts = {(s.value if hasattr(s, "value") else s): n for s, n in rows}
    return api_ok({"counts": counts, "total": sum(counts.values())})


@bp.route("/ideas/<uuid:idea_id>/children", methods=["GET"])
@token_required
def list_children(user, idea_id):
    """Children (enhancements/bugfixes) of one idea, server-side paginated."""
    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    page = request.args.get("page", 1, type=int)
    limit = min(request.args.get("limit", 20, type=int), 100)
    release_id = request.args.get("release_id")
    kind = (request.args.get("kind") or "").strip().lower() or None

    query = Idea.query.filter_by(parent_id=idea.id)
    if kind:
        query = query.filter_by(child_kind=kind)
    if release_id == "none":
        query = query.filter(Idea.release_id.is_(None))
    elif release_id:
        try:
            query = query.filter_by(release_id=uuid.UUID(str(release_id)))
        except (ValueError, TypeError):
            return api_error("Invalid release_id.", status_code=400)
    query = query.order_by(desc(Idea.created_at))
    pagination = query.paginate(page=page, per_page=limit, error_out=False)
    ideas_data = []
    for child in pagination.items:
        user_vote = _get_user_vote(user.id, child.id)
        ideas_data.append(child.to_dict(user_vote=user_vote))

    # Build status per child (one batched query): the latest BUILD_CODE
    # run's state, so the Scale tab can show Queued/Running/Done/Failed
    # without opening each idea.
    from app.models import PromptRun, PromptRunStatus

    child_ids = [c.id for c in pagination.items]
    run_rows = (
        PromptRun.query.filter(
            PromptRun.idea_id.in_(child_ids),
            PromptRun.action_type == "BUILD_CODE",
        )
        .order_by(PromptRun.created_at.desc())
        .all()
    )
    latest_by_idea = {}
    for r in run_rows:
        latest_by_idea.setdefault(r.idea_id, r)
    for row, child in zip(ideas_data, pagination.items):
        run = latest_by_idea.get(child.id)
        if run is None:
            row["build_status"] = None
        else:
            row["build_status"] = {
                "status": run.status.value,
                "job_id": run.job_id,
                "error": (
                    (run.error or None)
                    if run.status == PromptRunStatus.FAILED
                    else None
                ),
            }
    return api_ok(
        {
            "ideas": ideas_data,
            "total": pagination.total,
            "page": pagination.page,
            "pages": pagination.pages,
        }
    )


@bp.route("/ideas/<uuid:parent_id>/scale-status", methods=["GET"])
@token_required
def scale_status(user, parent_id):
    """Build run states for one parent's children (Scale tab auto-refresh).

    Returns {child_id: {"status": ..., "job_id": ..., "error": ...}} so the
    tab can poll while any build is queued or running.
    """
    from app.models import PromptRun, PromptRunStatus

    parent = Idea.query.get_or_404(parent_id)
    denied = check_access(parent)
    if denied is not None:
        return denied
    child_ids = [c.id for c in Idea.query.filter_by(parent_id=parent.id).all()]
    if not child_ids:
        return api_ok({"builds": {}})
    run_rows = (
        db.session.query(
            PromptRun.idea_id,
            PromptRun.status,
            PromptRun.job_id,
            PromptRun.error,
            PromptRun.created_at,
        )
        .filter(
            PromptRun.idea_id.in_(child_ids),
            PromptRun.action_type == "BUILD_CODE",
        )
        .order_by(PromptRun.created_at.desc())
        .all()
    )
    latest_by_idea = {}
    for idea_id, status, job_id, error, _created in run_rows:
        if idea_id not in latest_by_idea:
            latest_by_idea[idea_id] = (status, job_id, error)
    builds = {}
    for cid, (status, job_id, error) in latest_by_idea.items():
        builds[str(cid)] = {
            "status": status.value,
            "job_id": job_id,
            "error": (error or None) if status == PromptRunStatus.FAILED else None,
        }
    return api_ok({"builds": builds})


@bp.route("/ideas/<uuid:idea_id>/vote", methods=["POST"])
@token_required
def vote_idea(user, idea_id):
    """Upvote or downvote an idea (toggle)."""
    from app.models import Vote

    data = request.get_json() or {}
    direction = data.get("direction")
    if direction not in (1, -1):
        return api_error(
            "direction must be 1 (upvote) or -1 (downvote).", status_code=400
        )

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    existing = Vote.query.filter_by(user_id=user.id, idea_id=idea_id).first()
    if existing:
        if existing.value == direction:
            # Toggling off same direction = remove vote
            db.session.delete(existing)
            db.session.flush()
            idea.update_vote_counts()
            db.session.commit()
            return api_ok(
                {
                    "message": "Vote removed.",
                    "user_vote": 0,
                    "current_user_vote": 0,
                    "net_votes": idea.net_score,
                    "upvotes_count": idea.upvotes_count,
                    "downvotes_count": idea.downvotes_count,
                }
            )
        else:
            # Switching direction
            existing.value = direction
            db.session.flush()
            idea.update_vote_counts()
            db.session.commit()
            return api_ok(
                {
                    "message": f"Vote changed to {'upvote' if direction == 1 else 'downvote'}.",
                    "user_vote": direction,
                    "current_user_vote": direction,
                    "net_votes": idea.net_score,
                    "upvotes_count": idea.upvotes_count,
                    "downvotes_count": idea.downvotes_count,
                }
            )
    else:
        vote = Vote(user_id=user.id, idea_id=idea_id, value=direction)
        db.session.add(vote)
        db.session.flush()
        idea.update_vote_counts()
        db.session.commit()
        return api_ok(
            {
                "message": f"Vote recorded: {'upvote' if direction == 1 else 'downvote'}.",
                "user_vote": direction,
                "current_user_vote": direction,
                "net_votes": idea.net_score,
                "upvotes_count": idea.upvotes_count,
                "downvotes_count": idea.downvotes_count,
            }
        )


@bp.route("/ideas/<uuid:idea_id>/comments/<uuid:comment_id>/vote", methods=["POST"])
@token_required
def vote_comment(user, idea_id, comment_id):
    """Upvote or downvote a comment (toggle)."""
    from app.models import Comment, Vote

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    comment = Comment.query.get_or_404(comment_id)
    if comment.idea_id != idea.id:
        return api_error("Comment must belong to the idea.", status_code=404)

    data = request.get_json() or {}
    direction = data.get("direction")
    if direction not in (1, -1):
        return api_error(
            "direction must be 1 (upvote) or -1 (downvote).", status_code=400
        )

    def _comment_tally() -> tuple:
        upvotes = (
            db.session.query(func.count(Vote.id))
            .filter(Vote.comment_id == comment.id, Vote.value == 1)
            .scalar()
        )
        downvotes = (
            db.session.query(func.count(Vote.id))
            .filter(Vote.comment_id == comment.id, Vote.value == -1)
            .scalar()
        )
        return upvotes or 0, downvotes or 0

    existing = Vote.query.filter_by(user_id=user.id, comment_id=comment.id).first()
    if existing:
        if existing.value == direction:
            db.session.delete(existing)
            db.session.flush()
            upvotes, downvotes = _comment_tally()
            db.session.commit()
            return api_ok(
                {
                    "message": "Vote removed.",
                    "user_vote": 0,
                    "comment_id": str(comment.id),
                    "upvotes_count": upvotes,
                    "downvotes_count": downvotes,
                    "net_votes": upvotes - downvotes,
                }
            )
        existing.value = direction
        db.session.flush()
        upvotes, downvotes = _comment_tally()
        db.session.commit()
        return api_ok(
            {
                "message": f"Vote changed to {'upvote' if direction == 1 else 'downvote'}.",
                "user_vote": direction,
                "comment_id": str(comment.id),
                "upvotes_count": upvotes,
                "downvotes_count": downvotes,
                "net_votes": upvotes - downvotes,
            }
        )

    vote = Vote(
        user_id=user.id, idea_id=idea.id, comment_id=comment.id, value=direction
    )
    db.session.add(vote)
    db.session.flush()
    upvotes, downvotes = _comment_tally()
    db.session.commit()
    return api_ok(
        {
            "message": f"Vote recorded: {'upvote' if direction == 1 else 'downvote'}.",
            "user_vote": direction,
            "comment_id": str(comment.id),
            "upvotes_count": upvotes,
            "downvotes_count": downvotes,
            "net_votes": upvotes - downvotes,
        }
    )


@bp.route("/actions", methods=["GET"])
@token_required
def list_actions(user):
    """List available secondary actions for the current user/context."""
    from app.services.discovery import discover_actions

    actions = discover_actions(user)
    return api_ok({"actions": actions})


@bp.route("/discovery", methods=["GET"])
@require_permission("view_discovery")
def discovery(user):
    """Discovery endpoint: skills, guidelines, and available providers."""
    from app.services.discovery import discover

    data = discover(user)
    return api_ok(data)


@bp.route("/ideas/<uuid:idea_id>/run-full", methods=["POST"])
@token_required
def run_full_pipeline_endpoint(user, idea_id):
    from app.models import Idea, IdeaStatus
    from app.utils.decorators import _membership_allows_admin

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    if not _membership_allows_admin(user):
        return api_error("Admin access required.", status_code=403)
    from app.models import IdeaStatus as _IS

    if idea.status in (_IS.DROP, _IS.ARCHIVE, _IS.FREEZE):
        return api_error(
            "Full run is not available for dropped, archived, or frozen ideas.",
            status_code=400,
        )

    # Persist a PENDING row before enqueue so the Flutter shell can show a
    # status that survives navigation and refresh. The task moves it to
    # RUNNING/SUCCESS/FAILED; without this row a full run has no server-side
    # state until one of its child actions happens to create one.
    run = PromptRun(
        instance_id=idea.instance_id,
        action_type="FULL_PIPELINE",
        triggered_by="manual",
        idea_id=idea.id,
        status=PromptRunStatus.PENDING,
        job_type="ai",
    )
    db.session.add(run)
    db.session.commit()

    from app.tasks.ollama_tasks import run_full_pipeline

    try:
        task = run_full_pipeline.delay(str(idea.id), run_id=str(run.id))
    except Exception:
        run.mark_failed("Failed to enqueue full pipeline")
        db.session.commit()
        raise
    run.job_id = task.id
    db.session.commit()
    return api_accepted({"task_id": task.id, "run_id": str(run.id)})


@bp.route("/pipeline/status", methods=["GET"])
@token_required
def pipeline_status(user):
    """Compact status of active full-pipeline and release runs.

    Used by the Flutter shell's persistent status bar. Active runs, plus
    terminal runs finished in the last 60 seconds, are returned so the
    outcome remains visible. Older runs live on Admin → Activity.
    """
    from app.models import Release, SecondaryActionResult

    def _pipeline_phase(idea, active=False):
        """Step being attempted for an active run, last artefact otherwise."""
        types = {
            row.action_type
            for row in SecondaryActionResult.query.filter_by(
                idea_id=idea.id, is_current=True
            ).all()
        }
        if active:
            # The stage currently running is the first artefact still missing.
            if "PRD_DOC" not in types:
                return "Brief"
            if "DESIGN_DOC" not in types:
                return "Design"
            if "BUILD_CODE" not in types:
                return "Build"
            return "Build"
        if "BUILD_CODE" in types:
            return "Build"
        if "DESIGN_DOC" in types:
            return "Design"
        if "PRD_DOC" in types:
            return "Brief"
        return "Spark"

    def _steps(run):
        children = (
            PromptRun.query.filter_by(parent_run_id=run.id)
            .order_by(PromptRun.created_at.asc())
            .all()
        )
        return [
            {
                "run_id": str(child.id),
                "action_type": child.action_type,
                "status": child.status.value,
                "error": child.error,
                "error_category": child.error_category,
                "started_at": (
                    child.started_at.isoformat() if child.started_at else None
                ),
                "finished_at": (
                    child.finished_at.isoformat() if child.finished_at else None
                ),
                "duration_seconds": child.duration_seconds,
            }
            for child in children
        ]

    # Keep a completed run visible briefly so the user sees the outcome and
    # cannot accidentally start a second pipeline before reading it.
    recent_cutoff = datetime.now(timezone.utc) - timedelta(seconds=60)
    visible_statuses = or_(
        PromptRun.status.in_([PromptRunStatus.PENDING, PromptRunStatus.RUNNING]),
        and_(
            PromptRun.status.in_([PromptRunStatus.SUCCESS, PromptRunStatus.FAILED]),
            PromptRun.finished_at >= recent_cutoff,
        ),
    )
    idea_rows = (
        apply_scope(
            db.session.query(PromptRun, Idea).filter(
                PromptRun.action_type == "FULL_PIPELINE",
                visible_statuses,
            ),
            PromptRun,
        )
        .join(Idea, PromptRun.idea_id == Idea.id)
        .order_by(PromptRun.created_at.desc())
        .limit(50)
        .all()
    )
    idea_runs = [
        {
            "run_id": str(run.id),
            "idea_id": str(run.idea_id),
            "reference_code": idea.reference_code,
            "prompt_title": idea.prompt_title,
            "status": run.status.value,
            "phase": _pipeline_phase(
                idea,
                active=run.status in (PromptRunStatus.PENDING, PromptRunStatus.RUNNING),
            ),
            "error": run.error,
            "steps": _steps(run),
            "created_at": run.created_at.isoformat() if run.created_at else None,
        }
        for run, idea in idea_rows
    ]

    release_rows = (
        apply_scope(
            Release.query.filter(Release.pipeline_status.in_(["running", "stopping"])),
            Release,
        )
        .order_by(Release.pipeline_started_at.desc())
        .limit(50)
        .all()
    )
    release_runs = []
    for release in release_rows:
        summary = release.pipeline_summary()
        release_runs.append(
            {
                "release_id": str(release.id),
                "parent_idea_id": str(release.parent_idea_id),
                "name": release.name,
                "status": summary["status"],
                "phase": summary["phase"],
                "error": summary["error"],
                "total": summary["total"],
                "counts": summary["counts"],
            }
        )

    return api_ok({"idea_runs": idea_runs, "release_runs": release_runs})


@bp.route("/ideas/<uuid:idea_id>/actions", methods=["POST"])
@require_permission("run_actions")
def run_action(user, idea_id):
    """Start a secondary action (PRD/Design/Build) for an idea."""
    from app.models import Idea

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    data = request.get_json() or {}
    action_type = data.get("action_type")
    if not action_type:
        return api_error("action_type is required.", status_code=400)
    from app.services.secondary_actions import is_known_action

    if not is_known_action(action_type):
        return api_error(
            "Unknown action type.",
            status_code=400,
        )
    from pydantic import ValidationError

    from app.schemas.api_schemas import ActionRequest

    try:
        ActionRequest.model_validate(data)
    except ValidationError as exc:
        return api_error(
            "Invalid action payload.", status_code=400, errors=exc.errors()
        )

    if action_type == "PRD_DOC":
        from app.models import IdeaStatus

        st = idea.status.value if hasattr(idea.status, "value") else str(idea.status)
        if st not in ("SCOPE", "MAP", "SHIP", "SCALE", "FREEZE"):
            return api_error(
                f"PRD_DOC needs the idea at Scope or later (it is in {st.title()}).",
                status_code=400,
            )
    if action_type == "PRD_DOC":
        from app.models import IdeaStatus

        st = idea.status.value if hasattr(idea.status, "value") else str(idea.status)
        if st not in ("SCOPE", "MAP", "SHIP", "SCALE", "FREEZE"):
            return api_error(
                f"PRD_DOC needs the idea at Scope or later (it is in {st.title()}).",
                status_code=400,
            )
    if action_type == "DESIGN_DOC":
        from app.models import IdeaStatus

        st = idea.status.value if hasattr(idea.status, "value") else str(idea.status)
        if st not in ("MAP", "SHIP", "SCALE", "FREEZE"):
            return api_error(
                f"DESIGN_DOC needs the idea at Map or later (it is in {st.title()}).",
                status_code=400,
            )
        from app.models import ActionType, SecondaryActionResult

        has_prd = (
            SecondaryActionResult.query.filter_by(
                idea_id=idea.id, action_type=ActionType.PRD_DOC, is_current=True
            ).first()
            is not None
        )
        if not has_prd:
            return api_error(
                "A Design needs a current Brief first. Run Brief on this idea.",
                status_code=400,
            )
    if action_type == "BUILD_CODE":
        from app.models import IdeaStatus

        st = idea.status.value if hasattr(idea.status, "value") else str(idea.status)
        if st not in ("SHIP", "SCALE"):
            return api_error(
                f"BUILD_CODE needs the idea at Ship or later (it is in {st.title()}).",
                status_code=400,
            )
        from app.models import ActionType, SecondaryActionResult

        has_design = (
            SecondaryActionResult.query.filter_by(
                idea_id=idea.id, action_type=ActionType.DESIGN_DOC, is_current=True
            ).first()
            is not None
        )
        if not has_design:
            return api_error(
                "A Build needs a current Design doc first. Run Design on this idea.",
                status_code=400,
            )

    # The frontend sometimes sends action fields at the top level of the
    # request body (executeAction spreads extra) instead of nesting them
    # under "extra". Merge top-level action fields into extra so BUILD_CODE
    # target_id, model_override, etc. are seen by _enqueue_action.
    extra = data.get("extra", {}) or {}
    for key in (
        "target_id",
        "model_override",
        "provider_override",
        "skills",
        "guidelines",
        "answers",
        "confirm_build",
        "build_stage",
    ):
        if key in data and key not in extra:
            extra[key] = data[key]
    # Validate provider_override up front so a bad value (or an
    # unconfigured OpenCode instance) fails fast with a 400 instead of a
    # queued, failing run.
    from app.models.lifecycle import ACTIONS_BLOCKED_STATES

    if idea.status in ACTIONS_BLOCKED_STATES:
        return api_error(
            "Dropped and archived ideas are read-only. Restore the idea first.",
            status_code=400,
        )
    # Stage gates are enforced here, not only in the UI: the API must not
    # queue a Build on a Spark idea, or a Build without a Design doc.
    if not _check_action_allowed(idea, action_type):
        labels = {"PRD_DOC": "Scope", "DESIGN_DOC": "Map", "BUILD_CODE": "Ship"}
        status = (
            idea.status.value if hasattr(idea.status, "value") else str(idea.status)
        )
        return api_error(
            f"{action_type} needs the idea at {labels[action_type]} or later "
            f"(it is in {status.title()}).",
            status_code=400,
        )
    if action_type == "BUILD_CODE":
        from app.models import ActionType, SecondaryActionResult

        has_design = (
            SecondaryActionResult.query.filter_by(
                idea_id=idea.id, action_type=ActionType.DESIGN_DOC, is_current=True
            ).first()
            is not None
        )
        if not has_design:
            return api_error(
                "A Build needs a current Design doc first. Run Design on this idea.",
                status_code=400,
            )

    if action_type == "BUILD_CODE":
        try:
            build_stage = int(extra.get("build_stage") or 1)
        except (TypeError, ValueError):
            return api_error("build_stage must be 1, 2 or 3.", status_code=400)
        if build_stage not in (1, 2, 3):
            return api_error("build_stage must be 1, 2 or 3.", status_code=400)
        extra["build_stage"] = build_stage

    task_id, run_id, error = _enqueue_action(idea, action_type, extra)
    if error:
        return api_error(error, status_code=400)

    return api_accepted(
        {"task_id": task_id, "run_id": run_id, "action_type": action_type}
    )


@bp.route("/ideas/<uuid:idea_id>/actions", methods=["GET"])
@token_required
def get_actions(user, idea_id):
    """List available and completed secondary actions for an idea."""
    from app.services.discovery import discover_actions

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    actions = discover_actions(user, idea)
    results = [
        a.to_dict() if hasattr(a, "to_dict") else a
        for a in SecondaryActionResult.query.filter_by(idea_id=idea.id)
        .order_by(SecondaryActionResult.executed_at.desc())
        .all()
    ]
    return api_ok({"actions": actions, "results": results})


@bp.route("/ideas/<uuid:idea_id>/actions/<uuid:run_id>/status", methods=["GET"])
@token_required
def action_run_status(user, idea_id, run_id):
    """Get the status of an in-progress secondary action run."""
    from app.models import Idea, PromptRun

    run = PromptRun.query.get_or_404(run_id)
    if str(run.idea_id) != str(idea_id):
        return api_error("Run not found for this idea.", status_code=404)
    idea = Idea.query.get(run.idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    from app.services.action_errors import friendly_action_error

    return api_ok(
        {
            "status": run.status.value,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "error": friendly_action_error(run.error) if run.error else None,
            "action_type": run.action_type,
        }
    )


@bp.route("/actions/<uuid:result_id>/comments", methods=["GET"])
@token_required
def list_doc_comments(user, result_id):
    """List comments on a document result."""
    result = SecondaryActionResult.query.get_or_404(result_id)
    denied = check_access(result.idea)
    if denied is not None:
        return denied

    page = request.args.get("page", 1, type=int)
    limit = min(request.args.get("limit", 50, type=int), 100)

    from app.models import Comment, Vote

    query = (
        Comment.query.filter_by(idea_id=result.idea_id, action_result_id=result.id)
        .filter_by(parent_id=None)
        .order_by(Comment.created_at.asc())
    )
    pagination = query.paginate(page=page, per_page=limit, error_out=False)

    comments = []
    for c in pagination.items:
        if c.action_result_id is not None and str(c.action_result_id) != str(result_id):
            continue
        comment_dict = {
            "id": str(c.id),
            "body": c.body,
            "user_id": str(c.user_id),
            "user_email": c.user.email if c.user else None,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "phase": c.phase,
            "is_ignored": c.is_ignored,
            "is_deleted": c.is_deleted,
            "parent_id": str(c.parent_id) if c.parent_id else None,
            "depth": c.depth,
            "action_result_id": (
                str(c.action_result_id) if c.action_result_id else None
            ),
        }
        comment_dict["user_vote"] = (
            db.session.query(Vote.value)
            .filter(Vote.comment_id == c.id, Vote.user_id == user.id)
            .scalar()
            or 0
        )
        comment_dict["upvotes_count"] = (
            db.session.query(func.count(Vote.id))
            .filter(Vote.comment_id == c.id, Vote.value == 1)
            .scalar()
            or 0
        )
        comment_dict["downvotes_count"] = (
            db.session.query(func.count(Vote.id))
            .filter(Vote.comment_id == c.id, Vote.value == -1)
            .scalar()
            or 0
        )
        comment_dict["net_votes"] = (
            comment_dict["upvotes_count"] - comment_dict["downvotes_count"]
        )
        comments.append(comment_dict)

    return api_ok(
        {
            "comments": comments,
            "total": pagination.total,
            "page": pagination.page,
            "pages": pagination.pages,
        }
    )


@bp.route("/actions/<uuid:result_id>/comments", methods=["POST"])
@token_required
def create_doc_comment(user, result_id):
    """Add a comment to a document result."""
    global Comment
    result = SecondaryActionResult.query.get_or_404(result_id)
    denied = check_access(result.idea)
    if denied is not None:
        return denied

    data = request.get_json() or {}
    body = (data.get("body") or data.get("message") or "").strip()
    if not body:
        return api_error("Comment body is required.", status_code=400)
    if len(body) > 2000:
        return api_error(
            "Comment body must be 2000 characters or fewer.", status_code=400
        )

    parent_id = data.get("parent_id")
    parent_comment = None
    if parent_id:
        try:
            parent_comment = Comment.query.get(uuid.UUID(str(parent_id)))
            if parent_comment is None or parent_comment.idea_id != idea_id:
                return api_error(
                    "Parent comment must belong to the same idea.", status_code=400
                )
        except (ValueError, TypeError):
            return api_error("Invalid parent_id.", status_code=400)

    comment = Comment(
        idea_id=result.idea_id,
        user_id=user.id,
        body=body,
        parent_id=parent_comment.id if parent_comment else None,
        action_result_id=result.id,
    )
    db.session.add(comment)
    db.session.commit()

    return api_created({"comment": comment.to_dict()})


@bp.route("/ideas/<uuid:idea_id>/comments", methods=["GET"])
@token_required
def list_idea_comments(user, idea_id):
    """List comments for an idea, threaded."""
    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    is_admin = getattr(user, "is_site_admin", False) or getattr(user, "role", None) in (
        "ADMIN",
        "admin",
    )

    from app.models import Comment, IdeaStatus, Vote

    phase = (request.args.get("phase") or "").strip().upper() or None
    if phase is not None and phase not in [st.value for st in IdeaStatus]:
        return api_error(f"Unknown phase '{phase}'.", status_code=400)

    query = Comment.query.filter_by(idea_id=idea_id, parent_id=None)
    if phase is not None:
        query = query.filter_by(phase=phase)
    query = query.order_by(Comment.created_at.asc())
    pagination = query.paginate(page=1, per_page=100, error_out=False)

    comments = []
    for c in pagination.items:
        if c.is_ignored and not is_admin:
            continue
        # Idea-level comments have no action_result_id; doc comments belong to a document.
        if c.action_result_id is not None:
            continue
        replies = []
        for r in c.replies:
            if r.is_ignored and not is_admin:
                continue
            if r.action_result_id is not None:
                continue
            replies.append(
                r.to_dict(
                    include_flag=is_admin, author_name=r.user.email if r.user else None
                )
            )
        comment_dict = c.to_dict(
            include_flag=is_admin,
            children=replies,
            author_name=c.user.email if c.user else None,
            action_result_id=c.action_result_id,
        )
        comment_dict["user_vote"] = (
            db.session.query(Vote.value)
            .filter(Vote.comment_id == c.id, Vote.user_id == user.id)
            .scalar()
            or 0
        )
        comment_dict["upvotes_count"] = (
            db.session.query(func.count(Vote.id))
            .filter(Vote.comment_id == c.id, Vote.value == 1)
            .scalar()
            or 0
        )
        comment_dict["downvotes_count"] = (
            db.session.query(func.count(Vote.id))
            .filter(Vote.comment_id == c.id, Vote.value == -1)
            .scalar()
            or 0
        )
        comment_dict["net_votes"] = (
            comment_dict["upvotes_count"] - comment_dict["downvotes_count"]
        )
        comments.append(comment_dict)

    return api_ok({"comments": comments, "total": pagination.total})


@bp.route("/ideas/<uuid:idea_id>/comments", methods=["POST"])
@token_required
def create_comment(user, idea_id):
    """Create a comment on an idea."""
    from app.models import Comment

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    data = request.get_json() or {}
    body = (data.get("body") or data.get("message") or "").strip()
    if not body:
        return api_error("Comment body is required.", status_code=400)
    if len(body) > 2000:
        return api_error(
            "Comment body must be 2000 characters or fewer.", status_code=400
        )

    parent_id = data.get("parent_id")
    parent_comment = None
    if parent_id:
        try:
            parent_comment = Comment.query.get(uuid.UUID(str(parent_id)))
            if parent_comment is None or parent_comment.idea_id != idea.id:
                return api_error(
                    "Parent comment must belong to the same idea.", status_code=400
                )
        except (ValueError, TypeError):
            return api_error("Invalid parent_id.", status_code=400)

    comment = Comment(
        idea_id=idea.id,
        user_id=user.id,
        body=body,
        parent_id=parent_id,
        # Phase = the stage the idea was in when the comment was made.
        phase=idea.status.value if hasattr(idea.status, "value") else str(idea.status),
    )
    db.session.add(comment)
    db.session.commit()

    try:
        from app.services.notifications import emit

        emit(
            idea.instance_id,
            "new_comment",
            "idea",
            idea.id,
            {"reference_code": idea.reference_code, "body": body[:200]},
            actor_id=user.id,
        )
    except Exception:
        current_app.logger.exception("comment_notification_failed")
    return api_created({"comment": comment.to_dict()})


@bp.route("/comments/<uuid:comment_id>", methods=["PATCH"])
@token_required
def update_comment(user, comment_id):
    """Edit a comment (owner or admin)."""
    from app.models import Comment

    comment = Comment.query.get_or_404(comment_id)
    if comment.user_id != user.id and not _membership_allows_admin(user):
        return api_error("You can only edit your own comments.", status_code=403)
    if comment.is_deleted:
        return api_error("Deleted comments cannot be edited.", status_code=400)

    data = request.get_json() or {}
    body = (data.get("body") or data.get("message") or "").strip()
    if not body:
        return api_error("Comment body is required.", status_code=400)
    if len(body) > 2000:
        return api_error(
            "Comment body must be 2000 characters or fewer.", status_code=400
        )

    comment.body = body
    comment.is_edited = True
    comment.edited_at = datetime.now(timezone.utc)
    db.session.commit()

    return api_ok({"comment": comment.to_dict()})


@bp.route("/comments/<uuid:comment_id>", methods=["DELETE"])
@token_required
def delete_comment(user, comment_id):
    """Soft-delete a comment (owner or admin)."""
    from app.models import Comment

    comment = Comment.query.get_or_404(comment_id)
    if comment.user_id != user.id and not _membership_allows_admin(user):
        return api_error("You can only delete your own comments.", status_code=403)

    comment.is_deleted = True
    comment.deleted_at = datetime.now(timezone.utc)
    for child in Comment.query.filter_by(parent_id=comment.id).all():
        child.parent_id = comment.parent_id
    db.session.commit()

    return api_ok({"message": "Comment deleted."})


@bp.route("/ideas/<uuid:idea_id>/chat", methods=["POST"])
@token_required
def chat_with_idea(user, idea_id):
    """One prose chat turn about an idea (no idea changes)."""
    from app.models import EntitlementError
    from app.services.chat import ChatError, chat_turn
    from app.services.llm_backends import BudgetExhausted

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    if idea.instance_id is not None and not _chat_enabled_for(idea.instance_id):
        return api_error(
            "Chat is turned off for this instance. An admin can enable it in AI Settings.",
            status_code=403,
            error_code="CHAT_DISABLED",
        )

    allowed, err = _chat_gate(idea)
    if not allowed:
        return api_error(err, status_code=429)

    data = request.get_json() or {}
    body = (data.get("body") or data.get("message") or "").strip()
    if not body:
        return api_error("Message body is required.", status_code=400)
    if len(body) > 4000:
        return api_error("Message is too long (max 4000 characters).", status_code=400)
    model_override = data.get("model_override")
    if model_override and not _membership_allows_admin(user):
        return api_error("Only admins can choose a chat model.", status_code=403)

    try:
        session, reply = chat_turn(idea, user, body, model_override=model_override)
    except EntitlementError as exc:
        if exc.key == "chat":
            return api_error(str(exc), status_code=403, error_code="CHAT_DISABLED")
        return api_error(str(exc), status_code=403, error_code="NOT_ENTITLED")
    except BudgetExhausted as exc:
        retry = exc.retry_after
        return api_error(
            "The AI budget for this instance is used up. Try again later.",
            status_code=429,
            errors={"retry_after_seconds": retry} if retry else None,
        )
    except ChatError as exc:
        return api_error(str(exc), status_code=400)
    except Exception as exc:
        return api_error(_chat_provider_error(exc), status_code=500)

    return api_ok({"session_id": str(session.id), "reply": reply.to_dict()})


@bp.route("/ideas/<uuid:idea_id>/refine", methods=["POST"])
@token_required
def guided_refine_with_idea(user, idea_id):
    """One guided-refine turn (REQ.124): a prose question, or — on the
    user's stop signal / ``finalize`` — the validated snapshot result."""
    from app.models import EntitlementError
    from app.services.chat import ChatError, guided_refine_turn
    from app.services.llm_backends import BudgetExhausted

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    if idea.instance_id is not None and not _chat_enabled_for(idea.instance_id):
        return api_error(
            "Chat is turned off for this instance. An admin can enable it in AI Settings.",
            status_code=403,
            error_code="CHAT_DISABLED",
        )

    allowed, err = _chat_gate(idea)
    if not allowed:
        return api_error(err, status_code=429)

    data = request.get_json() or {}
    body = (data.get("body") or data.get("message") or "").strip()
    start = bool(data.get("start"))
    finalize = bool(data.get("finalize"))
    if not body and not start and not finalize:
        return api_error(
            "Message body is required (or start/finalize the session).",
            status_code=400,
        )
    if len(body) > 4000:
        return api_error("Message is too long (max 4000 characters).", status_code=400)
    model_override = data.get("model_override")
    if model_override and not _membership_allows_admin(user):
        return api_error("Only admins can choose a chat model.", status_code=403)

    try:
        session, reply, snapshot = guided_refine_turn(
            idea, user, body, model_override=model_override, finalize=finalize
        )
    except EntitlementError as exc:
        if exc.key == "chat":
            return api_error(str(exc), status_code=403, error_code="CHAT_DISABLED")
        return api_error(str(exc), status_code=403, error_code="NOT_ENTITLED")
    except BudgetExhausted as exc:
        retry = exc.retry_after
        return api_error(
            "The AI budget for this instance is used up. Try again later.",
            status_code=429,
            errors={"retry_after_seconds": retry} if retry else None,
        )
    except ChatError as exc:
        return api_error(str(exc), status_code=400)
    except Exception as exc:
        return api_error(_chat_provider_error(exc), status_code=500)

    return api_ok(
        {
            "session_id": str(session.id),
            "reply": reply.to_dict(),
            "snapshot": snapshot,
            "finalized": snapshot is not None,
        }
    )


@bp.route("/ideas/<uuid:idea_id>/chat/stream", methods=["POST"])
@token_required
def chat_with_idea_stream(user, idea_id):
    """SSE chat turn; falls back to one event for hosted providers."""
    import json as _json

    # BUG.169: the SSE generator runs after Flask tears down the request
    # session. Eager-load prompt_config now so REQ.134's resolve_model()
    # does not lazy-load a detached Idea inside the stream.
    from sqlalchemy.orm import selectinload

    from app.models import EntitlementError
    from app.services.chat import ChatError, chat_turn_stream
    from app.services.llm_backends import BudgetExhausted

    idea = (
        db.session.query(Idea)
        .options(selectinload(Idea.prompt_config))
        .filter(Idea.id == idea_id)
        .first()
    )
    if idea is None:
        return api_error("Not found.", status_code=404)
    denied = check_access(idea)
    if denied is not None:
        return denied
    if idea.instance_id is not None and not _chat_enabled_for(idea.instance_id):
        return api_error(
            "Chat is turned off for this instance. An admin can enable it in AI Settings.",
            status_code=403,
            error_code="CHAT_DISABLED",
        )
    allowed, err = _chat_gate(idea)
    if not allowed:
        return api_error(err, status_code=429)
    data = request.get_json() or {}
    body = (data.get("body") or data.get("message") or "").strip()
    if not body:
        return api_error("Message body is required.", status_code=400)
    if len(body) > 4000:
        return api_error("Message is too long (max 4000 characters).", status_code=400)
    model_override = data.get("model_override")
    if model_override and not _membership_allows_admin(user):
        return api_error("Only admins can choose a chat model.", status_code=403)

    # Validate entitlement/budget before opening the stream so failures
    # remain normal JSON errors.
    from app.models import require_entitlement

    try:
        require_entitlement(idea.instance_id, "chat")
    except EntitlementError as exc:
        return api_error(str(exc), status_code=403, error_code="NOT_ENTITLED")

    def _events():
        try:
            for event in chat_turn_stream(
                idea, user, body, model_override=model_override
            ):
                yield f"data: {_json.dumps(event)}\n\n"
        except (ChatError, BudgetExhausted, EntitlementError) as exc:
            yield f"data: {_json.dumps({'type': 'error', 'message': str(exc)})}\n\n"

    return Response(
        stream_with_context(_events()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@bp.route("/ideas/<uuid:idea_id>/chat", methods=["GET"])
@token_required
def list_chat_sessions(user, idea_id):
    """List chat sessions for an idea."""
    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    from app.models import ChatSession

    sessions = (
        ChatSession.query.filter_by(idea_id=idea_id, user_id=user.id)
        .order_by(ChatSession.created_at.desc())
        .all()
    )

    return api_ok({"sessions": [s.to_dict(include_turns=True) for s in sessions]})


@bp.route("/ideas/<uuid:idea_id>/chat/iterate", methods=["POST"])
@token_required
def chat_iterate(user, idea_id):
    """Apply explicit content edits as a versioned, audited iteration."""
    from app.services.chat import ChatError, iterate_idea

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    # Only the author or an instance admin may edit an idea.
    is_owner = idea.created_by_id is not None and idea.created_by_id == user.id
    if not is_owner and not _membership_allows_admin(user):
        return api_error("You can only edit your own ideas.", status_code=403)

    data = request.get_json() or {}
    content = data.get("content")
    message = (data.get("message") or data.get("body") or "").strip() or None
    if not isinstance(content, dict):
        return api_error("content must be an object.", status_code=400)
    model_override = data.get("model_override")
    if model_override and not _membership_allows_admin(user):
        return api_error("Only admins can choose a chat model.", status_code=403)
    try:
        _session, turn = iterate_idea(
            idea,
            user,
            content,
            message=message,
            model_override=model_override,
        )
    except ChatError as exc:
        return api_error(str(exc), status_code=400)

    return api_ok(
        {
            "idea": idea.to_dict(
                user_vote=_get_user_vote(user.id, idea.id), include_content=True
            ),
            "turn": turn.to_dict(),
        }
    )


@bp.route("/ideas/<uuid:idea_id>/chat/rollback", methods=["POST"])
@token_required
def chat_rollback(user, idea_id):
    """Restore the state before an iterate turn (audited, reversible)."""
    import uuid as _uuid

    from app.services.chat import ChatError, ChatNotFoundError, rollback_turn

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    is_owner = idea.created_by_id is not None and idea.created_by_id == user.id
    if not is_owner and not _membership_allows_admin(user):
        return api_error("You can only edit your own ideas.", status_code=403)

    data = request.get_json() or {}
    raw_turn = data.get("turn_id")
    if not raw_turn:
        return api_error("turn_id is required.", status_code=400)
    try:
        turn_id = _uuid.UUID(str(raw_turn))
    except (TypeError, ValueError):
        return api_error("turn_id must be a valid id.", status_code=400)

    try:
        turn = rollback_turn(idea, user, turn_id)
    except ChatNotFoundError as exc:
        return api_error(str(exc), status_code=404)
    except ChatError as exc:
        return api_error(str(exc), status_code=400)

    return api_ok(
        {
            "idea": idea.to_dict(
                user_vote=_get_user_vote(user.id, idea.id), include_content=True
            ),
            "turn": turn.to_dict(),
        }
    )


@bp.route("/comments/<uuid:comment_id>/flag", methods=["PATCH"])
@token_required
def flag_comment(user, comment_id):
    """Ignore/unignore a comment (admin only)."""
    from app.models import Comment

    comment = Comment.query.get_or_404(comment_id)
    if not _membership_allows_admin(user):
        return api_error("Admin access required.", status_code=403)

    data = request.get_json(silent=True) or {}
    if "is_ignored" in data:
        if not isinstance(data["is_ignored"], bool):
            return api_error("is_ignored must be true or false.", status_code=400)
        new_value = data["is_ignored"]
    else:
        new_value = not comment.is_ignored
    if new_value != comment.is_ignored:
        from app.models import IdeaEdit

        db.session.add(
            IdeaEdit(
                idea_id=comment.idea_id,
                editor_id=user.id,
                instance_id=comment.instance_id,
                field=f"comment:{comment.id}:is_ignored",
                old_value=str(comment.is_ignored),
                new_value=str(new_value),
            )
        )
    comment.is_ignored = new_value
    db.session.commit()

    return api_ok({"comment": comment.to_dict(include_flag=True)})


@bp.route("/ideas/<uuid:idea_id>", methods=["PATCH"])
@token_required
def update_idea_content(user, idea_id):
    """Edit an idea's title or content (owner or admin)."""
    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    # Only the author or an instance admin may edit an idea's content.
    is_owner = idea.created_by_id is not None and idea.created_by_id == user.id
    if not is_owner and not _membership_allows_admin(user):
        return api_error("You can only edit your own ideas.", status_code=403)

    data = request.get_json() or {}
    title = data.get("prompt_title")
    content = data.get("raw_content")
    structured = data.get("structured_content")

    # Reject unknown/empty payloads up front.
    if not data:
        return api_error("Nothing to update.", status_code=400)
    if "status" in data:
        return api_error("Use /status to change an idea's stage.", status_code=400)

    from app.models import IdeaEdit

    edits = []
    if title is not None:
        title = title.strip()
        if not title:
            return api_error("Title cannot be empty.", status_code=400)
        if len(title) > 200:
            return api_error("Title must be 200 characters or fewer.", status_code=400)
        if title != idea.prompt_title:
            edits.append(
                IdeaEdit(
                    idea_id=idea.id,
                    editor_id=user.id,
                    instance_id=idea.instance_id,
                    field="prompt_title",
                    old_value=idea.prompt_title,
                    new_value=title,
                )
            )
            idea.prompt_title = title
    if content is not None:
        content = content.strip()
        if not content:
            return api_error("Content cannot be empty.", status_code=400)
        if content != idea.raw_content:
            edits.append(
                IdeaEdit(
                    idea_id=idea.id,
                    editor_id=user.id,
                    instance_id=idea.instance_id,
                    field="raw_content",
                    old_value=idea.raw_content,
                    new_value=content,
                )
            )
            idea.raw_content = content
    if structured is not None:
        if not isinstance(structured, dict):
            return api_error("structured_content must be an object.", status_code=400)
        if not structured:
            return api_error("structured_content cannot be empty.", status_code=400)
        try:
            cleaned = normalize_structured_fields(structured)
        except StructuredFieldError as exc:
            return api_error(str(exc), status_code=400)
        old = idea.structured_content or {}
        updated = dict(old)
        for key, val in cleaned.items():
            if old.get(key) == val:
                continue
            edits.append(
                IdeaEdit(
                    idea_id=idea.id,
                    editor_id=user.id,
                    instance_id=idea.instance_id,
                    field=f"structured_content.{key}",
                    old_value=old.get(key),
                    new_value=val,
                )
            )
        # Drop stale legacy alias keys once their canonical key is stored.
        for alias, canonical in STRUCTURED_FIELD_ALIASES.items():
            if alias in updated and canonical in cleaned:
                updated.pop(alias, None)
        updated.update(cleaned)
        idea.structured_content = updated
        if "elevator_pitch" in cleaned:
            idea.raw_content = cleaned["elevator_pitch"]
    for e in edits:
        db.session.add(e)
    idea.updated_at = datetime.now(timezone.utc)
    db.session.commit()

    return api_ok(
        {
            "idea": idea.to_dict(user_vote=_get_user_vote(user.id, idea.id)),
            "edit_history": [e.to_dict() for e in edits],
        }
    )


@bp.route("/actions/<uuid:result_id>", methods=["PATCH"])
@token_required
def edit_action_result(user, result_id):
    """Edit an existing action result document."""
    result = SecondaryActionResult.query.get_or_404(result_id)
    denied = check_access(result.idea)
    if denied is not None:
        return denied

    data = request.get_json() or {}
    result_data = data.get("result_data")
    if result_data is None and "result_data" not in data:
        # Allow other edits (none currently); fall through.
        pass
    if result_data is not None and not isinstance(result_data, dict):
        return api_error("result_data must be an object.", status_code=400)
    if result_data is not None and not result_data:
        return api_error("result_data cannot be empty.", status_code=400)
    if "result_data" not in data:
        return api_error("result_data is required.", status_code=400)

    if result_data is not None:
        from pydantic import ValidationError

        from app.models import ActionType
        from app.schemas.ollama_schemas import _ACTION_SCHEMAS

        schema = _ACTION_SCHEMAS.get(
            result.action_type.value
            if hasattr(result.action_type, "value")
            else str(result.action_type)
        )
        if schema is not None:
            try:
                schema.model_validate(result_data)
            except ValidationError as exc:
                return api_error(
                    "result_data does not match the expected schema.",
                    status_code=400,
                    errors=exc.errors(),
                )

        if result.action_type in (ActionType.PRD_DOC, ActionType.DESIGN_DOC):
            # Documents are versioned, never overwritten: keep the old row
            # (so its comment threads stay pinned) and make the edit current.
            result.is_current = False
            result = SecondaryActionResult(
                idea_id=result.idea_id,
                action_type=result.action_type,
                model_used=result.model_used,
                result_data=result_data,
                target_id=result.target_id,
                version=result.version + 1,
                is_current=True,
                edited_by_id=user.id,
            )
            db.session.add(result)
        else:
            result.result_data = result_data
    db.session.commit()

    return api_ok({"action_result": result.to_dict(), "version": result.version})


@bp.route("/ideas/<uuid:idea_id>/tests", methods=["GET"])
@token_required
def list_idea_tests(user, idea_id):
    from app.models import IdeaTest, TestStatus, TestType

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    status_filter = request.args.get("status")
    type_filter = request.args.get("type")
    q = IdeaTest.query.filter_by(idea_id=idea.id)
    if status_filter:
        try:
            q = q.filter(IdeaTest.status == TestStatus(status_filter))
        except ValueError:
            return api_error("Unknown status filter.", 400)
    if type_filter:
        try:
            q = q.filter(IdeaTest.test_type == TestType(type_filter))
        except ValueError:
            return api_error("Unknown type filter.", 400)
    rows = q.order_by(IdeaTest.created_at.asc()).all()
    return api_ok({"tests": [r.to_dict() for r in rows]})


@bp.route("/ideas/<uuid:idea_id>/tests/run", methods=["POST"])
@token_required
def run_idea_tests_endpoint(user, idea_id):
    """Kick off the build's generated test suite (or selected subset) in the background."""
    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    from app.tasks.test_tasks import run_idea_tests

    data = request.get_json(silent=True) or {}
    selected = data.get("test_ids") or []
    if not isinstance(selected, list):
        selected = []
    selected = [str(x) for x in selected]
    async_result = run_idea_tests.apply_async(
        args=[str(idea.id), selected], queue="default"
    )
    return api_ok(
        {
            "message": "Tests started; refresh to see results.",
            "run_id": async_result.id,
        },
        202,
    )


@bp.route("/ideas/<uuid:idea_id>/tests/run-status", methods=["GET"])
@token_required
def idea_tests_run_status(user, idea_id):
    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    from app.models import SecondaryActionResult, TestRun

    row = (
        TestRun.query.filter_by(idea_id=idea.id)
        .order_by(TestRun.started_at.desc())
        .first()
    )
    if row is None:
        return api_ok({"run": None})
    data = row.to_dict()
    # BUG.129: a run started before the current build's verification was
    # recorded is stale — don't present it as the state of this build.
    written = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="BUILD_CODE", is_current=True
    ).first()
    verification = (written.result_data or {}).get("verification") or {}
    checked_at = (
        verification.get("checked_at") if isinstance(verification, dict) else None
    )
    if checked_at and row.started_at is not None:
        from app.models.types import ensure_aware

        data["stale"] = ensure_aware(row.started_at) < ensure_aware(
            __import__("datetime").datetime.fromisoformat(checked_at)
        )
    else:
        data["stale"] = False
    return api_ok({"run": data})


@bp.route("/ideas/<uuid:idea_id>/tests", methods=["POST"])
@token_required
def create_idea_test(user, idea_id):
    from app.models import IdeaTest, TestStatus, TestType

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return api_error("name is required.", 400)
    test_type = data.get("test_type", TestType.UNIT.value)
    try:
        test_type = TestType(test_type)
    except ValueError:
        return api_error(f"Unknown test_type {test_type!r}.", 400)
    status = data.get("status", TestStatus.NOT_RUN.value)
    try:
        status = TestStatus(status)
    except ValueError:
        return api_error(f"Unknown status {status!r}.", 400)

    coverage = data.get("coverage_pct")
    if coverage is not None:
        try:
            coverage = float(coverage)
        except (TypeError, ValueError):
            return api_error("coverage_pct must be a number.", 400)
        if coverage < 0 or coverage > 100:
            return api_error("coverage_pct must be 0-100.", 400)

    row = IdeaTest(
        idea_id=idea.id,
        instance_id=getattr(g, "instance_id", None),
        name=name,
        description=data.get("description"),
        test_type=test_type,
        status=status,
        coverage_pct=coverage,
        created_by_id=user.id,
    )
    if status != TestStatus.NOT_RUN:
        row.last_run_at = datetime.now(timezone.utc)
        row.last_run_output = data.get("last_run_output")
    db.session.add(row)
    db.session.commit()
    return api_ok({"test": row.to_dict()}, "Created.", 201)


@bp.route("/ideas/<uuid:idea_id>/tests/<uuid:test_id>", methods=["PUT", "PATCH"])
@token_required
def update_idea_test(user, idea_id, test_id):
    from app.models import IdeaTest, TestStatus, TestType

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    row = IdeaTest.query.filter_by(id=test_id, idea_id=idea.id).first()
    if row is None:
        return api_error("Test not found.", 404)

    data = request.get_json(silent=True) or {}
    if "name" in data:
        name = (data.get("name") or "").strip()
        if not name:
            return api_error("name cannot be empty.", 400)
        row.name = name
    if "description" in data:
        row.description = data.get("description")
    if "test_type" in data:
        try:
            row.test_type = TestType(data["test_type"])
        except ValueError:
            return api_error(f"Unknown test_type {data['test_type']!r}.", 400)
    if "status" in data:
        try:
            row.status = TestStatus(data["status"])
        except ValueError:
            return api_error(f"Unknown status {data['status']!r}.", 400)
        row.last_run_at = datetime.now(timezone.utc)
    if "coverage_pct" in data:
        cov = data["coverage_pct"]
        if cov is None:
            row.coverage_pct = None
        else:
            try:
                cov = float(cov)
            except (TypeError, ValueError):
                return api_error("coverage_pct must be a number.", 400)
            if cov < 0 or cov > 100:
                return api_error("coverage_pct must be 0-100.", 400)
            row.coverage_pct = cov
    if "last_run_output" in data:
        row.last_run_output = data.get("last_run_output")
    db.session.commit()
    return api_ok({"test": row.to_dict()})


@bp.route("/ideas/<uuid:idea_id>/tests/<uuid:test_id>", methods=["DELETE"])
@token_required
def delete_idea_test(user, idea_id, test_id):
    from app.models import IdeaTest

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    row = IdeaTest.query.filter_by(id=test_id, idea_id=idea.id).first()
    if row is None:
        return api_error("Test not found.", 404)
    db.session.delete(row)
    db.session.commit()
    return api_ok({"message": "Deleted."})


@bp.route("/ideas/<uuid:idea_id>/tests/summary", methods=["GET"])
@token_required
def idea_tests_summary(user, idea_id):
    from app.models import IdeaTest, TestStatus

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    rows = IdeaTest.query.filter_by(idea_id=idea.id).all()
    counts = {s.value: 0 for s in TestStatus}
    for r in rows:
        counts[r.status.value] += 1
    coverages = [r.coverage_pct for r in rows if r.coverage_pct is not None]
    return api_ok(
        {
            "total": len(rows),
            "counts": counts,
            "coverage_pct": (sum(coverages) / len(coverages)) if coverages else None,
            "last_run_at": (
                max(
                    (r.last_run_at for r in rows if r.last_run_at), default=None
                ).isoformat()
                if any(r.last_run_at for r in rows)
                else None
            ),
        }
    )


def _idea_app_log_tail(idea, limit=2000):
    """Last lines of a written build's app log (REQ.139), never fatal."""
    from app.models import ManagedApp

    ma = ManagedApp.query.filter_by(idea_id=idea.id).first()
    raw_spec = getattr(ma, "spec", None) if ma is not None else None
    spec = raw_spec if isinstance(raw_spec, dict) else {}
    if isinstance(raw_spec, str):
        try:
            parsed = json.loads(raw_spec)
            spec = parsed if isinstance(parsed, dict) else {}
        except (ValueError, TypeError):
            spec = {}
    path = spec.get("log_path")
    if not isinstance(path, str) or not path or not os.path.exists(path):
        return ""
    try:
        with open(path, "r", errors="replace") as fh:
            return "".join(fh.readlines()[-30:])[-limit:]
    except OSError:
        return ""


@bp.route("/ideas/<uuid:idea_id>/tests/diagnose", methods=["POST"])
@token_required
def diagnose_idea_tests(user, idea_id):
    """Ask the local LLM to diagnose failing tests for an idea."""
    from app.models import Idea, IdeaTest, TestStatus

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied

    failed = (
        IdeaTest.query.filter_by(idea_id=idea.id)
        .filter(IdeaTest.status == TestStatus.FAILED)
        .all()
    )
    failed_names = [r.name for r in failed]
    failed_details = [
        f"{r.name}: {str(r.last_run_output or 'no output')[:160]}" for r in failed
    ]
    log_text = _idea_app_log_tail(idea)

    try:
        prompt = get_internal_prompt("diagnose_tests").render(
            FAILED_TESTS=", ".join(str(n) for n in failed_names) or "none",
            LOG_TAIL=log_text or "n/a",
        )
        from app.services.diagnosis import (
            actionable_fallback,
            diagnose_with_ollama,
            is_actionable_diagnosis,
        )

        # BUG.112/REQ.134: utility role model + chat-sized timeout, not the
        # hardcoded default at 60s.
        from app.services.model_routing import resolve_model

        route = resolve_model(idea=idea, role="utility")
        model = route.model
        if route.provider == "ollama":
            diagnosis = diagnose_with_ollama(prompt, model=model, timeout=120.0)
        else:
            from types import SimpleNamespace

            from app.services.llm_backends import generate_for_prompt

            shim = SimpleNamespace(
                provider=route.provider,
                model_name=model,
                instance_id=idea.instance_id,
            )
            diagnosis = generate_for_prompt(
                shim, prompt, json_mode=False, timeout=120.0
            ).text
    except Exception as exc:
        # Diagnosis is advisory: a failure here must never become a 500.
        return api_ok({"diagnosis": f"Diagnosis failed: {exc}"})
    source = "model"
    if not is_actionable_diagnosis(diagnosis):
        # BUG.170: one focused retry, then a deterministic UI-actionable
        # answer. Never show a "contact the developers" deflection.
        strict_prompt = (
            prompt + "\n\nName the exact file, function or endpoint to change and "
            "the concrete edit. Do not tell the user to contact developers."
        )
        try:
            retried = diagnose_with_ollama(strict_prompt, model=model, timeout=120.0)
        except Exception:
            retried = ""
        if is_actionable_diagnosis(retried):
            diagnosis = retried
        else:
            diagnosis = actionable_fallback(failed_details)
            source = "fallback"
    return api_ok({"diagnosis": diagnosis, "source": source})


@bp.route("/ideas/<uuid:idea_id>/tests/repair", methods=["POST"])
@token_required
def repair_idea_tests(user, idea_id):
    """REQ.139: queue a BUILD_CODE repair from failed generated-app tests."""
    from app.models import IdeaTest, SecondaryActionResult, TestStatus
    from app.services.build_targets import resolve_build_target

    idea = Idea.query.get_or_404(idea_id)
    denied = check_access(idea)
    if denied is not None:
        return denied
    if not _membership_allows_admin(user):
        return api_error("Admin access required.", status_code=403)

    failed = (
        IdeaTest.query.filter_by(idea_id=idea.id)
        .filter(IdeaTest.status == TestStatus.FAILED)
        .all()
    )
    if not failed:
        return api_error("No failed tests to repair.", status_code=400)
    # REQ.140: stop the repair loop after three attempts. Further tries
    # rarely change the generated code and cost the user hours.
    from app.models import PromptRun as _Run

    attempts = _Run.query.filter_by(idea_id=idea.id, triggered_by="test-repair").count()
    if attempts >= 3:
        return api_error(
            "Three repair attempts have already been tried for this idea. "
            "Review the Build tab and tests manually before trying again.",
            status_code=409,
        )
    row = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="BUILD_CODE", is_current=True
    ).first()
    if row is None or not (row.result_data or {}).get("written"):
        return api_error("No written build to repair.", status_code=404)
    target, reason = resolve_build_target(
        idea, explicit_id=row.target_id, allow_create=False
    )
    if target is None:
        return api_error(reason or "Build repo not found.", status_code=404)

    details = [
        f"- {item.name}: {str(item.last_run_output or 'no output')[:300]}"
        for item in failed
    ]
    feedback = (
        "Generated-app tests are failing. Fix the generated source and "
        "requirements so these checks pass; keep everything that already "
        "works and do not rewrite the test definitions.\n\n"
        + "\n".join(details)
        + "\n\n### App log tail\n"
        + (_idea_app_log_tail(idea) or "n/a")
    )[:4000]
    try:
        stage = int((row.result_data or {}).get("build_stage") or 1)
    except (TypeError, ValueError):
        stage = 1
    job_id, run_id, err = _enqueue_action(
        idea,
        "BUILD_CODE",
        {
            "target_id": str(target.id),
            "build_stage": stage,
            "repair_feedback": feedback,
            "repair_failure_kind": "test_failure",
        },
        triggered_by="test-repair",
    )
    if err:
        return api_error(err, status_code=400)
    return api_ok(
        {"job_id": job_id, "run_id": run_id, "message": "Repair preview queued."},
        status_code=202,
    )

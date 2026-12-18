"""Chat-to-AI orchestration (Phase 4).

Turns persist who/when/model/phase plus content hashes; logs carry
hashes only, never bodies or keys. Iterate writes versioned idea
updates (IdeaEdit audit + snapshots); rollback restores any iterate
snapshot, itself fully audited.
"""

import re
from types import SimpleNamespace
from typing import Any

import structlog

from app.extensions import db
from app.models import ChatSession, ChatTurn, IdeaEdit
from app.models.chat import content_hash
from app.services.action_context import build_idea_context
from app.services.internal_prompts import get_internal_prompt
from app.services.llm_backends import (
    BudgetExhausted,
    ProviderError,
    generate_for_prompt,
    generate_for_prompt_stream,
)
from app.services.ollama_client import OllamaError
from app.services.prompt_templates import get_base_prompt, get_prompt_template

logger = structlog.get_logger()

HISTORY_TURNS = 10
HISTORY_CHARS = 4000
MESSAGE_MAX = 4000

EDITABLE_FIELDS = ("prompt_title", "raw_content", "structured_content")
STRUCTURED_CAPS = {
    "elevator_pitch": 500,
    "target_audience": 300,
    "core_value_proposition": 500,
    "monetization_strategy": 300,
}


class ChatError(ValueError):
    status_code = 400


class ChatNotFoundError(ChatError):
    status_code = 404


def resolve_route(idea: Any, model_override: Any = None) -> Any:
    """Provider/model/instance routing for an idea's chat turns.

    Stage config first (the instance's per-stage settings), then the
    idea's own prompt, then the local default. An admin model_override
    swaps the model within the resolved provider.
    """
    from app.services.model_routing import resolve_model

    # REQ.134: chat uses the instance's chat role (not the lifecycle stage
    # model); an explicit per-run override still wins.
    route = resolve_model(idea=idea, role="chat", model_override=model_override)
    return SimpleNamespace(
        provider=route.provider,
        model_name=route.model,
        instance_id=idea.instance_id,
        num_predict=route.config.get("num_predict"),
        num_ctx=route.config.get("num_ctx"),
    )


def _chat_options(route: Any, temperature: float, floor: int = 1500) -> dict:
    """Per-role chat options (REQ.134): role num_predict wins, else the
    role default floor; role num_ctx forwarded when configured."""
    configured = getattr(route, "num_predict", None)
    try:
        configured = int(configured) if configured is not None else 0
    except (TypeError, ValueError):
        configured = 0
    options = {
        "temperature": temperature,
        "num_predict": max(configured, floor),
    }
    num_ctx = getattr(route, "num_ctx", None)
    if num_ctx:
        options["num_ctx"] = int(num_ctx)
    return options


def get_or_create_session(idea: Any, user: Any, model: str) -> Any:
    session = (
        ChatSession.query.filter_by(idea_id=idea.id, user_id=user.id)
        .order_by(ChatSession.created_at.desc())
        .first()
    )
    if session is None:
        session = ChatSession(
            idea_id=idea.id,
            user_id=user.id,
            instance_id=idea.instance_id,
            phase=idea.status.value,
            model_used=model,
        )
        db.session.add(session)
        db.session.flush()
    return session


def _history_text(session: Any, kind: str = "chat") -> str:
    turns = (
        session.turns.filter(ChatTurn.kind == kind)
        .order_by(ChatTurn.created_at.desc())
        .limit(HISTORY_TURNS)
        .all()
    )
    turns = list(reversed(turns))
    lines = []
    budget = HISTORY_CHARS
    for turn in reversed(turns):
        chunk = f"{turn.role.upper()}: {turn.content[:1000]}"
        if len(chunk) > budget:
            break
        lines.append(chunk)
        budget -= len(chunk)
    return "\n".join(reversed(lines))


def _record_turn(
    session: Any,
    role: str,
    kind: str,
    content: str,
    model: Any = None,
    result: Any = None,
    snapshot_before: Any = None,
    snapshot_after: Any = None,
) -> Any:
    turn = ChatTurn(
        session_id=session.id,
        instance_id=session.instance_id,
        role=role,
        kind=kind,
        content=content,
        content_hash=content_hash(content),
        snapshot_before=snapshot_before,
        snapshot_after=snapshot_after,
        model_used=model,
        prompt_tokens=getattr(result, "prompt_tokens", 0) or 0,
        completion_tokens=getattr(result, "completion_tokens", 0) or 0,
        cost_cents=getattr(result, "cost_cents", 0) or 0,
    )
    db.session.add(turn)
    db.session.flush()
    logger.info(
        "chat_turn",
        session_id=str(session.id),
        idea_id=str(session.idea_id),
        user_id=str(session.user_id),
        role=role,
        kind=kind,
        model=model,
        content_hash=turn.content_hash,
        prompt_tokens=turn.prompt_tokens,
        completion_tokens=turn.completion_tokens,
        cost_cents=turn.cost_cents,
    )
    return turn


def chat_turn(idea: Any, user: Any, message: str, model_override: Any = None) -> Any:
    """One conversational turn: no idea changes, reply in prose."""
    from app.models import require_entitlement

    route = resolve_route(idea, model_override)
    if route.provider != "ollama":
        require_entitlement(idea.instance_id, "hosted_ai")
    session = get_or_create_session(idea, user, route.model_name)
    system = get_base_prompt() + "\n" + get_internal_prompt("chat_system").body
    supporting = build_idea_context(idea, max_chars=8000)
    history = _history_text(session)
    prompt_text = (
        f"### IDEA CONTEXT\n{supporting}\n\n"
        + (f"### CONVERSATION SO FAR\n{history}\n\n" if history else "")
        + f"### USER\n{message}"
    )
    _record_turn(session, "user", "chat", message, route.model_name)

    def _generate():
        return generate_for_prompt(
            route,
            prompt_text,
            system=system,
            options=_chat_options(route, 0.7),
            timeout=120.0,
            user_id=user.id,
            json_mode=False,
        )

    try:
        result = _generate()
    except OllamaError as exc:
        # A single model timeout should not lose the user's message or kill
        # the gunicorn worker. Retry once, then fail as a friendly JSON error.
        logger.warning(
            "chat_generation_retry",
            idea_id=str(idea.id),
            model=route.model_name,
            error=str(exc)[:200],
        )
        try:
            result = _generate()
        except OllamaError as exc2:
            raise ChatError(
                f"The AI model '{route.model_name}' did not respond. "
                "Try again or choose another model."
            ) from exc2
    reply = _record_turn(
        session, "assistant", "chat", result.text, route.model_name, result
    )
    db.session.commit()
    return session, reply


_STOP_PHRASES = (
    "that's enough",
    "that is enough",
    "thats enough",
    "finalize",
    "finalise",
    "wrap up",
    "finish up",
    "i'm finished",
    "im finished",
    "that's all",
    "that is all",
    "thats all",
    "i'm done",
    "im done",
)


def is_refine_stop_signal(message: str) -> bool:
    """True when a guided-refine answer clearly tells the coach to stop."""
    text = " " + re.sub(r"[^a-z']+", " ", (message or "").lower()).strip() + " "
    if re.search(r"\bstop\b", text):
        return True
    return any(phrase in text for phrase in _STOP_PHRASES)


def _extract_question_text(text: str) -> str:
    """Unwrap a JSON-wrapped question reply into plain prose.

    The base system prompt pushes JSON output, so small models may
    answer a guided-refine turn with ``{"question": "..."}`` (possibly
    fenced) despite the plain-prose instruction. Anything else is
    returned unchanged.
    """
    import json

    cleaned = re.sub(r"^```(?:json)?\s*", "", (text or "").strip())
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
    except (ValueError, TypeError):
        return text
    if isinstance(parsed, dict):
        for key in ("question", "content", "text"):
            value = parsed.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return text


def _store_refine_snapshot(idea: Any, route: Any, snapshot: dict) -> Any:
    """Persist a guided-refine snapshot as the current REFINE result.

    Additive (REQ.124 AC4): the idea's own fields are left untouched;
    the snapshot becomes a new versioned SecondaryActionResult.
    """
    from app.models import ActionType, SecondaryActionResult

    latest = (
        SecondaryActionResult.query.filter_by(
            idea_id=idea.id, action_type=ActionType.REFINE
        )
        .order_by(SecondaryActionResult.version.desc())
        .first()
    )
    current = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type=ActionType.REFINE, is_current=True
    ).first()
    if current is not None:
        current.is_current = False
    row = SecondaryActionResult(
        idea_id=idea.id,
        action_type=ActionType.REFINE,
        model_used=route.model_name,
        provider_used=route.provider,
        result_data=snapshot,
        version=(latest.version + 1) if latest is not None else 1,
        is_current=True,
        instance_id=idea.instance_id,
    )
    db.session.add(row)
    db.session.flush()
    return row


def guided_refine_turn(
    idea: Any,
    user: Any,
    message: str,
    model_override: Any = None,
    finalize: bool = False,
) -> Any:
    """One guided-refine turn (REQ.124).

    Prose mode asks exactly one focused question and never ends the
    session on its own. On the user's stop signal (typed stop word or
    the panel's Stop button, ``finalize=True``) the turn switches to
    JSON mode, validates a RefineOutput snapshot, stores it as the
    current REFINE result, and returns it as the third value.
    An empty ``message`` starts/continues the session with a question.
    Returns ``(session, reply_turn, snapshot_or_none)``.
    """
    from app.models import require_entitlement

    route = resolve_route(idea, model_override)
    if route.provider != "ollama":
        require_entitlement(idea.instance_id, "hosted_ai")
    session = get_or_create_session(idea, user, route.model_name)
    supporting = build_idea_context(idea, max_chars=8000)
    message = (message or "").strip()
    if message:
        _record_turn(session, "user", "refine", message, route.model_name)
    history = _history_text(session, kind="refine")
    conversation = (
        f"### GUIDED REFINE CONVERSATION SO FAR\n{history}\n\n" if history else ""
    )
    stopping = finalize or is_refine_stop_signal(message)

    if stopping:
        template = get_prompt_template("REFINE")
        prompt_text = template.render(
            ORIGINAL_IDEA_CONTENT=idea.raw_content,
            SUPPORTING_MATERIAL=supporting + "\n\n" + conversation,
            BUILD_STAGE_INSTRUCTION="",
        )
        prompt_text += (
            "\n\nThe user has signalled stop. Output ONLY the snapshot JSON "
            "object matching the schema above — no prose, no questions."
        )

        def _snapshot_generate():
            return generate_for_prompt(
                route,
                prompt_text,
                system=get_base_prompt(),
                options=_chat_options(route, 0.3, floor=4000),
                timeout=180.0,
                user_id=user.id,
                json_mode=True,
            )

        try:
            result = _snapshot_generate()
        except OllamaError:
            try:
                result = _snapshot_generate()
            except OllamaError as exc:
                raise ChatError(
                    f"The AI model '{route.model_name}' did not respond. "
                    "Try again or choose another model."
                ) from exc
        from app.schemas.ollama_schemas import validate_ollama_output

        text = re.sub(r"^```(?:json)?\s*", "", (result.text or "").strip())
        text = re.sub(r"\s*```$", "", text)
        try:
            validated = validate_ollama_output("REFINE", text)
        except Exception as exc:
            raise ChatError(
                "The guided refine could not build a valid snapshot from "
                "this conversation. Try answering once more, then stop again."
            ) from exc
        snapshot = validated.model_dump()
        _store_refine_snapshot(idea, route, snapshot)
        content = (
            "Refined idea snapshot saved.\n\n"
            f"Elevator pitch: {snapshot['elevator_pitch']}\n"
            f"Target audience: {snapshot['target_audience']}\n"
            f"Core value proposition: {snapshot['core_value_proposition']}\n"
            f"Monetization strategy: {snapshot['monetization_strategy']}"
        )
        reply = _record_turn(
            session,
            "assistant",
            "refine",
            content,
            route.model_name,
            result,
            snapshot_after=snapshot,
        )
        db.session.commit()
        return session, reply, snapshot

    system = get_base_prompt() + "\n" + get_internal_prompt("refine_chat").body
    if message:
        prompt_text = (
            f"### IDEA CONTEXT\n{supporting}\n\n" f"{conversation}### USER\n{message}"
        )
    else:
        prompt_text = (
            f"### IDEA CONTEXT\n{supporting}\n\n"
            f"{conversation}"
            "Begin the guided refinement: ask your first focused question."
        )

    def _question_generate():
        return generate_for_prompt(
            route,
            prompt_text,
            system=system,
            options=_chat_options(route, 0.7),
            timeout=120.0,
            user_id=user.id,
            json_mode=False,
        )

    try:
        result = _question_generate()
    except OllamaError:
        try:
            result = _question_generate()
        except OllamaError as exc:
            raise ChatError(
                f"The AI model '{route.model_name}' did not respond. "
                "Try again or choose another model."
            ) from exc
    reply = _record_turn(
        session,
        "assistant",
        "refine",
        _extract_question_text(result.text),
        route.model_name,
        result,
    )
    db.session.commit()
    return session, reply, None


def chat_turn_stream(
    idea: Any, user: Any, message: str, model_override: Any = None
) -> Any:
    """Streaming twin of chat_turn(); yields SSE-ready event dicts."""
    from app.models import require_entitlement

    route = resolve_route(idea, model_override)
    if route.provider != "ollama":
        require_entitlement(idea.instance_id, "hosted_ai")
    session = get_or_create_session(idea, user, route.model_name)
    system = get_base_prompt() + "\n" + get_internal_prompt("chat_system").body
    supporting = build_idea_context(idea, max_chars=8000)
    history = _history_text(session)
    prompt_text = (
        f"### IDEA CONTEXT\n{supporting}\n\n"
        + (f"### CONVERSATION SO FAR\n{history}\n\n" if history else "")
        + f"### USER\n{message}"
    )
    _record_turn(session, "user", "chat", message, route.model_name)

    def _stream():
        return generate_for_prompt_stream(
            route,
            prompt_text,
            system=system,
            options=_chat_options(route, 0.7),
            timeout=120.0,
            user_id=user.id,
        )

    chunks: list[str] = []
    for attempt in range(2):
        try:
            for delta in _stream():
                chunks.append(delta)
                yield {"type": "delta", "text": delta}
            break
        except OllamaError as exc:
            logger.warning(
                "chat_stream_retry",
                idea_id=str(idea.id),
                model=route.model_name,
                attempt=attempt,
                error=str(exc)[:200],
            )
            chunks.clear()
            if attempt == 0:
                yield {"type": "reset"}
            if attempt == 1:
                raise ChatError(
                    f"The AI model '{route.model_name}' did not respond. "
                    "Try again or choose another model."
                ) from exc
    content = "".join(chunks)
    reply = _record_turn(session, "assistant", "chat", content, route.model_name)
    db.session.commit()
    yield {
        "type": "done",
        "reply_id": str(reply.id),
        "content": reply.content,
    }


def _validate_content_updates(updates: dict) -> dict:
    """Same rules as the admin content editor (twin: keep in sync)."""
    if not isinstance(updates, dict) or not updates:
        raise ChatError("content must be a non-empty object.")
    unknown = [k for k in updates if k not in EDITABLE_FIELDS]
    if unknown:
        raise ChatError(f"Unknown content fields: {', '.join(unknown)}.")
    cleaned: dict = {}
    if "prompt_title" in updates:
        title = updates["prompt_title"]
        if not isinstance(title, str) or not title.strip():
            raise ChatError("prompt_title must not be empty.")
        if len(title.strip()) > 200:
            raise ChatError("prompt_title must be 200 characters or fewer.")
        cleaned["prompt_title"] = title.strip()
    if "raw_content" in updates:
        body = updates["raw_content"]
        if not isinstance(body, str) or not body.strip():
            raise ChatError("raw_content must not be empty.")
        cleaned["raw_content"] = body.strip()
    if "structured_content" in updates:
        sc = updates["structured_content"]
        if not isinstance(sc, dict):
            raise ChatError("structured_content must be an object.")
        unknown_sc = [k for k in sc if k not in STRUCTURED_CAPS]
        if unknown_sc:
            raise ChatError(f"Unknown structured fields: {', '.join(unknown_sc)}.")
        fields = {}
        for key, cap in STRUCTURED_CAPS.items():
            if key not in sc:
                continue
            val = sc[key]
            if not isinstance(val, str) or not val.strip():
                raise ChatError(f"{key} must be a non-empty string.")
            if len(val.strip()) > cap:
                raise ChatError(f"{key} must be {cap} characters or fewer.")
            fields[key] = val.strip()
        if not fields:
            raise ChatError("structured_content must include at least one known field.")
        cleaned["structured_content"] = fields
    if not cleaned:
        raise ChatError("Nothing to update.")
    return cleaned


def _snapshot(idea: Any) -> dict:
    sc = idea.structured_content
    return {
        "prompt_title": idea.prompt_title,
        "raw_content": idea.raw_content,
        "structured_content": dict(sc) if isinstance(sc, dict) else sc,
    }


def _apply_snapshot(idea: Any, user: Any, snapshot: dict, prefix: str) -> list:
    """Restore fields from a snapshot, auditing each change. Returns edits."""
    edits = []
    current = _snapshot(idea)
    for field in EDITABLE_FIELDS:
        if field not in snapshot:
            continue
        new_value = snapshot[field]
        if field == "structured_content" and isinstance(new_value, dict):
            updated = dict(current[field]) if isinstance(current[field], dict) else {}
            for key, val in new_value.items():
                if updated.get(key) == val:
                    continue
                edits.append(
                    IdeaEdit(
                        idea_id=idea.id,
                        editor_id=user.id,
                        field=f"{prefix}.structured_content.{key}",
                        old_value=updated.get(key),
                        new_value=val,
                    )
                )
                updated[key] = val
            idea.structured_content = updated
        else:
            if current[field] == new_value:
                continue
            edits.append(
                IdeaEdit(
                    idea_id=idea.id,
                    editor_id=user.id,
                    field=f"{prefix}.{field}",
                    old_value=current[field],
                    new_value=new_value,
                )
            )
            setattr(idea, field, new_value)
    for edit in edits:
        if getattr(edit, "instance_id", None) is None and idea.instance_id is not None:
            edit.instance_id = idea.instance_id
        db.session.add(edit)
    return edits


def iterate_idea(
    idea: Any,
    user: Any,
    content: dict,
    message: Any = None,
    model_override: Any = None,
) -> Any:
    """Apply explicit content updates as a versioned iteration."""
    from app.utils.tenancy import stamp

    cleaned = _validate_content_updates(content)
    route = resolve_route(idea, model_override)
    session = get_or_create_session(idea, user, route.model_name)
    before = _snapshot(idea)
    if message:
        _record_turn(session, "user", "iterate", message, route.model_name)
    _apply_snapshot(idea, user, cleaned, prefix="iterate")
    after = _snapshot(idea)
    turn = _record_turn(
        session,
        "assistant",
        "iterate",
        message or "Applied content iteration.",
        route.model_name,
        snapshot_before=before,
        snapshot_after=after,
    )
    db.session.commit()
    return session, turn


def rollback_turn(idea: Any, user: Any, turn_id: Any) -> Any:
    """Restore an iterate turn's before-snapshot (fully audited)."""
    from app.utils.tenancy import stamp

    turn = db.session.get(ChatTurn, turn_id)
    if turn is None:
        raise ChatNotFoundError("Turn not found.")
    session = db.session.get(ChatSession, turn.session_id)
    if session is None or session.idea_id != idea.id:
        raise ChatNotFoundError("Turn does not belong to this idea.")
    if turn.kind != "iterate" or not turn.snapshot_before:
        raise ChatError("Only iterate turns with snapshots can be rolled back.")
    route = resolve_route(idea)
    current = _snapshot(idea)
    _apply_snapshot(idea, user, dict(turn.snapshot_before), prefix="rollback")
    restored = _snapshot(idea)
    rollback = _record_turn(
        session,
        "assistant",
        "rollback",
        f"Rolled back to the state before turn {turn.id}.",
        route.model_name,
        snapshot_before=current,
        snapshot_after=restored,
    )
    db.session.commit()
    return rollback

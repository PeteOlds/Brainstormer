"""Phase 4: chat turns, iterate versions, rollback, gates."""

import json
from unittest.mock import patch

from app.extensions import db
from app.models import ChatSession, ChatTurn, Idea, IdeaEdit
from app.services.llm_backends import GenerationResult


def make_idea(ref="IDEA-C1", instance_id=None):
    idea = Idea(
        reference_code=ref,
        prompt_title="Original title",
        raw_content="Original content",
        structured_content={"elevator_pitch": "Original pitch"},
        prompt_config_id=None,
        instance_id=instance_id,
    )
    db.session.add(idea)
    db.session.commit()
    return idea.id


def mock_reply(text="Sounds like a plan.", model="llama3:8b"):
    return patch(
        "app.services.chat.generate_for_prompt",
        return_value=GenerationResult(text=text, model=model),
    )


def test_chat_stream_emits_deltas(admin_client, app):
    with app.app_context():
        idea_id = make_idea(ref="IDEA-CSTREAM")

    def _events(*args, **kwargs):
        yield {"type": "delta", "text": "Hello "}
        yield {"type": "delta", "text": "world"}
        yield {"type": "done", "reply_id": "r1", "content": "Hello world"}

    with patch("app.services.chat.chat_turn_stream", side_effect=_events):
        res = admin_client.post(
            f"/api/v1/ideas/{idea_id}/chat/stream", json={"message": "hi"}
        )
    assert res.status_code == 200
    assert "text/event-stream" in res.content_type
    body = res.get_data(as_text=True)
    assert '"text": "Hello "' in body
    assert '"type": "done"' in body


def test_chat_stream_requires_message(admin_client, app):
    with app.app_context():
        idea_id = make_idea(ref="IDEA-CSTREAM2")
    res = admin_client.post(
        f"/api/v1/ideas/{idea_id}/chat/stream", json={"message": ""}
    )
    assert res.status_code == 400


def test_chat_iterate_rollback_round_trip(admin_client, app):
    with app.app_context():
        idea_id = make_idea()

    with mock_reply():
        res = admin_client.post(
            f"/api/v1/ideas/{idea_id}/chat", json={"message": "What do you think?"}
        )
    assert res.status_code == 200, res.get_json()
    data = res.get_json()["data"]
    assert data["reply"]["role"] == "assistant"
    assert data["reply"]["content"] == "Sounds like a plan."

    res = admin_client.post(
        f"/api/v1/ideas/{idea_id}/chat/iterate",
        json={
            "content": {"prompt_title": "Rewritten title"},
            "message": "Tighten it up",
        },
    )
    assert res.status_code == 200, res.get_json()
    assert res.get_json()["data"]["idea"]["prompt_title"] == "Rewritten title"
    turn_id = res.get_json()["data"]["turn"]["id"]

    with app.app_context():
        edits = IdeaEdit.query.filter_by(idea_id=idea_id).all()
        assert any(e.field == "iterate.prompt_title" for e in edits)

    res = admin_client.post(
        f"/api/v1/ideas/{idea_id}/chat/rollback", json={"turn_id": turn_id}
    )
    assert res.status_code == 200, res.get_json()
    body = res.get_json()["data"]
    assert body["idea"]["prompt_title"] == "Original title"
    assert body["turn"]["kind"] == "rollback"

    with app.app_context():
        fields = {e.field for e in IdeaEdit.query.filter_by(idea_id=idea_id).all()}
        assert "iterate.prompt_title" in fields
        assert "rollback.prompt_title" in fields


def test_chat_excludes_ignored_comments(admin_client, app):
    from app.models import Comment, User

    with app.app_context():
        idea_id = make_idea(ref="IDEA-C2")
        user = User.query.first()
        db.session.add(
            Comment(
                idea_id=idea_id, user_id=user.id, body="visible thought", phase="SPARK"
            )
        )
        hidden = Comment(
            idea_id=idea_id,
            user_id=user.id,
            body="secret thought",
            phase="SPARK",
            is_ignored=True,
        )
        db.session.add(hidden)
        db.session.commit()

    captured = {}
    real = GenerationResult(text="ok", model="m")

    def fake_generate(route, prompt_text, **kwargs):
        captured["prompt"] = prompt_text
        return real

    with patch("app.services.chat.generate_for_prompt", side_effect=fake_generate):
        res = admin_client.post(f"/api/v1/ideas/{idea_id}/chat", json={"message": "hi"})
    assert res.status_code == 200, res.get_json()
    assert "visible thought" in captured["prompt"]
    assert "secret thought" not in captured["prompt"]


def test_chat_user_cannot_iterate_or_override(client, auth_user, app, admin_client):
    _email, token = auth_user
    headers = {"Authorization": f"Bearer {token}"}
    with app.app_context():
        idea_id = make_idea(ref="IDEA-C3")

    assert (
        client.post(
            f"/api/v1/ideas/{idea_id}/chat/iterate",
            json={"content": {"prompt_title": "x"}},
            headers=headers,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/ideas/{idea_id}/chat/rollback",
            json={"turn_id": "00000000-0000-0000-0000-000000000000"},
            headers=headers,
        ).status_code
        == 403
    )
    res = client.post(
        f"/api/v1/ideas/{idea_id}/chat",
        json={"message": "hi", "model_override": "m"},
        headers=headers,
    )
    assert res.status_code == 403

    with mock_reply():
        res = client.post(
            f"/api/v1/ideas/{idea_id}/chat", json={"message": "hi"}, headers=headers
        )
    assert res.status_code == 200, res.get_json()

    res = client.get(f"/api/v1/ideas/{idea_id}/chat", headers=headers)
    assert res.status_code == 200
    assert len(res.get_json()["data"]["sessions"]) == 1
    assert len(res.get_json()["data"]["sessions"][0]["turns"]) == 2


def test_chat_cross_instance_404(app, client):
    from app.models import Instance, Membership, User

    with app.app_context():
        inst = Instance(number=40, name="ChatOther")
        db.session.add(inst)
        db.session.flush()
        user = User(email="chat-iso@t.test")
        user.set_password("password123")
        db.session.add(user)
        db.session.flush()
        home = Instance(number=41, name="ChatHome")
        db.session.add(home)
        db.session.flush()
        db.session.add(Membership(user_id=user.id, instance_id=home.id, role="USER"))
        other_idea = make_idea(ref="IDEA-C4", instance_id=inst.id)
        db.session.commit()
        hid, oid = str(home.id), str(other_idea)

    res = client.post(
        "/api/v1/login",
        json={
            "email": "chat-iso@t.test",
            "password": "password123",
            "instance_id": hid,
        },
    )
    headers = {"Authorization": f"Bearer {res.get_json()['data']['access_token']}"}
    assert (
        client.post(
            f"/api/v1/ideas/{oid}/chat", json={"message": "hi"}, headers=headers
        ).status_code
        == 404
    )
    assert client.get(f"/api/v1/ideas/{oid}/chat", headers=headers).status_code == 404


def test_chat_enabled_gate(app, client, admin_client):
    from app.models import Instance, InstanceAIConfig, Membership, User

    with app.app_context():
        inst = Instance(number=42, name="ChatGate")
        db.session.add(inst)
        db.session.flush()
        admin = User(email="chat-gate@t.test")
        admin.set_password("password123")
        db.session.add(admin)
        db.session.flush()
        db.session.add(
            Membership(user_id=admin.id, instance_id=inst.id, role="INSTANCE_ADMIN")
        )
        db.session.add(
            InstanceAIConfig(instance_id=inst.id, provider="openai", chat_enabled=False)
        )
        gated_idea = make_idea(ref="IDEA-C5", instance_id=inst.id)
        db.session.commit()
        iid, gid = str(inst.id), str(gated_idea)

    res = client.post(
        "/api/v1/login",
        json={
            "email": "chat-gate@t.test",
            "password": "password123",
            "instance_id": iid,
        },
    )
    headers = {"Authorization": f"Bearer {res.get_json()['data']['access_token']}"}
    res = client.post(
        f"/api/v1/ideas/{gid}/chat", json={"message": "hi"}, headers=headers
    )
    assert res.status_code == 403
    assert res.get_json().get("error_code") == "CHAT_DISABLED"

    with app.app_context():
        InstanceAIConfig.query.filter_by(instance_id=uuid_parse(iid)).update(
            {"chat_enabled": True}
        )
        db.session.commit()
    with mock_reply():
        res = client.post(
            f"/api/v1/ideas/{gid}/chat", json={"message": "hi"}, headers=headers
        )
    assert res.status_code == 200, res.get_json()


def uuid_parse(value):
    import uuid

    return uuid.UUID(str(value))


def test_rollback_validation(admin_client, app):
    with app.app_context():
        idea_id = make_idea(ref="IDEA-C6")

    res = admin_client.post(
        f"/api/v1/ideas/{idea_id}/chat/rollback", json={"turn_id": "nope"}
    )
    assert res.status_code == 400
    res = admin_client.post(
        f"/api/v1/ideas/{idea_id}/chat/rollback",
        json={"turn_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert res.status_code == 404

    with mock_reply():
        admin_client.post(f"/api/v1/ideas/{idea_id}/chat", json={"message": "hi"})
    with app.app_context():
        turn = ChatTurn.query.filter_by(kind="chat").first()
        turn_id = str(turn.id)
    res = admin_client.post(
        f"/api/v1/ideas/{idea_id}/chat/rollback", json={"turn_id": turn_id}
    )
    assert res.status_code == 400


def test_iterate_validation(admin_client, app):
    with app.app_context():
        idea_id = make_idea(ref="IDEA-C7")

    res = admin_client.post(
        f"/api/v1/ideas/{idea_id}/chat/iterate", json={"content": {}}
    )
    assert res.status_code == 400
    res = admin_client.post(
        f"/api/v1/ideas/{idea_id}/chat/iterate", json={"content": {"nope": "x"}}
    )
    assert res.status_code == 400
    res = admin_client.post(
        f"/api/v1/ideas/{idea_id}/chat/iterate",
        json={"content": {"prompt_title": "x" * 201}},
    )
    assert res.status_code == 400


_REFINE_SNAPSHOT = {
    "elevator_pitch": "Inventory autopilot for small retailers",
    "target_audience": "Independent retailers with under five staff",
    "core_value_proposition": "Stockouts prevented without manual counting",
    "monetization_strategy": "Monthly subscription per store",
}


def _snapshot_mock():
    return patch(
        "app.services.chat.generate_for_prompt",
        return_value=GenerationResult(
            text=json.dumps(_REFINE_SNAPSHOT), model="llama3:8b"
        ),
    )


def test_guided_refine_start_asks_first_question(admin_client, app):
    with app.app_context():
        idea_id = make_idea(ref="IDEA-GR1")

    with mock_reply(text="Who exactly feels this pain today?") as mock_gen:
        res = admin_client.post(f"/api/v1/ideas/{idea_id}/refine", json={"start": True})

    assert res.status_code == 200, res.get_json()
    data = res.get_json()["data"]
    assert data["finalized"] is False
    assert data["snapshot"] is None
    assert data["reply"]["kind"] == "refine"
    assert data["reply"]["content"] == "Who exactly feels this pain today?"
    # Prose mode: no JSON forcing, guided system prompt in play.
    assert mock_gen.call_args.kwargs["json_mode"] is False
    assert "ONE focused analytical question" in mock_gen.call_args.kwargs["system"]
    # BUG.103: plain-language rules must reach the model.
    assert "Never reference internal labels" in mock_gen.call_args.kwargs["system"]
    assert "US-01/US1" in mock_gen.call_args.kwargs["system"]
    assert "explain it in the same sentence" in mock_gen.call_args.kwargs["system"]
    with app.app_context():
        from app.models import ActionType, SecondaryActionResult

        assert (
            SecondaryActionResult.query.filter_by(action_type=ActionType.REFINE).count()
            == 0
        )
        idea = Idea.query.get(idea_id)
        assert idea.structured_content == {"elevator_pitch": "Original pitch"}


def test_guided_refine_unwraps_json_wrapped_question(admin_client, app):
    """Live-model regression: a {"question": ...} reply renders as prose."""
    with app.app_context():
        idea_id = make_idea(ref="IDEA-GR8")

    wrapped = '```json\n{"question": "Who feels this pain?"}\n```'
    with mock_reply(text=wrapped):
        res = admin_client.post(f"/api/v1/ideas/{idea_id}/refine", json={"start": True})

    assert res.status_code == 200, res.get_json()
    assert res.get_json()["data"]["reply"]["content"] == "Who feels this pain?"


def test_guided_refine_answer_continues_with_history(admin_client, app):
    with app.app_context():
        idea_id = make_idea(ref="IDEA-GR2")

    replies = [
        GenerationResult(text="Who feels this pain?", model="llama3:8b"),
        GenerationResult(text="What do they try today?", model="llama3:8b"),
    ]
    with patch(
        "app.services.chat.generate_for_prompt", side_effect=replies
    ) as mock_gen:
        first = admin_client.post(
            f"/api/v1/ideas/{idea_id}/refine", json={"start": True}
        )
        assert first.status_code == 200, first.get_json()
        second = admin_client.post(
            f"/api/v1/ideas/{idea_id}/refine",
            json={"message": "Night-shift nurses"},
        )

    assert second.status_code == 200, second.get_json()
    assert second.get_json()["data"]["reply"]["content"] == "What do they try today?"
    second_prompt = mock_gen.call_args_list[1].args[1]
    assert "Who feels this pain?" in second_prompt
    assert "Night-shift nurses" in second_prompt


def test_guided_refine_finalize_stores_snapshot_additively(admin_client, app):
    with app.app_context():
        idea_id = make_idea(ref="IDEA-GR3")

    with mock_reply(text="Who feels this pain?"):
        admin_client.post(f"/api/v1/ideas/{idea_id}/refine", json={"start": True})

    with _snapshot_mock() as mock_gen:
        res = admin_client.post(
            f"/api/v1/ideas/{idea_id}/refine", json={"finalize": True}
        )

    assert res.status_code == 200, res.get_json()
    data = res.get_json()["data"]
    assert data["finalized"] is True
    assert data["snapshot"]["elevator_pitch"] == _REFINE_SNAPSHOT["elevator_pitch"]
    assert mock_gen.call_args.kwargs["json_mode"] is True
    with app.app_context():
        from app.models import ActionType, SecondaryActionResult

        rows = SecondaryActionResult.query.filter_by(action_type=ActionType.REFINE)
        assert rows.count() == 1
        row = rows.first()
        assert row.is_current is True
        assert row.version == 1
        assert row.result_data["target_audience"] == _REFINE_SNAPSHOT["target_audience"]
        # Additive: the idea itself is untouched until a snapshot is applied.
        idea = Idea.query.get(idea_id)
        assert idea.structured_content == {"elevator_pitch": "Original pitch"}


def test_guided_refine_stop_word_finalizes(admin_client, app):
    with app.app_context():
        idea_id = make_idea(ref="IDEA-GR4")

    with _snapshot_mock():
        res = admin_client.post(
            f"/api/v1/ideas/{idea_id}/refine", json={"message": "stop"}
        )

    assert res.status_code == 200, res.get_json()
    assert res.get_json()["data"]["finalized"] is True


def test_guided_refine_second_finalize_supersedes(admin_client, app):
    with app.app_context():
        idea_id = make_idea(ref="IDEA-GR5")

    with _snapshot_mock():
        admin_client.post(f"/api/v1/ideas/{idea_id}/refine", json={"finalize": True})
        admin_client.post(f"/api/v1/ideas/{idea_id}/refine", json={"finalize": True})

    with app.app_context():
        from app.models import ActionType, SecondaryActionResult

        rows = (
            SecondaryActionResult.query.filter_by(action_type=ActionType.REFINE)
            .order_by(SecondaryActionResult.version.asc())
            .all()
        )
        assert [r.version for r in rows] == [1, 2]
        assert rows[0].is_current is False
        assert rows[1].is_current is True


def test_guided_refine_invalid_snapshot_stores_nothing(admin_client, app):
    with app.app_context():
        idea_id = make_idea(ref="IDEA-GR6")

    with mock_reply(text="not json at all"):
        res = admin_client.post(
            f"/api/v1/ideas/{idea_id}/refine", json={"finalize": True}
        )

    assert res.status_code == 400
    with app.app_context():
        from app.models import ActionType, SecondaryActionResult

        assert (
            SecondaryActionResult.query.filter_by(action_type=ActionType.REFINE).count()
            == 0
        )


def test_guided_refine_requires_body_start_or_finalize(admin_client, app):
    with app.app_context():
        idea_id = make_idea(ref="IDEA-GR7")

    res = admin_client.post(f"/api/v1/ideas/{idea_id}/refine", json={})
    assert res.status_code == 400


def test_refine_stop_signal_detection():
    from app.services.chat import is_refine_stop_signal

    assert is_refine_stop_signal("stop")
    assert is_refine_stop_signal("Please stop now")
    assert is_refine_stop_signal("That's enough for today")
    assert is_refine_stop_signal("let's finalize")
    assert not is_refine_stop_signal("we should not finish the prototype yet")
    assert not is_refine_stop_signal("Tell me about monetization")

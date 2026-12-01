"""Semantic search across ideas and stored artefacts."""

import uuid
from unittest.mock import MagicMock, patch

from app.extensions import db
from app.models import ArtefactEmbedding, Idea, IdeaStatus, SecondaryActionResult
from app.services.embedding_service import artefact_text


def _idea():
    idea = Idea(
        reference_code=f"IDEA-{uuid.uuid4().hex[:8].upper()}",
        prompt_title="Semantic idea",
        raw_content="A dashboard for small teams.",
        status=IdeaStatus.SPARK,
        embedding=[0.1] * 768,
    )
    db.session.add(idea)
    db.session.commit()
    return idea


def test_artefact_text_is_bounded():
    text = artefact_text(
        "DESIGN_DOC", {"architecture": "A" * 1500, "screens": ["one", "two"]}
    )
    assert len(text) <= 2000
    assert "one" in text


def test_artefact_text_includes_typed_design_specs():
    text = artefact_text(
        "DESIGN_DOC",
        {
            "architecture": "",
            "screens": "",
            "build_notes": "",
            "screen_specs": [{"name": "Dashboard", "purpose": "See all ideas"}],
        },
    )
    assert "Dashboard" in text


def test_index_artefact_stores_vector(app):
    from app.services.embedding_service import index_artefact

    app.config["ARTEFACT_EMBEDDING_ENABLED"] = True

    with app.app_context():
        idea = _idea()
        with patch("app.services.embedding_service.get_embedding_service") as factory:
            svc = MagicMock()
            factory.return_value = svc
            svc.generate_embedding_sync.return_value = [0.2] * 768
            assert index_artefact(idea, "DESIGN_DOC", 1, {"architecture": "Flask"})
        row = ArtefactEmbedding.query.filter_by(
            idea_id=idea.id, action_type="DESIGN_DOC"
        ).one()
        assert row.embedding == [0.2] * 768


def test_semantic_endpoint_returns_idea_and_artefact_hits(app, admin_client):
    with app.app_context():
        idea = _idea()
        db.session.add(
            ArtefactEmbedding(
                idea_id=idea.id,
                action_type="DESIGN_DOC",
                version=1,
                embedding=[0.3] * 768,
            )
        )
        db.session.commit()
        idea_id = str(idea.id)
        reference_code = idea.reference_code

    with (
        patch("app.services.embedding_service.get_embedding_service") as factory,
        patch("app.services.embedding_service.find_similar_artefacts") as artefacts,
    ):
        svc = MagicMock()
        factory.return_value = svc
        svc.generate_embedding_sync.return_value = [0.3] * 768
        idea_hit = MagicMock(
            id=uuid.UUID(idea_id),
            reference_code=reference_code,
            prompt_title="Semantic idea",
        )
        idea_hit.excerpt.return_value = "A dashboard for teams."
        svc.find_similar_to_embedding.return_value = [(idea_hit, 0.9)]
        artefact_hit = MagicMock(
            id=uuid.UUID(idea_id),
            reference_code=reference_code,
            prompt_title="Semantic idea",
        )
        artefact_hit.excerpt.return_value = "A dashboard for teams."
        artefacts.return_value = [
            (
                artefact_hit,
                MagicMock(
                    action_type="DESIGN_DOC",
                    version=1,
                    result_data={"architecture": "Flask"},
                ),
                0.88,
            )
        ]
        res = admin_client.post("/api/v1/search/semantic", json={"query": "dashboard"})

    assert res.status_code == 200, res.get_json()
    hits = res.get_json()["data"]["hits"]
    assert [h["kind"] for h in hits] == ["idea", "DESIGN_DOC"]
    assert hits[0]["score"] >= hits[1]["score"]


def test_semantic_endpoint_requires_query(admin_client):
    res = admin_client.post("/api/v1/search/semantic", json={"query": ""})
    assert res.status_code == 400


def test_artefact_backfill_is_idempotent(app):
    from app.tasks.ollama_tasks import backfill_artefact_embeddings

    app.config["ARTEFACT_EMBEDDING_ENABLED"] = True

    with app.app_context():
        idea = _idea()
        db.session.add(
            SecondaryActionResult(
                idea_id=idea.id,
                action_type="PRD_DOC",
                model_used="test",
                provider_used="ollama",
                result_data={"executive_summary": "A brief"},
                is_current=True,
                version=1,
            )
        )
        db.session.add(
            SecondaryActionResult(
                idea_id=idea.id,
                action_type="DESIGN_DOC",
                model_used="test",
                provider_used="ollama",
                result_data={"architecture": "A design"},
                is_current=True,
                version=1,
            )
        )
        db.session.add(
            ArtefactEmbedding(
                idea_id=idea.id,
                action_type="PRD_DOC",
                version=1,
                embedding=[0.1] * 768,
            )
        )
        db.session.commit()

    with patch("app.services.embedding_service.get_embedding_service") as factory:
        svc = MagicMock()
        factory.return_value = svc
        svc.generate_embedding_sync.return_value = [0.2] * 768
        with app.app_context():
            stats = backfill_artefact_embeddings.run(batch_size=10)
            assert stats == {"processed": 1, "succeeded": 1, "failed": 0}
            stats2 = backfill_artefact_embeddings.run(batch_size=10)
            assert stats2["processed"] == 0


def test_artefact_backfill_skips_empty_text(app):
    from app.tasks.ollama_tasks import backfill_artefact_embeddings

    app.config["ARTEFACT_EMBEDDING_ENABLED"] = True

    with app.app_context():
        idea = _idea()
        db.session.add(
            SecondaryActionResult(
                idea_id=idea.id,
                action_type="BUILD_CODE",
                model_used="test",
                provider_used="ollama",
                result_data={"written": True},
                is_current=True,
                version=1,
            )
        )
        db.session.commit()
    with app.app_context():
        stats = backfill_artefact_embeddings.run(batch_size=10)
    assert stats["succeeded"] == 0
    assert stats["failed"] == 1

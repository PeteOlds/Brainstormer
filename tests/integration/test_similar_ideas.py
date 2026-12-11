"""Similarity endpoints and the sync embedding path."""

import uuid
from unittest.mock import MagicMock, patch

from app.extensions import db
from app.models import Idea, IdeaStatus
from app.services.ollama_client import OllamaError


def _idea():
    idea = Idea(
        reference_code=f"IDEA-{uuid.uuid4().hex[:8].upper()}",
        prompt_title="Similarity idea",
        raw_content="A short idea about dashboards.",
        status=IdeaStatus.SPARK,
    )
    db.session.add(idea)
    db.session.commit()
    return idea


def test_embedding_sync_uses_embeddings_endpoint():
    from app.services.embedding_service import EmbeddingService

    svc = EmbeddingService(base_url="http://x")
    vector = [0.1] * 768
    with patch.object(
        svc.ollama_client, "embeddings_sync", return_value={"embedding": vector}
    ) as embeddings:
        assert svc.generate_embedding_sync("hello") == vector
    embeddings.assert_called_once_with(model="nomic-embed-text", prompt="hello")


def test_embedding_sync_retries_once():
    from app.services.embedding_service import EmbeddingService

    svc = EmbeddingService(base_url="http://x")
    with patch.object(
        svc.ollama_client,
        "embeddings_sync",
        side_effect=[
            OllamaError("400 does not support generate"),
            {"embedding": [0.2] * 768},
        ],
    ) as embeddings:
        assert len(svc.generate_embedding_sync("hello")) == 768
    assert embeddings.call_count == 2


def test_reembed_endpoint_stores_vector(app, admin_client):
    with app.app_context():
        idea_id = str(_idea().id)

    with patch("app.services.embedding_service.get_embedding_service") as factory:
        svc = MagicMock()
        factory.return_value = svc
        svc.generate_embedding_sync.return_value = [0.3] * 768
        res = admin_client.post(f"/api/v1/ideas/{idea_id}/embed")

    assert res.status_code == 200
    svc.store_embedding.assert_called_once()


def test_similar_to_text_endpoint(app, admin_client):
    with patch("app.services.embedding_service.get_embedding_service") as factory:
        svc = MagicMock()
        factory.return_value = svc
        svc.generate_embedding_sync.return_value = [0.4] * 768
        svc.find_similar_to_embedding.return_value = [
            (
                MagicMock(id=uuid.uuid4(), reference_code="IDEA-1", prompt_title="Old"),
                0.93,
            )
        ]
        res = admin_client.post(
            "/api/v1/ideas/similar", json={"text": "a brand new idea"}
        )

    assert res.status_code == 200
    assert res.get_json()["data"]["ideas"][0]["similarity_score"] == 0.93


def test_similar_to_text_requires_text(admin_client):
    res = admin_client.post("/api/v1/ideas/similar", json={"text": ""})
    assert res.status_code == 400


def test_similar_to_stored_idea_endpoint(app, admin_client):
    with app.app_context():
        idea = _idea()
        idea.embedding = [0.5] * 768
        db.session.add(idea)
        db.session.commit()
        idea_id = str(idea.id)

    with patch("app.services.embedding_service.get_embedding_service") as factory:
        svc = MagicMock()
        factory.return_value = svc
        svc.find_similar_ideas.return_value = [
            (
                MagicMock(
                    id=uuid.uuid4(),
                    reference_code="IDEA-2",
                    prompt_title="Other",
                ),
                0.88,
            )
        ]
        # the route calls to_dict() on each match; make it JSON-serialisable.
        # Mirror the real Idea.to_dict keys (BUG.101): id/prompt_title/summary.
        match_id = str(uuid.uuid4())
        svc.find_similar_ideas.return_value[0][0].to_dict.return_value = {
            "id": match_id,
            "reference_code": "IDEA-2",
            "prompt_title": "Other",
            "summary": "Another idea entirely.",
        }
        res = admin_client.post(f"/api/v1/ideas/{idea_id}/similar")
        assert res.status_code == 200
        assert res.get_json()["data"]["ideas"][0]["similarity_score"] == 0.88

        # GET must also return JSON (not the SPA index.html): browsers
        # still running a pre-fix bundle call this endpoint with GET.
        res = admin_client.get(f"/api/v1/ideas/{idea_id}/similar")

    assert res.status_code == 200
    assert res.is_json
    first = res.get_json()["data"]["ideas"][0]
    assert first["similarity_score"] == 0.88
    assert first["id"] == match_id
    assert first["prompt_title"] == "Other"
    assert first["summary"] == "Another idea entirely."
    assert svc.find_similar_ideas.call_count == 2

"""Generated idea documents are seeded, versioned and exportable."""

from app.extensions import db
from app.models import Idea, IdeaDocument, IdeaStatus, SecondaryActionResult
from app.services.idea_documents import DOC_KINDS, seed_documents
from tests.integration.test_build import grant, login, make_instance, make_user


def _idea(app, number, email):
    with app.app_context():
        inst = make_instance(number, "Docs")
        user = make_user(email)
        grant(user, inst, "INSTANCE_ADMIN")
        idea = Idea(
            reference_code=f"IDEA-D{number}",
            prompt_title="Docs demo",
            raw_content="A small internal tool.",
            status=IdeaStatus.SHIP,
            instance_id=inst.id,
        )
        db.session.add(idea)
        db.session.flush()
        db.session.add(
            SecondaryActionResult(
                idea_id=idea.id,
                action_type="DESIGN_DOC",
                model_used="test",
                provider_used="ollama",
                result_data={
                    "architecture": "Flask service",
                    "screens": ["Home", "Detail"],
                    "api_contracts": ["GET /api/ideas"],
                    "entity_specs": [{"name": "Idea"}],
                },
                is_current=True,
                version=1,
            )
        )
        db.session.commit()
        return str(inst.id), str(idea.id)


def test_seed_documents_updates_in_place(app):
    _idea(app, 221, "docs@t.test")
    with app.app_context():
        idea = Idea.query.filter_by(reference_code="IDEA-D221").one()
        assert seed_documents(idea, {"run_argv": ["python app.py"]}) == 6
        rows = IdeaDocument.query.filter_by(idea_id=idea.id).all()
        assert {row.kind for row in rows} == set(DOC_KINDS)
        assert all(row.version == 1 for row in rows)
        readme = next(r for r in rows if r.kind == "README")
        assert "Docs demo" in readme.content["markdown"]
        # Regeneration updates the same rows rather than creating v2.
        assert seed_documents(idea, {"run_argv": ["python app.py"]}) == 6
        assert IdeaDocument.query.filter_by(idea_id=idea.id).count() == 6


def test_document_endpoints_and_versioning(app, client):
    inst_id, idea_id = _idea(app, 222, "docs2@t.test")
    with app.app_context():
        idea = db.session.get(Idea, idea_id)
        seed_documents(idea)
        headers = login(client, "docs2@t.test", inst_id)

    res = client.get(f"/api/v1/ideas/{idea_id}/documents", headers=headers)
    assert res.status_code == 200
    assert len(res.get_json()["data"]["documents"]) == 6

    res = client.put(
        f"/api/v1/ideas/{idea_id}/documents/README",
        json={"content": {"markdown": "# Edited\nNew text."}},
        headers=headers,
    )
    assert res.status_code == 200
    assert res.get_json()["data"]["version"] == 2

    versions = client.get(
        f"/api/v1/ideas/{idea_id}/documents/README/versions", headers=headers
    )
    assert len(versions.get_json()["data"]["versions"]) == 2

    exported = client.get(
        f"/api/v1/ideas/{idea_id}/documents/README/export", headers=headers
    )
    assert "New text." in exported.get_json()["data"]["markdown"]

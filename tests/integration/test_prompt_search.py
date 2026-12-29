"""REQ.148: server-side keyword and state filtering on GET /api/v1/prompts."""


def _seed_prompts(app):
    from app.extensions import db
    from app.models import PromptConfig, User

    admin = User.query.filter_by(email="admin@test.com").first()
    rows = [
        PromptConfig(
            title="Potential Applications",
            prompt_body="Body {{topic}}",
            interval_minutes=60,
            model_name="llama3:8b",
            provider="ollama",
            is_active=True,
            created_by_id=admin.id,
        ),
        PromptConfig(
            title="Market Sizing",
            prompt_body="Body {{topic}}",
            interval_minutes=60,
            model_name="gpt-4o",
            provider="openai",
            is_active=True,
            created_by_id=admin.id,
        ),
        PromptConfig(
            title="Competitor Scan",
            prompt_body="Body {{topic}}",
            interval_minutes=60,
            model_name="claude-3",
            provider="anthropic",
            is_active=False,
            created_by_id=admin.id,
        ),
    ]
    for row in rows:
        db.session.add(row)
    db.session.commit()
    return [str(row.id) for row in rows]


def test_prompt_search_matches_title_provider_and_model(
    admin_client, app, admin_user, admin_prompt
):
    with app.app_context():
        ids = _seed_prompts(app)

    def titles(query):
        resp = admin_client.get(f"/api/v1/prompts?{query}")
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert data["total"] == len(data["prompts"])
        assert data["pages"] == (1 if data["total"] else 0)
        return {p["title"] for p in data["prompts"]}

    assert titles("q=potential") == {"Potential Applications"}
    assert titles("q=OPENAI") == {"Market Sizing"}
    assert titles("q=claude-3") == {"Competitor Scan"}
    assert titles("q=does-not-exist") == set()
    assert titles("q=o") == {
        "Fixture Prompt",
        "Potential Applications",
        "Market Sizing",
        "Competitor Scan",
    }


def test_prompt_search_composes_with_active_filter(
    admin_client, app, admin_user, admin_prompt
):
    with app.app_context():
        _seed_prompts(app)

    def titles(query):
        resp = admin_client.get(f"/api/v1/prompts?{query}")
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        return {p["title"] for p in data["prompts"]}

    assert titles("q=claude&is_active=true") == set()
    assert titles("q=claude&is_active=false") == {"Competitor Scan"}
    assert titles("q=llama&is_active=true") == {
        "Fixture Prompt",
        "Potential Applications",
    }

"""Structured content through the idea API (BUG.174)."""


def _create_idea(admin_client, **extra):
    res = admin_client.post(
        "/api/v1/ideas",
        json={
            "prompt_title": "Structured idea",
            "raw_content": "Body",
            **extra,
        },
    )
    assert res.status_code == 201, res.get_data(as_text=True)
    return res.get_json()["data"]["id"]


def _detail(admin_client, idea_id):
    res = admin_client.get(f"/api/v1/ideas/{idea_id}")
    assert res.status_code == 200
    return res.get_json()["data"]


def test_create_accepts_canonical_keys_and_legacy_aliases(admin_client):
    idea_id = _create_idea(
        admin_client,
        structured_content={
            "elevator_pitch": "  Pitch  ",
            "value_proposition": "  Value  ",
            "monetization": "  Fees  ",
        },
    )
    sc = _detail(admin_client, idea_id)["idea"]["structured_content"]
    assert sc["elevator_pitch"] == "Pitch"
    assert sc["core_value_proposition"] == "Value"
    assert sc["monetization_strategy"] == "Fees"
    assert "value_proposition" not in sc
    assert "monetization" not in sc


def test_create_enforces_shared_caps(admin_client):
    res = admin_client.post(
        "/api/v1/ideas",
        json={
            "prompt_title": "Too long",
            "raw_content": "Body",
            "structured_content": {"target_audience": "x" * 301},
        },
    )
    assert res.status_code == 400
    assert "300 characters" in res.get_json()["message"]


def test_patch_applies_guided_refine_snapshot(admin_client):
    idea_id = _create_idea(admin_client)
    snapshot = {
        "elevator_pitch": "Refined pitch",
        "target_audience": "Independent shops",
        "core_value_proposition": "Refined value",
        "monetization_strategy": "Monthly plan",
    }
    res = admin_client.patch(
        f"/api/v1/ideas/{idea_id}", json={"structured_content": snapshot}
    )
    assert res.status_code == 200, res.get_data(as_text=True)
    detail = _detail(admin_client, idea_id)
    assert detail["idea"]["structured_content"] == snapshot
    assert detail["idea"]["content"] == "Refined pitch"
    fields = {e["field"] for e in detail["edit_history"]}
    assert fields == {
        "structured_content.elevator_pitch",
        "structured_content.target_audience",
        "structured_content.core_value_proposition",
        "structured_content.monetization_strategy",
    }


def test_patch_legacy_aliases_map_to_canonical_and_replace_old_keys(admin_client):
    idea_id = _create_idea(
        admin_client,
        structured_content={
            "elevator_pitch": "Pitch",
            "value_proposition": "Old value",
            "monetization": "Old fees",
        },
    )
    res = admin_client.patch(
        f"/api/v1/ideas/{idea_id}",
        json={"structured_content": {"value_proposition": "New value"}},
    )
    assert res.status_code == 200, res.get_data(as_text=True)
    detail = _detail(admin_client, idea_id)
    sc = detail["idea"]["structured_content"]
    assert sc["core_value_proposition"] == "New value"
    assert "value_proposition" not in sc
    assert sc["monetization_strategy"] == "Old fees"
    edit = next(
        e
        for e in detail["edit_history"]
        if e["field"] == "structured_content.core_value_proposition"
    )
    assert edit["old_value"] == "Old value"
    assert edit["new_value"] == "New value"


def test_patch_enforces_shared_caps(admin_client):
    idea_id = _create_idea(admin_client)
    res = admin_client.patch(
        f"/api/v1/ideas/{idea_id}",
        json={"structured_content": {"monetization_strategy": "x" * 301}},
    )
    assert res.status_code == 400
    assert "300 characters" in res.get_json()["message"]

    res = admin_client.patch(
        f"/api/v1/ideas/{idea_id}",
        json={"structured_content": {"core_value_proposition": "x" * 501}},
    )
    assert res.status_code == 400
    assert "500 characters" in res.get_json()["message"]


def test_patch_rejects_unknown_and_conflicting_alias(admin_client):
    idea_id = _create_idea(admin_client)
    res = admin_client.patch(
        f"/api/v1/ideas/{idea_id}",
        json={"structured_content": {"nonsense": "x"}},
    )
    assert res.status_code == 400
    assert "Unknown structured field 'nonsense'" in res.get_json()["message"]

    res = admin_client.patch(
        f"/api/v1/ideas/{idea_id}",
        json={
            "structured_content": {
                "value_proposition": "One",
                "core_value_proposition": "Two",
            }
        },
    )
    assert res.status_code == 400
    assert "core_value_proposition" in res.get_json()["message"]

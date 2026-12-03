"""Profile updates and the structured user-story format."""

from app.extensions import db
from app.models import UserRole
from app.services.idea_documents import stories_markdown
from tests.integration.test_build import grant, login, make_instance, make_user


def test_profile_update_validation_and_payload(app, client):
    with app.app_context():
        inst = make_instance(281, "Profile")
        user = make_user("profile@t.test")
        user.role = UserRole.ADMIN
        grant(user, inst, "INSTANCE_ADMIN")
        other = make_user("taken@t.test")
        db.session.commit()
        other_id = other.id
        headers = login(client, "profile@t.test", inst.id)

    res = client.patch(
        "/api/v1/me/settings", json={"email": "not-an-email"}, headers=headers
    )
    assert res.status_code == 400
    res = client.patch(
        "/api/v1/me/settings", json={"email": "taken@t.test"}, headers=headers
    )
    assert res.status_code == 400
    res = client.patch(
        "/api/v1/me/settings",
        json={"name": "New Name", "email": "new@t.test"},
        headers=headers,
    )
    assert res.status_code == 200, res.get_json()
    assert res.get_json()["data"]["user"]["name"] == "New Name"
    with app.app_context():
        assert db.session.get(type(other), other_id).email == "taken@t.test"


def test_user_story_markdown_uses_numbered_format():
    data = {
        "stories": [
            {
                "id": "US-01",
                "number": "US1",
                "as_a": "customer",
                "i_want": "add a product",
                "so_that": "I can buy it later",
                "acceptance_criteria": [
                    "AC1: Given I am on a product page when I click Add then it is in the cart",
                    "Given I am signed in when I return then the cart remains",
                ],
            }
        ]
    }
    text = stories_markdown(data)
    assert "**US1:**" in text
    assert "**As a** customer" in text
    assert "**I want to** add a product" in text
    assert "- **AC1:** Given I am on a product page" in text
    assert "- **AC2:** Given I am signed in" in text


def test_legacy_story_ids_get_a_number():
    text = stories_markdown(
        {
            "stories": [
                {
                    "id": "US-03",
                    "as_a": "user",
                    "i_want": "log in",
                    "so_that": "see my dashboard",
                    "acceptance_criteria": [
                        "Given valid credentials when I log in then I succeed"
                    ],
                }
            ]
        }
    )
    assert "**US3:**" in text

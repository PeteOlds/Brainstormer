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
    # Sample shaped like the IDEA-11233 result in BUG.105.
    data = {
        "stories": [
            {
                "id": "US-01",
                "number": "US1",
                "title": "Vulnerability Scanning",
                "as_a": "Security Team Lead",
                "i_want": "To automatically scan my codebase for known vulnerabilities",
                "so_that": "I can prioritize remediation efforts and reduce security risks.",
                "acceptance_criteria": [
                    "AC1: Given a codebase is uploaded when scanning runs then vulnerabilities are listed",
                    "Given a critical CVE exists when scanning runs then it is rated critical",
                ],
            },
            {
                "id": "US-02",
                "number": "US2",
                "title": "Technical Health Report Generation",
                "as_a": "DevOps Engineer",
                "i_want": "To receive a detailed technical health report for my application",
                "so_that": "I can understand the overall quality and potential issues within the codebase.",
                "acceptance_criteria": [
                    "Given a scan completes when I open the report then quality scores are shown"
                ],
            },
        ]
    }
    text = stories_markdown(data)
    assert text.startswith("# User stories")
    assert "US-01: Vulnerability Scanning" in text
    assert (
        "As a Security Team Lead, I want to automatically scan my codebase "
        "for known vulnerabilities, so that I can prioritize remediation "
        "efforts and reduce security risks." in text
    )
    assert "Acceptance Criteria:" in text
    assert (
        "- AC-01: Given a codebase is uploaded when scanning runs then "
        "vulnerabilities are listed" in text
    )
    assert "- AC-02: Given a critical CVE exists" in text
    # Stories are separated by a blank line.
    assert "US-02: Technical Health Report Generation" in text
    assert "\n\nUS-02:" in text
    # No raw field dumps.
    assert "Id:" not in text
    assert "Number:" not in text
    assert "Title:" not in text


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
    assert "US-03" in text
    assert "- AC-01: Given valid credentials when I log in then I succeed" in text

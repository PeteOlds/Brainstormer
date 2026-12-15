"""Enum parity guard (BUG.109).

REQ.103-107 added ActionType members with no migration, so Postgres
rejected every result for those actions while SQLite tests stayed
green. This test fails CI if a Python enum member has no migration
record (initial Enum(...) declaration or an ADD VALUE), so the class
of bug cannot recur silently.
"""

import re
from pathlib import Path

from app.models.idea import IdeaStatus
from app.models.secondary_action import ActionType

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations" / "versions"


def _migration_values(enum_name: str) -> set[str]:
    """Every quoted ALL-CAPS token appearing anywhere in migrations/.

    This repo's enum history includes out-of-band psql ADD VALUEs
    recorded only in migration docstrings (BUILD_CODE) and module-level
    value tuples (V2_VALUES, VALUES), so a whole-file scan is the
    pragmatic record of "this value was accounted for in migration
    history". A brand-new member must appear in migrations/ to pass.
    """
    values: set[str] = set()
    for path in MIGRATIONS.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        values.update(re.findall(r"\b([A-Z][A-Z_]{2,})\b", text))
    return values


def test_actiontype_members_all_have_migrations():
    known = _migration_values("actiontype")
    missing = [m.value for m in ActionType if m.value not in known]
    assert not missing, (
        f"ActionType members without any migration record: {missing}. "
        "Add an ADD VALUE migration (see bug109enum01) — SQLite tests "
        "cannot catch this, Postgres rejects the INSERT."
    )


def test_registry_actions_all_have_enum_members():
    """BUG.117: every registry action key must be an ActionType member —
    BUILD_REVIEW was registered and auto-queued but had no enum member,
    so its results could never store on Postgres."""
    from app.services.secondary_actions import list_actions

    registry_keys = {a["key"] for a in list_actions()}
    members = {m.value for m in ActionType}
    missing = sorted(registry_keys - members)
    assert not missing, f"Registry actions without ActionType members: {missing}"


def test_ideastatus_members_all_have_migrations():
    known = _migration_values("ideastatus")
    missing = [m.value for m in IdeaStatus if m.value not in known]
    assert not missing, f"IdeaStatus members without migration record: {missing}"

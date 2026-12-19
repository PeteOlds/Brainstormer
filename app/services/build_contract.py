"""Contract-first build enforcement (REQ.142).

The current Design document's typed endpoint_specs are authoritative. A
BUILD_CODE manifest must define every contracted route before it can be
stored as a preview; otherwise the existing lint loop rejects it with the
exact violation. Test checks derived from the contract are never dropped by
the missing-route filter.
"""

from __future__ import annotations

from typing import Any

from app.services.build_tests import _normalise_path, _routes


def contract_endpoints(result_data: dict | None) -> list[dict[str, str]]:
    """Required (method, path) pairs from typed Design endpoint specs."""
    if not isinstance(result_data, dict):
        return []
    found: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(method: str, path: str) -> None:
        method = str(method or "").strip().upper()
        path = str(path or "").strip()
        if not method or not path.startswith("/"):
            return
        key = (method, _normalise_path(path))
        if key in seen:
            return
        seen.add(key)
        found.append({"method": method, "path": path})

    # REQ.142: only typed endpoint_specs are enforceable. Legacy prose is
    # still rendered into the prompt by design_contract.py, but parsing a
    # sentence as a hard requirement produced false rejections.
    for item in result_data.get("endpoint_specs") or []:
        if isinstance(item, dict):
            add(str(item.get("method") or ""), str(item.get("path") or ""))
    return found


def contract_violations(files: list, endpoints: list[dict[str, str]]) -> list[str]:
    """Missing contracted routes, named exactly for the repair prompt."""
    routes = {(m, _normalise_path(p)) for m, p in _routes(files or [])}
    return [
        f"{e['method']} {e['path']}"
        for e in endpoints
        if (e["method"], _normalise_path(e["path"])) not in routes
    ]


# The Test tab caps at 12 rows; leave room for the UI check and inferred
# checks so a large contract cannot silently hide everything else.
MAX_CONTRACT_CHECKS = 8


def contract_test_specs(endpoints: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Checks derived from the design contract, marked so they survive filtering."""
    specs = []
    for e in endpoints[:MAX_CONTRACT_CHECKS]:
        method, path = e["method"], e["path"]
        name = (
            f"{method} {path} returns a valid response"
            if method != "GET"
            else f"{method} {path} responds"
        )
        specs.append(
            {
                "name": name,
                "description": (
                    f"Design contract requires {method} {path}. Expect a "
                    "documented success response."
                ),
                "test_type": "integration",
                "contract": True,
            }
        )
    return specs


def current_contract(idea: Any) -> list[dict[str, str]]:
    """Endpoints from the idea's current DESIGN_DOC, if any."""
    from app.models import SecondaryActionResult

    row = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="DESIGN_DOC", is_current=True
    ).first()
    return contract_endpoints(row.result_data if row is not None else None)

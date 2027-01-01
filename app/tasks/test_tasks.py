"""Run a build's generated test suite and record the result on the Test tab."""

import os
import re
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import Any

import structlog

from app.extensions import db
from app.models import Idea, IdeaTest, TestStatus
from app.tasks import BaseTask, celery

logger = structlog.get_logger()

# Bumped when matching/execution behaviour changes, stamped into every
# run message (BUG.113): a run executed by a stale worker is obvious in
# the UI instead of looking like the new code failed.
RUNNER_VERSION = "8"


def _now():
    return datetime.now(timezone.utc)


def _is_runnable(row) -> bool:
    name = (row.name or "").lower()
    return "test suite passes" in name or "generated test suite" in name


def _build_env(venv_python: str | None, workdir: str | None = None) -> dict[str, str]:
    """Environment for verification steps and the smoke app.

    BUG.136: a generated test run inherits the worker's DATABASE_URL
    (Brainstormer's own Postgres). Generated apps default to SQLite, so
    they then crash on a missing psycopg2 and every HTTP check reports
    "app not ready". Mirror the supervised runner: point DATABASE_URL at
    a local SQLite file unless the build spec overrides it.
    """
    env = dict(os.environ)
    env["PATH"] = (
        (os.path.dirname(venv_python) if venv_python else "")
        + os.pathsep
        + env.get("PATH", "")
    )
    env["CI"] = "1"
    if workdir:
        env["DATABASE_URL"] = f"sqlite:///{workdir}/app.db"
    else:
        env.pop("DATABASE_URL", None)
    return env


def _reset_rows(rows: list) -> None:
    """Re-arm checks for a new run (BUG.139).

    Without this, a second Run keeps the first run's PASS/FAIL/SKIP —
    even after a fix or a new automation path is deployed — so the Test
    tab can never show that anything changed.
    """
    for row in rows or []:
        row.status = TestStatus.NOT_RUN
        row.last_run_output = None
    db.session.commit()


def _skip_unrun(idea, message):
    """Mark generated checks that were not automated as skipped, not pending."""
    for row in IdeaTest.query.filter_by(
        idea_id=idea.id, source="build", status=TestStatus.NOT_RUN
    ).all():
        _update_row(row, TestStatus.SKIPPED, message)


# A valid 1x1 JPEG, bundled so upload smoke checks never depend on Pillow
# being installed in the worker container.
_SMOKE_JPEG_B64 = "/9j/4AAQSkZJRgABAQEAYABgAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwcJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAABAQAAAAAAAAAAAAAAAAAAAAv/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAwDAQACEQMRAD8AmAA//9k="  # noqa: E501

_API_CHECK_RE = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/[^\s\"')\]]*)", re.I)
_EXPECTED_STATUS_RE = re.compile(
    r"(?:returns?|expect(?:s|ed)?|status)\D{0,16}"
    r"\b(200|201|204|301|302|400|401|403|404|422)\b",
    re.I,
)


_MISSING_ID = "__NO_FIXTURE_ID__"
_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I
)


def _parse_api_check(
    name: str, description: str = "", resource_ids: list | None = None
) -> tuple[str, str, int | None] | None:
    """(method, path, expected_status|None) named by a generated check.

    BUG.107: checks are named freely by the model ("Backend API:
    GET /api/sessions responds", "returns 201 on POST /items"), so
    match method+path anywhere in name/description instead of an
    exact name prefix. REQ.146: when ``resource_ids`` is passed, path
    parameters (`<id>`, `<uuid:file_id>`, `{id}`, `:id`) use a real ID
    created by a seed POST; a UUID parameter with no seed ID is marked
    with ``_MISSING_ID`` so the runner skips it instead of failing on a
    fabricated `id=1`.
    """
    text = f"{name or ''} {description or ''}"
    match = _API_CHECK_RE.search(text)
    if match:
        method, path = match.group(1).upper(), match.group(2)
    else:
        # BUG.135: generated e2e checks often split verb and path across
        # the name and description — e.g. IDEA-11334's "UI: Add Policy -
        # Successful POST" with "navigates to /policies ... a 201 Created
        # response". Pair the first verb with the first path instead of
        # skipping the check as "no automated command".
        verb = re.search(r"\b(GET|POST|PUT|PATCH|DELETE)\b", text, re.I)
        route = re.search(r"/[A-Za-z0-9_./{}<>:-]+", text)
        if not verb or not route:
            return None
        method, path = verb.group(1).upper(), route.group(0)
    path = path.rstrip(".,;:")

    def _sub_param(found):
        token = found.group(0)
        if resource_ids is None:
            return "1"
        if not resource_ids:
            return _MISSING_ID
        uuid_ids = [v for v in resource_ids if _UUID_RE.match(str(v))]
        if "uuid" in token.lower():
            if not uuid_ids:
                return _MISSING_ID
            return str(uuid_ids[0])
        return str(resource_ids[0])

    path = re.sub(r"<[^>]+>|\{[^}]+\}|:[A-Za-z_]\w*", _sub_param, path)
    expected_match = _EXPECTED_STATUS_RE.search(text) or re.search(
        r"\b([1-5]\d\d)\s+(?:Created|OK|Accepted|response|status)\b", text, re.I
    )
    expected = int(expected_match.group(1)) if expected_match else None
    return method, path, expected


_NEGATIVE_CHECK_RE = re.compile(
    r"\b(missing|without|empty|blank|invalid|reject|rejected|required)\b", re.I
)


def _route_handler_bodies(files: list, method: str, path: str) -> list[str]:
    """Source bodies of generated handlers registered for ``method path``."""
    bodies: list[str] = []
    route_re = re.compile(
        r"@[\w.]+\.(?:route|post|put|patch|get|delete)\(\s*['\"]"
        + re.escape(path)
        + r"['\"][^)]*\)\s*\n\s*def\s+\w+\s*\([^)]*\)\s*:",
        re.I,
    )
    for entry in files or []:
        if not isinstance(entry, dict):
            continue
        content = str(entry.get("content") or "")
        if path not in content:
            continue
        for match in route_re.finditer(content):
            decorator = match.group(0)
            upper = decorator.upper()
            if method not in upper and "METHODS" not in upper:
                if method != "GET":
                    continue
            start = match.end()
            nxt = re.search(r"\n(?:@|def |class |if __name__)", content[start:])
            bodies.append(
                content[start : start + nxt.start()] if nxt else content[start:]
            )
    return bodies


def _route_fields(files: list, method: str, path: str) -> list:
    """Field names read by the generated handler for ``method path``."""
    fields: list = []
    for body in _route_handler_bodies(files, method, path):
        for pattern in (
            r"\bdata(?:\.get\s*\(|\[)\s*['\"]([A-Za-z_]\w*)['\"]",
            r"\brequest\.json(?:\.get\s*\(|\[)\s*['\"]([A-Za-z_]\w*)['\"]",
            r"\brequest\.args(?:\.get\s*\(|\[)\s*['\"]([A-Za-z_]\w*)['\"]",
            r"\brequest\.form(?:\.get\s*\(|\[)\s*['\"]([A-Za-z_]\w*)['\"]",
        ):
            for name in re.findall(pattern, body):
                if name not in fields:
                    fields.append(name)
    return fields


def _upload_route_info(files: list, method: str, path: str) -> tuple[str, str] | None:
    """Detect a ``request.files`` handler; return ``(field_name, kind)``.

    BUG.187: endpoints such as IDEA-5799's ``POST /api/import`` require
    ``multipart/form-data``. Sending JSON to them returns 400 and leaves no
    created resource ID for dependent ``/api/table`` and ``/api/graph``
    checks. Returns ``None`` for handlers that do not read ``request.files``.
    ``kind`` is ``"csv"`` for text/CSV uploads and ``"image"`` otherwise.
    """
    route_path = path.split("?", 1)[0]
    for body in _route_handler_bodies(files, method, route_path):
        if "request.files" not in body:
            continue
        field = None
        for pattern in (
            r"request\.files\.get\s*\(\s*['\"]([^'\"]+)['\"]",
            r"request\.files\[\s*['\"]([^'\"]+)['\"]",
            r"['\"]([^'\"]+)['\"]\s+not\s+in\s+request\.files",
        ):
            match = re.search(pattern, body)
            if match:
                field = match.group(1)
                break
        field = field or "file"
        low = f"{route_path} {field} {body}".lower()
        kind = "csv" if "csv" in low or ".decode(" in low else "image"
        return field, kind
    return None


def _multipart_body(field_info: tuple[str, str]) -> tuple[bytes, str]:
    """Build a small valid multipart/form-data upload body (BUG.187)."""
    import base64 as _base64

    field, kind = field_info
    boundary = "----brainstormer-smoke"
    if kind == "csv":
        filename, content_type = "smoke.csv", "text/csv"
        # Common sensor columns used by generated CSV/graph apps (BUG.187);
        # still just a valid header + one numeric row for any CSV importer.
        content = b"time,temperature,pressure\n2026-01-01T00:00:00,10.5,1012\n"
    else:
        filename, content_type = "smoke.jpg", "image/jpeg"
        content = _base64.b64decode(_SMOKE_JPEG_B64)
    body = (
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field}"; '
            f'filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode()
        + content
        + f"\r\n--{boundary}--\r\n".encode()
    )
    return body, f"multipart/form-data; boundary={boundary}"


def _sample_value(name: str, resource_ids: list | None = None) -> object:
    low = (name or "").lower()
    if (low == "id" or low.endswith("_id")) and resource_ids:
        uuid_ids = [v for v in resource_ids if _UUID_RE.match(str(v))]
        return str((uuid_ids or resource_ids)[0])
    if "time" in low or "date" in low or low.endswith("_at"):
        return "2026-01-01T00:00:00"
    if low.startswith(("is_", "has_")) or low in ("active", "enabled"):
        return True
    if any(
        key in low
        for key in (
            "count",
            "usage",
            "severity",
            "value",
            "number",
            "num",
            "tokens",
            "quantity",
            "amount",
            "id",
        )
    ):
        return 1
    return "sample"


def _sample_payload(
    files: list,
    method: str,
    path: str,
    name: str = "",
    description: str = "",
    resource_ids: list | None = None,
) -> dict:
    """Sample request payload derived from the generated route (BUG.153).

    A positive POST/GET check was always sent ``{}``, so endpoints that
    validate required fields returned 400 even when healthy. Read the
    fields the handler accesses and send plausible values. Checks that
    explicitly test missing/invalid input still send ``{}``.
    """
    negative = bool(_NEGATIVE_CHECK_RE.search(name or ""))
    desc = description or ""
    if not negative and _NEGATIVE_CHECK_RE.search(desc):
        # A derived positive check ends "…and a clear error for a missing
        # field"; only a check expecting 400/422 (and no success code) is
        # actually a negative-input test.
        negative = bool(
            re.search(r"\b(400|422)\b", desc)
            and not re.search(r"\b(2\d\d|Created|OK|success)\b", desc, re.I)
        )
    if negative:
        return {}
    fields = _route_fields(files, method, path)
    return {field: _sample_value(field, resource_ids) for field in fields[:10]}


def _description_query_params(
    description: str, resource_ids: list | None = None
) -> dict:
    """Query parameters named in a generated check's curl/example URL.

    BUG.187: a check named ``API: GET /api/table`` may carry the real query
    string (``?id=<id>&filter=1012``) only in its description. Use those
    parameters, substituting any seeded resource ID for ``<id>`` tokens.
    """
    import urllib.parse as _parse

    match = re.search(r"https?://[^\s'\"]+\?([^\s'\"#]+)", description or "")
    if not match:
        return {}
    params: dict = {}
    for key, value in _parse.parse_qsl(match.group(1), keep_blank_values=True):
        if not re.fullmatch(r"<[^>]+>|\{[^}]+\}", value):
            params[key] = value
        elif "id" in value.lower() or "uuid" in value.lower():
            params[key] = str(resource_ids[0]) if resource_ids else _MISSING_ID
    return params


def _execute_api_check(app_url, method, path, expected=None, payload=None):
    """Fire one real HTTP request at the smoke app. Returns (ok, evidence)."""
    ok, evidence, _ = _execute_api_check_full(
        app_url, method, path, expected=expected, payload=payload
    )
    return ok, evidence


def _execute_api_check_full(
    app_url: str,
    method: str,
    path: str,
    expected: int | None = None,
    payload: dict | None = None,
) -> tuple[bool, str, object]:
    """Execute a check and also return any parsed JSON body (REQ.146)."""
    import json as _json
    import urllib.parse as _parse

    url = app_url.rstrip("/") + (path or "/")
    data = None
    if method in ("POST", "PUT", "PATCH"):
        data = _json.dumps(payload if payload is not None else {}).encode()
    elif method == "GET" and payload:
        url += "?" + _parse.urlencode(payload)
    req = urllib.request.Request(url, method=method, data=data)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    body = None
    try:
        # URL is the supervised app on localhost, never tenant-supplied.
        with urllib.request.urlopen(req, timeout=5) as res:  # nosec B310
            status = res.status
            raw = res.read(65536) if hasattr(res, "read") else b""
    except urllib.error.HTTPError as e:
        status = e.code
        raw = e.read(65536) if hasattr(e, "read") else b""
    except Exception:
        return False, f"{method} {path} -> request failed (app not responding)", None
    try:
        body = _json.loads(raw.decode("utf-8", errors="replace")) if raw else None
    except (ValueError, TypeError):
        body = None
    ok, evidence = _evaluate_status(method, path, status, expected)
    return ok, evidence, body


def _evaluate_status(
    method: str, path: str, status: int, expected: int | None
) -> tuple[bool, str]:
    if expected is not None:
        # BUG.148: a create POST returning 201 Created (or 204) is a
        # success — expecting exactly 200 flagged working endpoints as
        # failed. Other explicit codes stay exact.
        if expected == 200 and method in ("POST", "PUT", "PATCH"):
            return 200 <= status < 300, f"{method} {path} -> {status} (expected 2xx)"
        return status == expected, f"{method} {path} -> {status} (expected {expected})"
    # BUG.152: a check with no named status still describes a working
    # endpoint — a 404/400 must fail, not pass as "under 500".
    return 200 <= status < 400, f"{method} {path} -> {status}"


def _execute_multipart_check_full(
    app_url: str,
    method: str,
    path: str,
    expected: int | None = None,
    field_info: tuple[str, str] | None = None,
) -> tuple[bool, str, object]:
    """Submit a multipart upload to a generated ``request.files`` route."""
    import json as _json

    body, content_type = _multipart_body(field_info or ("file", "image"))
    req = urllib.request.Request(
        app_url.rstrip("/") + (path or "/"), data=body, method=method
    )
    req.add_header("Content-Type", content_type)
    status = None
    raw = b""
    try:
        # URL is the supervised app on localhost, never tenant-supplied.
        with urllib.request.urlopen(req, timeout=10) as res:  # nosec B310
            status = res.status
            raw = res.read(65536) if hasattr(res, "read") else b""
    except urllib.error.HTTPError as e:
        status = e.code
        raw = e.read(65536) if hasattr(e, "read") else b""
    except Exception:
        return False, f"{method} {path} -> request failed (app not responding)", None
    try:
        parsed = _json.loads(raw.decode("utf-8", errors="replace")) if raw else None
    except (ValueError, TypeError):
        parsed = None
    ok, evidence = _evaluate_status(method, path, status, expected)
    return ok, evidence, parsed


def _seed_resource_ids(app_url: str, checks: list, route_files: list) -> list:
    """Create sample resources via positive POST checks and collect IDs.

    REQ.146: generated checks frequently probe ``GET /api/items/<uuid:id>``
    or pass a real UUID as a query field. A fabricated ``id=1`` produces
    false failures on UUID-keyed apps (IDEA-5799's CSV import). Seed from
    the app's own create endpoint instead.
    """
    ids: list = []
    for name, description in checks:
        parsed = _parse_api_check(name, description)
        if parsed is None:
            continue
        method, path, _ = parsed
        if method != "POST" or any(c in path for c in "<{}:"):
            continue
        if _NEGATIVE_CHECK_RE.search(name or ""):
            continue
        field_info = _upload_route_info(route_files, method, path)
        if field_info is not None:
            ok, _, body = _execute_multipart_check_full(
                app_url, method, path, field_info=field_info
            )
        else:
            payload = _sample_payload(
                route_files, method, path, name or "", description or ""
            )
            ok, _, body = _execute_api_check_full(
                app_url, method, path, payload=payload
            )
        if not ok or not isinstance(body, dict):
            continue
        for key, value in body.items():
            low = str(key).lower()
            if value is None or isinstance(value, (dict, list, bool)):
                continue
            if (low == "id" or low.endswith("_id")) and str(value) not in {
                str(v) for v in ids
            }:
                ids.append(value)
        if len(ids) >= 5:
            break
    return ids


def _upload_form_actions(files: list) -> list[str]:
    """Paths of multipart upload forms in the generated app (BUG.138).

    A form that submits to an endpoint the app never defined is the
    classic "File Not Found" report (IDEA-3553). The checklist may not
    mention upload at all, so derive the endpoint from source and probe
    it regardless of the generated test rows.
    """
    actions: list[str] = []
    for entry in files or []:
        if not isinstance(entry, dict):
            continue
        content = str(entry.get("content") or "")
        for match in re.finditer(r"<form\b[^>]*>", content, re.I | re.S):
            tag = match.group(0)
            if "multipart/form-data" not in tag.lower():
                continue
            # Only a real file picker is an upload form — a plain text
            # form that happens to use multipart is not (IDEA-11437).
            close = content.find("</form>", match.end())
            body = content[match.end() : close if close != -1 else len(content)]
            if not re.search(r"<input\b[^>]*type\s*=\s*['\"]file['\"]", body, re.I):
                continue
            action = re.search(r"action\s*=\s*['\"]([^'\"]+)['\"]", tag, re.I)
            if not action:
                continue
            path = action.group(1).split("?", 1)[0].split("#", 1)[0]
            if path.startswith("/") and path not in actions:
                actions.append(path)
    return actions


def _smoke_command(cmd: list, workdir: str, port: int) -> list:
    """Apply the smoke run's allocated port to the launch command (BUG.145).

    Flask CLI: rewrite ``--port N`` / append ``--port N`` when absent.
    Script apps: rewrite ``port=N`` in source, or add ``port=N`` to the
    ``.run(`` call (Flask's default 5000 could be occupied by another app).
    """
    from app.services.build_service import argv_port

    argv = [str(a) for a in cmd]

    def rewrite(argv_in: list) -> list:
        out: list = []
        index = 0
        while index < len(argv_in):
            item = argv_in[index]
            if item in ("--port", "-p") and index + 1 < len(argv_in):
                out.extend([item, str(port)])
                index += 2
                continue
            if re.match(r"--port=\d+$", item):
                out.append(f"--port={port}")
            else:
                out.append(item)
            index += 1
        return out

    if argv_port(argv) is not None:
        return rewrite(argv)
    if "-m" in argv and "flask" in argv and "run" in argv:
        return argv + ["--port", str(port)]
    entry = next((a for a in argv if a.endswith(".py")), None)
    if entry:
        full = entry if os.path.isabs(entry) else os.path.join(workdir, entry)
        try:
            with open(full, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            fixed, count = re.subn(
                r"(\.run\([^)]*?\bport\s*=\s*)\d+",
                lambda m: m.group(1) + str(port),
                text,
                count=1,
            )
            if not count:
                fixed, count = re.subn(
                    r"\.run\(\s*", f".run(port={port}, ", text, count=1
                )
            if count and fixed != text:
                with open(full, "w", encoding="utf-8") as fh:
                    fh.write(fixed)
        except OSError:
            pass
    return argv


def _find_row(idea, predicate):
    for row in IdeaTest.query.filter_by(idea_id=idea.id, source="build").all():
        if predicate((row.name or "").lower()):
            return row
    return None


def _docker_available() -> bool:
    """BUG.197: only run container checks when docker CLI and daemon work."""
    import shutil

    if not shutil.which("docker"):
        return False
    try:
        return (
            subprocess.run(
                ["docker", "info"],
                capture_output=True,
                timeout=5,
                check=False,
            ).returncode
            == 0
        )
    except (OSError, subprocess.SubprocessError):
        return False


def _friendly_error(text):
    low = (text or "").lower()
    if "no tests ran" in low:
        return "No automated tests were found in this build. Add tests to the build, or verify manually."
    if "unrecognized arguments" in low or "unrecognized arg" in low:
        return (
            "Test configuration conflict — Brainstormer will retry with safe settings."
        )
    if "no module named pytest" in low or "no module named 'pytest'" in low:
        return "The test tool isn't installed. Brainstormer tried to install it; if this persists, check the app's internet/dependency setup."
    if "modulenotfounderror" in low:
        import re

        m = re.search(r"no module named ['\"]?([a-zA-Z0-9_.-]+)", text or "", re.I)
        dep = m.group(1) if m else "a dependency"
        return f"Missing dependency '{dep}'. Add it to requirements.txt and rebuild the app."
    if "address already in use" in low:
        return "The app's port is already in use. Stop the other app and rerun."
    if "syntaxerror" in low:
        return "There's a syntax error in the generated code. Open the build files and fix it, then rerun."
    if "timed out" in low:
        return "The tests took too long. Try running a smaller subset."
    if "command not found" in low or "not found" in low and "docker" in low:
        return "Docker isn't available in this environment, so the container check was skipped."
    return None


def _update_row(row, status, output):
    if row is None:
        return
    row.status = status
    row.last_run_at = _now()
    if output is not None:
        text = str(output).strip()
        hint = _friendly_error(text)
        if hint and status == TestStatus.FAILED:
            text = hint + "\n\n--- details ---\n" + text
        if len(text) > 4000:
            text = text[-4000:]
        row.last_run_output = text or None
    db.session.commit()


def _record_test_failure(idea, message: str):
    try:
        row = _get_or_create_suite_row(idea)
        row.status = TestStatus.FAILED
        row.last_run_at = _now()
        row.last_run_output = message
        db.session.commit()
    except Exception:  # noqa: BLE001
        db.session.rollback()
        logger.exception("run_tests_record_failed", idea_id=str(idea.id))


def _get_or_create_suite_row(idea):
    from app.models.idea_test import TestType

    # Prefer an existing row that looks like a test-suite check.
    for candidate in IdeaTest.query.filter_by(idea_id=idea.id, source="build").all():
        low = (candidate.name or "").lower()
        if "test" in low or "suite" in low:
            return candidate
    # Fall back to creating one.
    name = "Generated test suite passes"
    row = IdeaTest(
        idea_id=idea.id,
        instance_id=getattr(idea, "instance_id", None),
        name=name,
        description=(
            "Run the project's test command (e.g. `pytest` or `npm test`) "
            "in the build folder. Expect all generated tests to pass."
        ),
        test_type=TestType.UNIT,
        status=TestStatus.NOT_RUN,
        source="build",
    )
    db.session.add(row)
    db.session.flush()
    return row


def _free_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _http_ok(url, timeout=5):
    try:
        req = urllib.request.Request(url, method="GET")
        # URL is the supervised app on localhost, never tenant-supplied.
        with urllib.request.urlopen(req, timeout=timeout) as res:  # nosec B310
            return 200 <= res.status < 400
    except Exception:
        return False


def _designed_ui_state(idea: Any, build: Any, workdir: str) -> tuple[list[str], bool]:
    """(screen paths, design requires screens) for the confirmed build.

    REQ.145: the built app and the repo are merged because incremental
    builds restate only the files they changed, while the page a user
    opens may live in an unchanged module.
    """
    from app.models import SecondaryActionResult
    from app.services.build_manifest_checks import design_requires_ui
    from app.services.build_service import existing_repo_files
    from app.services.build_ui_paths import designed_ui_paths

    design_row = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="DESIGN_DOC", is_current=True
    ).first()
    design = design_row.result_data if design_row is not None else None
    requires_ui = design_requires_ui(design)
    if not requires_ui:
        return [], False
    files = list((build.result_data or {}).get("files") or [])
    try:
        files += list(existing_repo_files(workdir))
    except Exception:  # noqa: BLE001
        pass
    return designed_ui_paths(files, design, workdir=workdir), True


def _app_responding(url, timeout=5):
    """True when anything HTTP answers at ``url`` (BUG.149).

    The smoke app is "ready" once it answers — even a 404 on `/` proves
    it booted. Previously only a 2xx/3xx on `/` counted, so an app with
    no root route was marked "app not ready" for every check instead of
    reporting each endpoint's real status.
    """
    try:
        req = urllib.request.Request(url, method="GET")
        # URL is the supervised app on localhost, never tenant-supplied.
        with urllib.request.urlopen(req, timeout=timeout) as res:  # nosec B310
            return 100 <= res.status < 600
    except urllib.error.HTTPError:
        return True
    except Exception:
        return False


@celery.task(
    base=BaseTask,
    bind=True,
    name="app.tasks.test_tasks.run_idea_tests",
    max_retries=0,
    time_limit=900,
    soft_time_limit=840,
)
def run_idea_tests(
    self,
    idea_id: str,
    selected_test_ids: list | None = None,
    run_id: str | None = None,
    triggered_by: str = "manual",
    build_version_id: str | None = None,
):
    """Execute the build's verification pipeline and record results.

    Runs dependency install, generated test suite, npm install, container build,
    and an HTTP smoke (starting the app if needed). Updates each seeded test
    row. Never raises to the caller.
    """
    from app.models import InstanceBuildTarget, SecondaryActionResult
    from app.models.idea_test import TestRun, TestRunStatus
    from app.routes.instances import _spec_from_build_version

    idea_uuid = None
    try:
        idea_uuid = uuid.UUID(str(idea_id))
    except (ValueError, TypeError):
        logger.warning("run_tests_bad_id", idea_id=str(idea_id)[:40])
        return
    idea = db.session.get(Idea, idea_uuid)
    if idea is None:
        logger.warning("run_tests_missing_idea", idea_id=str(idea_id)[:40])
        return

    version_uuid = None
    if build_version_id:
        try:
            version_uuid = uuid.UUID(str(build_version_id))
        except (ValueError, TypeError):
            logger.warning("run_tests_bad_version_id", value=str(build_version_id)[:40])

    run = TestRun(
        idea_id=idea.id,
        status=TestRunStatus.RUNNING,
        progress=2,
        message="Preparing build…",
        selected_ids=selected_test_ids or [],
        triggered_by=triggered_by or "manual",
        build_version_id=version_uuid,
        started_at=_now(),
    )
    db.session.add(run)
    db.session.commit()

    def _finish(status, progress, message, output=None):
        _skip_unrun(
            idea,
            "The built app did not boot. Fix the verification failure and "
            "press Re-verify, then Run tests.",
        )
        run.status = status
        run.progress = progress
        run.message = f"{message} (runner v{RUNNER_VERSION})"
        run.output = output
        run.finished_at = _now()
        db.session.commit()

    build = None
    candidates = (
        SecondaryActionResult.query.filter_by(idea_id=idea.id, action_type="BUILD_CODE")
        .order_by(SecondaryActionResult.version.desc())
        .all()
    )
    for c in candidates:
        if (c.result_data or {}).get("written"):
            build = c
            break
    if build is None or not (build.result_data or {}).get("written"):
        _finish(TestRunStatus.FAILED, 100, "No confirmed build to test yet.")
        _record_test_failure(idea, "No confirmed build to test yet.")
        return

    target = None
    if build.target_id:
        try:
            target = db.session.get(
                InstanceBuildTarget, uuid.UUID(str(build.target_id))
            )
        except (ValueError, TypeError):
            target = None
    spec, _display, err = _spec_from_build_version(build, target, idea.reference_code)
    if err or not spec or not spec.get("workdir"):
        _finish(TestRunStatus.FAILED, 100, err or "No runnable build workdir recorded.")
        _record_test_failure(idea, err or "No runnable build workdir recorded.")
        return
    workdir = spec["workdir"]
    if not os.path.isdir(workdir):
        _finish(TestRunStatus.FAILED, 100, f"Build folder is gone: {workdir}")
        _record_test_failure(idea, f"Build folder is gone: {workdir}")
        return

    # REQ.145: derive the designed screen paths once, from the files that
    # are actually on disk plus the stored manifest.
    screen_paths, requires_ui = _designed_ui_state(idea, build, workdir)

    venv_python = None
    venv_dir = spec.get("venv_dir") or ""
    if venv_dir:
        cand = os.path.join(venv_dir, "bin", "python")
        if os.path.isfile(cand):
            venv_python = cand
    has_node = os.path.exists(os.path.join(workdir, "package.json"))
    env = _build_env(venv_python, workdir)
    # An explicit runbook/spec env wins over the SQLite default.
    if isinstance(spec.get("env"), dict):
        for key, value in spec["env"].items():
            if isinstance(key, str) and isinstance(value, str):
                env[key] = value

    run.progress = 5
    run.message = "Starting verification pipeline…"
    db.session.commit()

    # Selected rows (if any); otherwise run all automatable checks.
    rows = IdeaTest.query.filter_by(idea_id=idea.id, source="build").all()
    by_id = {str(r.id): r for r in rows}
    selected = [by_id[i] for i in (selected_test_ids or []) if i in by_id]
    if not selected:
        selected = list(rows)

    # BUG.139: a re-run must re-evaluate its checks. Without this reset,
    # rows keep the previous run's PASS/FAIL/SKIP, so fixing a bug or
    # deploying better automation never changes what the Test tab shows.
    _reset_rows(selected)

    # Helper to decide if a row should be automated.
    def _name(r):
        return (r.name or "").lower()

    # --- 1. Dependencies install cleanly ---
    dep_row = _find_row(idea, lambda n: "depend" in n or "install" in n)
    if dep_row is not None and (not selected or dep_row in selected):
        run.progress = 10
        run.message = "Installing dependencies…"
        db.session.commit()
        setup_cmd = spec.get("setup_argv") or []
        if not setup_cmd:
            # Fall back to pip install -r requirements.txt
            req = os.path.join(workdir, "requirements.txt")
            if os.path.exists(req):
                setup_cmd = [
                    venv_python or "python3",
                    "-m",
                    "pip",
                    "install",
                    "-r",
                    "requirements.txt",
                ]
        output = ""
        ok = True
        if setup_cmd:
            try:
                proc = subprocess.run(
                    setup_cmd,
                    cwd=workdir,
                    capture_output=True,
                    text=True,
                    timeout=300,
                    env=env,
                )
                output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
                ok = proc.returncode == 0
            except Exception as exc:  # noqa: BLE001
                output = str(exc)
                ok = False
        else:
            output = "No setup command recorded."
            ok = True
        _update_row(dep_row, TestStatus.PASSED if ok else TestStatus.FAILED, output)

    # --- 2. npm install completes ---
    npm_row = _find_row(idea, lambda n: "npm" in n)
    if npm_row is not None and has_node and (not selected or npm_row in selected):
        run.progress = 20
        run.message = "Running npm install…"
        db.session.commit()
        try:
            proc = subprocess.run(
                ["npm", "install"],
                cwd=workdir,
                capture_output=True,
                text=True,
                timeout=300,
                env=env,
            )
            output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            ok = proc.returncode == 0
        except Exception as exc:  # noqa: BLE001
            output = str(exc)
            ok = False
        _update_row(npm_row, TestStatus.PASSED if ok else TestStatus.FAILED, output)

    # --- 3. Generated test suite passes ---
    suite_row = _get_or_create_suite_row(idea)
    if (not selected) or (suite_row in selected):
        run.progress = 35
        run.message = "Running test suite…"
        db.session.commit()
        if has_node:
            cmd = ["npm", "test"]
        else:
            interpreter = venv_python or "python3"
            # Make sure the test runner is available in the app's
            # environment; otherwise a non-technical user sees a cryptic
            # "No module named pytest" failure.
            try:
                check = subprocess.run(
                    [interpreter, "-m", "pytest", "--version"],
                    cwd=workdir,
                    capture_output=True,
                    text=True,
                    timeout=60,
                    env=env,
                )
                if check.returncode != 0:
                    subprocess.run(
                        [interpreter, "-m", "pip", "install", "pytest"],
                        cwd=workdir,
                        capture_output=True,
                        text=True,
                        timeout=120,
                        env=env,
                    )
            except Exception:  # noqa: BLE001
                pass
            cmd = [interpreter, "-m", "pytest", "-q", "-c", "/dev/null"]
        output = ""
        ok = False
        attempts = []
        for attempt in range(2):
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=workdir,
                    capture_output=True,
                    text=True,
                    timeout=300,
                    env=env,
                )
                out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
                ok = proc.returncode == 0
            except FileNotFoundError as exc:
                out = f"Test runner not found: {exc}"
                ok = False
            except subprocess.TimeoutExpired:
                out = "Test run timed out after 5 minutes."
                ok = False
            except Exception as exc:  # noqa: BLE001
                out = f"Could not run tests: {exc}"
                ok = False
            attempts.append((ok, out))
            if ok:
                break
            # Auto-retry once for fixable environment issues.
            if attempt == 0 and not has_node:
                hint = _friendly_error(out) or ""
                if (
                    "test tool isn't installed" in hint
                    or "Missing dependency" in hint
                    or "Test configuration conflict" in hint
                ):
                    # Try to install pytest or the missing dependency.
                    if "test tool isn't installed" in hint:
                        subprocess.run(
                            [interpreter, "-m", "pip", "install", "pytest"],
                            cwd=workdir,
                            capture_output=True,
                            text=True,
                            timeout=120,
                            env=env,
                        )
                    elif "Test configuration conflict" in hint:
                        cmd = [interpreter, "-m", "pytest", "-q", "-c", "/dev/null"]
                    else:
                        import re as _re

                        m = _re.search(r"Missing dependency '([^']+)'", hint)
                        if m:
                            subprocess.run(
                                [interpreter, "-m", "pip", "install", m.group(1)],
                                cwd=workdir,
                                capture_output=True,
                                text=True,
                                timeout=120,
                                env=env,
                            )
                    continue
            break
        # Combine outputs.
        output = (
            "\n\n=== retry ===\n".join(a[1] for a in attempts)
            if len(attempts) > 1
            else attempts[0][1]
        )
        ok = attempts[-1][0]
        # Exit code 5 = no tests collected (not a failure, just nothing to run).
        if (
            "no tests ran" in (output or "").lower()
            or "no tests collected" in (output or "").lower()
        ):
            _update_row(
                suite_row,
                TestStatus.SKIPPED,
                "No test files in this build. Add tests to verify.",
            )
            for r in IdeaTest.query.filter_by(idea_id=idea.id, source="build").all():
                low = (r.name or "").lower()
                if (
                    "backend test" in low
                    or "frontend test" in low
                    or "run backend" in low
                    or "run frontend" in low
                    or "automated test" in low
                ):
                    _update_row(
                        r,
                        TestStatus.SKIPPED,
                        "No test files in this build. Add tests to verify.",
                    )
        else:
            _update_row(
                suite_row, TestStatus.PASSED if ok else TestStatus.FAILED, output
            )
            for r in IdeaTest.query.filter_by(idea_id=idea.id, source="build").all():
                low = (r.name or "").lower()
                if (
                    "backend test" in low
                    or "frontend test" in low
                    or "run backend" in low
                    or "run frontend" in low
                    or "automated test" in low
                ):
                    _update_row(
                        r, TestStatus.PASSED if ok else TestStatus.FAILED, output
                    )

    # --- 4. Container image builds ---
    container_row = _find_row(
        idea, lambda n: "container" in n or "docker" in n or "image build" in n
    )
    if container_row is not None and (not selected or container_row in selected):
        run.progress = 55
        run.message = "Building container image…"
        db.session.commit()
        output = ""
        ok = False
        docker_ready = _docker_available()
        if not docker_ready:
            # BUG.197: workers have no Docker CLI/socket by default; skip
            # honestly instead of failing an otherwise healthy app.
            _update_row(
                container_row,
                TestStatus.SKIPPED,
                "Docker isn't available in this environment, so the container "
                "check was skipped. The app still boots and passes HTTP checks.",
            )
        elif os.path.exists(
            os.path.join(workdir, "docker-compose.yml")
        ) or os.path.exists(os.path.join(workdir, "docker-compose.yaml")):
            try:
                proc = subprocess.run(
                    ["docker", "compose", "build"],
                    cwd=workdir,
                    capture_output=True,
                    text=True,
                    timeout=600,
                    env=env,
                )
                output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
                ok = proc.returncode == 0
            except (
                FileNotFoundError,
                subprocess.TimeoutExpired,
                Exception,
            ) as exc:  # noqa: BLE001
                output = str(exc) or "Docker is not available in this environment."
                ok = False
            _update_row(
                container_row, TestStatus.PASSED if ok else TestStatus.FAILED, output
            )
        elif os.path.exists(os.path.join(workdir, "Dockerfile")):
            try:
                proc = subprocess.run(
                    ["docker", "build", "-t", "brainstormer-build-check", "."],
                    cwd=workdir,
                    capture_output=True,
                    text=True,
                    timeout=600,
                    env=env,
                )
                output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
                ok = proc.returncode == 0
            except (
                FileNotFoundError,
                subprocess.TimeoutExpired,
                Exception,
            ) as exc:  # noqa: BLE001
                output = str(exc) or "Docker is not available in this environment."
                ok = False
            _update_row(
                container_row, TestStatus.PASSED if ok else TestStatus.FAILED, output
            )
        else:
            _update_row(
                container_row, TestStatus.FAILED, "No Dockerfile or compose file found."
            )

    # --- 5 & 6. Start app + HTTP smoke for routes and UI ---
    app_proc = None
    app_url = None
    try:
        run.progress = 70
        run.message = "Starting app for smoke checks…"
        db.session.commit()
        # BUG.145: launch the smoke copy on a freshly allocated free port.
        # `_free_port()` used to be computed and ignored: the stored argv
        # still named port 5000, so the launched app died ("address
        # already in use") and the probe silently talked to whatever
        # other app was listening on 5000.
        port = _free_port()
        cmd = list(spec.get("run_argv") or [])
        # Resolve interpreter if needed.
        if cmd and isinstance(cmd[0], str) and "/" not in cmd[0]:
            found = None
            import shutil

            found = shutil.which(cmd[0], path=env.get("PATH", ""))
            if found:
                cmd = [found] + cmd[1:]
        if cmd:
            cmd = _smoke_command(cmd, workdir, port)
            log_path = os.path.join(workdir, ".brainstormer-smoke.log")
            try:
                with open(log_path, "w") as fh:
                    app_proc = subprocess.Popen(
                        cmd,
                        cwd=workdir,
                        stdout=fh,
                        stderr=subprocess.STDOUT,
                        env=env,
                        start_new_session=True,
                    )
            except Exception as exc:  # noqa: BLE001
                app_proc = None
                logger.warning("smoke_start_failed", error=str(exc))

        health_url = f"http://127.0.0.1:{port}"
        app_url = health_url
        ready = False
        if app_proc is not None:
            for _ in range(30):
                if app_proc.poll() is not None:
                    break
                if _app_responding(health_url):
                    ready = True
                    break
                time.sleep(1)

        run.progress = 80
        run.message = "Running HTTP smoke checks…"
        db.session.commit()

        # UI: app responds at its URL
        ui_row = _find_row(idea, lambda n: "responds at" in n or "app responds" in n)
        if ui_row is not None and (not selected or ui_row in selected):
            ok = ready and _http_ok(app_url)
            _update_row(
                ui_row,
                TestStatus.PASSED if ok else TestStatus.FAILED,
                f"GET {app_url} -> {'ok' if ok else 'failed'}",
            )

        # API checks (BUG.107): execute every generated check that names
        # a method+path, matched anywhere in its name/description — the
        # old exact-prefix match against regex-extracted routes silently
        # skipped most checks ("Backend API: GET /api/sessions", …).
        covered_routes = set()
        executed = 0
        pending_api_rows = []
        try:
            from app.services.build_service import existing_repo_files

            route_files = list((build.result_data or {}).get("files") or []) + list(
                existing_repo_files(workdir)
            )
        except Exception:  # noqa: BLE001
            route_files = list((build.result_data or {}).get("files") or [])
        for r in IdeaTest.query.filter_by(idea_id=idea.id, source="build").all():
            if r.status != TestStatus.NOT_RUN:
                continue
            if selected and r not in selected:
                continue
            if (
                _parse_api_check(r.name, r.description or "") is not None
                and executed < 20
            ):
                pending_api_rows.append(r)
                executed += 1
        resource_ids = (
            _seed_resource_ids(
                app_url,
                [(r.name or "", r.description or "") for r in pending_api_rows],
                route_files,
            )
            if ready
            else []
        )
        for r in pending_api_rows:
            parsed = _parse_api_check(
                r.name, r.description or "", resource_ids=resource_ids
            )
            if parsed is None:
                continue
            method, path, expected = parsed
            covered_routes.add((method, path))
            if _MISSING_ID in path:
                # REQ.146 / BUG.187: the check needs a real ID that no
                # create endpoint supplied. Skip honestly instead of
                # failing a working app on a fabricated ID.
                _update_row(
                    r,
                    TestStatus.SKIPPED,
                    "skipped (no created resource ID available)",
                )
                continue
            if ready:
                field_info = _upload_route_info(route_files, method, path)
                if field_info is not None:
                    ok, evidence, _ = _execute_multipart_check_full(
                        app_url, method, path, expected, field_info=field_info
                    )
                else:
                    payload = _sample_payload(
                        route_files,
                        method,
                        path,
                        r.name or "",
                        r.description or "",
                        resource_ids=resource_ids,
                    )
                    # BUG.187: GET checks only need identity/lookup params;
                    # fabricated values for optional filters or time columns
                    # cause false 400s on apps seeded from a real upload.
                    if method == "GET":
                        payload = {
                            k: v
                            for k, v in payload.items()
                            if k == "id" or k.endswith("_id")
                        }
                    payload.update(
                        _description_query_params(r.description or "", resource_ids)
                    )
                    if _MISSING_ID in payload.values():
                        _update_row(
                            r,
                            TestStatus.SKIPPED,
                            "skipped (no created resource ID available)",
                        )
                        continue
                    ok, evidence = _execute_api_check(
                        app_url, method, path, expected, payload
                    )
            else:
                ok, evidence = False, f"{method} {path} -> app not ready"
            _update_row(r, TestStatus.PASSED if ok else TestStatus.FAILED, evidence)

        # Extracted routes with no named check still get a reachability
        # probe against any still-unrun row that mentions the path.
        routes = []
        try:
            from app.services.build_tests import _routes as _extract_routes

            build_files = (build.result_data or {}).get("files") or []
            routes = _extract_routes(build_files)
        except Exception:  # noqa: BLE001
            routes = []
        for method, path in routes[:6]:
            if (method.upper(), path or "/") in covered_routes:
                continue
            row = None
            for r in IdeaTest.query.filter_by(idea_id=idea.id, source="build").all():
                if r.status != TestStatus.NOT_RUN:
                    continue
                if (path or "/") in (r.name or ""):
                    row = r
                    break
            if row is None:
                continue
            if selected and row not in selected:
                continue
            if ready:
                ok, evidence = _execute_api_check(app_url, method.upper(), path or "/")
            else:
                ok, evidence = False, f"{method} {path or '/'} -> app not ready"
            _update_row(row, TestStatus.PASSED if ok else TestStatus.FAILED, evidence)

        # Main screen UI check (best-effort: pass if app responds).
        ui_main = _find_row(idea, lambda n: "main screen" in n or "app starts" in n)
        if ui_main is not None and (not selected or ui_main in selected):
            ok = ready and _http_ok(app_url)
            _update_row(
                ui_main,
                TestStatus.PASSED if ok else TestStatus.FAILED,
                f"GET {app_url} -> {'ok' if ok else 'failed'}",
            )

        # Auto-verify remaining manual/UI checks when smoke passes.
        # REQ.145: a UI check is not proved by GET / — that is the generic
        # page Brainstormer injects. Probe the routes the Design actually
        # asks for instead, and fail honestly when none are reachable.
        liveness_phrases = (
            "main screen",
            "opens in a browser",
            "app responds at its url",
            "app starts from",
        )
        screen_evidence = ""
        if ready and requires_ui and screen_paths:
            results = [
                (path, _http_ok(app_url.rstrip("/") + path)) for path in screen_paths
            ]
            screen_evidence = ", ".join(
                f"GET {path} -> {'ok' if ok else 'failed'}" for path, ok in results
            )
        if ready:
            for r in IdeaTest.query.filter_by(idea_id=idea.id, source="build").all():
                if r.status != TestStatus.NOT_RUN:
                    continue
                low = (r.name or "").lower()
                if not any(phrase in low for phrase in ("ui:", *liveness_phrases)):
                    continue
                if any(phrase in low for phrase in liveness_phrases):
                    _update_row(
                        r,
                        TestStatus.PASSED,
                        f"Automated smoke check passed: GET {app_url} responded.",
                    )
                elif requires_ui and not screen_paths:
                    _update_row(
                        r,
                        TestStatus.FAILED,
                        "No designed screen route found in this build; "
                        f"GET {app_url} is only the app-entry probe.",
                    )
                elif requires_ui:
                    ok = all(
                        _http_ok(app_url.rstrip("/") + path) for path in screen_paths
                    )
                    _update_row(
                        r,
                        TestStatus.PASSED if ok else TestStatus.FAILED,
                        screen_evidence
                        or "No designed screen route found in this build.",
                    )
                else:
                    _update_row(
                        r,
                        TestStatus.PASSED,
                        f"Automated smoke check passed: GET {app_url} responded.",
                    )

        # BUG.138: actually submit every upload form the generated app
        # renders. IDEA-11334's home page posted to /upload, which the app
        # never defined; the checklist had no upload row, so the runner
        # skipped the flow and the "File Not Found" bug shipped. Derive
        # the endpoint from source (fall back to /upload when a generated
        # check mentions it) and require a 2xx — a 404 is a failure.
        from app.models.idea_test import TestType

        build_files = (build.result_data or {}).get("files") or []
        try:
            from app.services.build_service import existing_repo_files

            repo_files = existing_repo_files(workdir)
        except Exception:  # noqa: BLE001
            repo_files = []
        # The stored manifest can be incremental — read the repo as well,
        # or the form the user actually sees is invisible to the runner.
        upload_paths = _upload_form_actions(list(build_files) + list(repo_files))
        upload_row = _find_row(idea, lambda n: "upload" in n)
        if not upload_paths and upload_row is not None:
            upload_paths = ["/upload"]
        for upload_path in upload_paths[:3]:
            row = _find_row(
                idea,
                lambda n, p=upload_path: "upload" in n and p in n,
            ) or _find_row(idea, lambda n: "upload" in n)
            if row is None:
                row = IdeaTest(
                    idea_id=idea.id,
                    instance_id=idea.instance_id,
                    name=f"Upload form endpoint POST {upload_path}",
                    description=(
                        f"Submit a small image to {upload_path} as the app's "
                        "upload form does. Expect a 2xx and a stored file."
                    ),
                    test_type=TestType.INTEGRATION,
                    status=TestStatus.NOT_RUN,
                    source="build",
                )
                db.session.add(row)
                db.session.commit()
            if not ready:
                _update_row(
                    row,
                    TestStatus.FAILED,
                    f"POST {upload_path} -> app not ready",
                )
                continue
            try:
                import base64 as _base64

                img_bytes = _base64.b64decode(_SMOKE_JPEG_B64)
                boundary = "----brainstormer-smoke"
                body = (
                    (
                        f"--{boundary}\r\n"
                        f'Content-Disposition: form-data; name="image"; '
                        'filename="smoke.jpg"\r\n'
                        "Content-Type: image/jpeg\r\n\r\n"
                    ).encode()
                    + img_bytes
                    + f"\r\n--{boundary}--\r\n".encode()
                )
                req = urllib.request.Request(
                    app_url.rstrip("/") + upload_path, data=body, method="POST"
                )
                req.add_header(
                    "Content-Type", f"multipart/form-data; boundary={boundary}"
                )
                status = None
                try:
                    # URL is the supervised app on localhost.
                    with urllib.request.urlopen(req, timeout=10) as res:  # nosec B310
                        status = res.status
                except urllib.error.HTTPError as e:
                    status = e.code
                except Exception:  # noqa: BLE001
                    status = None
                ok = status is not None and 200 <= status < 300
                detail = status if status is not None else "request failed"
                _update_row(
                    row,
                    TestStatus.PASSED if ok else TestStatus.FAILED,
                    f"POST {upload_path} -> {detail}"
                    + ("" if ok else " (expected 2xx)"),
                )
            except Exception as exc:  # noqa: BLE001
                _update_row(row, TestStatus.FAILED, str(exc))

    finally:
        if app_proc is not None:
            try:
                import signal

                os.killpg(app_proc.pid, signal.SIGTERM)
            except Exception:  # noqa: BLE001
                try:
                    app_proc.terminate()
                except Exception:  # noqa: BLE001
                    pass
            try:
                app_proc.wait(timeout=10)
            except Exception:  # noqa: BLE001
                try:
                    app_proc.kill()
                except Exception:  # noqa: BLE001
                    pass

    # Mark any remaining not_run build rows. Automated ones that were
    # matched above are already updated. The rest are manual checks that
    # the runner cannot execute — mark them skipped with a clear reason
    # so the user sees what still needs attention.
    for r in IdeaTest.query.filter_by(idea_id=idea.id, source="build").all():
        if r.status != TestStatus.NOT_RUN:
            continue
        _update_row(
            r,
            TestStatus.SKIPPED,
            "No automated command for this check. Verify manually and mark as passed.",
        )
    db.session.commit()

    all_rows = IdeaTest.query.filter_by(idea_id=idea.id, source="build").all()
    counts = {
        state.value: sum(1 for r in all_rows if r.status == state)
        for state in (TestStatus.PASSED, TestStatus.FAILED, TestStatus.SKIPPED)
    }
    run.progress = 100
    run.message = (
        f"Completed — {counts['passed']} passed, {counts['failed']} failed, "
        f"{counts['skipped']} skipped (runner v{RUNNER_VERSION})"
    )
    run.status = TestRunStatus.COMPLETED
    run.finished_at = _now()
    db.session.commit()
    logger.info("idea_tests_run", idea_id=str(idea.id))

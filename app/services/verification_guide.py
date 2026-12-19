"""Turn a failed app boot into a plain-language cause and next steps."""

from __future__ import annotations

from typing import Dict, List, Optional


def classify_failure(message: str, log_tail: str = "") -> Dict[str, object]:
    """Classify a verification failure for the Build tab recovery card."""
    text = f"{message or ''}\n{log_tail or ''}".lower()
    if "url_quote" in text or ("werkzeug" in text and "importerror" in text):
        return {
            "failure_kind": "dependency_conflict",
            "cause": (
                "The app pinned an old Flask but allowed Werkzeug 3.x. Flask "
                "2.0 imports a function that Werkzeug 3 removed, so the app "
                "exited before it could start."
            ),
            "next_steps": [
                "Apply the compatible Werkzeug constraint below.",
                "Press Start to confirm the app runs.",
                "Re-verify to clear the failed status.",
            ],
            "suggested_requirements": ["Werkzeug>=2.0,<3"],
        }
    if (
        "pg_config" in text
        or "psycopg2" in text
        or "getting requirements to build wheel" in text
        or "building wheel" in text
    ):
        # BUG.116: a native-build dependency (typically a stale
        # psycopg2 pin with no wheel) — deterministic answer; the
        # diagnosis model otherwise guesses "install PostgreSQL".
        return {
            "failure_kind": "native_build_dep",
            "cause": (
                "A library is being compiled from source instead of "
                "installed prebuilt (usually a stale psycopg2 pin), and "
                "this machine has no PostgreSQL development headers. "
                "No database server needs installing — the app should "
                "use the prebuilt binary or local SQLite."
            ),
            "next_steps": [
                "Apply the compatible requirements below.",
                "Press Start to confirm the app runs.",
                "Re-verify to clear the failed status.",
            ],
            "suggested_requirements": ["psycopg2-binary>=2.9.9"],
        }
    if (
        "no matching distribution" in text
        or "could not find a version that satisfies" in text
    ):
        # BUG.121: pip could not resolve a requirement — invented package
        # names (osqlite) and non-existent pins (sqlite-utils==0.31.0)
        # seen live on IDEA-11334/11422. Deterministic, repairable.
        return {
            "failure_kind": "bad_dependency",
            "cause": (
                "A package in requirements.txt could not be installed — "
                "the version may not exist, or the package name is wrong "
                "or made up. Nothing needs installing on this machine; "
                "the dependency list itself needs fixing."
            ),
            "next_steps": [
                "Remove or replace the unresolvable requirement (a "
                "repair preview with the correct dependencies is "
                "queued automatically).",
                "Confirm-write the repair preview, then press Start.",
                "Re-verify to clear the failed status.",
            ],
            "suggested_requirements": None,
        }
    if "sqlalchemy_database_uri" in text or "sqlalchemy_binds" in text:
        # BUG.119: app set config['DATABASE_URL'] instead of the
        # SQLALCHEMY_DATABASE_URI key Flask-SQLAlchemy reads.
        return {
            "failure_kind": "missing_config",
            "cause": (
                "The app never told SQLAlchemy where its database is: "
                "it set a DATABASE_URL config key, but Flask-SQLAlchemy "
                "reads SQLALCHEMY_DATABASE_URI. The fix is one line in "
                "the app code."
            ),
            "next_steps": [
                "Set app.config['SQLALCHEMY_DATABASE_URI'] from the "
                "DATABASE_URL environment variable with a SQLite default.",
                "Re-run the build (or apply the queued repair preview), "
                "then press Start again.",
                "Re-verify to clear the failed status.",
            ],
            "suggested_requirements": None,
        }
    if (
        "can't render element of type" in text
        or "can't render element" in text
        or ("compileerror" in text and "array" in text)
        or ("compileerror" in text and "uuid" in text)
    ):
        # BUG.167: a generated model used PostgreSQL-only column types
        # (ARRAY/UUID/JSONB) but written builds run on SQLite by default.
        return {
            "failure_kind": "sqlite_type",
            "cause": (
                "The generated model declares PostgreSQL-only column "
                "types such as ARRAY or UUID. The app uses SQLite by "
                "default, so SQLAlchemy cannot compile CREATE TABLE and "
                "the app exits at boot."
            ),
            "next_steps": [
                "Apply the queued SQLite type repair preview.",
                "Confirm-write it, press Start, then Re-verify.",
            ],
            "suggested_requirements": None,
        }
    if "modulenotfounderror" in text or "no module named" in text:
        return {
            "failure_kind": "missing_module",
            "cause": "A library the app imports is missing from requirements.txt.",
            "next_steps": [
                "Read the ModuleNotFoundError line in the log.",
                "Add the named package to requirements.txt, then press Start.",
                "Re-verify once the app answers its health check.",
            ],
            "suggested_requirements": None,
        }
    if "address already in use" in text or "port" in text and "in use" in text:
        return {
            "failure_kind": "port_in_use",
            "cause": "Another program is already using this app's port.",
            "next_steps": [
                "Stop any other app using the port shown in the log.",
                "Press Start again, then Re-verify.",
            ],
            "suggested_requirements": None,
        }
    if "no runnable" in text or "entry point" in text:
        return {
            "failure_kind": "missing_entrypoint",
            "cause": "The generated build has no command to start the app.",
            "next_steps": [
                "Re-run the Build preview and ask for a runnable app entry point.",
                "Confirm the new preview, then verify again.",
            ],
            "suggested_requirements": None,
        }
    return {
        "failure_kind": "unknown",
        "cause": "The app did not answer its health check. The log tail has the detail.",
        "next_steps": [
            "Open Diagnose failures for an AI explanation of the log.",
            "Fix the reported issue, press Start, then Re-verify.",
        ],
        "suggested_requirements": None,
    }


def suggested_text(guide: Dict[str, object]) -> str:
    lines: Optional[List[str]] = guide.get("suggested_requirements")  # type: ignore[assignment]
    return "\n".join(lines) if lines else ""

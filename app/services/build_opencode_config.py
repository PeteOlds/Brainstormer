"""Server-authored OpenCode guardrails for generated apps (REQ.149).

Every generated repo gets deterministic, contract-backed agent instructions
and V2 permissions. The model never authors these files; local models
regularly emit truncated or permission-less configs. On incremental writes
and repairs, only missing files are added so user edits to existing agent
files are never overwritten.
"""

from __future__ import annotations

import json
import os
from typing import Iterable

_GITIGNORE = """\
.venv/
venv/
__pycache__/
*.pyc
node_modules/
dist/
*.db
*.sqlite3
logs/
.pytest_cache/
.opencode/worktrees/
"""

# OpenCode V2 uses an ordered `permissions` array (last matching rule wins).
# Deny rules are last so they override any broad allow above them.
_PERMISSIONS = [
    {"action": "external_directory", "resource": "*", "effect": "ask"},
    {"action": "read", "resource": "*", "effect": "allow"},
    {"action": "read", "resource": "*.env.example", "effect": "allow"},
    {"action": "read", "resource": "*.env", "effect": "deny"},
    {"action": "read", "resource": "*.env.*", "effect": "deny"},
    {"action": "read", "resource": "*.pem", "effect": "deny"},
    {"action": "read", "resource": "*.key", "effect": "deny"},
    {"action": "edit", "resource": "*", "effect": "ask"},
    {"action": "edit", "resource": "*.py", "effect": "allow"},
    {"action": "edit", "resource": "*.html", "effect": "allow"},
    {"action": "edit", "resource": "*.css", "effect": "allow"},
    {"action": "edit", "resource": "*.js", "effect": "allow"},
    {"action": "edit", "resource": "*.ts", "effect": "allow"},
    {"action": "edit", "resource": "*.tsx", "effect": "allow"},
    {"action": "edit", "resource": "*.md", "effect": "allow"},
    {"action": "edit", "resource": "*.txt", "effect": "allow"},
    {"action": "edit", "resource": "tests/*", "effect": "allow"},
    {"action": "edit", "resource": "templates/*", "effect": "allow"},
    {"action": "edit", "resource": "static/*", "effect": "allow"},
    {"action": "edit", "resource": "AGENTS.md", "effect": "ask"},
    {"action": "edit", "resource": "opencode.json", "effect": "ask"},
    {"action": "edit", "resource": ".git/*", "effect": "deny"},
    {"action": "edit", "resource": "*.env", "effect": "deny"},
    {"action": "edit", "resource": "*.pem", "effect": "deny"},
    {"action": "shell", "resource": "*", "effect": "ask"},
    {"action": "shell", "resource": "git status *", "effect": "allow"},
    {"action": "shell", "resource": "git diff *", "effect": "allow"},
    {"action": "shell", "resource": "git log *", "effect": "allow"},
    {"action": "shell", "resource": "python -m pytest *", "effect": "allow"},
    {"action": "shell", "resource": "pytest *", "effect": "allow"},
    {"action": "shell", "resource": "npm test *", "effect": "allow"},
    {"action": "shell", "resource": "npm run lint *", "effect": "allow"},
    {"action": "shell", "resource": "rm -rf *", "effect": "deny"},
    {"action": "shell", "resource": "git push --force *", "effect": "deny"},
    {"action": "shell", "resource": "drop table *", "effect": "deny"},
    {"action": "shell", "resource": "rm *.db", "effect": "deny"},
    {"action": "shell", "resource": "rm *.sqlite*", "effect": "deny"},
]

_REVIEWER_MD = """\
---
description: Read-only adversarial diff reviewer for this generated app.
mode: subagent
tools:
  write: false
  edit: false
  bash: false
permissions:
  - { action: edit, resource: "*", effect: deny }
  - { action: shell, resource: "*", effect: deny }
---
# Reviewer

Audit `git diff` against `AGENTS.md` and its Authoritative contract before
accepting a change. Report findings ordered by severity (blocking, high,
medium, low) with file, line and a concrete fix. Look for:

- regressions in working routes, screens and contracted endpoints;
- auth, input-validation and SQLite/SQLAlchemy hazards
  (`SQLALCHEMY_DATABASE_URI`, `db.create_all()`, row vs attribute access);
- missing or weakened tests for the changed behaviour;
- dependency pin drift and diverging run commands.

Never edit files, install packages or run destructive commands.
"""

_EXPLORER_MD = """\
---
description: Read-only repo discovery agent for this generated app.
mode: subagent
tools:
  write: false
  edit: false
  bash: false
permissions:
  - { action: edit, resource: "*", effect: deny }
  - { action: shell, resource: "*", effect: deny }
---
# Explorer

Map existing routes, imports, models, templates and screens before a change.
Return a compact file list and the patterns a new slice should follow. Do not
edit files or run shell commands.
"""

SCAFFOLD_FILES: dict[str, str] = {
    ".gitignore": _GITIGNORE,
    "opencode.json": json.dumps(
        {"$schema": "https://opencode.ai/config.json", "permissions": _PERMISSIONS},
        indent=2,
    )
    + "\n",
    ".opencode/agent/reviewer.md": _REVIEWER_MD,
    ".opencode/agent/explorer.md": _EXPLORER_MD,
}


def opencode_scaffold() -> list[dict]:
    """Return the full deterministic scaffold as manifest file dicts."""
    return [
        {"path": path, "content": content} for path, content in SCAFFOLD_FILES.items()
    ]


def replace_scaffold(files: list[dict]) -> list[dict]:
    """Strip any model-authored scaffold and append the server-authored set."""
    return [
        f for f in files if f.get("path") not in SCAFFOLD_FILES
    ] + opencode_scaffold()


def _entry_path(item: object) -> str:
    if isinstance(item, dict):
        return str(item.get("path") or "").strip()
    return str(item or "").strip()


def scaffold_paths_on_disk(root: str) -> list[str]:
    """Scaffold paths already present in a written build (user edits win)."""
    if not root:
        return []
    return [path for path in SCAFFOLD_FILES if os.path.isfile(os.path.join(root, path))]


def add_missing_scaffold(files: list[dict], existing_paths: Iterable = ()) -> list[str]:
    """Append scaffold entries only for paths absent from files and disk.

    Returns the list of paths added. Existing `.opencode/agent/*.md` files
    are left untouched on incremental writes and Re-verify.
    """
    present = {_entry_path(item) for item in files or []}
    present.update(_entry_path(item) for item in existing_paths or [])
    added: list[str] = []
    for path, content in SCAFFOLD_FILES.items():
        if path not in present:
            files.append({"path": path, "content": content})
            added.append(path)
    return added

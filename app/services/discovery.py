"""Runtime discovery of opencode skills and guideline docs.

Skills are opencode skills (``*/SKILL.md`` with YAML frontmatter holding
at least ``name`` and ``description``), discovered under the directories
in ``SKILLS_DIRS`` (os.pathsep-separated). When ``SKILLS_DIRS`` is unset
or empty, the conventional container mount points
(``/opencode-skills/opencode`` and ``/opencode-skills/agents`` — host
skill dirs mounted read-only) are used, so a stock deployment discovers
skills with no extra configuration. The worker/web containers can only
see host skill dirs through explicit read-only volume mounts.

Guidelines are ``*.md`` files under ``GUIDELINES_DIR`` (default
``<repo>/guidelines``, i.e. ``/app/guidelines`` in containers).

Nothing is cached and nothing touches the DB: sets are small and the
admin's add/remove must show up immediately. Reads are traversal-safe
(names are resolved and confined to the known directories).
"""

import os
import re
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent


# Conventional read-only mount points for host skill directories inside
# the app containers (see Live Topology). Used when SKILLS_DIRS is unset.
DEFAULT_SKILL_DIRS = ("/opencode-skills/opencode", "/opencode-skills/agents")


def skill_dirs() -> list:
    raw = os.getenv("SKILLS_DIRS", "")
    dirs = [p.strip() for p in raw.split(os.pathsep) if p.strip()]
    if not dirs:
        dirs = list(DEFAULT_SKILL_DIRS)
    return [Path(p).expanduser() for p in dirs]


def guidelines_dir() -> Path:
    return Path(os.getenv("GUIDELINES_DIR", str(_repo_root() / "guidelines")))


def instance_guidelines_dir(instance_id) -> Path:
    base = guidelines_dir()
    return base / "instances" / str(instance_id)


def _parse_frontmatter(text: str) -> dict:
    """Parse the leading YAML frontmatter block (simple key: value lines)."""
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    out = {}
    current = None
    for line in text[3:end].splitlines():
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", line)
        if m:
            current = m.group(1)
            out[current] = m.group(2).strip().strip("'\"")
        elif current and line[:1] in (" ", "\t"):
            out[current] += " " + line.strip().strip("'\"")
    return out


def list_skills() -> list:
    """All discoverable opencode skills: name, description, source dir."""
    found = []
    for base in skill_dirs():
        if not base.is_dir():
            continue
        for skill_file in sorted(base.glob("*/SKILL.md")):
            try:
                meta = _parse_frontmatter(
                    skill_file.read_text(encoding="utf-8", errors="replace")
                )
            except OSError:
                continue
            name = meta.get("name") or skill_file.parent.name
            found.append(
                {
                    "name": name,
                    "description": meta.get("description", ""),
                    "source": str(base),
                }
            )
    return found


def list_guidelines(instance_id=None) -> list:
    """Guideline docs: file-based title, size for budgeting.

    Includes global guidelines plus instance-specific ones (paid users).
    """
    out = []
    seen = set()
    bases = [guidelines_dir()]
    if instance_id is not None:
        bases.append(instance_guidelines_dir(instance_id))
    for base in bases:
        if not base.is_dir():
            continue
        for path in sorted(base.glob("*.md")):
            if path.stem in seen:
                continue
            seen.add(path.stem)
            try:
                size = path.stat().st_size
            except OSError:
                continue
            entry: dict = {
                "name": path.stem,
                "file": path.name,
                "size": size,
            }
            if instance_id is not None:
                entry["instance_specific"] = str(base).endswith(str(instance_id))
            out.append(entry)
    return out


def read_skill_body(name: str) -> str | None:
    """Full SKILL.md body for a discovered skill name, else None."""
    for base in skill_dirs():
        if not base.is_dir():
            continue
        for skill_file in base.glob("*/SKILL.md"):
            try:
                meta = _parse_frontmatter(
                    skill_file.read_text(encoding="utf-8", errors="replace")
                )
            except OSError:
                continue
            if (meta.get("name") or skill_file.parent.name) == name:
                try:
                    return skill_file.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    return None
    return None


def read_guideline(name: str, instance_id=None) -> str | None:
    """Guideline body by file stem (no traversal: stem only, fixed dir)."""
    if "/" in name or name.startswith("."):
        return None
    bases = [guidelines_dir()]
    if instance_id is not None:
        bases.append(instance_guidelines_dir(instance_id))
    for base in bases:
        if not base.is_dir():
            continue
        path = (base / f"{name}.md").resolve()
        try:
            base_resolved = base.resolve()
        except OSError:
            continue
        if base_resolved not in path.parents:
            continue
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    return None


def discover(user) -> dict:
    """Discovery endpoint data: skills, guidelines, and available actions."""
    from app.services.secondary_actions import list_actions
    from app.utils.tenancy import current_instance_id

    iid = current_instance_id()
    return {
        "skills": list_skills(),
        "guidelines": list_guidelines(instance_id=iid),
        "actions": list_actions(),
    }


def discover_actions(user, idea=None) -> list:
    """List available secondary actions, optionally filtered by idea stage.

    When called without an idea (global /api/v1/actions), returns all
    registered actions. When called with an idea, filters by stage using
    _check_action_allowed().
    """
    from app.models.roles import role_permissions
    from app.routes.ideas import _check_action_allowed
    from app.services.secondary_actions import list_actions
    from app.utils.decorators import _membership_allows_admin

    if not _membership_allows_admin(user):
        perms = role_permissions(getattr(user, "instance_role", None) or "")
        if "run_actions" not in perms:
            return []

    actions = list_actions()
    if idea is not None:
        actions = [a for a in actions if _check_action_allowed(idea, a["key"])]
        # BUILD_REVIEW/BUILD_AUDIT are build artifacts, not general analyses.
        # Both are created automatically by the build flow and shown on the
        # Build tab.
        from app.models import SecondaryActionResult

        build = SecondaryActionResult.query.filter_by(
            idea_id=idea.id, action_type="BUILD_CODE", is_current=True
        ).first()
        has_written_build = bool(
            build
            and isinstance(build.result_data, dict)
            and build.result_data.get("written")
        )
        if not has_written_build:
            actions = [
                a for a in actions if a["key"] not in ("BUILD_REVIEW", "BUILD_AUDIT")
            ]
    return actions

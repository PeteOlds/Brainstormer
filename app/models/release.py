import uuid
from datetime import datetime, timezone

from app.extensions import db
from app.models.types import GUID


class Release(db.Model):
    """A named batch of child ideas (fixes/enhancements) for one SCALE parent.

    Children are completed together via the bulk-status path; the release
    row itself only tracks planning state, never idea lifecycle.
    """

    __tablename__ = "releases"

    id = db.Column(GUID(), primary_key=True, default=uuid.uuid4)
    instance_id = db.Column(
        GUID(), db.ForeignKey("instances.id"), nullable=True, index=True
    )
    parent_idea_id = db.Column(
        GUID(),
        db.ForeignKey("ideas.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = db.Column(db.String(120), nullable=False)
    # The repo this release's builds write into. Empty means "resolve it":
    # the root parent's repo for a normal release, or a lazily created repo
    # named after the idea when it stands alone.
    build_target_id = db.Column(
        GUID(),
        db.ForeignKey("instance_build_targets.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status = db.Column(db.String(20), default="planned", nullable=False)
    target_date = db.Column(db.DateTime(timezone=True), nullable=True)
    created_by_id = db.Column(
        GUID(), db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # GitHub push state: once a SHA is recorded the release cannot be
    # re-committed — further updates need a new release.
    github_sha = db.Column(db.String(64), nullable=True)
    github_pushed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    # Plain-language, scrubbed reason when the last push failed.
    github_error = db.Column(db.Text, nullable=True)
    # Plain-language "what shipped", auto-written when the release
    # completes (deterministic template, no AI) and admin-editable after.
    notes = db.Column(db.Text, nullable=True)
    # When the release was marked done — the Release Date shown beside
    # the name and inside the notes.
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    # One-action pipeline (PRD → Design → Build → Test). The state is
    # persisted so a worker restart resumes instead of forgetting where it
    # was; the tick task only advances what the row says is next.
    pipeline_status = db.Column(
        db.String(20), default="idle", nullable=False
    )  # idle|running|stopping|done|failed
    pipeline_phase = db.Column(
        db.String(20), nullable=True
    )  # prd|design|build|test|done
    pipeline_state = db.Column(db.JSON, nullable=True)
    pipeline_started_at = db.Column(db.DateTime(timezone=True), nullable=True)
    pipeline_finished_at = db.Column(db.DateTime(timezone=True), nullable=True)
    pipeline_error = db.Column(db.Text, nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    def to_dict(self, child_count: int = 0):
        from app.models import Idea
        from app.services.build_targets import resolve_build_target

        parent = Idea.query.get(self.parent_idea_id) if self.parent_idea_id else None
        from app.services.release_notes import release_notes_path

        path = release_notes_path(self, parent)
        target = None
        if parent is not None:
            target, _ = resolve_build_target(parent, release=self, allow_create=False)
        return {
            "id": str(self.id),
            "parent_idea_id": str(self.parent_idea_id),
            "name": self.name,
            "status": self.status,
            "target_date": self.target_date.isoformat() if self.target_date else None,
            "build_target_id": (
                str(self.build_target_id) if self.build_target_id else None
            ),
            # Name only: the server-side path stays in the admin target API.
            "build_target": (
                {"id": str(target.id), "name": target.name} if target else None
            ),
            "child_count": child_count,
            "notes": self.notes,
            "notes_path": str(path),
            "notes_file": path.name,
            "completed_at": (
                self.completed_at.isoformat() if self.completed_at else None
            ),
            "github_sha": self.github_sha,
            "github_pushed_at": (
                self.github_pushed_at.isoformat() if self.github_pushed_at else None
            ),
            "github_error": self.github_error,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "pipeline": self.pipeline_summary(),
        }

    def pipeline_summary(self):
        """Compact pipeline view for the release list (no full report)."""
        state = self.pipeline_state or {}
        children = state.get("children") or {}
        phases = ("prd", "design", "build", "test")
        counts = {
            phase: sum(1 for c in children.values() if c.get(phase) == "done")
            for phase in phases
        }
        return {
            "status": self.pipeline_status or "idle",
            "phase": self.pipeline_phase,
            "started_at": (
                self.pipeline_started_at.isoformat()
                if self.pipeline_started_at
                else None
            ),
            "finished_at": (
                self.pipeline_finished_at.isoformat()
                if self.pipeline_finished_at
                else None
            ),
            "error": self.pipeline_error,
            "total": len(children),
            "counts": counts,
            "children": {
                str(idea_id): {
                    "reference_code": c.get("reference_code"),
                    "prd": c.get("prd"),
                    "design": c.get("design"),
                    "build": c.get("build"),
                    "test": c.get("test"),
                    "reason": c.get("reason"),
                }
                for idea_id, c in children.items()
            },
        }

    def __repr__(self):
        return f"<Release {self.name} parent={self.parent_idea_id}>"


RELEASE_STATUSES = frozenset({"planned", "in_progress", "done"})
CHILD_KINDS = frozenset({"enhancement", "bugfix"})

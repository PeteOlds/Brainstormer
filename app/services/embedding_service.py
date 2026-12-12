"""Embedding generation and similarity search service.

Uses nomic-embed-text via Ollama for generating embeddings.
Stores embeddings as float arrays in JSONB column.
Provides similarity search using cosine similarity in Python.
"""

import logging
import uuid
from typing import Any, List, Optional, Tuple

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.extensions import db
from app.models import Idea
from app.services.ollama_client import OllamaClient, OllamaError

logger = structlog.get_logger()


def embedding_text(idea) -> str:
    """Text embedded for similarity search.

    Uses the human-readable excerpt (elevator pitch/summary) instead of the
    raw JSON blob: shared schema keys and boilerplate otherwise inflate
    cosine scores between unrelated ideas from the same prompt.
    """
    return f"{idea.prompt_title}\n\n{idea.excerpt(limit=500)}"


class EmbeddingService:
    """Service for generating and managing idea embeddings."""

    EMBEDDING_MODEL = "nomic-embed-text"
    EMBEDDING_DIM = 768  # nomic-embed-text produces 768-dim vectors
    SIMILARITY_THRESHOLD = 0.85  # Cosine similarity threshold for "similar" ideas

    def __init__(self, base_url: str | None = None):
        self.ollama_client = OllamaClient(base_url=base_url)

    async def generate_embedding(self, text: str) -> List[float]:
        """Generate embedding for a single text using nomic-embed-text."""
        try:
            response = await self.ollama_client.embeddings(
                model=self.EMBEDDING_MODEL, prompt=text
            )
            embedding = response.get("embedding")
            if not embedding or len(embedding) != self.EMBEDDING_DIM:
                raise ValueError(
                    f"Invalid embedding dimension: {len(embedding) if embedding else 0}"
                )
            return embedding
        except OllamaError as e:
            logger.error(
                "embedding_generation_failed",
                base_url=self.ollama_client.base_url,
                model=self.EMBEDDING_MODEL,
                status=e.status_code,
                body=e.response_body,
            )
            raise
        except Exception as e:
            logger.error("embedding_generation_failed", error=str(e))
            raise

    def generate_embedding_sync(self, text: str, instance_id=None) -> List[float]:
        """Synchronous version for use in Celery tasks.

        instance_id enables the hosted override: when the instance
        configures a non-Ollama embedding model, vectors come from that
        provider (spend-logged); otherwise nomic-embed-text locally.
        """
        if instance_id is not None:
            try:
                from app.services.llm_backends import embed_for_instance

                hosted = embed_for_instance(text, instance_id)
                if hosted:
                    return hosted
            except Exception as e:
                logger.error("hosted_embedding_failed", error=str(e))
                raise
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                # Embedding models must use /api/embeddings; /api/generate
                # returns 400 for nomic-embed-text.
                response = self.ollama_client.embeddings_sync(
                    model=self.EMBEDDING_MODEL,
                    prompt=text,
                )
                embedding = response.get("embedding")
                if not embedding or len(embedding) != self.EMBEDDING_DIM:
                    raise ValueError(
                        "Invalid embedding dimension: "
                        f"{len(embedding) if embedding else 0}"
                    )
                return embedding
            except OllamaError as e:
                last_error = e
                logger.warning(
                    "embedding_attempt_failed",
                    attempt=attempt,
                    base_url=self.ollama_client.base_url,
                    model=self.EMBEDDING_MODEL,
                    status=e.status_code,
                    body=e.response_body,
                )
                if attempt == 0:
                    continue
            except Exception as e:
                last_error = e
                logger.warning(
                    "embedding_attempt_failed", attempt=attempt, error=str(e)
                )
                if attempt == 0:
                    continue
        logger.error(
            "embedding_generation_failed",
            model=self.EMBEDDING_MODEL,
            error=str(last_error),
        )
        if last_error is not None:
            raise last_error
        raise RuntimeError("Embedding generation failed")

    def store_embedding(self, idea_id: uuid.UUID, embedding: List[float]) -> bool:
        """Store embedding for an idea."""
        try:
            idea = db.session.get(Idea, idea_id)
            if not idea:
                logger.warning("idea_not_found_for_embedding", idea_id=str(idea_id))
                return False
            # Store as JSON array of floats
            idea.embedding = embedding
            db.session.commit()
            logger.info("embedding_stored", idea_id=str(idea_id))
            return True
        except Exception as e:
            logger.error("embedding_store_failed", idea_id=str(idea_id), error=str(e))
            db.session.rollback()
            return False

    def cosine_similarity(self, vec1: List[float], vec2: List[float]) -> float:
        """Compute cosine similarity between two vectors (pure Python).

        (Previously via pgvector's Vector, whose API no longer exposes
        cosine_similarity — this path crashed on every comparison.)
        """
        import math

        dot = sum(a * b for a, b in zip(vec1, vec2))
        norm1 = math.sqrt(sum(a * a for a in vec1))
        norm2 = math.sqrt(sum(b * b for b in vec2))
        if not norm1 or not norm2:
            return 0.0
        return dot / (norm1 * norm2)

    def find_similar_to_embedding(
        self,
        embedding: List[float],
        threshold: float = None,
        limit: int = 10,
        exclude_id=None,
        instance_id=None,
    ) -> List[Tuple[Idea, float]]:
        """Find ideas similar to a raw embedding vector.

        Used by the generation dedup gate (the new idea isn't persisted
        yet, so there is no id to look up). Sorted by score descending.
        instance_id scopes the comparison to one instance (dedup is
        within-instance only); None keeps the legacy global behaviour.
        """
        threshold = threshold or self.SIMILARITY_THRESHOLD
        if not embedding:
            return []

        query = select(Idea).where(Idea.embedding.is_not(None))
        if exclude_id is not None:
            query = query.where(Idea.id != exclude_id)
        if instance_id is not None:
            query = query.where(Idea.instance_id == instance_id)
        ideas = db.session.execute(query).scalars().all()

        similar = []
        for idea in ideas:
            if not idea.embedding:
                continue
            similarity = self.cosine_similarity(embedding, idea.embedding)
            if similarity >= threshold:
                similar.append((idea, similarity))

        # Sort by similarity descending
        similar.sort(key=lambda x: x[1], reverse=True)
        return similar[:limit]

    def find_similar_ideas(
        self,
        idea_id: uuid.UUID,
        threshold: float = None,
        limit: int = 10,
        instance_id=None,
    ) -> List[Tuple[Idea, float]]:
        """Find ideas similar to the given idea.

        Returns list of (Idea, similarity_score) tuples sorted by similarity descending.
        """
        # Get the target idea's embedding
        target_idea = db.session.get(Idea, idea_id)
        if not target_idea or not target_idea.embedding:
            return []

        return self.find_similar_to_embedding(
            target_idea.embedding,
            threshold=threshold,
            limit=limit,
            exclude_id=idea_id,
            instance_id=instance_id,
        )

    def find_near_duplicates(
        self, idea_id: uuid.UUID, threshold: float = 0.95
    ) -> List[Tuple[Idea, float]]:
        """Find near-duplicate ideas (very high similarity)."""
        return self.find_similar_ideas(idea_id, threshold=threshold, limit=5)

    async def backfill_embeddings(self, batch_size: int = 10) -> dict:
        """Generate embeddings for all ideas that don't have them.

        Returns stats: {"processed": int, "succeeded": int, "failed": int}
        """
        stats = {"processed": 0, "succeeded": 0, "failed": 0}

        ideas = (
            db.session.execute(select(Idea).where(Idea.embedding.is_(None)))
            .scalars()
            .all()
        )

        for idea in ideas:
            stats["processed"] += 1
            try:
                embedding = await self.generate_embedding(embedding_text(idea))
                if self.store_embedding(idea.id, embedding):
                    stats["succeeded"] += 1
                else:
                    stats["failed"] += 1
            except Exception as e:
                logger.error(
                    "embedding_backfill_failed", idea_id=str(idea.id), error=str(e)
                )
                stats["failed"] += 1

        logger.info("embedding_backfill_complete", **stats)
        return stats


def artefact_text(action_type: str, result_data: dict) -> str:
    """Bounded text used to embed a Brief/Design/Build result."""
    keys = {
        "PRD_DOC": (
            "executive_summary",
            "user_personas",
            "product_scope",
            "functional_requirements",
            "non_functional_requirements",
            "ux_guidelines",
            "assumptions_risks",
            "open_questions",
        ),
        "DESIGN_DOC": (
            "architecture",
            "screens",
            "data_model",
            "api_contracts",
            "build_notes",
            "open_questions",
            "screen_specs",
            "entity_specs",
            "endpoint_specs",
        ),
        "BUILD_CODE": ("summary", "build_notes", "target_name"),
    }
    chosen = keys.get(action_type, ("summary",))
    parts = []
    for key in chosen:
        value = (result_data or {}).get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value.strip())
        elif isinstance(value, list):
            for item in value[:20]:
                if isinstance(item, dict):
                    # Structured items (e.g. PRD requirements, BUG.108):
                    # join their text fields instead of str(dict).
                    parts.extend(
                        str(v) for v in item.values() if isinstance(v, str) and v
                    )
                    for crit in item.get("acceptance_criteria") or []:
                        parts.append(str(crit))
                elif item:
                    parts.append(str(item))
        elif isinstance(value, dict):
            parts.extend(str(v) for v in list(value.values())[:20] if v)
    return "\n".join(parts)[:2000]


def index_artefact(
    idea: Any, action_type: str, version: int, result_data: dict
) -> bool:
    """Store an embedding for one stored result. Best-effort for callers."""
    from datetime import datetime, timezone

    from flask import current_app

    from app.models import ArtefactEmbedding

    if not current_app.config.get("ARTEFACT_EMBEDDING_ENABLED", True):
        return False
    text = artefact_text(action_type, result_data)
    if not text:
        return False
    svc = get_embedding_service()
    vector = svc.generate_embedding_sync(text, instance_id=idea.instance_id)
    row = ArtefactEmbedding.query.filter_by(
        idea_id=idea.id, action_type=action_type, version=version
    ).first()
    if row is None:
        row = ArtefactEmbedding(
            idea_id=idea.id, action_type=action_type, version=version
        )
        db.session.add(row)
    row.embedding = vector
    row.updated_at = datetime.now(timezone.utc)
    db.session.commit()
    return True


def find_similar_artefacts(
    embedding: List[float],
    threshold: float = 0.75,
    limit: int = 10,
    instance_id: Any = None,
    types: Optional[List[str]] = None,
) -> List[tuple]:
    """Cosine search over stored artefact vectors, scoped by instance."""
    from app.models import ArtefactEmbedding, Idea

    query = select(ArtefactEmbedding)
    if types:
        query = query.where(ArtefactEmbedding.action_type.in_(types))
    rows = db.session.execute(query).scalars().all()
    svc = get_embedding_service()
    scored = []
    for row in rows:
        idea = db.session.get(Idea, row.idea_id)
        if idea is None or (instance_id and idea.instance_id != instance_id):
            continue
        score = svc.cosine_similarity(embedding, row.embedding)
        if score >= threshold:
            scored.append((idea, row, score))
    scored.sort(key=lambda item: item[2], reverse=True)
    return scored[:limit]


# Global instance
_embedding_service: Optional[EmbeddingService] = None


def get_embedding_service() -> EmbeddingService:
    global _embedding_service
    if _embedding_service is None:
        _embedding_service = EmbeddingService()
    return _embedding_service

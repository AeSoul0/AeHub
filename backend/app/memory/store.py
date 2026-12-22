"""
@file backend/app/memory/store.py
@description Cross-session long-term memory with hybrid retrieval (roadmap M6).

Spec 4.3: chunking, automatic embedding of significant events, and hybrid
retrieval (lexical + vector) at prompt-building time, inside the token budget
of the Context Manager.

- Scope: workspace + principal. Memory follows the user across login
  sessions; the session id is kept only as provenance.
- Lexical ranking: PostgreSQL full-text search (tsvector, GIN index) on
  PostgreSQL, Okapi BM25 in Python on other databases (tests, SQLite).
- Vector ranking: pgvector cosine distance on PostgreSQL, Python cosine
  elsewhere. Only vectors from the current embedder are compared.
- Fusion: Reciprocal Rank Fusion (k=60).
- Poisoning: content written while the run context held untrusted data is
  stored with trusted=False. It is never used as a preference or rule, and
  the Context Manager fences it as data when it is recalled.

This module holds MemoryStore and its queries; the parts with no database
(kinds, hits, chunking, BM25, RRF, stemming) are in retrieval.py and are
re-exported here.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func, literal_column, or_

from app.core import db as core_db
from app.domain.models.memory import MemoryChunk, created_now, memory_tsvector
from app.memory.embeddings import Embedder, cosine_similarity, get_embedder
from app.memory.retrieval import (  # noqa: F401 - re-exported, imported from here before the split
    _QUERY_TERM_PATTERN,
    CHUNK_MAX_CHARS,
    CHUNK_OVERLAP,
    DEFAULT_CANDIDATES,
    DEFAULT_MIN_SIMILARITY,
    DIRECTIVE_KINDS,
    FALLBACK_SCAN_LIMIT,
    MAX_QUERY_TERMS,
    RECENT_TURNS,
    RRF_K,
    SIMILAR_OVERLAP,
    SIMILAR_SCAN_LIMIT,
    STEM_LENGTH,
    STOPWORDS,
    SUMMARY_AFTER,
    SUMMARY_BATCH,
    SUMMARY_SOURCE,
    MemoryHit,
    MemoryKind,
    _min_similarity,
    _summary_line,
    bm25_scores,
    chunk_text,
    content_hash,
    memory_enabled,
    min_similarity,
    query_terms,
    rrf_fuse,
    stem,
    stemmed_terms,
    ts_query_text,
)

logger = logging.getLogger(__name__)


# STORE


class MemoryStore:
    """
    Long-term memory of one principal inside one workspace.
    """

    def __init__(
        self,
        workspace_id: str,
        principal_id: str,
        embedder: Optional[Embedder] = None,
        session_factory: Optional[Callable[[], Any]] = None,
    ) -> None:
        if not workspace_id:
            raise ValueError("workspace_id is required.")

        if not principal_id:
            raise ValueError("principal_id is required.")

        self.workspace_id = workspace_id
        self.principal_id = principal_id
        self._embedder = embedder
        self._session_factory = session_factory

    # ------------------------------------------------------------------ infra

    def _session(self) -> Any:
        factory = self._session_factory or core_db.SessionLocal
        return factory()

    def _get_embedder(self) -> Embedder:
        if self._embedder is None:
            self._embedder = get_embedder()

        return self._embedder

    def _embed(self, text: str) -> Tuple[Optional[List[float]], Optional[str]]:
        """
        Embed text, or return (None, None) when the embedder is unavailable:
        the chunk then stays reachable through lexical search.
        """
        try:
            embedder = self._get_embedder()
            return embedder.embed(text), embedder.name
        except Exception as exc:  # noqa: BLE001 - without an embedder, recall runs on full text only
            logger.warning("Memory embedding unavailable: %s", exc)
            return None, None

    def _scope(self, query: Any) -> Any:
        return query.filter(
            MemoryChunk.workspace_id == self.workspace_id, MemoryChunk.principal_id == self.principal_id
        )

    @staticmethod
    def _hit(row: MemoryChunk, score: float = 0.0) -> MemoryHit:
        return MemoryHit(
            id=row.id,
            kind=row.kind,
            content=row.content,
            trusted=bool(row.trusted),
            session_id=row.session_id,
            created_at=row.created_at,
            score=score,
            source=row.source,
        )

    # ------------------------------------------------------------------ write

    def add(
        self,
        content: str,
        kind: MemoryKind | str,
        trusted: bool = True,
        source: str = "agent",
        session_id: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> int:
        """
        Chunk, embed and store content. Chunks already stored for this scope
        and kind are skipped. Returns the number of new chunks.
        """
        kind_value = MemoryKind(kind).value
        chunks = chunk_text(content)

        if not chunks:
            return 0

        stored = 0

        with self._session() as db:
            for chunk in chunks:
                digest = content_hash(kind_value, chunk)

                exists = self._scope(db.query(MemoryChunk.id)).filter(MemoryChunk.content_hash == digest).first()

                if exists is not None:
                    continue

                vector, embedder_name = self._embed(chunk)

                db.add(
                    MemoryChunk(
                        workspace_id=self.workspace_id,
                        principal_id=self.principal_id,
                        session_id=session_id,
                        run_id=run_id,
                        kind=kind_value,
                        content=chunk,
                        content_hash=digest,
                        embedding=vector,
                        embedder=embedder_name,
                        trusted=bool(trusted),
                        source=source,
                        created_at=created_now(),
                    )
                )
                stored += 1

            db.commit()

        return stored

    def delete(self, memory_id: str) -> bool:
        with self._session() as db:
            row = self._scope(db.query(MemoryChunk)).filter(MemoryChunk.id == memory_id).first()

            if row is None:
                return False

            db.delete(row)
            db.commit()

            return True

    def delete_untrusted(self) -> int:
        """
        Forget every memory of the scope written from untrusted content.
        """
        with self._session() as db:
            deleted = (
                self._scope(db.query(MemoryChunk))
                .filter(MemoryChunk.trusted.is_(False))
                .delete(synchronize_session=False)
            )
            db.commit()

            return int(deleted or 0)

    def update(
        self,
        memory_id: str,
        content: Optional[str] = None,
        kind: Optional[MemoryKind | str] = None,
        trusted: Optional[bool] = None,
    ) -> Optional[MemoryHit]:
        """
        Edit one memory (F6). A new text is embedded again; the source
        records that the user changed it. None leaves a field as it is.
        Raises ValueError when the text is empty, too long for one memory,
        or the same as another memory of the same kind.
        """
        with self._session() as db:
            row = self._scope(db.query(MemoryChunk)).filter(MemoryChunk.id == memory_id).first()

            if row is None:
                return None

            new_kind = MemoryKind(kind).value if kind is not None else row.kind
            new_content = row.content if content is None else content.strip()

            if not new_content:
                raise ValueError("A memory cannot be empty.")

            if len(new_content) > CHUNK_MAX_CHARS:
                raise ValueError(f"A memory can be at most {CHUNK_MAX_CHARS} characters.")

            digest = content_hash(new_kind, new_content)

            if digest != row.content_hash:
                duplicate = (
                    self._scope(db.query(MemoryChunk.id))
                    .filter(MemoryChunk.content_hash == digest, MemoryChunk.id != row.id)
                    .first()
                )

                if duplicate is not None:
                    raise ValueError("The same memory already exists.")

            if new_content != row.content:
                vector, embedder_name = self._embed(new_content)
                row.content = new_content
                row.embedding = vector
                row.embedder = embedder_name
                row.source = "user-edit"

            row.kind = new_kind
            row.content_hash = digest

            if trusted is not None:
                row.trusted = bool(trusted)

            db.commit()
            db.refresh(row)

            return self._hit(row)

    def get(self, memory_id: str) -> Optional[MemoryHit]:
        with self._session() as db:
            row = self._scope(db.query(MemoryChunk)).filter(MemoryChunk.id == memory_id).first()

            return self._hit(row) if row is not None else None

    def current_embedder_name(self) -> Optional[str]:
        """
        Name of the configured embedder, without loading its model; None
        when the configuration is invalid.
        """
        try:
            return self._get_embedder().name
        except ValueError:  # an unknown AEHUB_EMBEDDER
            return None

    def stats(self) -> Dict[str, Any]:
        """
        Counts of the scope: by kind, untrusted, and vectors that the current
        embedder cannot compare (another embedder, or none).
        """
        current = self.current_embedder_name()

        with self._session() as db:
            base = self._scope(db.query(MemoryChunk))
            by_kind = {
                kind: count
                for kind, count in self._scope(db.query(MemoryChunk.kind, func.count(MemoryChunk.id)))
                .group_by(MemoryChunk.kind)
                .all()
            }
            untrusted = base.filter(MemoryChunk.trusted.is_(False)).count()
            stale = (
                self._scope(db.query(MemoryChunk))
                .filter((MemoryChunk.embedder.is_(None)) | (MemoryChunk.embedder != (current or "")))
                .count()
            )

        return {"total": sum(by_kind.values()), "by_kind": by_kind, "untrusted": untrusted, "stale_vectors": stale}

    def reembed(self, limit: int = 2000) -> int:
        """
        Embed again, with the current embedder, the memories of the scope
        whose vector came from another embedder or is missing. Returns how
        many were updated; at most `limit` per call.
        """
        embedder = self._get_embedder()

        with self._session() as db:
            rows = (
                self._scope(db.query(MemoryChunk))
                .filter((MemoryChunk.embedder.is_(None)) | (MemoryChunk.embedder != embedder.name))
                .limit(limit)
                .all()
            )

            for row in rows:
                row.embedding = embedder.embed(row.content)
                row.embedder = embedder.name

            db.commit()

            return len(rows)

    # ------------------------------------------------------------------ read

    def list(
        self, kinds: Optional[Sequence[str]] = None, trusted_only: bool = False, limit: int = 100
    ) -> List[MemoryHit]:
        """
        Most recent memories of the scope, optionally filtered by kind.
        """
        with self._session() as db:
            query = self._scope(db.query(MemoryChunk))

            if kinds:
                query = query.filter(MemoryChunk.kind.in_(list(kinds)))

            if trusted_only:
                query = query.filter(MemoryChunk.trusted.is_(True))

            rows = query.order_by(MemoryChunk.created_at.desc()).limit(limit).all()

            return [self._hit(row) for row in rows]

    def _episodes(self, db: Any, session_id: str) -> Any:
        return self._scope(db.query(MemoryChunk)).filter(
            MemoryChunk.kind == MemoryKind.EPISODE.value,
            MemoryChunk.session_id == session_id,
            or_(MemoryChunk.source.is_(None), MemoryChunk.source != SUMMARY_SOURCE),
        )

    def recent_episodes(self, session_id: Optional[str], limit: int = RECENT_TURNS) -> List[MemoryHit]:
        """
        The last runs of a session (their episodes), oldest first: what was
        just asked and answered.
        """
        if not session_id or limit <= 0:
            return []

        with self._session() as db:
            rows = self._episodes(db, session_id).order_by(MemoryChunk.created_at.desc()).limit(limit * 4).all()

            latest: List[MemoryChunk] = []
            runs: set[str] = set()
            for row in rows:
                run = row.run_id or row.id
                if run in runs:
                    continue
                runs.add(run)
                latest.append(row)
                if len(latest) >= limit:
                    break

            return [self._hit(row) for row in reversed(latest)]

    def condense_session(self, session_id: Optional[str], compact: bool = False) -> int:
        """
        Past SUMMARY_AFTER runs in a session, its oldest SUMMARY_BATCH runs
        become one summary memory ("- task -> result" per run) and their
        episodes are removed. With `compact` (a run filled its context
        window, ADR-087), every run but the newest RECENT_TURNS is
        summarized at once. Returns the number of runs summarized.
        """
        if not session_id:
            return 0

        with self._session() as db:
            rows = self._episodes(db, session_id).order_by(MemoryChunk.created_at.asc()).all()

            runs: Dict[str, List[MemoryChunk]] = {}
            for row in rows:
                runs.setdefault(row.run_id or row.id, []).append(row)

            if compact:
                if len(runs) <= RECENT_TURNS:
                    return 0
                batch = list(runs.values())[: len(runs) - RECENT_TURNS]
            elif len(runs) <= SUMMARY_AFTER:
                return 0
            else:
                batch = list(runs.values())[:SUMMARY_BATCH]
            lines = [_summary_line(" ".join(row.content for row in chunks)) for chunks in batch]
            first = batch[0][0].created_at
            last = batch[-1][-1].created_at
            span = f"{first:%Y-%m-%d} – {last:%Y-%m-%d}" if first and last else ""
            summary = f"Summary of {len(batch)} earlier exchanges ({span}):\n" + "\n".join(lines)
            # One untrusted run makes the whole summary untrusted.
            trusted = all(row.trusted for chunks in batch for row in chunks)

            for chunks in batch:
                for row in chunks:
                    db.delete(row)
            db.commit()

        self.add(summary, MemoryKind.EPISODE, trusted=trusted, source=SUMMARY_SOURCE, session_id=session_id)
        return len(batch)

    def preferences(self, limit: int = 50) -> List[MemoryHit]:
        """
        Trusted user preferences and rules, newest first (Project level, L2).
        """
        return self.list(kinds=DIRECTIVE_KINDS, trusted_only=True, limit=limit)

    def similar(self, content: str, kind: MemoryKind | str, limit: int = 3) -> List[MemoryHit]:
        """
        Memories of the same kind that may say the same thing differently
        (Z7, ADR-072): most of the shorter one's stemmed terms, at least
        two, appear in both; for memories of one or two terms, half of them.
        A memory with the same text is not listed.
        """
        new_terms = set(stemmed_terms(query_terms(content)))
        if not new_terms:
            return []
        normalized = " ".join(content.lower().split())
        scored: List[Tuple[float, MemoryHit]] = []
        for hit in self.list(kinds=[MemoryKind(kind).value], limit=SIMILAR_SCAN_LIMIT):
            if " ".join(hit.content.lower().split()) == normalized:
                continue
            old_terms = set(stemmed_terms(query_terms(hit.content)))
            shared = len(new_terms & old_terms)
            shorter = max(1, min(len(new_terms), len(old_terms)))
            overlap = shared / shorter
            # Short memories ("Answer in Italian") differ in one word.
            needed = (1, 0.5) if shorter <= 2 else (2, SIMILAR_OVERLAP)
            if shared >= needed[0] and overlap >= needed[1]:
                scored.append((overlap, hit))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [hit for _, hit in scored[:limit]]

    def search(
        self, query: str, limit: int = 8, candidates: int = DEFAULT_CANDIDATES, exclude_kinds: Sequence[str] = ()
    ) -> List[MemoryHit]:
        """
        Hybrid retrieval: lexical and vector rankings fused with RRF.
        """
        if not query or not query.strip() or limit <= 0:
            return []

        terms = query_terms(query)
        vector, embedder_name = self._embed(query)

        with self._session() as db:
            base = self._scope(db.query(MemoryChunk))

            if exclude_kinds:
                base = base.filter(MemoryChunk.kind.notin_(list(exclude_kinds)))

            if db.get_bind().dialect.name == "postgresql":
                lexical, semantic = self._rank_postgres(base, terms, vector, embedder_name, candidates)
            else:
                lexical, semantic = self._rank_python(base, terms, vector, embedder_name, candidates)

            fused = rrf_fuse([lexical, semantic])[:limit]

            if not fused:
                return []

            rows = {
                row.id: row
                for row in db.query(MemoryChunk).filter(MemoryChunk.id.in_([doc_id for doc_id, _ in fused])).all()
            }

            return [self._hit(rows[doc_id], score) for doc_id, score in fused if doc_id in rows]

    @staticmethod
    def _rank_postgres(
        base: Any, terms: List[str], vector: Optional[List[float]], embedder_name: Optional[str], candidates: int
    ) -> Tuple[List[str], List[str]]:
        lexical: List[str] = []
        semantic: List[str] = []

        if terms:
            document = memory_tsvector(MemoryChunk.content)
            ts_query = func.to_tsquery(literal_column("'simple'::regconfig"), ts_query_text(terms))
            lexical = [
                row.id
                for row in base.with_entities(MemoryChunk.id)
                .filter(document.op("@@")(ts_query))
                .order_by(func.ts_rank_cd(document, ts_query).desc(), MemoryChunk.created_at.desc())
                .limit(candidates)
                .all()
            ]

        if vector is not None:
            distance = MemoryChunk.embedding.cosine_distance(vector)
            semantic = [
                row.id
                for row in base.with_entities(MemoryChunk.id)
                .filter(
                    MemoryChunk.embedder == embedder_name,
                    MemoryChunk.embedding.isnot(None),
                    distance <= 1.0 - _min_similarity(),
                )
                .order_by(distance)
                .limit(candidates)
                .all()
            ]

        return lexical, semantic

    @staticmethod
    def _rank_python(
        base: Any, terms: List[str], vector: Optional[List[float]], embedder_name: Optional[str], candidates: int
    ) -> Tuple[List[str], List[str]]:
        rows = base.order_by(MemoryChunk.created_at.desc()).limit(FALLBACK_SCAN_LIMIT).all()

        lexical_scores = bm25_scores(
            stemmed_terms(terms),
            {row.id: [stem(token) for token in _QUERY_TERM_PATTERN.findall(row.content.lower())] for row in rows},
        )
        lexical = sorted(lexical_scores, key=lambda key: lexical_scores[key], reverse=True)[:candidates]

        semantic: List[str] = []

        if vector is not None:
            minimum = _min_similarity()
            similarities: Dict[str, float] = {}

            for row in rows:
                if row.embedder != embedder_name or row.embedding is None:
                    continue

                similarity = cosine_similarity(vector, [float(component) for component in row.embedding])

                if similarity >= minimum:
                    similarities[row.id] = similarity

            semantic = sorted(similarities, key=lambda key: similarities[key], reverse=True)[:candidates]

        return lexical, semantic


__all__ = [
    "CHUNK_MAX_CHARS",
    "CHUNK_OVERLAP",
    "DIRECTIVE_KINDS",
    "MemoryHit",
    "MemoryKind",
    "MemoryStore",
    "bm25_scores",
    "chunk_text",
    "content_hash",
    "memory_enabled",
    "min_similarity",
    "query_terms",
    "rrf_fuse",
    "stem",
    "stemmed_terms",
    "ts_query_text",
]

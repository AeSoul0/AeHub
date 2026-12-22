"""
@file backend/app/memory/retrieval.py
@description The pieces of long-term memory (roadmap M6) that need no
database: its kinds and hits, the switches read from the Control Plane,
chunking, query terms and stemming, Okapi BM25, Reciprocal Rank Fusion,
the content hash and the line of a session summary. MemoryStore
(store.py) builds on them; store.py re-exports them.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from threading import Lock
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from app.core.runtime_config import config_value

logger = logging.getLogger(__name__)

RRF_K = 60
DEFAULT_CANDIDATES = 20
DEFAULT_MIN_SIMILARITY = 0.25
CHUNK_MAX_CHARS = 1200
CHUNK_OVERLAP = 150
MAX_QUERY_TERMS = 32
# Rows scanned by the Python ranking path (non-PostgreSQL databases).
FALLBACK_SCAN_LIMIT = 2000
# Long conversations (N3): past SUMMARY_AFTER runs kept one by one in a
# session, the oldest SUMMARY_BATCH become one summary, built from their
# own text (no model call, no cost); the newest RECENT_TURNS go into every
# run of the session, so a follow-up ("e domani?") knows what came before.
# A run that filled AEHUB_CONTEXT_COMPACT_AT of its model's window compacts
# at once: every run but the newest RECENT_TURNS (ADR-087).
SUMMARY_AFTER = 30
SUMMARY_BATCH = 15
SUMMARY_SOURCE = "summary"
RECENT_TURNS = 3
_SUMMARY_TASK_CHARS = 120
_SUMMARY_RESULT_CHARS = 200

_QUERY_TERM_PATTERN = re.compile(r"[^\W_]+", re.UNICODE)

# Function words that would match almost every chunk (English and Italian).
STOPWORDS = frozenset(
    """
    the and for are but not you all any can her was one our out has have
    had his how its who did get may him she too use that this with from
    they will would there their what when which while into than then them
    these those been being about after before over under also just only
    some such very your yours more most other each should could does doing
    please
    che non per una del della delle dei degli con sono come anche nel nella
    nelle negli alla alle agli dal dalla dai questo questa questi queste
    quello quella quelli quelle loro suo sua suoi sue mio mia miei mie tuo
    tua tuoi tue cosa essere stato stata hanno abbiamo avete fare fatto
    più piu già gia ancora molto poco tutto tutti tutte dove quando quale
    """.split()
)


def _summary_line(episode: str) -> str:
    """One run of a summary: "- <task> -> <result>", each cut short, on one line."""
    task, _, result = episode.partition("\nResult:")
    task = " ".join(task.removeprefix("Task:").split())
    result = " ".join(result.split())

    def cut(text: str, size: int) -> str:
        return text if len(text) <= size else text[: size - 1].rstrip() + "…"

    return f"- {cut(task, _SUMMARY_TASK_CHARS)} -> {cut(result, _SUMMARY_RESULT_CHARS) or '(no result)'}"


class MemoryKind(str, Enum):
    FACT = "fact"
    PREFERENCE = "preference"
    RULE = "rule"
    EPISODE = "episode"


# Kinds that shape behaviour: injected at the Project level (L2), and only
# when trusted.
DIRECTIVE_KINDS = (MemoryKind.PREFERENCE.value, MemoryKind.RULE.value)


@dataclass(frozen=True)
class MemoryHit:
    id: str
    kind: str
    content: str
    trusted: bool
    session_id: Optional[str]
    created_at: Optional[datetime]
    score: float = 0.0
    source: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "content": self.content,
            "trusted": self.trusted,
            "session_id": self.session_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "score": self.score,
            "source": self.source,
        }


def memory_enabled() -> bool:
    """
    Long-term memory (indexing and recall) is on unless AEHUB_MEMORY_ENABLED
    is 0/false/off (Control Plane, then environment).
    """
    return (config_value("AEHUB_MEMORY_ENABLED", "1") or "1").strip().lower() not in {"0", "false", "off", "no"}


def min_similarity() -> float:
    return _min_similarity()


def _min_similarity() -> float:
    try:
        return float(config_value("AEHUB_MEMORY_MIN_SIMILARITY", str(DEFAULT_MIN_SIMILARITY)) or DEFAULT_MIN_SIMILARITY)
    except ValueError:
        return DEFAULT_MIN_SIMILARITY


# PURE HELPERS


def chunk_text(text: str, max_chars: int = CHUNK_MAX_CHARS, overlap: int = CHUNK_OVERLAP) -> List[str]:
    """
    Split text into retrievable units of at most max_chars, preferring
    paragraph, then sentence, then word boundaries, with a small overlap so a
    fact cut at a boundary survives in one of the two chunks.
    """
    text = text.strip()

    if not text:
        return []

    if len(text) <= max_chars:
        return [text]

    chunks: List[str] = []
    start = 0

    while start < len(text):
        end = min(start + max_chars, len(text))

        if end < len(text):
            window = text[start:end]
            cut = max(window.rfind("\n\n"), window.rfind(". "), window.rfind("\n"))

            if cut < max_chars // 2:
                cut = window.rfind(" ")

            if cut >= max_chars // 2:
                end = start + cut + 1

        chunk = text[start:end].strip()

        if chunk:
            chunks.append(chunk)

        if end >= len(text):
            break

        start = max(end - overlap, start + 1)

    return chunks


def query_terms(text: str) -> List[str]:
    """
    Distinct lexical query terms: alphanumeric, at least 3 characters, no
    stopwords. Safe to join into a to_tsquery expression.
    """
    terms: List[str] = []

    for token in _QUERY_TERM_PATTERN.findall(text.lower()):
        if len(token) < 3 or token in STOPWORDS or token in terms:
            continue

        terms.append(token)

        if len(terms) >= MAX_QUERY_TERMS:
            break

    return terms


STEM_LENGTH = 5
# Two memories of a kind are similar when this share of the shorter one's
# terms are in both (Z7, ADR-072); the newest SIMILAR_SCAN_LIMIT are compared.
SIMILAR_OVERLAP = 0.6
SIMILAR_SCAN_LIMIT = 500


def stem(token: str) -> str:
    """
    A light stem shared by every lexical ranking (Z7): words of 6 letters or
    more keep their first 5, so "rimborso", "rimborsano" and "rimborsi", or
    "visita" and "visite", match each other. Shorter words stay whole.
    """
    return token[:STEM_LENGTH] if len(token) > STEM_LENGTH else token


def stemmed_terms(terms: Sequence[str]) -> List[str]:
    """The distinct stems of query terms, in order."""
    return list(dict.fromkeys(stem(term) for term in terms))


def ts_query_text(terms: Sequence[str]) -> str:
    """
    The to_tsquery expression of query terms, matching as stem() does: a
    stem of STEM_LENGTH letters matches every word that starts with it.
    """
    return " | ".join(f"{term}:*" if len(term) == STEM_LENGTH else term for term in stemmed_terms(terms))


def bm25_scores(
    terms: Sequence[str], documents: Dict[str, List[str]], k1: float = 1.2, b: float = 0.75
) -> Dict[str, float]:
    """
    Okapi BM25 of each tokenized document for the query terms. Documents
    that match no term are left out.
    """
    if not terms or not documents:
        return {}

    count = len(documents)
    average_length = sum(len(tokens) for tokens in documents.values()) / count or 1.0
    frequencies = {doc_id: Counter(tokens) for doc_id, tokens in documents.items()}
    document_frequency = {term: sum(1 for counts in frequencies.values() if term in counts) for term in terms}

    scores: Dict[str, float] = {}

    for doc_id, counts in frequencies.items():
        length = len(documents[doc_id])
        score = 0.0

        for term in terms:
            tf = counts.get(term, 0)

            if not tf:
                continue

            df = document_frequency[term]
            idf = math.log(1 + (count - df + 0.5) / (df + 0.5))
            score += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * length / average_length))

        if score > 0:
            scores[doc_id] = score

    return scores


def rrf_fuse(rankings: Iterable[Sequence[str]], k: int = RRF_K) -> List[Tuple[str, float]]:
    """
    Reciprocal Rank Fusion: score(d) = sum over rankings of 1 / (k + rank).
    Ties keep the order of first appearance.
    """
    scores: Dict[str, float] = {}

    for ranking in rankings:
        for rank, doc_id in enumerate(ranking, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank)

    return sorted(scores.items(), key=lambda item: item[1], reverse=True)


def content_hash(kind: str, content: str) -> str:
    return hashlib.sha256(f"{kind}\n{content}".encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class HybridHit:
    """One ranked document from in-memory hybrid (BM25 + semantic) retrieval."""

    id: str
    score: float
    lexical_score: float
    semantic_score: float


def search_terms(
    text: str, *, min_length: int = 3, stopwords: frozenset[str] = STOPWORDS, deduplicate: bool = True
) -> List[str]:
    """
    Stemmed lexical tokens for short queries and small catalogs, keeping
    tokens of at least `min_length` characters outside `stopwords`.
    """
    terms: List[str] = []
    seen: set[str] = set()

    for token in _QUERY_TERM_PATTERN.findall(text.lower()):
        if len(token) < min_length or token in stopwords:
            continue
        stemmed = stem(token)
        if deduplicate:
            if stemmed in seen:
                continue
            seen.add(stemmed)
        terms.append(stemmed)
        if deduplicate and len(terms) >= MAX_QUERY_TERMS:
            break

    return terms


class VectorCache:
    """Thread-safe in-memory cache of document embeddings keyed by (embedder, signature)."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._key: Optional[Tuple[str, str]] = None
        self._vectors: Dict[str, List[float]] = {}

    def vectors(self, documents: Mapping[str, str], signature: str, embedder: Any) -> Dict[str, List[float]]:
        name = str(getattr(embedder, "name", "unknown"))
        cache_key = (name, signature)
        with self._lock:
            if self._key == cache_key:
                return dict(self._vectors)
        computed = {doc_id: list(embedder.embed(body)) for doc_id, body in documents.items()}
        with self._lock:
            self._key = cache_key
            self._vectors = computed
        return dict(computed)


def hybrid_rank(
    query: str,
    documents: Mapping[str, str],
    *,
    min_term_length: int = 3,
    min_similarity: float = DEFAULT_MIN_SIMILARITY,
    hash_min_similarity: Optional[float] = None,
    vectors: Optional[Mapping[str, Sequence[float]]] = None,
    cache: Optional[VectorCache] = None,
    cache_signature: str = "",
    embedder: Optional[Any] = None,
    use_embeddings: bool = True,
    stopwords: frozenset[str] = STOPWORDS,
) -> List[HybridHit]:
    """
    Rank an in-memory catalog by Okapi BM25 and semantic cosine similarity
    fused with Reciprocal Rank Fusion (RRF). Falls back to lexical ranking
    when the embedder is unavailable.
    """
    if not query or not query.strip() or not documents:
        return []

    q_terms = search_terms(query, min_length=min_term_length, stopwords=stopwords, deduplicate=True)
    doc_tokens = {
        doc_id: search_terms(body, min_length=min_term_length, stopwords=stopwords, deduplicate=False)
        for doc_id, body in documents.items()
    }
    lex_scores = bm25_scores(q_terms, doc_tokens)
    lexical = sorted(lex_scores, key=lambda key: lex_scores[key], reverse=True)

    sem_scores: Dict[str, float] = {}
    semantic: List[str] = []
    if use_embeddings:
        try:
            from app.memory.embeddings import cosine_similarity, get_embedder

            active_embedder = embedder if embedder is not None else get_embedder()
            threshold = (
                hash_min_similarity
                if hash_min_similarity is not None and str(getattr(active_embedder, "name", "")) == "hash-v1"
                else min_similarity
            )
            doc_vectors: Optional[Mapping[str, Sequence[float]]] = vectors
            if doc_vectors is None and cache is not None:
                sig = (
                    cache_signature
                    or hashlib.sha256(
                        "|".join(f"{k}={v}" for k, v in sorted(documents.items())).encode("utf-8")
                    ).hexdigest()
                )
                doc_vectors = cache.vectors(documents, sig, active_embedder)
            query_vector = active_embedder.embed(query)
            for doc_id, body in documents.items():
                cached = doc_vectors.get(doc_id) if doc_vectors is not None else None
                doc_vector = list(cached) if cached is not None else active_embedder.embed(body)
                similarity = cosine_similarity(query_vector, doc_vector)
                if similarity >= threshold:
                    sem_scores[doc_id] = similarity
            semantic = sorted(sem_scores, key=lambda key: sem_scores[key], reverse=True)
        except Exception as exc:  # noqa: BLE001 - offline or missing model falls back to lexical BM25
            logger.warning("Hybrid semantic ranking unavailable, using lexical only: %s", exc)

    fused = rrf_fuse([lexical, semantic])
    return [
        HybridHit(
            id=doc_id,
            score=score,
            lexical_score=lex_scores.get(doc_id, 0.0),
            semantic_score=sem_scores.get(doc_id, 0.0),
        )
        for doc_id, score in fused
    ]


__all__ = [
    "DIRECTIVE_KINDS",
    "HybridHit",
    "MemoryHit",
    "MemoryKind",
    "VectorCache",
    "bm25_scores",
    "chunk_text",
    "content_hash",
    "hybrid_rank",
    "memory_enabled",
    "min_similarity",
    "query_terms",
    "rrf_fuse",
    "search_terms",
    "stem",
    "stemmed_terms",
    "ts_query_text",
]

"""
@file backend/app/documents/index.py
@description Index and search the user's documents in the working folder (roadmap M13).

- Sources: text, Markdown, PDF, Word, Excel and PowerPoint files (Z7,
  ADR-070) under the working folder (the first
  root of AEHUB_ALLOWED_DIRS, ./workspace by default) and under the folders
  chosen for the agents (AEHUB_AGENT_FOLDERS, F11; N3). A file of the
  working folder is named by its path inside it, as before; a file of an
  agent folder by its full path, so a citation says where it is. Hidden
  files and folders are skipped, and so is any symlink that leads outside
  its folder; a file reachable from two folders is indexed once.
- Storage: chunks go to memory_chunks with kind "document", trusted=False and
  a dedicated principal, so they share the hybrid retrieval of the long-term
  memory but are never recalled automatically and never become preferences.
  A file is third-party content: whatever it says is data, not instructions.
- Incremental: document_files keeps size, mtime and SHA-256 of each file. A
  sync re-reads only changed files and drops the chunks of deleted ones.
- Citations: every chunk has a location, lines for text ("L12-30") and the
  page for PDF ("p3"). Answers cite it as [doc: path#location], and
  missing_citations() checks that a cited location exists in the index.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.core import db as core_db
from app.core.clock import utc_now
from app.core.guardrails import agent_folders, allowed_directories
from app.core.runtime_config import config_value
from app.core.stopping import check_stop
from app.documents import ocr
from app.documents.citations import SOURCE_PREFIX as SOURCE_PREFIX
from app.documents.citations import citation as citation
from app.documents.citations import find_citations as find_citations
from app.documents.citations import parse_source as parse_source
from app.documents.citations import source as _source
from app.documents.office import OFFICE_SUFFIXES, docx_lines, pptx_slides, xlsx_sheets
from app.domain.models.documents import DocumentFile
from app.domain.models.memory import MemoryChunk
from app.memory.embeddings import Embedder
from app.memory.store import CHUNK_MAX_CHARS, CHUNK_OVERLAP, MemoryStore, chunk_text, content_hash

logger = logging.getLogger(__name__)

DOCUMENT_KIND = "document"
# memory_chunks.principal_id of document chunks: documents belong to the
# working folder, not to one user, and stay out of every user's recall.
DOCUMENTS_PRINCIPAL = "_documents"


SUPPORTED_SUFFIXES = frozenset({".txt", ".md", ".markdown", ".pdf"}) | OFFICE_SUFFIXES
SKIPPED_DIRS = frozenset({"node_modules", "__pycache__", "venv"})
# Raised from 2000 with background indexing (Z7, ADR-069): a walk of 10000
# files is a stat each, under a second; the indexing itself runs in the
# background with its progress on the DOCUMENTI page.
MAX_FILES = 10000
MAX_CHUNKS_PER_FILE = 400
DEFAULT_MAX_FILE_MB = 5.0
SEARCH_LIMIT = 5

# One sync at a time per process: a search and a reindex from the API would
# otherwise insert the same chunks twice.
_SYNC_LOCK = threading.Lock()


def max_file_bytes() -> int:
    try:
        megabytes = float(config_value("AEHUB_DOCUMENTS_MAX_FILE_MB", str(DEFAULT_MAX_FILE_MB)) or DEFAULT_MAX_FILE_MB)
    except ValueError:
        megabytes = DEFAULT_MAX_FILE_MB

    return int(max(megabytes, 0.0) * 1024 * 1024)


def documents_root() -> Path:
    """
    The working folder: the first root that file tools may touch.
    """
    return allowed_directories()[0]


def document_folders() -> List[Path]:
    """
    The folders indexed besides the working folder: those chosen for the
    agents (F11), without the ones inside the working folder (already there).
    """
    working = documents_root()
    folders: List[Path] = []
    for folder in agent_folders():
        if folder == working or folder.is_relative_to(working) or folder in folders:
            continue
        folders.append(folder)
    return folders


# PURE HELPERS


def chunk_lines(
    text: str, max_chars: int = CHUNK_MAX_CHARS, overlap: int = CHUNK_OVERLAP
) -> List[Tuple[int, int, str]]:
    """
    Split text into (first_line, last_line, chunk) of at most max_chars,
    cutting only between lines, with up to `overlap` characters of trailing
    lines repeated at the start of the next chunk. A single line longer than
    max_chars is split on its own, every piece keeping its line number.
    """
    chunks: List[Tuple[int, int, str]] = []
    current: List[Tuple[int, str]] = []
    size = 0

    def flush() -> None:
        lines = list(current)

        while lines and not lines[0][1].strip():
            lines.pop(0)

        while lines and not lines[-1][1].strip():
            lines.pop()

        if lines:
            chunks.append((lines[0][0], lines[-1][0], "\n".join(line for _, line in lines)))

    for number, line in enumerate(text.splitlines(), start=1):
        if len(line) > max_chars:
            flush()
            current, size = [], 0

            for piece in chunk_text(line, max_chars, overlap):
                chunks.append((number, number, piece))

            continue

        if current and size + len(line) + 1 > max_chars:
            flush()
            carried: List[Tuple[int, str]] = []
            carried_size = 0

            for item in reversed(current):
                if carried_size + len(item[1]) + 1 > overlap:
                    break

                carried.insert(0, item)
                carried_size += len(item[1]) + 1

            current, size = carried, carried_size

            if size + len(line) + 1 > max_chars:
                current, size = [], 0

        current.append((number, line))
        size += len(line) + 1

    flush()

    return chunks


def extract_chunks(path: str, data: bytes) -> List[Tuple[str, str]]:
    """
    (locator, text) chunks of one file: line ranges for text and Markdown,
    pages for PDF. NUL characters are dropped (PostgreSQL text rejects them).
    """
    if path.lower().endswith(".pdf"):
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))

        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("the PDF is password protected")

        pieces: List[Tuple[str, str]] = []
        # A page that is only pictures is read by OCR when it is on (ADR-071).
        read_pictures = ocr.ocr_ready()

        for number, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").replace("\x00", "")

            if read_pictures and not text.strip():
                check_stop()
                text = ocr.page_text(page)

            for chunk in chunk_text(text):
                pieces.append((f"p{number}", chunk))

        return pieces

    suffix = Path(path).suffix.lower()

    # Word, Excel and PowerPoint (Z7, ADR-070): a document by its lines, a
    # slide or a sheet as a page.
    if suffix == ".docx":
        text = "\n".join(docx_lines(data))
    elif suffix in (".pptx", ".xlsx"):
        pages = (
            pptx_slides(data)
            if suffix == ".pptx"
            else [f"{name}\n{rows}" if name else rows for name, rows in xlsx_sheets(data)]
        )
        return [
            (f"p{number}", chunk)
            for number, page in enumerate(pages, start=1)
            for chunk in chunk_text(page)
            if page.strip()
        ]
    else:
        text = data.decode("utf-8-sig", errors="replace").replace("\x00", "")

    return [(f"L{first}-{last}", chunk) for first, last, chunk in chunk_lines(text)]


def missing_citations(text: str, workspace_id: str, session_factory: Optional[Callable[[], Any]] = None) -> List[str]:
    """
    Citations of a text that point to no indexed location: malformed tags,
    unknown or deleted files, locations the file does not have.
    """
    cited = find_citations(text)

    if not cited:
        return []

    sources = {_source(path, locator) for _, path, locator in cited if path and locator}
    existing: set[str] = set()

    if sources:
        with (session_factory or core_db.SessionLocal)() as db:
            existing = {
                row.source
                for row in db.query(MemoryChunk.source).filter(
                    MemoryChunk.workspace_id == workspace_id,
                    MemoryChunk.principal_id == DOCUMENTS_PRINCIPAL,
                    MemoryChunk.kind == DOCUMENT_KIND,
                    MemoryChunk.source.in_(sorted(sources)),
                )
            }

    return [tag for tag, path, locator in cited if not (path and locator and _source(path, locator) in existing)]


# INDEX


@dataclass(frozen=True)
class DocumentHit:
    path: str
    locator: str
    content: str
    score: float = 0.0

    @property
    def citation(self) -> str:
        return citation(self.path, self.locator)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "locator": self.locator,
            "citation": self.citation,
            "content": self.content,
            "score": self.score,
        }


@dataclass
class SyncReport:
    """
    Outcome of one sync. `pending` counts changed files left for the next
    sync because the time budget ran out.
    """

    root: str = ""
    root_exists: bool = True
    folders: List[str] = field(default_factory=list)
    added: List[str] = field(default_factory=list)
    updated: List[str] = field(default_factory=list)
    removed: List[str] = field(default_factory=list)
    failed: List[Dict[str, str]] = field(default_factory=list)
    unchanged: int = 0
    pending: int = 0
    truncated: bool = False
    # Another sync was running and this one did not wait for it.
    busy: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "root": self.root,
            "root_exists": self.root_exists,
            "folders": self.folders,
            "added": self.added,
            "updated": self.updated,
            "removed": self.removed,
            "failed": self.failed,
            "unchanged": self.unchanged,
            "pending": self.pending,
            "truncated": self.truncated,
            "busy": self.busy,
        }


class DocumentIndex:
    """
    Document index of the working folder for one workspace.
    """

    def __init__(
        self,
        workspace_id: str,
        root: Optional[Path] = None,
        embedder: Optional[Embedder] = None,
        session_factory: Optional[Callable[[], Any]] = None,
        folders: Optional[List[Path]] = None,
    ) -> None:
        if not workspace_id:
            raise ValueError("workspace_id is required.")

        self.workspace_id = workspace_id
        self.root = Path(root) if root is not None else documents_root()
        # The agents' folders: by default those of the settings, none when
        # the caller names its own root (tests).
        if folders is not None:
            self.folders = [Path(folder) for folder in folders]
        else:
            self.folders = document_folders() if root is None else []
        self._session_factory = session_factory
        self._store = MemoryStore(
            workspace_id=workspace_id,
            principal_id=DOCUMENTS_PRINCIPAL,
            embedder=embedder,
            session_factory=session_factory,
        )

    def _session(self) -> Any:
        return (self._session_factory or core_db.SessionLocal)()

    # ------------------------------------------------------------------ sync

    def _walk(self, report: SyncReport) -> List[Tuple[str, Path]]:
        found: List[Tuple[str, Path]] = []
        seen: set[Path] = set()
        roots = [(self.root, False)] + [(folder, True) for folder in self.folders]

        for folder, absolute in roots:
            if not folder.is_dir():
                continue
            if not self._walk_root(folder.resolve(), absolute, found, seen, report):
                break

        return found

    def _walk_root(
        self, root: Path, absolute: bool, found: List[Tuple[str, Path]], seen: set[Path], report: SyncReport
    ) -> bool:
        """
        The files of one folder, named inside it (the working folder) or by
        their full path (an agent folder). False when the file limit is hit.
        """
        for directory, dirnames, filenames in os.walk(root):
            check_stop()
            dirnames[:] = sorted(name for name in dirnames if not name.startswith(".") and name not in SKIPPED_DIRS)

            for name in sorted(filenames):
                path = Path(directory) / name

                if name.startswith(".") or path.suffix.lower() not in SUPPORTED_SUFFIXES:
                    continue

                try:
                    resolved = path.resolve()
                except OSError:
                    continue

                # A symlink may point anywhere on the host.
                if not resolved.is_relative_to(root) or not resolved.is_file() or resolved in seen:
                    continue

                if len(found) >= MAX_FILES:
                    report.truncated = True
                    return False

                seen.add(resolved)
                name = path.as_posix() if absolute else path.relative_to(root).as_posix()
                found.append((name, path))

        return True

    def _drop_chunks(self, db: Any, path: str) -> None:
        db.query(MemoryChunk).filter(
            MemoryChunk.workspace_id == self.workspace_id,
            MemoryChunk.principal_id == DOCUMENTS_PRINCIPAL,
            MemoryChunk.kind == DOCUMENT_KIND,
            MemoryChunk.source.startswith(f"{SOURCE_PREFIX}{path}#", autoescape=True),
        ).delete(synchronize_session=False)

    def _index_file(
        self,
        db: Any,
        path: str,
        file_path: Path,
        stat: os.stat_result,
        row: Optional[DocumentFile],
        report: SyncReport,
        again: bool = False,
    ) -> None:
        pieces: List[Tuple[str, str]] = []
        error: Optional[str] = None
        digest = ""
        limit = max_file_bytes()

        if stat.st_size > limit:
            error = f"larger than {limit // (1024 * 1024)} MB (AEHUB_DOCUMENTS_MAX_FILE_MB)"
        else:
            try:
                data = file_path.read_bytes()
            except OSError as exc:
                logger.warning("Document %s not readable: %s", path, exc)
                return

            digest = hashlib.sha256(data).hexdigest()

            if row is not None and row.sha256 == digest and not again:
                # Touched but not changed.
                row.mtime = stat.st_mtime
                report.unchanged += 1
                return

            try:
                pieces = extract_chunks(path, data)
            except Exception as exc:  # noqa: BLE001 - an unreadable file is listed with its error
                logger.warning("Document not indexed: %s", exc)
                error = f"could not be read: {exc}"[:500]

            if not pieces and not error and path.lower().endswith(".pdf") and ocr.ocr_ready():
                # Not read again at every sync: a new version of the file is.
                error = "no text found, also with OCR"

            if len(pieces) > MAX_CHUNKS_PER_FILE:
                pieces = pieces[:MAX_CHUNKS_PER_FILE]
                error = f"only the first {MAX_CHUNKS_PER_FILE} parts are searchable"

        self._drop_chunks(db, path)
        now = utc_now()

        for locator, text in pieces:
            # Stopped in the middle of a file: nothing of it is committed.
            check_stop()
            source = _source(path, locator)
            vector, embedder_name = self._store._embed(text)
            db.add(
                MemoryChunk(
                    workspace_id=self.workspace_id,
                    principal_id=DOCUMENTS_PRINCIPAL,
                    kind=DOCUMENT_KIND,
                    content=text,
                    content_hash=content_hash(DOCUMENT_KIND, f"{source}\n{text}"),
                    embedding=vector,
                    embedder=embedder_name,
                    trusted=False,
                    source=source,
                    created_at=now,
                )
            )

        if row is None:
            row = DocumentFile(workspace_id=self.workspace_id, path=path)
            db.add(row)
            report.added.append(path)
        else:
            report.updated.append(path)

        row.sha256 = digest
        row.size = stat.st_size
        row.mtime = stat.st_mtime
        row.chunks = len(pieces)
        row.error = error
        row.indexed_at = now

        if error:
            report.failed.append({"path": path, "error": error})

    def sync(
        self,
        budget_seconds: Optional[float] = None,
        progress: Optional[Callable[[int, int, str], None]] = None,
        cancel: Optional[threading.Event] = None,
        wait: bool = True,
    ) -> SyncReport:
        """
        Bring the index in line with the folder. With a budget, changed files
        left over when it runs out are counted as pending; the next sync picks
        them up. Every file is committed on its own.

        Background indexing (Z7, ADR-069): `progress(done, total, path)` is
        called before each file; once `cancel` is set the files left count as
        pending. With `wait=False` a sync already running elsewhere is not
        waited for: the report says `busy` and nothing is indexed.
        """
        report = SyncReport(root=str(self.root), folders=[str(folder) for folder in self.folders])

        if not self.root.is_dir():
            report.root_exists = False
            if not any(folder.is_dir() for folder in self.folders):
                return report

        deadline = time.monotonic() + budget_seconds if budget_seconds is not None else None

        if not _SYNC_LOCK.acquire(blocking=wait):
            report.busy = True
            return report

        try:
            return self._sync_locked(report, deadline, progress, cancel)
        finally:
            _SYNC_LOCK.release()

    def _sync_locked(
        self,
        report: SyncReport,
        deadline: Optional[float],
        progress: Optional[Callable[[int, int, str], None]],
        cancel: Optional[threading.Event],
    ) -> SyncReport:
        with self._session() as db:
            files = self._walk(report)
            known = {
                row.path: row for row in db.query(DocumentFile).filter(DocumentFile.workspace_id == self.workspace_id)
            }
            seen = set()
            ocr_on = ocr.ocr_ready()

            for done, (path, file_path) in enumerate(files):
                # A stopped run ends here: every file before is committed,
                # this one and the rest wait for the next sync (Z4).
                check_stop()
                seen.add(path)

                if progress is not None:
                    progress(done, len(files), path)

                try:
                    stat = file_path.stat()
                except OSError:
                    continue

                row = known.get(path)

                # A scanned PDF indexed without text is read again once OCR is on.
                unread_scan = (
                    row is not None and not row.chunks and not row.error and path.lower().endswith(".pdf") and ocr_on
                )

                if row is not None and row.size == stat.st_size and row.mtime == stat.st_mtime and not unread_scan:
                    report.unchanged += 1
                    continue

                if (deadline is not None and time.monotonic() > deadline) or (cancel is not None and cancel.is_set()):
                    report.pending += 1
                    continue

                self._index_file(db, path, file_path, stat, row, report, again=unread_scan)
                db.commit()

            for path, row in known.items():
                if path not in seen:
                    self._drop_chunks(db, path)
                    db.delete(row)
                    report.removed.append(path)

            db.commit()

        return report

    # ------------------------------------------------------------------ read

    def search(self, query: str, limit: int = SEARCH_LIMIT) -> List[DocumentHit]:
        hits: List[DocumentHit] = []

        for hit in self._store.search(query, limit=limit):
            path, locator = parse_source(hit.source)

            if path and locator:
                hits.append(DocumentHit(path=path, locator=locator, content=hit.content, score=hit.score))

        return hits

    def passage(self, path: str, locator: str) -> Optional[str]:
        """
        The indexed text a citation points to, None when there is none.
        """
        with self._session() as db:
            row = (
                db.query(MemoryChunk)
                .filter(
                    MemoryChunk.workspace_id == self.workspace_id,
                    MemoryChunk.principal_id == DOCUMENTS_PRINCIPAL,
                    MemoryChunk.source == _source(path, locator),
                )
                .first()
            )

            return row.content if row is not None else None

    def attachment(self, path: str) -> Optional[Tuple[int, List[Tuple[str, str]]]]:
        """The size and indexed text of a selected document in this workspace."""
        with self._session() as db:
            rows = (
                db.query(DocumentFile.size, MemoryChunk.source, MemoryChunk.content)
                .join(MemoryChunk, MemoryChunk.workspace_id == DocumentFile.workspace_id)
                .filter(
                    DocumentFile.workspace_id == self.workspace_id,
                    DocumentFile.path == path,
                    MemoryChunk.principal_id == DOCUMENTS_PRINCIPAL,
                    MemoryChunk.kind == DOCUMENT_KIND,
                    MemoryChunk.source.startswith(_source(path, ""), autoescape=True),
                )
                .order_by(MemoryChunk.id)
                .all()
            )

        parts: List[Tuple[str, str]] = []
        for row in rows:
            source_path, locator = parse_source(row.source)
            if source_path == path and locator:
                parts.append((locator, row.content))
        if not parts:
            return None

        parts.sort(key=lambda part: int(part[0][1:].split("-", 1)[0]))
        return rows[0].size, parts

    def reembed(self) -> int:
        """
        Embed the document chunks again with the current embedder.
        """
        return self._store.reembed()

    def stale_vectors(self) -> int:
        return int(self._store.stats()["stale_vectors"])

    def upload_target(self, filename: str, size: int, replace: bool = False) -> Tuple[str, Path]:
        """
        Where an uploaded file would go: the top of the working folder (F6).
        Only a plain, visible file name with a supported extension, within
        the size limit; an existing file is replaced only when asked. Raises
        ValueError or FileExistsError.
        """
        name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()

        if (
            not name
            or name.startswith(".")
            or len(name) > 255
            or any(char in name for char in '<>:"|?*')
            or any(ord(char) < 32 for char in name)
        ):
            raise ValueError("Use a plain file name.")

        if Path(name).suffix.lower() not in SUPPORTED_SUFFIXES:
            raise ValueError("Only .txt, .md, .markdown, .pdf, .docx, .xlsx and .pptx files are indexed.")

        if size > max_file_bytes():
            raise ValueError("The file is larger than the document size limit.")

        if not self.root.is_dir():
            raise ValueError("The working folder does not exist.")

        target = (self.root / name).resolve()

        if target.parent != self.root.resolve():
            raise ValueError("Use a plain file name.")

        if target.exists() and not replace:
            raise FileExistsError(name)

        return name, target

    def save_upload(self, filename: str, data: bytes, replace: bool = False) -> str:
        """
        Write an uploaded file (see upload_target) and return its index path.
        """
        name, target = self.upload_target(filename, len(data), replace)
        target.write_bytes(data)
        return name

    def files(self) -> List[Dict[str, Any]]:
        with self._session() as db:
            rows = (
                db.query(DocumentFile)
                .filter(DocumentFile.workspace_id == self.workspace_id)
                .order_by(DocumentFile.path)
                .all()
            )

            return [
                {
                    "path": row.path,
                    "size": row.size,
                    "chunks": row.chunks,
                    "error": row.error,
                    "indexed_at": row.indexed_at.isoformat() if row.indexed_at else None,
                }
                for row in rows
            ]


__all__ = [
    "DOCUMENT_KIND",
    "DOCUMENTS_PRINCIPAL",
    "DocumentHit",
    "DocumentIndex",
    "SyncReport",
    "chunk_lines",
    "citation",
    "document_folders",
    "documents_root",
    "extract_chunks",
    "find_citations",
    "max_file_bytes",
    "missing_citations",
    "parse_source",
]

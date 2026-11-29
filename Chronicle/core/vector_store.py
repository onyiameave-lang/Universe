"""
Chronicle.core.vector_store
===========================
Persistent vector store for memory records. (Book II Part III; Book IV Ch VII:
infrastructure is replaceable.)

Real implementation: records + embeddings persist to disk as JSON (atomic
writes), semantic search via numpy when available else correct pure-Python,
constitutional filters (domain, pillar, confidence), and archive-not-delete
(nothing dies without record, Ch VIII). Swap for Chroma/FAISS/pgvector later
without touching callers.

FIX-VS-V8-01: Windows-safe atomic write (os.replace with shutil.move fallback).
FIX-HYBRID-01: hybrid_retriever observer — notified on add/update so SBERT
               cache stays consistent with the live record corpus.
"""
from __future__ import annotations

import json
import errno
import logging
import os
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from core.embeddings import cosine_similarity  # type: ignore
from core.memory_record import MemoryRecord      # type: ignore

log = logging.getLogger("chronicle.vector_store")

_PATH_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: Dict[str, Any] = {}


def _thread_lock_for(path: Path) -> Any:
    """Share one thread lock between store instances targeting the same file."""
    key = os.path.normcase(str(path.resolve()))
    with _PATH_LOCKS_GUARD:
        lock = _PATH_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _PATH_LOCKS[key] = lock
        return lock

try:
    import numpy as _np
    _HAS_NUMPY = True
except Exception:
    _np = None
    _HAS_NUMPY = False


class VectorStore:
    def __init__(self, storage_dir: Optional[str] = None):
        if storage_dir is None:
            storage_dir = str(Path(__file__).resolve().parents[1] / "memory" / "store")
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._path = self.storage_dir / "records.json"
        self._process_lock_path = self.storage_dir / "records.lock"
        self._thread_process_lock = _thread_lock_for(self._process_lock_path)
        try:
            self._process_lock_timeout_sec = max(
                1.0, float(os.getenv("CHRONICLE_FILE_LOCK_TIMEOUT_SEC", "120"))
            )
        except (TypeError, ValueError):
            self._process_lock_timeout_sec = 120.0
        self._lock = threading.RLock()
        self._records: Dict[str, MemoryRecord] = {}
        self._matrix = None
        self._matrix_ids: List[str] = []
        self._dirty = True
        # FIX-HYBRID-01: optional callback invoked after add/update so
        # RetrievalEngine can refresh the HybridRetriever corpus.
        # Set by RetrievalEngine after construction; never called in __init__.
        self._hybrid_notify: Optional[Callable[[], None]] = None
        self._load()

    def _load(self) -> None:
        with self._process_lock():
            if not self._path.exists():
                return
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                if not isinstance(raw, list):
                    raise ValueError("records.json must contain a JSON list")
                for item in raw:
                    rec = MemoryRecord.from_dict(item)
                    self._records[rec.memory_id] = rec
                self._dirty = True
            except (OSError, ValueError, TypeError, KeyError) as exc:
                backup = self._quarantine_corrupt_file()
                log.error(
                    "Chronicle records file is unreadable (%s); preserved as %s",
                    exc, backup, exc_info=True,
                )
            except Exception as exc:
                backup = self._quarantine_corrupt_file()
                log.error(
                    "Chronicle records file failed to load (%s); preserved as %s",
                    exc, backup, exc_info=True,
                )

    def _quarantine_corrupt_file(self) -> Optional[Path]:
        if not self._path.exists():
            return None
        backup = self.storage_dir / (
            f"records.corrupt.{time.time_ns()}.{uuid.uuid4().hex}.json"
        )
        os.replace(self._path, backup)
        return backup

    @contextmanager
    def _process_lock(self) -> Iterator[None]:
        """Serialize store load/merge/write across threads and processes."""
        with self._thread_process_lock:
            with self._process_lock_path.open("a+b") as handle:
                if os.name == "nt":
                    import msvcrt

                    handle.seek(0, os.SEEK_END)
                    if handle.tell() == 0:
                        handle.write(b"\0")
                        handle.flush()
                    deadline = time.monotonic() + self._process_lock_timeout_sec
                    retry = 0
                    while True:
                        handle.seek(0)
                        try:
                            # LK_LOCK gives up after ten fixed one-second
                            # attempts. Poll nonblocking so busy Chronicle
                            # writers can use a configurable wait instead.
                            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                            break
                        except OSError as exc:
                            contention_errors = {
                                errno.EACCES,
                                getattr(errno, "EAGAIN", 11),
                                getattr(errno, "EDEADLK", 36),
                            }
                            if exc.errno not in contention_errors:
                                raise
                            remaining = deadline - time.monotonic()
                            if remaining <= 0:
                                raise TimeoutError(
                                    "Timed out waiting for Chronicle records lock "
                                    f"after {self._process_lock_timeout_sec:.1f}s."
                                ) from exc
                            time.sleep(min(0.05 * (2 ** min(retry, 3)), 0.4, remaining))
                            retry += 1
                    try:
                        yield
                    finally:
                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                    try:
                        yield
                    finally:
                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def _persist(self) -> None:
        """Merge and atomically persist without shared-temp or cross-process races."""
        with self._lock, self._process_lock():
            merged = dict(self._records)
            if self._path.exists():
                try:
                    raw = json.loads(self._path.read_text(encoding="utf-8"))
                    if not isinstance(raw, list):
                        raise ValueError("records.json must contain a JSON list")
                    for item in raw:
                        disk_rec = MemoryRecord.from_dict(item)
                        current = merged.get(disk_rec.memory_id)
                        if current is None:
                            merged[disk_rec.memory_id] = disk_rec
                            continue
                        disk_updated = getattr(disk_rec, "updated_at", 0) or 0
                        current_updated = getattr(current, "updated_at", 0) or 0
                        if disk_updated > current_updated:
                            merged[disk_rec.memory_id] = disk_rec
                except (OSError, ValueError, TypeError, KeyError) as exc:
                    backup = self._quarantine_corrupt_file()
                    log.error(
                        "could not merge existing records.json (%s); preserved as %s",
                        exc, backup, exc_info=True,
                    )

            tmp = self._path.with_name(
                f".{self._path.name}.{uuid.uuid4().hex}.tmp"
            )
            try:
                with tmp.open("x", encoding="utf-8", newline="\n") as handle:
                    json.dump(
                        [record.to_dict(include_embedding=True)
                         for record in merged.values()],
                        handle,
                        separators=(",", ":"),
                    )
                    handle.flush()
                    os.fsync(handle.fileno())

                for attempt in range(3):
                    try:
                        os.replace(tmp, self._path)
                        break
                    except OSError:
                        if attempt == 2:
                            raise
                        time.sleep(0.05 * (attempt + 1))
            finally:
                tmp.unlink(missing_ok=True)
            self._records = merged

    def _notify_hybrid(self) -> None:
        """FIX-HYBRID-01: Notify HybridRetriever that records changed."""
        if self._hybrid_notify is not None:
            try:
                self._hybrid_notify()
            except Exception:
                pass

    def add(self, record: MemoryRecord) -> MemoryRecord:
        with self._lock:
            record.compute_confidence()
            self._records[record.memory_id] = record
            self._dirty = True
            self._persist()
        self._notify_hybrid()  # FIX-HYBRID-01: outside lock to avoid deadlock
        return record

    def get(self, memory_id: str) -> Optional[MemoryRecord]:
        with self._lock:
            return self._records.get(memory_id)

    def update(self, record: MemoryRecord) -> None:
        with self._lock:
            record.version += 1
            record.compute_confidence()
            self._records[record.memory_id] = record
            self._dirty = True
            self._persist()
        self._notify_hybrid()  # FIX-HYBRID-01: outside lock to avoid deadlock

    def update_many(self, records: List[MemoryRecord], *,
                    notify_hybrid: bool = True) -> None:
        """Persist related record updates in one write and one index refresh."""
        if not records:
            return
        with self._lock:
            for record in records:
                record.version += 1
                record.compute_confidence()
                self._records[record.memory_id] = record
            self._dirty = True
            self._persist()
        if notify_hybrid:
            self._notify_hybrid()

    def archive(self, memory_id: str) -> bool:
        with self._lock:
            rec = self._records.get(memory_id)
            if not rec:
                return False
            rec.archived = True
            rec.updated_at = time.time()
            self._dirty = True
            self._persist()
        self._notify_hybrid()  # FIX-HYBRID-01
        return True

    def all(self, include_archived: bool = False) -> List[MemoryRecord]:
        with self._lock:
            return [r for r in self._records.values() if include_archived or not r.archived]

    def _rebuild_matrix(self) -> None:
        active = [(mid, r) for mid, r in self._records.items() if not r.archived and r.embedding]
        self._matrix_ids = [mid for mid, _ in active]
        self._matrix = _np.array([r.embedding for _, r in active], dtype=float) if (_HAS_NUMPY and active) else None
        self._dirty = False

    def search(self, query_embedding: List[float], top_k: int = 5,
               domain: Optional[str] = None, pillar: Optional[str] = None,
               min_confidence: float = 0.0) -> List[Tuple[MemoryRecord, float]]:
        with self._lock:
            if self._dirty:
                self._rebuild_matrix()
            candidates = [(mid, self._records[mid]) for mid in self._matrix_ids
                         if (domain is None or self._records[mid].domain == domain)
                         and (pillar is None or self._records[mid].pillar.value == pillar)
                         and self._records[mid].confidence >= min_confidence]
            if not candidates:
                return []
            scored: List[Tuple[MemoryRecord, float]] = []
            if _HAS_NUMPY and self._matrix is not None:
                q = _np.array(query_embedding, dtype=float)
                qn = q / (_np.linalg.norm(q) or 1.0)
                id_to_row = {mid: i for i, mid in enumerate(self._matrix_ids)}
                for mid, rec in candidates:
                    row = self._matrix[id_to_row[mid]]
                    rn = row / (_np.linalg.norm(row) or 1.0)
                    scored.append((rec, float(qn.dot(rn))))
            else:
                for _, rec in candidates:
                    scored.append((rec, cosine_similarity(query_embedding, rec.embedding)))
            scored.sort(key=lambda x: x[1], reverse=True)
            return scored[:top_k]

    def keyword_search(self, terms: List[str], top_k: int = 5) -> List[MemoryRecord]:
        terms_low = [t.lower() for t in terms]
        results = []
        for rec in self.all():
            text = f"{rec.summary} {rec.content} {' '.join(rec.tags)}".lower()
            score = sum(text.count(t) for t in terms_low)
            if score > 0:
                results.append((rec, score))
        results.sort(key=lambda x: x[1], reverse=True)
        return [r for r, _ in results[:top_k]]

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            by_pillar: Dict[str, int] = {}
            by_domain: Dict[str, int] = {}
            for r in self._records.values():
                if r.archived:
                    continue
                by_pillar[r.pillar.value] = by_pillar.get(r.pillar.value, 0) + 1
                by_domain[r.domain] = by_domain.get(r.domain, 0) + 1
            active = [r for r in self._records.values() if not r.archived]
            avg_conf = sum(r.confidence for r in active) / len(active) if active else 0.0
            return {"total_records": len(self._records), "active": len(active),
                   "archived": sum(1 for r in self._records.values() if r.archived),
                   "by_pillar": by_pillar, "by_domain": by_domain,
                   "avg_confidence": round(avg_conf, 3),
                   "backend": "numpy" if _HAS_NUMPY else "pure-python"}

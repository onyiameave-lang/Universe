"""Veraxis Durable Task & Lineage Store.

Persists task records in Chronicle (`veraxis-task-{task_id}`) and local
durable storage (`Veraxis/memory/tasks.json`), maintaining the exact event
lineage required by Forge (`review_veraxis_validation`, `record_veraxis_outcome`,
`compare_veraxis_policies`) and Aegis (`review_veraxis_patch`):
  - `patch_proposal_recorded`
  - `patch_applied_in_worktree`
  - `human_release_decision_accepted` / `human_release_decision_rejected`
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import threading
from typing import Any, Dict, List, Mapping, Optional, Sequence
import uuid

from Veraxis.core.contracts import (
    DEFAULT_POLICY_VERSION,
    TASK_RECORD_SCHEMA_V1,
    normalize_relative_path,
    resolve_base_commit,
    validate_task_id,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class LocalChronicleAdapter:
    """In-process + file-backed Chronicle adapter implementing `get_memory` and `store_memory`
    matching ChronicleAgent's exact contract when a live ChronicleAgent is not injected.
    """

    def __init__(self, store_file: Path) -> None:
        self.store_file = store_file
        self.store_file.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._records: Dict[str, Dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if not self.store_file.exists():
            return
        try:
            raw = json.loads(self.store_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._records = raw
        except Exception:
            self._records = {}

    def _flush(self) -> None:
        tmp = self.store_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._records, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(self.store_file)

    def get_memory(self, memory_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            rec = self._records.get(str(memory_id))
            return json.loads(json.dumps(rec)) if rec is not None else None

    def retrieve(self, memory_id: str) -> Optional[Dict[str, Any]]:
        return self.get_memory(memory_id)

    def store_memory(
        self,
        *,
        content: Any,
        pillar: str = "episodic",
        domain: str = "software_engineering",
        summary: str = "",
        source_repository: str = "Veraxis",
        source_agent: str = "coding_agent",
        tags: Optional[List[str]] = None,
        autolink: bool = False,
        memory_id: Optional[str] = None,
        **_kwargs: Any,
    ) -> Dict[str, Any]:
        mid = str(memory_id or f"veraxis-mem-{uuid.uuid4().hex}")
        record = {
            "memory_id": mid,
            "content": content,
            "pillar": pillar,
            "domain": domain,
            "summary": summary,
            "source_repository": source_repository,
            "source_agent": source_agent,
            "tags": list(tags or []),
            "updated_at": _utc_now(),
        }
        with self._lock:
            self._records[mid] = record
            self._flush()
        return {"status": "complete", "memory_id": mid}

    def store(self, record: Mapping[str, Any]) -> Dict[str, Any]:
        mid = str(record.get("memory_id") or f"veraxis-mem-{uuid.uuid4().hex}")
        content = record.get("content", dict(record))
        return self.store_memory(
            content=content,
            memory_id=mid,
            summary=str(record.get("summary") or record.get("objective") or ""),
        )

    def search(self, query: str = "", limit: int = 50) -> List[Dict[str, Any]]:
        q = (query or "").lower()
        with self._lock:
            out: List[Dict[str, Any]] = []
            for rec in self._records.values():
                if not q or q in json.dumps(rec).lower():
                    content = rec.get("content")
                    if isinstance(content, str):
                        try:
                            parsed = json.loads(content)
                            if isinstance(parsed, dict):
                                out.append(parsed)
                                continue
                        except Exception:
                            pass
                    out.append(dict(rec))
            return out[:limit]


class VeraxisTaskStore:
    """Thread-safe durable task store backed by Chronicle and local JSON storage."""

    def __init__(
        self,
        chronicle_client: Optional[Any] = None,
        storage_dir: Optional[Path] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.repo_root = Path(__file__).resolve().parents[2]
        self.storage_dir = storage_dir or (self.repo_root / "Veraxis" / "memory")
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.tasks_file = self.storage_dir / "tasks.json"
        self.chronicle_adapter = LocalChronicleAdapter(self.storage_dir / "chronicle_veraxis_store.json")
        self.chronicle_client = chronicle_client or self.chronicle_adapter
        self._tasks: Dict[str, Dict[str, Any]] = {}
        self._load_local()

    def get_chronicle_bridge(self) -> Any:
        """Return a Chronicle object guaranteed to provide `get_memory` and `store_memory`."""
        if (
            self.chronicle_client is not None
            and hasattr(self.chronicle_client, "get_memory")
            and hasattr(self.chronicle_client, "store_memory")
        ):
            return self.chronicle_client
        return self.chronicle_adapter

    def _load_local(self) -> None:
        with self._lock:
            if not self.tasks_file.exists():
                self._tasks = {}
                return
            try:
                raw = json.loads(self.tasks_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._tasks = raw
                else:
                    self._tasks = {}
            except Exception:
                self._tasks = {}

    def _save_local(self) -> None:
        with self._lock:
            tmp_path = self.tasks_file.with_suffix(".tmp")
            tmp_path.write_text(
                json.dumps(self._tasks, indent=2, sort_keys=True, ensure_ascii=False),
                encoding="utf-8",
            )
            tmp_path.replace(self.tasks_file)

    def _sync_to_chronicle(self, task_record: Dict[str, Any]) -> None:
        task_id = task_record["task_id"]
        memory_id = f"veraxis-task-{task_id}"
        serialized = json.dumps(task_record, sort_keys=True, ensure_ascii=False, separators=(",", ":"))

        # Always keep local adapter updated so paired evaluation lookups work seamlessly
        self.chronicle_adapter.store_memory(
            content=serialized,
            pillar="episodic",
            domain="software_engineering",
            summary=f"Veraxis task {task_id} ({task_record.get('state')})",
            source_repository="Veraxis",
            source_agent="coding_agent",
            tags=["veraxis", "coding_agent_task", task_id, str(task_record.get("state") or "")],
            autolink=False,
            memory_id=memory_id,
        )

        if self.chronicle_client is not None and self.chronicle_client is not self.chronicle_adapter:
            try:
                if hasattr(self.chronicle_client, "store_memory"):
                    # If ChronicleAgent stores immutable memory_id entries, update in place if _memory_store exists
                    if hasattr(self.chronicle_client, "_memory_store") and isinstance(
                        getattr(self.chronicle_client, "_memory_store"), dict
                    ):
                        self.chronicle_client._memory_store[memory_id] = {
                            "memory_id": memory_id,
                            "content": serialized,
                            "pillar": "episodic",
                            "domain": "software_engineering",
                        }
                    else:
                        self.chronicle_client.store_memory(
                            content=serialized,
                            pillar="episodic",
                            domain="software_engineering",
                            summary=f"Veraxis task {task_id} ({task_record.get('state')})",
                            source_repository="Veraxis",
                            source_agent="coding_agent",
                            tags=["veraxis", "coding_agent_task", task_id],
                            autolink=False,
                            memory_id=memory_id,
                        )
                elif hasattr(self.chronicle_client, "store"):
                    self.chronicle_client.store(
                        {
                            "memory_id": memory_id,
                            "content": serialized,
                            **task_record,
                        }
                    )
            except Exception:
                pass

    def create_task(
        self,
        *,
        objective: str,
        kind: str = "patch",
        base_commit: Optional[str] = None,
        allowed_paths: Optional[Sequence[str]] = None,
        policy_version: str = DEFAULT_POLICY_VERSION,
        task_id: Optional[str] = None,
        intent_sha256: Optional[str] = None,
        evaluation: Optional[Mapping[str, Any]] = None,
        metadata: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Create and persist a new Veraxis engineering task."""
        with self._lock:
            resolved_id = (task_id or uuid.uuid4().hex).strip().lower()
            if not validate_task_id(resolved_id):
                raise ValueError(f"task_id must be a 32-character lowercase hex string: {resolved_id}")

            resolved_commit = resolve_base_commit(self.repo_root, base_commit)
            normalized_allowed = [
                normalize_relative_path(p)
                for p in (allowed_paths or ["Veraxis"])
                if str(p).strip()
            ]
            now = _utc_now()
            computed_intent_sha = intent_sha256 or hashlib.sha256(objective.strip().encode("utf-8")).hexdigest()
            record: Dict[str, Any] = {
                "schema": TASK_RECORD_SCHEMA_V1,
                "memory_id": f"veraxis-task-{resolved_id}",
                "task_id": resolved_id,
                "agent_id": "coding_agent",
                "kind": kind,
                "state": "created",
                "objective": objective.strip(),
                "intent_sha256": computed_intent_sha,
                "policy_version": policy_version.strip(),
                "base_commit": resolved_commit,
                "allowed_paths": normalized_allowed,
                "created_at": now,
                "updated_at": now,
                "events": [
                    {
                        "event": "task_created",
                        "timestamp": now,
                        "details": {
                            "objective": objective.strip(),
                            "base_commit": resolved_commit,
                            "allowed_paths": normalized_allowed,
                            "policy_version": policy_version.strip(),
                        },
                    }
                ],
                "artifacts": {},
                "metadata": dict(metadata or {}),
            }
            if evaluation is not None:
                record["evaluation"] = dict(evaluation)
            self._tasks[resolved_id] = record
            self._save_local()
            self._sync_to_chronicle(record)
            return json.loads(json.dumps(record))

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve a task record by ID from local store or Chronicle."""
        clean_id = (task_id or "").strip().lower()
        with self._lock:
            if clean_id in self._tasks:
                return json.loads(json.dumps(self._tasks[clean_id]))
            memory_id = f"veraxis-task-{clean_id}"
            rec = self.chronicle_adapter.get_memory(memory_id)
            if isinstance(rec, dict):
                content = rec.get("content")
                if isinstance(content, str):
                    try:
                        parsed = json.loads(content)
                        if isinstance(parsed, dict) and parsed.get("task_id") == clean_id:
                            self._tasks[clean_id] = parsed
                            return json.loads(json.dumps(parsed))
                    except Exception:
                        pass
        return None

    def list_tasks(self, *, limit: int = 50, state: Optional[str] = None) -> List[Dict[str, Any]]:
        """List recent Veraxis tasks ordered newest-first."""
        with self._lock:
            items = list(self._tasks.values())
            if state:
                items = [t for t in items if t.get("state") == state]
            items.sort(key=lambda t: str(t.get("updated_at") or ""), reverse=True)
            return json.loads(json.dumps(items[: max(1, limit)]))

    def append_event(
        self,
        task_id: str,
        event_name: str,
        details: Mapping[str, Any],
        *,
        new_state: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Append an auditable lifecycle event to a task and sync to Chronicle."""
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                raise KeyError(f"Unknown Veraxis task_id: {task_id}")
            now = _utc_now()
            task.setdefault("events", []).append(
                {
                    "event": event_name,
                    "timestamp": now,
                    "details": dict(details),
                }
            )
            if new_state:
                task["state"] = new_state
            task["updated_at"] = now
            self._save_local()
            self._sync_to_chronicle(task)
            return json.loads(json.dumps(task))

    def record_patch_proposal_and_worktree_apply(
        self,
        *,
        task_id: str,
        base_commit: str,
        patch_sha256: str,
        changed_paths: Sequence[str],
        candidate_files: Mapping[str, str],
        unified_diff: str,
        initial_candidate_files: Optional[Mapping[str, str]] = None,
        acceptance_files: Optional[Mapping[str, str]] = None,
        base_files: Optional[Mapping[str, str]] = None,
        cegis_repair_diff: str = "",
    ) -> Dict[str, Any]:
        """Record `patch_proposal_recorded` and `patch_applied_in_worktree` events."""
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                raise KeyError(f"Unknown Veraxis task_id: {task_id}")
            now = _utc_now()
            sorted_paths = sorted(normalize_relative_path(p) for p in changed_paths)
            event_details = {
                "base_commit": base_commit,
                "patch_sha256": patch_sha256,
                "changed_paths": sorted_paths,
            }
            task.setdefault("events", []).append(
                {
                    "event": "patch_proposal_recorded",
                    "timestamp": now,
                    "details": dict(event_details),
                }
            )
            task["events"].append(
                {
                    "event": "patch_applied_in_worktree",
                    "timestamp": now,
                    "details": dict(event_details),
                }
            )
            task["state"] = "worktree_applied"
            task["updated_at"] = now
            artifacts = task.setdefault("artifacts", {})
            artifacts["candidate_files"] = {
                normalize_relative_path(k): str(v) for k, v in candidate_files.items()
            }
            if initial_candidate_files is not None:
                artifacts["initial_candidate_files"] = {
                    normalize_relative_path(k): str(v) for k, v in initial_candidate_files.items()
                }
            if acceptance_files is not None:
                artifacts["acceptance_files"] = {
                    normalize_relative_path(k): str(v) for k, v in acceptance_files.items()
                }
            if base_files is not None:
                artifacts["base_files"] = {
                    normalize_relative_path(k): str(v) for k, v in base_files.items()
                }
            artifacts["unified_diff"] = unified_diff
            artifacts["cegis_repair_diff"] = cegis_repair_diff
            self._save_local()
            self._sync_to_chronicle(task)
            return json.loads(json.dumps(task))

    def save_validation_report(
        self,
        *,
        task_id: str,
        validation_report: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """Attach `veraxis.validation_report.v1` to the task record."""
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                raise KeyError(f"Unknown Veraxis task_id: {task_id}")
            now = _utc_now()
            task.setdefault("artifacts", {})["validation_report"] = dict(validation_report)
            passed = validation_report.get("status") == "complete"
            task["state"] = "validation_complete" if passed else "validation_failed"
            task.setdefault("events", []).append(
                {
                    "event": "sandbox_validation_completed",
                    "timestamp": now,
                    "details": {
                        "status": validation_report.get("status"),
                        "patch_sha256": validation_report.get("patch_sha256"),
                        "acceptance_suite_sha256": validation_report.get("acceptance_suite_sha256"),
                    },
                }
            )
            task["updated_at"] = now
            self._save_local()
            self._sync_to_chronicle(task)
            return json.loads(json.dumps(task))

    def save_forge_review(
        self,
        *,
        task_id: str,
        forge_review: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """Attach `forge.veraxis_validation_review.v1` and advance state to `aegis_review_pending`."""
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                raise KeyError(f"Unknown Veraxis task_id: {task_id}")
            now = _utc_now()
            task.setdefault("artifacts", {})["forge_review"] = dict(forge_review)
            if forge_review.get("status") == "complete":
                task["state"] = "aegis_review_pending"
            else:
                task["state"] = "forge_review_blocked"
            task.setdefault("events", []).append(
                {
                    "event": "forge_validation_reviewed",
                    "timestamp": now,
                    "details": {
                        "status": forge_review.get("status"),
                        "recommendation": forge_review.get("recommendation"),
                    },
                }
            )
            task["updated_at"] = now
            self._save_local()
            self._sync_to_chronicle(task)
            return json.loads(json.dumps(task))

    def save_aegis_review(
        self,
        *,
        task_id: str,
        aegis_review: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """Attach `aegis.veraxis_patch_review.v1` and transition to `awaiting_human_release_review` or `rejected`."""
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                raise KeyError(f"Unknown Veraxis task_id: {task_id}")
            now = _utc_now()
            task.setdefault("artifacts", {})["aegis_review"] = dict(aegis_review)
            status = aegis_review.get("status")
            if status == "complete":
                task["state"] = "awaiting_human_release_review"
            elif status == "rejected":
                task["state"] = "rejected"
            else:
                task["state"] = "aegis_review_blocked"
            task.setdefault("events", []).append(
                {
                    "event": "aegis_patch_reviewed",
                    "timestamp": now,
                    "details": {
                        "status": status,
                        "recommendation": aegis_review.get("recommendation"),
                    },
                }
            )
            task["updated_at"] = now
            self._save_local()
            self._sync_to_chronicle(task)
            return json.loads(json.dumps(task))

    def record_human_release_decision(
        self,
        *,
        task_id: str,
        decision: str,
        reviewer: str,
        rationale: str,
        forge_outcome: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Record human release disposition (`accepted` or `rejected`) and sync to Chronicle."""
        norm_decision = (decision or "").strip().lower()
        if norm_decision not in {"accepted", "rejected"}:
            raise ValueError("Human release decision must be 'accepted' or 'rejected'")
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                raise KeyError(f"Unknown Veraxis task_id: {task_id}")
            now = _utc_now()
            event_name = (
                "human_release_decision_accepted"
                if norm_decision == "accepted"
                else "human_release_decision_rejected"
            )
            # Avoid duplicate events when updating with forge_outcome
            events = task.setdefault("events", [])
            if not events or events[-1].get("event") != event_name:
                events.append(
                    {
                        "event": event_name,
                        "timestamp": now,
                        "details": {
                            "decision": norm_decision,
                            "reviewer": reviewer.strip(),
                            "rationale": rationale.strip(),
                        },
                    }
                )
            task["state"] = (
                "accepted_for_manual_integration"
                if norm_decision == "accepted"
                else "rejected"
            )
            if forge_outcome is not None:
                task.setdefault("artifacts", {})["forge_outcome"] = dict(forge_outcome)
            task["updated_at"] = now
            self._save_local()
            self._sync_to_chronicle(task)
            return json.loads(json.dumps(task))

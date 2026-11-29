"""
Genesis.core.agent_registry
==========================
Registry and version control for created agents. (Book I Part IV Article III
Identity is permanent; Article XIII Evolution; Article XIV Retirement; Book IV
Part II Ch XII Repository Evolution.)

Institutional creation demands a full lifecycle, not fire-and-forget:
  * REGISTER    every created agent gets a permanent identity + version record.
  * VERSION     re-creating/evolving an agent bumps its version and preserves
                the prior one (rollback is possible; nothing dies without record).
  * LINEAGE     tracks which blueprint and which prior version each agent came from.
  * RETIRE      an agent can be retired with its knowledge preserved.
  * ROLLBACK    restore a prior version's files if a new one misbehaves.

Persists to disk. This is the constitutional memory of everything Genesis builds.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional


class CreatedAgentRegistry:
    def __init__(self, storage_dir: Optional[str] = None,
                 legacy_storage_dir: Optional[str] = None):
        genesis_root = Path(__file__).resolve().parents[1]
        default_dir = genesis_root / "memory" / "registry"
        self.storage_dir = Path(storage_dir or default_dir)
        if legacy_storage_dir is None and storage_dir is None:
            legacy_storage_dir = str(genesis_root / "registry")
        if legacy_storage_dir:
            self._migrate_legacy_storage(Path(legacy_storage_dir))
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.versions_dir = self.storage_dir / "versions"
        self.versions_dir.mkdir(parents=True, exist_ok=True)
        self._path = self.storage_dir / "created_agents.json"
        self._lock = threading.RLock()
        self._agents: Dict[str, Dict[str, Any]] = {}
        self._load()

    def _migrate_legacy_storage(self, legacy_dir: Path) -> None:
        """Preserve the old registry while moving its runtime store under memory/."""
        if legacy_dir.resolve() == self.storage_dir.resolve() or not legacy_dir.is_dir():
            return
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        source, target = legacy_dir / "created_agents.json", self.storage_dir / "created_agents.json"
        if source.is_file() and not target.exists():
            shutil.copy2(source, target)
        source_versions = legacy_dir / "versions"
        target_versions = self.storage_dir / "versions"
        if source_versions.is_dir() and not target_versions.exists():
            shutil.copytree(source_versions, target_versions)

    def _load(self) -> None:
        if self._path.exists():
            try:
                payload = json.loads(self._path.read_text(encoding="utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("Genesis agent registry must contain a JSON object.")
                self._agents = payload
            except Exception as exc:
                raise RuntimeError("Genesis registry state is unreadable; refusing to replace it with an empty registry.") from exc

    def _persist(self) -> None:
        tmp = self._path.with_name(f".{self._path.name}.{uuid.uuid4().hex}.tmp")
        try:
            tmp.write_text(json.dumps(self._agents, indent=2), encoding="utf-8")
            os.replace(tmp, self._path)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def register(self, name: str, blueprint_id: str, files: Dict[str, str],
                certification: Dict[str, Any], parent_version: Optional[int] = None) -> Dict[str, Any]:
        with self._lock:
            rec = self._agents.get(name)
            previous = dict(rec) if rec else None
            version = (rec["version"] + 1) if rec else 1
            # snapshot files for rollback
            snap_dir = self.versions_dir / name / f"v{version}"
            snap_dir.mkdir(parents=True, exist_ok=True)
            for rel, content in files.items():
                fp = snap_dir / rel.replace("/", "__")
                fp.write_text(content, encoding="utf-8")
            entry = {"name": name, "version": version, "blueprint_id": blueprint_id,
                    "parent_version": parent_version, "certified": certification.get("certified"),
                    "created_at": time.time(), "identity_id": (rec or {}).get("identity_id")
                                                              or f"agent-{uuid.uuid4().hex[:10]}",
                    "lifecycle_status": "deployed", "file_count": len(files),
                    "snapshot": str(snap_dir)}
            if rec:
                entry.setdefault("history", rec.get("history", []))
                entry["history"] = rec.get("history", []) + [{"version": rec["version"],
                                                             "retired_at": time.time()}]
            self._agents[name] = entry
            try:
                self._persist()
            except Exception:
                if previous is None:
                    self._agents.pop(name, None)
                else:
                    self._agents[name] = previous
                raise
            return entry

    def get(self, name: str) -> Optional[Dict[str, Any]]:
        return self._agents.get(name)

    def list_agents(self) -> List[Dict[str, Any]]:
        return list(self._agents.values())

    def rollback(self, name: str, to_version: int, target_dir: Path) -> Dict[str, Any]:
        """Restore a prior version's files into target_dir."""
        with self._lock:
            snap = self.versions_dir / name / f"v{to_version}"
            if not snap.exists():
                return {"status": "error", "message": f"no snapshot v{to_version} for {name}"}
            restored = []
            for fp in snap.iterdir():
                rel = fp.name.replace("__", "/")
                dest = target_dir / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(fp.read_text(encoding="utf-8"), encoding="utf-8")
                restored.append(rel)
            return {"status": "complete", "restored": restored, "version": to_version}

    def retire(self, name: str, reason: str = "") -> Dict[str, Any]:
        with self._lock:
            rec = self._agents.get(name)
            if not rec:
                return {"status": "error", "message": "unknown agent"}
            rec["lifecycle_status"] = "retired"
            rec["retired_at"] = time.time()
            rec["retirement_reason"] = reason
            self._persist()
            return {"status": "complete", "retired": name, "knowledge_preserved": True}

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            statuses: Dict[str, int] = {}
            for a in self._agents.values():
                statuses[a.get("lifecycle_status", "?")] = statuses.get(a.get("lifecycle_status", "?"), 0) + 1
            return {"total_created": len(self._agents), "by_status": statuses,
                   "agents": [{"name": a["name"], "version": a["version"],
                             "status": a.get("lifecycle_status")} for a in self._agents.values()]}

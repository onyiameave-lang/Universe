"""Durable files and Chronicle writes for Genesis capability cases."""
from __future__ import annotations

import json
import logging
import os
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


log = logging.getLogger("genesis.control_plane.store")


class GenesisControlPlaneStore:
    """Own local restart artifacts and require durable Chronicle acknowledgements."""

    def __init__(self, storage_dir: Path, chronicle: Any):
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.artifacts_dir = self.storage_dir / "artifacts"
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        self.cases_path = self.storage_dir / "cases.json"
        self.handoffs_path = self.storage_dir / "handoff_ledger.jsonl"
        self.specs_path = self.storage_dir / "specifications.json"
        self.chronicle = chronicle

    def load(self) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
        return self._load_object(self.cases_path, "case"), self._load_object(self.specs_path, "specification")

    @staticmethod
    def _load_object(path: Path, label: str) -> Dict[str, Dict[str, Any]]:
        if not path.exists():
            return {}
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(value, dict):
                raise ValueError(f"Genesis {label} store must contain a JSON object.")
            return value
        except Exception as exc:
            log.exception("Genesis %s store is unreadable; refusing to initialize an empty replacement.", label)
            raise RuntimeError(f"Genesis {label} state is unavailable; preserve and repair the existing store before restart.") from exc

    def persist(self, cases: Dict[str, Any], specs: Dict[str, Any]) -> None:
        self.atomic_write_json(self.cases_path, cases)
        self.atomic_write_json(self.specs_path, specs)

    def store_artifact(self, artifact_hash: str, spec: Dict[str, Any],
                       blueprint: Dict[str, Any], files: Dict[str, str]) -> Path:
        digest = artifact_hash.removeprefix("sha256:")
        if not re.fullmatch(r"[0-9a-f]{24}", digest):
            raise ValueError("Invalid Genesis artifact hash format.")
        path = self.artifacts_dir / f"{digest}.json"
        self.atomic_write_json(path, {
            "schema": "genesis.frozen_artifact.v1",
            "artifact_hash": artifact_hash,
            "specification": spec,
            "blueprint": blueprint,
            "files": files,
        })
        return path

    def load_artifact(self, artifact_hash: str) -> Optional[Dict[str, Any]]:
        digest = artifact_hash.removeprefix("sha256:")
        if not re.fullmatch(r"[0-9a-f]{24}", digest):
            return None
        path = self.artifacts_dir / f"{digest}.json"
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        if not isinstance(value, dict) or value.get("artifact_hash") != artifact_hash:
            raise ValueError("Frozen Genesis artifact is missing or its hash reference changed.")
        return value

    def append_handoff(self, handoff: Dict[str, Any]) -> None:
        try:
            with self.handoffs_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(handoff) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        except Exception:
            log.exception("Could not append Genesis handoff %s", handoff.get("handoff_id"))
            raise

    def record_chronicle_event(self, case_id: str, stage: str, summary: str,
                               tags: List[str]) -> str:
        if self.chronicle is None:
            raise RuntimeError("Chronicle is unavailable; Genesis cannot commit lifecycle memory.")
        try:
            out = self.chronicle.store_memory(
                content=f"[Genesis Control-Plane · {case_id} · {stage}] {summary}",
                pillar="constitutional", domain="creation",
                tags=["genesis", "control_plane", case_id, stage.lower()] + tags,
                source_repository="genesis",
            )
            memory_id = out.get("memory_id") if isinstance(out, dict) else None
            if not memory_id:
                raise RuntimeError("Chronicle did not return a persisted memory_id.")
            return str(memory_id)
        except Exception:
            log.exception("Chronicle rejected Genesis lifecycle memory for case %s stage %s", case_id, stage)
            raise

    @staticmethod
    def atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            os.replace(temporary, path)
        except Exception:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                log.exception("Could not clean failed Genesis persistence temp file %s", temporary)
            log.exception("Could not persist Genesis state to %s", path)
            raise

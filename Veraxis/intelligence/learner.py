"""
Veraxis.intelligence.learner
============================
Pillar VI: Chronicle Continual Learning & Failure-to-Axiom Distillation Engine.

Every debugging resolution, Aegis security finding, Forge validation hold, and
human review outcome is distilled into an immutable, searchable Engineering Axiom
(`veraxis-axiom-{axiom_id}`) stored in Chronicle and mirrored locally.

Before Veraxis plans or codes any future task, `retrieve_relevant_axioms()`
recalls prior lessons matching the target files, symbols, or failure category
so Veraxis continuously improves and never repeats a known regression.
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from Veraxis.core.contracts import canonical_sha256, contains_secret_material, scrub_secrets, utc_iso


DEFAULT_SEED_AXIOMS: List[Dict[str, Any]] = [
    {
        "axiom_id": "axiom-digest-binding-001",
        "category": "cryptographic_provenance",
        "symptom_signature": "Forge or Aegis rejects patch due to mismatched patch_sha256 or candidate_file_sha256",
        "root_cause_pattern": "Modifying candidate files or formatting after computing validation digests breaks hash binding across proposal, worktree, validation, and review.",
        "verified_fix_strategy": "Freeze exact UTF-8 file bytes before running validation; compute candidate_file_sha256 and patch_sha256 once on the frozen worktree and pass identical bytes to Forge and Aegis.",
        "anti_pattern_rule": "Never mutate or re-format candidate files after recording patch_applied_in_worktree.",
        "domain_tags": ["veraxis", "forge", "aegis", "sha256", "provenance"],
        "confidence": 0.99,
    },
    {
        "axiom_id": "axiom-acceptance-immutability-002",
        "category": "test_integrity",
        "symptom_signature": "Validation blocked because candidate_authored_tests_are_independent is not False or acceptance_suite_sha256 mismatches",
        "root_cause_pattern": "Treating candidate-generated unit tests as independent acceptance evidence or altering owner acceptance tests during debugging.",
        "verified_fix_strategy": "Always set candidate_authored_tests_are_independent=False and mount owner acceptance tests read-only with verified acceptance_suite_sha256.",
        "anti_pattern_rule": "Never edit, skip, or weaken owner-supplied acceptance tests during CEGIS repair.",
        "domain_tags": ["veraxis", "testing", "acceptance", "cegis", "forge"],
        "confidence": 0.99,
    },
    {
        "axiom_id": "axiom-mutable-defaults-003",
        "category": "python_semantics",
        "symptom_signature": "State leaks across function invocations in Python modules",
        "root_cause_pattern": "Using mutable default arguments (`def fn(items=[])` or `def fn(ctx={})`) binds the default object at def-time.",
        "verified_fix_strategy": "Use `Optional[List[T]] = None` and initialize `items = list(items or [])` inside the function body.",
        "anti_pattern_rule": "Never use list, dict, or set literals as default parameter values in Python.",
        "domain_tags": ["python", "ast", "bugfix", "state_leak"],
        "confidence": 0.98,
    },
    {
        "axiom_id": "axiom-fail-closed-contracts-004",
        "category": "institutional_reliability",
        "symptom_signature": "Downstream callers misinterpret missing dependency or timeout as empty success",
        "root_cause_pattern": "Returning status='complete' with fabricated defaults or empty placeholders when an upstream service or file is unavailable.",
        "verified_fix_strategy": "Return explicit status='unavailable' or status='blocked' with a structured diagnostic reason whenever required evidence is absent.",
        "anti_pattern_rule": "Never turn an outage, timeout, or missing dependency into synthetic success.",
        "domain_tags": ["reliability", "fail_closed", "contracts", "architecture"],
        "confidence": 0.99,
    },
]


class ContinualEngineeringLearner:
    """Distills and retrieves Chronicle-backed Engineering Axioms for Veraxis."""

    def __init__(self, eco_root: Path, chronicle: Any = None, storage_dir: Optional[Path] = None):
        self.eco_root = Path(eco_root).resolve()
        self.chronicle = chronicle
        self.storage_dir = Path(storage_dir or (self.eco_root / "Veraxis" / "memory"))
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.axioms_path = self.storage_dir / "engineering_axioms.json"
        self._lock = threading.RLock()
        self._axioms: Dict[str, Dict[str, Any]] = {}
        self._load()

    def set_chronicle(self, chronicle: Any) -> None:
        with self._lock:
            self.chronicle = chronicle

    def _load(self) -> None:
        with self._lock:
            if self.axioms_path.is_file():
                try:
                    raw = json.loads(self.axioms_path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        self._axioms = raw
                except (OSError, ValueError):
                    self._axioms = {}
            for seed in DEFAULT_SEED_AXIOMS:
                aid = seed["axiom_id"]
                if aid not in self._axioms:
                    self._axioms[aid] = {
                        **seed,
                        "created_at": utc_iso(),
                        "source": "institutional_seed",
                    }
            self._save_local()

    def _save_local(self) -> None:
        try:
            tmp = self.axioms_path.with_name(self.axioms_path.name + ".tmp")
            tmp.write_text(json.dumps(self._axioms, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.axioms_path)
        except OSError:
            pass

    def distill_axiom(
        self,
        *,
        category: str,
        symptom_signature: str,
        root_cause_pattern: str,
        verified_fix_strategy: str,
        anti_pattern_rule: str,
        domain_tags: Optional[List[str]] = None,
        task_id: Optional[str] = None,
        confidence: float = 0.92,
    ) -> Dict[str, Any]:
        """
        Record a verified engineering lesson into Chronicle (`veraxis-axiom-{id}`)
        and the local axiom index after scrubbing any credential patterns.
        """
        clean_symptom = scrub_secrets(str(symptom_signature or "").strip())[:400]
        clean_cause = scrub_secrets(str(root_cause_pattern or "").strip())[:500]
        clean_fix = scrub_secrets(str(verified_fix_strategy or "").strip())[:600]
        clean_rule = scrub_secrets(str(anti_pattern_rule or "").strip())[:400]
        if not clean_symptom or not clean_fix or not clean_rule:
            return {"status": "rejected", "message": "Symptom, verified fix strategy, and anti-pattern rule are required."}
        if any(contains_secret_material(s) for s in (clean_symptom, clean_cause, clean_fix, clean_rule)):
            return {"status": "rejected", "message": "Axiom contains credential material."}

        digest = canonical_sha256({
            "category": category,
            "symptom": clean_symptom,
            "rule": clean_rule,
        })
        axiom_id = f"axiom-{digest[:12]}"
        tags = sorted(set(["veraxis", "engineering_axiom", category.lower()] + [t.lower() for t in (domain_tags or [])]))
        record = {
            "schema": "veraxis.engineering_axiom.v1",
            "axiom_id": axiom_id,
            "axiom_sha256": digest,
            "category": category,
            "symptom_signature": clean_symptom,
            "root_cause_pattern": clean_cause,
            "verified_fix_strategy": clean_fix,
            "anti_pattern_rule": clean_rule,
            "domain_tags": tags,
            "source_task_id": task_id,
            "confidence": round(max(0.1, min(1.0, float(confidence))), 3),
            "created_at": utc_iso(),
        }

        with self._lock:
            self._axioms[axiom_id] = record
            self._save_local()
            chronicle_memory_id = f"veraxis-{axiom_id}"
            if self.chronicle is not None:
                try:
                    self.chronicle.store_memory(
                        content=json.dumps(record, sort_keys=True, ensure_ascii=False),
                        pillar="semantic",
                        domain="software_engineering",
                        summary=f"Veraxis Engineering Axiom [{category}]: {clean_rule[:120]}",
                        source_repository="Veraxis",
                        source_agent="coding_agent",
                        lesson=clean_rule,
                        tags=tags,
                        autolink=True,
                        memory_id=chronicle_memory_id,
                    )
                except Exception:
                    pass

        return {
            "status": "complete",
            "axiom_id": axiom_id,
            "memory_id": chronicle_memory_id,
            "axiom": record,
        }

    def retrieve_relevant_axioms(
        self,
        query: str = "",
        target_paths: Optional[Iterable[str]] = None,
        top_k: int = 6,
    ) -> List[Dict[str, Any]]:
        """Rank and return the most relevant engineering axioms for a task."""
        tokens = {
            t.lower()
            for t in re.findall(r"[A-Za-z0-9_]{3,}", f"{query} {' '.join(target_paths or [])}")
        }
        with self._lock:
            scored: List[ tuple[float, Dict[str, Any]] ] = []
            for axiom in self._axioms.values():
                hay = " ".join([
                    str(axiom.get("category", "")),
                    str(axiom.get("symptom_signature", "")),
                    str(axiom.get("root_cause_pattern", "")),
                    str(axiom.get("verified_fix_strategy", "")),
                    str(axiom.get("anti_pattern_rule", "")),
                    " ".join(axiom.get("domain_tags") or []),
                ]).lower()
                overlap = sum(1 for tok in tokens if tok in hay)
                base_conf = float(axiom.get("confidence", 0.85))
                score = base_conf + overlap * 0.25
                scored.append((score, axiom))
            scored.sort(key=lambda item: item[0], reverse=True)
            return [item[1] for item in scored[:top_k]]

    def list_axioms(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = list(self._axioms.values())
            rows.sort(key=lambda a: str(a.get("created_at") or ""), reverse=True)
            return rows

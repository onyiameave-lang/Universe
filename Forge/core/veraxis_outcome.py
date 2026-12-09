"""Durable, idempotent human outcome records for Veraxis evaluations."""
from __future__ import annotations

import json
import re
from typing import Any, Dict


_TASK_ID = re.compile(r"^[0-9a-f]{32}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_VERSION = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")


def record_veraxis_outcome(context: Dict[str, Any], chronicle: Any) -> Dict[str, Any]:
    outcome = context.get("outcome")
    if not isinstance(outcome, dict) or chronicle is None:
        return {"status": "unavailable", "message": "A valid outcome and Chronicle are required."}
    task_id = str(outcome.get("task_id") or "")
    patch_hash = str(outcome.get("patch_sha256") or "")
    decision = str(outcome.get("decision") or "")
    reviewer = str(outcome.get("reviewer") or "").strip()[:120]
    rationale = str(outcome.get("rationale") or "").strip()[:1000]
    policy_version = str(outcome.get("policy_version") or "")
    evidence_input = {
        "validation_report_sha256": str(outcome.get("validation_report_sha256") or ""),
        "forge_review_sha256": str(outcome.get("forge_review_sha256") or ""),
        "owner_acceptance_sha256": str(outcome.get("owner_acceptance_sha256") or ""),
        "aegis_review_sha256": str(outcome.get("aegis_review_sha256") or ""),
    }
    if (not _TASK_ID.fullmatch(task_id) or not _SHA256.fullmatch(patch_hash)
            or decision not in {"accepted", "rejected"} or not reviewer or not rationale
            or not _VERSION.fullmatch(policy_version)
            or any(not _SHA256.fullmatch(value) for value in evidence_input.values())):
        return {"status": "rejected", "message": "Outcome evidence is incomplete or malformed."}
    if re.search(r"(?i)(bearer\s+\S{12,}|(?:api[_-]?key|secret|password|token)\s*[:=]\s*\S{8,})",
                 reviewer + "\n" + rationale):
        return {"status": "rejected", "message": "Outcome text appears to contain credential material."}
    record = {
        "schema": "forge.veraxis_outcome.v2",
        "task_id": task_id,
        "patch_sha256": patch_hash,
        "policy_version": policy_version,
        "decision": decision,
        "reviewer": reviewer,
        "rationale": rationale,
        "evidence": evidence_input,
        "automatic_promotion": False,
    }
    memory_id = f"veraxis-outcome-{task_id}"
    try:
        existing = chronicle.get_memory(memory_id)
        if isinstance(existing, dict):
            content = existing.get("content")
            if isinstance(content, str):
                content = json.loads(content)
            if (isinstance(content, dict) and content.get("task_id") == task_id
                    and content.get("patch_sha256") == patch_hash
                    and content.get("decision") == decision
                    and content.get("policy_version") == policy_version
                    and content.get("evidence") == evidence_input
                    and content.get("reviewer") == reviewer
                    and content.get("rationale") == rationale):
                return {"status": "complete", "memory_id": memory_id, "replayed": True,
                        "automatic_promotion": False}
            return {"status": "conflict", "message": "A different outcome is already recorded for this task."}
        result = chronicle.store_memory(
            content=json.dumps(record, ensure_ascii=False, separators=(",", ":")),
            pillar="episodic", domain="software_engineering",
            summary=f"Veraxis task {task_id} received human outcome {decision}",
            source_repository="Veraxis", source_agent="forge",
            tags=["veraxis", "coding_agent_outcome", decision, task_id],
            autolink=False, memory_id=memory_id,
        )
    except Exception as exc:
        return {"status": "unavailable", "message": f"Chronicle outcome write failed ({type(exc).__name__})."}
    if not isinstance(result, dict) or result.get("status") != "complete" or result.get("memory_id") != memory_id:
        return {"status": "unavailable", "message": "Chronicle did not acknowledge the outcome."}
    return {"status": "complete", "memory_id": memory_id, "replayed": False,
            "automatic_promotion": False}

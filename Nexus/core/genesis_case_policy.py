"""Nexus-owned decision policy for Genesis capability cases."""
from __future__ import annotations

from typing import Any, Dict, List


VALID_DECISIONS = {"repair", "extend", "tool", "create", "defer"}


def decide_genesis_case(context: Dict[str, Any]) -> Dict[str, Any]:
    dossier = context.get("atlas_dossier") or {}
    coverage = context.get("coverage") or {}
    requested = str(context.get("preferred_decision") or "auto").strip().lower()
    if dossier.get("evidence_sufficiency") != "sufficient":
        return {"status": "blocked", "decision": "defer",
                "rationale": "Atlas evidence is insufficient; do not authorize code synthesis."}
    if requested not in VALID_DECISIONS and requested != "auto":
        return {"status": "blocked", "decision": "defer",
                "rationale": f"Unsupported requested decision {requested!r}."}

    covered = bool(coverage.get("already_in_constitution") or coverage.get("live_agent_exists"))
    if requested == "create" and covered:
        return {"status": "blocked", "decision": "defer",
                "rationale": "A specialist already covers this domain; create would risk a duplicate. Review repair, extend, or tool instead."}
    if requested == "auto":
        decision = "extend" if covered else "create"
    else:
        decision = requested

    if decision == "create" and covered:
        return {"status": "blocked", "decision": "defer",
                "rationale": "Creation is blocked by existing domain coverage."}
    criteria: List[str] = [
        "Every declared capability has a versioned input/output contract.",
        "Independent acceptance tests are supplied and pass in the isolated evaluator.",
        "The frozen artifact hash reviewed by Forge and Aegis matches the release hash.",
    ]
    return {
        "status": "complete",
        "decision": decision,
        "rationale": f"Nexus selected {decision!r} from the verified coverage snapshot and linked Atlas evidence.",
        "acceptance_criteria": criteria,
        "decided_by": "nexus",
    }

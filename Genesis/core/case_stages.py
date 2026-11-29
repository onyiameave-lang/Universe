"""Live collaborator gates used by the Genesis case workflow."""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional


def _call(agent: Any, task: str, context: Dict[str, Any]) -> Any:
    if agent is None:
        return None
    if hasattr(agent, "execute"):
        return agent.execute(task, context)
    if hasattr(agent, "act"):
        return agent.act(task, context)
    return None


def collect_preflight_and_dossier(*, factory: Any, atlas: Any,
                                  case: Dict[str, Any]) -> Dict[str, Any]:
    """Require live Aegis review and source-linked Atlas evidence; never synthesize either."""
    if getattr(factory, "aegis", None) is None:
        return {"status": "unavailable", "message": "Aegis is not connected; capability preflight is unavailable."}

    blueprint = {
        "name": case.get("proposed_name"),
        "domain": case.get("domain"),
        "purpose": case.get("problem_statement"),
        "capabilities": case.get("requested_capabilities"),
        "channels": [f"ecosystem.{case.get('domain')}", "ecosystem.broadcast"],
        "memory_namespace": f"{str(case.get('proposed_name') or 'candidate').lower()}_memory",
        "security_level": case.get("security_level", "standard"),
        "dependencies": ["chronicle", "nexus"],
    }
    preflight = factory._aegis_validate(blueprint)
    if not preflight.get("approved"):
        reason = str(preflight.get("reason") or "Aegis did not approve this capability request.")
        return {"status": "blocked", "preflight": preflight, "message": reason}

    if atlas is None:
        return {"status": "unavailable", "preflight": preflight,
                "message": "Atlas is not connected; no research dossier can be produced."}
    try:
        result = _call(atlas, "research.investigate", {
            "query": case.get("problem_statement", ""),
            "domain": case.get("domain", "general"),
            "deep_research": True,
            "max_rounds": 3,
            "deadline_sec": 90,
            "_sender": "genesis",
        })
    except Exception as exc:
        return {"status": "unavailable", "preflight": preflight,
                "message": f"Atlas research failed: {type(exc).__name__}."}

    if not isinstance(result, dict) or result.get("status") not in ("complete", "partial"):
        return {"status": "unavailable", "preflight": preflight,
                "message": "Atlas did not return a usable research result."}
    report = result.get("report")
    if not isinstance(report, dict):
        return {"status": "unavailable", "preflight": preflight,
                "message": "Atlas returned no structured report."}

    evidence = report.get("evidence")
    evidence = [row for row in evidence if isinstance(row, dict)] if isinstance(evidence, list) else []
    source_refs: List[str] = []
    for row in evidence:
        ref = row.get("url") or row.get("source_url") or row.get("url_or_identifier")
        if isinstance(ref, str) and ref.strip() and ref.startswith(("https://", "http://")):
            source_refs.append(ref.strip())
    source_refs = list(dict.fromkeys(source_refs))
    findings = report.get("findings")
    findings = findings if isinstance(findings, list) else []
    summary = str(report.get("summary") or "").strip()
    sufficient = len(source_refs) >= 2 and bool(findings or summary)
    dossier = {
        "dossier_id": f"dos-{uuid.uuid4().hex[:8]}",
        "domain": case.get("domain"),
        "summary": summary or None,
        "claims": [str(item) for item in findings if isinstance(item, (str, int, float))],
        "evidence": evidence,
        "source_references": source_refs,
        "contradicting_evidence": report.get("contradicting_evidence", []),
        "limitations": report.get("limitations", []),
        "unresolved_questions": report.get("unresolved_questions", []),
        "evidence_sufficiency": "sufficient" if sufficient else "insufficient",
        "atlas_status": result.get("research_status", result.get("status")),
    }
    if not sufficient:
        return {
            "status": "blocked",
            "preflight": preflight,
            "dossier": dossier,
            "evidence_references": source_refs,
            "message": "Atlas research did not provide two distinct HTTP source references and a substantive finding; Genesis will not authorize synthesis.",
        }

    return {
        "status": "complete",
        "preflight": preflight,
        "dossier": dossier,
        "evidence_references": source_refs,
        "message": f"Aegis approved the bounded preflight and Atlas returned {len(source_refs)} distinct linked sources.",
    }

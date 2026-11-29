"""Governed stage handlers for Genesis capability cases.

This module contains the multi-agent workflow stages, while the control-plane
class owns persistence, serialization, and the public case lifecycle methods.
"""
from __future__ import annotations

import logging
import time
import uuid
from pathlib import Path
from typing import Any, Dict

try:
    from Genesis.core.control_plane_contracts import (
        CODING_WORKER_STEPS, VALID_DECISIONS, WORKFLOW_STAGES,
        build_durable_handoff, compute_artifact_hash as _compute_artifact_hash,
        utc_iso as _utc_iso,
    )
    from Genesis.core.synthesis import _class_name, _module_name
    from Genesis.core.specification_planner import (
        build_repository_inventory,
        build_research_backed_specification,
    )
except ImportError:
    from core.control_plane_contracts import (  # type: ignore
        CODING_WORKER_STEPS, VALID_DECISIONS, WORKFLOW_STAGES,
        build_durable_handoff, compute_artifact_hash as _compute_artifact_hash,
        utc_iso as _utc_iso,
    )
    from core.synthesis import _class_name, _module_name  # type: ignore
    from core.specification_planner import (  # type: ignore
        build_repository_inventory,
        build_research_backed_specification,
    )

log = logging.getLogger("genesis.control_plane.stages")


def run_single_stage(self, case: Dict[str, Any], stage_name: str) -> Dict[str, Any]:
    case_id = case["case_id"]
    domain = case["domain"]
    now = time.time()

    # ── STAGE 2: NEXUS_CASE ──────────────────────────────────────────
    if stage_name == "NEXUS_CASE":
        gap = self.factory.analyze_gap(domain, case["problem_statement"])
        duplicates = [
            cid
            for cid, other in self._cases.items()
            if cid != case_id and other.get("domain") == domain and other.get("lifecycle_status") not in ("rolled_back", "rejected")
        ]
        already_covered = bool(gap.get("already_in_constitution") or gap.get("live_agent_exists"))
        surface = "existing_agent_or_tool_extension" if already_covered else "uncovered_capability_domain"

        nexus_check = {
            "already_in_constitution": gap.get("already_in_constitution", False),
            "live_agent_exists": gap.get("live_agent_exists", False),
            "duplicate_case_ids": duplicates,
            "failure_surface": surface,
            "suggested_capabilities": gap.get("suggested_capabilities", case["requested_capabilities"]),
            "checked_at": _utc_iso(now),
        }
        case["nexus_coverage"] = nexus_check
        case["current_stage"] = "NEXUS_CASE"
        case["current_stage_index"] = 2

        ho = build_durable_handoff(
            case_id=case_id,
            parent_case_id=case.get("parent_case_id"),
            stage="NEXUS_CASE",
            sender="nexus",
            recipient="aegis",
            objective=f"Verify risk tier and preflight scope for '{case['title']}' (surface={surface}).",
            allowed_actions=["set_risk_tier", "authorize_atlas_research", "constrain_tool_scope"],
            data_classification="internal_telemetry",
            evidence_references=[f"coverage:{surface}", f"duplicates:{len(duplicates)}"],
            trust_labels=["nexus_deduplicated", "coverage_audited"],
            required_output_fields=["risk_tier", "approved_research_scope", "veto_status"],
            status="complete",
            output_summary=f"Nexus verified coverage for '{domain}': surface={surface}, duplicate_cases={len(duplicates)}.",
            output_payload=nexus_check,
        )
        case["handoffs"].append(ho)
        self._append_handoff_ledger(ho)
        case["updated_at"] = _utc_iso(now)
        return {"halted": False}

    # ── STAGE 3: AEGIS_PREFLIGHT_AND_ATLAS_DOSSIER ───────────────────
    if stage_name == "AEGIS_PREFLIGHT_AND_ATLAS_DOSSIER":
        try:
            from Genesis.core.case_stages import collect_preflight_and_dossier
        except ImportError:
            from core.case_stages import collect_preflight_and_dossier  # type: ignore

        result = collect_preflight_and_dossier(
            factory=self.factory,
            atlas=self.atlas,
            case=case,
        )
        case["aegis_preflight"] = result.get("preflight")
        case["atlas_dossier"] = result.get("dossier")
        case["current_stage"] = stage_name
        case["current_stage_index"] = 3
        case["updated_at"] = _utc_iso(now)
        if result.get("status") != "complete":
            case["lifecycle_status"] = result.get("status", "unavailable")
            handoff_status = "unavailable" if case["lifecycle_status"] == "unavailable" else "blocked"
            handoff = build_durable_handoff(
                case_id=case_id,
                parent_case_id=case.get("parent_case_id"),
                stage=stage_name,
                sender="genesis_control_plane",
                recipient="nexus",
                objective="Stop case progression because live preflight or evidence requirements were not met.",
                allowed_actions=["resolve_dependency_or_supply_evidence"],
                data_classification="internal_telemetry",
                evidence_references=result.get("evidence_references", []),
                trust_labels=["fail_closed", "no_synthetic_review"],
                required_output_fields=["aegis_preflight", "atlas_dossier", "reason"],
                status=handoff_status,
                output_summary=result.get("message", "Required specialist evidence is unavailable."),
                output_payload={"preflight": case["aegis_preflight"], "dossier": case["atlas_dossier"]},
            )
            case["handoffs"].append(handoff)
            self._append_handoff_ledger(handoff)
            return {"halted": True, "message": result.get("message", "Required review was unavailable.")}

        case["lifecycle_status"] = "under_review"
        handoff = build_durable_handoff(
            case_id=case_id,
            parent_case_id=case.get("parent_case_id"),
            stage=stage_name,
            sender="aegis_and_atlas",
            recipient="nexus",
            objective="Submit the actual Aegis preflight and Atlas source-linked dossier for the case decision.",
            allowed_actions=["adjudicate_evidence_and_select_action"],
            data_classification="public_and_internal_evidence",
            evidence_references=result.get("evidence_references", []),
            trust_labels=["aegis_live_review", "atlas_live_research"],
            required_output_fields=["preflight", "dossier", "evidence_sufficiency"],
            status="complete",
            output_summary=result["message"],
            output_payload={"preflight": case["aegis_preflight"], "dossier": case["atlas_dossier"]},
        )
        case["handoffs"].append(handoff)
        self._append_handoff_ledger(handoff)
        self._record_chronicle_event(case_id, stage_name, result["message"], ["aegis", "atlas"])
        return {"halted": False}

    # ── STAGE 4: NEXUS_DECISION ──────────────────────────────────────
    if stage_name == "NEXUS_DECISION":
        if self.nexus is None:
            case["lifecycle_status"] = "unavailable"
            return {"halted": True, "message": "Nexus is not connected; it cannot own the capability decision."}
        try:
            if hasattr(self.nexus, "execute"):
                decision_result = self.nexus.execute("genesis.case.decide", {
                    "atlas_dossier": case.get("atlas_dossier"),
                    "coverage": case.get("nexus_coverage"),
                    "preferred_decision": case.get("preferred_decision", "auto"),
                    "requested_capabilities": case.get("requested_capabilities", []),
                })
            else:
                decision_result = self.nexus.act("genesis.case.decide", {
                    "atlas_dossier": case.get("atlas_dossier"),
                    "coverage": case.get("nexus_coverage"),
                    "preferred_decision": case.get("preferred_decision", "auto"),
                    "requested_capabilities": case.get("requested_capabilities", []),
                })
        except Exception as exc:
            case["lifecycle_status"] = "unavailable"
            return {"halted": True, "message": f"Nexus decision request failed: {type(exc).__name__}."}
        if not isinstance(decision_result, dict) or decision_result.get("status") != "complete":
            case["lifecycle_status"] = "blocked"
            case["decision"] = decision_result if isinstance(decision_result, dict) else None
            case["current_stage"] = stage_name
            case["current_stage_index"] = 4
            return {"halted": True, "message": str((decision_result or {}).get("rationale") or "Nexus did not authorize case progression.")}

        decision = str(decision_result.get("decision") or "").lower()
        if decision not in VALID_DECISIONS:
            case["lifecycle_status"] = "blocked"
            case["current_stage"] = stage_name
            case["current_stage_index"] = 4
            return {"halted": True, "message": "Nexus returned an unsupported decision; case progression stopped."}
        decision_obj = {
            "decision": decision,
            "options_evaluated": list(VALID_DECISIONS),
            "rationale": str(decision_result.get("rationale") or "Nexus decision recorded."),
            "acceptance_criteria": decision_result.get("acceptance_criteria") or [],
            "decided_by": "nexus",
            "decided_at": _utc_iso(now),
        }
        case["decision"] = decision_obj
        case["acceptance_criteria"] = decision_obj["acceptance_criteria"]
        case["current_stage"] = stage_name
        case["current_stage_index"] = 4
        case["updated_at"] = _utc_iso(now)
        if decision == "defer":
            case["lifecycle_status"] = "deferred"
            return {"halted": True, "message": decision_obj["rationale"]}

        case["lifecycle_status"] = "under_review"
        handoff = build_durable_handoff(
            case_id=case_id,
            parent_case_id=case.get("parent_case_id"),
            stage=stage_name,
            sender="nexus",
            recipient="genesis",
            objective=f"Execute Nexus decision '{decision}' for '{case['proposed_name']}' under recorded acceptance criteria.",
            allowed_actions=["produce_atlas_grounded_specification", "pause_for_specification_review"],
            data_classification="internal_telemetry",
            evidence_references=[str((case.get("atlas_dossier") or {}).get("dossier_id", ""))],
            trust_labels=["nexus_adjudicated", "acceptance_criteria_locked", "no_code_generation_authorized"],
            required_output_fields=["spec_id", "proposed_name", "file_specifications", "open_questions"],
            status="complete",
            output_summary=decision_obj["rationale"],
            output_payload=decision_obj,
        )
        case["handoffs"].append(handoff)
        self._append_handoff_ledger(handoff)
        self._record_chronicle_event(case_id, stage_name, decision_obj["rationale"], ["nexus", decision])
        return {"halted": False}

    # ── STAGE 5: GENESIS_SPEC_AND_ISOLATED_BUILD ─────────────────────
    if stage_name == "GENESIS_SPEC_AND_ISOLATED_BUILD":
        decision = (case.get("decision") or {}).get("decision") or "create"
        if decision != "create":
            message = (
                f"Nexus selected {decision!r}; this Genesis workflow currently creates a new capability specification only. "
                "No code was generated."
            )
            case["current_stage"] = stage_name
            case["current_stage_index"] = 5
            case["lifecycle_status"] = "deferred" if decision == "defer" else "unavailable"
            return {"halted": True, "message": message}

        existing_spec = case.get("specification")
        if isinstance(existing_spec, dict) and existing_spec.get("schema") == "genesis.research_backed_build_spec.v1":
            case["lifecycle_status"] = "specification_ready"
            return {"halted": True, "message": "The research-backed specification is ready for review; no code has been generated."}

        try:
            inventory = build_repository_inventory(self._eco_root)
        except Exception as exc:
            case["current_stage"] = stage_name
            case["current_stage_index"] = 5
            case["lifecycle_status"] = "specification_unavailable"
            return {"halted": True, "message": f"Genesis could not safely inventory the repository ({type(exc).__name__}); no code was generated."}

        request = {
            "case_id": case_id,
            "title": case.get("title"),
            "domain": domain,
            "problem_statement": case.get("problem_statement"),
            "operator_supplied_name": case.get("proposed_name") if case.get("proposed_name_was_supplied") else None,
            "operator_supplied_capabilities": case.get("requested_capabilities") if case.get("requested_capabilities_were_supplied") else None,
            "nexus_decision": case.get("decision"),
            "acceptance_criteria": case.get("acceptance_criteria", []),
            "constraints": [
                "The agent-specific name, language, architecture, modules, interfaces, and file layout must be derived from Atlas evidence and repository inspection, not hardcoded defaults.",
                "The generated agent belongs in one new top-level sibling directory under the Universe repository root.",
                "Only coding-agent-specific Forge trainer and evaluator components belong under the existing Forge/ directory.",
                "This phase creates a design specification only; it must not author or modify source code.",
            ],
        }

        def persist_spec_progress(progress: Dict[str, Any]) -> None:
            case["specification_progress"] = progress
            case["current_stage"] = stage_name
            case["current_stage_index"] = 5
            case["lifecycle_status"] = "specification_in_progress"
            case["updated_at"] = _utc_iso()
            self._persist()

        result = build_research_backed_specification(
            llm=getattr(self.factory, "llm", None),
            request=request,
            atlas_dossier=case.get("atlas_dossier") or {},
            repository_inventory=inventory,
            previous_progress=case.get("specification_progress"),
            persist_progress=persist_spec_progress,
        )
        case["current_stage"] = stage_name
        case["current_stage_index"] = 5
        case["updated_at"] = _utc_iso()
        if result.get("status") != "complete":
            case["specification_progress"] = result.get("progress") or result.get("partial_outline") or case.get("specification_progress")
            status = str(result.get("status") or "unavailable")
            case["lifecycle_status"] = "specification_in_progress" if status == "partial" else f"specification_{status}"
            self._persist()
            return {"halted": True, "message": result.get("message", "Genesis has not completed the specification; no code was generated.")}

        spec = dict(result["specification"])
        spec_id = f"SPEC-{case_id}"
        spec.update({
            "spec_id": spec_id,
            "spec_version": "1.0.0",
            "case_id": case_id,
            "nexus_decision": case.get("decision"),
            "acceptance_criteria": case.get("acceptance_criteria", []),
            "created_at": _utc_iso(now),
        })
        case["proposed_name"] = spec["proposed_name"]
        case["specification"] = spec
        case["specification_progress"] = result.get("progress", {"status": "complete"})
        case["coding_worker_run"] = {
            "phase": "research_backed_specification",
            "status": "not_started",
            "code_generated": False,
            "summary": "Genesis and Atlas produced a detailed, resumable specification. The coding agent and Forge trainer have not been generated.",
        }
        self._specs[spec_id] = spec
        case["lifecycle_status"] = "specification_ready"

        handoff = build_durable_handoff(
            case_id=case_id,
            parent_case_id=case.get("parent_case_id"),
            stage=stage_name,
            sender="genesis",
            recipient="nexus",
            objective="Review the Atlas-grounded coding-agent and Forge-trainer specification before any LLM code generation begins.",
            allowed_actions=["review_specification", "request_specification_revision"],
            data_classification="internal_telemetry",
            evidence_references=[spec_id] + list(spec.get("atlas_evidence_references") or []),
            trust_labels=["atlas_grounded_design", "repository_inventory_read_only", "no_code_generated"],
            required_output_fields=["spec_id", "proposed_name", "file_specifications", "open_questions"],
            status="complete",
            output_summary=f"Genesis completed the research-backed design for {spec['proposed_name']}; no source files were created or changed.",
            output_payload={"specification": spec, "coding_worker_run": case["coding_worker_run"]},
        )
        case["handoffs"].append(handoff)
        self._append_handoff_ledger(handoff)
        self._record_chronicle_event(case_id, stage_name, handoff["output_summary"], ["atlas_research", "coding_agent_specification"])
        return {"halted": True, "message": handoff["output_summary"]}
    # ── STAGE 6: INDEPENDENT_REVIEWS (FORGE + AEGIS) ─────────────────
    if stage_name == "INDEPENDENT_REVIEWS":
        spec = case.get("specification") or {}
        worker_run = case.get("coding_worker_run") or {}
        artifact_hash = str(worker_run.get("artifact_hash") or "")
        if not artifact_hash or not worker_run.get("sandbox_certified"):
            case["lifecycle_status"] = "blocked"
            return {"halted": True, "message": "Independent review requires a completed container sandbox certification and frozen artifact hash."}
        frozen = self._load_artifact(artifact_hash)
        if not frozen:
            case["lifecycle_status"] = "unavailable"
            return {"halted": True, "message": "Frozen candidate artifact is missing from durable storage."}
        files = frozen.get("files")
        if not isinstance(files, dict) or _compute_artifact_hash(files, frozen.get("specification") or {}) != artifact_hash:
            case["lifecycle_status"] = "rejected"
            return {"halted": True, "message": "Frozen candidate bytes failed integrity verification."}
        if not self.forge:
            case["lifecycle_status"] = "unavailable"
            return {"halted": True, "message": "Forge is not connected; independent evaluation is unavailable."}

        try:
            forge_result = self.forge.execute("genesis.candidate.evaluate", {
                "artifact_hash": artifact_hash,
                "specification": frozen.get("specification"),
                "files": files,
            })
        except Exception as exc:
            case["lifecycle_status"] = "unavailable"
            return {"halted": True, "message": f"Forge candidate evaluation failed: {type(exc).__name__}."}
        if not isinstance(forge_result, dict):
            case["lifecycle_status"] = "unavailable"
            return {"halted": True, "message": "Forge returned no structured candidate evaluation."}
        case["forge_evaluation"] = forge_result

        blueprint = frozen.get("blueprint") or {}
        aegis_result = self.factory._aegis_validate(blueprint)
        aegis_review = {
            "reviewer": "aegis",
            "artifact_hash": artifact_hash,
            "policy_version": "aegis.control_plane.v2",
            "approved": bool(aegis_result.get("approved")),
            "reason": aegis_result.get("reason", "Aegis did not return a verdict."),
            "report": aegis_result.get("report"),
            "reviewed_at": _utc_iso(now),
        }
        case["aegis_security_review"] = aegis_review
        case["current_stage"] = "INDEPENDENT_REVIEWS"
        case["current_stage_index"] = 6
        case["updated_at"] = _utc_iso(now)

        forge_ok = (forge_result.get("status") == "complete"
                    and forge_result.get("recommendation") == "advance_to_human_release"
                    and forge_result.get("artifact_hash") == artifact_hash)
        if not forge_ok or not aegis_review["approved"]:
            case["lifecycle_status"] = "blocked" if forge_result.get("status") == "blocked" or not aegis_review["approved"] else "rejected"
            reason = (forge_result.get("message") or aegis_review.get("reason")
                      or "Independent review did not authorize release.")
            handoff = build_durable_handoff(
                case_id=case_id,
                parent_case_id=case.get("parent_case_id"),
                stage="INDEPENDENT_REVIEWS",
                sender="forge_and_aegis",
                recipient="nexus",
                objective="Hold release because one or more real independent review gates did not pass.",
                allowed_actions=["supply_missing_acceptance_evidence", "resolve_review_findings"],
                data_classification="internal_telemetry",
                evidence_references=[artifact_hash],
                trust_labels=["fail_closed", "review_result_not_promoted"],
                required_output_fields=["forge_evaluation", "aegis_security_review"],
                status="blocked" if case["lifecycle_status"] == "blocked" else "rejected",
                output_summary=str(reason),
                output_payload={"forge_evaluation": forge_result, "aegis_security_review": aegis_review},
            )
            case["handoffs"].append(handoff)
            self._append_handoff_ledger(handoff)
            return {"halted": True, "message": str(reason)}

        case["lifecycle_status"] = "awaiting_approval"
        handoff = build_durable_handoff(
            case_id=case_id,
            parent_case_id=case.get("parent_case_id"),
            stage="INDEPENDENT_REVIEWS",
            sender="forge_and_aegis",
            recipient="human_release_owner",
            objective=f"Review and explicitly approve the exact artifact hash {artifact_hash} for staged repository materialization.",
            allowed_actions=["approve_staged_repository_materialization", "reject_release"],
            data_classification="internal_telemetry",
            evidence_references=[artifact_hash, str(spec.get("spec_id", ""))],
            trust_labels=["forge_artifact_review_passed", "aegis_approved", "human_gate_required"],
            required_output_fields=["human_confirm", "approved_artifact_hash", "release_scope"],
            status="awaiting_approval",
            output_summary="Forge and Aegis returned passing reviews for the frozen artifact. Awaiting authenticated operator approval.",
            output_payload={"forge_evaluation": forge_result, "aegis_security_review": aegis_review},
        )
        case["handoffs"].append(handoff)
        self._append_handoff_ledger(handoff)
        self._record_chronicle_event(case_id, "INDEPENDENT_REVIEWS",
            f"Forge and Aegis reviewed candidate {artifact_hash}; awaiting authenticated release approval.",
            ["awaiting_approval", artifact_hash])
        return {"halted": False}

    return {"halted": True, "message": f"Stage {stage_name} requires explicit human action."}

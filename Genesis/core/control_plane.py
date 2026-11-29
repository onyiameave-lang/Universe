"""
Genesis.core.control_plane
==========================
UNIVERSE V2 | GENESIS DURABLE CONTROL-PLANE FOR ECOSYSTEM CAPABILITY BUILDING

Implements the architectural recommendation for Genesis:
  - Keep specialist agent roles distinct, with Nexus in charge of a durable case workflow.
  - Treat agents as bounded specialists that receive typed work, return evidence or
    artifacts, and cannot grant themselves authority:
      * Atlas     -> researches (Evidence analyst: source-linked dossier with claims,
                     dates, reliability, corroboration, contradiction, alternatives,
                     and unresolved questions)
      * Nexus     -> coordinates (Workflow owner: owns case_id, lifecycle, task routing,
                     deduplication, deadlines, retries, and final decision among
                     repair, extend, tool, create, or defer)
      * Aegis     -> governs risk (Risk authority: sets preflight limits before risky
                     tool use and reviews a candidate's actual permissions & security
                     controls before release; can constrain or veto)
      * Genesis   -> creates (Agent factory: owns accepted agent design, versioned
                     specification, identity, repository, interfaces, version lineage,
                     and lifecycle; invokes a replaceable bounded coding worker and
                     never self-approves generated code)
      * Forge     -> evaluates (checks frozen artifact integrity, static safety,
                     isolated candidate tests, and independently supplied acceptance tests)
      * Chronicle -> remembers (Durable memory: stores authoritative lifecycle records,
                     decisions, evidence references, policy versions, artifact hashes,
                     evaluations, approval, deployment, and rollback history; makes a
                     case restartable and auditable)

  - 8-Stage Persistent Case Workflow:
      1. TRIGGER
      2. NEXUS_CASE
      3. AEGIS_PREFLIGHT_AND_ATLAS_DOSSIER
      4. NEXUS_DECISION (repair | extend | tool | create | defer)
      5. GENESIS_SPEC_AND_ISOLATED_BUILD (Bounded Coding Worker Steps 0..3)
      6. INDEPENDENT_REVIEWS (Forge artifact review + Aegis permission boundary)
      7. HUMAN_RELEASE_AND_CANARY_ROLLBACK (Human approves exact artifact_hash for staged repository materialization)
      8. CHRONICLE_OUTCOME (Durable outcome & version lineage)

  - Safety Principle:
      NEVER TURN AN OUTAGE INTO SUCCESS. If a required dependency is unavailable,
      report unavailable. If evidence is insufficient, defer. If Aegis blocks a
      high-risk action, preserve the blocked state.
"""
from __future__ import annotations

import logging
import re
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_GENESIS_ROOT = Path(__file__).resolve().parents[1]
if str(_GENESIS_ROOT) not in sys.path:
    sys.path.insert(0, str(_GENESIS_ROOT))

try:
    from Genesis.core.factory import AgentFactory  # type: ignore
except ImportError:
    from core.factory import AgentFactory  # type: ignore

log = logging.getLogger("genesis.control_plane")

try:
    from Genesis.core.control_plane_contracts import (
        CODING_WORKER_STEPS,
        VALID_DECISIONS,
        WORKFLOW_STAGES,
        build_durable_handoff,
        normalize_acceptance_test_files,
        utc_iso as _utc_iso,
    )
    from Genesis.core.control_plane_store import GenesisControlPlaneStore
except ImportError:
    from core.control_plane_contracts import (  # type: ignore
        CODING_WORKER_STEPS,
        VALID_DECISIONS,
        WORKFLOW_STAGES,
        build_durable_handoff,
        normalize_acceptance_test_files,
        utc_iso as _utc_iso,
    )
    from core.control_plane_store import GenesisControlPlaneStore  # type: ignore


class GenesisControlPlane:
    """
    Durable control plane for ecosystem capability building.
    Persists Atlas-grounded specifications, resumable design progress,
    later candidate reviews, hash-bound human release approvals,
    rollback history, and typed handoff envelopes.
    """

    def __init__(
        self,
        factory: Optional[AgentFactory] = None,
        chronicle: Any = None,
        atlas: Any = None,
        aegis: Any = None,
        nexus: Any = None,
        forge: Any = None,
        storage_dir: Optional[Path] = None,
    ):
        self._genesis_root = Path(__file__).resolve().parents[1]
        self._eco_root = self._genesis_root.parent
        self.storage_dir = Path(storage_dir or (self._genesis_root / "memory" / "control_plane"))
        self._lock = threading.RLock()

        self.chronicle = chronicle
        self.store = GenesisControlPlaneStore(self.storage_dir, chronicle)
        self.atlas = atlas
        self.aegis = aegis
        self.nexus = nexus
        self.forge = forge
        self.factory = factory or AgentFactory(
            chronicle=chronicle,
            atlas=atlas,
            aegis=aegis,
            nexus=nexus,
            output_root=str(self._eco_root),
        )

        self._cases: Dict[str, Dict[str, Any]] = {}
        self._specs: Dict[str, Dict[str, Any]] = {}
        self._load()

    # ── Persistence ──────────────────────────────────────────────────────

    def _load(self) -> None:
        with self._lock:
            self._cases, self._specs = self.store.load()

    def _persist(self) -> None:
        with self._lock:
            self.store.persist(self._cases, self._specs)

    def _store_artifact(self, artifact_hash: str, spec: Dict[str, Any],
                        blueprint: Dict[str, Any], files: Dict[str, str]) -> Path:
        return self.store.store_artifact(artifact_hash, spec, blueprint, files)

    def _load_artifact(self, artifact_hash: str) -> Optional[Dict[str, Any]]:
        return self.store.load_artifact(artifact_hash)

    def _append_handoff_ledger(self, handoff: Dict[str, Any]) -> None:
        self.store.append_handoff(handoff)

    def _record_chronicle_event(self, case_id: str, stage: str, summary: str, tags: List[str]) -> Optional[str]:
        return self.store.record_chronicle_event(case_id, stage, summary, tags)

    # ── Stage-by-Stage Execution Engine ──────────────────────────────────

    def open_case(
        self,
        *,
        title: str,
        domain: str,
        trigger_type: str = "unmet_user_request",
        problem_statement: str = "",
        requested_by: str = "operator",
        parent_case_id: Optional[str] = None,
        preferred_decision: str = "auto",
        proposed_name: Optional[str] = None,
        capabilities: Optional[List[str]] = None,
        acceptance_test_files: Optional[Dict[str, str]] = None,
        security_level: str = "standard",
        worker_step: int = 0,
        auto_advance_to_review: bool = False,
    ) -> Dict[str, Any]:
        clean_title = (title or "").strip()
        clean_domain = re.sub(r"[^a-z0-9_]+", "_", (domain or "").strip().lower()).strip("_")
        if not clean_title or not clean_domain:
            return {
                "status": "blocked",
                "message": "Both a capability case title and a target domain are required to open a durable Genesis case.",
            }

        try:
            clean_acceptance = normalize_acceptance_test_files(acceptance_test_files)
        except ValueError as exc:
            return {"status": "blocked", "message": str(exc)}
        with self._lock:
            case_id = f"CASE-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
            now = time.time()
            agent_name = (
                re.sub(r"[^A-Za-z0-9_]+", "", (proposed_name or "").strip())
                or "".join(part.capitalize() for part in clean_domain.split("_") if part) + "Specialist"
            )
            default_caps = capabilities or [
                f"{clean_domain}.analyze",
                f"{clean_domain}.verify_evidence",
                f"{clean_domain}.report_dossier",
            ]

            case: Dict[str, Any] = {
                "case_id": case_id,
                "parent_case_id": parent_case_id,
                "title": clean_title,
                "domain": clean_domain,
                "proposed_name": agent_name,
                "proposed_name_was_supplied": bool(proposed_name and proposed_name.strip()),
                "trigger_type": trigger_type,
                "problem_statement": problem_statement or clean_title,
                "requested_by": requested_by,
                "preferred_decision": preferred_decision,
                "security_level": security_level,
                "requested_capabilities": default_caps,
                "requested_capabilities_were_supplied": capabilities is not None,
                "acceptance_test_files": clean_acceptance,
                "worker_step": max(0, min(3, int(worker_step))),
                "current_stage": "TRIGGER",
                "current_stage_index": 1,
                "lifecycle_status": "open",
                "decision": None,
                "acceptance_criteria": [],
                "aegis_preflight": None,
                "atlas_dossier": None,
                "specification": None,
                "coding_worker_run": None,
                "forge_evaluation": None,
                "aegis_security_review": None,
                "release_approval": None,
                "chronicle_outcome": None,
                "handoffs": [],
                "created_at": _utc_iso(now),
                "updated_at": _utc_iso(now),
            }

            # Stage 1 Handoff: TRIGGER -> NEXUS
            h1 = build_durable_handoff(
                case_id=case_id,
                parent_case_id=parent_case_id,
                stage="TRIGGER",
                sender=requested_by,
                recipient="nexus",
                objective=f"Open capability case for domain '{clean_domain}': {clean_title}",
                allowed_actions=["check_coverage", "deduplicate_case", "classify_failure_surface"],
                data_classification="internal_telemetry",
                evidence_references=[f"trigger:{trigger_type}", f"domain:{clean_domain}"],
                trust_labels=["operator_submitted", "durable_case_opened"],
                required_output_fields=["coverage_check", "duplicate_cases", "surface_classification"],
                status="complete",
                output_summary=f"Opened case {case_id} from trigger '{trigger_type}' in domain '{clean_domain}'.",
                output_payload={
                    "trigger_type": trigger_type,
                    "domain": clean_domain,
                    "problem_statement": case["problem_statement"],
                },
            )
            case["handoffs"].append(h1)
            self._append_handoff_ledger(h1)

            self._cases[case_id] = case
            self._persist()
            self._record_chronicle_event(
                case_id,
                "TRIGGER",
                f"Opened capability case '{clean_title}' (domain={clean_domain}, trigger={trigger_type}).",
                [clean_domain, trigger_type],
            )

            if auto_advance_to_review:
                self.advance_case(case_id, target_stage="INDEPENDENT_REVIEWS")

            return {"status": "complete", "case": self._cases[case_id]}

    def advance_case(
        self,
        case_id: str,
        *,
        target_stage: Optional[str] = None,
        override_decision: Optional[str] = None,
        worker_step: Optional[int] = None,
        acceptance_test_files: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        Advances a durable case through the governed workflow up to `target_stage`
        (or one stage forward if `target_stage` is omitted).
        Never auto-approves Stage 7 (HUMAN_RELEASE_AND_CANARY_ROLLBACK).
        """
        with self._lock:
            case = self._cases.get(case_id)
            if not case:
                return {"status": "unavailable", "message": f"Case '{case_id}' was not found in Genesis durable storage."}

            if acceptance_test_files is not None:
                try:
                    new_tests = normalize_acceptance_test_files(acceptance_test_files)
                except ValueError as exc:
                    return {"status": "blocked", "message": str(exc)}
                worker = case.get("coding_worker_run") or {}
                if worker.get("artifact_hash") and new_tests != case.get("acceptance_test_files", {}):
                    return {"status": "blocked", "message": "Acceptance tests are frozen into the reviewed artifact; open a new case to change them."}
                if new_tests and new_tests != case.get("acceptance_test_files", {}):
                    self._record_chronicle_event(case_id, "ACCEPTANCE_TESTS",
                        f"Operator supplied {len(new_tests)} independent acceptance test file(s) before synthesis.",
                        ["operator_acceptance_tests"])
                    case["acceptance_test_files"] = new_tests
                    case["updated_at"] = _utc_iso()
                    self._persist()

            if worker_step is not None:
                case["worker_step"] = max(0, min(3, int(worker_step)))
            if override_decision and override_decision in VALID_DECISIONS:
                case["preferred_decision"] = override_decision

            if case["lifecycle_status"] in ("blocked", "rejected", "failed", "deferred"):
                if not override_decision:
                    return {
                        "status": case["lifecycle_status"],
                        "case": case,
                        "message": f"Case {case_id} is halted at {case['current_stage']} with status '{case['lifecycle_status']}'.",
                    }

            curr_idx = WORKFLOW_STAGES.index(case["current_stage"]) if case["current_stage"] in WORKFLOW_STAGES else 0
            if target_stage and target_stage in WORKFLOW_STAGES:
                goal_idx = WORKFLOW_STAGES.index(target_stage)
            else:
                goal_idx = min(curr_idx + 1, WORKFLOW_STAGES.index("INDEPENDENT_REVIEWS"))

            # Stage 7 & 8 require explicit human release approval call
            max_automated_idx = WORKFLOW_STAGES.index("INDEPENDENT_REVIEWS")
            goal_idx = min(goal_idx, max_automated_idx)

            spec_stage = "GENESIS_SPEC_AND_ISOLATED_BUILD"
            if case.get("current_stage") == spec_stage:
                spec = case.get("specification") or {}
                if spec.get("schema") == "genesis.research_backed_build_spec.v1":
                    return {
                        "status": "specification_ready",
                        "case": case,
                        "message": "The research-backed specification is ready for review. Code generation has not started.",
                    }
                # Stage 5 is resumable: retry the unfinished outline/file batch
                # from durable progress rather than skipping ahead to review.
                step_res = self._run_single_stage(case, spec_stage)
                self._persist()
                return {
                    "status": case.get("lifecycle_status", "specification_in_progress"),
                    "case": case,
                    "message": step_res.get("message", "Genesis specification work resumed."),
                }

            while curr_idx < goal_idx:
                next_stage = WORKFLOW_STAGES[curr_idx + 1]
                step_res = self._run_single_stage(case, next_stage)
                if step_res.get("halted"):
                    self._persist()
                    return {
                        "status": case["lifecycle_status"],
                        "case": case,
                        "message": step_res.get("message", f"Halted at {next_stage}"),
                    }
                curr_idx = WORKFLOW_STAGES.index(case["current_stage"])

            self._persist()
            return {
                "status": case["lifecycle_status"],
                "case": case,
                "human_summary": self._build_case_human_summary(case),
            }

    def _run_single_stage(self, case: Dict[str, Any], stage_name: str) -> Dict[str, Any]:
        try:
            from Genesis.core.control_plane_stages import run_single_stage
        except ImportError:
            from core.control_plane_stages import run_single_stage  # type: ignore
        return run_single_stage(self, case, stage_name)

    # ── Stage 7 & 8: Human Release Approval & Chronicle Outcome ──────────

    def approve_and_deploy_case(
        self,
        case_id: str,
        *,
        human_approver: str = "operator",
        release_scope: str = "staged_repository",
        human_confirm: bool = False,
        approved_artifact_hash: str = "",
    ) -> Dict[str, Any]:
        try:
            from Genesis.core.control_plane_release import approve_and_deploy_case
        except ImportError:
            from core.control_plane_release import approve_and_deploy_case  # type: ignore
        return approve_and_deploy_case(
            self, case_id, human_approver=human_approver,
            release_scope=release_scope, human_confirm=human_confirm,
            approved_artifact_hash=approved_artifact_hash,
        )

    def rollback_case(self, case_id: str, *, reason: str = "Operator requested rollback") -> Dict[str, Any]:
        try:
            from Genesis.core.control_plane_release import rollback_case
        except ImportError:
            from core.control_plane_release import rollback_case  # type: ignore
        return rollback_case(self, case_id, reason=reason)

    # ── Query & Dashboard Snapshot Builders ──────────────────────────────

    def _build_case_human_summary(self, case: Dict[str, Any]) -> str:
        cid = case["case_id"]
        stage = case["current_stage"]
        status = case["lifecycle_status"]
        dec = (case.get("decision") or {}).get("decision") or "pending"
        worker = case.get("coding_worker_run") or {}
        ahash = worker.get("artifact_hash") or "not yet frozen"
        return (
            f"Case {cid} ({case['title']}) is at stage {stage} [{status}]. "
            f"Nexus decision: {dec.upper()}. Build phase: {worker.get('status', 'pending')} "
            f"(artifact={ahash})."
        )

    def list_cases(self) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._cases.values())
            items.sort(key=lambda c: c.get("updated_at", ""), reverse=True)
            return items

    def get_case(self, case_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._cases.get(case_id)

    def get_recent_handoffs(self, limit: int = 25) -> List[Dict[str, Any]]:
        with self._lock:
            all_ho: List[Dict[str, Any]] = []
            for c in self._cases.values():
                for ho in c.get("handoffs", []):
                    all_ho.append(ho)
            all_ho.sort(key=lambda h: h.get("timestamp_unix", 0), reverse=True)
            return all_ho[:limit]

    def get_dashboard_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            cases = self.list_cases()
            reg_stats = self.factory.registry.stats()
            handoffs = self.get_recent_handoffs(limit=20)

            awaiting_count = sum(1 for c in cases if c.get("lifecycle_status") == "awaiting_approval")
            deployed_count = sum(
                1 for c in cases if c.get("lifecycle_status") == "deployed"
            ) + int(reg_stats.get("total_created", 0))
            certified_count = sum(
                1 for c in cases if (c.get("coding_worker_run") or {}).get("sandbox_certified")
            )
            forge_passed_count = sum(
                1
                for c in cases
                if (c.get("forge_evaluation") or {}).get("recommendation") == "promote_to_human_release_gate"
            )

            metrics = {
                "active_cases": str(len(cases)),
                "awaiting_human_release": str(awaiting_count),
                "sandbox_certified": f"{certified_count}/{len(cases)}" if cases else "0/0",
                "forge_aegis_cleared": f"{forge_passed_count}/{len(cases)}" if cases else "0/0",
                "deployed_agents": str(deployed_count),
                "durable_handoffs": str(len(handoffs)),
                # Backward-compatible keys for legacy KPI cards if any test checks them
                "active_strategies": str(len(cases)),
                "avg_return": f"{certified_count} Sandbox Certified",
                "goals_met": f"{forge_passed_count} Forge+Aegis Cleared",
                "backtests_run": f"{len(handoffs)} Durable Handoffs",
                "best_strategy_return": f"{awaiting_count} Awaiting Approval",
                "uptime": "8-Stage Control Plane",
            }

            primary_feed = []
            for c in cases:
                dec = (c.get("decision") or {}).get("decision") or "pending"
                worker = c.get("coding_worker_run") or {}
                primary_feed.append(
                    {
                        "case_id": c["case_id"],
                        "title": f"[{c['case_id']} · Stage {c['current_stage_index']}/8 {c['current_stage']}] {c['title']} — Nexus Decision: {dec.upper()} · Status: {c['lifecycle_status'].upper()}",
                        "source": f"Domain: {c['domain']} · Candidate: {c['proposed_name']} · Artifact: {worker.get('artifact_hash') or 'pending'}",
                        "time": c.get("updated_at") or c.get("created_at"),
                    }
                )

            secondary_feed = []
            for ho in handoffs[:12]:
                secondary_feed.append(
                    {
                        "handoff_id": ho["handoff_id"],
                        "title": f"[{ho['stage']} · {ho['sender'].upper()} → {ho['recipient'].upper()}] {ho['output_summary']}",
                        "source": f"Case {ho['case_id']} · Policy: {ho['policy_version']} · Status: {ho['status'].upper()}",
                        "time": ho.get("timestamp"),
                    }
                )

            return {
                "id": "genesis",
                "agent": "genesis",
                "name": "Genesis",
                "repository": "Genesis",
                "domain": "Agent Factory & Durable Capability Control Plane",
                "status": "available",
                "running": True,
                "architecture_version": "UNIVERSE_V2_GENESIS_CONTROL_PLANE",
                "overview": (
                    f"Genesis Durable Control-Plane active: {len(cases)} capability cases tracked across the 8-stage workflow "
                    f"({certified_count} sandbox-certified, {forge_passed_count} cleared by independent Forge & Aegis review, "
                    f"{awaiting_count} awaiting human release approval, {len(handoffs)} typed durable handoffs logged)."
                ),
                "workflow_stages": WORKFLOW_STAGES,
                "coding_worker_ladder": list(CODING_WORKER_STEPS.values()),
                "role_separation": {
                    "atlas": "Evidence analyst — builds source-linked dossier with corroborating & contradicting evidence",
                    "nexus": "Workflow owner — owns case_id, deduplication, routing, and repair/extend/tool/create/defer decision",
                    "aegis": "Risk authority — sets preflight limits and audits candidate permission boundaries; can constrain or veto",
                    "genesis": "Agent factory — writes versioned specification, invokes isolated bounded coding worker, never self-approves",
                    "forge": "Evaluation lab — validates frozen artifact integrity, static safety, isolated candidate tests, and independent acceptance tests",
                    "chronicle": "Durable memory — records authoritative lifecycle, artifact hashes, approvals, deployments, and rollbacks",
                },
                "metrics": metrics,
                **metrics,
                "cases": cases,
                "durable_handoffs_feed": handoffs,
                "control_plane": {
                    "cases": cases,
                    "durable_handoffs": handoffs,
                    "workflow_stages": WORKFLOW_STAGES,
                    "coding_worker_ladder": list(CODING_WORKER_STEPS.values()),
                },
                "registry": reg_stats,
                "strategy_blueprints": primary_feed,
                "activity_feed": secondary_feed,
                "feed": primary_feed,
            }

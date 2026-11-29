"""Human-approved release and rollback lifecycle for Genesis cases."""
from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Dict

try:
    from Genesis.core.control_plane_contracts import (
        build_durable_handoff,
        compute_artifact_hash as _compute_artifact_hash,
        utc_iso as _utc_iso,
    )
    from Genesis.core.synthesis import _class_name, _module_name
except ImportError:
    from core.control_plane_contracts import (  # type: ignore
        build_durable_handoff,
        compute_artifact_hash as _compute_artifact_hash,
        utc_iso as _utc_iso,
    )
    from core.synthesis import _class_name, _module_name  # type: ignore

log = logging.getLogger("genesis.control_plane.release")

def approve_and_deploy_case(
    self,
    case_id: str,
    *,
    human_approver: str = "operator",
    release_scope: str = "staged_repository",
    human_confirm: bool = False,
    approved_artifact_hash: str = "",
) -> Dict[str, Any]:
    """
    Executes Stage 7 and Stage 8 only after authenticated caller approval of the exact frozen hash.
    """
    with self._lock:
        case = self._cases.get(case_id)
        if not case:
            return {"status": "unavailable", "message": f"Case '{case_id}' not found."}
        if case.get("lifecycle_status") == "deployed_chronicle_pending":
            release = case.get("release_approval") or {}
            artifact_hash = str(release.get("approved_artifact_hash") or "")
            if (not human_confirm or release_scope != "staged_repository"
                    or not artifact_hash or approved_artifact_hash != artifact_hash):
                return {"status": "blocked", "message": "Chronicle outcome reconciliation requires the same explicit approval and exact artifact hash; no files will be materialized again."}
            try:
                memory_id = self._record_chronicle_event(
                    case_id, "CHRONICLE_OUTCOME",
                    f"Reconciled deployed {case.get('proposed_name')} v{release.get('registered_version')} (identity={release.get('identity_id')}, hash={artifact_hash}, scope=staged_repository) after the original final Chronicle write was unavailable.",
                    ["deployed", str(case.get("proposed_name", "")).lower(), artifact_hash],
                )
            except Exception as exc:
                return {"status": "unavailable", "case": case,
                        "message": f"Repository is already materialized; Chronicle outcome remains pending ({type(exc).__name__}). Retry this reconciliation later."}
            outcome = {
                "chronicle_memory_id": memory_id, "case_id": case_id,
                "agent_name": case.get("proposed_name"),
                "identity_id": release.get("identity_id"),
                "version": release.get("registered_version"),
                "artifact_hash": artifact_hash, "release_scope": release_scope,
                "rollback_snapshot_available": True, "recorded_at": _utc_iso(),
            }
            case["chronicle_outcome"] = outcome
            case["current_stage"] = "CHRONICLE_OUTCOME"
            case["current_stage_index"] = 8
            case["lifecycle_status"] = "deployed"
            case["updated_at"] = _utc_iso()
            handoff = build_durable_handoff(
                case_id=case_id, parent_case_id=case.get("parent_case_id"),
                stage="CHRONICLE_OUTCOME", sender="genesis", recipient="chronicle",
                objective=f"Reconcile the durable outcome for {case.get('proposed_name')} v{release.get('registered_version')}.",
                allowed_actions=["store_authoritative_lineage"],
                data_classification="internal_telemetry",
                evidence_references=[str(memory_id), artifact_hash],
                trust_labels=["chronicle_durable_outcome", "reconciled_after_retry"],
                required_output_fields=["chronicle_memory_id", "version", "artifact_hash"],
                status="deployed", output_summary=f"Chronicle recorded reconciled outcome {memory_id}.",
                output_payload=outcome,
            )
            case["handoffs"].append(handoff)
            self._append_handoff_ledger(handoff)
            self._persist()
            return {"status": "deployed", "case": case,
                    "human_summary": self._build_case_human_summary(case)}
        if not human_confirm:
            return {"status": "blocked", "message": "Explicit human confirmation (human_confirm=True) is required by Book VI."}
        if release_scope != "staged_repository":
            return {"status": "blocked", "message": "Only staged_repository materialization is supported; automatic canary execution is not implemented."}
        if case.get("lifecycle_status") != "awaiting_approval":
            return {
                "status": "blocked",
                "message": f"Case {case_id} is in state '{case.get('lifecycle_status')}' (stage {case.get('current_stage')}). It must pass Stage 6 INDEPENDENT_REVIEWS before human deployment.",
            }

        worker_run = case.get("coding_worker_run") or {}
        spec = case.get("specification") or {}
        artifact_hash = str(worker_run.get("artifact_hash") or "")
        if not artifact_hash or approved_artifact_hash != artifact_hash:
            return {"status": "blocked", "message": "Approval must include the exact frozen artifact hash shown for this case."}
        forge_review = case.get("forge_evaluation") or {}
        aegis_review = case.get("aegis_security_review") or {}
        if (forge_review.get("artifact_hash") != artifact_hash
                or forge_review.get("recommendation") != "advance_to_human_release"
                or not aegis_review.get("approved")
                or aegis_review.get("artifact_hash") != artifact_hash):
            return {"status": "blocked", "message": "Forge and Aegis must both have passing reviews for this exact artifact hash."}

        try:
            frozen = self._load_artifact(artifact_hash)
        except Exception as exc:
            return {"status": "rejected", "message": f"Frozen artifact integrity check failed: {type(exc).__name__}."}
        if not frozen or not isinstance(frozen.get("files"), dict):
            return {"status": "unavailable", "message": "Frozen artifact contents are unavailable; no regeneration or substitute code will be deployed."}
        if _compute_artifact_hash(frozen["files"], frozen.get("specification") or {}) != artifact_hash:
            return {"status": "rejected", "message": "Frozen artifact bytes no longer match the reviewed hash."}
        birth_record_id = worker_run.get("birth_record_id")

        # Re-hydrate the exact saved bytes after restart; never regenerate reviewed code.
        if not birth_record_id or birth_record_id not in self.factory._pending:
            bp = frozen.get("blueprint")
            if not isinstance(bp, dict) or bp.get("name") != case.get("proposed_name"):
                return {"status": "rejected", "message": "Frozen blueprint does not match the case identity."}
            cert = self.factory.sandbox.certify(
                frozen["files"], _module_name(bp["name"]), _class_name(bp["name"])
            )
            if not cert.get("certified"):
                return {"status": cert.get("status", "blocked"), "message": "The frozen artifact did not pass re-certification after restart."}
            self.factory._blueprints[bp["blueprint_id"]] = bp
            birth_record_id = f"birth-{uuid.uuid4().hex[:10]}"
            self.factory._pending[birth_record_id] = {
                "record_id": birth_record_id,
                "blueprint_id": bp["blueprint_id"],
                "case_id": case_id,
                "agent_name": bp["name"],
                "artifact_hash": artifact_hash,
                "synthesis_files": frozen["files"],
                "certification": cert,
                "awaiting_deploy_approval": True,
                "deployed": False,
                "started_at": time.time(),
            }
        pending = self.factory._pending[birth_record_id]
        if (pending.get("artifact_hash") != artifact_hash
                or pending.get("synthesis_files") != frozen["files"]):
            return {"status": "rejected", "message": "Pending deployment bytes do not match the approved frozen artifact."}

        # Chronicle must durably record the exact human approval before any
        # repository side effect occurs. The record describes an attempt,
        # not a completed deployment.
        try:
            approval_memory_id = self._record_chronicle_event(
                case_id, "RELEASE_APPROVAL",
                f"Operator {human_approver!r} approved staged materialization of frozen artifact {artifact_hash}; deployment attempt is pending.",
                ["release_approved", artifact_hash],
            )
        except Exception as exc:
            return {"status": "unavailable", "message": f"Chronicle could not persist the approval record; no files were materialized ({type(exc).__name__})."}

        deploy_res = self.factory.deploy(birth_record_id, human_confirm=True)
        if deploy_res.get("status") != "deployed":
            try:
                self._record_chronicle_event(
                    case_id, "RELEASE_MATERIALIZATION_FAILED",
                    f"Approved artifact {artifact_hash} was not materialized: {deploy_res.get('message', 'deployment failed')}.",
                    ["release_failed", artifact_hash],
                )
            except Exception:
                log.exception("Could not persist Genesis materialization failure for case %s", case_id)
            return {
                "status": "failed",
                "message": deploy_res.get("message", "Deployment failed."),
                "case": case,
            }

        now = time.time()
        release_info = {
            "approved_by": human_approver,
            "approved_artifact_hash": artifact_hash,
            "approval_memory_id": approval_memory_id,
            "policy_version": "aegis.control_plane.v2",
            "destination": deploy_res.get("path"),
            "release_scope": release_scope,
            "post_deploy_canary": "not_implemented",
            "registered_version": deploy_res.get("version", 1),
            "identity_id": deploy_res.get("identity_id"),
            "rollback_ready": int(deploy_res.get("version", 1)) > 1,
            "rollback_snapshot_archived": True,
            "approved_at": _utc_iso(now),
        }
        case["release_approval"] = release_info
        case["current_stage"] = "HUMAN_RELEASE_AND_CANARY_ROLLBACK"
        case["current_stage_index"] = 7

        ho7 = build_durable_handoff(
            case_id=case_id,
            parent_case_id=case.get("parent_case_id"),
            stage="HUMAN_RELEASE_AND_CANARY_ROLLBACK",
            sender=human_approver,
            recipient="genesis",
            objective=f"Approve release of {case['proposed_name']} v{release_info['registered_version']} ({artifact_hash}) under scope '{release_scope}'.",
            allowed_actions=["materialize_repository", "register_version_lineage", "record_rollback_metadata"],
            data_classification="internal_telemetry",
            evidence_references=[artifact_hash, str(release_info["identity_id"])],
            trust_labels=["human_sovereignty_confirmed", "exact_artifact_hash_approved"],
            required_output_fields=["path", "version", "identity_id"],
            status="deployed",
            output_summary=(
                f"Human release owner '{human_approver}' approved artifact {artifact_hash}. "
                f"Deployed {case['proposed_name']} v{release_info['registered_version']} ({release_scope}) with rollback snapshot."
            ),
            output_payload=release_info,
        )
        case["handoffs"].append(ho7)
        self._append_handoff_ledger(ho7)

        # Stage 8: CHRONICLE_OUTCOME
        try:
            mem_id = self._record_chronicle_event(
                case_id,
                "CHRONICLE_OUTCOME",
                (
                    f"Deployed {case['proposed_name']} v{release_info['registered_version']} "
                    f"(identity={release_info['identity_id']}, hash={artifact_hash}, scope={release_scope}) "
                    f"after Nexus decision, Atlas dossier, actual Forge artifact review, Aegis boundary audit, and human approval."
                ),
                ["deployed", case["proposed_name"].lower(), str(artifact_hash)],
            )
        except Exception as exc:
            case["lifecycle_status"] = "deployed_chronicle_pending"
            case["chronicle_outcome"] = {
                "status": "unavailable", "approval_memory_id": approval_memory_id,
                "message": f"Repository materialized, but final Chronicle outcome write failed ({type(exc).__name__}).",
            }
            case["updated_at"] = _utc_iso()
            self._persist()
            return {"status": "unavailable", "case": case,
                    "message": "Repository materialized after recorded approval, but Chronicle could not record the final outcome. Reconcile Chronicle before any further release action."}
        outcome = {
            "chronicle_memory_id": mem_id,
            "case_id": case_id,
            "agent_name": case["proposed_name"],
            "identity_id": release_info["identity_id"],
            "version": release_info["registered_version"],
            "artifact_hash": artifact_hash,
            "policy_version": "aegis.control_plane.v2",
            "release_scope": release_scope,
            "rollback_snapshot_available": True,
            "recorded_at": _utc_iso(now),
        }
        case["chronicle_outcome"] = outcome
        case["current_stage"] = "CHRONICLE_OUTCOME"
        case["current_stage_index"] = 8
        case["lifecycle_status"] = "deployed"
        case["updated_at"] = _utc_iso(now)

        ho8 = build_durable_handoff(
            case_id=case_id,
            parent_case_id=case.get("parent_case_id"),
            stage="CHRONICLE_OUTCOME",
            sender="genesis",
            recipient="chronicle",
            objective=f"Persist authoritative lifecycle outcome for {case['proposed_name']} v{release_info['registered_version']}.",
            allowed_actions=["store_authoritative_lineage"],
            data_classification="internal_telemetry",
            evidence_references=[str(mem_id), str(artifact_hash), str(spec.get("spec_id"))],
            trust_labels=["chronicle_durable_outcome", "auditable_lineage"],
            required_output_fields=["chronicle_memory_id", "version", "artifact_hash"],
            status="deployed",
            output_summary=f"Chronicle recorded durable outcome {mem_id} for {case['proposed_name']} v{release_info['registered_version']}.",
            output_payload=outcome,
        )
        case["handoffs"].append(ho8)
        self._append_handoff_ledger(ho8)
        self._persist()

        return {
            "status": "deployed",
            "case": case,
            "human_summary": self._build_case_human_summary(case),
        }

def rollback_case(self, case_id: str, *, reason: str = "Operator requested rollback") -> Dict[str, Any]:
    """Rollback a deployed artifact, recording intent and outcome in Chronicle."""
    with self._lock:
        case = self._cases.get(case_id)
        if not case:
            return {"status": "unavailable", "message": f"Case '{case_id}' not found."}

        if case.get("lifecycle_status") == "rollback_chronicle_pending":
            rollback_result = case.get("rollback_result") or {}
            try:
                memory_id = self._record_chronicle_event(
                    case_id, "ROLLBACK_OUTCOME",
                    f"Rollback completed for {case.get('proposed_name')}; Chronicle outcome reconciled after retry.",
                    ["rolled_back", str(case.get("proposed_name", "")).lower()],
                )
            except Exception as exc:
                return {"status": "unavailable", "case": case,
                        "message": f"Rollback already completed; Chronicle outcome is still pending ({type(exc).__name__})."}
            case["lifecycle_status"] = "rolled_back"
            case["chronicle_outcome"] = {"status": "complete", "chronicle_memory_id": memory_id}
            case["updated_at"] = _utc_iso()
            self._persist()
            return {"status": "rolled_back", "case": case, "rollback_result": rollback_result,
                    "message": f"Rollback outcome reconciled in Chronicle as {memory_id}."}

        if case.get("lifecycle_status") in ("rollback_in_progress", "rollback_reconciliation_required"):
            return {"status": "unavailable", "case": case,
                    "message": "A prior rollback was interrupted. Inspect the registry and generated files before any retry; Genesis will not repeat an uncertain filesystem action."}

        if case.get("lifecycle_status") != "deployed":
            return {"status": "blocked", "message": "Rollback is available only for a deployed Genesis case."}
        agent_name = case.get("proposed_name") or ""
        reg_entry = self.factory.registry.get(agent_name)
        if not reg_entry:
            return {"status": "unavailable", "message": "The Genesis registry has no deployment record for this case; no rollback was attempted."}

        # Persist the operator intent before changing repository files or registry state.
        try:
            intent_memory_id = self._record_chronicle_event(
                case_id, "ROLLBACK_REQUESTED",
                f"Operator requested rollback of {agent_name}. Reason: {reason}. No rollback action has been applied yet.",
                ["rollback_requested", agent_name.lower()],
            )
        except Exception as exc:
            return {"status": "unavailable", "message": f"Chronicle could not persist rollback intent; no rollback was attempted ({type(exc).__name__})."}

        case["lifecycle_status"] = "rollback_in_progress"
        case["rollback_intent_memory_id"] = intent_memory_id
        case["rollback_reason"] = reason
        case["updated_at"] = _utc_iso()
        self._persist()

        try:
            if int(reg_entry.get("version", 1)) > 1:
                prev_ver = int(reg_entry["version"]) - 1
                target_dir = self.factory.output_root / agent_name
                rollback_result = self.factory.registry.rollback(agent_name, prev_ver, target_dir)
                action_desc = f"Restored {agent_name} files to snapshot v{prev_ver} ({len(rollback_result.get('restored', []))} files)."
            else:
                rollback_result = self.factory.registry.retire(agent_name, reason=reason)
                action_desc = f"Retired generated agent {agent_name} v1 and preserved snapshot lineage."
        except Exception as exc:
            log.exception("Genesis rollback failed for case %s", case_id)
            case["lifecycle_status"] = "rollback_reconciliation_required"
            case["updated_at"] = _utc_iso()
            self._persist()
            try:
                self._record_chronicle_event(
                    case_id, "ROLLBACK_FAILED",
                    f"Rollback attempt failed for {agent_name} after intent {intent_memory_id}: {type(exc).__name__}.",
                    ["rollback_failed", agent_name.lower()],
                )
            except Exception:
                log.exception("Could not persist Genesis rollback failure for case %s", case_id)
            return {"status": "unavailable", "case": case,
                    "message": f"Rollback could not be confirmed ({type(exc).__name__}); inspect the registry and repository before retrying."}

        now = time.time()
        case["lifecycle_status"] = "rollback_chronicle_pending"
        case["rollback_result"] = rollback_result
        case["rollback_intent_memory_id"] = intent_memory_id
        case["updated_at"] = _utc_iso(now)
        self._persist()
        try:
            memory_id = self._record_chronicle_event(
                case_id, "ROLLBACK_OUTCOME",
                f"{action_desc} Reason: {reason}",
                ["rolled_back", agent_name.lower()],
            )
        except Exception as exc:
            return {"status": "unavailable", "case": case,
                    "message": f"Rollback completed, but its Chronicle outcome is pending reconciliation ({type(exc).__name__}). Retry rollback to reconcile; files will not be changed again."}

        case["lifecycle_status"] = "rolled_back"
        case["chronicle_outcome"] = {"status": "complete", "chronicle_memory_id": memory_id}
        case["updated_at"] = _utc_iso(now)
        handoff = build_durable_handoff(
            case_id=case_id,
            parent_case_id=case.get("parent_case_id"),
            stage="HUMAN_RELEASE_AND_CANARY_ROLLBACK",
            sender="operator",
            recipient="chronicle",
            objective=f"Record completed rollback for {agent_name} ({case_id}).",
            allowed_actions=["restore_snapshot", "retire_generated_agent", "log_followup_case"],
            data_classification="internal_telemetry",
            evidence_references=[str(intent_memory_id), str(memory_id)],
            trust_labels=["human_rollback", "chronicle_outcome_recorded"],
            required_output_fields=["rollback_status", "chronicle_memory_id"],
            status="rolled_back",
            output_summary=f"{action_desc} Chronicle recorded outcome as {memory_id}.",
            output_payload={"rollback_result": rollback_result, "reason": reason,
                            "intent_memory_id": intent_memory_id, "chronicle_memory_id": memory_id},
        )
        case["handoffs"].append(handoff)
        self._append_handoff_ledger(handoff)
        self._persist()
        return {"status": "rolled_back", "case": case, "rollback_result": rollback_result,
                "human_summary": f"{action_desc} Chronicle recorded rollback event {memory_id}."}

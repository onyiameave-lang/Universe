"""Shared contracts and deterministic helpers for Genesis case workflows."""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


WORKFLOW_STAGES = [
    "TRIGGER",
    "NEXUS_CASE",
    "AEGIS_PREFLIGHT_AND_ATLAS_DOSSIER",
    "NEXUS_DECISION",
    "GENESIS_SPEC_AND_ISOLATED_BUILD",
    "INDEPENDENT_REVIEWS",
    "HUMAN_RELEASE_AND_CANARY_ROLLBACK",
    "CHRONICLE_OUTCOME",
]

VALID_DECISIONS = ("repair", "extend", "tool", "create", "defer")

VALID_HANDOFF_STATUSES = (
    "complete", "blocked", "unavailable", "rejected", "failed",
    "awaiting_approval", "deployed", "rolled_back",
)

CODING_WORKER_STEPS = {
    0: {
        "step": 0, "code": "STEP_0_READ_ONLY_ANALYST", "title": "Step 0 · Read-Only Analyst",
        "description": "Inspects repository structure and proposes specification & patch plan with zero file writes.",
        "allowed_actions": ["read_repo_manifest", "inspect_interfaces", "propose_spec"],
    },
    1: {
        "step": 1, "code": "STEP_1_ISOLATED_PATCH_AUTHOR", "title": "Step 1 · Isolated Patch Author",
        "description": "Synthesizes URS-compliant candidate files in isolation with AST, safety scan, and static lint gates.",
        "allowed_actions": ["synthesize_isolated_files", "ast_validate", "forbidden_construct_scan", "static_lint"],
    },
    2: {
        "step": 2, "code": "STEP_2_VERIFIED_PR_DRAFTER", "title": "Step 2 · Verified Pull-Request Drafter",
        "description": "Runs isolated certification and freezes a deterministic artifact hash.",
        "allowed_actions": ["synthesize_isolated_files", "ast_validate", "forbidden_construct_scan", "static_lint", "sandbox_subprocess_test", "freeze_artifact_hash"],
    },
    3: {
        "step": 3, "code": "STEP_3_LIMITED_ROUTINE_AUTOMATION", "title": "Step 3 · Limited Routine Automation",
        "description": "Prepares low-risk repository changes under explicit Aegis policy and human approval.",
        "allowed_actions": ["synthesize_isolated_files", "ast_validate", "forbidden_construct_scan", "static_lint", "sandbox_subprocess_test", "freeze_artifact_hash", "stage_repository_change"],
    },
}

PROTECTED_GOVERNANCE_PATHS = (
    "Aegis/security", "Chronicle/memory/authoritative",
    "Nexus/core/institutional_contracts.py", ".env", "firestore.rules",
)


def normalize_acceptance_test_files(raw: Any) -> Dict[str, str]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("Independent acceptance tests must be a path-to-source mapping.")
    normalized: Dict[str, str] = {}
    for name, source in raw.items():
        path = Path(str(name).replace("\\", "/"))
        if (len(path.parts) != 2 or path.parts[0] != "testing"
                or not path.name.startswith("acceptance_test_") or path.suffix != ".py"
                or ".." in path.parts or not isinstance(source, str)):
            raise ValueError("Acceptance tests must use testing/acceptance_test_*.py paths and text source.")
        normalized[path.as_posix()] = source
    return normalized


def utc_iso(ts: Optional[float] = None) -> str:
    value = ts if (ts is not None and ts > 0) else time.time()
    return datetime.fromtimestamp(value, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def compute_artifact_hash(files: Dict[str, str], spec: Dict[str, Any]) -> str:
    digest = hashlib.sha256()
    digest.update(json.dumps(spec, sort_keys=True).encode("utf-8"))
    for rel in sorted(files):
        digest.update(rel.encode("utf-8"))
        digest.update(files[rel].encode("utf-8"))
    return "sha256:" + digest.hexdigest()[:24]


def build_durable_handoff(
    *, case_id: str, parent_case_id: Optional[str], stage: str, sender: str,
    recipient: str, objective: str, allowed_actions: List[str],
    data_classification: str, evidence_references: List[str], trust_labels: List[str],
    required_output_fields: List[str], status: str, output_summary: str,
    output_payload: Optional[Dict[str, Any]] = None,
    policy_version: str = "aegis.control_plane.v2",
    schema_version: str = "genesis.handoff.v2", retry_budget: int = 2,
    ttl_seconds: int = 3600,
) -> Dict[str, Any]:
    """Build a typed, time-bounded handoff envelope with stable idempotency fields."""
    now = time.time()
    normalized_status = status if status in VALID_HANDOFF_STATUSES else "failed"
    identity = f"{case_id}:{stage}:{sender}->{recipient}:{objective}:{int(now // 60)}"
    idem_key = "idem-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
    return {
        "handoff_id": f"ho-{uuid.uuid4().hex[:10]}", "case_id": case_id,
        "parent_case_id": parent_case_id, "stage": stage, "sender": sender,
        "recipient": recipient, "objective": objective,
        "allowed_actions": allowed_actions, "data_classification": data_classification,
        "evidence_references": evidence_references, "trust_labels": trust_labels,
        "expiry_deadline": utc_iso(now + ttl_seconds), "retry_budget": retry_budget,
        "policy_version": policy_version, "schema_version": schema_version,
        "idempotency_key": idem_key, "required_output_fields": required_output_fields,
        "status": normalized_status, "output_summary": output_summary,
        "output_payload": output_payload or {}, "timestamp": utc_iso(now),
        "timestamp_unix": round(now, 3),
    }

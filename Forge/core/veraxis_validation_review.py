"""Forge's deterministic hold gate for Veraxis candidate validation evidence."""
from __future__ import annotations

import re
from typing import Any, Dict


_PINNED_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")


def review_veraxis_validation(context: Dict[str, Any]) -> Dict[str, Any]:
    task = context.get("task_record")
    report = context.get("validation_report")
    if not isinstance(task, dict) or not isinstance(report, dict):
        return {"status": "blocked", "recommendation": "hold",
                "message": "Chronicle task and validation report are both required."}
    if (task.get("kind") != "patch" or report.get("schema") != "veraxis.validation_report.v1"
            or task.get("task_id") != report.get("task_id")
            or report.get("status") != "complete"):
        return {"status": "rejected", "recommendation": "hold",
                "message": "Task identity or report schema does not match."}
    proposal = next((event.get("details", {}) for event in reversed(task.get("events", []))
                     if event.get("event") == "patch_proposal_recorded"), {})
    applied = next((event.get("details", {}) for event in reversed(task.get("events", []))
                    if event.get("event") == "patch_applied_in_worktree"), {})
    if (not proposal or not applied
            or proposal.get("patch_sha256") != report.get("patch_sha256")
            or proposal.get("base_commit") != report.get("base_commit")
            or applied.get("patch_sha256") != report.get("patch_sha256")):
        return {"status": "rejected", "recommendation": "hold",
                "message": "Validation evidence is not bound to the proposed and applied patch hashes."}
    if (report.get("execution") != "docker_no_network_read_only_candidate_mount"
            or not _PINNED_DIGEST.fullmatch(str(report.get("image_digest") or ""))):
        return {"status": "blocked", "recommendation": "hold",
                "message": "Validation did not report the required restricted, digest-pinned sandbox."}
    checks = report.get("checks")
    if not isinstance(checks, dict) or not checks:
        return {"status": "blocked", "recommendation": "hold",
                "message": "No validation check evidence was supplied."}
    if any(not isinstance(item, dict) or item.get("status") not in {"passed", "not_applicable"}
           for item in checks.values()):
        return {"status": "blocked", "recommendation": "hold",
                "message": "One or more candidate checks did not pass."}
    if report.get("candidate_authored_tests_are_independent") is not False:
        return {"status": "blocked", "recommendation": "hold",
                "message": "Candidate test authorship must be explicitly marked non-independent."}
    acceptance = checks.get("independent_acceptance")
    suite_digest = str(report.get("acceptance_suite_sha256") or "")
    if (not isinstance(acceptance, dict) or acceptance.get("status") != "passed"
            or acceptance.get("suite_sha256") != suite_digest
            or not _PINNED_DIGEST.fullmatch("sha256:" + suite_digest)
            or not isinstance(acceptance.get("suite_file_count"), int)
            or isinstance(acceptance.get("suite_file_count"), bool)
            or acceptance.get("suite_file_count", 0) < 1):
        return {"status": "blocked", "recommendation": "hold",
                "message": "A passing, owner-controlled acceptance suite with a recorded digest is required."}
    return {
        "schema": "forge.veraxis_validation_review.v1",
        "status": "complete",
        "recommendation": "advance_to_aegis_review",
        "verified": {
            "task_identity": True,
            "base_commit_binding": True,
            "patch_hash_binding": True,
            "sandbox_claim_present": True,
            "candidate_checks_passed": True,
            "independent_acceptance": True,
        },
        "message": "Candidate and owner-controlled acceptance checks passed. Forge recommends Aegis review; this does not authorize release.",
        "reviewed_by": "forge.veraxis_validation_review.v1",
    }

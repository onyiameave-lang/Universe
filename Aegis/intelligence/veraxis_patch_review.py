"""Deterministic Aegis security gate for Veraxis patch candidates."""
from __future__ import annotations

import hashlib
import re
from typing import Any, Dict


_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_MAX_FILES = 40
_MAX_FILE_BYTES = 48_000


def review_veraxis_patch(context: Dict[str, Any], scanner: Any) -> Dict[str, Any]:
    """Review exact candidate bytes bound to the applied worktree and test report.

    This is a source scan, not a proof of correctness. A clean result only moves
    the task to human release review; it never merges or publishes the patch.
    """
    task = context.get("task_record")
    report = context.get("validation_report")
    files = context.get("candidate_files")
    if not isinstance(task, dict) or not isinstance(report, dict) or not isinstance(files, dict):
        return _blocked("Task, validation report, and candidate source are required.")
    task_id = task.get("task_id")
    if (task.get("kind") != "patch" or task.get("state") != "aegis_review_pending"
            or report.get("schema") != "veraxis.validation_report.v1"
            or report.get("status") != "complete" or report.get("task_id") != task_id):
        return _blocked("Task state or validation report identity is not eligible for Aegis review.")
    events = task.get("events") if isinstance(task.get("events"), list) else []
    applied = next((event.get("details", {}) for event in reversed(events)
                    if event.get("event") == "patch_applied_in_worktree"), {})
    proposal = next((event.get("details", {}) for event in reversed(events)
                     if event.get("event") == "patch_proposal_recorded"), {})
    patch_hash = report.get("patch_sha256")
    if (not _SHA256.fullmatch(str(patch_hash or ""))
            or patch_hash != proposal.get("patch_sha256")
            or patch_hash != applied.get("patch_sha256")
            or report.get("base_commit") != proposal.get("base_commit")):
        return _blocked("Validation report is not bound to the proposed and applied patch.")
    checks = report.get("checks")
    acceptance = checks.get("independent_acceptance") if isinstance(checks, dict) else None
    suite_digest = report.get("acceptance_suite_sha256")
    image_digest = str(report.get("image_digest") or "")
    if (report.get("execution") != "docker_no_network_read_only_candidate_mount"
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", image_digest)
            or not isinstance(checks, dict) or not checks
            or any(not isinstance(item, dict) or item.get("status") not in {"passed", "not_applicable"}
                   or item.get("ok") is not True for item in checks.values())):
        return _blocked("Sandbox identity or one or more validation checks did not pass.")
    if (not isinstance(acceptance, dict) or acceptance.get("status") != "passed"
            or not _SHA256.fullmatch(str(suite_digest or ""))
            or acceptance.get("suite_sha256") != suite_digest
            or not isinstance(acceptance.get("suite_file_count"), int)
            or isinstance(acceptance.get("suite_file_count"), bool)
            or acceptance.get("suite_file_count", 0) < 1):
        return _blocked("Owner-controlled acceptance evidence is missing or does not match.")

    expected = report.get("candidate_file_sha256")
    changed_paths = applied.get("changed_paths")
    if (not isinstance(expected, dict) or not isinstance(changed_paths, list)
            or not changed_paths or len(changed_paths) > _MAX_FILES
            or set(files) != set(changed_paths) or set(expected) != set(changed_paths)):
        return _blocked("Candidate file set does not exactly match changed paths and validation digests.")

    reports = []
    for path in sorted(changed_paths):
        source = files.get(path)
        if not isinstance(path, str) or not isinstance(source, str):
            return _blocked("Candidate files must be bounded UTF-8 source text.")
        encoded = source.encode("utf-8")
        digest = hashlib.sha256(encoded).hexdigest()
        if len(encoded) > _MAX_FILE_BYTES or not _SHA256.fullmatch(str(expected.get(path) or "")):
            return _blocked("Candidate file size or digest metadata is invalid.")
        if digest != expected[path]:
            return _blocked("Candidate source bytes changed after validation.")
        scan = scanner.scan_source(source, path)
        if not isinstance(scan, dict):
            return _blocked("Aegis source scanner returned an invalid report.")
        findings = scan.get("findings") if isinstance(scan.get("findings"), list) else []
        reports.append({
            "path": path,
            "sha256": digest,
            "passed": scan.get("passed") is True and not findings,
            "risk_level": str(scan.get("risk_level") or "unknown"),
            "finding_count": len(findings),
            "rules": sorted({str(item.get("rule", "unknown"))[:100]
                              for item in findings if isinstance(item, dict)})[:30],
        })
    passed = all(item["passed"] for item in reports)
    return {
        "schema": "aegis.veraxis_patch_review.v1",
        "status": "complete" if passed else "rejected",
        "recommendation": "awaiting_human_release_review" if passed else "hold_for_security_findings",
        "task_id": task_id,
        "patch_sha256": patch_hash,
        "candidate_files": reports,
        "owner_acceptance_sha256": suite_digest,
        "owner_acceptance_passed": True,
        "message": ("Aegis source checks are clean. Human release review is still required."
                    if passed else "Aegis found source policy findings; hold this patch for remediation."),
    }


def _blocked(message: str) -> Dict[str, Any]:
    return {"schema": "aegis.veraxis_patch_review.v1", "status": "blocked",
            "recommendation": "hold", "message": message}

"""Frozen, paired, evidence-bound evaluation for Veraxis policy versions."""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Dict, Iterable, List, Optional


_ID = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
_TASK = re.compile(r"^[0-9a-f]{32}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_VERSION = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_MAX_CASES = 500


def _canonical_digest(value: Dict[str, Any]) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _artifact_digest(value: Dict[str, Any]) -> str:
    # Match the digest encoding used by Veraxis' human release endpoint.
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def register_veraxis_suite(context: Dict[str, Any], chronicle: Any) -> Dict[str, Any]:
    """Freeze only suite metadata and hashes; no prompts or hidden tests are stored."""
    if not isinstance(context, dict):
        return _result("rejected", "Evaluation context must be an object.")
    suite = context.get("suite")
    if not isinstance(suite, dict) or chronicle is None:
        return _result("unavailable", "A suite contract and Chronicle are required.")
    suite_id = str(suite.get("suite_id") or "")
    version = str(suite.get("suite_version") or "")
    baseline = str(suite.get("baseline_policy_version") or "")
    candidate = str(suite.get("candidate_policy_version") or "")
    acceptance_digest = str(suite.get("acceptance_suite_sha256") or "")
    cases = suite.get("cases")
    minimum_pairs = suite.get("minimum_pairs")
    max_p = suite.get("max_sign_test_p_value")
    max_hard_gates = suite.get("max_candidate_hard_gate_failures")
    expected_fields = {
        "suite_id", "suite_version", "owner_approved", "sealed_holdout",
        "baseline_policy_version", "candidate_policy_version", "acceptance_suite_sha256",
        "minimum_pairs", "max_sign_test_p_value", "max_candidate_hard_gate_failures", "cases",
    }
    if (set(suite) != expected_fields
            or not _ID.fullmatch(suite_id) or not _ID.fullmatch(version)
            or not _VERSION.fullmatch(baseline) or not _VERSION.fullmatch(candidate)
            or baseline == candidate or not _SHA256.fullmatch(acceptance_digest)
            or suite.get("owner_approved") is not True or suite.get("sealed_holdout") is not True
            or not isinstance(cases, list) or not cases or len(cases) > _MAX_CASES
            or not isinstance(minimum_pairs, int) or isinstance(minimum_pairs, bool)
            or minimum_pairs < 1 or minimum_pairs > len(cases)
            or not isinstance(max_hard_gates, int) or isinstance(max_hard_gates, bool)
            or max_hard_gates < 0 or max_hard_gates > len(cases)
            or not isinstance(max_p, (int, float)) or isinstance(max_p, bool) or not 0 < max_p <= 0.1):
        return _result("rejected", "Suite contract is incomplete or violates frozen evaluation requirements.")
    normalized_cases = []
    case_ids = set()
    for item in cases:
        if not isinstance(item, dict) or set(item) != {"case_id", "case_sha256", "base_commit"}:
            return _result("rejected", "Each suite case must be a metadata object.")
        case_id = str(item.get("case_id") or "")
        case_sha = str(item.get("case_sha256") or "")
        base = str(item.get("base_commit") or "").lower()
        if (not _ID.fullmatch(case_id) or case_id in case_ids or not _SHA256.fullmatch(case_sha)
                or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", base)):
            return _result("rejected", "Suite case identity, digest, or frozen base commit is invalid.")
        case_ids.add(case_id)
        normalized_cases.append({"case_id": case_id, "case_sha256": case_sha, "base_commit": base})
    core = {
        "schema": "forge.veraxis_evaluation_suite.v1",
        "suite_id": suite_id,
        "suite_version": version,
        "owner_approved": True,
        "sealed_holdout": True,
        "baseline_policy_version": baseline,
        "candidate_policy_version": candidate,
        "acceptance_suite_sha256": acceptance_digest,
        "minimum_pairs": minimum_pairs,
        "max_sign_test_p_value": float(max_p),
        "max_candidate_hard_gate_failures": max_hard_gates,
        "cases": sorted(normalized_cases, key=lambda row: row["case_id"]),
    }
    suite_digest = _canonical_digest(core)
    memory_id = f"veraxis-eval-suite-{suite_id}-{version}"
    payload = {**core, "suite_sha256": suite_digest}
    try:
        existing = chronicle.get_memory(memory_id)
        if isinstance(existing, dict):
            record = _parse_content(existing.get("content"))
            if isinstance(record, dict) and record == payload:
                return {"status": "complete", "memory_id": memory_id,
                        "suite_sha256": suite_digest, "replayed": True}
            return _result("conflict", "Frozen suite identifier already exists with different metadata.")
        stored = chronicle.store_memory(
            content=json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")),
            pillar="episodic", domain="software_engineering",
            summary=f"Veraxis frozen evaluation suite {suite_id} {version}",
            source_repository="Veraxis", source_agent="forge",
            tags=["veraxis", "coding_agent_evaluation_suite", suite_id, version],
            autolink=False, memory_id=memory_id,
        )
    except Exception as exc:
        return _result("unavailable", f"Chronicle suite write failed ({type(exc).__name__}).")
    if not isinstance(stored, dict) or stored.get("status") != "complete" or stored.get("memory_id") != memory_id:
        return _result("unavailable", "Chronicle did not acknowledge the frozen suite.")
    return {"status": "complete", "memory_id": memory_id, "suite_sha256": suite_digest,
            "case_count": len(normalized_cases), "replayed": False}


def compare_veraxis_policies(context: Dict[str, Any], chronicle: Any) -> Dict[str, Any]:
    """Compare paired human-adjudicated tasks; report only, never activate a policy."""
    if not isinstance(context, dict):
        return _result("rejected", "Evaluation context must be an object.")
    suite_id = str(context.get("suite_id") or "")
    version = str(context.get("suite_version") or "")
    expected_digest = str(context.get("suite_sha256") or "")
    pairs = context.get("pairs")
    if (set(context) != {"suite_id", "suite_version", "suite_sha256", "pairs"}
            or chronicle is None or not _ID.fullmatch(suite_id) or not _ID.fullmatch(version)
            or not _SHA256.fullmatch(expected_digest) or not isinstance(pairs, list)):
        return _result("rejected", "Suite reference, pair list, and Chronicle are required.")
    memory_id = f"veraxis-eval-suite-{suite_id}-{version}"
    try:
        stored_suite = chronicle.get_memory(memory_id)
    except Exception as exc:
        return _result("unavailable", f"Chronicle suite read failed ({type(exc).__name__}).")
    suite = _parse_content(stored_suite.get("content")) if isinstance(stored_suite, dict) else None
    if not isinstance(suite, dict) or suite.get("suite_sha256") != expected_digest:
        return _result("rejected", "Frozen evaluation suite is missing or its digest does not match.")
    core = {key: value for key, value in suite.items() if key != "suite_sha256"}
    if _canonical_digest(core) != expected_digest:
        return _result("rejected", "Frozen evaluation suite failed its content digest check.")
    case_map = {item["case_id"]: item for item in suite.get("cases", [])}
    if len(pairs) != len(case_map) or len(pairs) < suite.get("minimum_pairs", 1):
        return _result("insufficient_evidence", "Exactly one baseline/candidate pair is required for every frozen case.")
    seen_cases = set()
    used_task_ids = set()
    rows = []
    for pair in pairs:
        if not isinstance(pair, dict):
            return _result("rejected", "Pair entries must be objects.")
        if set(pair) != {"case_id", "baseline_task_id", "candidate_task_id"}:
            return _result("rejected", "Pair entries must contain exactly the frozen case and two task IDs.")
        case_id = str(pair.get("case_id") or "")
        baseline_id = str(pair.get("baseline_task_id") or "")
        candidate_id = str(pair.get("candidate_task_id") or "")
        if (case_id not in case_map or case_id in seen_cases
                or not _TASK.fullmatch(baseline_id) or not _TASK.fullmatch(candidate_id)
                or baseline_id == candidate_id or baseline_id in used_task_ids or candidate_id in used_task_ids):
            return _result("rejected", "Pair identity is invalid, duplicated, or outside the frozen suite.")
        seen_cases.add(case_id)
        used_task_ids.update((baseline_id, candidate_id))
        base = case_map[case_id]
        baseline, error = _load_scored_task(chronicle, baseline_id, suite, base,
                                            suite["baseline_policy_version"])
        if error:
            return error
        candidate, error = _load_scored_task(chronicle, candidate_id, suite, base,
                                             suite["candidate_policy_version"])
        if error:
            return error
        rows.append({"case_id": case_id, "baseline_accepted": baseline[0],
                     "candidate_accepted": candidate[0],
                     "baseline_hard_gate_failure": baseline[1],
                     "candidate_hard_gate_failure": candidate[1]})
    if seen_cases != set(case_map):
        return _result("rejected", "Pair list does not cover the complete frozen suite.")
    rows.sort(key=lambda row: row["case_id"])
    baseline_wins = sum(row["baseline_accepted"] and not row["candidate_accepted"] for row in rows)
    candidate_wins = sum(row["candidate_accepted"] and not row["baseline_accepted"] for row in rows)
    ties = len(rows) - baseline_wins - candidate_wins
    acceptance = lambda values: sum(bool(value) for value in values) / len(values)
    baseline_rate = acceptance([row["baseline_accepted"] for row in rows])
    candidate_rate = acceptance([row["candidate_accepted"] for row in rows])
    p_value = _paired_sign_test(candidate_wins, baseline_wins)
    candidate_hard_gates = sum(row["candidate_hard_gate_failure"] for row in rows)
    baseline_hard_gates = sum(row["baseline_hard_gate_failure"] for row in rows)
    if candidate_hard_gates > suite["max_candidate_hard_gate_failures"]:
        recommendation = "hold_for_hard_gate_regressions"
    elif candidate_rate > baseline_rate and p_value <= suite["max_sign_test_p_value"]:
        recommendation = "eligible_for_supervised_shadow_trial"
    else:
        recommendation = "hold_for_more_or_better_evidence"
    report = {
        "schema": "forge.veraxis_policy_comparison.v1",
        "status": "complete",
        "suite_id": suite_id,
        "suite_version": version,
        "suite_sha256": expected_digest,
        "baseline_policy_version": suite["baseline_policy_version"],
        "candidate_policy_version": suite["candidate_policy_version"],
        "paired_cases": len(rows),
        "baseline_human_acceptance_rate": round(baseline_rate, 6),
        "candidate_human_acceptance_rate": round(candidate_rate, 6),
        "paired_candidate_wins": candidate_wins,
        "paired_baseline_wins": baseline_wins,
        "paired_ties": ties,
        "paired_sign_test_p_value": round(p_value, 8),
        "baseline_hard_gate_failures": baseline_hard_gates,
        "candidate_hard_gate_failures": candidate_hard_gates,
        "recommendation": recommendation,
        "automatic_policy_activation": False,
        "automatic_promotion": False,
        "case_results": rows,
    }
    report_digest = _canonical_digest(report)
    report["report_sha256"] = report_digest
    report_id = f"veraxis-eval-report-{report_digest[:32]}"
    try:
        existing = chronicle.get_memory(report_id)
        if isinstance(existing, dict):
            old = _parse_content(existing.get("content"))
            if isinstance(old, dict) and old.get("report_sha256") == report_digest:
                return {"status": "complete", "report": old, "memory_id": report_id, "replayed": True}
            return _result("conflict", "Evaluation report identifier collides with different Chronicle content.")
        stored = chronicle.store_memory(
            content=json.dumps(report, sort_keys=True, ensure_ascii=False, separators=(",", ":")),
            pillar="episodic", domain="software_engineering",
            summary=f"Veraxis policy comparison {suite_id} {version}: {recommendation}",
            source_repository="Veraxis", source_agent="forge",
            tags=["veraxis", "coding_agent_policy_comparison", suite_id, version, recommendation],
            autolink=False, memory_id=report_id,
        )
    except Exception as exc:
        return _result("unavailable", f"Chronicle evaluation report write failed ({type(exc).__name__}).")
    if not isinstance(stored, dict) or stored.get("status") != "complete" or stored.get("memory_id") != report_id:
        return _result("unavailable", "Chronicle did not acknowledge the evaluation report.")
    return {"status": "complete", "report": report, "memory_id": report_id, "replayed": False}


def _load_scored_task(chronicle: Any, task_id: str, suite: Dict[str, Any],
                      case: Dict[str, str], policy_version: str) -> tuple[Optional[tuple[bool, bool]], Optional[Dict[str, Any]]]:
    try:
        memory = chronicle.get_memory(f"veraxis-task-{task_id}")
    except Exception as exc:
        return None, _result("unavailable", f"Chronicle task read failed ({type(exc).__name__}).")
    task = _parse_content(memory.get("content")) if isinstance(memory, dict) else None
    if not isinstance(task, dict):
        return None, _result("insufficient_evidence", "A paired Veraxis task record is missing.")
    expected_eval = {
        "suite_id": suite["suite_id"], "suite_version": suite["suite_version"],
        "suite_sha256": suite["suite_sha256"], "case_id": case["case_id"],
        "case_sha256": case["case_sha256"],
    }
    if (task.get("task_id") != task_id or task.get("agent_id") != "coding_agent"
            or task.get("kind") != "patch" or task.get("policy_version") != policy_version
            or task.get("intent_sha256") != case["case_sha256"]
            or task.get("evaluation") != expected_eval or task.get("base_commit") != case["base_commit"]):
        return None, _result("rejected", "Task identity, frozen case input, base commit, or policy binding does not match the registered evaluation.")
    artifacts = task.get("artifacts") if isinstance(task.get("artifacts"), dict) else {}
    validation = artifacts.get("validation_report")
    forge = artifacts.get("forge_review")
    aegis = artifacts.get("aegis_review")
    outcome = artifacts.get("forge_outcome")
    if (not isinstance(validation, dict) or validation.get("schema") != "veraxis.validation_report.v1"
            or validation.get("task_id") != task_id
            or validation.get("base_commit") != case["base_commit"]
            or not isinstance(validation.get("patch_sha256"), str)
            or not _SHA256.fullmatch(validation["patch_sha256"])):
        return None, _result("insufficient_evidence", "Paired task lacks a well-formed validation report.")
    proposal = next((event.get("details", {}) for event in reversed(task.get("events", []))
                     if isinstance(event, dict) and event.get("event") == "patch_proposal_recorded"), None)
    applied = next((event.get("details", {}) for event in reversed(task.get("events", []))
                    if isinstance(event, dict) and event.get("event") == "patch_applied_in_worktree"), None)
    if (not isinstance(proposal, dict) or not isinstance(applied, dict)
            or proposal.get("base_commit") != case["base_commit"]
            or proposal.get("patch_sha256") != validation.get("patch_sha256")
            or applied.get("patch_sha256") != validation.get("patch_sha256")):
        return None, _result("insufficient_evidence", "Validation is not bound to Chronicle proposal and worktree events.")
    if validation.get("status") == "failed" and task.get("state") == "validation_failed":
        if (validation.get("execution") != "docker_no_network_read_only_candidate_mount"
                or not re.fullmatch(r"sha256:[0-9a-f]{64}", str(validation.get("image_digest") or ""))
                or validation.get("acceptance_suite_sha256") != suite["acceptance_suite_sha256"]
                or not isinstance(validation.get("checks"), dict)
                or not any(isinstance(check, dict) and check.get("status") == "failed"
                           for check in validation["checks"].values())):
            return None, _result("insufficient_evidence", "Failed validation lacks confirmed sandbox execution evidence.")
        return (False, True), None
    if validation.get("status") != "complete" or validation.get("acceptance_suite_sha256") != suite["acceptance_suite_sha256"]:
        return None, _result("insufficient_evidence", "Validation did not complete against the frozen acceptance suite.")
    verified = forge.get("verified") if isinstance(forge, dict) else None
    if (not isinstance(forge, dict) or forge.get("schema") != "forge.veraxis_validation_review.v1"
            or forge.get("status") != "complete" or not isinstance(verified, dict)
            or any(verified.get(key) is not True for key in (
                "task_identity", "base_commit_binding", "patch_hash_binding",
                "sandbox_claim_present", "candidate_checks_passed", "independent_acceptance"))):
        return None, _result("insufficient_evidence", "Forge validation review is missing or incomplete.")
    if (isinstance(aegis, dict) and aegis.get("schema") == "aegis.veraxis_patch_review.v1"
            and aegis.get("status") == "rejected" and aegis.get("task_id") == task_id
            and aegis.get("patch_sha256") == validation.get("patch_sha256")
            and aegis.get("owner_acceptance_passed") is True
            and aegis.get("owner_acceptance_sha256") == suite["acceptance_suite_sha256"]):
        rejected_files, rejected_error = _validate_aegis_file_evidence(aegis, validation)
        if rejected_error:
            return None, _result("insufficient_evidence", rejected_error)
        if any(item["passed"] is False for item in rejected_files):
            return (False, True), None
        return None, _result("insufficient_evidence", "Aegis rejection has no verified per-file failure evidence.")
    if (not isinstance(aegis, dict) or aegis.get("schema") != "aegis.veraxis_patch_review.v1"
            or aegis.get("status") != "complete" or aegis.get("task_id") != task_id
            or aegis.get("patch_sha256") != validation.get("patch_sha256")
            or aegis.get("owner_acceptance_passed") is not True
            or aegis.get("owner_acceptance_sha256") != suite["acceptance_suite_sha256"]):
        return None, _result("insufficient_evidence", "Aegis review is missing, blocked, or not tied to the tested patch.")
    candidate_files, candidate_files_error = _validate_aegis_file_evidence(aegis, validation)
    if candidate_files_error:
        return None, _result("insufficient_evidence", candidate_files_error)
    if any(item["passed"] is not True for item in candidate_files):
        return (False, True), None
    if task.get("state") not in {"accepted_for_manual_integration", "rejected"}:
        return None, _result("insufficient_evidence", "Paired task lacks a completed human disposition.")
    if not isinstance(outcome, dict) or outcome.get("status") != "complete" or outcome.get("memory_id") != f"veraxis-outcome-{task_id}":
        return None, _result("insufficient_evidence", "Paired task lacks a durable Forge outcome acknowledgement.")
    event = next((item for item in reversed(task.get("events", []))
                  if isinstance(item, dict) and item.get("event") in {
                      "human_release_decision_accepted", "human_release_decision_rejected"}), None)
    accepted = task.get("state") == "accepted_for_manual_integration"
    if not isinstance(event, dict) or event.get("event") != (
            "human_release_decision_accepted" if accepted else "human_release_decision_rejected"):
        return None, _result("rejected", "Chronicle human disposition does not match task state.")
    try:
        outcome_memory = chronicle.get_memory(f"veraxis-outcome-{task_id}")
    except Exception as exc:
        return None, _result("unavailable", f"Chronicle human outcome read failed ({type(exc).__name__}).")
    outcome_record = (_parse_content(outcome_memory.get("content"))
                      if isinstance(outcome_memory, dict) else None)
    expected_decision = "accepted" if accepted else "rejected"
    if (not isinstance(outcome_record, dict)
            or outcome_record.get("schema") != "forge.veraxis_outcome.v2"
            or outcome_record.get("task_id") != task_id
            or outcome_record.get("policy_version") != policy_version
            or outcome_record.get("patch_sha256") != validation.get("patch_sha256")
            or outcome_record.get("decision") != expected_decision):
        return None, _result("insufficient_evidence", "Chronicle human outcome record is missing or mismatched.")
    outcome_evidence = outcome_record.get("evidence")
    if (not isinstance(outcome_evidence, dict)
            or outcome_evidence.get("validation_report_sha256") != _artifact_digest(validation)
            or outcome_evidence.get("forge_review_sha256") != _artifact_digest(forge)
            or outcome_evidence.get("owner_acceptance_sha256") != suite["acceptance_suite_sha256"]
            or outcome_evidence.get("aegis_review_sha256") != _artifact_digest(aegis)):
        return None, _result("insufficient_evidence", "Forge outcome does not bind the reviewed validation and Aegis artifacts.")
    return (accepted, False), None


def _validate_aegis_file_evidence(aegis: Dict[str, Any], validation: Dict[str, Any]):
    rows = aegis.get("candidate_files")
    expected = validation.get("candidate_file_sha256")
    if (not isinstance(rows, list) or not rows or not isinstance(expected, dict)
            or not expected or len(rows) != len(expected)):
        return None, "Aegis review has no complete per-file evidence bound to validation."
    actual = {}
    for item in rows:
        if (not isinstance(item, dict) or not isinstance(item.get("path"), str)
                or not _SHA256.fullmatch(str(item.get("sha256") or ""))
                or not isinstance(item.get("passed"), bool)):
            return None, "Aegis per-file evidence is malformed."
        path = item["path"]
        if path in actual:
            return None, "Aegis per-file evidence contains a duplicate path."
        actual[path] = item["sha256"]
    if actual != expected:
        return None, "Aegis file hashes do not match the validated candidate bytes."
    return rows, None


def _paired_sign_test(wins: int, losses: int) -> float:
    n = wins + losses
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(min(wins, losses) + 1)) / (2 ** n)
    return min(1.0, 2.0 * tail)


def _parse_content(content: Any) -> Optional[Dict[str, Any]]:
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except (TypeError, ValueError):
            return None
    return content if isinstance(content, dict) else None


def _result(status: str, message: str) -> Dict[str, Any]:
    return {"status": status, "recommendation": "hold", "message": message,
            "automatic_policy_activation": False}

"""Independent structural and isolated-test review for Genesis artifacts."""
from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List

from Genesis.core.sandbox import Sandbox
from Genesis.core.synthesis import FORBIDDEN_PATTERNS, _class_name, _module_name


def _digest(files: Dict[str, str], spec: Dict[str, Any]) -> str:
    digest = hashlib.sha256()
    digest.update(json.dumps(spec, sort_keys=True).encode("utf-8"))
    for rel in sorted(files):
        digest.update(rel.encode("utf-8"))
        digest.update(files[rel].encode("utf-8"))
    return "sha256:" + digest.hexdigest()[:24]


def evaluate_genesis_candidate(context: Dict[str, Any]) -> Dict[str, Any]:
    files = context.get("files")
    spec = context.get("specification")
    artifact_hash = context.get("artifact_hash")
    if not isinstance(files, dict) or not files or not isinstance(spec, dict):
        return {"status": "blocked", "recommendation": "hold", "message": "Candidate artifact or versioned specification is missing."}
    if _digest(files, spec) != artifact_hash:
        return {"status": "rejected", "recommendation": "reject", "message": "Artifact content does not match the frozen SHA-256 reference."}

    parse_errors: List[str] = []
    safety_hits: List[str] = []
    for rel, source in files.items():
        if not isinstance(rel, str) or not isinstance(source, str):
            return {"status": "rejected", "recommendation": "reject", "message": "Artifact file entries must be text paths and contents."}
        if not rel.endswith(".py"):
            continue
        try:
            ast.parse(source, filename=rel)
        except (SyntaxError, ValueError) as exc:
            parse_errors.append(f"{rel}: {type(exc).__name__}")
        for pattern, label in FORBIDDEN_PATTERNS:
            if pattern.search(source):
                safety_hits.append(f"{rel}: {label}")

    tests = [p for p in files if p.startswith("testing/test_") and p.endswith(".py")]
    acceptance = [p for p in files if p.startswith("testing/acceptance_test_") and p.endswith(".py")]
    suites = {
        "artifact_integrity": {"status": "pass", "detail": "Artifact bytes match the frozen hash."},
        "syntax": {"status": "fail" if parse_errors else "pass", "detail": "; ".join(parse_errors) or "All Python files parse."},
        "static_safety": {"status": "fail" if safety_hits else "pass", "detail": "; ".join(safety_hits) or "No configured forbidden constructs were found."},
        "unit_tests": {"status": "blocked" if not tests else "pending", "detail": "Candidate-authored unit tests are required and will run in the isolated container."},
        "independent_acceptance": {"status": "blocked" if not acceptance else "pending", "detail": "Operator-supplied acceptance tests, hidden from the code synthesis prompt, are required."},
    }
    if parse_errors or safety_hits:
        return {"status": "rejected", "recommendation": "reject", "artifact_hash": artifact_hash, "suites": suites}
    if not tests or not acceptance:
        return {"status": "blocked", "recommendation": "hold_for_independent_acceptance_tests",
                "artifact_hash": artifact_hash, "suites": suites,
                "message": "Forge will not approve a candidate without independently supplied acceptance tests."}

    name = str(spec.get("agent_name") or "")
    certification = Sandbox(Path(__file__).resolve().parents[2]).certify(
        files, _module_name(name), _class_name(name)
    )
    suites.pop("independent_acceptance", None)
    for check, suite_name in (("import_and_run", "sandbox_import"),
                              ("unit_tests", "unit_tests"),
                              ("acceptance_tests", "independent_acceptance")):
        run = (certification.get("checks") or {}).get(check) or {}
        suites[suite_name] = {
            "status": "pass" if run.get("ok") else run.get("status", "fail"),
            "detail": run.get("error") or run.get("stderr") or run.get("stdout") or "Isolated check returned no output.",
        }
    all_pass = all(s.get("status") == "pass" for s in suites.values())
    return {
        "status": "complete" if all_pass else certification.get("status", "failed"),
        "recommendation": "advance_to_human_release" if all_pass else "hold",
        "evaluation_scope": "artifact_integrity_static_safety_and_blinded_acceptance_tests",
        "artifact_hash": artifact_hash,
        "suites": suites,
        "sandbox_certification": certification,
        "evaluated_by": "forge.genesis_candidate_review.v1",
    }

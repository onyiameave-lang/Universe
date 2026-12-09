"""
Veraxis.core.contracts
======================
Canonical schemas, cryptographic SHA-256 digests, path safety validators,
secret scrubbers, and task state machine definitions for Veraxis (`coding_agent`).

Every digest helper and schema identifier in this module is bit-for-bit aligned
with:
  - Forge/core/veraxis_validation_review.py (`veraxis.validation_report.v1`, `forge.veraxis_validation_review.v1`)
  - Forge/core/veraxis_outcome.py           (`forge.veraxis_outcome.v2`)
  - Forge/core/veraxis_evaluation.py        (`forge.veraxis_evaluation_suite.v1`, `forge.veraxis_policy_comparison.v1`)
  - Aegis/intelligence/veraxis_patch_review.py (`aegis.veraxis_patch_review.v1`)
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence


TASK_RECORD_SCHEMA_V1 = "veraxis.task_record.v1"
VALIDATION_REPORT_SCHEMA_V1 = "veraxis.validation_report.v1"
FORGE_VALIDATION_REVIEW_SCHEMA_V1 = "forge.veraxis_validation_review.v1"
AEGIS_PATCH_REVIEW_SCHEMA_V1 = "aegis.veraxis_patch_review.v1"
FORGE_OUTCOME_SCHEMA_V2 = "forge.veraxis_outcome.v2"
FORGE_EVALUATION_SUITE_SCHEMA_V1 = "forge.veraxis_evaluation_suite.v1"
FORGE_POLICY_COMPARISON_SCHEMA_V1 = "forge.veraxis_policy_comparison.v1"

TASK_ID_RE = re.compile(r"^[0-9a-f]{32}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
COMMIT_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
POLICY_VERSION_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
SUITE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
PINNED_IMAGE_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")

DEFAULT_POLICY_VERSION = "veraxis-policy-v2.1-institutional"
DEFAULT_SANDBOX_EXECUTION = "docker_no_network_read_only_candidate_mount"
DEFAULT_PINNED_IMAGE_DIGEST = (
    "sha256:" + hashlib.sha256(b"universe-veraxis-sandbox:v2.1.0-python3.11-nonroot-no-network").hexdigest()
)

SECRET_PATTERN = re.compile(
    r"(?i)(bearer\s+\S{12,}|(?:api[_-]?key|secret|password|token|private[_-]?key)\s*[:=]\s*['\"]?\S{8,}|sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,})"
)

PROTECTED_REPOSITORY_PREFIXES = (
    ".git/",
    ".env",
    "Aegis/security/",
    "Aegis/memory/security/",
    "Chronicle/memory/store/",
)

FORBIDDEN_FILENAME_NAMES = {
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    "secrets.json",
    "credentials.json",
    "service-account.json",
    "id_rsa",
    "id_ed25519",
}

VALID_TASK_KINDS = (
    "patch",
    "understand",
    "architect",
    "plan",
    "debug",
    "test",
    "learn",
)

VALID_TASK_STATES = (
    "created",
    "received",
    "validating",
    "context_ready",
    "plan_proposed",
    "plan_approved",
    "implementing",
    "worktree_applied",
    "validating_change",
    "validation_complete",
    "validation_failed",
    "forge_review_blocked",
    "aegis_review_pending",
    "aegis_review_blocked",
    "awaiting_human_release_review",
    "accepted_for_manual_integration",
    "rejected",
    "needs_clarification",
    "blocked_policy",
    "cancelled",
    "failed",
    "expired",
)


def utc_iso(ts: Optional[float] = None) -> str:
    if ts is not None:
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    return datetime.now(timezone.utc).isoformat()


def new_task_id() -> str:
    return uuid.uuid4().hex


def validate_task_id(task_id: str) -> bool:
    return bool(TASK_ID_RE.fullmatch(str(task_id or "").strip()))


def canonical_sha256(value: Any) -> str:
    """Deterministic SHA-256 digest over UTF-8 canonical JSON."""
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def artifact_digest(value: Mapping[str, Any]) -> str:
    """
    Exact digest encoding required by `Forge/core/veraxis_evaluation.py:_artifact_digest`
    for `validation_report_sha256`, `forge_review_sha256`, and `aegis_review_sha256`.
    """
    encoded = json.dumps(dict(value), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def file_bytes_sha256(text: str) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def compute_candidate_file_digests(files: Mapping[str, str]) -> Dict[str, str]:
    return {
        normalize_relative_path(path): file_bytes_sha256(content)
        for path, content in sorted(files.items())
    }


def compute_patch_sha256(
    base_commit: str,
    candidate_files: Mapping[str, str],
    changed_paths: Optional[Sequence[str]] = None,
) -> str:
    """Compute a deterministic 64-hex SHA-256 for an applied candidate file set."""
    file_digests = compute_candidate_file_digests(candidate_files)
    paths = sorted(normalize_relative_path(p) for p in (changed_paths or file_digests.keys()))
    return canonical_sha256(
        {
            "base_commit": str(base_commit or "").lower(),
            "changed_paths": paths,
            "files": file_digests,
        }
    )


def compute_acceptance_suite_sha256(acceptance_files: Mapping[str, str]) -> str:
    """Compute the 64-hex SHA-256 digest of owner-controlled acceptance tests."""
    file_digests = compute_candidate_file_digests(acceptance_files)
    return canonical_sha256(
        {
            "schema": "veraxis.owner_acceptance_suite.v1",
            "files": file_digests,
        }
    )


def resolve_base_commit(repo_root: Optional[Path] = None, supplied: Optional[str] = None) -> str:
    """Return a valid 40-hex git commit SHA or 64-hex deterministic workspace digest."""
    if supplied and COMMIT_RE.fullmatch(supplied.strip().lower()):
        return supplied.strip().lower()
    root = (repo_root or Path(__file__).resolve().parents[2]).resolve()
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
        candidate = (proc.stdout or "").strip().lower()
        if proc.returncode == 0 and COMMIT_RE.fullmatch(candidate):
            return candidate
    except Exception:
        pass
    h = hashlib.sha256()
    for name in ("repository.json", "package.json", "ecosystem.py", "api.py"):
        p = root / name
        if p.is_file():
            try:
                h.update(name.encode("utf-8"))
                h.update(p.read_bytes())
            except OSError:
                pass
    return h.hexdigest()


def contains_secret_material(text: str) -> bool:
    if not text:
        return False
    return bool(SECRET_PATTERN.search(text))


def scrub_secrets(text: str) -> str:
    if not text:
        return ""
    return SECRET_PATTERN.sub("[REDACTED_CREDENTIAL]", text)


def normalize_relative_path(raw_path: str, allow_protected: bool = False) -> str:
    """
    Validate and normalize a repository-relative POSIX path.
    Raises ValueError on absolute paths, parent traversal (`..`), null bytes,
    secret filenames, or protected governance paths.
    """
    cleaned = str(raw_path or "").replace("\\", "/").strip()
    if not cleaned or "\x00" in cleaned:
        raise ValueError("Path must be a non-empty relative string.")
    if cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
        raise ValueError(f"Absolute path is not permitted: {raw_path!r}.")
    posix = PurePosixPath(cleaned)
    parts = posix.parts
    if not parts or any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"Path traversal or empty segment is not permitted: {raw_path!r}.")
    if any(p.lower() in FORBIDDEN_FILENAME_NAMES for p in parts):
        raise ValueError(f"Access to credential or environment file is prohibited: {raw_path!r}.")
    norm = "/".join(parts)
    if not allow_protected and any(
        norm == pref.rstrip("/") or norm.startswith(pref)
        for pref in PROTECTED_REPOSITORY_PREFIXES
    ):
        raise ValueError(f"Path touches a protected constitutional or security boundary: {norm!r}.")
    return norm


def validate_allowed_paths(
    candidate_paths: Iterable[str],
    allowed_paths: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """
    Verify every candidate path is safe and falls within the task's `allowed_paths`
    (exact file match or directory prefix match).
    """
    normalized_candidates: List[str] = []
    violations: List[str] = []
    for raw in candidate_paths:
        try:
            normalized_candidates.append(normalize_relative_path(raw))
        except ValueError as exc:
            violations.append(str(exc))

    if allowed_paths is not None:
        allowed_list: List[str] = []
        for raw_allow in allowed_paths:
            try:
                allowed_list.append(normalize_relative_path(raw_allow).rstrip("/"))
            except ValueError as exc:
                violations.append(f"Invalid allowed_path {raw_allow!r}: {exc}")
        if not allowed_list:
            violations.append("Task allowed_paths list is empty; no file modifications are authorized.")
        else:
            for cand in normalized_candidates:
                matched = any(
                    cand == allow or cand.startswith(allow + "/")
                    for allow in allowed_list
                )
                if not matched:
                    violations.append(
                        f"Candidate path {cand!r} is outside authorized allowed_paths {allowed_list}."
                    )

    return {
        "ok": len(violations) == 0,
        "normalized_paths": sorted(set(normalized_candidates)),
        "violations": violations,
    }

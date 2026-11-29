"""Atlas-grounded, resumable design specifications for Genesis builds.

This module plans an agent from research and the live repository inventory. It
does not prescribe agent-specific names, capabilities, language, or modules.
The only fixed placement constraint is the repository convention requested by
the operator: the new agent is a top-level repository sibling and its Forge
training/evaluation components live under the existing Forge tree.
"""
from __future__ import annotations

import ast
import json
import logging
import re
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional


EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "env", ".myenv-win", "node_modules",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist",
    "build", "target", "memory", "logs", "datasets", "data", "cache",
    "caches", "artifacts", "downloads", "uploads", "secrets", "credentials",
}
EXCLUDED_FILES = {
    ".env", ".env.example", ".env.local", ".env.production",
    "secrets.json", "credentials.json", "service-account.json",
}
INVENTORY_SUFFIXES = {
    ".py", ".pyi", ".ts", ".tsx", ".js", ".jsx", ".md", ".toml",
    ".json", ".yaml", ".yml", ".txt", ".cfg", ".ini",
}
MAX_INVENTORY_PATHS = 1800
MAX_INTERFACE_ENTRIES = 450
MAX_ATLAS_CHARS = 26000
MAX_INVENTORY_CHARS = 52000
SPEC_BATCH_SIZE = 2
log = logging.getLogger("genesis.specification_planner")


def _safe_rel_path(value: str) -> Optional[str]:
    text = str(value or "").replace("\\", "/").strip()
    path = Path(text)
    parts = text.split("/")
    if (not text or path.is_absolute() or re.match(r"^[A-Za-z]:", text)
            or any(part in ("", ".", "..") for part in parts)
            or any(part.lower() in EXCLUDED_FILES for part in parts)
            or Path(parts[-1]).suffix.lower() not in INVENTORY_SUFFIXES):
        return None
    return "/".join(parts)


def build_repository_inventory(root: Path) -> Dict[str, Any]:
    """Summarize first-party folders and Python interfaces without execution."""
    repository = Path(root).resolve(strict=True)
    paths: List[str] = []
    interfaces: List[Dict[str, Any]] = []
    directories: set[str] = set()
    truncated = False

    for current, dirnames, filenames in __import__("os").walk(repository, followlinks=False):
        current_path = Path(current)
        dirnames[:] = sorted(
            name for name in dirnames
            if name.lower() not in EXCLUDED_DIRS
            and not name.startswith(".")
            and not (current_path / name).is_symlink()
        )
        rel_dir = current_path.relative_to(repository).as_posix()
        if rel_dir != ".":
            directories.add(rel_dir)
        for filename in sorted(filenames):
            candidate = current_path / filename
            if candidate.is_symlink():
                continue
            rel = candidate.relative_to(repository).as_posix()
            if _safe_rel_path(rel) is None:
                continue
            paths.append(rel)
            if rel.endswith(".py") and len(interfaces) < MAX_INTERFACE_ENTRIES:
                try:
                    source = candidate.read_text(encoding="utf-8", errors="replace")
                    tree = ast.parse(source, filename=rel)
                except (OSError, SyntaxError, ValueError):
                    continue
                symbols = [
                    {"kind": "class", "name": node.name, "line": node.lineno}
                    for node in tree.body if isinstance(node, ast.ClassDef)
                ] + [
                    {"kind": "function", "name": node.name, "line": node.lineno}
                    for node in tree.body
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                ]
                imports = []
                for node in tree.body:
                    if isinstance(node, ast.Import):
                        imports.extend(alias.name for alias in node.names[:8])
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        imports.append(node.module)
                interfaces.append({
                    "path": rel,
                    "symbols": symbols[:40],
                    "imports": imports[:20],
                })
            if len(paths) >= MAX_INVENTORY_PATHS:
                truncated = True
                break
        if truncated:
            break

    return {
        "repository_name": repository.name,
        "root_level_entries": sorted(
            item.name for item in repository.iterdir()
            if not item.name.startswith(".") and item.name.lower() not in EXCLUDED_DIRS
        ),
        "directories": sorted(directories)[:MAX_INVENTORY_PATHS],
        "source_and_documentation_paths": paths,
        "python_interfaces": interfaces,
        "inventory_truncated": truncated or len(interfaces) >= MAX_INTERFACE_ENTRIES,
        "read_only": True,
        "repository_code_executed": False,
    }


def _require_dict(value: Any, label: str) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"LLM returned no structured {label} JSON object.")
    return value


def _llm_diagnostic(result: Any) -> Dict[str, Any]:
    text = str(getattr(result, "text", "") or "")
    diagnostic = {
        "provider": str(getattr(result, "provider", "unknown") or "unknown"),
        "model": str(getattr(result, "model", "unknown") or "unknown"),
        "reason": str(getattr(result, "reason", "") or ""),
        "latency_ms": getattr(result, "latency_ms", None),
        "response_characters": len(text),
    }
    raw = getattr(result, "raw", None)
    try:
        diagnostic["finish_reason"] = str(raw.candidates[0].finish_reason)
    except (AttributeError, IndexError, TypeError):
        pass
    try:
        usage = raw.usage_metadata
        diagnostic["thoughts_tokens"] = getattr(usage, "thoughts_token_count", None)
        diagnostic["candidate_tokens"] = getattr(usage, "candidates_token_count", None)
        diagnostic["total_tokens"] = getattr(usage, "total_token_count", None)
    except (AttributeError, TypeError):
        pass
    return diagnostic


def _safe_agent_name(value: Any) -> str:
    name = re.sub(r"[^A-Za-z0-9_]+", "", str(value or "").strip())
    if not 2 <= len(name) <= 64:
        raise ValueError("The research-backed design did not return a safe agent name (2-64 letters, digits, underscores).")
    return name


def _validate_plan(plan: Dict[str, Any]) -> Dict[str, Any]:
    name = _safe_agent_name(plan.get("proposed_name"))
    required = (
        "mission", "language_decision", "architecture_summary", "repository_fit",
        "agent_components", "forge_training_components", "integration_contracts",
        "build_sequence", "evaluation_plan", "security_and_failure_design",
        "evidence_traceability", "open_questions",
    )
    missing = [key for key in required if key not in plan or plan[key] in (None, "", [])]
    if missing:
        raise ValueError("The LLM design outline is incomplete; missing: " + ", ".join(missing))
    if not isinstance(plan["agent_components"], list) or not isinstance(plan["forge_training_components"], list):
        raise ValueError("Agent and Forge components must be explicit lists in the design outline.")
    if not isinstance(plan["build_sequence"], list) or not isinstance(plan["evaluation_plan"], dict):
        raise ValueError("Build sequence and evaluation plan must be structured data.")
    plan["proposed_name"] = name
    return plan


def _validate_file_specs(rows: Any, allowed_paths: Iterable[str]) -> List[Dict[str, Any]]:
    if not isinstance(rows, list):
        raise ValueError("LLM returned no file-level specification list.")
    allowed = set(allowed_paths)
    output = []
    required = ("path", "purpose", "classes_and_functions", "dependencies",
                "interfaces", "data_contracts", "error_behavior", "security_rules",
                "tests_and_acceptance")
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("A file-level specification entry is malformed.")
        path = _safe_rel_path(row.get("path", ""))
        if path is None or path not in allowed:
            raise ValueError(f"LLM expanded a path not present in the reviewed design plan: {row.get('path')!r}.")
        missing = [key for key in required if key not in row or row[key] in (None, "", [])]
        if missing:
            raise ValueError(f"File specification for {path} is missing: {', '.join(missing)}.")
        output.append({**row, "path": path})
    return output


def _research_brief(dossier: Dict[str, Any]) -> Dict[str, Any]:
    evidence = dossier.get("evidence")
    evidence_rows = []
    if isinstance(evidence, list):
        for item in evidence[:24]:
            if not isinstance(item, dict):
                continue
            evidence_rows.append({
                key: item.get(key)
                for key in ("title", "source", "publisher", "url", "claim", "summary")
                if item.get(key) is not None
            })
    return {
        "dossier_id": dossier.get("dossier_id"),
        "summary": dossier.get("summary"),
        "claims": (dossier.get("claims") or [])[:30],
        "evidence": evidence_rows,
        "source_references": (dossier.get("source_references") or [])[:30],
        "contradicting_evidence": (dossier.get("contradicting_evidence") or [])[:15],
        "limitations": (dossier.get("limitations") or [])[:15],
        "unresolved_questions": (dossier.get("unresolved_questions") or [])[:20],
    }


def build_research_backed_specification(
    *, llm: Any,
    request: Dict[str, Any],
    atlas_dossier: Dict[str, Any],
    repository_inventory: Dict[str, Any],
    previous_progress: Optional[Dict[str, Any]] = None,
    persist_progress: Optional[Callable[[Dict[str, Any]], None]] = None,
    max_batches_per_call: int = 1,
) -> Dict[str, Any]:
    """Plan an evidence-linked design and expand file specs in resumable chunks."""
    if llm is None or not getattr(llm, "has_any", False):
        return {"status": "unavailable", "message": "No LLM is available to turn Atlas research into a detailed build specification."}
    if not isinstance(atlas_dossier, dict) or atlas_dossier.get("evidence_sufficiency") != "sufficient":
        return {"status": "blocked", "message": "A sufficient Atlas dossier is required before design work."}

    progress = dict(previous_progress or {})
    plan = progress.get("outline")
    atlas_brief = _research_brief(atlas_dossier)
    atlas_payload = json.dumps(atlas_brief, ensure_ascii=False, default=str)[:12000]
    atlas_expansion_payload = json.dumps(atlas_brief, ensure_ascii=False, default=str)[:10000]
    interface_roots = ("Genesis/", "Forge/", "Nexus/", "Chronicle/", "Atlas/", "Aegis/")
    selected_inventory = {
        "repository_name": repository_inventory.get("repository_name"),
        "root_level_entries": repository_inventory.get("root_level_entries", []),
        "directories": repository_inventory.get("directories", [])[:500],
        "python_interfaces": [
            item for item in repository_inventory.get("python_interfaces", [])
            if str(item.get("path", "")).startswith(interface_roots)
        ][:220],
        "inventory_truncated": repository_inventory.get("inventory_truncated", False),
        "read_only": True,
        "repository_code_executed": False,
    }
    # The outline only needs enough structure to choose a repository fit. The
    # full inventory is available to the planner, but sending hundreds of AST
    # interface rows here makes JSON completion more likely to truncate.
    selected_inventory["directories"] = selected_inventory["directories"][:180]
    selected_inventory["python_interfaces"] = selected_inventory["python_interfaces"][:70]
    inventory_payload = json.dumps(selected_inventory, ensure_ascii=False, default=str)[:22000]
    request_payload = json.dumps(request, ensure_ascii=False, default=str)[:12000]

    if not isinstance(plan, dict):
        outline_prompt = f"""Produce a compact, research-grounded engineering design outline for the capability request below.
The Atlas dossier and repository inventory are evidence. Derive the agent's name, architecture,
language, modules, classes, interfaces, and Forge training design from those inputs. Do not fill
unknown facts with guesses: record them in open_questions and state what evidence is missing.

The agent's complete repository must be one top-level sibling directory under the existing
repository root. Forge training/evaluation implementation files must be planned within the existing
Forge/ directory. Respect the discovered repository's existing folder and file responsibilities.
Plan both (A) the new coding agent and (B) the Forge subsystem required to train/evaluate it; Forge
currently has no coding-agent-specific trainer. This response is a design document, not code.

Return exactly one valid JSON object with these keys: proposed_name (string), mission (string),
language_decision (object), architecture_summary (object), repository_fit (object),
agent_components (array), forge_training_components (array), integration_contracts (array),
build_sequence (array), evaluation_plan (object), security_and_failure_design (object),
evidence_traceability (array), open_questions (array), file_map (array). Keep every value
concise. Each file_map item has path, component, purpose, dependencies, implementation_order.
Plan only paths, not full file specifications: later calls expand two files at a time. Include a
multi-folder agent repository, Forge training and evaluation, tests, and docs. Do not use markdown.
Only propose files that fit the discovered repository layout and placement rules.

CAPABILITY REQUEST:
{request_payload}

ATLAS RESEARCH DOSSIER:
{atlas_payload}

LIVE REPOSITORY INVENTORY (paths, Python interfaces, imports):
{inventory_payload}
"""
        try:
            raw, result = llm.complete_json(
                "You are Genesis, a research-grounded systems architect. Design from evidence; never invent repository facts or shorten a required engineering specification into generic advice.",
                outline_prompt, temperature=0.1, max_tokens=4200,
            )
        except Exception as exc:
            return {"status": "unavailable", "message": f"Genesis design-outline LLM call failed ({type(exc).__name__})."}
        if not getattr(result, "ok", True):
            return {"status": "unavailable", "message": "The LLM provider could not produce a design outline."}
        if not isinstance(raw, dict):
            first_diagnostic = _llm_diagnostic(result)
            log.warning("Design outline was not valid JSON; retrying compact outline (provider=%s model=%s chars=%s finish=%s)",
                        first_diagnostic.get("provider"), first_diagnostic.get("model"),
                        first_diagnostic.get("response_characters"), first_diagnostic.get("finish_reason", "unknown"))
            compact_prompt = f"""Return one compact, valid JSON object and nothing else.
Required keys: proposed_name, mission, language_decision, architecture_summary, repository_fit,
agent_components, forge_training_components, integration_contracts, build_sequence, evaluation_plan,
security_and_failure_design, evidence_traceability, open_questions, file_map.
Use concise strings/arrays/objects. file_map must be a short path-level plan; each item has path,
component, purpose, dependencies, implementation_order. Include the coding agent as one top-level
directory and its training plus evaluation components under Forge/. Include tests and docs. Do not
invent evidence or repository interfaces; put uncertainties in open_questions. Do not write code.

CAPABILITY REQUEST: {request_payload}
ATLAS EVIDENCE SUMMARY: {json.dumps(atlas_brief, ensure_ascii=False, default=str)[:6500]}
REPOSITORY SHAPE: {json.dumps({"repository_name": selected_inventory.get("repository_name"), "root_level_entries": selected_inventory.get("root_level_entries", []), "directories": selected_inventory.get("directories", [])[:90], "python_interfaces": selected_inventory.get("python_interfaces", [])[:24]}, ensure_ascii=False, default=str)[:10000]}
"""
            try:
                retry_raw, retry_result = llm.complete_json(
                    "You are Genesis. Return strict JSON only, grounded in the supplied Atlas and repository evidence.",
                    compact_prompt, temperature=0.0, max_tokens=2600,
                )
            except Exception as exc:
                log.exception("Compact design-outline retry failed")
                return {
                    "status": "partial",
                    "message": f"Outline JSON retry failed ({type(exc).__name__}); retry the same Genesis case to resume. No code was generated.",
                    "progress": {**progress, "status": "outline_retry_pending", "outline_diagnostics": first_diagnostic},
                }
            retry_diagnostic = _llm_diagnostic(retry_result)
            if not getattr(retry_result, "ok", True) or not isinstance(retry_raw, dict):
                log.error("Compact design-outline retry returned no JSON object (provider=%s model=%s chars=%s finish=%s reason=%s)",
                          retry_diagnostic.get("provider"), retry_diagnostic.get("model"),
                          retry_diagnostic.get("response_characters"), retry_diagnostic.get("finish_reason", "unknown"),
                          retry_diagnostic.get("reason", ""))
                return {
                    "status": "partial",
                    "message": ("Genesis could not parse a structured outline after one compact retry "
                                f"(provider={retry_diagnostic.get('provider')}, model={retry_diagnostic.get('model')}, "
                                f"response_chars={retry_diagnostic.get('response_characters')}, "
                                f"finish={retry_diagnostic.get('finish_reason', 'unknown')}). "
                                "The case is resumable; no code was generated."),
                    "progress": {**progress, "status": "outline_retry_pending", "outline_diagnostics": retry_diagnostic},
                }
            raw, result = retry_raw, retry_result
        try:
            plan = _validate_plan(_require_dict(raw, "design outline"))
        except ValueError as exc:
            diagnostic = _llm_diagnostic(result)
            log.warning("Structured outline failed validation (%s; provider=%s model=%s chars=%s)",
                        exc, diagnostic.get("provider"), diagnostic.get("model"), diagnostic.get("response_characters"))
            return {
                "status": "partial",
                "message": f"Structured outline needs repair: {exc} (provider={diagnostic.get('provider')}, model={diagnostic.get('model')}). Retry the same case; no code was generated.",
                "progress": {**progress, "status": "outline_retry_pending", "outline_diagnostics": diagnostic},
            }
        file_map = plan.get("file_map")
        if not isinstance(file_map, list) or not file_map:
            return {"status": "incomplete", "message": "The design outline has no file-level build map.", "partial_outline": plan}
        normalized_map = []
        for entry in file_map:
            if not isinstance(entry, dict):
                return {"status": "incomplete", "message": "A file-map entry is malformed.", "partial_outline": plan}
            safe_path = _safe_rel_path(entry.get("path", ""))
            path = str(entry.get("path", "")).replace("\\", "/").strip()
            if safe_path != path or not safe_path:
                return {"status": "rejected", "message": f"Unsafe or unsupported design path: {path!r}.", "partial_outline": plan}
            if not (path.startswith(plan["proposed_name"] + "/") or path.startswith("Forge/")):
                return {"status": "rejected", "message": f"Design path must stay inside the new agent folder or Forge/: {path!r}.", "partial_outline": plan}
            if path.startswith("Forge/") and not any(
                token in path.lower() for token in ("coding", "genesis", "agent")
            ):
                return {"status": "rejected", "message": f"Forge design path must be scoped to coding-agent training: {path!r}.", "partial_outline": plan}
            for key in ("component", "purpose", "dependencies", "implementation_order"):
                if key not in entry or entry[key] in (None, "", []):
                    return {"status": "incomplete", "message": f"File map {path} is missing {key}.", "partial_outline": plan}
            normalized_map.append({**entry, "path": path})
        paths = [entry["path"] for entry in normalized_map]
        if len(paths) != len(set(paths)):
            return {"status": "rejected", "message": "The design contains duplicate file paths.", "partial_outline": plan}
        agent_paths = [path for path in paths if path.startswith(plan["proposed_name"] + "/")]
        forge_entries = [entry for entry in normalized_map if entry["path"].startswith("Forge/")]
        forge_components = " ".join(str(entry.get("component", "")).lower() for entry in forge_entries)
        if not agent_paths or not forge_entries:
            return {"status": "incomplete", "message": "The design must include both the new agent repository and coding-agent components inside Forge/.", "partial_outline": plan}
        if "train" not in forge_components or not any(term in forge_components for term in ("evaluat", "assess", "review")):
            return {"status": "incomplete", "message": "The Forge design must explicitly include both coding-agent training and evaluation responsibilities.", "partial_outline": plan}
        if not any(Path(path).suffix.lower() == ".md" for path in agent_paths):
            return {"status": "incomplete", "message": "The agent repository design must include human-readable documentation.", "partial_outline": plan}
        if not any(any(part.lower() in ("test", "tests", "testing") for part in Path(path).parts) for path in paths):
            return {"status": "incomplete", "message": "The design must include explicit tests or acceptance checks.", "partial_outline": plan}
        plan["file_map"] = normalized_map
        progress = {"outline": plan, "expanded_files": [], "expanded_paths": [], "status": "expanding_files"}
        if persist_progress:
            persist_progress(progress)

    file_map = plan.get("file_map") if isinstance(plan, dict) else None
    if not isinstance(file_map, list) or not file_map:
        return {"status": "incomplete", "message": "Saved design outline does not have a file map.", "partial_outline": plan}
    expanded_files = list(progress.get("expanded_files") or [])
    expanded_paths = set(progress.get("expanded_paths") or [])
    batches = [file_map[i:i + SPEC_BATCH_SIZE] for i in range(0, len(file_map), SPEC_BATCH_SIZE)]
    processed_batches = 0
    for batch_index, batch in enumerate(batches):
        pending = [item for item in batch if item["path"] not in expanded_paths]
        if not pending:
            continue
        batch_json = json.dumps(pending, ensure_ascii=False, default=str)
        plan_context = {
            key: plan.get(key) for key in (
                "proposed_name", "mission", "language_decision", "architecture_summary",
                "repository_fit", "agent_components", "forge_training_components",
                "integration_contracts", "evaluation_plan", "security_and_failure_design",
                "evidence_traceability", "open_questions",
            )
        }
        plan_context_payload = json.dumps(plan_context, ensure_ascii=False, default=str)[:16000]
        component_prompt = f"""Expand these planned files into exhaustive, implementation-ready specifications.
Keep each file's purpose distinct so modules do not duplicate responsibility. Do not write code.
Do not change the approved paths or architecture. For each file, specify exact classes/functions,
method responsibilities, signatures where they can be determined from existing contracts,
imports/dependencies, inputs/outputs, errors/retries/timeouts, security constraints, logging,
configuration, tests and acceptance cases. If an interface is unknown, mark it as unresolved and
identify which repository source or decision is needed.

Return JSON: {{"file_specifications": [{{"path": "exact approved path", "purpose": "...",
"classes_and_functions": [...], "dependencies": [...], "interfaces": [...],
"data_contracts": [...], "error_behavior": [...], "security_rules": [...],
"tests_and_acceptance": [...], "open_questions": [...]}}]}}.

CAPABILITY REQUEST: {request_payload}
ATLAS RESEARCH BRIEF: {atlas_expansion_payload}
APPROVED DESIGN CONTEXT: {plan_context_payload}
FILES TO EXPAND (batch {batch_index + 1}/{len(batches)}): {batch_json}
"""
        try:
            raw, result = llm.complete_json(
                "You are Genesis preparing an exhaustive engineering handoff for a coding model with limited context. Be concrete, file-specific, and traceable to evidence. Do not omit details to be concise.",
                component_prompt, temperature=0.1, max_tokens=3500,
            )
        except Exception as exc:
            return {"status": "partial", "message": f"File-spec expansion failed ({type(exc).__name__}); prior progress is preserved.", "progress": progress}
        if not getattr(result, "ok", True):
            return {"status": "partial", "message": "LLM provider failed during file-spec expansion; prior progress is preserved.", "progress": progress}
        try:
            expanded = _validate_file_specs(
                _require_dict(raw, "file-level expansion").get("file_specifications"),
                (item["path"] for item in pending),
            )
        except ValueError as exc:
            return {"status": "partial", "message": str(exc), "progress": progress}
        if {item["path"] for item in expanded} != {item["path"] for item in pending}:
            return {"status": "partial", "message": "LLM did not expand every requested file in the batch; prior progress is preserved.", "progress": progress}
        expanded_files.extend(expanded)
        expanded_paths.update(item["path"] for item in expanded)
        progress = {
            "outline": plan,
            "expanded_files": expanded_files,
            "expanded_paths": sorted(expanded_paths),
            "status": "expanding_files" if len(expanded_paths) < len(file_map) else "complete",
        }
        if persist_progress:
            persist_progress(progress)
        processed_batches += 1
        if processed_batches >= max(1, int(max_batches_per_call)):
            break

    if len(expanded_paths) != len(file_map):
        return {"status": "partial", "message": "Design specification is incomplete; resume the remaining file batches.", "progress": progress}
    return {
        "status": "complete",
        "specification": {
            "schema": "genesis.research_backed_build_spec.v1",
            "proposed_name": plan["proposed_name"],
            "mission": plan["mission"],
            "architecture_outline": plan,
            "file_specifications": sorted(expanded_files, key=lambda item: item["path"]),
            "atlas_evidence_references": atlas_dossier.get("source_references", []),
            "repository_inventory_summary": {
                "repository_name": repository_inventory.get("repository_name"),
                "root_level_entries": repository_inventory.get("root_level_entries", []),
                "inventory_truncated": repository_inventory.get("inventory_truncated", False),
            },
            "specification_status": "complete_with_open_questions" if plan.get("open_questions") else "complete",
        },
        "progress": {**progress, "status": "complete"},
    }

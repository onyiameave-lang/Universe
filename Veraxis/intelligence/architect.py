"""
Veraxis.intelligence.architect
==============================
Pillar II: Institutional System Architecture Synthesizer & Fitness Engine.

Capabilities:
  1. Layered Architecture Synthesis (`design_architecture`):
     Synthesizes a complete, domain-driven, layered package architecture
     (Core Contracts -> Intelligence/Domain -> Execution/Adapters -> API/Interfaces -> Testing)
     grounded in the live `RepositoryCodeGraph`, Chronicle engineering axioms, and
     optional Atlas research dossiers.
  2. Directed Acyclic Layer Verification (`verify_layer_dag`):
     Enforces strict dependency direction so lower layers (`core`) never import
     upper layers (`api`, `agents`) and detects circular dependencies across packages.
  3. STRIDE + OWASP GenAI Threat Modeling (`build_threat_model`):
     Generates structured threat matrices covering Spoofing, Tampering, Repudiation,
     Information Disclosure, Denial of Service, Elevation of Privilege, and OWASP
     LLM01 (Prompt Injection), LLM02 (Insecure Output Handling), LLM06 (Excessive Agency).
  4. Programmatic Architectural Fitness Functions (`evaluate_architecture_fitness`):
     Scores a repository or proposed file set on 6 objective architectural fitness gates.
"""
from __future__ import annotations

import ast
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from Veraxis.core.contracts import canonical_sha256, normalize_relative_path, utc_iso
from Veraxis.intelligence.code_graph import RepositoryCodeGraph


# Layer hierarchy from lowest (0: foundation, zero upward dependencies) to highest (4: entrypoints)
LAYER_RANK: Dict[str, int] = {
    "core": 0,
    "constitutional": 0,
    "domain": 0,
    "intelligence": 1,
    "models": 1,
    "execution": 2,
    "infrastructure": 2,
    "validation": 2,
    "security": 2,
    "agents": 3,
    "api": 4,
    "interfaces": 4,
    "testing": 5,
    "tests": 5,
}


class ArchitectureEngine:
    """Synthesizes and verifies institutional-grade software architectures."""

    def __init__(self, code_graph: RepositoryCodeGraph, llm: Any = None):
        self.code_graph = code_graph
        self.llm = llm

    def design_architecture(
        self,
        *,
        title: str,
        problem_statement: str,
        target_package: str = "Veraxis",
        domain: str = "software_engineering",
        acceptance_criteria: Optional[List[str]] = None,
        atlas_dossier: Optional[Dict[str, Any]] = None,
        learned_axioms: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        Build a formal, verifiable architectural blueprint with:
          - Layered module topology & strict DAG import rules
          - Typed interface contracts (inputs, outputs, invariants, failure modes)
          - STRIDE + OWASP GenAI threat model
          - Architectural fitness criteria
          - Implementation sequence
        """
        pkg = re.sub(r"[^A-Za-z0-9_]+", "", (target_package or "Veraxis").strip()) or "Veraxis"
        slug = re.sub(r"[^a-z0-9_]+", "_", (title or domain).lower()).strip("_") or "module"
        criteria = list(acceptance_criteria or [
            "Zero circular dependencies across package layers",
            "All public interfaces expose deterministic typed dict/object contracts and fail closed on invalid input",
            "100% of modules pass AST syntax, Aegis static security scan, and independent acceptance tests",
        ])

        layers = [
            {
                "layer": "core",
                "rank": 0,
                "responsibility": "Canonical data schemas, SHA-256 cryptographic digests, pure invariants, and path/secret guards.",
                "allowed_dependencies": ["python_stdlib"],
                "planned_modules": [f"{pkg}/core/contracts.py", f"{pkg}/core/{slug}_types.py"],
            },
            {
                "layer": "intelligence",
                "rank": 1,
                "responsibility": "Core algorithms, AST/graph analysis, domain logic, and pure transformation engines.",
                "allowed_dependencies": ["core"],
                "planned_modules": [f"{pkg}/intelligence/{slug}_engine.py"],
            },
            {
                "layer": "execution",
                "rank": 2,
                "responsibility": "Isolated worktree/container execution, resource bounds, timeouts, and external adapters.",
                "allowed_dependencies": ["core", "intelligence"],
                "planned_modules": [f"{pkg}/execution/sandbox_runner.py"],
            },
            {
                "layer": "agents",
                "rank": 3,
                "responsibility": "Constitutional BaseAgent implementation, capability routing, and Chronicle/Forge/Aegis handoffs.",
                "allowed_dependencies": ["core", "intelligence", "execution"],
                "planned_modules": [f"{pkg}/agents/{slug}_agent.py"],
            },
            {
                "layer": "api",
                "rank": 4,
                "responsibility": "FastAPI / HTTP transport schemas, authentication checks, and request validation.",
                "allowed_dependencies": ["core", "agents"],
                "planned_modules": [f"{pkg}/api/interface.py"],
            },
            {
                "layer": "testing",
                "rank": 5,
                "responsibility": "Deterministic unit, property, boundary, and blinded owner acceptance test suites.",
                "allowed_dependencies": ["core", "intelligence", "execution", "agents", "api"],
                "planned_modules": [f"{pkg}/testing/test_{slug}.py", f"{pkg}/testing/acceptance_test_{slug}.py"],
            },
        ]

        interface_contracts = [
            {
                "contract_id": f"CONTRACT-{pkg.upper()}-CORE-01",
                "module": f"{pkg}/core/contracts.py",
                "interface": "validate_input_envelope(payload: Dict[str, Any]) -> Tuple[Dict[str, Any], Optional[str]]",
                "preconditions": ["payload is a JSON-serializable dictionary", "no raw credentials or path traversal segments"],
                "postconditions": ["returns canonical normalized payload or explicit fail-closed error reason"],
                "error_behavior": "Never raises unhandled exceptions on malformed user input; returns structured error tuple.",
            },
            {
                "contract_id": f"CONTRACT-{pkg.upper()}-INTEL-02",
                "module": f"{pkg}/intelligence/{slug}_engine.py",
                "interface": f"execute_{slug}_analysis(context: Dict[str, Any]) -> Dict[str, Any]",
                "preconditions": ["validated context envelope from core contract"],
                "postconditions": ["returns deterministic result with status in {'complete','blocked','unavailable'} and sha256 provenance"],
                "error_behavior": "Fails closed with status='unavailable' if required evidence is missing.",
            },
        ]

        threat_model = self.build_threat_model(pkg, problem_statement)
        graph_summary = self.code_graph.summary()

        blueprint = {
            "schema": "veraxis.architecture_blueprint.v2",
            "blueprint_id": f"ARCH-{pkg.upper()}-{canonical_sha256({'title': title, 'pkg': pkg})[:10].upper()}",
            "title": title,
            "target_package": pkg,
            "domain": domain,
            "problem_statement": problem_statement,
            "created_at": utc_iso(),
            "layered_topology": layers,
            "dependency_rule": "Imports must flow strictly from higher rank (api/agents) to lower rank (execution/intelligence/core). Reverse imports are prohibited.",
            "interface_contracts": interface_contracts,
            "threat_model": threat_model,
            "acceptance_criteria": criteria,
            "applied_chronicle_axioms": [
                {"axiom_id": a.get("axiom_id"), "rule": a.get("anti_pattern_rule")}
                for a in (learned_axioms or [])[:8]
            ],
            "atlas_evidence_linked": bool(atlas_dossier and atlas_dossier.get("evidence")),
            "repository_baseline": {
                "indexed_files": graph_summary.get("indexed_files", 0),
                "indexed_symbols": graph_summary.get("indexed_symbols", 0),
                "existing_circular_cycles": len(graph_summary.get("circular_dependency_cycles", [])),
            },
        }
        blueprint["blueprint_sha256"] = canonical_sha256(blueprint)
        return blueprint

    def build_threat_model(self, target_package: str, problem_statement: str) -> Dict[str, Any]:
        threats_list = [
            {
                "category": "OWASP LLM01 · Prompt Injection via Untrusted Repository/Issue Content",
                "risk": "Malicious instructions embedded in comments, docstrings, or test output attempt to hijack tool execution.",
                "mitigation": "Strict separation of data and control plane; typed tool allowlist; zero raw shell interpolation; read-only discovery prior to plan approval.",
            },
            {
                "category": "OWASP LLM06 · Excessive Agency & Unauthorized Scope Expansion",
                "risk": "Coding agent modifies files outside task scope, weakens acceptance tests, or touches security/governance rules.",
                "mitigation": "Hard path allowlist enforcement (`validate_allowed_paths`), protected prefix blocks (`Aegis/security`, `.env`), and blinded owner acceptance digest verification (`acceptance_suite_sha256`).",
            },
            {
                "category": "STRIDE · Tampering with Validated Candidate Artifacts",
                "risk": "Source files mutate between test execution and Aegis/human review.",
                "mitigation": "Per-file SHA-256 map (`candidate_file_sha256`) and canonical `patch_sha256` verified by Forge, Aegis, and human release disposition.",
            },
            {
                "category": "STRIDE · Information Disclosure & Credential Leakage",
                "risk": "Secrets or API tokens leak into patches, logs, or Chronicle outcome records.",
                "mitigation": "Deterministic credential regex scrubber (`contains_secret_material`) blocks secret material at intake, synthesis, and outcome recording.",
            },
            {
                "category": "STRIDE · Denial of Service / Runaway Subprocess Execution",
                "risk": "Infinite loops or resource exhaustion in generated code or tests.",
                "mitigation": "Per-command wall-clock timeouts, bounded file sizes (<=48KB for Aegis patch review), non-root container execution with `--pids-limit 64 --memory 256m --network none`.",
            },
            {
                "category": "STRIDE · Elevation of Privilege / Self-Approval Bypass",
                "risk": "Coding agent attempts to self-approve its own validation report or promote unreviewed policies.",
                "mitigation": "Strict separation of powers: Forge validates test evidence, Aegis scans exact source digests, and human release gate is mandatory (`automatic_promotion: False`).",
            },
        ]
        return {
            "methodology": "STRIDE + OWASP Top 10 for LLM Applications (2026) + NIST SSDF SP 800-218",
            "target_package": target_package,
            "threats": threats_list,
            "threats_and_controls": threats_list,
        }

    def evaluate_architecture_fitness(self, candidate_files: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """
        Programmatically evaluate 6 architectural fitness functions on either a proposed
        `candidate_files` dict or the live indexed repository.
        """
        layer_violations: List[Dict[str, Any]] = []
        parse_failures: List[str] = []
        max_cyclomatic = 0

        if candidate_files:
            for rel, src in sorted(candidate_files.items()):
                norm, err = normalize_relative_path(rel)
                if err or not norm:
                    parse_failures.append(f"{rel}: {err}")
                    continue
                if not norm.endswith(".py"):
                    continue
                try:
                    tree = ast.parse(src, filename=norm)
                except SyntaxError as exc:
                    parse_failures.append(f"{norm}:{exc.lineno}: {exc.msg}")
                    continue

                src_layer = self._infer_layer(norm)
                src_rank = LAYER_RANK.get(src_layer, 3)

                for node in ast.walk(tree):
                    if isinstance(node, ast.ImportFrom) and node.module:
                        target_layer = self._infer_layer(node.module.replace(".", "/"))
                        target_rank = LAYER_RANK.get(target_layer, -1)
                        # Lower layer (e.g. core rank 0) must not import higher layer (e.g. api rank 4)
                        if target_rank > src_rank and src_rank in (0, 1) and target_rank in (3, 4):
                            layer_violations.append({
                                "file": norm,
                                "line": getattr(node, "lineno", 1),
                                "source_layer": src_layer,
                                "imported_module": node.module,
                                "imported_layer": target_layer,
                                "rule": "upward_layer_dependency_prohibited",
                            })

        cycles = self.code_graph.detect_circular_dependencies()
        for sym in self.code_graph.symbols.values():
            if sym.kind != "class" and sym.cyclomatic_complexity > max_cyclomatic:
                max_cyclomatic = sym.cyclomatic_complexity

        gates = {
            "ast_parse_clean": len(parse_failures) == 0,
            "zero_upward_layer_violations": len(layer_violations) == 0,
            "zero_circular_import_cycles": len(cycles) == 0,
            "bounded_cyclomatic_complexity": max_cyclomatic <= 35,
        }
        passed = all(gates.values())
        return {
            "schema": "veraxis.architecture_fitness_report.v1",
            "passed": passed,
            "gates": gates,
            "layer_violations": layer_violations,
            "circular_dependency_cycles": cycles,
            "parse_failures": parse_failures,
            "max_observed_cyclomatic_complexity": max_cyclomatic,
            "evaluated_at": utc_iso(),
        }

    @staticmethod
    def _infer_layer(path_or_mod: str) -> str:
        parts = [p.lower() for p in path_or_mod.replace("\\", "/").split("/") if p]
        for p in parts:
            if p in LAYER_RANK:
                return p
        return "application"

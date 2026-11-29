"""
Genesis.core.factory
====================
The institutional agent factory: the full constitutional birth process, gated
at every stage. (Book I Part IV Article II Birth of an Agent.)

The nine stages, none skipped, each producing a real artifact and gate:
  1. capability_gap_identified   - a real gap described
  2. nexus_confirmation          - confirm no live agent covers it (no duplicates)
  3. chronicle_search            - reuse prior knowledge
  4. atlas_research              - research the domain (real, institutional Atlas)
  5. genesis_design              - blueprint (LLM-designed if a brain is present)
  6. code_synthesis              - real code, AST + safety + lint gated
  7. sandbox_certification       - runs in isolation; must pass its own tests
  8. aegis_validation            - constitutional compliance verdict
  9. deploy (gated)              - write to disk ONLY on Aegis + human approval;
                                   register + version for rollback.

Deployment is never automatic: it requires human confirmation (Book VI human
sovereignty), exactly like Aegis's remediation.
"""
from __future__ import annotations

import sys
import time
import uuid
import os
import shutil
import tempfile
from pathlib import Path
from pathlib import PurePosixPath
from typing import Any, Dict, List, Optional

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from core.synthesis import CodeSynthesizer, _module_name, _class_name, SynthesisResult  # type: ignore
from core.sandbox import Sandbox                                                          # type: ignore
from core.agent_registry import CreatedAgentRegistry                                      # type: ignore

URS_DIRECTORIES = ["core", "agents", "intelligence", "memory", "research", "models", "training",
                   "optimization", "communication", "infrastructure", "security", "api", "interfaces",
                   "dashboard", "testing", "benchmarks", "simulations", "datasets", "documentation",
                   "configs", "logs", "deployment", "plugins", "prompts", "tools", "constitutional"]

BIRTH_STAGES = ["capability_gap_identified", "nexus_confirmation", "chronicle_search",
                "atlas_research", "genesis_design", "code_synthesis", "sandbox_certification",
                "aegis_validation", "deploy"]

EXISTING_DOMAINS = {"memory", "prediction", "coordination", "news", "social", "research",
                    "training", "creation", "governance"}


class AgentFactory:
    def __init__(self, chronicle=None, atlas=None, aegis=None, nexus=None, llm=None,
                 output_root: Optional[str] = None):
        self.chronicle = chronicle
        self.atlas = atlas
        self.aegis = aegis
        self.nexus = nexus
        self.llm = llm
        self.output_root = Path(output_root) if output_root else _REPO_ROOT.parent
        self.synth = CodeSynthesizer(llm=llm)
        self.sandbox = Sandbox(self.output_root)
        self.registry = CreatedAgentRegistry(
            storage_dir=str(_REPO_ROOT / "memory" / "registry"),
            legacy_storage_dir=str(_REPO_ROOT / "registry"),
        )
        self._blueprints: Dict[str, Dict[str, Any]] = {}
        self._pending: Dict[str, Dict[str, Any]] = {}   # birth records awaiting deploy approval

    # ---- stage 1: gap analysis ----

    def analyze_gap(self, domain: str, query: str = "") -> Dict[str, Any]:
        already = domain in EXISTING_DOMAINS
        nexus_has = False
        if self.nexus is not None:
            try:
                nexus_has = self.nexus.registry.has_domain(domain)
            except Exception:
                nexus_has = False
        recommend = not (already or nexus_has)
        return {"domain": domain, "example_query": query, "already_in_constitution": already,
               "live_agent_exists": nexus_has,
               "recommendation": "create_new_agent" if recommend else "use_existing",
               "suggested_capabilities": [f"{domain}.analyze", f"{domain}.process", f"{domain}.report"]}

    # ---- stage 5: design (LLM if present) ----

    def design(self, name: str, domain: str, purpose: str,
               objectives: Optional[List[str]] = None, capabilities: Optional[List[str]] = None,
               security_level: str = "standard") -> Dict[str, Any]:
        bid = f"bp-{uuid.uuid4().hex[:10]}"
        caps, chans = capabilities, None
        if (not caps) and self.synth.has_brain:
            try:
                from shared.llm import system_prompt, prompt_design_agent
                parsed, _ = self.llm.complete_json(system_prompt("genesis"),
                    prompt_design_agent(name, domain, purpose, objectives or []),
                    temperature=0.3, max_tokens=500)
                if parsed and isinstance(parsed, dict):
                    caps = parsed.get("capabilities") or None
                    chans = parsed.get("channels")
                    security_level = parsed.get("security_level", security_level)
            except Exception:
                pass
        bp = {"blueprint_id": bid, "name": name, "domain": domain, "purpose": purpose,
              "objectives": objectives or [f"Serve the {domain} domain", "Learn from outcomes"],
              "capabilities": caps or [f"{domain}.analyze", f"{domain}.process"],
              "channels": chans or [f"ecosystem.{domain}", "ecosystem.broadcast"],
              "security_level": security_level, "memory_namespace": f"{_module_name(name)}_memory",
              "dependencies": ["chronicle", "nexus"], "status": "designed"}
        self._blueprints[bid] = bp
        return bp

    # ---- full birth (stages 1-8, then await deploy approval) ----

    def create(self, blueprint_id: str, reason: str = "") -> Dict[str, Any]:
        bp = self._blueprints.get(blueprint_id)
        if not bp:
            return {"status": "error", "message": f"blueprint {blueprint_id} not found"}
        rec = {"record_id": f"birth-{uuid.uuid4().hex[:10]}", "blueprint_id": blueprint_id,
               "agent_name": bp["name"], "reason": reason, "stages": [], "deployed": False,
               "awaiting_deploy_approval": False, "started_at": time.time()}

        def stage(name, ok, detail):
            rec["stages"].append({"stage": name, "ok": ok, "detail": detail})
            return ok

        stage("capability_gap_identified", True, f"gap in {bp['domain']}")

        # 2. Nexus confirmation
        nexus_has = self.nexus.registry.has_domain(bp["domain"]) if self.nexus else False
        if not stage("nexus_confirmation", not nexus_has,
                    "no existing agent" if not nexus_has else "domain already covered"):
            rec["error"] = "domain already covered; aborted (no duplicates)"
            return {"status": "aborted", "record": rec}

        # 3. Chronicle search
        prior = []
        if self.chronicle:
            try:
                prior = self.chronicle.search(query=f"agent {bp['domain']}", domain="agents", limit=3)
            except Exception:
                prior = []
        stage("chronicle_search", True, f"{len(prior)} prior memories")

        # 4. Atlas research
        rconf = None
        if self.atlas:
            try:
                out = self.atlas.handle({"task": "research.investigate",
                    "context": {"query": f"best practices for {bp['domain']} AI agent",
                               "domain": bp["domain"]}, "sender": "genesis"})
                rconf = out.get("report", {}).get("confidence")
            except Exception:
                rconf = None
        stage("atlas_research", True, f"research confidence={rconf}")

        # 5. design confirmed
        stage("genesis_design", True, f"{len(bp['capabilities'])} capabilities")

        # 6. code synthesis (AST + safety + lint gated)
        synthesis: SynthesisResult = self.synth.synthesize_agent(bp)
        if not stage("code_synthesis", synthesis.valid,
                    "valid" if synthesis.valid else f"rejected: {synthesis.rejections}"):
            rec["error"] = f"synthesis rejected: {synthesis.rejections}"
            rec["synthesis_checks"] = synthesis.checks
            return {"status": "rejected", "record": rec}

        # 7. sandbox certification (runs in isolation)
        cert = self.sandbox.certify(synthesis.files, _module_name(bp["name"]), _class_name(bp["name"]))
        if not stage("sandbox_certification", cert["certified"],
                    "passed" if cert["certified"] else f"failed at {cert.get('stage_failed')}"):
            rec["error"] = f"sandbox failed at {cert.get('stage_failed')}"
            rec["certification"] = cert
            return {"status": "failed_certification", "record": rec}

        # 8. Aegis validation
        validation = self._aegis_validate(bp)
        if not stage("aegis_validation", validation["approved"], validation["reason"]):
            rec["error"] = f"Aegis rejected: {validation['reason']}"
            return {"status": "rejected", "record": rec, "validation": validation}

        # 9. deploy is GATED: stage the artifacts, await human confirmation.
        rec["awaiting_deploy_approval"] = True
        rec["synthesis_files"] = synthesis.files
        rec["certification"] = cert
        rec["validation"] = validation
        rec["stages"].append({"stage": "deploy", "ok": True,
                            "detail": "certified + validated; awaiting human deploy approval (Book VI)"})
        self._pending[rec["record_id"]] = rec
        return {"status": "awaiting_approval", "record": {k: v for k, v in rec.items()
                                                        if k != "synthesis_files"},
               "record_id": rec["record_id"],
               "message": "Agent certified and validated. Call deploy(record_id, human_confirm=True) to materialize."}

    # ---- deploy (human-gated) ----

    def deploy(self, record_id: str, human_confirm: bool = False) -> Dict[str, Any]:
        rec = self._pending.get(record_id)
        if not rec:
            return {"status": "error", "message": "unknown or already-deployed record"}
        if not human_confirm:
            return {"status": "error",
                   "message": "human confirmation required to deploy a new agent (Book VI Part I)"}
        bp = self._blueprints[rec["blueprint_id"]]
        name = str(bp.get("name") or "")
        if not name or name in {".", ".."} or any(ch in name for ch in "/\\:"):
            return {"status": "rejected", "message": "Unsafe generated repository name."}
        root = self.output_root.resolve()
        repo = (root / name).resolve()
        if not repo.is_relative_to(root):
            return {"status": "rejected", "message": "Generated repository path escapes the configured workspace."}
        if repo.exists() or self.registry.get(name):
            return {"status": "blocked", "message": f"Repository or registry entry '{name}' already exists; Genesis will not overwrite it."}

        root.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f".genesis-{name}-", dir=root))
        try:
            for folder in URS_DIRECTORIES:
                package = staging / folder
                package.mkdir(parents=True, exist_ok=True)
                (package / "__init__.py").write_text(f'"""{name}.{folder}"""\n', encoding="utf-8")
            (staging / "__init__.py").write_text(f'"""{name} (created by Genesis)."""\n', encoding="utf-8")
            for rel, content in rec["synthesis_files"].items():
                if not isinstance(rel, str) or not isinstance(content, str):
                    raise ValueError("Generated repository files must be text path/content pairs.")
                relative = PurePosixPath(rel.replace("\\", "/"))
                target = (staging / Path(*relative.parts)).resolve()
                if relative.is_absolute() or ".." in relative.parts or not target.is_relative_to(staging.resolve()):
                    raise ValueError(f"Unsafe generated file path: {rel!r}.")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            # Same-volume directory rename makes the repository appear as a whole.
            os.replace(staging, repo)
            try:
                entry = self.registry.register(name, rec["blueprint_id"],
                                               rec["synthesis_files"], rec["certification"])
            except Exception:
                shutil.rmtree(repo, ignore_errors=True)
                raise
        except Exception as exc:
            shutil.rmtree(staging, ignore_errors=True)
            return {"status": "failed", "message": f"Repository materialization failed ({type(exc).__name__}); no partial agent folder was retained."}

        rec["deployed"] = True
        rec["awaiting_deploy_approval"] = False
        self._pending.pop(record_id, None)
        return {"status": "deployed", "path": str(repo), "version": entry["version"],
               "identity_id": entry["identity_id"]}

    def _aegis_validate(self, bp: Dict[str, Any]) -> Dict[str, Any]:
        if self.aegis is not None:
            try:
                out = self.aegis.handle({"task": "compliance.check_agent",
                    "context": {"target": bp["name"], "config": {
                        "name": bp["name"], "repository": bp["name"], "domain": bp["domain"],
                        "capabilities": bp["capabilities"], "channels": bp["channels"],
                        "mission": bp["purpose"], "memory_namespace": bp["memory_namespace"],
                        "security_level": bp["security_level"]}}, "sender": "genesis"})
                report = out.get("report", {})
                return {"approved": report.get("status") == "compliant",
                       "reason": f"Aegis: {report.get('status')} (score {report.get('score')})",
                       "report": report}
            except Exception as exc:
                return {"approved": False, "reason": f"Aegis error: {exc}"}
        return {"approved": False, "reason": "Aegis unavailable; security approval cannot be inferred."}

    def stats(self) -> Dict[str, Any]:
        return {"blueprints": len(self._blueprints), "awaiting_approval": len(self._pending),
               "registry": self.registry.stats()}

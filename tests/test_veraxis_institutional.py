"""Institutional Verification Suite for Veraxis (coding_agent).

Verifies all 6 Neuro-Symbolic Engineering Pillars and the 4-party cryptographic
governance chain (Veraxis -> Forge Validation Review -> Aegis Security Review
-> Human Release Gate -> Forge Outcome Ledger & Paired Policy Sign-Test).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from Veraxis.agents.coding_agent import Veraxis
from Veraxis.core.contracts import (
    AEGIS_PATCH_REVIEW_SCHEMA_V1,
    FORGE_OUTCOME_SCHEMA_V2,
    FORGE_POLICY_COMPARISON_SCHEMA_V1,
    FORGE_VALIDATION_REVIEW_SCHEMA_V1,
    VALIDATION_REPORT_SCHEMA_V1,
    artifact_digest,
)


class InMemoryChronicleStub:
    """Thread-safe Chronicle stub implementing `get_memory` and `store_memory`
    for end-to-end cryptographic verification with Forge and Aegis.
    """

    def __init__(self) -> None:
        self._memory_store: Dict[str, Dict[str, Any]] = {}

    def get_memory(self, memory_id: str) -> Optional[Dict[str, Any]]:
        rec = self._memory_store.get(str(memory_id))
        return json.loads(json.dumps(rec)) if rec is not None else None

    def retrieve(self, memory_id: str) -> Optional[Dict[str, Any]]:
        return self.get_memory(memory_id)

    def store_memory(
        self,
        *,
        content: Any,
        pillar: str = "episodic",
        domain: str = "software_engineering",
        summary: str = "",
        source_repository: str = "Veraxis",
        source_agent: str = "coding_agent",
        tags: Optional[List[str]] = None,
        autolink: bool = False,
        memory_id: Optional[str] = None,
        **_kwargs: Any,
    ) -> Dict[str, Any]:
        mid = str(memory_id or f"mem-{len(self._memory_store)}")
        rec = {
            "memory_id": mid,
            "content": content,
            "pillar": pillar,
            "domain": domain,
            "summary": summary,
            "source_repository": source_repository,
            "source_agent": source_agent,
            "tags": list(tags or []),
        }
        self._memory_store[mid] = rec
        return {"status": "complete", "memory_id": mid}

    def store(self, record: Dict[str, Any]) -> Dict[str, Any]:
        mid = str(record.get("memory_id") or record.get("id") or f"mem-{len(self._memory_store)}")
        return self.store_memory(content=record.get("content", record), memory_id=mid)

    def search(self, query: str = "", limit: int = 50) -> List[Dict[str, Any]]:
        q = (query or "").lower()
        results = []
        for rec in self._memory_store.values():
            if not q or q in str(rec).lower():
                results.append(dict(rec))
        return results[:limit]


class TestVeraxisInstitutional(unittest.TestCase):
    def test_pillar_1_ast_code_graph_and_contract_verification(self) -> None:
        chronicle = InMemoryChronicleStub()
        veraxis = Veraxis(chronicle_client=chronicle)

        res = veraxis.understand_codebase(
            target_paths=["Veraxis/core", "Veraxis/intelligence"],
            changed_files=["Veraxis/core/contracts.py"],
        )
        self.assertEqual(res["status"], "complete")
        graph = res["graph"]
        self.assertGreaterEqual(graph["summary"]["total_modules"], 4)
        self.assertGreaterEqual(graph["summary"]["total_symbols"], 20)
        self.assertIn("Veraxis/core/contracts.py", res["blast_radius"]["impacted_files"])

        bad_arity_source = (
            "def compute_margin(notional: float, leverage: float) -> float:\n"
            "    return notional / leverage\n\n"
            "def run_check() -> float:\n"
            "    return compute_margin(1000.0)\n"
        )
        arity_report = veraxis.code_graph.verify_symbol_contracts(
            {"Veraxis/sandbox_modules/arity_bug.py": bad_arity_source}
        )
        self.assertFalse(arity_report["passed"])
        self.assertEqual(len(arity_report["contract_violations"]), 1)
        self.assertIn("compute_margin", arity_report["contract_violations"][0]["message"])

    def test_pillar_2_architecture_synthesis_and_stride_threat_model(self) -> None:
        chronicle = InMemoryChronicleStub()
        veraxis = Veraxis(chronicle_client=chronicle)

        res = veraxis.design_system_architecture(
            objective="Build deterministic multi-agent patch verification and cryptographic outcome ledger",
            domain="software_engineering",
            include_fitness_audit=True,
        )
        self.assertEqual(res["status"], "complete")
        blueprint = res["blueprint"]
        self.assertTrue(blueprint["dag_verification"]["is_acyclic"])
        self.assertGreaterEqual(len(blueprint["threat_model"]["threats"]), 6)
        self.assertGreaterEqual(res["repository_fitness"]["fitness_score"], 85.0)

    def test_pillar_3_4_5_cegis_autonomous_self_healing_repair_and_governance(self) -> None:
        chronicle = InMemoryChronicleStub()
        veraxis = Veraxis(chronicle_client=chronicle)

        buggy_source = (
            '"""Buggy Sharpe-like Efficiency Calculator."""\n'
            "from __future__ import annotations\n\n"
            "def calculate_efficiency(pnl: float, volatility: float) -> float\n"
            "    return pnl / volatility\n"
        )
        owner_acceptance = (
            "import unittest\n"
            "from Veraxis.sandbox_modules.efficiency_calc import calculate_efficiency\n\n"
            "class TestEfficiencyCalcAcceptance(unittest.TestCase):\n"
            "    def test_normal_division(self) -> None:\n"
            "        self.assertAlmostEqual(calculate_efficiency(10.0, 2.5), 4.0)\n\n"
            "    def test_zero_volatility_does_not_crash(self) -> None:\n"
            "        self.assertEqual(calculate_efficiency(10.0, 0.0), 0.0)\n\n"
            "if __name__ == '__main__':\n"
            "    unittest.main()\n"
        )

        result = veraxis.run_patch_pipeline(
            objective="Fix syntax and zero-volatility division hazard in calculate_efficiency",
            candidate_files={"Veraxis/sandbox_modules/efficiency_calc.py": buggy_source},
            acceptance_files={"acceptance/test_efficiency_calc.py": owner_acceptance},
            allowed_paths=["Veraxis/sandbox_modules"],
            retry_budget=3,
        )

        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["state"], "awaiting_human_release_review")

        vr = result["validation_report"]
        self.assertEqual(vr["schema"], VALIDATION_REPORT_SCHEMA_V1)
        self.assertEqual(vr["status"], "complete")
        self.assertTrue(vr["cegis"]["repaired_via_cegis"])
        self.assertGreaterEqual(vr["cegis"]["attempts_used"], 2)
        self.assertEqual(vr["checks"]["independent_acceptance"]["status"], "passed")
        self.assertTrue(vr["checks"]["independent_acceptance"]["ok"])

        fr = result["forge_review"]
        self.assertEqual(fr["schema"], FORGE_VALIDATION_REVIEW_SCHEMA_V1)
        self.assertEqual(fr["status"], "complete")

        ar = result["aegis_review"]
        self.assertEqual(ar["schema"], AEGIS_PATCH_REVIEW_SCHEMA_V1)
        self.assertEqual(ar["status"], "complete")

        release_res = veraxis.record_release_decision(
            task_id=result["task_id"],
            decision="accepted",
            reviewer="chief_architect",
            rationale="CEGIS automatically repaired syntax and zero-division hazard; all 5 gates and Forge/Aegis reviews passed.",
        )
        self.assertEqual(release_res["status"], "complete")
        self.assertEqual(release_res["state"], "accepted_for_manual_integration")
        forge_outcome = release_res["forge_outcome"]
        self.assertEqual(forge_outcome["status"], "complete")
        self.assertEqual(forge_outcome["memory_id"], f"veraxis-outcome-{result['task_id']}")

        stored_outcome_mem = chronicle.get_memory(f"veraxis-outcome-{result['task_id']}")
        self.assertIsNotNone(stored_outcome_mem)
        stored_outcome = json.loads(stored_outcome_mem["content"])  # type: ignore[index]
        self.assertEqual(stored_outcome["schema"], FORGE_OUTCOME_SCHEMA_V2)
        self.assertEqual(stored_outcome["decision"], "accepted")
        self.assertEqual(stored_outcome["evidence"]["validation_report_sha256"], artifact_digest(vr))
        self.assertEqual(stored_outcome["evidence"]["forge_review_sha256"], artifact_digest(fr))
        self.assertEqual(stored_outcome["evidence"]["aegis_review_sha256"], artifact_digest(ar))

    def test_aegis_and_sandbox_reject_unsafe_code_and_path_traversal(self) -> None:
        chronicle = InMemoryChronicleStub()
        veraxis = Veraxis(chronicle_client=chronicle)

        with self.assertRaises(ValueError):
            veraxis.run_patch_pipeline(
                objective="Attempt unauthorized write outside scope",
                candidate_files={"Oracle/unauthorized.py": "x = 1\n"},
                allowed_paths=["Veraxis/sandbox_modules"],
            )

        unsafe_source = (
            "def unsafe_runner(expr: str):\n"
            "    return eval(expr)\n"
        )
        res = veraxis.run_patch_pipeline(
            objective="Test static security gate against eval",
            candidate_files={"Veraxis/sandbox_modules/unsafe_mod.py": unsafe_source},
            allowed_paths=["Veraxis/sandbox_modules"],
            retry_budget=0,
        )
        self.assertEqual(res["status"], "failed")
        self.assertFalse(res["validation_report"]["checks"]["static_security"]["ok"])

    def test_pillar_6_continual_learning_and_forge_paired_policy_evaluation(self) -> None:
        chronicle = InMemoryChronicleStub()
        veraxis = Veraxis(chronicle_client=chronicle)

        learn_res = veraxis.execute(
            "coding_agent.learn",
            {
                "failure_signature": "KeyError on optional nested dictionary lookup",
                "root_cause": "Direct bracket indexing used on optional telemetry payload",
                "remediation_rule": "Use .get() with typed default fallback when reading nested dictionary fields",
                "domain_tags": ["dict", "safety"],
                "confidence": 0.96,
            },
        )
        self.assertEqual(learn_res["status"], "complete")
        self.assertEqual(learn_res["action"], "distilled_axiom")

        bench_res = veraxis.run_policy_benchmark_evaluation()
        self.assertEqual(bench_res["status"], "complete")
        comp = bench_res["comparison"]
        self.assertEqual(comp["status"], "complete")
        report = comp["report"]
        self.assertEqual(report["schema"], FORGE_POLICY_COMPARISON_SCHEMA_V1)
        self.assertEqual(report["recommendation"], "eligible_for_supervised_shadow_trial")
        self.assertEqual(report["paired_candidate_wins"], 6)
        self.assertEqual(report["paired_baseline_wins"], 0)
        self.assertLessEqual(report["paired_sign_test_p_value"], 0.05)


if __name__ == "__main__":
    unittest.main()

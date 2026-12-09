"""Veraxis FastAPI Router (/api/coding-agent/*).

Provides institutional HTTP endpoints for:
- Deep repository AST & call-graph analysis (/understand)
- System architecture synthesis & layer fitness (/architect)
- Context-exact implementation planning (/plan)
- Isolated worktree execution, 5-gate verification & CEGIS repair (/patch)
- Spectrum/traceback fault localization & autonomous repair (/debug)
- Automated property & boundary test synthesis (/test)
- Chronicle Failure-to-Axiom continual learning (/learn, /axioms)
- Task lineage & Human Release Gate (/tasks, /tasks/{task_id}, /tasks/{task_id}/release-decision)
- Forge paired policy statistical evaluation (/evaluation/benchmark)
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from Veraxis.agents.coding_agent import Veraxis

try:
    from fastapi import APIRouter, HTTPException
    from pydantic import BaseModel, Field
except ImportError:
    class APIRouter:  # type: ignore[no-redef]
        def __init__(self, **_kw: Any) -> None:
            pass
        def get(self, *_a: Any, **_kw: Any):
            return lambda fn: fn
        def post(self, *_a: Any, **_kw: Any):
            return lambda fn: fn

    class HTTPException(Exception):  # type: ignore[no-redef]
        def __init__(self, status_code: int = 400, detail: str = "") -> None:
            super().__init__(detail)
            self.status_code = status_code
            self.detail = detail

    class BaseModel:  # type: ignore[no-redef]
        def model_dump(self) -> Dict[str, Any]:
            return dict(self.__dict__)

    def Field(default: Any = None, **_kw: Any) -> Any:  # type: ignore[no-redef]
        return default

router = APIRouter(tags=["Veraxis Coding Agent"])

_FALLBACK_AGENT: Optional[Veraxis] = None


def get_veraxis_agent() -> Veraxis:
    global _FALLBACK_AGENT
    try:
        import ecosystem
        agent = getattr(ecosystem, "AGENTS", {}).get("coding_agent")
        if isinstance(agent, Veraxis):
            return agent
    except Exception:
        pass
    if _FALLBACK_AGENT is None:
        _FALLBACK_AGENT = Veraxis()
    return _FALLBACK_AGENT


class UnderstandRequest(BaseModel):
    target_paths: Optional[List[str]] = None
    changed_files: Optional[List[str]] = None
    inline_sources: Optional[Dict[str, str]] = None


class ArchitectRequest(BaseModel):
    objective: str = Field(..., min_length=1)
    domain: str = "software_engineering"
    constraints: Optional[List[str]] = None
    target_modules: Optional[List[str]] = None
    include_fitness_audit: bool = True


class PlanRequest(BaseModel):
    objective: str = Field(..., min_length=1)
    target_paths: Optional[List[str]] = None
    acceptance_criteria: Optional[List[str]] = None
    constraints: Optional[List[str]] = None


class PatchRequest(BaseModel):
    objective: str = Field(default="Execute verified institutional code patch")
    candidate_files: Optional[Dict[str, str]] = None
    acceptance_files: Optional[Dict[str, str]] = None
    candidate_test_files: Optional[Dict[str, str]] = None
    base_files: Optional[Dict[str, str]] = None
    allowed_paths: Optional[List[str]] = None
    policy_version: str = "veraxis-policy-v2.1-institutional"
    retry_budget: int = 2
    task_id: Optional[str] = None
    base_commit: Optional[str] = None


class DebugRequest(BaseModel):
    error_output: str = ""
    candidate_files: Dict[str, str]
    acceptance_files: Optional[Dict[str, str]] = None
    allowed_paths: Optional[List[str]] = None
    objective: str = "Autonomous counterexample-guided fault repair"
    retry_budget: int = 3


class TestSynthesisRequest(BaseModel):
    module_path: str = "Veraxis/sandbox_modules/target.py"
    source: str = ""
    execute_in_sandbox: bool = True


class LearnRequest(BaseModel):
    query: Optional[str] = None
    task_id: Optional[str] = None
    failure_signature: Optional[str] = None
    root_cause: Optional[str] = None
    remediation_rule: Optional[str] = None
    domain_tags: Optional[List[str]] = None
    confidence: float = 0.95
    limit: int = 8


class ReleaseDecisionRequest(BaseModel):
    decision: str = Field(..., description="'accepted' or 'rejected'")
    reviewer: str = Field(..., min_length=1)
    rationale: str = Field(..., min_length=1)


class BenchmarkRequest(BaseModel):
    baseline_policy_version: str = "veraxis-policy-v1.0-baseline"
    candidate_policy_version: str = "veraxis-policy-v2.1-institutional"
    tasks: Optional[List[Dict[str, Any]]] = None


@router.get("/status")
def veraxis_status() -> Dict[str, Any]:
    agent = get_veraxis_agent()
    return {
        "status": "online",
        "agent": "Veraxis",
        "agent_id": agent.name,
        "domain": agent.domain,
        "capabilities": agent.capabilities,
    }


@router.get("/dashboard")
def veraxis_dashboard() -> Dict[str, Any]:
    agent = get_veraxis_agent()
    return agent.get_dashboard_snapshot()


@router.get("/tasks")
def list_veraxis_tasks(limit: int = 25, state: Optional[str] = None) -> Dict[str, Any]:
    agent = get_veraxis_agent()
    return agent.execute("coding_agent.task.list", {"limit": limit, "state": state})


@router.get("/tasks/{task_id}")
def get_veraxis_task(task_id: str) -> Dict[str, Any]:
    agent = get_veraxis_agent()
    res = agent.execute("coding_agent.task.status", {"task_id": task_id})
    if res.get("status") == "error":
        raise HTTPException(status_code=404, detail=res.get("error", "Task not found"))
    return res


@router.get("/axioms")
def get_veraxis_axioms(query: str = "", limit: int = 12) -> Dict[str, Any]:
    agent = get_veraxis_agent()
    return agent.execute("coding_agent.learn", {"query": query, "limit": limit})


@router.post("/understand")
def veraxis_understand(req: UnderstandRequest) -> Dict[str, Any]:
    agent = get_veraxis_agent()
    return agent.understand_codebase(
        target_paths=req.target_paths,
        changed_files=req.changed_files,
        inline_sources=req.inline_sources,
    )


@router.post("/architect")
def veraxis_architect(req: ArchitectRequest) -> Dict[str, Any]:
    agent = get_veraxis_agent()
    return agent.design_system_architecture(
        objective=req.objective,
        domain=req.domain,
        constraints=req.constraints,
        target_modules=req.target_modules,
        include_fitness_audit=req.include_fitness_audit,
    )


@router.post("/plan")
def veraxis_plan(req: PlanRequest) -> Dict[str, Any]:
    agent = get_veraxis_agent()
    return agent.plan_implementation(
        objective=req.objective,
        target_paths=req.target_paths or ["Veraxis"],
        acceptance_criteria=req.acceptance_criteria,
        constraints=req.constraints,
    )


@router.post("/patch")
def veraxis_patch(req: PatchRequest) -> Dict[str, Any]:
    agent = get_veraxis_agent()
    try:
        return agent.run_patch_pipeline(
            objective=req.objective,
            candidate_files=req.candidate_files,
            acceptance_files=req.acceptance_files,
            candidate_test_files=req.candidate_test_files,
            base_files=req.base_files,
            allowed_paths=req.allowed_paths,
            policy_version=req.policy_version,
            retry_budget=req.retry_budget,
            task_id=req.task_id,
            base_commit=req.base_commit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/debug")
def veraxis_debug(req: DebugRequest) -> Dict[str, Any]:
    agent = get_veraxis_agent()
    try:
        return agent.debug_and_repair(
            error_output=req.error_output,
            candidate_files=req.candidate_files,
            acceptance_files=req.acceptance_files,
            allowed_paths=req.allowed_paths,
            objective=req.objective,
            retry_budget=req.retry_budget,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/test")
def veraxis_test(req: TestSynthesisRequest) -> Dict[str, Any]:
    agent = get_veraxis_agent()
    return agent.generate_and_run_tests(
        module_path=req.module_path,
        source=req.source,
        execute_in_sandbox=req.execute_in_sandbox,
    )


@router.post("/learn")
def veraxis_learn(req: LearnRequest) -> Dict[str, Any]:
    agent = get_veraxis_agent()
    return agent.execute("coding_agent.learn", req.model_dump())


@router.post("/tasks/{task_id}/release-decision")
def veraxis_release_decision(task_id: str, req: ReleaseDecisionRequest) -> Dict[str, Any]:
    agent = get_veraxis_agent()
    try:
        return agent.record_release_decision(
            task_id=task_id,
            decision=req.decision,
            reviewer=req.reviewer,
            rationale=req.rationale,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/evaluation/benchmark")
def veraxis_evaluation_benchmark(req: BenchmarkRequest) -> Dict[str, Any]:
    agent = get_veraxis_agent()
    return agent.run_policy_benchmark_evaluation(
        baseline_policy_version=req.baseline_policy_version,
        candidate_policy_version=req.candidate_policy_version,
        tasks=req.tasks,
    )

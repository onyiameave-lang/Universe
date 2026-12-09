"""Agent directory and authoritative dashboard data routes."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool


router = APIRouter(tags=["Agent dashboards"])
UNIVERSE_AGENT_NAMES = (
    "nexus", "oracle", "atlas", "sentinel", "pulse", "forge", "aegis", "chronicle", "genesis",
    "coding_agent",
)


def _dashboard_builder(request: Request):
    builder = getattr(request.app.state, "agent_dashboard_builder", None)
    if builder is None:
        raise HTTPException(status_code=503, detail="Agent dashboard data service is unavailable.")
    return builder


@router.get("/agents")
async def list_agents(request: Request) -> list[Dict[str, Any]]:
    agents = getattr(request.app.state, "agents", {})
    names = list(UNIVERSE_AGENT_NAMES) + list(agents.keys())
    builder = _dashboard_builder(request)
    results = []
    seen = set()
    for name in names:
        name_low = str(name).strip().lower()
        if not name_low or name_low in seen:
            continue
        seen.add(name_low)
        data = await run_in_threadpool(builder, name_low)
        if name_low == "coding_agent":
            data["name"] = "Veraxis"
            data["display_name"] = "Veraxis"
        results.append({
            "id": data.get("id", name_low),
            "name": data.get("name", name_low.title()),
            "repository": data.get("repository", name_low.title()),
            "domain": data.get("domain", ""),
            "description": data.get("description", data.get("overview", "")),
            "status": data.get("status", "unavailable"),
            "running": data.get("running"),
            "capabilities": data.get("capabilities", []),
            "overview": data.get("overview", ""),
            "suggestions": data.get("suggestions", []),
            "metrics": data.get("metrics", {}),
        })
    return results


@router.get("/agents/{name}/data")
async def agent_data(name: str, request: Request, broker: str = "all") -> Dict[str, Any]:
    name_low = name.strip().lower()
    agents = getattr(request.app.state, "agents", {})
    if name_low not in agents and name_low not in UNIVERSE_AGENT_NAMES:
        raise HTTPException(status_code=404, detail=f"Agent '{name}' not found")
    return await run_in_threadpool(_dashboard_builder(request), name_low, broker)

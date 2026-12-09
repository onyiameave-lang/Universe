#!/usr/bin/env python3
"""
api.py - FastAPI interface for the Universal AI ecosystem.
Bridges the autonomous agent backend with the HTML frontends.
"""
import sys
import logging
import re
import os
import hmac
import subprocess
import threading
import signal
from datetime import datetime, timezone
from urllib.parse import urlsplit
from pathlib import Path
from typing import Dict, Any, List, Optional
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from contextlib import asynccontextmanager
import time

# Add current dir to path for imports
ROOT = Path(__file__).resolve().parent
FRONTEND_ROOT = ROOT / "frontend"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Load root configuration before importing ecosystem/shared singletons. This
# also uses the built-in parser when python-dotenv is absent from the venv.
from shared.startup import load_dotenv_early
load_dotenv_early(__file__)

import ecosystem

# Import agent interface routers
from Nexus.api.interface import router as nexus_router
from Oracle.api.interface import router as oracle_router
from Atlas.api.interface import router as atlas_router
from Pulse.api.interface import router as pulse_router
from Aegis.api.interface import router as aegis_router
from Sentinel.api.interface import router as sentinel_router
from Forge.api.interface import router as forge_router
from Genesis.api.interface import router as genesis_router
from Veraxis.api.interface import router as coding_agent_router
from Chronicle.api.interface import router as chronicle_router
from Nexus.api.agent_dashboard import router as agent_dashboard_router
from Nexus.api.agent_dashboard import UNIVERSE_AGENT_NAMES as ALL_UNIVERSE_AGENTS

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
logger = logging.getLogger("api")

# Global state to hold agents
AGENTS: Dict[str, Any] = {}
LOGS: List[Dict[str, Any]] = []
_ORACLE_RUNNERS: Dict[str, Dict[str, Any]] = {}
_ORACLE_RUNNERS_LOCK = threading.Lock()
_ORACLE_RUNNER_STOP_GRACE_SEC = 15


def _stop_owned_oracle_process(process: subprocess.Popen, broker_name: str) -> bool:
    """Stop an API-owned trader, escalating only after its graceful window expires."""
    if process.poll() is not None:
        return True
    try:
        process.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
        process.wait(timeout=_ORACLE_RUNNER_STOP_GRACE_SEC)
        logger.info("Oracle %s trader stopped gracefully (pid=%s)", broker_name, process.pid)
        return True
    except subprocess.TimeoutExpired:
        logger.error("Oracle %s trader ignored graceful shutdown; terminating pid=%s",
                     broker_name, process.pid)
    except (OSError, ValueError) as exc:
        logger.warning("Could not request Oracle %s trader shutdown (pid=%s): %s",
                       broker_name, process.pid, type(exc).__name__)

    # This child is an API-owned, demo-only process. Do not leave its workers
    # behind to contend with a later run. Broker state must be reconciled on
    # the next start because termination can interrupt an in-flight request.
    try:
        process.terminate()
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        logger.critical("Oracle %s trader did not exit after terminate; killing pid=%s",
                        broker_name, process.pid)
        try:
            process.kill()
            process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            logger.critical("Could not confirm Oracle %s trader exit (pid=%s)",
                            broker_name, process.pid)
            return False
    except (OSError, ValueError) as exc:
        logger.critical("Could not terminate Oracle %s trader (pid=%s): %s",
                        broker_name, process.pid, type(exc).__name__)
        return process.poll() is not None
    return process.poll() is not None

AGENT_CHAT_TASKS = {
    "oracle":    "portfolio.status",
    "sentinel":  "news.report",
    "pulse":     "social.report",
    "atlas":     "research.investigate",
    "chronicle": "memory.answer",
    "nexus":     "ecosystem.route",
    "forge":     "backends.catalog",
    "genesis":   "registry.list",
    "aegis":     "ecosystem.health",
}

_SYMBOL_RE = re.compile(
    r"\b(EURUSD|GBPUSD|USDJPY|USDCHF|AUDUSD|NZDUSD|USDCAD|XAUUSD|XAGUSD|"
    r"BTCUSD|ETHUSD|SOLUSD|XRPUSD|BNBUSD|ADAUSD|US30|US500|SPX|NASDAQ|"
    r"AAPL|MSFT|NVDA|GOOGL|AMZN|META|TSLA|[A-Z]{3,6}USD)\b",
    re.IGNORECASE,
)

def _extract_symbol_from_text(text: str) -> Optional[str]:
    match = _SYMBOL_RE.search(text or "")
    return match.group(0).upper() if match else None

def _chat_task_for(name: str, message: str) -> str:
    q = (message or "").lower()
    if name == "oracle":
        if _extract_symbol_from_text(message) and any(
            word in q for word in ("buy", "sell", "trade", "signal", "outlook", "market", "forecast", "should i")
        ):
            return "trade.signal"
        return "portfolio.status"
    if name == "atlas":
        return "research.investigate"
    if name == "nexus":
        return "ecosystem.route"
    return AGENT_CHAT_TASKS.get(name, "user.query")

def _capability_task_for(agent: Any, message: str, fallback: str) -> str:
    if fallback == "trade.signal":
        return fallback
    capabilities = list(getattr(agent, "capabilities", []) or [])
    if not capabilities:
        return fallback
    words = set(re.findall(r"[a-z0-9]+", (message or "").lower()))
    stems = {w[:7] for w in words if len(w) > 2}
    best_task = fallback
    best_score = 0
    for capability in capabilities:
        cap_terms = re.findall(r"[a-z0-9]+", capability.lower())
        cap_stems = {term[:7] for term in cap_terms if len(term) > 2}
        score = len(stems & cap_stems)
        if capability == fallback:
            score += 1
        if score > best_score:
            best_score = score
            best_task = capability
    return best_task if best_score > 0 else fallback

def _addressed_agent(message: str) -> tuple[Optional[str], str]:
    text = (message or "").strip()
    if not text:
        return None, text
    names = sorted(AGENTS.keys(), key=len, reverse=True)
    for name in names:
        display = re.escape(name)
        patterns = [
            rf"^{display}\b\s*[:,\-]?\s*(.*)$",
            rf"^ask\s+{display}\b\s+(?:to\s+)?(.*)$",
            rf"^talk\s+to\s+{display}\b\s*(?:about\s+)?(.*)$",
        ]
        for pattern in patterns:
            match = re.match(pattern, text, flags=re.IGNORECASE)
            if match:
                cleaned = (match.group(1) or text).strip()
                return name, cleaned or text
    return None, text

def add_log(agent: str, type: str, msg: str):
    LOGS.append({
        "time": time.strftime("%H:%M:%S"),
        "agent": agent.upper(),
        "type": type.upper(),
        "msg": msg
    })
    if len(LOGS) > 100:
        LOGS.pop(0)

def _short(value: Any, limit: int = 220) -> str:
    text = "" if value is None else str(value)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"

def _status_label(value: Any) -> str:
    return str(value or "active").replace("_", " ").title()

def _extract_text(result: Any, agent_name: str = "") -> str:
    """Convert nested agent output into a human-readable chat response."""
    if result is None:
        return "No response was produced."
    if isinstance(result, str):
        return result
    if not isinstance(result, dict):
        return _short(result, 1200)

    # ── PRIORITY 0: human_summary — Nexus always sets this as the pre-formatted output ──
    # Check this FIRST before any other extraction to ensure Nexus's formatted output wins.
    # BUT: filter out operational traces that contaminate the summary
    human_summary = result.get("human_summary")
    if isinstance(human_summary, str) and human_summary.strip() and len(human_summary.strip()) > 10:
        summary = human_summary.strip()
        # Filter out lines containing operational traces
        lines = [line.strip() for line in summary.split("\n")]
        clean_lines = []
        for line in lines:
            if not line:  # Keep empty lines for formatting
                clean_lines.append(line)
                continue
            lowered = line.lower()
            # Skip lines that are pure operational noise
            if any(marker in lowered for marker in (
                "nexus routed",
                "fast-path",
                "could not gather",
                "specialist",
                "experiencing delays",
                "no approach succeeded",
                "research paths",
                "answered from chronicle",
                "atlas could not",
                "all paths below",
                "degradation",
                "failed_retrieval",
                "unavailable",
                "status=error",
            )):
                continue
            clean_lines.append(line)
        
        cleaned = "\n".join(clean_lines).strip()
        if cleaned and len(cleaned) > 10:
            return cleaned
        # If all lines were filtered out, return a generic message
        return "The ecosystem is processing your request. Please try a more specific query."

    session = result.get("session")
    if isinstance(session, dict) and isinstance(session.get("synthesis"), str) and session["synthesis"].strip():
        return session["synthesis"].strip()

    results = result.get("results")
    if isinstance(results, dict):
        parts = []
        for domain, item in results.items():
            output = item.get("output") if isinstance(item, dict) else item
            text = _extract_text(output, str(domain))
            if text and not text.lstrip().startswith("{"):
                parts.append(f"{str(domain).title()}: {text}")
        if parts:
            return "\n\n".join(parts[:4])

    memories = result.get("memories")
    if agent_name == "chronicle" and isinstance(memories, list):
        parts = []
        for memory in memories:
            text = ""
            if isinstance(memory, dict):
                if memory.get("pillar") in {"evolutionary", "operational", "strategy"}:
                    continue
                text = memory.get("summary") or memory.get("content") or memory.get("answer") or ""
            else:
                text = str(memory)
            text = " ".join(str(text).split())
            lowered = text.lower()
            if any(marker in lowered for marker in (
                "nexus routed query",
                "chronicle fast-path hit",
                "could not gather fresh",
                "specialist agent unavailable",
                "strategy '",
                "experiencing delays",
                "no approach succeeded",
                "live research paths were exhausted",
                "answered from chronicle",
                "atlas could not gather",
                "i will not invent",
                "all paths below target",
                "graceful degradation",
                "failed_retrieval",
            )):
                continue
            # Skip pure JSON / dict-like entries
            if text.lstrip().startswith(("{", "[")):
                continue
            if len(text) > 20:
                parts.append(_short(text, 400))
        if parts:
            return "Chronicle found these relevant memories:\n" + "\n\n".join(f"- {p}" for p in parts[:4])
        return (
            "Chronicle searched its memory but found no clean knowledge records for this query. "
            "Try asking a more specific question or check back after more interactions."
        )

    # ── Aegis health response — format as human-readable status ──
    if agent_name == "aegis":
        health = result.get("health") or {}
        if isinstance(health, dict) and "audit_entries" in health:
            entries = health.get("audit_entries", 0)
            violations = health.get("violations", 0)
            chain = health.get("chain_intact", True)
            quarantined = health.get("quarantined_agents") or []
            risk_reg = health.get("risk_register") or {}
            anomaly = health.get("anomaly") or {}
            thresholds = health.get("learned_thresholds") or {}
            lines = [
                f"🛡️ Aegis Governance Status",
                f"",
                f"Audit log: {entries:,} entries recorded",
                f"Constitutional chain integrity: {'✅ intact' if chain else '⚠️ broken'}",
                f"Policy violations tracked: {violations}",
            ]
            if violations > 0:
                lines.append(f"⚠️ {violations} governance violation(s) are being actively monitored.")
            if quarantined:
                lines.append(f"Quarantined agents: {', '.join(quarantined)}")
            else:
                lines.append("No agents currently quarantined.")
            if anomaly:
                total_anomalies = anomaly.get("total", 0)
                lines.append(f"Anomalies detected: {total_anomalies}")
            if risk_reg:
                high_risk = [k for k, v in risk_reg.items() if isinstance(v, dict) and v.get("exposure", 0) > 2]
                if high_risk:
                    lines.append(f"High-risk entities: {', '.join(high_risk[:5])}")
            lines.append(f"Risk thresholds (learned): quarantine>{thresholds.get('quarantine_exposure','?')}, escalate>{thresholds.get('escalate_exposure','?')}")
            return "\n".join(lines)

    for key in ("summary", "answer", "message", "text", "reply"):
        value = result.get(key)
        if isinstance(value, str) and value.strip():
            stripped = value.strip()
            if stripped.startswith("{") and stripped.endswith("}"):
                try:
                    import json
                    parsed = json.loads(stripped)
                    parsed_text = _extract_text(parsed, agent_name)
                    if parsed_text and not parsed_text.startswith("{"):
                        return parsed_text
                except Exception:
                    pass
            return value.strip()

    report = result.get("report")
    if isinstance(report, dict):
        for key in ("summary", "answer", "text", "note"):
            value = report.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        findings = report.get("findings")
        if isinstance(findings, list) and findings:
            return "\n".join(f"- {_short(item, 180)}" for item in findings[:5])

    if "portfolio" in result:
        portfolio = result.get("portfolio") or {}
        if isinstance(portfolio, dict):
            open_positions = portfolio.get("open_positions", portfolio.get("positions", []))
            return (
                "Oracle portfolio is available. "
                f"Paper mode: {portfolio.get('paper', 'unknown')}. "
                f"Open positions: {len(open_positions) if isinstance(open_positions, list) else open_positions}."
            )

    if "signal" in result and isinstance(result.get("signal"), dict):
        sig = result["signal"]
        symbol = result.get("symbol") or sig.get("symbol") or "symbol"
        call = sig.get("call", "hold")
        direction = sig.get("direction", 0)
        confidence = sig.get("confidence", 0)
        regime = result.get("regime") or "unknown regime"
        source_note = "evolved champion" if result.get("using_evolved_champion") else "indicator/fusion model"
        return (
            f"Oracle signal for {symbol}: {str(call).upper()} "
            f"(direction {direction}, confidence {round(float(confidence) * 100)}%). "
            f"Regime: {regime}. Source: {source_note}. This is analysis, not financial advice."
        )

    if "health" in result:
        health = result.get("health") or {}
        if isinstance(health, dict):
            return (
                "Aegis health check complete. "
                f"Audit entries: {health.get('audit_entries', 0)}. "
                f"Violations: {health.get('violations', 0)}. "
                f"Chain intact: {health.get('chain_intact', 'unknown')}."
            )

    if "registry" in result:
        registry = result.get("registry") or {}
        if isinstance(registry, dict):
            return f"Genesis registry is online with {registry.get('total_created', registry.get('total', 0))} created agents recorded."

    if "catalog" in result:
        catalog = result.get("catalog") or {}
        available = [name for name, data in catalog.items()
                     if isinstance(data, dict) and data.get("available")]
        return f"Forge has {len(available)} available training backends: {', '.join(available[:8]) or 'none detected'}."

    if "analysis" in result and isinstance(result.get("analysis"), dict):
        analysis = result["analysis"]
        gap = analysis.get("gap") or analysis.get("capability_gap") or analysis.get("summary")
        recommendation = analysis.get("recommendation") or analysis.get("next_step") or analysis.get("action")
        parts = ["Genesis completed a capability analysis."]
        if gap:
            parts.append(f"Gap: {_short(gap, 260)}")
        if recommendation:
            parts.append(f"Recommendation: {_short(recommendation, 260)}")
        return " ".join(parts)

    source_status = result.get("source_status")
    if result.get("status") == "complete" and result.get("report") is None and isinstance(source_status, dict):
        checked = ", ".join(k for k in source_status.keys() if not str(k).startswith("_")) or "configured sources"
        return (
            "I could not retrieve live items for this question right now. "
            f"Checked: {checked}. The agent is online, but the live source path returned no usable data."
        )

    if result.get("status") == "complete" and result.get("report") is None and result.get("fallback_mode"):
        return (
            "No matching live social data was collected. "
            f"Fallback mode: {result.get('fallback_mode')}. The agent stayed online and reported the limitation clearly."
        )

    if result.get("status") == "error":
        return result.get("message") or f"{agent_name or 'Agent'} reported an error."

    return _short(result, 1200)

def _confidence(result: Any) -> Optional[float]:
    if not isinstance(result, dict):
        return None
    candidates = [
        result.get("confidence"),
        (result.get("report") or {}).get("confidence") if isinstance(result.get("report"), dict) else None,
        (result.get("signal") or {}).get("confidence") if isinstance(result.get("signal"), dict) else None,
    ]
    for value in candidates:
        if isinstance(value, (int, float)):
            return round(float(value), 4)
    return None

def _evidence(result: Any) -> List[Any]:
    if not isinstance(result, dict):
        return []
    report = result.get("report")
    if isinstance(report, dict) and isinstance(report.get("evidence"), list):
        return report["evidence"][:5]
    if isinstance(result.get("evidence"), list):
        return result["evidence"][:5]
    memories = result.get("memories")
    if isinstance(memories, list):
        return memories[:5]
    return []

def _normalize_agent_response(name: str, task: str, result: Any) -> Dict[str, Any]:
    status = result.get("status", "complete") if isinstance(result, dict) else "complete"
    return {
        "agent": name,
        "task": task,
        "status": status,
        "response": _extract_text(result, name),
        "confidence": _confidence(result),
        "evidence": _evidence(result),
        "data": result,
    }

def _call_agent(agent: Any, task: str, ctx: Dict[str, Any], fallback: str) -> Any:
    if hasattr(agent, "act"):
        return agent.act(task, ctx)
    if hasattr(agent, "execute"):
        return agent.execute(task, ctx)
    return fallback

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Booting AI Ecosystem...")
    add_log("system", "boot", "Starting AI Ecosystem")
    AGENTS.clear()
    # The V2 bridge can run beside a V1 trading process without starting a
    # second Oracle agent. Boot the shared governance/research dependencies
    # needed by Genesis capability cases, but keep Sentinel, Pulse, and Oracle
    # out of this bridge-only process.
    bridge_only = os.getenv("ORACLE_FORGE_BRIDGE_ONLY", "false").strip().lower() in {"1", "true", "yes"}
    boot_order = (["chronicle", "atlas", "nexus", "aegis", "forge", "coding_agent", "genesis"] if bridge_only else
                  ["chronicle", "atlas", "nexus", "aegis", "sentinel", "pulse", "forge", "coding_agent", "genesis", "oracle"])
    chronicle = None
    for name in boot_order:
        ecosystem._unload_conflicting_modules()
        if name not in ecosystem.REPO_MAP:
            continue
        folder, rel, cls = ecosystem.REPO_MAP[name]
        try:
            C = ecosystem._load(folder, rel, cls)
            if name == "chronicle":
                inst = C()
                chronicle = inst
            elif name == "atlas":
                inst = C(chronicle_client=chronicle)
            elif name == "aegis":
                inst = C(chronicle_client=chronicle, atlas_client=AGENTS.get("atlas"))
            elif name == "forge":
                inst = C(chronicle_client=chronicle, atlas_client=AGENTS.get("atlas"))
            elif name == "genesis":
                inst = C(chronicle_client=chronicle, atlas_client=AGENTS.get("atlas"),
                         aegis_client=AGENTS.get("aegis"), nexus_client=AGENTS.get("nexus"),
                         forge_client=AGENTS.get("forge"))
            elif name == "coding_agent":
                inst = C(chronicle_client=chronicle, atlas_client=AGENTS.get("atlas"),
                         forge_client=AGENTS.get("forge"), aegis_client=AGENTS.get("aegis"))
            elif name == "oracle":
                inst = C(chronicle_client=chronicle, atlas_client=AGENTS.get("atlas"),
                         sentinel_client=AGENTS.get("sentinel"), pulse_client=AGENTS.get("pulse"),
                         forge_client=AGENTS.get("forge"))
            elif name == "nexus":
                inst = C(chronicle_client=chronicle, atlas_client=AGENTS.get("atlas"))
            else:
                inst = C()
            if hasattr(inst, "start"):
                inst.start()
            AGENTS[name] = inst
            add_log(name, "ready", f"Agent {name} online and operational")
        except Exception as exc:
            logger.error("Failed to load agent %s: %s", name, exc)
            add_log(name, "error", f"Initialization failed: {exc}")
    ecosystem._unload_conflicting_modules()
    nexus = AGENTS.get("nexus")
    if nexus and hasattr(nexus, "register_agent"):
        for agent_name, agent in AGENTS.items():
            if agent_name == "nexus":
                continue
            try:
                nexus.register_agent(agent_name, agent)
            except Exception as exc:
                logger.warning("Could not register %s with Nexus: %s", agent_name, exc)
    app.state.agents = AGENTS
    app.state.agent_dashboard_builder = _get_rich_or_fallback_dashboard
    yield
    with _ORACLE_RUNNERS_LOCK:
        owned_runners = list(_ORACLE_RUNNERS.items())
    for broker_name, record in owned_runners:
        process = record.get("process")
        if not process or process.poll() is not None:
            continue
        stopped = await run_in_threadpool(_stop_owned_oracle_process, process, broker_name)
        if not stopped:
            logger.critical("Oracle %s trader may still be running after API shutdown (pid=%s)",
                            broker_name, process.pid)
    for name, agent in list(AGENTS.items()):
        try:
            if hasattr(agent, "stop"):
                agent.stop()
        except Exception as exc:
            logger.warning("Error stopping %s: %s", name, exc)

app = FastAPI(title="Universal AI Ecosystem API", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.include_router(nexus_router, prefix="/api/nexus", tags=["Nexus"])
app.include_router(oracle_router, prefix="/api/oracle", tags=["Oracle"])
app.include_router(atlas_router, prefix="/api/atlas", tags=["Atlas"])
app.include_router(pulse_router, prefix="/api/pulse", tags=["Pulse"])
app.include_router(aegis_router, prefix="/api/aegis", tags=["Aegis"])
app.include_router(sentinel_router, prefix="/api/sentinel", tags=["Sentinel"])
app.include_router(forge_router, prefix="/api/forge", tags=["Forge"])
app.include_router(genesis_router, prefix="/api/genesis", tags=["Genesis"])
app.include_router(coding_agent_router, prefix="/api/coding-agent", tags=["Coding Agent"])
app.include_router(chronicle_router, prefix="/api/chronicle", tags=["Chronicle"])
app.include_router(agent_dashboard_router)

@app.get("/")
async def root():
    return RedirectResponse(url="/frontend/")

@app.get("/health")
async def health():
    return {"status": "online", "ecosystem": "Universal AI", "active_agents": list(AGENTS.keys()), "version": "1.0.0"}


def _require_local_oracle_control(request: Request) -> None:
    peer = request.client.host if request.client else ""
    if peer not in {"127.0.0.1", "::1", "localhost"}:
        raise HTTPException(status_code=403, detail="Oracle run controls are local-machine only")
    origin = request.headers.get("origin")
    if origin:
        try:
            origin_host = (urlsplit(origin).hostname or "").strip("[]").lower()
        except ValueError:
            origin_host = ""
        if origin_host not in {"127.0.0.1", "localhost", "::1"}:
            raise HTTPException(status_code=403, detail="Oracle run controls require a local browser origin")


@app.get("/api/oracle/run/status")
async def oracle_run_status(request: Request, broker: str = ""):
    _require_local_oracle_control(request)
    selected = broker.strip().lower()
    if selected not in {"", "mt5", "ctrader"}:
        raise HTTPException(status_code=400, detail="broker must be mt5 or ctrader")
    with _ORACLE_RUNNERS_LOCK:
        rows = {}
        owned_brokers = set(_ORACLE_RUNNERS)
        for key, record in list(_ORACLE_RUNNERS.items()):
            process = record.get("process")
            running = bool(process and process.poll() is None)
            rows[key] = {
                "status": ("stopping" if running and record.get("stop_requested_at_unix") else "running") if running else "stopped",
                "pid": process.pid if process else None,
                "started_at_unix": record.get("started_at_unix"),
                "cycles": record.get("cycles"),
                "exit_code": None if running or not process else process.returncode,
                "log_path": str(record.get("log_path") or ""),
            }
    for key in (selected,) if selected else ("mt5", "ctrader"):
        if rows.get(key, {}).get("status") == "running":
            continue
        if key in owned_brokers:
            continue
        snapshot_path = ROOT / "Oracle" / "memory" / f"{key}_dashboard_snapshot.json"
        try:
            import json
            snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
            updated = float(snapshot.get("positions_updated_at_unix") or snapshot.get("account_updated_at_unix") or 0)
            if (snapshot.get("connected") is True and snapshot.get("account_type") == "demo"
                    and 0 <= time.time() - updated < 45):
                rows[key] = {"status": "connected_external", "pid": None,
                             "account_type": "demo", "log_path": None}
        except (OSError, ValueError, TypeError):
            pass
    if selected:
        return {"broker": selected, **rows.get(selected, {"status": "stopped"})}
    return {"runners": rows}


@app.post("/api/oracle/run/start")
async def start_oracle_run(request: Request):
    """Start a local demo trader without ever enabling real-account execution."""
    _require_local_oracle_control(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    broker = str(body.get("broker") or "").strip().lower() if isinstance(body, dict) else ""
    if broker not in {"mt5", "ctrader"}:
        raise HTTPException(status_code=400, detail="Choose MT5 or cTrader before starting Oracle")
    cycles = body.get("cycles") if isinstance(body, dict) else None
    if cycles is not None:
        try:
            cycles = int(cycles)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="cycles must be a positive integer") from exc
        if cycles < 1 or cycles > 10000:
            raise HTTPException(status_code=400, detail="cycles must be between 1 and 10000")

    with _ORACLE_RUNNERS_LOCK:
        existing = _ORACLE_RUNNERS.get(broker, {})
        process = existing.get("process")
        if process and process.poll() is None:
            return {"status": "running", "broker": broker, "pid": process.pid,
                    "message": f"The {broker.upper()} Oracle run is already running."}

        # A recent broker-authenticated snapshot usually means the trader was
        # started in a terminal. Do not create a second process against the same account.
        snapshot_path = ROOT / "Oracle" / "memory" / f"{broker}_dashboard_snapshot.json"
        try:
            import json
            snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
            updated = float(snapshot.get("positions_updated_at_unix") or snapshot.get("account_updated_at_unix") or 0)
            is_demo = str(snapshot.get("account_type") or "").lower() == "demo"
            is_connected = snapshot.get("connected") is True
            if broker not in _ORACLE_RUNNERS and is_demo and is_connected and 0 <= time.time() - updated < 45:
                raise HTTPException(
                    status_code=409,
                    detail=f"A fresh {broker.upper()} snapshot suggests its trader is already running. Check the trader terminal before starting a second instance.",
                )
        except HTTPException:
            raise
        except (OSError, ValueError, TypeError):
            pass

        env = os.environ.copy()
        # The frontend exposes demo-only launch controls. Override inherited
        # host settings for both brokers so a local machine's live-execution
        # flag cannot leak into a process started by this endpoint.
        env["ORACLE_ALLOW_LIVE"] = "false"
        if broker == "mt5":
            # Connect to the actual terminal for verified account/position reads;
            # real-money order execution remains disabled by the broker guard.
            env["ORACLE_PAPER_TRADING"] = "false"
            env["ORACLE_ALLOW_LIVE"] = "false"
            env["ORACLE_REQUIRE_DEMO_ACCOUNT"] = "true"
            module = "Oracle.execution.mt5_demo_trader"
        else:
            env["CTRADER_USE_DEMO"] = "true"
            env["ORACLE_REQUIRE_DEMO_ACCOUNT"] = "true"
            module = "Oracle.execution.ctrader_demo_trader"

        log_dir = ROOT / "Oracle" / "memory" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"frontend_{broker}_trader.log"
        log_handle = log_path.open("a", encoding="utf-8", buffering=1)
        try:
            process = subprocess.Popen(
                [sys.executable, "-m", module] + (["--cycles", str(cycles)] if cycles is not None else []),
                cwd=str(ROOT), env=env, stdin=subprocess.DEVNULL,
                stdout=log_handle, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            )
        except OSError as exc:
            log_handle.close()
            raise HTTPException(status_code=500, detail=f"Could not start Oracle: {type(exc).__name__}") from exc
        log_handle.close()
        _ORACLE_RUNNERS[broker] = {
            "process": process, "started_at_unix": time.time(), "log_path": log_path,
            "cycles": cycles,
        }
        logger.info("Started local Oracle %s demo trader (pid=%s)", broker, process.pid)
        return {"status": "starting", "broker": broker, "pid": process.pid,
                "cycles": cycles,
                "log_path": str(log_path),
                "message": f"Oracle {broker.upper()} demo trader is starting. Verify its broker account before relying on new orders."}


@app.post("/api/oracle/run/stop")
async def stop_oracle_run(request: Request):
    """Stop only an API-owned trader and confirm its process has exited."""
    _require_local_oracle_control(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    broker = str(body.get("broker") or "").strip().lower() if isinstance(body, dict) else ""
    if broker not in {"mt5", "ctrader"}:
        raise HTTPException(status_code=400, detail="Choose MT5 or cTrader before stopping Oracle")
    with _ORACLE_RUNNERS_LOCK:
        record = _ORACLE_RUNNERS.get(broker) or {}
        process = record.get("process")
        if not process or process.poll() is not None:
            raise HTTPException(status_code=404, detail="No API-owned Oracle run is active for this broker")
        record["stop_requested_at_unix"] = time.time()
    stopped = await run_in_threadpool(_stop_owned_oracle_process, process, broker)
    if not stopped:
        raise HTTPException(status_code=500,
                            detail=f"Could not confirm the {broker.upper()} trader process exited; inspect its PID and broker state")
    return {"status": "stopped", "broker": broker, "pid": process.pid,
            "exit_code": process.returncode,
            "message": "The trader process has exited. Reconcile open broker positions before starting another run."}


@app.post("/internal/forge/act")
async def forge_bridge_act(request: Request):
    """Authenticated loopback bridge for Oracle V1 -> Forge V2.

    This exposes a bounded allowlist of Oracle research, demo feedback, and
    decision-observation tasks. It never exposes trading execution or promotion.
    """
    peer = request.client.host if request.client else ""
    if peer not in {"127.0.0.1", "::1"}:
        raise HTTPException(status_code=403, detail="loopback clients only")

    expected_token = os.getenv("ORACLE_FORGE_BRIDGE_TOKEN", "").strip()
    provided_token = request.headers.get("x-oracle-forge-token", "")
    if not expected_token:
        raise HTTPException(status_code=503, detail="Forge bridge token is not configured")
    if not hmac.compare_digest(provided_token, expected_token):
        raise HTTPException(status_code=401, detail="invalid bridge credentials")

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="request body must be JSON")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="request body must be an object")
    task = body.get("task")
    context = body.get("context")
    if task not in {"oracle.strategy.demo_outcome", "oracle.improvement.request",
                    "oracle.ablation.select",
                    "oracle.decision.observation",
                    "oracle.trader.heartbeat",
                    "oracle.cost.observations", "oracle.strategy.catalog.sync",
                    "oracle.market.data.drift.assess"}:
        raise HTTPException(status_code=400, detail="unsupported Forge bridge task")
    if not isinstance(context, dict):
        raise HTTPException(status_code=400, detail="context must be an object")
    if task == "oracle.strategy.demo_outcome":
        outcome = context.get("outcome")
        if not isinstance(outcome, dict) or outcome.get("schema") != "oracle.strategy.demo_outcome.v1":
            raise HTTPException(status_code=400, detail="valid Oracle demo outcome is required")
    if task == "oracle.decision.observation":
        observation = context.get("observation")
        if (not isinstance(observation, dict)
                or observation.get("schema") != "oracle.decision.observation.v1"):
            raise HTTPException(status_code=400, detail="valid Oracle decision observation is required")
    if task == "oracle.trader.heartbeat":
        heartbeat = context.get("heartbeat")
        if (not isinstance(heartbeat, dict)
                or heartbeat.get("schema") != "oracle.trader.heartbeat.v1"):
            raise HTTPException(status_code=400, detail="valid Oracle trader heartbeat is required")
    if task == "oracle.cost.observations":
        symbols = context.get("symbols")
        if (not isinstance(symbols, list) or not symbols or len(symbols) > 100
                or any(not isinstance(item, str)
                       or not re.fullmatch(r"[A-Z0-9._-]{1,24}", item.strip().upper())
                       for item in symbols)):
            raise HTTPException(status_code=400, detail="valid cost observation symbols are required")
    if task == "oracle.strategy.catalog.sync":
        catalog = context.get("catalog")
        if (not isinstance(catalog, dict)
                or catalog.get("schema") != "oracle.strategy_catalog.snapshot.v1"):
            raise HTTPException(status_code=400, detail="valid Oracle strategy catalog snapshot is required")
    if task == "oracle.market.data.drift.assess":
        symbol = context.get("symbol")
        if not isinstance(symbol, str) or not re.fullmatch(r"[A-Z0-9._-]{1,24}", symbol.strip().upper()):
            raise HTTPException(status_code=400, detail="valid drift assessment symbol is required")

    forge = AGENTS.get("forge")
    if forge is None:
        raise HTTPException(status_code=503, detail="Forge V2 is not initialized")
    context = dict(context)
    context["_sender"] = "oracle_v1_bridge"
    started = time.monotonic()
    try:
        result = await run_in_threadpool(_call_agent, forge, task, context, "Forge received the request.")
    except Exception as exc:
        logger.warning("Forge bridge task=%s failed after %.1fs: %s",
                       task, time.monotonic() - started, type(exc).__name__)
        raise HTTPException(status_code=502, detail="Forge could not process the request")
    elapsed = time.monotonic() - started
    result_status = result.get("status") if isinstance(result, dict) else None
    if elapsed >= 5.0 or result_status != "complete":
        logger.warning(
            "Forge bridge task=%s returned result_status=%s in %.1fs",
            task, result_status, elapsed,
        )

    # When V1 reports via the API bridge that it did NOT place a trade
    # (e.g. no_setup, risk_rejected, signal_timeout), trigger the Forge V2
    # Shadow Runner on live 7-TF data for that symbol in the background.
    if task == "oracle.decision.observation":
        obs = context.get("observation") or {}
        obs_symbol = str(obs.get("symbol", "")).strip().upper()
        obs_outcome = str(obs.get("outcome_code", "")).strip()
        if obs_symbol and obs_outcome and obs_outcome != "trade_opened":
            try:
                from Forge.core.shadow_runner import ForgeShadowRunner
                runner = ForgeShadowRunner(
                    ROOT,
                    paper_only=True,
                    output_namespace="api_paper",
                )
                shadow_res = await run_in_threadpool(
                    runner.run_shadow_session, obs_symbol, "ALL", 260, True
                )
                if isinstance(result, dict):
                    result["shadow_runner_triggered"] = True
                    result["shadow_trades_captured"] = shadow_res.get(
                        "v1_missed_opportunities_captured_by_v2", 0
                    )
            except Exception as exc:
                logger.warning(
                    "Shadow runner hook on V1 no-trade observation failed for %s: %s",
                    obs_symbol, type(exc).__name__,
                )

    return {"agent": "forge", "task": task,
            "status": result_status if result_status in {"complete", "blocked", "error"} else "complete",
            "result": result}


@app.get("/internal/forge/oracle/training-status")
async def oracle_forge_training_status(request: Request):
    """Authenticated loopback status for Oracle heartbeat and Forge diagnosis work."""
    peer = request.client.host if request.client else ""
    if peer not in {"127.0.0.1", "::1"}:
        raise HTTPException(status_code=403, detail="loopback clients only")
    expected_token = os.getenv("ORACLE_FORGE_BRIDGE_TOKEN", "").strip()
    provided_token = request.headers.get("x-oracle-forge-token", "")
    if not expected_token:
        raise HTTPException(status_code=503, detail="Forge bridge token is not configured")
    if not hmac.compare_digest(provided_token, expected_token):
        raise HTTPException(status_code=401, detail="invalid bridge credentials")
    forge = AGENTS.get("forge")
    if forge is None:
        raise HTTPException(status_code=503, detail="Forge V2 is not initialized")
    try:
        result = await run_in_threadpool(forge.oracle_improvement.get_oracle_training_status)
    except Exception as exc:
        logger.warning("Forge Oracle status lookup failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Forge could not read Oracle training status")
    if not isinstance(result, dict) or result.get("status") != "complete":
        raise HTTPException(status_code=503, detail="Chronicle Oracle training status is unavailable")
    return result

def _get_rich_or_fallback_dashboard(name: str, broker: str = "all") -> Dict[str, Any]:
    name_low = name.strip().lower()
    try:
        from Nexus.api.coordination_bridge import build_rich_agent_dashboard_data
        rich = build_rich_agent_dashboard_data(
            name_low, broker=broker, genesis_agent=AGENTS.get("genesis")
        )
        if name_low in AGENTS:
            agent = AGENTS[name_low]
            display_name = getattr(agent, "display_name", getattr(agent, "name", name_low.title()))
            try:
                raw_st = agent.get_status() if hasattr(agent, "get_status") else {}
                if isinstance(raw_st, dict):
                    rich["raw_status"] = raw_st
            except Exception:
                pass
            if name_low == "coding_agent":
                rich["name"] = display_name
                rich["display_name"] = display_name
        return rich
    except Exception as exc:
        logger.warning("Rich dashboard data fallback for %s: %s", name_low, exc)
        if name_low == "oracle":
            return {
                "id": "oracle",
                "name": "Oracle",
                "status": "unavailable",
                "running": False,
                "overview": "Oracle account data is unavailable. The dashboard will not substitute simulated balances or trades.",
                "portfolio_value": "Unavailable",
                "pnl_today": "Unavailable",
                "win_rate": "Unavailable",
                "open_trades": "Unavailable",
                "signals_today": "Unavailable",
                "max_drawdown": "Unavailable",
                "metrics": {
                    "portfolio_value": "Unavailable",
                    "pnl_today": "Unavailable",
                    "win_rate": "Unavailable",
                    "open_trades": "Unavailable",
                    "signals_today": "Unavailable",
                    "max_drawdown": "Unavailable",
                },
                "open_and_recent_trades": [],
                "win_rate_breakdown": [],
                "brokers": {},
            }
        if name_low in AGENTS:
            agent = AGENTS[name_low]
            display_name = getattr(agent, "display_name", getattr(agent, "name", name_low.title()))
            return {
                "id": name_low,
                "name": display_name,
                "display_name": display_name,
                "repository": getattr(agent, "repository", name_low.title()),
                "domain": getattr(agent, "domain", ""),
                "description": getattr(agent, "description", ""),
                "status": "unavailable",
                "running": None,
                "overview": "The authoritative dashboard data source failed. Runtime status and metrics are unavailable; no estimates are substituted.",
                "metrics": {},
                "primary": [],
                "secondary": [],
                "primary_feed": [],
                "secondary_feed": [],
                "data_status": "unavailable",
            }
        return {"id": name_low, "name": name_low.title(), "status": "unavailable", "running": None,
                "overview": "The authoritative dashboard data source failed.", "metrics": {},
                "primary": [], "secondary": [], "primary_feed": [], "secondary_feed": [],
                "data_status": "unavailable"}

@app.get("/api/status")
async def api_status():
    return await health()

@app.get("/logs")
async def get_logs(limit: int = 10):
    return LOGS[-limit:]

async def _agent_status_response(name: str) -> Dict[str, Any]:
    name_low = name.strip().lower()
    dashboard = await run_in_threadpool(_get_rich_or_fallback_dashboard, name_low)
    return {"agent": name_low, "task": "agent.status", "status": dashboard.get("status", "unavailable"), "response": dashboard.get("overview", ""), "confidence": None, "evidence": [], "data": dashboard}

@app.post("/agents/{name}/query")
async def query_agent(name: str, request: Request):
    name_low = name.strip().lower()
    if name_low not in AGENTS and name_low not in ALL_UNIVERSE_AGENTS:
        raise HTTPException(status_code=404, detail="Agent not found")
    data = await request.json()
    prompt = data.get("prompt") or data.get("message") or ""
    if prompt.strip().lower() in {"status", "health", "what is your status", "show status"}:
        return await _agent_status_response(name_low)
    add_log(name_low, "query", f"Processing: {prompt}")
    if name_low not in AGENTS:
        res = await run_in_threadpool(_build_fastapi_human_agent_reply, name_low, prompt, "auto")
        return res
    agent = AGENTS[name_low]
    try:
        task = _chat_task_for(name_low, prompt)
        ctx = {"query": prompt, "prompt": prompt, "_sender": "api", "topics": [prompt] if prompt else []}
        symbol = _extract_symbol_from_text(prompt)
        if symbol:
            ctx["symbol"] = symbol
        response = await run_in_threadpool(_call_agent, agent, task, ctx, f"Awaiting instructions. {name_low} is listening.")
        add_log(name_low, "response", "Query completed successfully")
        return _normalize_agent_response(name_low, task, response)
    except Exception as exc:
        add_log(name_low, "error", str(exc))
        raise HTTPException(status_code=500, detail=str(exc))

@app.post("/oracle/forge/experiment")
async def oracle_forge_experiment(request: Request):
    """Run a governed, read-only Oracle/Forge challenger or single-component ablation."""
    data = await request.json()
    symbol = str(data.get("symbol", "")).strip().upper()
    if not re.fullmatch(r"[A-Z0-9._-]{1,24}", symbol):
        raise HTTPException(status_code=422, detail="A supported Oracle symbol is required")
    targets = data.get("ablation_targets", [])
    if not isinstance(targets, list) or len(targets) > 1 or any(not isinstance(item, str) for item in targets):
        raise HTTPException(status_code=422, detail="Ablation requests accept at most one registered component")
    agent = AGENTS.get("oracle")
    if agent is None:
        raise HTTPException(status_code=503, detail="Oracle is not available")
    context = {
        "symbol": symbol,
        "reason": str(data.get("reason", "scheduled Forge research review")),
        "ablation_targets": targets,
        "research_data_owner": "forge",
        "_sender": "forge_action",
    }
    if isinstance(data.get("execution_costs"), dict):
        context["execution_costs"] = data["execution_costs"]
    try:
        result = await run_in_threadpool(
            _call_agent, agent, "strategy.improvement.request", context,
            "Oracle Forge research request accepted.",
        )
        return _normalize_agent_response("oracle", "strategy.improvement.request", result)
    except Exception as exc:
        add_log("oracle", "error", str(exc))
        raise HTTPException(status_code=500, detail=f"Oracle Forge research request failed: {type(exc).__name__}")

@app.post("/oracle/forge/catalog")
async def oracle_forge_strategy_catalog(request: Request):
    """Snapshot Oracle's saved strategy catalog into Chronicle through Forge."""
    oracle = AGENTS.get("oracle")
    forge = AGENTS.get("forge")
    if oracle is None or forge is None:
        raise HTTPException(status_code=503, detail="Oracle and Forge must both be available")
    try:
        snapshot = await run_in_threadpool(
            _call_agent, oracle, "strategy.catalog.snapshot", {"_sender": "forge_action"},
            "Oracle strategy catalog snapshot unavailable.",
        )
        if not isinstance(snapshot, dict) or snapshot.get("schema") != "oracle.strategy_catalog.snapshot.v1":
            return _normalize_agent_response("oracle", "strategy.catalog.snapshot", {
                "status": "blocked", "message": "Oracle did not return a valid strategy catalog snapshot",
            })
        result = await run_in_threadpool(
            _call_agent, forge, "oracle.strategy.catalog.sync", {"catalog": snapshot, "_sender": "oracle"},
            "Forge could not save the strategy catalog to Chronicle.",
        )
        if isinstance(result, dict) and result.get("status") == "complete":
            # The workflow stores this Chronicle-owned immutable artifact on
            # its durable branch because hosted Action runners are ephemeral.
            result["catalog_snapshot"] = snapshot
        return _normalize_agent_response("forge", "oracle.strategy.catalog.sync", result)
    except Exception as exc:
        add_log("forge", "error", str(exc))
        raise HTTPException(status_code=500, detail=f"Oracle strategy catalog sync failed: {type(exc).__name__}")

@app.post("/oracle/forge/import-v1-demo-outcome")
async def oracle_forge_import_v1_demo_outcome(request: Request):
    """Local-only one-way import of a verified V1 demo close into V2 Forge."""
    if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
        raise HTTPException(status_code=403, detail="V1 demo outcome import is restricted to the local machine")
    data = await request.json()
    outcome = data.get("outcome") if isinstance(data, dict) else None
    if (not isinstance(outcome, dict)
            or outcome.get("schema") != "oracle.strategy.demo_outcome.v1"
            or outcome.get("feedback_source") != "oracle_v1_demo_import"
            or outcome.get("execution_environment") != "demo"):
        raise HTTPException(status_code=422, detail="A normalized V1 demo outcome is required")
    forge = AGENTS.get("forge")
    if forge is None:
        raise HTTPException(status_code=503, detail="Forge is not available")
    try:
        result = await run_in_threadpool(
            _call_agent, forge, "oracle.strategy.demo_outcome",
            {"outcome": outcome, "_sender": "local_v1_import"},
            "Forge could not record the imported V1 demo outcome.",
        )
        return _normalize_agent_response("forge", "oracle.strategy.demo_outcome", result)
    except Exception as exc:
        add_log("forge", "error", str(exc))
        raise HTTPException(status_code=500, detail=f"V1 demo outcome import failed: {type(exc).__name__}")

@app.post("/oracle/forge/drift")
async def oracle_forge_drift(request: Request):
    """Assess Oracle market-data distribution drift without generating trades."""
    data = await request.json()
    symbol = str(data.get("symbol", "")).strip().upper()
    if not re.fullmatch(r"[A-Z0-9._-]{1,24}", symbol):
        raise HTTPException(status_code=422, detail="A supported Oracle symbol is required")
    agent = AGENTS.get("oracle")
    if agent is None:
        raise HTTPException(status_code=503, detail="Oracle is not available")
    try:
        result = await run_in_threadpool(
            _call_agent, agent, "market.data.drift.assess",
            {"symbol": symbol, "_sender": "forge_action"},
            "Oracle market data drift assessment accepted.",
        )
        return _normalize_agent_response("oracle", "market.data.drift.assess", result)
    except Exception as exc:
        add_log("oracle", "error", str(exc))
        raise HTTPException(status_code=500, detail=f"Oracle market drift assessment failed: {type(exc).__name__}")

@app.post("/oracle/forge/window")
async def oracle_forge_window(request: Request):
    """Fingerprint Forge-owned cTrader history before starting an experiment."""
    data = await request.json()
    symbol = str(data.get("symbol", "")).strip().upper()
    if not re.fullmatch(r"[A-Z0-9._-]{1,24}", symbol):
        raise HTTPException(status_code=422, detail="A supported Oracle symbol is required")
    agent = AGENTS.get("forge")
    if agent is None:
        raise HTTPException(status_code=503, detail="Forge is not available")
    try:
        result = await run_in_threadpool(
            _call_agent, agent, "oracle.market.data.window.fingerprint",
            {"symbol": symbol, "_sender": "forge_action"},
            "Forge research data fingerprint accepted.",
        )
        return _normalize_agent_response("forge", "oracle.market.data.window.fingerprint", result)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Forge research fingerprint failed: {type(exc).__name__}")

@app.post("/oracle/forge/cost-observations")
async def oracle_forge_cost_observations(request: Request):
    """Read broker-reported symbol charges and live spread observations."""
    data = await request.json()
    symbols = data.get("symbols")
    if (not isinstance(symbols, list) or not symbols or len(symbols) > 100
            or any(not isinstance(item, str) or not re.fullmatch(r"[A-Z0-9._-]{1,24}", item.strip().upper())
                   for item in symbols)):
        raise HTTPException(status_code=422, detail="symbols must be a non-empty list of at most 100 valid symbol names")
    task_agent = AGENTS.get("forge")
    if task_agent is None:
        raise HTTPException(status_code=503, detail="Forge V2 is not available")
    context = {"symbols": list(dict.fromkeys(item.strip().upper() for item in symbols)), "_sender": "forge_action"}
    task_name = "oracle.cost.observations"
    try:
        result = await run_in_threadpool(
            _call_agent, task_agent, task_name, context,
            "Forge broker cost observations accepted.",
        )
        return _normalize_agent_response("forge", task_name, result)
    except Exception as exc:
        add_log("forge", "error", str(exc))
        raise HTTPException(status_code=500, detail=f"Forge cost observations failed: {type(exc).__name__}")

@app.post("/api/atlas/investigate")
async def atlas_investigate_endpoint(request: Request):
    data = await request.json()
    query = str(data.get("query") or data.get("message") or data.get("prompt") or "").strip()
    mode = str(data.get("mode") or "auto").strip()
    if not query:
        raise HTTPException(status_code=400, detail="query is required")
    from Atlas.api.frontend_chat_bridge import build_frontend_dossier
    dossier = await run_in_threadpool(build_frontend_dossier, query, mode)
    return dossier


@app.get("/api/chronicle/chat-history")
async def chronicle_chat_history(limit: int = 25):
    import json
    chat_log = ROOT / "Chronicle" / "memory" / "research" / "chat_history_log.jsonl"
    entries = []
    if chat_log.exists():
        try:
            lines = [ln.strip() for ln in chat_log.read_text(encoding="utf-8").splitlines() if ln.strip().startswith("{")]
            for ln in lines[-min(100, max(1, limit)):]:
                try:
                    entries.append(json.loads(ln))
                except Exception:
                    pass
        except Exception:
            pass
    entries.reverse()
    return {"status": "ok", "total_logged": len(entries), "interactions": entries}


@app.get("/api/llm/status")
async def llm_status_endpoint():
    from Nexus.intelligence.llm_translator import get_llm_layer_status
    status = await run_in_threadpool(get_llm_layer_status)
    return {"status": "ok", **status}


@app.post("/api/llm/understand")
async def llm_understand_endpoint(request: Request):
    data = await request.json()
    message = str(data.get("message") or data.get("query") or "How much did we make today?").strip()
    from Nexus.intelligence.llm_translator import semantic_intent_classify, get_llm_layer_status
    from Nexus.api.coordination_bridge import coordinate_query
    intent = await run_in_threadpool(semantic_intent_classify, message)
    trace = await run_in_threadpool(coordinate_query, message, "operator", "nexus")
    return {
        "status": "ok",
        "query": message,
        "llm_intent": intent,
        "routed_primary_agent": trace.get("primary_agent", "oracle"),
        "reply": trace.get("human_synthesis") or trace.get("final_synthesis") or "",
        "llm_layer": await run_in_threadpool(get_llm_layer_status),
    }


def _build_fastapi_human_agent_reply(name: str, message: str, mode: str = "auto") -> Dict[str, Any]:
    """
    Shared institutional human-friendly chat handler for FastAPI (`api.py`) so port 8000
    provides the exact same natural, plain-English specialist & Nexus responses as port 3000.
    """
    from Nexus.api.coordination_bridge import (
        coordinate_query,
        build_cross_agent_referrals,
        _build_specialist_domain_output,
        _is_casual_nexus_message,
        _build_casual_nexus_reply,
        _load_oracle_ledger_snapshot,
        _ECOSYSTEM_OR_MARKET_RE,
    )
    from Nexus.intelligence.llm_translator import get_llm_layer_status
    from Atlas.api.frontend_chat_bridge import build_frontend_dossier

    agent_id = (name or "nexus").strip().lower()
    clean_msg = (message or "").strip()
    q_low = clean_msg.lower()

    if agent_id == "nexus":
        trace = coordinate_query(clean_msg, user_id="operator", target_agent="nexus", agents=AGENTS)
        reply_text = str(trace.get("final_synthesis") or trace.get("human_synthesis") or "").strip()
        return {
            "agent": "nexus",
            "task": "ecosystem.coordinate",
            "status": "complete",
            "reply": reply_text,
            "response": reply_text,
            "confidence": (trace.get("consensus") or {}).get("confidence", 0.92),
            "trace": trace,
            "referrals": trace.get("referrals") or [],
            "llm_layer": trace.get("llm_layer") or get_llm_layer_status(),
            "evidence": [],
            "data": trace,
        }

    if agent_id == "atlas":
        dossier = build_frontend_dossier(clean_msg, requested_mode=mode)
        reply_text = str(dossier.get("direct_human_answer") or dossier.get("readable_reply") or "").strip()
        refs = build_cross_agent_referrals(clean_msg, "atlas", ["atlas"], is_nexus_chat=False)
        return {
            "agent": "atlas",
            "task": "research.investigate",
            "status": "complete",
            "reply": reply_text,
            "response": reply_text,
            "confidence": dossier.get("confidence", 0.92),
            "dossier": dossier,
            "referrals": refs,
            "evidence": dossier.get("sources") or [],
            "data": dossier,
        }

    # Check if the user asked a general human/science/formula question to a non-Atlas specialist
    is_ecosystem_q = bool(_ECOSYSTEM_OR_MARKET_RE.search(clean_msg)) or any(
        w in q_low for w in ("memory", "memories", "learned", "saved", "stored", "lesson", "lessons", "money", "made", "safe", "safety", "strategy", "strategies", "train", "trained")
    )
    casual = _is_casual_nexus_message(clean_msg)
    if agent_id != "chronicle" and casual is None and not is_ecosystem_q:
        dossier = build_frontend_dossier(clean_msg, requested_mode=mode)
        human_ans = str(dossier.get("direct_human_answer") or dossier.get("readable_reply") or "").strip()
        if human_ans:
            refs = build_cross_agent_referrals(clean_msg, agent_id, [agent_id, "atlas"], is_nexus_chat=False)
            full_reply = f"{human_ans}\n\n---\nAnswered via our shared Chronicle memory (coordinated by Nexus with Atlas Research)."
            full_reply = re.sub(r"\*\*([^*]+)\*\*", r"\1", full_reply).replace("**", "")
            return {
                "agent": agent_id,
                "task": "research.investigate",
                "status": "complete",
                "reply": full_reply,
                "response": full_reply,
                "confidence": dossier.get("confidence", 0.92),
                "dossier": dossier,
                "referrals": refs,
                "evidence": dossier.get("sources") or [],
                "data": dossier,
            }

    agent_to_domain = {
        "oracle": "trading",
        "forge": "training",
        "sentinel": "news",
        "pulse": "social",
        "aegis": "governance",
        "chronicle": "memory",
        "genesis": "creation",
    }
    dom = agent_to_domain.get(agent_id, "research")
    _, task_name, out, _ = _build_specialist_domain_output(dom, clean_msg)
    reply_text = str(out.get("human_section") or out.get("summary") or "").strip()
    reply_text = re.sub(r"\*\*([^*]+)\*\*", r"\1", reply_text).replace("**", "")
    refs = build_cross_agent_referrals(clean_msg, agent_id, [agent_id], is_nexus_chat=False)
    return {
        "agent": agent_id,
        "task": task_name,
        "status": "complete",
        "reply": reply_text,
        "response": reply_text,
        "confidence": out.get("confidence", 0.9),
        "referrals": refs,
        "evidence": out.get("sources") or [],
        "data": out,
    }


@app.post("/agents/{name}/chat")
async def chat_agent(name: str, request: Request):
    name_low = name.strip().lower()
    if name_low not in AGENTS and name_low not in {"nexus", "oracle", "atlas", "sentinel", "pulse", "forge", "aegis", "chronicle", "genesis"}:
        raise HTTPException(status_code=404, detail=f"Agent '{name}' not found")
    data = await request.json()
    message = data.get("message") or data.get("prompt", "")
    mode = data.get("mode") or "auto"
    add_log(name_low, "chat", f"Chat: {message[:80]}")
    try:
        res = await run_in_threadpool(_build_fastapi_human_agent_reply, name_low, message, mode)
        add_log(name_low, "chat", "Chat response sent")
        return res
    except Exception as exc:
        add_log(name_low, "error", str(exc))
        return {"agent": name_low, "task": AGENT_CHAT_TASKS.get(name_low, "user.query"), "status": "error", "response": f"{name_low} encountered an error: {str(exc)[:200]}", "reply": f"{name_low} encountered an error: {str(exc)[:200]}", "confidence": None, "evidence": [], "data": {"status": "error", "message": str(exc)}}


@app.get("/agents/{name}/status")
async def agent_status(name: str):
    name_low = name.strip().lower()
    if name_low not in AGENTS and name_low not in ALL_UNIVERSE_AGENTS:
        raise HTTPException(status_code=404, detail=f"Agent '{name}' not found")
    try:
        return await run_in_threadpool(_get_rich_or_fallback_dashboard, name_low)
    except Exception as exc:
        return {"name": name_low, "status": "error", "error": str(exc)}


@app.post("/ecosystem/chat")
async def ecosystem_chat(request: Request):
    data = await request.json()
    message = data.get("message") or data.get("prompt", "")
    mode = data.get("mode") or "auto"
    add_log("ecosystem", "chat", f"Chat: {message[:80]}")
    target_name, routed_message = _addressed_agent(message)
    valid_target = target_name and (target_name in AGENTS or target_name in ALL_UNIVERSE_AGENTS)
    chosen = target_name if valid_target else "nexus"
    q_msg = routed_message if valid_target else message
    try:
        res = await run_in_threadpool(_build_fastapi_human_agent_reply, chosen, q_msg, mode)
        res["via"] = "ecosystem.direct_agent" if chosen != "nexus" else "ecosystem.nexus_dag"
        return res
    except Exception as exc:
        add_log("ecosystem", "error", str(exc))
        return {
            "agent": "ecosystem",
            "task": "ecosystem.route",
            "status": "error",
            "response": f"The ecosystem encountered an error: {str(exc)[:200]}",
            "reply": f"The ecosystem encountered an error: {str(exc)[:200]}",
            "confidence": None,
            "evidence": [],
            "data": {"status": "error", "message": str(exc)},
        }


# ── Nexus live workspace routes (shared by the local Python and Express APIs) ──
@app.get("/api/nexus/status")
async def api_nexus_status():
    from Nexus.api.coordination_bridge import get_live_nexus_status
    try:
        return await run_in_threadpool(get_live_nexus_status)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Nexus status is unavailable: {type(exc).__name__}") from exc


@app.get("/api/nexus/memory-matrix")
async def api_nexus_memory_matrix(limit: int = 12):
    if not 1 <= limit <= 50:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 50")
    from Nexus.api.coordination_bridge import get_collective_memory_matrix
    try:
        return {"status": "ok", **await run_in_threadpool(get_collective_memory_matrix, limit)}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Chronicle memory matrix is unavailable: {type(exc).__name__}") from exc


@app.post("/api/nexus/coordinate")
async def api_nexus_coordinate(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="request body must be a JSON object")
    query = str(body.get("query") or body.get("message") or "").strip()
    if not query or len(query) > 8000:
        raise HTTPException(status_code=400, detail="query must contain 1 to 8000 characters")
    user_id = str(body.get("user_id") or "operator")[:128]
    target_agent = str(body.get("target_agent") or "nexus").strip().lower()
    from Nexus.api.coordination_bridge import coordinate_query
    try:
        trace = await run_in_threadpool(coordinate_query, query, user_id, target_agent)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Nexus coordination is unavailable: {type(exc).__name__}") from exc
    reply = str(trace.get("human_synthesis") or trace.get("final_synthesis") or "").strip() if isinstance(trace, dict) else ""
    if not reply:
        raise HTTPException(status_code=503, detail="Nexus returned no evidence-backed synthesis")
    return {"status": "complete", "agent": "nexus", "reply": reply, "response": reply,
            "trace": trace, "referrals": trace.get("referrals") or [],
            "timestamp": datetime.now(timezone.utc).isoformat()}


# ── Oracle Interactive Chart, cTrader/MT5 Cycle & Open/Close Demo Trade Routes ──
@app.get("/api/oracle/dashboard")
async def api_oracle_dashboard(broker: str = "all"):
    if broker.strip().lower() not in {"all", "mt5", "ctrader"}:
        raise HTTPException(status_code=400, detail="broker must be all, mt5, or ctrader")
    from Nexus.api.interactive_actions import get_oracle_dashboard_data
    return await run_in_threadpool(get_oracle_dashboard_data, broker)


@app.get("/api/oracle/chart")
async def api_oracle_chart(symbol: str = "EURUSD", timeframe: str = "M15", broker: str = "all"):
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,32}", symbol.strip()):
        raise HTTPException(status_code=400, detail="symbol contains unsupported characters")
    if timeframe.strip().upper() not in {"W1", "D1", "H4", "H1", "M45", "M30", "M15", "M5"}:
        raise HTTPException(status_code=400, detail="unsupported chart timeframe")
    if broker.strip().lower() not in {"all", "mt5", "ctrader"}:
        raise HTTPException(status_code=400, detail="broker must be all, mt5, or ctrader")
    from Nexus.api.interactive_actions import get_oracle_chart_data
    return await run_in_threadpool(get_oracle_chart_data, symbol, timeframe, broker)


@app.get("/api/oracle/telegram/signals")
async def api_oracle_telegram_signals(limit: int = 100):
    from Nexus.api.interactive_actions import get_telegram_signal_feed
    return await run_in_threadpool(get_telegram_signal_feed, limit)


@app.post("/api/oracle/execute-action")
async def api_oracle_execute_action(request: Request):
    from Nexus.api.interactive_actions import execute_oracle_action
    body = await request.json()
    result = await run_in_threadpool(execute_oracle_action, body if isinstance(body, dict) else {})
    if result.get("status") == "unavailable":
        raise HTTPException(status_code=503, detail=result.get("message", "Manual Oracle action is unavailable"))
    return result


# ── Sentinel & Pulse Live Feed Refresh & Full Photo Reader Route ──
@app.post("/api/feeds/refresh")
async def api_feeds_refresh(request: Request):
    from Nexus.api.interactive_actions import execute_feed_refresh
    try:
        body = await request.json()
    except Exception:
        body = {}
    agent_id = str((body or {}).get("agent") or "all")
    result = await run_in_threadpool(execute_feed_refresh, agent_id, AGENTS)
    status_code = 409 if result.get("status") == "busy" else 503 if result.get("status") == "unavailable" else 200
    return JSONResponse(content=result, status_code=status_code)


# ── Chronicle, Aegis & Genesis Interactive Action Route ──
@app.post("/api/specialist/action")
async def api_specialist_action(request: Request):
    from Nexus.api.interactive_actions import execute_specialist_action
    body = await request.json()
    return await run_in_threadpool(execute_specialist_action, body if isinstance(body, dict) else {})


# ── Forge V2 Full Interactive Training, Shadow Test & Promotion Routes ──
@app.get("/api/forge/pilot/status")
async def forge_v2_pilot_status():
    from Nexus.api.interactive_actions import execute_forge_action
    return await run_in_threadpool(execute_forge_action, "status", {})


@app.post("/api/forge/v2/discover")
async def forge_v2_discover(request: Request):
    from Nexus.api.interactive_actions import execute_forge_action
    try:
        body = await request.json()
    except Exception:
        body = {}
    return await run_in_threadpool(execute_forge_action, "discover_v2", body if isinstance(body, dict) else {})


@app.get("/api/forge/v2/shadow/status")
async def forge_v2_shadow_status(symbol: str = "GBPUSD"):
    from Forge.core.shadow_runner import ForgeShadowRunner
    runner = ForgeShadowRunner(ROOT, paper_only=True)
    upper_sym = (symbol or "GBPUSD").strip().upper()
    ledger = runner._read_json(runner.shadow_ledger_path, {"symbols": {}})
    report = (ledger.get("symbols") or {}).get(upper_sym)
    return {
        "status": "ok" if report else "not_run",
        "symbol": upper_sym,
        "shadow_runner_report": report,
    }


@app.post("/api/forge/v2/shadow/run")
async def forge_v2_shadow_run(request: Request):
    from Nexus.api.interactive_actions import execute_forge_action
    try:
        body = await request.json()
    except Exception:
        body = {}
    return await run_in_threadpool(execute_forge_action, "shadow_run", body if isinstance(body, dict) else {})


@app.post("/api/forge/v2/retrain")
async def forge_v2_retrain(request: Request):
    from Nexus.api.interactive_actions import execute_forge_action
    try:
        body = await request.json()
    except Exception:
        body = {}
    return await run_in_threadpool(execute_forge_action, "surgical_retrain", body if isinstance(body, dict) else {})


@app.post("/api/forge/candidate/transition")
async def forge_candidate_transition(request: Request):
    from Nexus.api.interactive_actions import execute_forge_action
    body = await request.json()
    return await run_in_threadpool(execute_forge_action, "transition_candidate", body if isinstance(body, dict) else {})


@app.post("/api/forge/candidate/rollback")
async def forge_candidate_rollback(request: Request):
    from Nexus.api.interactive_actions import execute_forge_action
    body = await request.json()
    return await run_in_threadpool(execute_forge_action, "rollback_candidate", body if isinstance(body, dict) else {})


@app.post("/api/forge/cost-profile")
async def forge_register_cost_profile(request: Request):
    from Nexus.api.interactive_actions import execute_forge_action
    body = await request.json()
    return await run_in_threadpool(execute_forge_action, "register_cost_profile", body if isinstance(body, dict) else {})


@app.post("/api/forge/pilot/run")
async def forge_pilot_run(request: Request):
    from Nexus.api.interactive_actions import execute_forge_action
    try:
        body = await request.json()
    except Exception:
        body = {}
    return await run_in_threadpool(execute_forge_action, "pilot_run", body if isinstance(body, dict) else {})


@app.post("/api/forge/v1-catalog/sync")
async def forge_v1_catalog_sync():
    from Nexus.api.interactive_actions import execute_forge_action
    return await run_in_threadpool(execute_forge_action, "sync_catalog", {})


@app.post("/api/forge/outbox/flush")
async def forge_outbox_flush():
    from Nexus.api.interactive_actions import execute_forge_action
    return await run_in_threadpool(execute_forge_action, "flush_outbox", {})


@app.get("/api/forge/candidate/{candidate_id}")
async def forge_get_candidate(candidate_id: str):
    from Nexus.api.interactive_actions import execute_forge_action
    return await run_in_threadpool(execute_forge_action, "get_candidate", {"candidate_id": candidate_id})


if FRONTEND_ROOT.exists():
    app.mount("/frontend", StaticFiles(directory=str(FRONTEND_ROOT), html=True), name="static-frontend")
else:
    logger.warning("Frontend directory not found at %s", FRONTEND_ROOT)

if __name__ == "__main__":
    import uvicorn
    bridge_only = os.getenv("ORACLE_FORGE_BRIDGE_ONLY", "false").strip().lower() in {"1", "true", "yes"}
    uvicorn.run(app, host="127.0.0.1" if bridge_only else "0.0.0.0", port=8000, ws="wsproto")


"""
Oracle.agents.oracle_agent
=========================
Oracle (formerly MarketOracle): a SELF-EVOLVING financial intelligence desk,
on the constitutional BaseAgent. (Book I Article X, XIII; Book VI capital
sovereignty.)

Beyond institutional. Oracle no longer chooses from a fixed menu of hand-written
strategies. It:
 * EVOLVES its own strategies as genetic genomes (composable indicator rules),
   validated by walk-forward backtest + OUT-OF-SAMPLE certification (overfitting
   guard). Champions persist and are used for live signals.
 * FUSES technical + news (Sentinel) + social (Pulse) + memory (Chronicle) with
   weights that LEARN per-symbol from realized trade outcomes (adaptive_fusion).
 * RISK-GATES every trade (sizing, stops, drawdown kill-switch); paper by default.
 * PRESERVES evolved strategies + outcomes to Chronicle (auditable DNA).

Nothing bypasses the risk gate. Evolved strategies are human-readable rule sets,
not black boxes, so every decision remains explainable and constitutional.

FIX O-3 (2026-07-17): Wire SignalFusion as the stream builder.
  Root cause: signal_fusion.py was never imported. oracle_agent.py reimplemented
  _news(), _social(), _memory() inline as inferior copies of SignalFusion's
  methods (missing reasons, cross_source, articles fields). AdaptiveFusion.fuse()
  received impoverished stream dicts, reducing fusion quality.
  Fix: SignalFusion builds the streams (rich output with reasons/cross_source);
  AdaptiveFusion.fuse() consumes them with learned per-symbol weights.
  The two classes are COMPLEMENTARY, not duplicates:
    SignalFusion  = stream builder  (calls sentinel/pulse/chronicle, returns rich dicts)
    AdaptiveFusion = weight learner (fuses streams with learned weights, updates on outcomes)
"""
from __future__ import annotations

import logging
import json
import math
import os
import queue
import sys
import time
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_REPO_ROOT = Path(__file__).resolve().parents[1]
_CTRADER_RESEARCH_ALIASES_FILE = _REPO_ROOT / "config" / "ctrader_research_symbol_aliases.json"


def _env_flag(name: str, default: bool = True) -> bool:
    raw = os.getenv(name)
    return default if raw is None else raw.strip().lower() in {"1", "true", "yes", "y", "on"}


_RESEARCH_TIMEFRAMES = {
    "W1": 7 * 24 * 60 * 60 * 1000,
    "D1": 24 * 60 * 60 * 1000,
    "H4": 4 * 60 * 60 * 1000,
    "H1": 60 * 60 * 1000,
    "M45": 45 * 60 * 1000,
    "M30": 30 * 60 * 1000,
    "M15": 15 * 60 * 1000,
}
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _ctrader_research_aliases() -> Dict[str, str]:
    """Read explicit canonical-to-broker mappings for research only."""
    try:
        document = json.loads(_CTRADER_RESEARCH_ALIASES_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        log.warning("cTrader research symbol alias file is unavailable or invalid")
        return {}
    if not isinstance(document, dict) or document.get("schema") != "oracle.ctrader_research_symbol_aliases.v1":
        return {}
    aliases = document.get("aliases")
    if not isinstance(aliases, dict):
        return {}
    return {
        str(canonical).strip().upper(): str(broker).strip().upper()
        for canonical, broker in aliases.items()
        if str(canonical).strip() and str(broker).strip()
    }
_ECO_ROOT = Path(__file__).resolve().parents[2]
if str(_ECO_ROOT) not in sys.path:
    sys.path.insert(0, str(_ECO_ROOT))

# FIX: dual-import fallbacks — works whether Oracle/ is on sys.path (standalone)
# or Oracle is loaded as a sub-package via api.py ecosystem.
try:
    from core.market_data import MarketData, Series, Bar  # type: ignore
except ImportError:
    from Oracle.core.market_data import MarketData, Series, Bar  # type: ignore
try:
    from core.risk import RiskManager  # type: ignore
except ImportError:
    from Oracle.core.risk import RiskManager  # type: ignore
try:
    from core.backtester import Backtester  # type: ignore
except ImportError:
    from Oracle.core.backtester import Backtester  # type: ignore
try:
    from intelligence.technicals import analyze  # type: ignore
except ImportError:
    from Oracle.intelligence.technicals import analyze  # type: ignore
try:
    from intelligence.evolution import EvolutionLab  # type: ignore
except ImportError:
    from Oracle.intelligence.evolution import EvolutionLab  # type: ignore
try:
    from intelligence.strategy_genome import StrategyGenome  # type: ignore
except ImportError:
    from Oracle.intelligence.strategy_genome import StrategyGenome  # type: ignore
try:
    from intelligence.adaptive_fusion import AdaptiveFusion  # type: ignore
except ImportError:
    from Oracle.intelligence.adaptive_fusion import AdaptiveFusion  # type: ignore
try:
    from intelligence.scientific_lab import ScientificResearchLab  # type: ignore
except ImportError:
    from Oracle.intelligence.scientific_lab import ScientificResearchLab  # type: ignore
try:
    from intelligence.scientific_lab import StrategyPromotionAuthorization  # type: ignore
except ImportError:
    from Oracle.intelligence.scientific_lab import StrategyPromotionAuthorization  # type: ignore
# FIX O-3: import SignalFusion — the stream builder (was never imported before)
try:
    from intelligence.signal_fusion import SignalFusion  # type: ignore
except ImportError:
    from Oracle.intelligence.signal_fusion import SignalFusion  # type: ignore

# News Intelligence (Phase 1 roadmap item 2)
try:
    from intelligence.news_impact import NewsImpactClassifier  # type: ignore
except ImportError:
    from Oracle.intelligence.news_impact import NewsImpactClassifier  # type: ignore

# Social Risk — Pulse manipulation detection (pump/dump-style coordinated activity)
try:
    from intelligence.social_risk import SocialRiskClassifier  # type: ignore
except ImportError:
    from Oracle.intelligence.social_risk import SocialRiskClassifier  # type: ignore

# Champion Confidence (roadmap Phase 1 item 4) — reads the same live
# confidence store the Continuous Trade Manager's learning loop writes to.
try:
    from intelligence.trade_learning import ChampionConfidenceTracker  # type: ignore
except ImportError:
    from Oracle.intelligence.trade_learning import ChampionConfidenceTracker  # type: ignore

# Trade Journal (roadmap Phase 3 groundwork: Trade Explainability) —
# entry/hold/rejection reasons + outcomes, wired to Chronicle.
try:
    from intelligence.trade_journal import TradeJournal  # type: ignore
except ImportError:
    from Oracle.intelligence.trade_journal import TradeJournal  # type: ignore

# Oracle V2: Wall Street CIO Engine (Scout + Portfolio + Risk Sub-Agents)
# and Comprehensive Decision & Counterfactual Ledger (Zero Hardcoded Variables)
try:
    from core.v2_cio_engine import OracleCIOEngine  # type: ignore
except ImportError:
    from Oracle.core.v2_cio_engine import OracleCIOEngine  # type: ignore
try:
    from intelligence.decision_ledger import OracleDecisionLedger  # type: ignore
except ImportError:
    from Oracle.intelligence.decision_ledger import OracleDecisionLedger  # type: ignore

try:
    from shared.agent import BaseAgent
    _HAS_SHARED = True
except Exception:
    _HAS_SHARED = False
    class BaseAgent:
        reasoning = None
        def __init__(self, **kw): self._started = False; self._handled = 0; self._failed = 0; self.llm = None
        def act(self, task, context=None): return self.execute(task, context or {})
        def get_status(self): return {"name": getattr(self, "name", "oracle")}
        def solve(self, *a, **k): return {"status": "error", "message": "no reasoning"}
        has_brain = False
        def on_start(self): ...
        def start(self): self._started = True; self.on_start()
        def stop(self): self._started = False

log = logging.getLogger("oracle")


def _strategy_promotion_verifier():
    """Load Oracle's independently scoped Aegis trust configuration."""
    raw_keys = os.environ.get("ORACLE_AEGIS_TRUSTED_ISSUERS_JSON")
    if not raw_keys:
        return None
    try:
        keys = json.loads(raw_keys)
        if not isinstance(keys, dict) or not keys:
            raise ValueError("ORACLE_AEGIS_TRUSTED_ISSUERS_JSON must be a non-empty object")
        from Forge.core.authorization import Ed25519AuthorizationVerifier
        return Ed25519AuthorizationVerifier(
            trusted_issuers=keys,
            audience="oracle.strategy.promotion",
            database_path=_REPO_ROOT / "security" / "authorization_nonces.sqlite3",
        )
    except Exception as exc:
        raise RuntimeError(
            f"Oracle strategy promotion authorization configuration is invalid: {type(exc).__name__}"
        ) from exc


class OracleAgent(BaseAgent):
    name = "oracle"
    repository = "Oracle"
    domain = "prediction"
    description = (
        "Wall Street CIO & Institutional Portfolio/Risk/Opportunity Manager "
        "(Scout Sub-Agent + Portfolio Sub-Agent + Risk Sub-Agent)."
    )
    capabilities = ["market.analyze", "trade.signal", "trade.propose", "trade.execute",
                    "cio.scout_cycle", "cio.status", "cio.counterfactual_replay",
                    "cio.atlas_forge_review", "decision.ledger.summary",
                    "strategy.evolve", "strategy.champion", "strategy.backtest",
                    "strategy.research", "research.cycle", "strategy.improvement.request",
                    "strategy.catalog.snapshot",
                    "broker.cost.observations", "market.data.drift.assess",
                    "market.data.window.fingerprint",
                    "hypothesis.generate",
                    "strategy.promotion.authorization_request", "strategy.promotion.authorize",
                    "fusion.learn", "risk.assess", "portfolio.status"]
    channels = ["ecosystem.trading", "ecosystem.prediction", "ecosystem.broadcast"]
    memory_namespace = "oracle_memory"
    security_level = "critical"
    mission = {
        "purpose": (
            "Decide WHY, WHEN, and HOW MUCH to trade by scouting cross-symbol setups, "
            "managing institutional portfolio allocation and empirical risk correlation, "
            "learning continuously from every win, loss, and unentered trade, and "
            "directing Atlas and Forge on strategy deficiencies."
        )
    }

    def __init__(self, chronicle_client=None, sentinel_client=None, pulse_client=None,
                 atlas_client=None, forge_client=None, equity: float = 10000.0,
                 strategy_promotion_verifier=None, **kw):
        self._strategy_promotion_verifier = (
            strategy_promotion_verifier or _strategy_promotion_verifier()
        )
        self._initial_equity = equity
        # Scout can be switched off for broker-bound decisions without
        # disabling Oracle's configured confidence floor or other risk gates.
        self.scout_enabled = _env_flag("ORACLE_SCOUT_ENABLED", True)
        super().__init__(chronicle_client=chronicle_client, atlas_client=atlas_client,
                         storage_dir=str(_REPO_ROOT / "memory"), **kw)
        self.data = MarketData()
        # The broker runner injects its authenticated MT5 session here. Live
        # execution signals must use that same terminal's candles and quote,
        # rather than depending on unrelated public Yahoo/Stooq feeds.
        self._mt5_execution_broker = None
        self._mt5_signal_cache: Dict[str, Dict[str, Any]] = {}
        self._mt5_quote_clock_offset_sec: Optional[int] = None
        self._mt5_quote_clock_observations: Dict[str, int] = {}
        self._mt5_quote_clock_lock = threading.Lock()
        self._forge_ctrader_broker = None
        self._forge_ctrader_history_lock = threading.Lock()
        self._ctrader_signal_cache: Dict[str, Dict[str, Any]] = {}
        self._research_bundle_cache: Dict[str, Any] = {}
        self.risk = RiskManager(equity=equity)
        # Lazy-loaded legacy V1 strategy-training/lab engines:
        # In Oracle V2, strategy training belongs to Forge. These objects are
        # instantiated only on demand so Oracle's RAM footprint stays minimal.
        self._backtester: Optional[Backtester] = None
        self._evolution: Optional[EvolutionLab] = None
        self._lab: Optional[ScientificResearchLab] = None
        self.fusion = AdaptiveFusion(storage_dir=str(_REPO_ROOT / "memory"), chronicle_client=chronicle_client)
        self.sentinel = sentinel_client
        self.pulse = pulse_client
        self.chronicle = chronicle_client
        self.atlas = atlas_client
        self.forge = forge_client
        self.trade_journal = TradeJournal(chronicle_client=chronicle_client)
        self.decision_ledger = OracleDecisionLedger(
            storage_dir=str(_REPO_ROOT / "memory"),
            chronicle_client=chronicle_client,
        )
        # FIX O-3: instantiate SignalFusion with the same sub-agent clients.
        self._signal_fusion = SignalFusion(
            sentinel=sentinel_client,
            pulse=pulse_client,
            chronicle=chronicle_client,
        )
        self._champion_confidence = ChampionConfidenceTracker(chronicle_client=chronicle_client)
        self._chronicle_signal_queue: queue.Queue = queue.Queue(maxsize=256)
        self._chronicle_signal_worker_started = False
        self._chronicle_signal_worker_lock = threading.Lock()
        # Oracle V2 CIO Engine (Boss + Scout, Portfolio, and Risk Sub-Agents)
        self.cio = OracleCIOEngine(
            oracle_agent=self,
            storage_dir=str(_REPO_ROOT / "memory"),
            chronicle_client=chronicle_client,
            decision_ledger=self.decision_ledger,
        )
    @property
    def backtester(self) -> Backtester:
        if getattr(self, "_backtester", None) is None:
            self._backtester = Backtester(
                risk_per_trade=getattr(getattr(self, "risk", None), "risk_per_trade", 0.01),
                starting_equity=getattr(self, "_initial_equity", 10000.0),
            )
        return self._backtester

    @backtester.setter
    def backtester(self, value: Backtester) -> None:
        self._backtester = value

    @property
    def evolution(self) -> EvolutionLab:
        if getattr(self, "_evolution", None) is None:
            self._evolution = EvolutionLab(
                chronicle=getattr(self, "chronicle", None),
                atlas=getattr(self, "atlas", None),
                storage_dir=str(_REPO_ROOT / "memory"),
            )
        return self._evolution

    @evolution.setter
    def evolution(self, value: EvolutionLab) -> None:
        self._evolution = value

    @property
    def lab(self) -> ScientificResearchLab:
        if getattr(self, "_lab", None) is None:
            self._lab = ScientificResearchLab(
                chronicle=getattr(self, "chronicle", None),
                atlas=getattr(self, "atlas", None),
                storage_dir=str(_REPO_ROOT / "memory"),
                promotion_verifier=getattr(self, "_strategy_promotion_verifier", None),
            )
        return self._lab

    @lab.setter
    def lab(self, value: ScientificResearchLab) -> None:
        self._lab = value

    def on_start(self) -> None:
        log.info(
            "Oracle V2 Institutional CIO online. Paper: %s | Sentinel:%s Pulse:%s | "
            "Learned session slots=%d daily cap=%d conviction floor=%.3f",
            self.risk.paper,
            self.sentinel is not None,
            self.pulse is not None,
            self.cio.portfolio.learned_session_slot_budget(),
            self.cio.portfolio.learned_daily_trade_budget(),
            self.cio.scout.learned_conviction_floor(),
        )

    # ---- evidence streams (SignalFusion builds; AdaptiveFusion weights) ----

    def _lightweight_champion_lookup(self, symbol: str, regime: str) -> tuple[Optional[StrategyGenome], str]:
        """
        Look up active champion genome for (symbol, regime) without instantiating
        legacy V1 EvolutionLab or ScientificResearchLab in RAM unless already loaded.
        """
        sym = symbol.upper()
        key = f"{sym}::{regime}"

        # 1. Check EvolutionLab if already instantiated, else read champions.json
        champ: Optional[StrategyGenome] = None
        if getattr(self, "_evolution", None) is not None:
            champ = self._evolution.champion(sym, regime)
        else:
            champ_path = _REPO_ROOT / "memory" / "champions.json"
            if champ_path.exists():
                try:
                    raw = json.loads(champ_path.read_text(encoding="utf-8"))
                    rec = (raw.get(key) or raw.get(sym)) if isinstance(raw, dict) else None
                    genome_dict = rec.get("genome") if isinstance(rec, dict) else None
                    if isinstance(genome_dict, dict):
                        champ = StrategyGenome.from_dict(genome_dict)
                except Exception:
                    champ = None
        if champ is not None:
            return champ, "evolution_library"

        # 2. Check ScientificResearchLab if already instantiated, else read scientific_champions.json
        lab_champion: Optional[Dict[str, Any]] = None
        if getattr(self, "_lab", None) is not None:
            lab_champion = self._lab.champion_info(sym, regime)
        else:
            sci_path = _REPO_ROOT / "memory" / "scientific_champions.json"
            if sci_path.exists():
                try:
                    raw = json.loads(sci_path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        lab_champion = raw.get(key) or raw.get(sym)
                except Exception:
                    lab_champion = None
        if isinstance(lab_champion, dict) and isinstance(lab_champion.get("genome"), dict):
            try:
                return StrategyGenome.from_dict(lab_champion["genome"]), "scientific_library"
            except Exception:
                pass
        return None, "evolution_library"

    def _streams(self, symbol: str, technicals: Dict[str, Any], series=None) -> Dict[str, Dict[str, Any]]:
        """Build evidence streams for fusion.

        FIX O-3: Use SignalFusion to build the stream dicts. SignalFusion
        produces richer output than the old inline _news()/_social()/_memory()
        methods — it includes 'reasons', 'cross_source', 'articles' fields that
        AdaptiveFusion can use for better confidence calibration.

        Technical stream: uses active champion genome if available, then falls
        back to SignalFusion._technical_signal().
        """
        regime = (technicals.get("regime") or {}).get("regime", "ranging")
        champ, champion_source = self._lightweight_champion_lookup(symbol, regime)

        if champ:
            if series is not None:
                vote = champ.vote(series)
                tech = {"direction": vote, "confidence": 0.75, "source": "evolved_champion",
                        "champion_source": champion_source, "regime": regime, "genome": champ.genome_id}
            else:
                tech = {"direction": 0.0, "confidence": 0.0}
        else:
            # FIX O-3: use SignalFusion._technical_signal() for richer output
            # (includes 'reasons' list explaining the technical call)
            tech = self._signal_fusion._technical_signal(technicals)

        # FIX O-3: use SignalFusion for news/social/memory streams.
        # These methods call sentinel.sentiment_for(), pulse.sentiment_for(),
        # chronicle.search() and return richer dicts than the old inline methods.
        stage_started = time.monotonic()
        news_stream = self._signal_fusion._news_signal(symbol)
        stage_elapsed = time.monotonic() - stage_started
        if stage_elapsed >= 3.0:
            log.warning("[%s] proposal evidence stage Sentinel/news took %.1fs", symbol, stage_elapsed)
        stage_started = time.monotonic()
        social_stream = self._signal_fusion._social_signal(symbol)
        stage_elapsed = time.monotonic() - stage_started
        if stage_elapsed >= 3.0:
            log.warning("[%s] proposal evidence stage Pulse/social took %.1fs", symbol, stage_elapsed)
        stage_started = time.monotonic()
        memory_stream = self._signal_fusion._memory_signal(symbol, regime)
        stage_elapsed = time.monotonic() - stage_started
        if stage_elapsed >= 3.0:
            log.warning("[%s] proposal evidence stage Chronicle/memory took %.1fs", symbol, stage_elapsed)

        return {
            "technical": tech,
            "news":      news_stream,
            "social":    social_stream,
            "memory":    memory_stream,
        }

    # ---- market view + signal ----

    def _get_ctrader_execution_series(self, symbol: str) -> Dict[str, Any]:
        """Fetch fresh cTrader intraday bars and a live quote from the trader session.

        A daily candle can be several days old over a weekend or when no new
        daily trendbar has been emitted, so it must not be used as an execution
        price. Live proposals require recent M15 bars plus a fresh broker quote
        from the already-authenticated session.
        """
        broker = self._forge_ctrader_broker
        if not getattr(getattr(broker, "status", None), "connected", False):
            return {"status": "error", "series": None,
                    "message": "cTrader execution market data is unavailable: shared broker is disconnected"}

        key = str(symbol).strip().upper()
        cached = self._ctrader_signal_cache.get(key)
        now = datetime.now(timezone.utc)
        if isinstance(cached, dict) and (now - cached["fetched_at"]).total_seconds() < 30:
            return cached["result"]

        broker_symbol = _ctrader_research_aliases().get(key, key)
        end = now
        start = end - timedelta(days=20)
        try:
            with self._forge_ctrader_history_lock:
                history = broker.historical_bars(
                    symbol=broker_symbol,
                    from_timestamp_ms=int(start.timestamp() * 1000),
                    to_timestamp_ms=int(end.timestamp() * 1000),
                    period="M15",
                    count=1500,
                    timeout=12.0,
                )
        except Exception as exc:
            return {"status": "error", "series": None,
                    "message": f"cTrader historical bars failed: {type(exc).__name__}"}

        if not isinstance(history, dict) or history.get("status") != "complete":
            detail = history.get("message", "no historical bars returned") if isinstance(history, dict) else "invalid historical-bar response"
            return {"status": "error", "series": None,
                    "message": f"cTrader execution market data unavailable for {key}: {detail}"}
        try:
            bars = [Bar(
                ts=str(item["timestamp"]), open=float(item["open"]),
                high=float(item["high"]), low=float(item["low"]),
                close=float(item["close"]), volume=float(item.get("volume", 0.0)),
            ) for item in history.get("bars", [])]
            series = Series(key, bars, "ctrader_open_api_bid")
            invalid = self.data._series_validation_error(series)
            if invalid:
                raise ValueError(invalid)
            if len(bars) < 75:
                raise ValueError(f"only {len(bars)} M15 bars returned; 75 required")
            latest = datetime.fromisoformat(bars[-1].ts.replace("Z", "+00:00"))
            if latest.tzinfo is None:
                latest = latest.replace(tzinfo=timezone.utc)
            age_minutes = (now - latest.astimezone(timezone.utc)).total_seconds() / 60.0
            if age_minutes < -5.0 or age_minutes > 60.0:
                raise ValueError(f"latest cTrader M15 bar is stale or future-dated ({age_minutes:.1f}m old)")
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            return {"status": "error", "series": None,
                    "message": f"invalid cTrader execution bars for {key}: {exc}"}

        # A fresh bar is necessary but not sufficient: use an actual cTrader
        # quote for the current market price. This method subscribes and
        # unsubscribes through the existing broker session; it never opens a
        # second authenticated connection.
        try:
            quote_result = broker.execution_cost_observation(broker_symbol, timeout=5.0)
        except Exception as exc:
            return {"status": "error", "series": None,
                    "message": f"cTrader live quote failed for {key}: {type(exc).__name__}"}
        quote = quote_result.get("quote") if isinstance(quote_result, dict) else None
        if not isinstance(quote, dict) or quote_result.get("status") != "complete":
            detail = quote_result.get("message", "no complete live quote") if isinstance(quote_result, dict) else "invalid quote response"
            return {"status": "error", "series": None,
                    "message": f"cTrader live quote unavailable for {key}: {detail}"}
        try:
            bid = float(quote["bid"])
            ask = float(quote["ask"])
            observed_at = datetime.fromisoformat(str(quote["observed_at"]).replace("Z", "+00:00"))
            if observed_at.tzinfo is None:
                observed_at = observed_at.replace(tzinfo=timezone.utc)
            quote_age = (now - observed_at.astimezone(timezone.utc)).total_seconds()
            if not math.isfinite(bid) or not math.isfinite(ask) or bid <= 0 or ask < bid:
                raise ValueError("invalid bid/ask values")
            if quote_age < -5.0 or quote_age > 30.0:
                raise ValueError(f"quote is stale or future-dated ({quote_age:.1f}s old)")
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            return {"status": "error", "series": None,
                    "message": f"invalid cTrader live quote for {key}: {exc}"}

        result = {"status": "complete", "series": series,
                  "source": "ctrader_open_api_m15+live_quote",
                  "bars": len(series.bars), "price_basis": "bid_bars_live_mid_quote",
                  "live_bid": bid, "live_ask": ask, "last": (bid + ask) / 2.0,
                  "quote_observed_at": quote["observed_at"],
                  "broker_symbol": broker_symbol}
        self._ctrader_signal_cache[key] = {"fetched_at": now, "result": result}
        return result

    def _get_mt5_execution_series(self, symbol: str) -> Dict[str, Any]:
        """Read fresh M15 candles and a live quote from the trader's MT5 session."""
        broker = getattr(self, "_mt5_execution_broker", None)
        if not getattr(getattr(broker, "status", None), "connected", False):
            return {"status": "error", "series": None,
                    "message": "MT5 execution market data is unavailable: shared broker is disconnected"}

        key = str(symbol).strip().upper()
        cached = getattr(self, "_mt5_signal_cache", {}).get(key)
        now = datetime.now(timezone.utc)
        if isinstance(cached, dict) and (now - cached["fetched_at"]).total_seconds() < 10:
            return cached["result"]

        try:
            fetch = getattr(broker, "fetch_execution_rates", None)
            if not callable(fetch):
                raise RuntimeError("MT5 broker does not expose execution-rate fetching")
            payload = fetch(key)
        except RuntimeError as exc:
            return {"status": "error", "series": None,
                    "message": f"MT5 historical bars unavailable for {key}: {exc}"}
        except Exception as exc:
            return {"status": "error", "series": None,
                    "message": f"MT5 historical bars failed for {key}: {type(exc).__name__}"}
        if not isinstance(payload, dict):
            return {"status": "error", "series": None,
                    "message": f"MT5 historical bars unavailable for {key}: terminal returned no rates"}

        try:
            raw_bars = (payload.get("raw_series") or {}).get("M15") or []
            parsed = []
            for item in raw_bars:
                stamp = item.get("ts") or item.get("timestamp")
                if not stamp and item.get("unix_sec"):
                    stamp = datetime.fromtimestamp(float(item["unix_sec"]), timezone.utc).isoformat()
                parsed_at = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
                if parsed_at.tzinfo is None:
                    parsed_at = parsed_at.replace(tzinfo=timezone.utc)
                parsed.append((parsed_at.astimezone(timezone.utc), item))
            parsed.sort(key=lambda pair: pair[0])

            # MT5 position zero is the currently forming candle. Exclude it;
            # trading price comes from the current terminal quote below.
            completed = [
                item for at, item in parsed
                if (at + timedelta(minutes=15)).timestamp() <= now.timestamp() + 1.0
            ]
            bars = []
            for item in completed:
                stamp = item.get("ts") or item.get("timestamp")
                if not stamp and item.get("unix_sec"):
                    stamp = datetime.fromtimestamp(
                        float(item["unix_sec"]), timezone.utc
                    ).isoformat()
                bars.append(Bar(
                    ts=str(stamp), open=float(item["open"]),
                    high=float(item["high"]), low=float(item["low"]),
                    close=float(item["close"]), volume=float(item.get("volume", 0.0)),
                ))
            series = Series(key, bars, f"mt5_terminal_m15:{payload.get('broker_symbol', key)}")
            invalid = self.data._series_validation_error(series)
            if invalid:
                raise ValueError(invalid)
            if len(bars) < 75:
                raise ValueError(f"only {len(bars)} completed M15 bars returned; 75 required")

            latest = datetime.fromisoformat(bars[-1].ts.replace("Z", "+00:00"))
            if latest.tzinfo is None:
                latest = latest.replace(tzinfo=timezone.utc)
            age_minutes = (now - latest.astimezone(timezone.utc)).total_seconds() / 60.0
            if age_minutes < -5.0 or age_minutes > 60.0:
                raise ValueError(f"latest MT5 M15 bar is stale or future-dated ({age_minutes:.1f}m old)")

            bid, ask = float(payload.get("live_bid") or 0), float(payload.get("live_ask") or 0)
            raw_quote_epoch = payload.get("quote_time_unix")
            if raw_quote_epoch is None:
                observed_at = datetime.fromisoformat(
                    str(payload.get("quote_observed_at") or "").replace("Z", "+00:00")
                )
                if observed_at.tzinfo is None:
                    observed_at = observed_at.replace(tzinfo=timezone.utc)
                raw_quote_epoch = observed_at.timestamp()
            raw_quote_epoch = float(raw_quote_epoch)
            if not math.isfinite(raw_quote_epoch):
                raise ValueError("MT5 quote timestamp is not finite")

            # MT5 documentation specifies UTC timestamps, but some broker
            # terminals expose tick.time_msc in server-local time. Do not
            # blindly subtract a guessed offset. Learn a stable whole/half-hour
            # offset only after two different symbols independently report the
            # same skew; until then this symbol stays blocked. Once calibrated,
            # stale quotes still fail the normal freshness check.
            offset = getattr(self, "_mt5_quote_clock_offset_sec", None)
            if offset is None:
                raw_skew = raw_quote_epoch - now.timestamp()
                candidate_offset = 0
                if abs(raw_skew) > 30.0:
                    nearest = int(round(raw_skew / 1800.0) * 1800)
                    if 1800 <= abs(nearest) <= 14 * 3600 and abs(raw_skew - nearest) <= 30.0:
                        candidate_offset = nearest
                    elif raw_skew > 0:
                        raise ValueError(
                            f"MT5 quote timestamp is {raw_skew:.1f}s ahead of UTC; "
                            "clock offset is not a supported broker-time offset"
                        )

                lock = getattr(self, "_mt5_quote_clock_lock", None)
                if lock is None:
                    lock = threading.Lock()
                    self._mt5_quote_clock_lock = lock
                with lock:
                    observations = getattr(self, "_mt5_quote_clock_observations", None)
                    if observations is None:
                        observations = {}
                        self._mt5_quote_clock_observations = observations
                    observations[key] = candidate_offset
                    agreeing_symbols = [
                        observed_symbol for observed_symbol, observed_offset in observations.items()
                        if observed_offset == candidate_offset
                    ]
                    if len(agreeing_symbols) < 2:
                        skew_label = f"{candidate_offset:+d}s" if candidate_offset else "UTC"
                        raise ValueError(
                            f"MT5 quote clock ({skew_label}) is not yet corroborated; "
                            "a second symbol must report the same clock basis"
                        )
                    self._mt5_quote_clock_offset_sec = candidate_offset
                    offset = candidate_offset

            normalized_quote_epoch = raw_quote_epoch - int(offset)
            quote_age = now.timestamp() - normalized_quote_epoch
            if not math.isfinite(bid) or not math.isfinite(ask) or bid <= 0 or ask < bid:
                raise ValueError("invalid MT5 bid/ask values")
            if quote_age < -5.0 or quote_age > 30.0:
                raise ValueError(
                    f"MT5 quote is stale or future-dated after {int(offset)}s clock correction "
                    f"({quote_age:.1f}s old)"
                )
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            return {"status": "error", "series": None,
                    "message": f"invalid MT5 execution data for {key}: {exc}"}

        result = {"status": "complete", "series": series,
                  "source": "mt5_terminal_m15+live_quote",
                  "bars": len(series.bars), "price_basis": "bid_bars_live_mid_quote",
                  "live_bid": bid, "live_ask": ask, "last": (bid + ask) / 2.0,
                  "quote_observed_at": datetime.fromtimestamp(
                      normalized_quote_epoch, timezone.utc
                  ).isoformat(),
                  "quote_time_offset_sec": int(offset),
                  "broker_symbol": payload.get("broker_symbol", key)}
        self._mt5_signal_cache[key] = {"fetched_at": now, "result": result}
        return result

    def analyze_market(self, symbol, *, allow_cache_fallback=True, require_ctrader=False,
                       require_mt5=False):
        if require_ctrader:
            md = self._get_ctrader_execution_series(symbol)
        elif require_mt5:
            md = self._get_mt5_execution_series(symbol)
        else:
            md = self.data.get(symbol, allow_cache_fallback=allow_cache_fallback)
        if md["status"] != "complete":
            return {"status": "error", "message": md.get("message"), "symbol": symbol}
        return {"status": "complete", "symbol": symbol, "source": md["source"],
                "last": md.get("last", md["series"].last), "technicals": analyze(md["series"]),
                "series": md["series"],
                "live_bid": md.get("live_bid"), "live_ask": md.get("live_ask"),
                "quote_observed_at": md.get("quote_observed_at")}

    def signal(self, symbol, *, allow_cache_fallback=True, require_ctrader=False,
               require_mt5=False):
        started = time.monotonic()
        market = self.analyze_market(
            symbol, allow_cache_fallback=allow_cache_fallback,
            require_ctrader=require_ctrader, require_mt5=require_mt5,
        )
        market_elapsed = time.monotonic() - started
        if market_elapsed >= 5.0:
            log.warning("[%s] proposal stage market_data took %.1fs", symbol, market_elapsed)
        if market["status"] != "complete":
            return market
        log.info("[%s] signal bars source=%s", symbol, market.get("source", "unknown"))
        streams_started = time.monotonic()
        streams = self._streams(symbol, market["technicals"], series=market.get("series"))
        streams_elapsed = time.monotonic() - streams_started
        if streams_elapsed >= 5.0:
            log.warning("[%s] proposal stage evidence_streams took %.1fs", symbol, streams_elapsed)
        fusion_started = time.monotonic()
        fused = self.fusion.fuse(symbol, streams)
        fusion_elapsed = time.monotonic() - fusion_started
        if fusion_elapsed >= 5.0:
            log.warning("[%s] proposal stage fusion took %.1fs", symbol, fusion_elapsed)
        total_elapsed = time.monotonic() - started
        if total_elapsed >= 10.0:
            log.warning("[%s] proposal signal complete after %.1fs", symbol, total_elapsed)
        atr = market["technicals"].get("atr_14") or (market["last"] * 0.01)
        return {"status": "complete", "symbol": symbol, "signal": fused,
                "last": market["last"], "regime": (market["technicals"].get("regime") or {}).get("regime"),
                "market_data_source": market.get("source"),
                "live_bid": market.get("live_bid"), "live_ask": market.get("live_ask"),
                "quote_observed_at": market.get("quote_observed_at"),
                "using_evolved_champion": streams["technical"].get("source") == "evolved_champion",
                "atr": atr,
                "_technicals": market["technicals"]}

    def _ensure_ctrader_research_broker(self) -> Dict[str, Any]:
        """Connect the private read-only cTrader research client once."""
        try:
            from Oracle.execution.ctrader_broker import CTraderBroker  # type: ignore
        except ImportError:
            from execution.ctrader_broker import CTraderBroker  # type: ignore
        use_demo = os.getenv("CTRADER_USE_DEMO", "true").strip().lower() not in {"0", "false", "no"}
        with self._forge_ctrader_history_lock:
            if self._forge_ctrader_broker is None:
                # Store before connecting so concurrent research requests share
                # one client/reactor even if authentication fails.
                self._forge_ctrader_broker = CTraderBroker(use_demo=use_demo)
            broker = self._forge_ctrader_broker
            if not getattr(getattr(broker, "status", None), "connected", False):
                connection = broker.connect()
                if not isinstance(connection, dict) or not connection.get("connected"):
                    reason = connection.get("reason", "cTrader authentication failed") if isinstance(connection, dict) else "cTrader authentication failed"
                    return {"status": "error", "message": f"cTrader research connection failed: {reason}"}
            return {"status": "complete", "broker": broker}

    def collect_ctrader_cost_observations(self, symbols: List[str]) -> Dict[str, Any]:
        """Build research-only cost profiles from recent broker tick/deal data."""
        import bisect
        import math

        connection = self._ensure_ctrader_research_broker()
        if connection.get("status") != "complete":
            return {"status": "blocked", "message": connection.get("message"), "observations": []}
        broker = connection["broker"]
        aliases = _ctrader_research_aliases()
        broker_catalog = set(broker.symbol_catalog())
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        window_hours = max(1, min(24, int(os.getenv("ORACLE_FORGE_COST_WINDOW_HOURS", "6"))))
        window_start_ms = now_ms - window_hours * 60 * 60 * 1000
        deal_history_days = max(7, min(3650, int(os.getenv("ORACLE_FORGE_DEAL_HISTORY_DAYS", "1827"))))
        deals_result = broker.historical_deals(
            now_ms - deal_history_days * 24 * 60 * 60 * 1000,
            now_ms, max_rows=10000, timeout=60.0)
        observations = []
        profiles = {}
        deal_status_ok = deals_result.get("status") == "complete"
        if not deal_status_ok:
            log.warning("cTrader cost profile deal sample unavailable: %s",
                        deals_result.get("message", deals_result.get("status")))
        all_deals = deals_result.get("deals", []) if isinstance(deals_result, dict) else []
        account_currency = str(getattr(broker.status, "currency", "")).upper()
        conversion_graph: Dict[str, Dict[str, float]] = {"USD": {"USD": 1.0}}

        def add_conversion(base: str, quote: str, rate: float) -> None:
            base, quote = str(base or "").upper(), str(quote or "").upper()
            if not base or not quote or base == quote or not math.isfinite(rate) or rate <= 0:
                return
            conversion_graph.setdefault(base, {})[quote] = rate
            conversion_graph.setdefault(quote, {})[base] = 1.0 / rate

        def conversion_to_usd(asset: str) -> Optional[float]:
            asset = str(asset or "").upper()
            if asset == "USD":
                return 1.0
            if not asset:
                return None
            pending = [(asset, 1.0)]
            visited = set()
            while pending:
                current, rate = pending.pop(0)
                if current == "USD":
                    return rate
                if current in visited:
                    continue
                visited.add(current)
                for next_asset, edge_rate in conversion_graph.get(current, {}).items():
                    if next_asset not in visited:
                        pending.append((next_asset, rate * edge_rate))
            return None

        for raw_symbol in symbols:
            symbol = str(raw_symbol).strip().upper()
            broker_symbol = aliases.get(symbol, symbol)
            try:
                if broker_symbol not in broker_catalog:
                    observations.append({"status": "blocked", "symbol": symbol,
                                         "broker_symbol": broker_symbol,
                                         "message": f"broker does not list mapped symbol {broker_symbol}"})
                    continue
                metadata = broker.symbol_metadata(broker_symbol)
                symbol_deals = [
                    d for d in all_deals
                    if d.get("symbol") == broker_symbol
                    and d.get("deal_status") in {2, 3}
                    and float(d.get("filled_volume_cents") or 0) > 0
                ]
                minimum_deals = max(1, int(os.getenv("ORACLE_FORGE_MINIMUM_COST_DEALS", "20")))
                if not deal_status_ok or len(symbol_deals) < minimum_deals:
                    if not deal_status_ok:
                        reason = "complete cTrader deal history is required"
                    else:
                        reason = (
                            f"only {len(symbol_deals)} actual filled deals; "
                            f"{minimum_deals} required before requesting quote data"
                        )
                    observations.append({
                        "symbol": symbol, "broker_symbol": broker_symbol,
                        "status": "blocked", "metadata": metadata,
                        "sample": {
                            "filled_deals": len(symbol_deals),
                            "slippage_deals_checked": 0,
                            "matched_slippage_deals": 0,
                            "matched_spreads": 0,
                            "bid_tick_status": "not_requested",
                            "ask_tick_status": "not_requested",
                        },
                        "cost_profile": None, "reasons": [reason],
                    })
                    continue
                chunk_minutes = max(1, min(60, int(os.getenv("ORACLE_FORGE_TICK_CHUNK_MINUTES", "15"))))
                chunk_ms = chunk_minutes * 60 * 1000
                bid_ticks, ask_ticks = [], []
                bid_statuses, ask_statuses = [], []
                cursor = window_start_ms
                while cursor < now_ms:
                    chunk_end = min(now_ms, cursor + chunk_ms)
                    bid_chunk = broker.historical_ticks(broker_symbol, "BID", cursor, chunk_end, timeout=60.0)
                    ask_chunk = broker.historical_ticks(broker_symbol, "ASK", cursor, chunk_end, timeout=60.0)
                    bid_statuses.append(bid_chunk.get("status"))
                    ask_statuses.append(ask_chunk.get("status"))
                    bid_ticks.extend(bid_chunk.get("ticks", []))
                    ask_ticks.extend(ask_chunk.get("ticks", []))
                    cursor = chunk_end
                bid_ticks = sorted({item["timestamp_ms"]: item for item in bid_ticks}.values(), key=lambda item: item["timestamp_ms"])
                ask_ticks = sorted({item["timestamp_ms"]: item for item in ask_ticks}.values(), key=lambda item: item["timestamp_ms"])
                bid_complete = bool(bid_statuses) and all(value == "complete" for value in bid_statuses)
                ask_complete = bool(ask_statuses) and all(value == "complete" for value in ask_statuses)
                bid_raw_ticks = [int(item["raw_tick"]) for item in bid_ticks if isinstance(item.get("raw_tick"), int)]
                ask_raw_ticks = [int(item["raw_tick"]) for item in ask_ticks if isinstance(item.get("raw_tick"), int)]
                ask_times = [item["timestamp_ms"] for item in ask_ticks]
                pip_position = metadata.get("pipPosition")
                paired_spreads = []
                paired_mids = []
                quote_tolerance_ms = max(100, int(os.getenv("ORACLE_FORGE_QUOTE_MATCH_TOLERANCE_MS", "1000")))
                for bid_tick in bid_ticks:
                    idx = bisect.bisect_left(ask_times, bid_tick["timestamp_ms"])
                    candidates = ask_ticks[max(0, idx - 1):min(len(ask_ticks), idx + 1)]
                    if not candidates:
                        continue
                    ask_tick = min(candidates, key=lambda item: abs(item["timestamp_ms"] - bid_tick["timestamp_ms"]))
                    if abs(ask_tick["timestamp_ms"] - bid_tick["timestamp_ms"]) > quote_tolerance_ms:
                        continue
                    mid = (float(bid_tick["price"]) + float(ask_tick["price"])) / 2.0
                    if mid > 0 and ask_tick["price"] >= bid_tick["price"]:
                        paired_spreads.append((ask_tick["price"] - bid_tick["price"]) / mid * 10000.0)
                        paired_mids.append(mid)

                base_asset = str(metadata.get("baseAssetName") or "").upper()
                quote_asset = str(metadata.get("quoteAssetName") or "").upper()
                current_mid = sorted(paired_mids)[len(paired_mids) // 2] if paired_mids else None
                if current_mid is not None:
                    add_conversion(base_asset, quote_asset, current_mid)

                commission_bps_samples, slippage_bps_samples = [], []
                maximum_slippage_deals = max(
                    minimum_deals,
                    min(500, int(os.getenv("ORACLE_FORGE_MAXIMUM_SLIPPAGE_DEALS", "100"))),
                )
                attempted_slippage_deals = 0
                fill_quote_scale_mismatches = 0
                ordered_deals = sorted(
                    symbol_deals,
                    key=lambda item: int(item.get("execution_timestamp_ms") or 0),
                    reverse=True,
                )
                for deal in ordered_deals:
                    if attempted_slippage_deals >= maximum_slippage_deals:
                        break
                    execution_price = deal.get("execution_price")
                    units = float(deal.get("filled_volume_cents") or 0) / 100.0
                    conversion = deal.get("base_to_usd_conversion_rate")
                    if (isinstance(execution_price, (int, float)) and execution_price > 0
                            and units > 0 and isinstance(conversion, (int, float)) and conversion > 0):
                        notional_usd = units * float(conversion)
                        money_digits = deal.get("money_digits")
                        commission = (abs(float(deal.get("commission_raw") or 0)) / (10 ** int(money_digits))
                                      if isinstance(money_digits, int) and 1 <= money_digits <= 12 else 0.0)
                        if notional_usd > 0 and commission > 0 and account_currency == "USD":
                            commission_bps_samples.append(commission / notional_usd * 10000.0)
                        # Compare the fill against the broker quote at execution
                        # time, not the deal's submission time or the unrelated
                        # recent quote window collected for spread measurement.
                        reference_timestamp = int(
                            deal.get("execution_timestamp_ms")
                            or deal.get("create_timestamp_ms")
                            or 0
                        )
                        trade_side = deal.get("trade_side")
                        if reference_timestamp and trade_side in {1, 2}:
                            attempted_slippage_deals += 1
                            quote_type = "ASK" if trade_side == 1 else "BID"
                            quote_result = broker.historical_ticks(
                                broker_symbol,
                                quote_type,
                                max(0, reference_timestamp - quote_tolerance_ms),
                                reference_timestamp + quote_tolerance_ms + 1,
                                timeout=15.0,
                            )
                            quote_candidates = quote_result.get("ticks", [])
                            if quote_result.get("status") == "complete" and quote_candidates:
                                quote = min(
                                    quote_candidates,
                                    key=lambda item: abs(item["timestamp_ms"] - reference_timestamp),
                                )
                                if (abs(quote["timestamp_ms"] - reference_timestamp)
                                        <= quote_tolerance_ms and quote["price"] > 0):
                                    lower_price = min(float(execution_price), float(quote["price"]))
                                    higher_price = max(float(execution_price), float(quote["price"]))
                                    # A fill and its execution-time quote should be on
                                    # the same price scale. A >10x difference indicates
                                    # malformed or misdecoded market data, not usable
                                    # slippage evidence. Fail closed instead of turning
                                    # it into a gigantic but apparently valid cost.
                                    if lower_price <= 0 or higher_price / lower_price > 10.0:
                                        fill_quote_scale_mismatches += 1
                                        continue
                                    adverse = (
                                        float(execution_price) - quote["price"]
                                        if trade_side == 1
                                        else quote["price"] - float(execution_price)
                                    )
                                    slippage_bps_samples.append(
                                        max(0.0, adverse / quote["price"] * 10000.0)
                                    )
                                    if len(slippage_bps_samples) >= minimum_deals:
                                        break

                minimum_quotes = max(20, int(os.getenv("ORACLE_FORGE_MINIMUM_COST_QUOTES", "100")))
                profile = None
                reasons = []
                commission_type = metadata.get("commissionType")
                precise_rate = metadata.get("preciseTradingCommissionRate")
                commission_base = None
                commission_source = "cTrader symbol commission schedule"
                quote_to_usd = conversion_to_usd(quote_asset)
                if not isinstance(precise_rate, (int, float)):
                    reasons.append("cTrader precise symbol commission rate is unavailable")
                elif commission_type == 1:  # USD per million USD notional
                    if account_currency != "USD":
                        reasons.append("USD-denominated commission schedule requires a USD account")
                    else:
                        usd_per_million = float(precise_rate) / 1e8
                        commission_base = usd_per_million / 1_000_000.0 * 10_000.0
                elif commission_type == 2:  # USD per lot
                    if account_currency != "USD":
                        reasons.append("USD-denominated commission schedule requires a USD account")
                    elif float(precise_rate) == 0:
                        commission_base = 0.0
                    else:
                        lot_size = metadata.get("lotSize")
                        if (current_mid is None or quote_to_usd is None
                                or not isinstance(lot_size, (int, float)) or lot_size <= 0):
                            reasons.append("cannot convert cTrader per-lot commission into USD notional bps")
                        else:
                            usd_per_lot = float(precise_rate) / 1e8
                            usd_notional_per_lot = (float(lot_size) / 100.0) * current_mid * quote_to_usd
                            if usd_notional_per_lot <= 0:
                                reasons.append("cTrader symbol metadata produced an invalid USD notional per lot")
                            else:
                                commission_base = usd_per_lot / usd_notional_per_lot * 10_000.0
                elif commission_type == 3:  # percentage of trading value
                    commission_base = (float(precise_rate) / 1e5) * 100.0
                else:
                    reasons.append(f"unsupported cTrader commission type: {commission_type}")
                if (commission_base is not None
                        and (not math.isfinite(commission_base)
                             or commission_base < 0 or commission_base > 10000)):
                    reasons.append("derived commission cost is outside supported [0, 10000] bps bounds")
                if fill_quote_scale_mismatches:
                    reasons.append(
                        f"{fill_quote_scale_mismatches} fill quotes differ from execution prices by more than 10x; "
                        "market price scale is invalid"
                    )
                if not bid_complete or not ask_complete:
                    reasons.append("complete, non-truncated bid and ask tick windows are required")
                if len(paired_spreads) < minimum_quotes:
                    reasons.append(f"only {len(paired_spreads)} matched bid/ask observations; {minimum_quotes} required")
                if not deal_status_ok:
                    reasons.append("complete cTrader deal history is required")
                minimum_commission = metadata.get("preciseMinCommission")
                if isinstance(minimum_commission, (int, float)) and minimum_commission > 0:
                    reasons.append("symbol minimum commission requires per-trade modeling, which the current bps backtester does not support")
                if len(slippage_bps_samples) < minimum_deals:
                    reasons.append(
                        f"only {len(slippage_bps_samples)} matched fill/slippage observations; {minimum_deals} required"
                    )

                def percentile(values, fraction):
                    ordered = sorted(float(value) for value in values)
                    return ordered[min(len(ordered) - 1, max(0, math.ceil(fraction * len(ordered)) - 1))]

                if not reasons:
                    spread_base = percentile(paired_spreads, 0.95)
                    spread_stress = percentile(paired_spreads, 0.99)
                    slippage_base = percentile(slippage_bps_samples, 0.95)
                    slippage_stress = percentile(slippage_bps_samples, 0.99)
                    if spread_stress < spread_base or slippage_stress < slippage_base:
                        reasons.append("stress percentile calculation was inconsistent")
                    else:
                        profile = {
                            "broker": "cTrader account metadata",
                            "account_type": str(getattr(broker.status, "account_type", "unknown")),
                            "broker_symbol": broker_symbol,
                            "alias_schema": "oracle.ctrader_research_symbol_aliases.v1",
                            "profile_version": f"ctrader-cost-v2-{now_ms}-{symbol.lower()}",
                            "profile_status": "api_observed_costs",
                            "promotion_eligible": False,
                            "price_basis": "bid",
                            "commission_bps": commission_base,
                            "slippage_bps": slippage_base,
                            "spread_bps": spread_base,
                            "stress_slippage_bps": slippage_stress,
                            "stress_spread_bps": spread_stress,
                            "commission_source": commission_source,
                            "slippage_status": "api_observed",
                            "slippage_method": "matched cTrader fills versus execution-time historical quotes; p95 base / p99 stress",
                            "method": "cTrader commission schedule and historical BID/ASK ticks; p95 base / p99 stress",
                            "evidence": {
                                "observed_at": datetime.now(timezone.utc).isoformat(),
                                "window_start_ms": window_start_ms, "window_end_ms": now_ms,
                                "window_hours": window_hours,
                                "matched_spread_quotes": len(paired_spreads),
                                "symbol_filled_deals": len(symbol_deals),
                                "deal_history_records": len(all_deals),
                                "deal_history_days": deal_history_days,
                                "deal_history_request_count": deals_result.get("request_count"),
                                "commission_deals": len(commission_bps_samples),
                                "slippage_deals_checked": attempted_slippage_deals,
                                "matched_slippage_deals": len(slippage_bps_samples),
                                "fill_quote_scale_mismatches": fill_quote_scale_mismatches,
                                "commission_type": metadata.get("commissionType"),
                                "precise_trading_commission_rate": metadata.get("preciseTradingCommissionRate"),
                                "minimum_commission": metadata.get("preciseMinCommission"),
                                "base_asset": base_asset, "quote_asset": quote_asset,
                                "quote_asset_to_usd_rate": quote_to_usd,
                                "median_mid_price": current_mid,
                                "bid_raw_tick_min": min(bid_raw_ticks) if bid_raw_ticks else None,
                                "bid_raw_tick_max": max(bid_raw_ticks) if bid_raw_ticks else None,
                                "ask_raw_tick_min": min(ask_raw_ticks) if ask_raw_ticks else None,
                                "ask_raw_tick_max": max(ask_raw_ticks) if ask_raw_ticks else None,
                                "deal_history_status": deals_result.get("status", "error"),
                                "pip_position": pip_position,
                            },
                        }
                        profiles[symbol] = profile
                observations.append({
                    "symbol": symbol,
                    "broker_symbol": broker_symbol,
                    "status": "complete" if profile else "blocked",
                    "metadata": metadata,
                    "sample": {"matched_spreads": len(paired_spreads),
                               "median_mid_price": current_mid,
                               "bid_raw_tick_min": min(bid_raw_ticks) if bid_raw_ticks else None,
                               "bid_raw_tick_max": max(bid_raw_ticks) if bid_raw_ticks else None,
                               "ask_raw_tick_min": min(ask_raw_ticks) if ask_raw_ticks else None,
                               "ask_raw_tick_max": max(ask_raw_ticks) if ask_raw_ticks else None,
                               "filled_deals": len(symbol_deals),
                               "slippage_deals_checked": attempted_slippage_deals,
                               "commission_observations": len(commission_bps_samples),
                               "matched_slippage_deals": len(slippage_bps_samples),
                               "fill_quote_scale_mismatches": fill_quote_scale_mismatches,
                               "bid_tick_status": "complete" if bid_complete else "incomplete",
                               "ask_tick_status": "complete" if ask_complete else "incomplete"},
                    "cost_profile": profile,
                    "reasons": reasons,
                })
            except Exception as exc:
                log.warning("cTrader cost observation failed for %s: %s", symbol, type(exc).__name__)
                observations.append({"status": "error", "symbol": symbol,
                                     "message": f"cost observation failed: {type(exc).__name__}"})
        unmatched = [item for item in observations
                     if item.get("status") == "blocked"
                     and str(item.get("message", "")).startswith("broker does not list mapped symbol ")]
        return {"status": "complete", "source": "ctrader_open_api",
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "count": len(observations), "observations": observations,
                "cost_profiles": profiles,
                "deal_history_status": deals_result.get("status", "error"),
                "deal_history_records": len(all_deals),
                "deal_history_days": deal_history_days,
                "deal_history_request_count": deals_result.get("request_count"),
                # Exact names are diagnostic evidence only. Oracle never maps a
                # canonical symbol to a broker instrument implicitly.
                "broker_symbol_catalog": broker.symbol_catalog() if unmatched else []}

    def _get_ctrader_research_series(self, symbol: str) -> Dict[str, Any]:
        """Read five years of daily bars from Oracle's authenticated cTrader account."""
        connection = self._ensure_ctrader_research_broker()
        if connection.get("status") != "complete":
            return connection
        broker = connection["broker"]
        broker_symbol = _ctrader_research_aliases().get(str(symbol).strip().upper(), str(symbol).strip().upper())

        with self._forge_ctrader_history_lock:
            end = datetime.now(timezone.utc)
            start = end - timedelta(days=5 * 365 + 2)
            history = broker.historical_bars(
                symbol=broker_symbol,
                from_timestamp_ms=int(start.timestamp() * 1000),
                to_timestamp_ms=int(end.timestamp() * 1000),
                period="D1",
                count=2000,
                timeout=60.0,
            )
        if not isinstance(history, dict) or history.get("status") != "complete":
            detail = history.get("message", "cTrader returned no historical bars") if isinstance(history, dict) else "cTrader returned an invalid history response"
            return {"status": "error", "message": detail}

        try:
            bars = [Bar(
                ts=str(item["timestamp"]), open=float(item["open"]),
                high=float(item["high"]), low=float(item["low"]),
                close=float(item["close"]), volume=float(item.get("volume", 0.0)),
            ) for item in history["bars"]]
            series = Series(symbol=symbol.upper(), bars=bars, source="ctrader_open_api_bid")
            invalid = self.data._series_validation_error(series)
            if invalid:
                return {"status": "error", "message": f"cTrader returned invalid OHLCV history: {invalid}"}
        except (KeyError, TypeError, ValueError) as exc:
            return {"status": "error", "message": f"invalid cTrader history response: {type(exc).__name__}: {exc}"}
        if len(series.bars) < 75:
            return {"status": "error", "message": f"cTrader returned only {len(series.bars)} daily bars; at least 75 are required"}
        # Keep the research input stable during six-hour runs by excluding the
        # currently forming UTC D1 candle from every downstream evaluation.
        today_utc = datetime.now(timezone.utc).date()
        series.bars = [
            bar for bar in series.bars
            if datetime.fromisoformat(str(bar.ts).replace("Z", "+00:00")).date() < today_utc
        ]
        if len(series.bars) < 75:
            return {"status": "error", "message": "fewer than 75 completed daily bars remain after excluding the current UTC day"}
        return {"status": "complete", "series": series, "source": series.source,
                "bars": len(series.bars), "price_basis": "bid",
                "broker_symbol": broker_symbol}

    def _get_ctrader_replay_series(
        self, symbol: str, from_timestamp: float, to_timestamp: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Fetch completed cTrader M15 bars for a bounded Scout shadow replay."""
        connection = self._ensure_ctrader_research_broker()
        if connection.get("status") != "complete":
            return connection
        broker = connection["broker"]
        key = str(symbol).strip().upper()
        broker_symbol = _ctrader_research_aliases().get(key, key)
        try:
            start_ms = int(float(from_timestamp) * 1000)
            end_ms = int(float(to_timestamp or time.time()) * 1000)
        except (TypeError, ValueError, OverflowError):
            return {"status": "error", "message": "invalid shadow replay time range"}
        if start_ms <= 0 or end_ms <= start_ms:
            return {"status": "error", "message": "invalid shadow replay time range"}

        interval_ms = 15 * 60 * 1000
        chunk_ms = 7 * 24 * 60 * 60 * 1000
        windows = [(start_ms, end_ms)]
        raw_bars: Dict[str, Dict[str, Any]] = {}
        requests = 0
        with self._forge_ctrader_history_lock:
            while windows:
                left, right = windows.pop()
                requests += 1
                if requests > 1000:
                    return {"status": "blocked", "symbol": key,
                            "message": "shadow replay exceeded the bounded cTrader history request budget"}
                # Keep each request within a predictable broker range and response size.
                if right - left > chunk_ms:
                    split = left + chunk_ms
                    windows.extend(((split, right), (left, split)))
                    continue
                history = broker.historical_bars(
                    symbol=broker_symbol,
                    from_timestamp_ms=left,
                    to_timestamp_ms=right,
                    period="M15",
                    count=2000,
                    timeout=45.0,
                )
                if (isinstance(history, dict) and history.get("status") == "complete"
                        and not history.get("has_more")):
                    for item in history.get("bars", []):
                        if isinstance(item, dict) and item.get("timestamp"):
                            raw_bars[str(item["timestamp"])] = item
                    continue
                detail = (history.get("message", "") if isinstance(history, dict) else "")
                lower_detail = str(detail).lower()
                can_split = (
                    isinstance(history, dict)
                    and history.get("status") == "complete"
                    and bool(history.get("has_more"))
                ) or any(marker in lower_detail for marker in (
                    "range", "too large", "maximum", "truncated", "too many",
                ))
                if can_split and right - left > interval_ms * 2:
                    split = left + ((right - left) // 2)
                    windows.extend(((split, right), (left, split)))
                    continue
                detail = detail or "cTrader returned truncated shadow replay bars"
                return {"status": "blocked", "symbol": key, "message": str(detail)}

        completed_bars = []
        now_ms = int(time.time() * 1000)
        try:
            for timestamp in sorted(raw_bars):
                opened = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                if opened.tzinfo is None:
                    opened = opened.replace(tzinfo=timezone.utc)
                if int(opened.timestamp() * 1000) + interval_ms > now_ms:
                    continue
                item = raw_bars[timestamp]
                completed_bars.append(Bar(
                    ts=timestamp,
                    open=float(item["open"]), high=float(item["high"]),
                    low=float(item["low"]), close=float(item["close"]),
                    volume=float(item.get("volume", 0.0)),
                ))
            series = Series(key, completed_bars, "ctrader_open_api_bid")
            invalid = self.data._series_validation_error(series)
            if invalid:
                return {"status": "error", "symbol": key,
                        "message": f"invalid cTrader M15 replay bars: {invalid}"}
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            return {"status": "error", "symbol": key,
                    "message": f"invalid cTrader M15 replay response: {type(exc).__name__}: {exc}"}
        return {"status": "complete", "symbol": key, "series": series,
                "source": series.source, "price_basis": "bid",
                "broker_symbol": broker_symbol, "bars": len(series.bars)}

    def _get_ctrader_research_bundle(self, symbol: str) -> Dict[str, Any]:
        """Fetch five years of completed cTrader bars for the top-down stack.

        Trendbar requests are split adaptively: backend range limits and response
        caps vary by timeframe and account. A chunk that is rejected or truncated
        is bisected until complete; irreducible gaps block the bundle.
        """
        import hashlib

        key = str(symbol).strip().upper()
        cached = self._research_bundle_cache.get(key)
        if isinstance(cached, dict) and (datetime.now(timezone.utc) - cached["cached_at"]).total_seconds() < 20 * 60:
            return cached["value"]

        connection = self._ensure_ctrader_research_broker()
        if connection.get("status") != "complete":
            return connection
        broker = connection["broker"]
        broker_symbol = _ctrader_research_aliases().get(key, key)
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=5 * 365 + 2)
        start_ms, end_ms = int(start.timestamp() * 1000), int(end.timestamp() * 1000)
        collected: Dict[str, List[Dict[str, Any]]] = {}
        fingerprints: Dict[str, str] = {}
        coverage: Dict[str, Dict[str, Any]] = {}

        with self._forge_ctrader_history_lock:
            for period, interval_ms in _RESEARCH_TIMEFRAMES.items():
                # Limit initial windows both by expected bar count and broad
                # calendar duration. Failures/truncation trigger finer splits.
                chunk_ms = min(interval_ms * 1800, 365 * 24 * 60 * 60 * 1000)
                windows = []
                cursor = start_ms
                while cursor < end_ms:
                    boundary = min(end_ms, cursor + chunk_ms)
                    windows.append((cursor, boundary, 0))
                    cursor = boundary
                pieces: List[Dict[str, Any]] = []
                requests = 0
                while windows:
                    left, right, depth = windows.pop()
                    requests += 1
                    history = broker.historical_bars(
                        symbol=broker_symbol, from_timestamp_ms=left,
                        to_timestamp_ms=right, period=period, count=2000,
                        timeout=60.0,
                    )
                    split = (left + right) // 2
                    too_wide = not isinstance(history, dict) or history.get("status") != "complete"
                    truncated = (isinstance(history, dict) and history.get("status") == "complete"
                                 and bool(history.get("has_more")))
                    can_split = depth < 16 and right - left > interval_ms * 2 and split > left and split < right
                    detail = (str(history.get("message", "")) if isinstance(history, dict) else "")
                    lower_detail = detail.lower()
                    range_limited = any(marker in lower_detail for marker in (
                        "range", "too large", "maximum", "max distance", "timestamp constraint",
                        "period constraint", "historical request limit", "invalid request",
                    ))
                    if requests > 1000:
                        return {"status": "blocked", "symbol": key,
                                "message": f"{period} history exceeded the bounded request budget"}
                    if ((truncated or (too_wide and range_limited)) and can_split):
                        windows.extend(((left, split, depth + 1), (split, right, depth + 1)))
                        continue
                    if too_wide:
                        return {"status": "blocked", "symbol": key,
                                "message": f"{period} history unavailable: {detail or 'invalid cTrader trendbar response'}"}
                    if truncated:
                        return {"status": "blocked", "symbol": key,
                                "message": f"{period} history remains truncated at the minimum request window"}
                    pieces.extend(history.get("bars", []))

                by_timestamp = {item["timestamp"]: item for item in pieces}
                bars = [by_timestamp[timestamp] for timestamp in sorted(by_timestamp)]
                completed = []
                for item in bars:
                    try:
                        opened = datetime.fromisoformat(str(item["timestamp"]).replace("Z", "+00:00"))
                    except (TypeError, ValueError):
                        return {"status": "blocked", "symbol": key,
                                "message": f"{period} contains an invalid timestamp"}
                    if opened.tzinfo is None:
                        opened = opened.replace(tzinfo=timezone.utc)
                    if opened + timedelta(milliseconds=interval_ms) <= end:
                        completed.append(item)
                if not completed:
                    return {"status": "blocked", "symbol": key,
                            "message": f"{period} contains no completed bars"}
                first = datetime.fromisoformat(str(completed[0]["timestamp"]).replace("Z", "+00:00"))
                last = datetime.fromisoformat(str(completed[-1]["timestamp"]).replace("Z", "+00:00"))
                if first.tzinfo is None:
                    first = first.replace(tzinfo=timezone.utc)
                if last.tzinfo is None:
                    last = last.replace(tzinfo=timezone.utc)
                if first > start + timedelta(milliseconds=interval_ms * 3):
                    return {"status": "blocked", "symbol": key,
                            "message": f"{period} does not provide the requested five-year history"}
                if last < end - timedelta(days=7):
                    return {"status": "blocked", "symbol": key,
                            "message": f"{period} history is stale; latest completed bar is {last.isoformat()}"}
                try:
                    series = Series(
                        symbol=key,
                        bars=[Bar(ts=str(item["timestamp"]), open=float(item["open"]),
                                  high=float(item["high"]), low=float(item["low"]),
                                  close=float(item["close"]), volume=float(item.get("volume", 0.0)))
                              for item in completed],
                        source="ctrader_open_api_bid",
                    )
                except (KeyError, TypeError, ValueError) as exc:
                    return {"status": "blocked", "symbol": key,
                            "message": f"{period} OHLCV is invalid: {type(exc).__name__}"}
                invalid = self.data._series_validation_error(series)
                if invalid:
                    return {"status": "blocked", "symbol": key,
                            "message": f"{period} OHLCV validation failed: {invalid}"}
                payload = [{"timestamp": bar.ts, "open": bar.open, "high": bar.high,
                            "low": bar.low, "close": bar.close, "volume": bar.volume}
                           for bar in series.bars]
                encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode("utf-8")
                collected[period] = payload
                fingerprints[period] = hashlib.sha256(encoded).hexdigest()
                coverage[period] = {
                    "bars": len(payload), "first_completed_bar": series.bars[0].ts,
                    "last_completed_bar": series.bars[-1].ts,
                    "history_start": series.bars[0].ts,
                    "history_end": series.bars[-1].ts,
                    "request_count": requests,
                }

        combined = hashlib.sha256(json.dumps(
            {"symbol": key, "period_fingerprints": fingerprints,
             "price_basis": "bid", "schema": "oracle.topdown_ohlcv.v1"},
            sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")).hexdigest()
        value = {
            "status": "complete", "symbol": key, "broker_symbol": broker_symbol,
            "source": "ctrader_open_api_bid", "price_basis": "bid",
            "history_target": "5y", "schema": "oracle.topdown_ohlcv.v1",
            "timeframes": collected, "timeframe_fingerprints": fingerprints,
            "timeframe_coverage": coverage, "data_fingerprint": combined,
            "as_of": end.isoformat(),
        }
        self._research_bundle_cache.clear()
        self._research_bundle_cache[key] = {"cached_at": end, "value": value}
        return value

    def research_window_fingerprint(self, symbol: str) -> Dict[str, Any]:
        """Return a stable data-window fingerprint for scheduled deduplication."""
        market = self._get_ctrader_research_bundle(symbol)
        if market.get("status") != "complete":
            return {"status": "blocked", "symbol": symbol, "message": market.get("message")}
        daily = market["timeframes"]["D1"]
        return {"status": "complete", "symbol": symbol.upper(),
                "data_fingerprint": market["data_fingerprint"],
                "timeframe_fingerprints": market["timeframe_fingerprints"],
                "timeframe_coverage": market["timeframe_coverage"],
                "last_completed_bar": daily[-1]["timestamp"],
                "bars": {period: coverage["bars"]
                         for period, coverage in market["timeframe_coverage"].items()},
                "latest_close": float(daily[-1]["close"]), "price_basis": "bid",
                "history_target": market["history_target"], "broker_symbol": market["broker_symbol"]}

    def assess_market_data_drift(self, symbol: str) -> Dict[str, Any]:
        """Compare recent completed daily return/range distributions with history.

        This is a market-data distribution monitor, not a claim about strategy
        performance drift or news causality. It never changes an Oracle genome.
        """
        market = self._get_ctrader_research_series(symbol)
        if market.get("status") != "complete":
            return {"status": "blocked", "symbol": symbol, "message": market.get("message", "market history unavailable")}
        bars = market["series"].bars
        if len(bars) < 281:
            return {"status": "blocked", "symbol": symbol, "message": "daily data drift requires 250 baseline and 30 recent completed bars"}
        # cTrader D1 may include the still-forming UTC daily candle. Exclude it
        # so repeated six-hour runs do not treat changing intraday data as a
        # completed daily observation.
        today_utc = datetime.now(timezone.utc).date()
        bars = [bar for bar in bars if datetime.fromisoformat(str(bar.ts).replace("Z", "+00:00")).date() < today_utc]
        if len(bars) < 281:
            return {"status": "blocked", "symbol": symbol, "message": "fewer than 281 completed daily bars after excluding the current UTC day"}

        import hashlib
        import math
        import statistics

        baseline, recent = bars[-280:-30], bars[-30:]
        def features(items):
            result = []
            for previous, current in zip(items, items[1:]):
                ret = math.log(current.close / previous.close)
                normalized_range = (current.high - current.low) / previous.close
                result.append((ret, normalized_range))
            return result
        baseline_features = features(baseline)
        recent_features = features(recent)
        def psi(reference, observed, bins=10):
            ordered = sorted(reference)
            edges = [ordered[min(len(ordered) - 1, int(i * len(ordered) / bins))] for i in range(1, bins)]
            def proportions(values):
                counts = [0] * bins
                for value in values:
                    index = 0
                    while index < len(edges) and value > edges[index]:
                        index += 1
                    counts[index] += 1
                return [(count + 0.5) / (len(values) + bins * 0.5) for count in counts]
            expected, actual = proportions(reference), proportions(observed)
            return sum((a - e) * math.log(a / e) for e, a in zip(expected, actual))
        return_series = psi([row[0] for row in baseline_features], [row[0] for row in recent_features])
        range_psi = psi([row[1] for row in baseline_features], [row[1] for row in recent_features])
        recent_volatility = statistics.pstdev(row[0] for row in recent_features)
        baseline_volatility = statistics.pstdev(row[0] for row in baseline_features)
        fingerprint_data = "|".join(str(bar.ts) for bar in bars[-30:]).encode("utf-8")
        fingerprint = hashlib.sha256(fingerprint_data).hexdigest()
        maximum_psi = max(return_series, range_psi)
        level = "high" if maximum_psi >= 0.25 else "moderate" if maximum_psi >= 0.10 else "low"
        return {
            "status": "complete", "symbol": symbol.upper(),
            "monitor": "oracle_daily_market_data_distribution_v1",
            "classification": level,
            "features": {
                "daily_log_return_psi": return_series,
                "normalized_daily_range_psi": range_psi,
                "baseline_daily_return_volatility": baseline_volatility,
                "recent_daily_return_volatility": recent_volatility,
            },
            "sample": {"baseline_bars": len(baseline), "recent_bars": len(recent), "bar_interval": "D1", "completed_bars_only": True},
            "window_fingerprint": fingerprint,
            "interpretation": "Distribution shift indicator only; not strategy-performance drift, causal attribution, or a trading signal.",
        }

    def request_forge_improvement(self, symbol: str, regime: Optional[str] = None,
                                  reason: str = "Oracle performance review requested",
                                  commission_bps: Optional[float] = None,
                                  slippage_bps: Optional[float] = None,
                                  execution_costs: Optional[Dict[str, Any]] = None,
                                  minimum_executed_trades: Optional[int] = None,
                                  ablation_targets: Optional[List[str]] = None,
                                  research_data_owner: str = "oracle",
                                  evaluation_mode: str = "lockbox_confirmation") -> Dict[str, Any]:
        """Send Forge an incumbent snapshot; Forge owns research data when requested."""
        if self.forge is None:
            return {"status": "blocked", "message": "Forge is not connected to Oracle"}
        forge_owns_data = research_data_owner == "forge"
        research_market = None
        series = None
        if not forge_owns_data:
            research_market = self._get_ctrader_research_bundle(symbol)
            if not isinstance(research_market, dict) or research_market.get("status") != "complete":
                detail = research_market.get("message") if isinstance(research_market, dict) else None
                return {"status": "blocked", "message": detail or "Oracle could not obtain five-year cTrader history across all seven timeframes"}
            bars_by_timeframe = research_market.get("timeframes")
            if not isinstance(bars_by_timeframe, dict) or set(bars_by_timeframe) != set(_RESEARCH_TIMEFRAMES):
                return {"status": "blocked", "message": "Oracle five-year top-down dataset is incomplete"}
            try:
                daily_bars = bars_by_timeframe["D1"]
                series = Series(
                    symbol=str(symbol).upper(),
                    bars=[Bar(ts=item["timestamp"], open=float(item["open"]),
                              high=float(item["high"]), low=float(item["low"]),
                              close=float(item["close"]), volume=float(item.get("volume", 0.0)))
                          for item in daily_bars],
                    source="ctrader_open_api_bid",
                )
            except (KeyError, TypeError, ValueError) as exc:
                return {"status": "blocked", "message": f"Oracle daily context is invalid: {type(exc).__name__}"}
            if not series.bars:
                return {"status": "blocked", "message": "Oracle five-year daily context is empty"}

        if not regime and forge_owns_data:
            champ_obj, _ = self._lightweight_champion_lookup(symbol, "ranging")
            if champ_obj is not None:
                regime = "ranging"
            else:
                champ_obj, _ = self._lightweight_champion_lookup(symbol, "trending_up")
                if champ_obj is not None:
                    regime = "trending_up"
            if not regime and getattr(self, "_evolution", None) is not None:
                incumbent_record = self._evolution.champion_info(symbol)
                regime = str(incumbent_record.get("regime", "")).strip() if isinstance(incumbent_record, dict) else ""
            if not regime:
                return {"status": "blocked", "message": "Oracle has no saved incumbent regime for Forge to review"}
        elif not regime:
            regime = (analyze(series).get("regime") or {}).get("regime", "unknown")
        champion, _ = self._lightweight_champion_lookup(symbol, regime)
        genome_payload = champion.to_dict() if champion is not None else None
        if not isinstance(genome_payload, dict):
            return {"status": "blocked", "message": "Oracle has no active champion genome to challenge"}

        confidence = self._champion_confidence.get(symbol, regime)
        observed = int(confidence.get("wins", 0)) + int(confidence.get("losses", 0))
        try:
            if execution_costs is None:
                profiles = json.loads(os.getenv("ORACLE_FORGE_COST_PROFILES_JSON", "{}"))
                execution_costs = profiles.get(symbol.upper()) if isinstance(profiles, dict) else None
            if isinstance(execution_costs, dict):
                execution_costs = dict(execution_costs)
                if commission_bps is not None:
                    execution_costs["commission_bps"] = commission_bps
                if slippage_bps is not None:
                    execution_costs["slippage_bps"] = slippage_bps
                for key in ("commission_bps", "slippage_bps", "spread_bps",
                            "stress_slippage_bps", "stress_spread_bps"):
                    if key in execution_costs:
                        execution_costs[key] = float(execution_costs[key])
        except (TypeError, ValueError, json.JSONDecodeError):
            execution_costs = None
        expected_price_basis = research_market.get("price_basis") if research_market else "bid"
        if (isinstance(execution_costs, dict)
                and execution_costs.get("price_basis") != expected_price_basis):
            return {
                "status": "blocked",
                "message": (
                    "execution-cost profile price_basis does not match cTrader historical bars; "
                    "cTrader trendbars are bid-based and the active profile must declare bid"
                ),
            }
        if minimum_executed_trades is None:
            try:
                minimum_executed_trades = int(os.getenv("ORACLE_FORGE_MINIMUM_EXECUTED_TRADES", "100"))
            except ValueError:
                minimum_executed_trades = None

        request = {
            "symbol": symbol.upper(),
            "regime": regime,
            "reason": reason,
            "baseline_genome": genome_payload,
            "performance_metrics": {
                "observed_trades": observed,
                "wins": int(confidence.get("wins", 0)),
                "losses": int(confidence.get("losses", 0)),
                "observed_win_rate": (int(confidence.get("wins", 0)) / observed) if observed else None,
                "bayesian_live_confidence": confidence.get("live_confidence"),
                "current_drawdown_r": confidence.get("current_drawdown_r"),
                "as_of": confidence.get("last_updated"),
            },
            "execution_costs": execution_costs,
            "minimum_executed_trades": minimum_executed_trades,
            "ablation_targets": list(ablation_targets or []),
            "evaluation_mode": evaluation_mode,
            "risk_policy": {
                "source": "Oracle RiskManager.max_drawdown",
                "max_drawdown_fraction": getattr(self.risk, "max_drawdown", None),
            },
        }
        if research_market is not None and series is not None:
            request.update({
                "bars": [{
                    "timestamp": bar.ts, "open": bar.open, "high": bar.high,
                    "low": bar.low, "close": bar.close, "volume": bar.volume,
                } for bar in series.bars],
                "bars_by_timeframe": research_market["timeframes"],
                "timeframe_fingerprints": research_market["timeframe_fingerprints"],
                "timeframe_coverage": research_market["timeframe_coverage"],
                "data_fingerprint": research_market["data_fingerprint"],
                "data_as_of": research_market["as_of"],
                "history_target": "5y",
                "data_source": getattr(series, "source", "unknown"),
                "research_period": "5y",
                "research_timeframes": list(_RESEARCH_TIMEFRAMES),
            })
        try:
            from shared.forge_client import ForgeClient
            try:
                return ForgeClient(self.forge).request_oracle_improvement(request)
            finally:
                self._research_bundle_cache.pop(str(symbol).strip().upper(), None)
        except Exception as exc:
            log.warning("Forge Oracle improvement request failed for %s::%s: %s", symbol, regime, exc)
            return {"status": "error", "message": f"Forge request failed: {type(exc).__name__}"}

    def strategy_catalog_snapshot(self) -> Dict[str, Any]:
        """Export Oracle's saved strategy identities for Forge to persist in Chronicle."""
        try:
            from Oracle.intelligence.strategy_catalog import build_strategy_catalog_snapshot
        except ImportError:
            from intelligence.strategy_catalog import build_strategy_catalog_snapshot  # type: ignore
        return build_strategy_catalog_snapshot()

    # ---- BaseAgent contract ----

    def execute(self, task, context):
        ctx = context
        symbol = ctx.get("symbol") or ctx.get("query", "").upper()

        if task == "market.analyze":
            return self.analyze_market(symbol)
        if task == "trade.signal":
            # Signals used for open-position management or execution must not
            # silently fall back to hours-old disk history.
            require_ctrader = str(ctx.get("_sender") or "").startswith("ctrader_demo")
            sender = str(ctx.get("_sender") or "")
            require_mt5 = sender in {"demo_trader", "live_trader", "mt5_demo"}
            out = self.signal(allow_cache_fallback=False, require_ctrader=require_ctrader,
                              require_mt5=require_mt5, symbol=symbol)
            if out.get("status") == "complete":
                self._preserve(symbol, out)
                streams = (out.get("signal") or {}).get("streams", {})
                (streams.get("news") or {}).pop("_risk_articles", None)
                (streams.get("social") or {}).pop("_manipulation_flags", None)
            out.pop("_technicals", None)
            return out
        if task == "strategy.improvement.request":
            return self.request_forge_improvement(
                symbol=symbol,
                regime=ctx.get("regime"),
                reason=ctx.get("reason", "Oracle performance review requested"),
                commission_bps=ctx.get("commission_bps"),
                slippage_bps=ctx.get("slippage_bps"),
                execution_costs=ctx.get("execution_costs"),
                minimum_executed_trades=ctx.get("minimum_executed_trades"),
                ablation_targets=ctx.get("ablation_targets"),
                research_data_owner=ctx.get("research_data_owner", "oracle"),
                evaluation_mode=ctx.get("evaluation_mode", "lockbox_confirmation"),
            )
        if task == "strategy.catalog.snapshot":
            return self.strategy_catalog_snapshot()
        if task == "market.data.drift.assess":
            return self.assess_market_data_drift(symbol)
        if task == "market.data.window.fingerprint":
            return self.research_window_fingerprint(symbol)
        if task == "broker.cost.observations":
            symbols = ctx.get("symbols") or ([symbol] if symbol else [])
            if not isinstance(symbols, list) or any(not isinstance(item, str) for item in symbols):
                return {"status": "error", "message": "symbols must be a list of strings"}
            return self.collect_ctrader_cost_observations(symbols)
        if task == "strategy.promotion.authorization_request":
            try:
                experiment_id = ctx.get("experiment_id")
                claims = self.lab.promotion_authorization_claims(
                    experiment_id, ctx.get("authorized_by")
                )
                return {
                    "status": "pending_authorization",
                    "experiment_id": experiment_id,
                    "audience": "oracle.strategy.promotion",
                    "required_claims": claims,
                    "required_fields": [
                        "authorization_id", "challenge_id", "authorized_by", "decision",
                        "risk_category", "issued_at", "expires_at", "issuer",
                        "audience", "signature", "nonce", "claims",
                    ],
                    "authorization_configured": self.lab._promotion_verifier is not None,
                }
            except Exception as exc:
                return {"status": "error", "message": f"promotion authorization request failed: {type(exc).__name__}: {exc}"}
        if task == "strategy.promotion.authorize":
            try:
                authorization = StrategyPromotionAuthorization.model_validate(
                    ctx.get("authorization", {})
                )
                return self.lab.authorize_promotion(ctx.get("experiment_id"), authorization)
            except Exception as exc:
                return {"status": "error", "message": f"strategy promotion rejected: {type(exc).__name__}: {exc}"}
        if task == "strategy.evolve":
            md = self.data.get(symbol)
            series = md["series"] if md["status"] == "complete" else self.data.synthetic(symbol, n=160)
            return self.lab.run_scientific_cycle(
                series,
                lambda candidates: self.evolution.evolve(series, generations=ctx.get("generations", 5), planned_candidates=candidates),
            )
        if task in ("strategy.research", "research.cycle"):
            md = self.data.get(symbol)
            series = md["series"] if md["status"] == "complete" else self.data.synthetic(symbol, n=160)
            return self.lab.run_scientific_cycle(
                series,
                lambda candidates: self.evolution.evolve(series, generations=ctx.get("generations", 5), planned_candidates=candidates),
            )
        if task == "hypothesis.generate":
            md = self.data.get(symbol)
            series = md["series"] if md["status"] == "complete" else self.data.synthetic(symbol, n=160)
            context = self.lab.market_context(series)
            memory = self.lab.consult_memory(context["symbol"], context["regime"])
            return {"status": "complete", "context": {k: v for k, v in context.items() if k != "technicals"},
                    "hypotheses": self.lab.generate_hypotheses(context["symbol"], context["regime"], memory)}
        if task == "strategy.champion":
            regime = ctx.get("regime")
            if not regime:
                md = self.data.get(symbol)
                if md["status"] == "complete":
                    regime = self.lab.market_context(md["series"])["regime"]
            info = self.evolution.champion_info(symbol, regime) or self.lab.champion_info(symbol, regime)
            # Champion Confidence (roadmap Phase 1 item 4): live win/loss
            # record from real (demo/paper) trades, additive to the existing
            # static backtested `info` — doesn't touch or replace it.
            live = self._champion_confidence.get(symbol, regime or "ranging")
            live["status"] = self._champion_confidence.status(symbol, regime or "ranging")
            return {"status": "complete", "champion": info, "live_confidence": live} if info else \
                {"status": "complete", "champion": None, "live_confidence": live,
                 "note": "no regime-aware champion yet; run strategy.evolve"}
        if task == "strategy.backtest":
            md = self.data.get(symbol)
            series = md["series"] if md["status"] == "complete" else self.data.synthetic(symbol)
            regime = (analyze(series).get("regime") or {}).get("regime", "ranging")
            champ = self.evolution.champion(symbol, regime)
            if champ:
                def decide(c, h, l, **kwargs):
                    class _S:
                        pass
                    s = _S(); s.closes = c; s.highs = h; s.lows = l
                    return {"call": champ.call(s)}
            else:
                decide = lambda c, h, l, **kwargs: {"call": self._indicator_call(c, h, l)}
            return {"status": "complete", "backtest": self.backtester.run(series, decide),
                    "used_champion": champ is not None}
        if task == "cio.scout_cycle":
            symbols = ctx.get("symbols") or ([symbol] if symbol else [])
            if not isinstance(symbols, list) or not symbols:
                return {"status": "error", "message": "cio.scout_cycle requires a non-empty symbols list"}
            return self.cio.run_cio_tournament_cycle(
                symbols=[str(item).upper() for item in symbols if str(item).strip()],
                max_session_slots_override=ctx.get("max_session_slots"),
            )
        if task == "cio.status":
            return {"status": "complete", "cio": self.cio.status()}
        if task == "cio.counterfactual_replay":
            return self.cio.replay_pending_counterfactuals(
                max_records=int(ctx.get("max_records", 25)),
                invoke_shadow_runner_on_demand=bool(ctx.get("invoke_shadow_runner_on_demand", False)),
                shadow_only=bool(ctx.get("shadow_only", False)),
            )
        if task == "cio.atlas_forge_review":
            symbols = ctx.get("symbols")
            if isinstance(symbols, list):
                symbols = [str(item).upper() for item in symbols if str(item).strip()]
            elif symbol:
                symbols = [symbol.upper()]
            else:
                symbols = None
            return self.cio.run_atlas_forge_research_review(symbols=symbols)
        if task == "decision.ledger.summary":
            return {
                "status": "complete",
                "summary": self.decision_ledger.summary(window_sec=ctx.get("window_sec")),
            }
        if task == "trade.propose":
            propose_started = time.monotonic()
            # A proposal is an execution decision: require a valid live source.
            require_ctrader = str(ctx.get("_sender") or "").startswith("ctrader_demo")
            sender = str(ctx.get("_sender") or "")
            require_mt5 = sender in {"demo_trader", "live_trader", "mt5_demo"}
            sig = self.signal(symbol, allow_cache_fallback=False, require_ctrader=require_ctrader,
                              require_mt5=require_mt5)
            signal_elapsed = time.monotonic() - propose_started
            if signal_elapsed >= 5.0:
                log.warning("[%s] trade.propose signal phase took %.1fs", symbol, signal_elapsed)
            if sig["status"] != "complete":
                if hasattr(self, "decision_ledger") and self.decision_ledger is not None:
                    self.decision_ledger.expose_failure(
                        component="OracleAgent",
                        operation="trade.propose.signal",
                        error_type="MarketSignalError",
                        error_message=str(sig.get("message") or "signal incomplete"),
                        symbol=symbol,
                    )
                return sig
            s = sig["signal"]
            regime = str(sig.get("regime") or "ranging")
            streams = s.get("streams", {})
            news_stream = streams.get("news", {})
            social_stream = streams.get("social", {})
            if s["call"] == "hold":
                if hasattr(self, "decision_ledger") and self.decision_ledger is not None:
                    news_note = str(news_stream.get("note") or "")
                    if news_stream.get("evidence_state") == "degraded" and "no fresh, symbol-matched" not in news_note.lower():
                        self.decision_ledger.expose_failure(
                            component="Sentinel",
                            operation="news_signal",
                            error_type="DegradedNewsStream",
                            error_message=news_note or "Sentinel news stream degraded",
                            symbol=symbol,
                            severity="WARNING",
                        )
                    social_note = str(social_stream.get("note") or "")
                    if social_stream.get("evidence_state") == "degraded" and "no fresh, symbol-matched" not in social_note.lower():
                        self.decision_ledger.expose_failure(
                            component="Pulse",
                            operation="social_signal",
                            error_type="DegradedSocialStream",
                            error_message=social_note or "Pulse social stream degraded",
                            symbol=symbol,
                            severity="WARNING",
                        )
                    self.decision_ledger.record_trade_not_entered(
                        symbol=symbol,
                        direction="hold",
                        rejection_stage="signal_hold",
                        primary_reason="signal is hold",
                        reasons=["signal is hold"],
                        entry_confidence=float(s.get("confidence") or 0.0),
                        regime=regime,
                        hypothetical_entry_price=float(sig.get("last") or 0.0),
                        atr=float(sig.get("atr") or 0.0),
                    )
                return {"status": "error", "message": "signal is hold", "signal": s}

            # News Intelligence (Sentinel) + Social Risk (Pulse):
            # Both are first-class decision inputs in Oracle V2.
            risk_articles = list(news_stream.get("_risk_articles") or [])
            manip_flags = list(social_stream.get("_manipulation_flags") or [])
            news = NewsImpactClassifier().assess(risk_articles, symbol)
            social = SocialRiskClassifier().assess(manip_flags, symbol)

            atr = sig["_technicals"].get("atr_14") or (sig["last"] * 0.01)
            direction = "long" if s["call"] == "buy" else "short"
            sign = 1 if direction == "long" else -1
            hypothetical_stop = float(sig["last"] - sign * 2.0 * atr)
            hypothetical_target = float(sig["last"] + sign * 3.0 * atr)

            # Evaluate candidate through Oracle V2 Scout Sub-Agent & sync learned limits
            scout_eval = None
            if hasattr(self, "cio") and self.cio is not None:
                try:
                    self.cio.sync_learned_limits_to_risk_manager()
                    if self.scout_enabled:
                        scout_eval = self.cio.scout.evaluate_candidate(
                            symbol=symbol,
                            last_price=float(sig["last"]),
                            atr=float(atr),
                            technicals=sig.get("_technicals") or {},
                            fused_signal=s,
                            streams=streams,
                            stop_price=hypothetical_stop,
                            target_price=hypothetical_target,
                            using_evolved_champion=bool(sig.get("using_evolved_champion")),
                            learned_news_multipliers=self.cio.risk.learned_news_multipliers(),
                            learned_social_multipliers=self.cio.risk.learned_social_multipliers(),
                        )
                except Exception as exc:
                    log.warning("[%s] Scout evaluation error: %s", symbol, exc)

            # Strip private provider payloads before returning public trade.propose output
            news_stream.pop("_risk_articles", None)
            social_stream.pop("_manipulation_flags", None)
            effective_confidence = (
                scout_eval.effective_confidence
                if scout_eval is not None
                else (s["confidence"] * news.confidence_multiplier * social.confidence_multiplier)
            )
            if news.level != "none":
                log.info("[%s] news impact=%s conf %.3f -> %.3f: %s",
                         symbol, news.level, s["confidence"], effective_confidence, news.reason)
            if social.level != "none":
                log.info("[%s] social risk=%s: %s", symbol, social.level, social.reason)

            learned_floor = (
                scout_eval.learned_conviction_floor if scout_eval is not None else None
            )
            plan = self.risk.evaluate(
                symbol, direction, sig["last"], atr, effective_confidence,
                confidence_floor=learned_floor,
            )
            preserve_started = time.monotonic()
            self._preserve(symbol, sig)
            preserve_elapsed = time.monotonic() - preserve_started
            if preserve_elapsed >= 3.0:
                log.warning("[%s] trade.propose Chronicle preserve took %.1fs", symbol, preserve_elapsed)
            if not plan["approved"]:
                reasons = list(plan.get("reasons", []))
                shadow_candidate = None
                # Preserve a non-executable candidate only when the RL
                # concurrent-position limit is the sole rejection. The trader
                # may record it in its separate shadow book; this does not
                # approve it or relax any live risk gate.
                if reasons and all(str(reason).startswith("max positions (") for reason in reasons):
                    levels = self.risk.stop_target(float(sig["last"]), direction, float(atr))
                    shadow_candidate = {
                        "plan": {
                            "approved": False,
                            "symbol": symbol,
                            "direction": direction,
                            "entry": float(sig["last"]),
                            "stop": float(levels["stop"]),
                            "target": float(levels["target"]),
                            "size": float(self.risk.size_position(
                                float(sig["last"]), float(levels["stop"]), effective_confidence
                            )),
                        },
                        "signal": s,
                        "effective_confidence": effective_confidence,
                        "scout_score": scout_eval.scout_score if scout_eval else effective_confidence,
                        "learned_conviction_floor": (
                            scout_eval.learned_conviction_floor
                            if scout_eval else float(self.risk.confidence_floor)
                        ),
                        "atr": float(atr),
                        "regime": regime,
                        "_streams": s["streams"],
                    }
                self.trade_journal.log_rejection(
                    symbol, direction, effective_confidence, reasons)
                if hasattr(self, "decision_ledger") and self.decision_ledger is not None:
                    self.decision_ledger.record_trade_not_entered(
                        symbol=symbol,
                        direction=direction,
                        rejection_stage="risk_gate_rejected",
                        primary_reason=reasons[0] if reasons else "risk gate rejected",
                        reasons=reasons,
                        scout_score=scout_eval.scout_score if scout_eval else effective_confidence,
                        entry_confidence=effective_confidence,
                        learned_conviction_floor=(
                            scout_eval.learned_conviction_floor
                            if scout_eval else float(self.risk.confidence_floor)
                        ),
                        regime=regime,
                        news_impact=news.level,
                        news_reason=news.reason,
                        social_risk=social.level,
                        social_reason=social.reason,
                        hypothetical_entry_price=float(sig["last"]),
                        hypothetical_stop=float(plan.get("stop") or hypothetical_stop),
                        hypothetical_target=float(plan.get("target") or hypothetical_target),
                        atr=float(atr),
                        entry_streams=dict(s.get("streams") or {}),
                    )
                return {"status": "error", "message": "risk gate rejected", "risk": plan,
                        "news_impact": news.level, "news_reason": news.reason,
                        "social_risk": social.level, "social_reason": social.reason,
                        "scout_score": scout_eval.scout_score if scout_eval else effective_confidence,
                        "scout_enabled": self.scout_enabled,
                        "market_data_source": sig.get("market_data_source"),
                        "shadow_candidate": shadow_candidate}
            return {"status": "complete", "plan": plan, "signal": s,
                    "market_data_source": sig.get("market_data_source"),
                    "effective_confidence": effective_confidence,
                    "scout_score": scout_eval.scout_score if scout_eval else effective_confidence,
                    "scout_enabled": self.scout_enabled,
                    "learned_conviction_floor": (
                        scout_eval.learned_conviction_floor
                        if scout_eval else float(self.risk.confidence_floor)
                    ),
                    "scout_evaluation": scout_eval.to_dict() if scout_eval else None,
                    "using_evolved_champion": sig["using_evolved_champion"],
                    "news_impact": news.level, "news_reason": news.reason,
                    "social_risk": social.level, "social_reason": social.reason,
                    "atr": atr,
                    "_streams": s["streams"]}
        if task == "trade.execute":
            plan = ctx.get("plan")
            return self.risk.open_position(plan) if plan else \
                {"status": "error", "message": "no plan; run trade.propose"}
        if task == "fusion.learn":
            trade_won = ctx.get("trade_won")
            if not isinstance(trade_won, bool):
                return {"status": "error",
                        "message": "fusion.learn requires the realized trade_won boolean"}
            return {"status": "complete", **self.fusion.learn_from_outcome(
                symbol, ctx.get("streams", {}), ctx.get("realized_direction", 0),
                trade_won=trade_won)}
        if task == "risk.assess":
            return {"status": "complete", "risk": self.risk.evaluate(
                symbol, ctx.get("direction", "long"), ctx.get("entry", 0),
                ctx.get("atr", 0), ctx.get("confidence", 0))}
        if task == "portfolio.status":
            return {
                "status": "complete",
                "portfolio": self.risk.status(),
                "cio_portfolio": self.cio.portfolio.status(self.risk.portfolio) if hasattr(self, "cio") else {},
            }
        return {"status": "error", "message": f"Unknown task: {task}"}

    def _indicator_call(self, closes, highs, lows):
        from intelligence.technicals import analyze as _an
        class _S:
            pass
        s = _S(); s.closes = closes; s.highs = highs; s.lows = lows
        t = _an(s)
        if "error" in t:
            return "hold"
        d = self._signal_fusion._technical_signal(t)["direction"]
        return "buy" if d > 0.15 else "sell" if d < -0.15 else "hold"

    def _preserve(self, symbol, sig):
        if self.chronicle is None:
            return
        try:
            content = (f"Oracle {symbol} [{sig.get('regime')}]: {sig['signal']['call']} "
                       f"conf {sig['signal']['confidence']} "
                       f"({'evolved' if sig['using_evolved_champion'] else 'indicator'}).")
            self._chronicle_signal_queue.put_nowait((content, symbol, sig.get("regime", "?")))
            with self._chronicle_signal_worker_lock:
                if not self._chronicle_signal_worker_started:
                    worker = threading.Thread(
                        target=self._run_chronicle_signal_writer,
                        name="oracle-chronicle-signal-writer",
                        daemon=True,
                    )
                    worker.start()
                    self._chronicle_signal_worker_started = True
        except queue.Full:
            # The decision ledger remains the authoritative per-decision log.
            # Do not block a broker proposal or let optional recall memory stall scans.
            log.warning("Chronicle signal-memory queue full; decision ledger remains authoritative (%s)", symbol)
        except Exception:
            log.warning("Chronicle signal-memory enqueue failed for %s", symbol, exc_info=True)

    def _run_chronicle_signal_writer(self) -> None:
        while True:
            content, symbol, regime = self._chronicle_signal_queue.get()
            try:
                tags = ["oracle", symbol, regime]
                store_fn = getattr(self.chronicle, "store", None)
                if callable(store_fn):
                    store_fn(content=content, memory_type="episodic", domain="trading",
                             tags=tags, source="oracle")
                elif hasattr(self.chronicle, "act"):
                    self.chronicle.act("memory.store", {
                        "content": content, "pillar": "episodic", "domain": "trading",
                        "tags": tags, "_sender": "oracle",
                    })
            except Exception:
                log.warning("Chronicle signal-memory write failed for %s", symbol, exc_info=True)
            finally:
                self._chronicle_signal_queue.task_done()

    def get_status(self):
        base = super().get_status() if _HAS_SHARED else {"name": self.name}
        base["portfolio"] = self.risk.status()
        base["evolution"] = self.evolution.stats()
        base["scientific_lab"] = self.lab.stats()
        base["adaptive_fusion"] = self.fusion.stats()
        base["signal_fusion"] = {
            "sentinel_wired": self.sentinel is not None,
            "pulse_wired":    self.pulse is not None,
            "chronicle_wired": self.chronicle is not None,
        }
        if hasattr(self, "cio") and self.cio is not None:
            base["cio_v2"] = self.cio.status()
        return base

    def sentiment_for(self, symbol: str):
        signal = self.signal(symbol).get("signal", {})
        streams = signal.get("streams", {})
        (streams.get("news") or {}).pop("_risk_articles", None)
        (streams.get("social") or {}).pop("_manipulation_flags", None)
        return signal

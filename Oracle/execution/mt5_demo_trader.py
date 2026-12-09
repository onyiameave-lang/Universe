"""
Oracle.execution.mt5_demo_trader
================================
Demo / paper trading loop — identical signal pipeline to live_trader.py but
with 41 symbols (forex, crypto, indices, commodities) and MetaQuotes-Demo
broker symbol overrides pre-loaded.

The ONLY differences from live_trader.py:
  1. DEFAULT_SYMBOLS has 41 symbols instead of 8.
  2. MetaQuotes-Demo symbol overrides are pre-loaded and enabled only when
     connected to that specific server.
  3. Class is named DemoTrader (not LiveTrader).
  4. Log name is oracle.demo.
  5. Paper trading is forced ON by default (ORACLE_PAPER_TRADING=false still
     overrides if you explicitly want live execution on a demo account).

Same pipeline as live_trader.py:
  1. SIGNAL     Oracle produces an evidence-fused, evolved-strategy signal.
  2. RISK GATE  RiskManager sizes + gates the trade (nothing bypasses it).
  3. EXECUTE    MT5Broker submits a market order WITH broker-side stop + target.
  4. MONITOR    positions + account equity are polled; a session drawdown limit
                acts as a kill switch (close_all + stop).
  5. LEARN      realized outcomes feed Oracle's adaptive fusion.

Champion genomes: loaded from Oracle/benchmarks/ exactly as in live_trader.
Agent correlation: Sentinel (news), Pulse (social), Atlas (research) are all
  loaded and wired into OracleAgent for confidence boosting — same as live.

Run:
    python -m Oracle.execution.mt5_demo_trader           # from ecosystem root
    python -m Oracle.execution.mt5_demo_trader --symbols EURUSD GBPUSD
    python -m Oracle.execution.mt5_demo_trader --preset live   # same 8 as live_trader
    python -m Oracle.execution.mt5_demo_trader --evolve-first  # evolve then trade
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import os
import sys
import time
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parents[1]   # Oracle/
_ECO_ROOT  = _REPO_ROOT.parent                     # Universe/ (ecosystem root)
for p in (_REPO_ROOT, _ECO_ROOT):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from execution.mt5_broker import MT5Broker  # type: ignore
from execution.account_risk_state import AccountRiskState  # type: ignore
from execution.chronicle_position_log import (  # type: ignore  # FIX-DEDUP
    ChroniclePositionLog, adverse_slippage_price,
)
from execution.trade_manager import (  # type: ignore  # Continuous Trade Manager
    TradeManager, TradeManagerConfig, Position, MarketSnapshot, Direction, Action,
)
from execution.telegram_notifier import (  # type: ignore
    TelegramNotifier, RecentSignalCache, signal_only_enabled,
    format_entry_alert, format_execution_alert, format_position_alert,
)
try:
    from intelligence.news_impact import assess_news_impact  # type: ignore  # News Intelligence
    from intelligence.social_risk import assess_social_risk  # type: ignore  # Social Risk (Pulse)
    from intelligence.trade_learning import TradeLearningEngine  # type: ignore  # Demo Trade Learning
except ModuleNotFoundError as exc:
    if exc.name not in {"intelligence", "intelligence.news_impact", "intelligence.social_risk", "intelligence.trade_learning"}:
        raise
    from Oracle.intelligence.news_impact import assess_news_impact
    from Oracle.intelligence.social_risk import assess_social_risk
    from Oracle.intelligence.trade_learning import TradeLearningEngine
from Oracle.core.risk import Position as RiskPosition  # Portfolio Awareness sync (roadmap Phase 2 item 9)

log = logging.getLogger("oracle.demo")


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        log.warning("Invalid integer for %s=%r; using %d", name, raw, default)
        return default

# ── Continuous Trade Manager poll interval ───────────────────────────────────
_DEFAULT_MANAGE_INTERVAL = 15   # seconds; override with ORACLE_MANAGE_INTERVAL_SEC

# ── TRADER_ID: tags every Chronicle event so cross-script conflicts are visible ──
# Set TRADER_ID=demo_trader_1 in .env (or leave as default "demo_trader")
_TRADER_ID: str = os.getenv("TRADER_ID", "demo_trader")
_DASHBOARD_SNAPSHOT_PATH = _ECO_ROOT / "Oracle" / "memory" / "mt5_dashboard_snapshot.json"

# ── 41-symbol default watchlist ───────────────────────────────────────────────
DEFAULT_SYMBOLS: List[str] = [
    # Major forex
    "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD",
    # Minor forex
    "EURGBP", "EURJPY", "GBPJPY", "AUDJPY", "CADJPY", "CHFJPY",
    "EURAUD", "EURCAD", "EURCHF", "GBPAUD", "GBPCAD", "GBPCHF",
    "AUDCAD", "AUDCHF", "AUDNZD",
    # Commodities
    "XAUUSD", "XAGUSD", "USOIL", "UKOIL", "NATGAS",
    # Crypto
    "BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD", "BNBUSD", "ADAUSD",
    # Indices
    "US30", "US500", "NAS100", "GER40", "UK100", "JPN225", "AUS200",
]

# Same 8 symbols as live_trader.py (use --preset live)
_LIVE_PRESET: List[str] = [
    "EURUSD", "GBPUSD", "USDJPY", "AUDUSD",
    "XAUUSD", "USOIL",
    "NZDUSD", "EURGBP",
]

# ── ONE position per symbol cap ───────────────────────────────────────────────
MAX_POSITIONS_PER_SYMBOL: int = 1   # never stack more than this many positions per symbol

# ── MetaQuotes-Demo broker symbol overrides ───────────────────────────────────
# These are enabled only for the MetaQuotes-Demo server.
# MT5_BROKER_SYMBOL_MAP overrides them when set.
_DEMO_BROKER_MAP: Dict[str, str] = {
    # Crypto (MetaQuotes-Demo uses 'm' suffix)
    "BTCUSD":  "BTCUSDm",
    "ETHUSD":  "ETHUSDm",
    "SOLUSD":  "SOLUSDm",
    "XRPUSD":  "XRPUSDm",
    "BNBUSD":  "BNBUSDm",
    "ADAUSD":  "ADAUSDm",
    # Commodities
    "USOIL":   "XTIUSD",
    "UKOIL":   "XBRUSD",
    "NATGAS":  "XNGUSD",
    # Indices
    "NAS100":  "NAS100",   # same on MetaQuotes-Demo
    "US30":    "US30",
    "US500":   "US500",
    "GER40":   "GER40",
    "UK100":   "UK100",
    "JPN225":  "JPN225",
    "AUS200":  "AUS200",
}

# ── per-symbol oracle call timeout ────────────────────────────────────────────
_DEFAULT_SYMBOL_TIMEOUT = 60   # seconds; override with ORACLE_SYMBOL_TIMEOUT_SEC

CONFLICTING_MODULES = [
    "core", "agents", "intelligence", "memory", "research", "models", "training",
    "optimization", "communication", "infrastructure", "security", "api", "interfaces",
    "dashboard", "testing", "benchmarks", "simulations", "datasets", "documentation",
    "configs", "logs", "deployment", "plugins", "prompts", "tools", "constitutional",
    "execution", "registry"
]


def _unload_conflicting_modules():
    """Forcibly unload modules that cause namespace collisions between repositories."""
    modules_to_delete = []
    for mod_name in CONFLICTING_MODULES:
        for m in list(sys.modules.keys()):
            if m == mod_name or m.startswith(mod_name + '.'):
                modules_to_delete.append(m)
    for m in modules_to_delete:
        if m in sys.modules:
            del sys.modules[m]


def _load(folder, rel, cls, **kw):
    path_added = False
    try:
        root = _ECO_ROOT / folder
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
            path_added = True
        import importlib.util
        path = root / rel
        if not path.exists():
            return None
        spec = importlib.util.spec_from_file_location(f"{folder}_{cls}", path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)  # type: ignore
        inst = getattr(m, cls)(**kw)
        inst.start()
        return inst
    except Exception as exc:
        log.warning("load %s failed: %s", folder, exc)
        return None
    finally:
        if path_added:
            sys.path.pop(0)


def _call_with_timeout(fn, timeout_sec: float) -> Tuple[Any, bool]:
    """
    Call fn() in a daemon thread.  Returns (result, timed_out).
    If the thread doesn't finish within timeout_sec, returns (None, True).
    """
    result_box: List[Any] = [None]
    exc_box:    List[Optional[BaseException]] = [None]

    def _run():
        try:
            result_box[0] = fn()
        except Exception as e:
            exc_box[0] = e

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(timeout_sec)
    if t.is_alive():
        return None, True
    if exc_box[0] is not None:
        raise exc_box[0]
    return result_box[0], False


# ══════════════════════════════════════════════════════════════════════════════
#  SymbolMapper — Oracle canonical name → broker symbol name
# ══════════════════════════════════════════════════════════════════════════════

_FALLBACK_ALIASES: Dict[str, List[str]] = {
    "USOIL":   ["XTIUSD", "WTI", "WTIOIL", "CRUDEOIL", "OILCash", "USOIL.cash", "OIL"],
    "UKOIL":   ["XBRUSD", "BRENT", "BRENTOIL"],
    "XAUUSD":  ["XAUUSDm", "XAUUSD.", "GOLD", "GOLDm"],
    "XAGUSD":  ["XAGUSDm", "XAGUSD.", "SILVER"],
    "XPTUSD":  ["XPTUSDm", "PLATINUM"],
    "NATGAS":  ["XNGUSD", "NATGAS.", "NG", "NGas"],
    "BTCUSD":  ["BTCUSDm", "BTCUSD.", "BTC/USD", "BTCUSDT"],
    "ETHUSD":  ["ETHUSDm", "ETHUSD.", "ETH/USD", "ETHUSDT"],
    "SOLUSD":  ["SOLUSDm", "SOLUSD.", "SOL/USD"],
    "XRPUSD":  ["XRPUSDm", "XRPUSD.", "XRP/USD"],
    "BNBUSD":  ["BNBUSDm", "BNBUSD.", "BNB/USD"],
    "ADAUSD":  ["ADAUSDm", "ADAUSD.", "ADA/USD"],
    "LTCUSD":  ["LTCUSDm", "LTCUSD.", "LTC/USD"],
    "EURUSD":  ["EURUSDm", "EURUSD.", "EUR/USD"],
    "GBPUSD":  ["GBPUSDm", "GBPUSD.", "GBP/USD"],
    "USDJPY":  ["USDJPYm", "USDJPY.", "USD/JPY"],
    "AUDUSD":  ["AUDUSDm", "AUDUSD.", "AUD/USD"],
    "USDCAD":  ["USDCADm", "USDCAD.", "USD/CAD"],
    "USDCHF":  ["USDCHFm", "USDCHF.", "USD/CHF"],
    "NZDUSD":  ["NZDUSDm", "NZDUSD.", "NZD/USD"],
    "EURGBP":  ["EURGBPm", "EURGBP.", "EUR/GBP"],
    "EURJPY":  ["EURJPYm", "EURJPY.", "EUR/JPY"],
    "GBPJPY":  ["GBPJPYm", "GBPJPY.", "GBP/JPY"],
    "AUDJPY":  ["AUDJPYm", "AUDJPY.", "AUD/JPY"],
    "CADJPY":  ["CADJPYm", "CADJPY.", "CAD/JPY"],
    "CHFJPY":  ["CHFJPYm", "CHFJPY.", "CHF/JPY"],
    "EURAUD":  ["EURAUDm", "EURAUD.", "EUR/AUD"],
    "EURCAD":  ["EURCADm", "EURCAD.", "EUR/CAD"],
    "EURCHF":  ["EURCHFm", "EURCHF.", "EUR/CHF"],
    "GBPAUD":  ["GBPAUDm", "GBPAUD.", "GBP/AUD"],
    "GBPCAD":  ["GBPCADm", "GBPCAD.", "GBP/CAD"],
    "GBPCHF":  ["GBPCHFm", "GBPCHF.", "GBP/CHF"],
    "AUDCAD":  ["AUDCADm", "AUDCAD.", "AUD/CAD"],
    "AUDCHF":  ["AUDCHFm", "AUDCHF.", "AUD/CHF"],
    "AUDNZD":  ["AUDNZDm", "AUDNZD.", "AUD/NZD"],
    "US30":    ["US30.", "DJ30", "DJIA", "WallSt30"],
    "US500":   ["US500.", "SPX500", "SP500"],
    "NAS100":  ["NAS100.", "NASDAQ", "NDX100"],
    "GER40":   ["GER40.", "DAX40", "GER30", "DAX"],
    "UK100":   ["UK100.", "FTSE100", "FTSE"],
    "JPN225":  ["JPN225.", "NIKKEI", "JP225"],
    "AUS200":  ["AUS200.", "ASX200"],
}


class SymbolMapper:
    def __init__(self, demo_overrides: Optional[Dict[str, str]] = None):
        self._map: Dict[str, str] = {}
        self._broker_symbols: List[str] = []
        self._env_overrides: Dict[str, str] = self._parse_env_overrides()
        # Connected callers should configure aliases for their verified server
        # before building the map.
        self._demo_overrides: Dict[str, str] = {
            k.upper(): v for k, v in (
                _DEMO_BROKER_MAP if demo_overrides is None else demo_overrides
            ).items()
        }

    def configure_for_server(self, server: str) -> None:
        self._demo_overrides = (
            {k.upper(): v for k, v in _DEMO_BROKER_MAP.items()}
            if server.strip().casefold() == "metaquotes-demo"
            else {}
        )

    def fallback_broker_symbols(self, oracle_symbols: List[str]) -> List[str]:
        configured_overrides = dict(self._demo_overrides)
        configured_overrides.update(self._env_overrides)
        canonical_symbols = [symbol.upper() for symbol in oracle_symbols]
        return [
            symbol for symbol in canonical_symbols
            if symbol not in configured_overrides
        ] + [
            configured_overrides[symbol]
            for symbol in canonical_symbols
            if symbol in configured_overrides
        ]

    @staticmethod
    def _parse_env_overrides() -> Dict[str, str]:
        # BROKER_SYMBOL_MAP is shared with the cTrader adapter. Keep MT5's
        # aliases isolated so cTrader-only symbols cannot leak into MT5.
        raw = os.getenv("MT5_BROKER_SYMBOL_MAP", "").strip()
        result: Dict[str, str] = {}
        if not raw:
            return result
        for pair in raw.split(","):
            pair = pair.strip()
            if ":" not in pair:
                continue
            k, v = pair.split(":", 1)
            k, v = k.strip().upper(), v.strip()
            if k and v:
                result[k] = v
        return result

    def build(self, broker_symbols: List[str], oracle_symbols: List[str]) -> None:
        self._broker_symbols = [s.upper() for s in broker_symbols]
        broker_set = set(self._broker_symbols)
        broker_orig: Dict[str, str] = {s.upper(): s for s in broker_symbols}
        self._map.clear()
        for canon in oracle_symbols:
            canon_up = canon.upper()
            resolved = self._resolve_one(canon_up, broker_set, broker_orig)
            if resolved:
                self._map[canon_up] = resolved

    def _resolve_one(self, canon: str, broker_set: set,
                     broker_orig: Dict[str, str]) -> Optional[str]:
        # 1. Env-var override (highest priority)
        if canon in self._env_overrides:
            candidate = self._env_overrides[canon].upper()
            if candidate in broker_set:
                return broker_orig[candidate]

        # 2. MetaQuotes-Demo pre-loaded overrides
        if canon in self._demo_overrides:
            candidate = self._demo_overrides[canon].upper()
            if candidate in broker_set:
                return broker_orig[candidate]
            # A configured demo product takes precedence over a same-named
            # canonical symbol so risk specs come from the broker instrument.

        # 3. Exact match
        if canon in broker_set:
            return broker_orig[canon]

        # 4. Hardcoded fallback aliases
        for alias in _FALLBACK_ALIASES.get(canon, []):
            if alias.upper() in broker_set:
                return broker_orig[alias.upper()]

        # 5/6/7. Fuzzy matching (quality-gated)
        def _quality_prefix(bsym: str) -> bool:
            return len(bsym) >= 4 and bsym.startswith(canon)

        def _quality_root(bsym: str) -> bool:
            return len(bsym) >= 5 and canon.startswith(bsym)

        for bsym in broker_set:
            if _quality_prefix(bsym) and len(bsym) <= len(canon) + 4:
                return broker_orig[bsym]

        for bsym in broker_set:
            if _quality_root(bsym):
                return broker_orig[bsym]

        for bsym in broker_set:
            if len(bsym) >= 4 and canon in bsym and len(bsym) <= len(canon) + 6:
                return broker_orig[bsym]

        return None

    def translate(self, oracle_symbol: str) -> Optional[str]:
        return self._map.get(oracle_symbol.upper())

    def is_mapped(self, oracle_symbol: str) -> bool:
        return oracle_symbol.upper() in self._map

    def log_map(self, oracle_symbols: List[str]) -> None:
        print("\n── Broker Symbol Map ──────────────────────────────────────────")
        for canon in oracle_symbols:
            broker = self._map.get(canon.upper())
            if broker:
                src = "env" if canon.upper() in self._env_overrides else \
                      "demo" if canon.upper() in self._demo_overrides else "auto"
                same = " (same)" if broker.upper() == canon.upper() else ""
                print(f"  {canon:12s} → {broker}{same}  [{src}]")
            else:
                print(f"  {canon:12s} → *** UNMAPPED — will be skipped ***")
        print("───────────────────────────────────────────────────────────────\n")

    @property
    def unmapped(self) -> List[str]:
        return [s for s in self._map if self._map[s] is None]


# ══════════════════════════════════════════════════════════════════════════════
#  DemoTrader  (identical pipeline to LiveTrader — 41 symbols, paper by default)
# ══════════════════════════════════════════════════════════════════════════════

class DemoTrader:
    def __init__(self, symbols: List[str], interval_sec: int = 300,
                 session_max_loss_pct: float = 0.05, max_trades: Optional[int] = None,
                 confirm_live: bool = False):
        self.symbols   = [s.upper() for s in symbols]
        self.interval  = interval_sec
        self.session_max_loss_pct = session_max_loss_pct
        self.max_trades   = max_trades if max_trades is not None else _env_int(
            "ORACLE_MAX_TRADES_PER_SESSION", 10)
        self.confirm_live = confirm_live
        self.signal_only = signal_only_enabled("ORACLE_MT5_SIGNAL_ONLY")
        self.telegram = TelegramNotifier()
        self._recent_signals = RecentSignalCache()
        if self.signal_only and not self.telegram.enabled:
            log.warning("Signal-only mode is ON, but Telegram credentials are missing; "
                        "approved signals will be printed locally only")
        self.broker = MT5Broker()
        self._trades_this_session = 0
        self._start_equity: Optional[float] = None
        self._risk_day_key = time.strftime("%Y-%m-%d", time.gmtime())
        self._risk_day_start_equity: Optional[float] = None
        self._account_risk_state: Optional[AccountRiskState] = None
        self._dashboard_history_last_refresh = 0.0
        self._dashboard_closed_trades: List[Dict[str, Any]] = []
        self._open_context: Dict[str, Dict] = {}

        self._symbol_timeout: float = float(
            os.getenv("ORACLE_SYMBOL_TIMEOUT_SEC", str(_DEFAULT_SYMBOL_TIMEOUT))
        )

        _ks_ttl = float(os.getenv("KILL_SWITCH_EQUITY_CACHE_SEC", "60"))
        self._ks_equity_ttl:   float = _ks_ttl
        self._ks_equity_cache: Optional[float] = None
        self._ks_equity_ts:    float = 0.0
        self._ks_fired: bool = False
        self._ks_check_unavailable: bool = False

        self._sym_mapper = SymbolMapper()

        # ── Continuous Trade Manager ─────────────────────────────────────
        self._trade_manager = TradeManager(TradeManagerConfig())
        self._trade_learning = TradeLearningEngine()  # Demo Trade Learning (roadmap Phase 1 item 3)
        self._managed_positions: Dict[str, Position] = {}
        self._manage_interval: float = float(
            os.getenv("ORACLE_MANAGE_INTERVAL_SEC", str(_DEFAULT_MANAGE_INTERVAL))
        )
        self._manage_lock = threading.Lock()
        self._manage_stop_event = threading.Event()
        self._manage_thread: Optional[threading.Thread] = None

        # Boot Oracle + evidence peers (same as live_trader)
        _unload_conflicting_modules()
        self.chronicle = _load("Chronicle", "agents/chronicle_agent.py", "ChronicleAgent",
                               storage_dir=str(_ECO_ROOT / "Chronicle" / "memory" / "store"))
        _unload_conflicting_modules()
        self.sentinel = _load("Sentinel", "agents/sentinel_agent.py", "SentinelAgent",
                              chronicle_client=self.chronicle)
        _unload_conflicting_modules()
        self.pulse = _load("Pulse", "agents/pulse_agent.py", "PulseAgent",
                           chronicle_client=self.chronicle)
        _unload_conflicting_modules()
        self.atlas = _load("Atlas", "agents/research_agent.py", "AtlasAgent")
        _unload_conflicting_modules()
        from agents.oracle_agent import OracleAgent  # type: ignore
        self.oracle = OracleAgent(
            chronicle_client=self.chronicle,
            sentinel_client=self.sentinel,
            pulse_client=self.pulse,
            atlas_client=self.atlas,
        )
        self.oracle._mt5_execution_broker = self.broker
        self.oracle.start()
        self._trade_learning.confidence = self.oracle._champion_confidence

        # FIX-DEDUP: Chronicle position log — cross-script duplicate prevention
        self._pos_log = ChroniclePositionLog(
            chronicle_agent=self.chronicle,
            trader_id=_TRADER_ID,
        )
        log.info("DemoTrader: TRADER_ID=%r", _TRADER_ID)

    # ── connection ────────────────────────────────────────────────────────────

    def connect(self) -> Dict[str, Any]:
        status = self.broker.connect()
        if status.get("connected"):
            self._start_equity = status.get("equity") or status.get("balance")
            if isinstance(self._start_equity, (int, float)) and math.isfinite(float(self._start_equity)) and self._start_equity > 0:
                self._ks_equity_cache = float(self._start_equity)
                self._ks_equity_ts = time.time()
                try:
                    self._account_risk_state = AccountRiskState({
                        "broker": "mt5", "login": status.get("login"),
                        "server": status.get("server"), "account_type": status.get("account_type"),
                        "currency": status.get("currency"),
                    })
                    risk_state = self._account_risk_state.load_or_initialize(self._start_equity)
                    self._risk_day_key = risk_state["utc_day"]
                    self._risk_day_start_equity = risk_state["day_start_equity"]
                    self._start_equity = risk_state["day_start_equity"]
                    self._ks_fired = risk_state["kill_switch_latched"]
                except Exception as exc:
                    self._ks_check_unavailable = True
                    self._start_equity = None
                    log.error("Cannot restore MT5 account risk guard state; entries are blocked: %s",
                              type(exc).__name__)
            log.info("Connected: %s account, equity %.2f %s", status["account_type"],
                     self._start_equity or 0, status.get("currency", ""))
            self._build_symbol_map()
            self._persist_dashboard_snapshot(refresh_history=True)
        else:
            log.warning("MT5 not connected: %s", status.get("reason"))
            self._build_symbol_map(broker_symbols=[])
        return status

    def _persist_dashboard_snapshot(self, *, refresh_history: bool = False) -> None:
        """Persist account and position facts only from a connected MT5 demo account."""
        if self.broker.paper:
            return
        account = self.broker.account()
        if (account.get("connected") is not True or account.get("account_type") != "demo"
                or not isinstance(account.get("balance"), (int, float))
                or not isinstance(account.get("equity"), (int, float))
                or account.get("balance", 0) <= 0):
            return
        mt5_api = getattr(self.broker, "_mt5", None)
        if mt5_api is None:
            return
        try:
            raw_positions = mt5_api.positions_get()
        except Exception:
            raw_positions = None
        if raw_positions is None:
            log.warning("MT5 positions query failed; retaining the last dashboard snapshot")
            return
        now = time.time()
        if refresh_history or now - self._dashboard_history_last_refresh >= 900:
            self._dashboard_closed_trades = self.broker.get_closed_deals(lookback_days=90)
            self._dashboard_history_last_refresh = now
        positions = self.broker.positions() or []
        safe_positions = []
        for position in positions:
            if not isinstance(position, dict):
                continue
            safe_positions.append({
                "ticket": position.get("ticket"),
                "symbol": str(position.get("symbol") or "").upper(),
                "direction": str(position.get("type") or "unknown").upper(),
                "volume": position.get("volume"),
                "entry_price": position.get("price_open"),
                "current_price": position.get("price_current"),
                "stop_loss": position.get("sl"),
                "take_profit": position.get("tp"),
                "floating_pnl": position.get("profit"),
            })
        snapshot = {
            "schema": "oracle.mt5_dashboard_snapshot.v1",
            "source": "authenticated_mt5_terminal",
            "account_type": "demo",
            "account_info_available": True,
            "connected": True,
            "login": account.get("login"),
            "server": account.get("server"),
            "balance": float(account["balance"]),
            "equity": float(account["equity"]),
            "currency": str(account.get("currency") or "").upper(),
            "account_updated_at_unix": now,
            "positions": safe_positions,
            "positions_updated_at_unix": now,
            "history_status": "complete",
            "history_lookback_days": 90,
            "history_updated_at_unix": self._dashboard_history_last_refresh,
            "closed_trades": self._dashboard_closed_trades,
            "snapshot_written_at_unix": now,
        }
        try:
            _DASHBOARD_SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = _DASHBOARD_SNAPSHOT_PATH.with_suffix(
                _DASHBOARD_SNAPSHOT_PATH.suffix + f".{os.getpid()}.tmp")
            tmp_path.write_text(json.dumps(snapshot, allow_nan=False), encoding="utf-8")
            os.replace(tmp_path, _DASHBOARD_SNAPSHOT_PATH)
        except (OSError, TypeError, ValueError) as exc:
            log.warning("Could not persist verified MT5 dashboard snapshot: %s", type(exc).__name__)

    def _build_symbol_map(self, broker_symbols: Optional[List[str]] = None) -> None:
        server = str(getattr(self.broker.status, "server", "") or "").strip()
        self._sym_mapper.configure_for_server(server)
        is_metaquotes_demo = server.casefold() == "metaquotes-demo"

        if broker_symbols is None:
            try:
                raw = self.broker.symbols()
                broker_symbols = raw if isinstance(raw, list) else []
            except Exception as exc:
                log.warning("Could not fetch broker symbol list: %s", exc)
                broker_symbols = []

        if not broker_symbols:
            log.warning(
                "Broker returned 0 symbols — using canonical names%s",
                " and MetaQuotes-Demo aliases" if is_metaquotes_demo else "",
            )
            # Do not fabricate unrelated broker symbols for other MT5 servers.
            # This keeps a missing catalogue from turning USOIL into XTIUSD.
            broker_symbols = self._sym_mapper.fallback_broker_symbols(self.symbols)

        self._sym_mapper.build(broker_symbols, self.symbols)
        self._sym_mapper.log_map(self.symbols)

    # ── position helpers ──────────────────────────────────────────────────────

    def _get_open_position(self, broker_sym: str) -> Optional[Dict]:
        """
        Return the first open position for *broker_sym*, or None.

        FIX-DEDUP: Now uses broker.get_positions_by_symbol() which ALWAYS
        queries MT5 directly — this catches positions opened by the OTHER
        script (live_trader) that aren't in our internal tracking dict.

        If a position is found that isn't in our _open_context, we adopt it
        (add it to broker's paper state if in paper mode) so it gets managed
        rather than duplicated.
        """
        try:
            # FIX-DEDUP: query MT5 directly, not just internal paper state
            positions = (self.broker.observed_positions_by_symbol(broker_sym)
                         if self.signal_only else
                         self.broker.get_positions_by_symbol(broker_sym))
        except Exception as exc:
            log.warning("Could not fetch positions for %s: %s", broker_sym, exc)
            # Fallback to old method
            try:
                positions = self.broker.positions()
                prefix = broker_sym[:6].upper()
                positions = [p for p in positions
                             if p.get("symbol", "").upper().startswith(prefix)]
            except Exception:
                return None

        if not positions:
            return None

        pos = positions[0]

        # FIX-DEDUP: adopt orphaned positions (opened by the other script)
        ticket = pos.get("ticket")
        if ticket is not None:
            self.broker.adopt_position(pos)   # no-op in live mode; updates paper dict

        return pos

    # ── Continuous Trade Manager ─────────────────────────────────────────────

    def _register_position(self, symbol: str, direction: str, entry_price: float,
                            stop: float, target: float, confidence: float,
                            size: float = 0.0, news_level: str = "none", news_reason: str = "",
                            social_level: str = "none", social_reason: str = "") -> None:
        try:
            sig = self.oracle.act("trade.signal", {"symbol": symbol, "_sender": "demo_trader"})
            entry_regime = (sig or {}).get("regime") or "ranging"
            entry_atr = (sig or {}).get("atr")
        except Exception as exc:
            log.warning("[%s] could not fetch entry regime, defaulting to 'ranging': %s",
                        symbol, exc)
            entry_regime = "ranging"
            entry_atr = None

        entry_streams = dict(self._open_context.get(symbol, {}) or {})

        entry_term_evidence = {"bullish": [], "bearish": []}
        try:
            news = self.sentinel.act("news.credibility", {"topics": [symbol], "_sender": "demo_trader"}) \
                if self.sentinel else None
            for a in (news or {}).get("articles", []):
                mt = a.get("matched_terms") or {}
                entry_term_evidence["bullish"].extend(mt.get("bullish", []))
                entry_term_evidence["bearish"].extend(mt.get("bearish", []))
        except Exception as exc:
            log.warning("[%s] could not capture entry term evidence: %s", symbol, exc)

        dir_norm = Direction.BUY if direction in ("long", "buy") else Direction.SELL
        with self._manage_lock:
            self._managed_positions[symbol] = Position(
                symbol=symbol, direction=dir_norm, entry_price=entry_price,
                initial_stop=stop, initial_target=target,
                entry_confidence=confidence, entry_regime=entry_regime,
                entry_streams=entry_streams, entry_atr=entry_atr,
                entry_term_evidence=entry_term_evidence,
            )
            self._managed_positions[symbol].journal_id = self.oracle.trade_journal.log_entry(
                symbol, direction, confidence, entry_regime,
                news_level, news_reason, social_level, social_reason,
                entry_streams, size)

        risk_direction = "long" if dir_norm == Direction.BUY else "short"
        self.oracle.risk.portfolio.remove_by_symbol(symbol)
        self.oracle.risk.portfolio.positions.append(
            RiskPosition(symbol, risk_direction, size, entry_price, stop, target))

        log.info("[%s] registered with Continuous Trade Manager: dir=%s entry=%.5f "
                 "stop=%.5f target=%.5f conf=%.3f regime=%s",
                 symbol, dir_norm.value, entry_price, stop, target, confidence, entry_regime)

    def _poll_managed_positions(self) -> None:
        with self._manage_lock:
            symbols = list(self._managed_positions.keys())

        for symbol in symbols:
            with self._manage_lock:
                pos = self._managed_positions.get(symbol)
            if pos is None:
                continue

            broker_sym = self._sym_mapper.translate(symbol) or symbol
            live_pos = self._get_open_position(broker_sym)
            if live_pos is None:
                log.info("[%s] no longer open at broker — deregistering from "
                         "Continuous Trade Manager", symbol)
                try:
                    outcome = self._trade_learning.record_close_once(
                        f"{symbol}:{pos.entry_time}:broker-close",
                        self.oracle, pos, exit_price=pos.last_price,
                        exit_confidence=pos.last_confidence, exit_regime=pos.last_regime,
                        exit_reason="closed at broker (SL/TP hit or manual close)")
                    if outcome is not None:
                        if outcome.won:
                            self.oracle.risk.portfolio.record_win(symbol)
                        else:
                            self.oracle.risk.portfolio.record_loss(symbol)
                except Exception as exc:
                    log.warning("[%s] Demo Trade Learning failed on native close: %s", symbol, exc)
                self.oracle.risk.portfolio.remove_by_symbol(symbol)
                with self._manage_lock:
                    self._managed_positions.pop(symbol, None)
                continue

            try:
                sig = self.oracle.act("trade.signal", {"symbol": symbol, "_sender": "demo_trader"})
            except Exception as exc:
                log.warning("[%s] Continuous Trade Manager: could not fetch snapshot: %s",
                            symbol, exc)
                continue
            if (sig or {}).get("status") != "complete":
                continue

            price = sig.get("last")
            confidence = (sig.get("signal") or {}).get("confidence", 0.0)
            regime = sig.get("regime") or pos.entry_regime
            current_atr = sig.get("atr")
            if price is None:
                continue

            news_assessment = assess_news_impact(self.sentinel, symbol, cache_only=True)
            if news_assessment.level != "none":
                log.info("[%s] news impact: %s — %s", symbol, news_assessment.level,
                         news_assessment.reason)
            social_assessment = assess_social_risk(self.pulse, symbol, cache_only=True)
            if social_assessment.level != "none":
                log.info("[%s] social risk: %s — %s", symbol, social_assessment.level,
                         social_assessment.reason)
            snap = MarketSnapshot(price=float(price), confidence=float(confidence), regime=regime,
                                   news_impact=news_assessment.level,
                                   social_risk=social_assessment.level,
                                   atr=current_atr)
            observed_stop = float(live_pos.get("sl") or 0.0)
            if observed_stop > 0 and abs(observed_stop - pos.initial_stop) > 1e-10:
                # Pick up a stop change the user applied manually in MT5.
                pos.current_stop = observed_stop
            prior_stop = pos.current_stop
            decision = self._trade_manager.evaluate(pos, snap)

            pos_id = live_pos.get("ticket") or live_pos.get("id")
            if self.signal_only:
                # Keep the actual baseline until the user applies a suggested
                # stop change manually.
                if decision.action == Action.TIGHTEN_STOP:
                    pos.current_stop = prior_stop
                if decision.action == Action.TIGHTEN_STOP:
                    try:
                        digits = int(self.broker._mt5.symbol_info(broker_sym).digits)
                        precision = max(0, digits - 1)
                    except Exception:
                        precision = 3
                    stop_key = format(float(decision.new_stop or 0.0), f".{precision}f")
                    self.telegram.send(
                        format_position_alert(symbol, pos_id, "tighten_stop", decision,
                                               pos.initial_stop, pos.initial_target),
                        f"position:{pos_id}:tighten:{stop_key}",
                    )
                elif decision.action == Action.CLOSE:
                    self.telegram.send(
                        format_position_alert(symbol, pos_id, "close", decision,
                                               pos.initial_stop, pos.initial_target),
                        f"position:{pos_id}:close",
                    )
                # In signal-only mode the manager is advisory. Do not call any
                # broker method that could modify or close this position.
                continue

            if decision.action == Action.HOLD:
                log.debug("[%s] CTM hold: %s", symbol, decision.reason)
                if decision.reason != pos.last_journaled_hold_reason:
                    self.oracle.trade_journal.log_hold(
                        symbol, decision.reason, decision.current_confidence, decision.current_regime)
                    pos.last_journaled_hold_reason = decision.reason
                continue

            if decision.action == Action.TIGHTEN_STOP:
                log.info("[%s] CTM tighten stop #%s -> %.5f: %s",
                         symbol, pos_id, decision.new_stop, decision.reason)
                print(f"[{symbol}→{broker_sym}] CTM TIGHTEN #{pos_id} "
                      f"stop->{decision.new_stop:.5f}  {decision.reason}")
                try:
                    mod = self.broker.modify_position(pos_id, stop_loss=decision.new_stop)
                    if mod.get("status") == "modified":
                        self._pos_log.log_modified(symbol, broker_sym, pos_id,
                                                    sl=decision.new_stop or 0.0,
                                                    tp=pos.initial_target)
                except Exception as exc:
                    log.warning("[%s] CTM: failed to modify stop for #%s: %s",
                                symbol, pos_id, exc)

            elif decision.action == Action.CLOSE:
                log.info("[%s] CTM close #%s: %s", symbol, pos_id, decision.reason)
                print(f"[{symbol}→{broker_sym}] CTM CLOSE #{pos_id}  {decision.reason}")
                try:
                    close_result = self.broker.close_position(pos_id)
                    if close_result.get("status") == "closed":
                        self._pos_log.log_closed(symbol, broker_sym, pos_id,
                                                  reason=decision.reason)
                        try:
                            outcome = self._trade_learning.record_close_once(
                                f"{symbol}:{pos_id}:manager-close",
                                self.oracle, pos, exit_price=snap.price,
                                exit_confidence=snap.confidence, exit_regime=snap.regime,
                                exit_reason=decision.reason)
                            if outcome is not None:
                                if outcome.won:
                                    self.oracle.risk.portfolio.record_win(symbol)
                                else:
                                    self.oracle.risk.portfolio.record_loss(symbol)
                        except Exception as exc:
                            log.warning("[%s] Demo Trade Learning failed on CTM close: %s",
                                        symbol, exc)
                        self.oracle.risk.portfolio.remove_by_symbol(symbol)
                        with self._manage_lock:
                            self._managed_positions.pop(symbol, None)
                except Exception as exc:
                    log.warning("[%s] CTM: failed to close #%s: %s", symbol, pos_id, exc)

    def _manage_loop(self) -> None:
        log.info("Continuous Trade Manager thread started (interval=%.0fs)",
                 self._manage_interval)
        while not self._manage_stop_event.is_set():
            try:
                self._poll_managed_positions()
                self._persist_dashboard_snapshot()
            except Exception as exc:
                log.warning("Continuous Trade Manager poll error: %s", exc)
            self._manage_stop_event.wait(self._manage_interval)
        log.info("Continuous Trade Manager thread stopped")

    def start_trade_manager(self) -> None:
        if self._manage_thread is not None and self._manage_thread.is_alive():
            return
        self._manage_stop_event.clear()
        self._manage_thread = threading.Thread(
            target=self._manage_loop, name="ctm-poll", daemon=True)
        self._manage_thread.start()

    def stop_trade_manager(self) -> None:
        self._manage_stop_event.set()
        if self._manage_thread is not None:
            self._manage_thread.join(timeout=5)

    # ── the loop ──────────────────────────────────────────────────────────────

    def run(self, cycles: Optional[int] = None) -> None:
        status = self.connect()
        if (os.getenv("ORACLE_REQUIRE_DEMO_ACCOUNT", "false").strip().lower() in ("1", "true", "yes")
                and status.get("connected") and status.get("account_type") != "demo"):
            message = ("Oracle demo launch refused: the connected MT5 account was not verified as a demo "
                       f"account (type={status.get('account_type')!r}).")
            log.error(message)
            print(message)
            self.shutdown()
            return
        if not status.get("connected"):
            print("Cannot start trading:", status.get("reason"))
            print("Oracle will still compute signals; execution is disabled until MT5 connects.")
        print(f"\nDemo trader started. Symbols={self.symbols} interval={self.interval}s")
        print(f"Account: {status.get('account_type')} | paper={self.broker.paper} "
              f"| allow_live={self.broker.allow_live} | signal_only={self.signal_only}")
        print(f"Symbol timeout: {self._symbol_timeout}s | max open positions: {self.max_trades}")
        print(f"Continuous Trade Manager: polling every {self._manage_interval:.0f}s "
              f"(independent of the {self.interval}s scan cycle)")
        print("Press Ctrl+C to stop.\n")

        self.start_trade_manager()

        cycle = 0
        try:
            while cycles is None or cycle < cycles:
                cycle += 1
                cycle_label = f"{cycle}/{cycles}" if cycles else str(cycle)
                print(f"\n{'─'*56}")
                print(f"  Cycle {cycle_label} — scanning {len(self.symbols)} symbols")
                print(f"{'─'*56}")

                summary = self._tick()

                print(
                    f"\nCycle {cycle_label} done — scanned {summary['scanned']} symbols | "
                    f"{summary['signals']} signal(s) | {summary['trades']} trade(s) | {summary['holds']} hold | "
                    f"{summary['rejects']} reject | {summary['errors']} error | "
                    f"{summary['timeouts']} timeout | {summary['unmapped']} unmapped | "
                    f"{summary['managed']} managed"
                )

                if summary["kill_switch"] or self._kill_switch_check():
                    if self.signal_only:
                        print("KILL SWITCH: session loss limit hit. Stopping signal scans; "
                              "Oracle will not close positions in signal-only mode.")
                        self.telegram.send(
                            "Oracle risk kill switch reached the session loss limit. "
                            "Signal scans are stopping. Review your open positions and "
                            "manage them manually; Oracle has not closed them.",
                            "risk:session-kill-switch",
                        )
                    else:
                        print("KILL SWITCH: session loss limit hit. Flattening + stopping.")
                        print(self.broker.close_all())
                    break

                if cycles is None or cycle < cycles:
                    print(f"Sleeping {self.interval}s until next cycle…")
                    time.sleep(self.interval)

        except KeyboardInterrupt:
            print("\nStopped by user.")
        finally:
            self._learn_from_closed()
            self.shutdown()

    # ── per-cycle tick ────────────────────────────────────────────────────────

    def _tick(self) -> Dict[str, int]:
        """
        FIX-POS: Before opening any new position, check if one already exists
        for that symbol.  If yes → re-analyse and manage (hold/modify/close).
        If no → proceed with normal entry logic.
        MAX_POSITIONS_PER_SYMBOL = 1 is enforced.

        FIX-DEDUP: Before opening, also query Chronicle to check if the OTHER
        script (live_trader) has already opened a position for this symbol.
        After a successful fill, log the opened event to Chronicle.
        """
        summary = dict(scanned=0, trades=0, signals=0, holds=0, rejects=0,
                       errors=0, timeouts=0, unmapped=0, managed=0,
                       kill_switch=False)
        approved_candidates: List[Tuple[str, str, Dict[str, Any]]] = []

        for symbol in self.symbols:
            if self._kill_switch_check():
                summary["kill_switch"] = True
                return summary
            if self._ks_check_unavailable:
                summary["errors"] += 1
                log.warning("Skipping new entries because fresh MT5 account equity is unavailable")
                return summary

            broker_sym = self._sym_mapper.translate(symbol)
            if broker_sym is None:
                log.warning("[%s] UNMAPPED — no matching broker symbol found; skipping", symbol)
                print(f"[{symbol}] UNMAPPED  (add MT5_BROKER_SYMBOL_MAP={symbol}:<broker_name> to .env)")
                summary["unmapped"] += 1
                continue

            summary["scanned"] += 1

            # ── FIX-POS: check for existing position FIRST ────────────────────
            # The Continuous Trade Manager (background thread) owns
            # monitoring/trailing/closing for any registered position. The
            # slow full-symbol scan just avoids opening a duplicate entry.
            existing_pos = self._get_open_position(broker_sym)
            if not getattr(self.broker, "_positions_last_refresh_ok", False):
                summary["errors"] += 1
                log.error("[%s] MT5 position reconciliation unavailable; stopping scan before new orders",
                          symbol)
                return summary
            if existing_pos is not None:
                summary["managed"] += 1
                summary["holds"] += 1
                if symbol not in self._managed_positions:
                    log.info("[%s] found pre-existing position not tracked by "
                             "Continuous Trade Manager — backfilling registration",
                             symbol)
                    entry_price = existing_pos.get("price_open") or existing_pos.get("price") or 0.0
                    direction = "long" if str(existing_pos.get("type", "")).lower() == "buy" else "short"
                    recent = self._recent_signals.match(symbol, direction, existing_pos.get("time"))
                    if recent:
                        self._open_context[symbol] = recent.get("streams") or {}
                        sl = float(recent["plan"].get("stop") or 0.0)
                        tp = float(recent["plan"].get("target") or 0.0)
                        confidence = float(recent.get("effective_confidence", 0.5))
                    else:
                        sl = float(existing_pos.get("sl") or 0.0)
                        tp = float(existing_pos.get("tp") or 0.0)
                        confidence = 0.5
                    if self.signal_only and (sl <= 0 or tp <= 0):
                        self.telegram.send(
                            f"Oracle found {symbol} position #{existing_pos.get('ticket')}, "
                            "but cannot safely monitor it: no matching recent Oracle signal "
                            "and the position is missing a stop loss or take profit. Add both "
                            "levels in MT5 or wait for a matching Oracle signal. No changes were made.",
                            f"position:{existing_pos.get('ticket')}:missing-baseline",
                        )
                        log.warning("[%s] signal-only monitoring skipped: position lacks a "
                                    "matching signal or complete broker SL/TP", symbol)
                        continue
                    if not self.signal_only:
                        sl = sl or (entry_price * (0.995 if direction == "long" else 1.005))
                        tp = tp or (entry_price * (1.01 if direction == "long" else 0.99))
                    self._register_position(symbol, direction, entry_price=entry_price,
                                             stop=sl, target=tp, confidence=confidence,
                                             size=existing_pos.get("volume", 0.0))
                log.debug("[%s] position already open — Continuous Trade Manager "
                          "owns it; skipping new entry this cycle", symbol)
                continue   # never open a new position on the same symbol this cycle
            # ── end FIX-POS ───────────────────────────────────────────────────

            if len(self._managed_positions) >= self.max_trades:
                log.info("[%s] new entry skipped — max open positions reached; "
                         "existing positions remain monitored", symbol)
                continue

            # ── FIX-DEDUP: check Chronicle for cross-script open positions ────
            if self._pos_log.has_open_position(symbol, broker_sym):
                log.info("[%s] DEDUP: Chronicle shows another script has an open "
                         "position — skipping new entry this cycle", symbol)
                print(f"[{symbol}→{broker_sym}] DEDUP: Chronicle shows open position "
                      f"from another trader — skipping entry (TRADER_ID={_TRADER_ID})")
                summary["holds"] += 1
                continue
            # ── end FIX-DEDUP ─────────────────────────────────────────────────

            # 1. SIGNAL (with timeout)
            log.info("[%s] no open position — evaluating entry…", symbol)
            print(f"[{symbol}→{broker_sym}] no open position — evaluating entry…")
            try:
                sig, timed_out = _call_with_timeout(
                    lambda sym=symbol: self.oracle.act(
                        "trade.propose", {"symbol": sym, "_sender": "demo_trader"}
                    ),
                    self._symbol_timeout,
                )
            except Exception as exc:
                log.warning("[%s] ERROR during oracle.act: %s", symbol, exc)
                print(f"[{symbol}] ERROR  {exc}")
                summary["errors"] += 1
                continue

            if timed_out:
                log.warning("[%s] TIMEOUT after %.0fs — skipping", symbol, self._symbol_timeout)
                print(f"[{symbol}] TIMEOUT after {self._symbol_timeout:.0f}s — skipping")
                summary["timeouts"] += 1
                continue

            # 2. Classify signal outcome
            status = (sig or {}).get("status")

            if status != "complete":
                message = (sig or {}).get("message", "unknown")
                risk    = (sig or {}).get("risk") or {}
                reasons = risk.get("reasons")

                if "hold" in message.lower():
                    log.info("[%s] HOLD   (%s)", symbol, message)
                    print(f"[{symbol}] HOLD   ({message})")
                    summary["holds"] += 1

                elif "risk gate" in message.lower() or reasons:
                    conf_str = ""
                    try:
                        conf_str = f"conf={sig['signal']['confidence']:.3f}  "
                    except Exception as exc:
                        log.debug("could not format confidence for display: %s", exc)
                    log.info("[%s] REJECT %sreasons=%s", symbol, conf_str, reasons)
                    print(f"[{symbol}] REJECT {conf_str}reasons={reasons}")
                    summary["rejects"] += 1

                else:
                    log.info("[%s] ERROR  %s", symbol, message)
                    print(f"[{symbol}] ERROR  {message}")
                    summary["errors"] += 1

                continue

            # 3. Approved candidate — collect for CIO Cross-Sectional Tournament
            approved_candidates.append((symbol, broker_sym, sig))

        # ── Phase 2: CIO Cross-Sectional Tournament & Portfolio Selection ──────
        if approved_candidates:
            scout_enabled = bool(getattr(self.oracle, "scout_enabled", True))
            approved_candidates.sort(
                key=lambda item: (
                    float(item[2].get("scout_score", item[2].get("effective_confidence", 0.0))),
                    float(item[2].get("effective_confidence", 0.0)),
                ),
                reverse=True,
            )
            cio = getattr(self.oracle, "cio", None)
            ledger = getattr(self.oracle, "decision_ledger", None)
            learned_slots = (
                cio.portfolio.learned_session_slot_budget(candidate_universe_size=len(self.symbols))
                if cio is not None else self.max_trades
            )
            session_slot_cap = min(
                max(0, int(self.max_trades)),
                max(0, int(learned_slots)),
                max(0, int(getattr(self.oracle.risk, "hard_max_positions",
                                   self.oracle.risk.max_positions))),
            )
            execution_outcome_uncertain = False

            if len(approved_candidates) > 1:
                ranking_preview = ", ".join(
                    f"#{idx} {sym} ({'scout' if scout_enabled else 'confidence'}="
                    f"{cand.get('scout_score', cand.get('effective_confidence', 0.0)):.3f})"
                    for idx, (sym, _, cand) in enumerate(approved_candidates, start=1)
                )
                ranking_label = "CIO Scout Tournament" if scout_enabled else "Oracle confidence ranking"
                log.info("%s ranked %d setups (session slot budget=%d): %s", ranking_label,
                         len(approved_candidates), session_slot_cap, ranking_preview)
                print(f"  [{ranking_label}] Ranked {len(approved_candidates)} setups "
                      f"(slot cap={session_slot_cap}): {ranking_preview}")

            for rank, (symbol, broker_sym, sig) in enumerate(approved_candidates, start=1):
                plan = dict(sig["plan"])
                s = sig["signal"]
                scout_score = float(sig.get("scout_score", sig.get("effective_confidence", s.get("confidence", 0.0))))
                eff_conf = float(sig.get("effective_confidence", s.get("confidence", 0.0)))
                score_label = "scout" if scout_enabled else "confidence"
                conf_str = f"{score_label}={scout_score:.3f} conf={eff_conf:.3f} rank=#{rank}/{len(approved_candidates)}"

                if execution_outcome_uncertain:
                    summary["holds"] += 1
                    continue

                if len(self._managed_positions) >= session_slot_cap:
                    reason = (
                        f"Outranked for session slots (rank #{rank}/{len(approved_candidates)}, "
                        f"active_positions={len(self._managed_positions)} >= slot_cap={session_slot_cap})"
                    )
                    log.info("[%s] OUTRANKED %s — %s", symbol, conf_str, reason)
                    print(f"[{symbol}] OUTRANKED {conf_str}  ({reason})")
                    if ledger is not None:
                        ledger.record_trade_not_entered(
                            symbol=symbol,
                            direction=plan.get("direction", "hold"),
                            rejection_stage="outranked_for_session_slots",
                            primary_reason=reason,
                            reasons=[reason],
                            scout_score=scout_score,
                            entry_confidence=eff_conf,
                            learned_conviction_floor=float(sig.get("learned_conviction_floor", 0.5)),
                            tournament_rank=rank,
                            total_candidates=len(approved_candidates),
                            regime=str((sig.get("scout_evaluation") or {}).get("regime") or "ranging"),
                            news_impact=str(sig.get("news_impact", "none")),
                            news_reason=str(sig.get("news_reason", "")),
                            social_risk=str(sig.get("social_risk", "none")),
                            social_reason=str(sig.get("social_reason", "")),
                            hypothetical_entry_price=float(plan.get("entry") or 0.0),
                            hypothetical_stop=float(plan.get("stop") or 0.0),
                            hypothetical_target=float(plan.get("target") or 0.0),
                            atr=float(sig.get("atr") or 0.0),
                            entry_streams=dict(sig.get("_streams") or {}),
                        )
                    summary["rejects"] += 1
                    continue

                if cio is not None and self.oracle.risk.portfolio.positions:
                    open_tuples = [
                        (p.symbol, p.direction) for p in self.oracle.risk.portfolio.positions
                    ]
                    corr_ok, corr_reasons, max_corr = cio.risk.evaluate_correlation_and_cooldown(
                        symbol=symbol,
                        direction=plan.get("direction", "long"),
                        open_positions=open_tuples,
                        market_data=self.oracle.data,
                        portfolio_state=self.oracle.risk.portfolio,
                    )
                    if not corr_ok:
                        reason = "; ".join(corr_reasons)
                        log.info("[%s] REJECT (intra-cycle correlation/cooldown) %s: %s",
                                 symbol, conf_str, reason)
                        print(f"[{symbol}] REJECT (correlation/cooldown) {conf_str}  reasons={corr_reasons}")
                        if ledger is not None:
                            ledger.record_trade_not_entered(
                                symbol=symbol,
                                direction=plan.get("direction", "hold"),
                                rejection_stage="correlation_or_cooldown_rejected",
                                primary_reason=corr_reasons[0] if corr_reasons else "correlation rejected",
                                reasons=corr_reasons,
                                scout_score=scout_score,
                                entry_confidence=eff_conf,
                                learned_conviction_floor=float(sig.get("learned_conviction_floor", 0.5)),
                                tournament_rank=rank,
                                total_candidates=len(approved_candidates),
                                regime=str((sig.get("scout_evaluation") or {}).get("regime") or "ranging"),
                                news_impact=str(sig.get("news_impact", "none")),
                                news_reason=str(sig.get("news_reason", "")),
                                social_risk=str(sig.get("social_risk", "none")),
                                social_reason=str(sig.get("social_reason", "")),
                                hypothetical_entry_price=float(plan.get("entry") or 0.0),
                                hypothetical_stop=float(plan.get("stop") or 0.0),
                                hypothetical_target=float(plan.get("target") or 0.0),
                                atr=float(sig.get("atr") or 0.0),
                                entry_streams=dict(sig.get("_streams") or {}),
                                correlation_snapshot={"max_signed_correlation": max_corr},
                            )
                        summary["rejects"] += 1
                        continue

                self._open_context[symbol] = sig.get("_streams", {})

                if self.signal_only:
                    alert = format_entry_alert(symbol, sig)
                    delivered = self.telegram.send(alert, f"entry:{symbol}:{plan.get('direction', '')}")
                    if delivered:
                        self._recent_signals.remember(symbol, {
                            "direction": plan.get("direction", ""),
                            "plan": dict(plan),
                            "effective_confidence": eff_conf,
                            "streams": sig.get("_streams", {}),
                        })
                    summary["signals"] += 1
                    log.info("[%s→%s] SIGNAL ONLY direction=%s %s Telegram=%s",
                             symbol, broker_sym, plan["direction"], conf_str,
                             "sent" if delivered else ("configured; delivery skipped/failed" if self.telegram.enabled else "not configured"))
                    print(f"[{symbol}→{broker_sym}] SIGNAL ONLY  direction={plan['direction']}  "
                          f"{conf_str}  Telegram={'sent' if delivered else 'not sent'}")
                    if not self.telegram.enabled:
                        print(alert)
                    continue

                broker_plan = dict(plan)
                broker_plan["broker_symbol"] = broker_sym

                if self.broker.status.connected:
                    result = self.broker.place_order(broker_plan, human_confirm=self.confirm_live)
                    res_status = result.get("status", "unknown")
                    res_reason = result.get("reason", "")
                    log.info("[%s→%s] TRADE  direction=%s %s -> %s %s",
                             symbol, broker_sym, plan["direction"], conf_str, res_status, res_reason)
                    print(f"[{symbol}→{broker_sym}] TRADE  direction={plan['direction']}  {conf_str}"
                          f"  -> {res_status}  {res_reason}")
                    if res_status == "filled":
                        self._trades_this_session += 1
                        summary["trades"] += 1
                        ticket = result.get("order") or result.get("ticket") or 0
                        fill_price = float(result.get("price") or plan.get("entry", 0.0))
                        fill_vol = float(result.get("volume", plan.get("size", 0.0)))
                        execution_proposal = {
                            **sig,
                            "plan": {**plan, "broker_symbol": broker_sym},
                        }
                        self.telegram.send(
                            format_execution_alert(symbol, execution_proposal, result, "MT5"),
                            f"filled:mt5:{ticket or symbol + ':' + str(plan.get('direction', ''))}",
                        )
                        self._pos_log.log_opened(
                            symbol, broker_sym, ticket,
                            direction=plan["direction"],
                            volume=fill_vol,
                            price=fill_price,
                            sl=plan.get("stop", 0.0),
                            tp=plan.get("target", 0.0),
                            execution={
                                "broker": "mt5",
                                "decision_entry_price": plan.get("entry"),
                                "fill_price": fill_price,
                                "adverse_slippage_price": adverse_slippage_price(
                                    plan["direction"], plan.get("entry"), fill_price),
                                "requested_volume_units": result.get("volume_units_raw", plan.get("size")),
                                "filled_volume_lots": result.get("volume_lots", fill_vol),
                                "estimated_stop_loss_account_currency": result.get(
                                    "estimated_stop_loss_account_currency"),
                                "risk_budget_account_currency": result.get(
                                    "risk_budget_account_currency", plan.get("risk_amount")),
                            },
                        )
                        self._register_position(
                            symbol, plan["direction"],
                            entry_price=fill_price,
                            stop=plan.get("stop", 0.0),
                            target=plan.get("target", 0.0),
                            confidence=s.get("confidence", 0.0),
                            size=fill_vol,
                            news_level=sig.get("news_impact", "none"),
                            news_reason=sig.get("news_reason", ""),
                            social_level=sig.get("social_risk", "none"),
                            social_reason=sig.get("social_reason", ""),
                        )
                        self.oracle.risk.portfolio.record_trade_opened(symbol)
                        if ledger is not None:
                            pos_obj = self._managed_positions.get(symbol)
                            ledger.record_trade_entered(
                                symbol=symbol,
                                direction=plan["direction"],
                                entry_price=fill_price,
                                stop_price=float(plan.get("stop", 0.0)),
                                target_price=float(plan.get("target", 0.0)),
                                size=fill_vol,
                                scout_score=scout_score,
                                entry_confidence=eff_conf,
                                learned_conviction_floor=float(sig.get("learned_conviction_floor", 0.5)),
                                tournament_rank=rank,
                                total_candidates=len(approved_candidates),
                                regime=str(getattr(pos_obj, "entry_regime", "ranging")),
                                news_impact=str(sig.get("news_impact", "none")),
                                news_reason=str(sig.get("news_reason", "")),
                                social_risk=str(sig.get("social_risk", "none")),
                                social_reason=str(sig.get("social_reason", "")),
                                atr=float(sig.get("atr") or 0.0),
                                entry_streams=dict(sig.get("_streams") or {}),
                            )
                    elif res_status == "unknown":
                        execution_outcome_uncertain = True
                        summary["errors"] += 1
                        log.error("[%s] broker order outcome uncertain; stopping new order submissions for this scan",
                                  symbol)
                        try:
                            refreshed = self.broker.positions()
                            if getattr(self.broker, "_positions_last_refresh_ok", False):
                                log.warning("Confirmed %d MT5 position(s) while reconciling the uncertain order; "
                                            "remaining entries are stopped for this scan",
                                            len(refreshed))
                            else:
                                log.error("MT5 position snapshot is not confirmed after uncertain order")
                        except Exception as exc:
                            log.error("Position reconciliation after uncertain MT5 order failed: %s",
                                      type(exc).__name__)
                    else:
                        summary["rejects"] += 1
                else:
                    log.info("[%s→%s] SIGNAL READY  direction=%s %s (MT5 not connected; no order sent)",
                             symbol, broker_sym, plan["direction"], conf_str)
                    print(f"[{symbol}→{broker_sym}] SIGNAL READY  direction={plan['direction']}  {conf_str}"
                          f"  (MT5 not connected; no order sent)")
                    summary["signals"] += 1

        return summary

    # ── kill switch ───────────────────────────────────────────────────────────

    def _kill_switch_check(self) -> bool:
        if self._ks_fired:
            return True
        self._ks_check_unavailable = False
        if self._start_equity is None or not self.broker.status.connected:
            self._ks_check_unavailable = True
            return False
        _now = time.time()
        if self._ks_equity_cache is None or (_now - self._ks_equity_ts) >= self._ks_equity_ttl:
            acct = self.broker.account()
            equity = acct.get("equity")
            if (acct.get("connected") is not True
                    or not isinstance(equity, (int, float))
                    or not math.isfinite(float(equity)) or float(equity) <= 0):
                self._ks_check_unavailable = True
                log.warning("MT5 account risk refresh unavailable; blocking new entries")
                return False
            self._ks_equity_cache = float(equity)
            self._ks_equity_ts = _now
        equity = self._ks_equity_cache
        today = time.strftime("%Y-%m-%d", time.gmtime(_now))
        if today != self._risk_day_key or self._risk_day_start_equity is None:
            try:
                state = self._account_risk_state.load_or_initialize(float(equity), now=_now)
                self._risk_day_key = state["utc_day"]
                self._risk_day_start_equity = state["day_start_equity"]
                self._start_equity = state["day_start_equity"]
                self._ks_fired = state["kill_switch_latched"]
            except Exception as exc:
                self._ks_check_unavailable = True
                log.error("Cannot roll MT5 account risk state to a new UTC day: %s",
                          type(exc).__name__)
                return False
        self.oracle.risk.sync_broker_account(
            equity=float(equity),
            daily_pnl=float(equity) - float(self._risk_day_start_equity),
        )
        loss = (self._start_equity - equity) / self._start_equity if self._start_equity else 0
        if loss >= self.session_max_loss_pct:
            self._ks_fired = True
        try:
            self._ks_fired = self._account_risk_state.save({
                "utc_day": self._risk_day_key,
                "day_start_equity": self._risk_day_start_equity,
                "kill_switch_latched": self._ks_fired,
            })
        except Exception as exc:
            self._ks_check_unavailable = True
            log.error("Cannot persist MT5 account risk state; entries are blocked: %s",
                      type(exc).__name__)
            return False
        return self._ks_fired

    # ── learning ──────────────────────────────────────────────────────────────

    def _learn_from_closed(self) -> None:
        for canon_sym, streams in self._open_context.items():
            broker_sym = self._sym_mapper.translate(canon_sym) or canon_sym
            poss = [p for p in self.broker.positions()
                    if p["symbol"].upper().startswith(broker_sym[:6].upper())]
            if not poss:
                continue
            realized = 1 if sum(p["profit"] for p in poss) >= 0 else -1
            self.oracle.act("fusion.learn", {"symbol": canon_sym, "streams": streams,
                                             "realized_direction": realized,
                                             "_sender": "demo_trader"})

    # ── external controls ─────────────────────────────────────────────────────

    def kill(self) -> Dict[str, Any]:
        if self.signal_only:
            return {"status": "signal_only", "message":
                    "Oracle is in signal-only mode; manage positions manually."}
        return self.broker.close_all()

    def shutdown(self) -> None:
        self.stop_trade_manager()
        try:
            self.oracle.stop()
        except Exception as exc:
            log.warning("failed to stop oracle: %s", exc)
        for peer in (self.pulse, self.sentinel, self.atlas, self.chronicle):
            if peer:
                try:
                    peer.stop()
                except Exception as exc:
                    log.warning("failed to stop peer %s: %s", peer, exc)
        self.broker.disconnect()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
    ap = argparse.ArgumentParser(description="Oracle demo trader on MetaTrader 5 (41 symbols)")
    ap.add_argument("--symbols", nargs="+", default=None,
                    help="override symbol list (default: all 41)")
    ap.add_argument("--preset", choices=["all", "live"], default="all",
                    help="'all' = 41 symbols (default), 'live' = same 8 as live_trader")
    ap.add_argument("--interval",  type=int,   default=300,  help="seconds between cycles")
    ap.add_argument("--cycles",    type=int,   default=None, help="stop after N cycles")
    ap.add_argument("--max-trades", type=int,  default=None)
    ap.add_argument("--session-max-loss", type=float, default=0.05)
    ap.add_argument("--confirm-live", action="store_true",
                    help="required to place orders on a REAL account")
    ap.add_argument("--evolve-first", action="store_true",
                    help="evolve a strategy per symbol before trading")
    args = ap.parse_args()

    # Resolve symbol list
    if args.symbols:
        symbols = [s.upper() for s in args.symbols]
    elif args.preset == "live":
        symbols = _LIVE_PRESET
    else:
        symbols = DEFAULT_SYMBOLS

    # Force paper trading on by default for demo
    if os.getenv("ORACLE_PAPER_TRADING", "").lower() not in ("false", "0", "no"):
        os.environ["ORACLE_PAPER_TRADING"] = "true"

    trader = DemoTrader(
        symbols=symbols,
        interval_sec=args.interval,
        session_max_loss_pct=args.session_max_loss,
        max_trades=args.max_trades,
        confirm_live=args.confirm_live,
    )

    if args.evolve_first:
        for sym in trader.symbols:
            print(f"Evolving strategy for {sym}…")
            out = trader.oracle.act("strategy.evolve",
                                    {"symbol": sym, "generations": 6, "_sender": "demo"})
            print(f"  {sym}: promoted={out.get('promoted_new_champion')} "
                  f"oos_return={(out.get('out_of_sample') or {}).get('total_return')}")

    print("=" * 64)
    print("  ORACLE DEMO TRADER (MetaTrader 5 — 41 symbols)")
    print("  Same pipeline as live_trader: champions + agent correlation.")
    print("  Paper trading ON by default. Set ORACLE_PAPER_TRADING=false")
    print("  + ORACLE_ALLOW_LIVE=true + --confirm-live for real execution.")
    print("=" * 64)
    try:
        trader.run(cycles=args.cycles)
    except Exception:
        raise
    print("Demo trader shutdown complete.")


if __name__ == "__main__":
    main()

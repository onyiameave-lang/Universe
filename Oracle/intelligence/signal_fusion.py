"""
Oracle.intelligence.signal_fusion
================================
Multi-signal fusion: combine technical, news, social, and memory into one
evidence-based trading view. (Book II Part II Ch VIII Multi-Agent Conversations;
Book I Part IV Article X Decision Making; Book II Principle III Memory First.)

An institutional desk never trades on price alone. Oracle fuses four independent
evidence streams, each weighted by its own confidence and (for news/social)
credibility/authenticity:

  * TECHNICAL   direction + strength from indicators and regime (Oracle's own).
  * NEWS        Sentinel's credibility-weighted sentiment for the symbol.
  * SOCIAL      Pulse's authenticity-weighted sentiment (+ manipulation guard).
  * MEMORY      Chronicle's recall of how similar setups resolved before.

The fused signal carries a direction, a calibrated confidence, and a full
breakdown so every decision is explainable and auditable. Conflicting streams
LOWER confidence (honest uncertainty), agreement raises it.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Any, Dict, List, Optional

log = logging.getLogger("oracle.signal_fusion")


class SignalFusion:
    # base weights per stream; scaled by each stream's own confidence at runtime
    WEIGHTS = {"technical": 0.45, "news": 0.22, "social": 0.18, "memory": 0.15}

    def __init__(self, sentinel=None, pulse=None, chronicle=None):
        self.sentinel = sentinel
        self.pulse = pulse
        self.chronicle = chronicle
        # Chronicle recall is useful context, but disk/index contention must not
        # hold a live symbol proposal. A single bounded daemon worker refreshes
        # per-symbol/regime snapshots while proposals consume the last result.
        self._memory_cache: Dict[str, Dict[str, Any]] = {}
        self._memory_pending = set()
        self._memory_queue: queue.Queue = queue.Queue(maxsize=128)
        self._memory_lock = threading.Lock()
        self._memory_worker_started = False

    def _technical_signal(self, technicals: Dict[str, Any]) -> Dict[str, Any]:
        if "error" in technicals:
            return {"direction": 0.0, "confidence": 0.0, "note": technicals["error"]}
        score = 0.0
        reasons = []
        rsi = technicals.get("rsi_14")
        if rsi is not None:
            if rsi < 30:
                score += 0.4; reasons.append(f"RSI {rsi} oversold")
            elif rsi > 70:
                score -= 0.4; reasons.append(f"RSI {rsi} overbought")
        macd = technicals.get("macd") or {}
        if macd.get("histogram", 0) > 0:
            score += 0.3; reasons.append("MACD bullish")
        elif macd.get("histogram", 0) < 0:
            score -= 0.3; reasons.append("MACD bearish")
        sma20, sma50 = technicals.get("sma_20"), technicals.get("sma_50")
        if sma20 and sma50:
            if sma20 > sma50:
                score += 0.3; reasons.append("SMA20>SMA50 uptrend")
            else:
                score -= 0.3; reasons.append("SMA20<SMA50 downtrend")
        regime = (technicals.get("regime") or {}).get("regime", "ranging")
        # confidence lower in ranging / high-vol regimes
        conf = {"trending_up": 0.8, "trending_down": 0.8, "ranging": 0.5,
                "high_volatility": 0.4}.get(regime, 0.5)
        return {"direction": max(-1.0, min(1.0, score)), "confidence": conf,
               "regime": regime, "reasons": reasons}

    def _news_signal(self, symbol: str) -> Dict[str, Any]:
        if self.sentinel is None:
            return {"direction": 0.0, "confidence": 0.0,
                    "evidence_state": "degraded", "note": "sentinel unavailable"}
        try:
            trading_snapshot = getattr(self.sentinel, "trading_sentiment_for", None)
            if not callable(trading_snapshot):
                # A general sentiment call may start network collection and
                # block a trading proposal. Missing cache access is degraded
                # evidence; acquisition belongs to Sentinel's background path.
                return {"direction": 0.0, "confidence": 0.0,
                        "evidence_state": "degraded",
                        "note": "Sentinel has no cache-only trading snapshot API"}
            s = trading_snapshot(symbol)
            return {"direction": s.get("sentiment", 0.0),
                   "confidence": s.get("confidence", 0.0),
                   "evidence_state": s.get("evidence_state", "unknown"),
                   "note": s.get("note", ""),
                   "source_status": s.get("source_status", {}),
                   "cross_source": s.get("cross_source", False),
                   "articles": s.get("article_count", 0),
                   "_risk_articles": s.get("risk_articles", [])}
        except Exception:
            log.warning("Sentinel sentiment request failed for %s", symbol, exc_info=True)
            return {"direction": 0.0, "confidence": 0.0,
                    "evidence_state": "degraded", "note": "sentinel error"}

    def _social_signal(self, symbol: str) -> Dict[str, Any]:
        if self.pulse is None:
            return {"direction": 0.0, "confidence": 0.0,
                    "evidence_state": "degraded", "note": "pulse unavailable"}
        try:
            trading_snapshot = getattr(self.pulse, "trading_sentiment_for", None)
            if not callable(trading_snapshot):
                return {"direction": 0.0, "confidence": 0.0,
                        "evidence_state": "degraded",
                        "note": "Pulse has no cache-only trading snapshot API"}
            s = trading_snapshot(symbol)
            conf = s.get("confidence", 0.0)
            # a manipulation warning slashes social confidence
            if s.get("manipulation_warning"):
                conf *= 0.3
            return {"direction": s.get("sentiment", 0.0), "confidence": conf,
                     "evidence_state": s.get("evidence_state", "unknown"),
                     "note": s.get("note", ""),
                   "posts": s.get("post_count", 0),
                   "manipulation_warning": s.get("manipulation_warning", False),
                   "_manipulation_flags": s.get("manipulation_flags", [])}
        except Exception:
            log.warning("Pulse sentiment request failed for %s", symbol, exc_info=True)
            return {"direction": 0.0, "confidence": 0.0,
                    "evidence_state": "degraded", "note": "pulse error"}

    def _memory_signal(self, symbol: str, regime: str) -> Dict[str, Any]:
        if self.chronicle is None:
            return {"direction": 0.0, "confidence": 0.0, "note": "chronicle unavailable"}
        key = f"{symbol.upper()}::{regime.lower()}"
        now = time.monotonic()
        with self._memory_lock:
            cached = self._memory_cache.get(key)
            if key not in self._memory_pending:
                try:
                    self._memory_queue.put_nowait((key, symbol.upper(), regime.lower()))
                    self._memory_pending.add(key)
                except queue.Full:
                    log.warning("Chronicle recall queue full; using cached evidence for %s", key)
            if not self._memory_worker_started:
                worker = threading.Thread(target=self._run_memory_refresh, name="oracle-chronicle-recall", daemon=True)
                worker.start()
                self._memory_worker_started = True

        if cached is None:
            return {"direction": 0.0, "confidence": 0.0,
                    "note": "Chronicle recall pending; proposal used no unverified memory evidence",
                    "evidence_state": "degraded"}
        age = max(0.0, now - float(cached.get("cached_at", now)))
        decay = max(0.25, 1.0 - age / 86400.0)
        return {
            "direction": cached["direction"],
            "confidence": round(cached["confidence"] * decay, 3),
            "memories": cached["memories"],
            "cache_age_sec": round(age, 1),
            "evidence_state": "cached",
        }

    def _run_memory_refresh(self) -> None:
        while True:
            key, symbol, regime = self._memory_queue.get()
            try:
                mems = self.chronicle.search(
                    query=f"{symbol} {regime} strategy outcome", domain="trading",
                    limit=4, requester="oracle", record_usage=False,
                )
                score, count = 0.0, 0
                for memory in mems or []:
                    text = (memory.get("summary", "") if isinstance(memory, dict) else str(memory)).lower()
                    if any(word in text for word in ("profit", "worked", "success", "long", "up")):
                        score += 1; count += 1
                    elif any(word in text for word in ("loss", "failed", "short", "down")):
                        score -= 1; count += 1
                with self._memory_lock:
                    self._memory_cache[key] = {
                        "direction": round(score / count, 3) if count else 0.0,
                        "confidence": min(len(mems or []) / 4.0, 0.7),
                        "memories": len(mems or []),
                        "cached_at": time.monotonic(),
                    }
            except Exception:
                log.warning("Chronicle recall refresh failed for %s", key, exc_info=True)
            finally:
                with self._memory_lock:
                    self._memory_pending.discard(key)
                self._memory_queue.task_done()

    def fuse(self, symbol: str, technicals: Dict[str, Any]) -> Dict[str, Any]:
        streams = {
            "technical": self._technical_signal(technicals),
            "news": self._news_signal(symbol),
            "social": self._social_signal(symbol),
            "memory": self._memory_signal(symbol, (technicals.get("regime") or {}).get("regime", "ranging")),
        }
        # confidence-weighted fusion
        num, denom = 0.0, 0.0
        for name, sig in streams.items():
            w = self.WEIGHTS[name] * sig.get("confidence", 0.0)
            num += w * sig.get("direction", 0.0)
            denom += w
        fused_direction = num / denom if denom else 0.0

        # agreement/disagreement adjusts confidence honestly
        directions = [s["direction"] for s in streams.values()
                     if s.get("confidence", 0) > 0.1 and abs(s["direction"]) > 0.05]
        agreement = 0.5
        if len(directions) >= 2:
            pos = sum(1 for d in directions if d > 0); neg = sum(1 for d in directions if d < 0)
            agreement = max(pos, neg) / len(directions)
        base_conf = denom / sum(self.WEIGHTS.values())  # coverage-weighted
        confidence = round(min(base_conf * (0.5 + 0.5 * agreement), 0.95), 3)

        if fused_direction > 0.15:
            call = "buy"
        elif fused_direction < -0.15:
            call = "sell"
        else:
            call = "hold"

            evidence_state = "degraded" if any(
                streams[name].get("evidence_state") == "degraded" for name in ("news", "social")
            ) else "available"
            return {"symbol": symbol, "call": call, "direction": round(fused_direction, 3),
                "confidence": confidence, "agreement": round(agreement, 3),
                "streams": streams,
                "evidence_state": evidence_state,
                "degraded_evidence": evidence_state == "degraded",
                "manipulation_warning": streams["social"].get("manipulation_warning", False)}

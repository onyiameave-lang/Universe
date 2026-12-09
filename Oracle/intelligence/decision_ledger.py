"""
Oracle.intelligence.decision_ledger
===================================
Constitutional Audit, Counterfactual & Failure Exposure Ledger for Oracle V2.
(Book I Article IX Trial-and-Error Learning; Book IV Zero Silent Failures;
Book V Part II Decision Making & Reflection; Book VI Accountability.)

Every decision and event in Oracle V2 is recorded here with zero silent failures:
  1. TRADE_ENTERED          Why Oracle entered (Scout tournament rank, competing
                            setups beaten, Portfolio slot state, Risk correlation
                            check, Sentinel news state, Pulse social state).
  2. TRADE_CLOSED           Realized win/loss, R-multiple, exit reason, and the
                            exact learning updates applied across sub-agents.
  3. TRADE_NOT_ENTERED      Every candidate setup that was NOT entered (whether
                            outranked in the Scout tournament, gated by Portfolio
                            slot/daily budget, rejected by Risk correlation/news/
                            social, or below learned conviction floor), including
                            its counterfactual entry/stop/target so Chronicle Night
                            Research & Forge Shadow Runner can replay and learn
                            from missed winners and avoided losses.
  4. COUNTERFACTUAL_REPLAY  Result of replaying a TRADE_NOT_ENTERED setup against
                            subsequent market bars or on-demand Shadow Runner.
  5. SYSTEM_FAILURE_EXPOSED Every operational, data, broker, Sentinel, Pulse,
                            Atlas, or Forge failure. Never hidden or swallowed.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

log = logging.getLogger("oracle.decision_ledger")

_DEFAULT_LEDGER_PATH = (
    Path(__file__).resolve().parents[1] / "memory" / "oracle_decision_ledger.jsonl"
)


class OracleDecisionLedger:
    """
    Append-only JSONL + asynchronously Chronicle-synced ledger for all Oracle
    V2 decisions, outcomes, unentered counterfactuals, and exposed failures.
    """

    def __init__(
        self,
        ledger_path: Optional[Path | str] = None,
        storage_dir: Optional[Path | str] = None,
        chronicle_client: Any = None,
    ) -> None:
        if ledger_path is not None:
            resolved_path = Path(ledger_path)
        elif storage_dir is not None:
            resolved_path = Path(storage_dir) / "oracle_decision_ledger.jsonl"
        else:
            resolved_path = _DEFAULT_LEDGER_PATH
        self.ledger_path = resolved_path
        self.chronicle = chronicle_client
        self._lock = threading.RLock()
        self._chronicle_outbox_path = self.ledger_path.with_name(
            "oracle_decision_ledger_chronicle_outbox.jsonl"
        )
        self._chronicle_worker_lock = threading.Lock()
        self._chronicle_worker: Optional[threading.Thread] = None
        self._chronicle_retry_timer: Optional[threading.Timer] = None
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        if self.chronicle is not None and self._chronicle_outbox_path.exists():
            self._start_chronicle_worker()

    @staticmethod
    def _make_event_id(prefix: str, symbol: str, ts: float) -> str:
        digest = hashlib.sha256(f"{prefix}:{symbol}:{ts:.6f}:{os.urandom(4).hex()}".encode("utf-8")).hexdigest()[:16]
        return f"{prefix}-{symbol.upper()}-{int(ts)}-{digest}"

    def _append_record(self, record: Dict[str, Any], tags: List[str], summary: str) -> Dict[str, Any]:
        line = json.dumps(record, sort_keys=True, ensure_ascii=False)
        with self._lock:
            self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
            with self.ledger_path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
                fh.flush()

        if self.chronicle is not None:
            try:
                envelope = {
                    "event_id": record.get("event_id"),
                    "content": line,
                    "summary": summary,
                    "tags": tags,
                }
                # The append-only Oracle ledger is authoritative. Persist a
                # small durable Chronicle outbox entry, then sync it elsewhere;
                # Chronicle indexing must never hold up a trading decision.
                with self._lock:
                    with self._chronicle_outbox_path.open("a", encoding="utf-8") as fh:
                        fh.write(json.dumps(envelope, sort_keys=True, ensure_ascii=False) + "\n")
                        fh.flush()
                        os.fsync(fh.fileno())
                self._start_chronicle_worker()
            except Exception as exc:
                log.error("[FAILURE_EXPOSED] Could not queue Chronicle sync for %s: %s",
                          record.get("event_id"), exc)
        return record

    def _start_chronicle_worker(self) -> None:
        with self._chronicle_worker_lock:
            if self._chronicle_worker is not None and self._chronicle_worker.is_alive():
                return
            self._chronicle_worker = threading.Thread(
                target=self._drain_chronicle_outbox,
                name="oracle-decision-ledger-chronicle-sync",
                daemon=True,
            )
            self._chronicle_worker.start()

    def _read_chronicle_outbox(self) -> List[Dict[str, Any]]:
        with self._lock:
            try:
                lines = self._chronicle_outbox_path.read_text(encoding="utf-8").splitlines()
            except FileNotFoundError:
                return []
        entries = []
        for line in lines:
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                log.error("[FAILURE_EXPOSED] Invalid JSON in Chronicle outbox %s",
                          self._chronicle_outbox_path)
                continue
            if isinstance(item, dict) and item.get("event_id"):
                entries.append(item)
        return entries

    def _ack_chronicle_outbox(self, event_ids: set[str]) -> None:
        if not event_ids:
            return
        with self._lock:
            try:
                lines = self._chronicle_outbox_path.read_text(encoding="utf-8").splitlines()
            except FileNotFoundError:
                return
            remaining = []
            for line in lines:
                try:
                    event_id = json.loads(line).get("event_id")
                except (json.JSONDecodeError, AttributeError):
                    remaining.append(line)
                    continue
                if event_id not in event_ids:
                    remaining.append(line)
            fd, temp_name = tempfile.mkstemp(
                prefix=f".{self._chronicle_outbox_path.name}.",
                suffix=".tmp", dir=str(self._chronicle_outbox_path.parent),
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                    if remaining:
                        fh.write("\n".join(remaining) + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(temp_name, self._chronicle_outbox_path)
            finally:
                try:
                    os.unlink(temp_name)
                except FileNotFoundError:
                    pass

    def _drain_chronicle_outbox(self) -> None:
        while True:
            entries = self._read_chronicle_outbox()
            if not entries:
                # Close the enqueue/worker-exit race: an append after this
                # check will observe no live worker and start another one.
                with self._chronicle_worker_lock:
                    if not self._read_chronicle_outbox():
                        self._chronicle_worker = None
                        return
                continue

            synced_ids: set[str] = set()
            for entry in entries:
                event_id = str(entry["event_id"])
                try:
                    memory_id = f"oracle-ledger-{event_id}"
                    store_memory = getattr(self.chronicle, "store_memory", None)
                    if callable(store_memory):
                        result = store_memory(
                            content=entry["content"], pillar="episodic",
                            domain="oracle_v2_ledger", summary=entry["summary"],
                            tags=entry["tags"], source_repository="oracle_v2",
                            memory_id=memory_id, autolink=False,
                        )
                    elif hasattr(self.chronicle, "act"):
                        result = self.chronicle.act("memory.store", {
                            "content": entry["content"], "pillar": "episodic",
                            "domain": "oracle_v2_ledger", "summary": entry["summary"],
                            "tags": entry["tags"], "memory_id": memory_id,
                            "_sender": "oracle_v2",
                        })
                    else:
                        raise RuntimeError("Chronicle client exposes no memory store API")
                    if (isinstance(result, dict)
                            and result.get("status") not in (None, "complete", "stored")):
                        raise RuntimeError(str(result.get("message") or
                                               f"Chronicle returned {result.get('status')}"))
                    synced_ids.add(event_id)
                except Exception as exc:
                    log.error("[FAILURE_EXPOSED] Chronicle sync failed for %s: %s",
                              event_id, exc)
                    break

            self._ack_chronicle_outbox(synced_ids)
            if len(synced_ids) < len(entries):
                # Retain the failed event and all later records for a later
                # retry; do not spin on a persistently unavailable store.
                with self._chronicle_worker_lock:
                    self._chronicle_worker = None
                    if (self._chronicle_retry_timer is None
                            or not self._chronicle_retry_timer.is_alive()):
                        self._chronicle_retry_timer = threading.Timer(
                            30.0, self._start_chronicle_worker
                        )
                        self._chronicle_retry_timer.name = "oracle-ledger-chronicle-retry"
                        self._chronicle_retry_timer.daemon = True
                        self._chronicle_retry_timer.start()
                return

    def record_trade_entered(
        self,
        *,
        symbol: str,
        direction: str,
        entry_price: float = 0.0,
        stop_price: float = 0.0,
        stop: Optional[float] = None,
        target_price: float = 0.0,
        target: Optional[float] = None,
        size: float = 0.0,
        scout_score: float = 0.0,
        effective_confidence: float = 0.0,
        entry_confidence: Optional[float] = None,
        learned_conviction_floor: float = 0.5,
        tournament_rank: int = 1,
        candidates_evaluated: int = 1,
        regime: str = "ranging",
        session: str = "london",
        strategy_id: Optional[str] = None,
        streams: Optional[Dict[str, Any]] = None,
        entry_streams: Optional[Dict[str, Any]] = None,
        news_assessment: Optional[Dict[str, Any]] = None,
        news_impact: str = "none",
        news_reason: str = "",
        social_assessment: Optional[Dict[str, Any]] = None,
        social_risk: str = "none",
        social_reason: str = "",
        portfolio_state: Optional[Dict[str, Any]] = None,
        risk_assessment: Optional[Dict[str, Any]] = None,
        why_trade_summary: str = "",
        why_reasons: Optional[List[str]] = None,
        **extra: Any,
    ) -> Dict[str, Any]:
        now = time.time()
        event_id = self._make_event_id("ENTERED", symbol, now)
        eff_conf = float(entry_confidence if entry_confidence is not None else effective_confidence)
        s_price = float(stop if stop is not None else stop_price)
        t_price = float(target if target is not None else target_price)
        n_assess = dict(news_assessment or {"level": news_impact, "reason": news_reason})
        s_assess = dict(social_assessment or {"level": social_risk, "reason": social_reason})
        w_summary = why_trade_summary or ("; ".join(why_reasons) if why_reasons else "Selected in CIO Scout Tournament")

        record = {
            "schema": "oracle.v2.decision_ledger.v1",
            "event_type": "TRADE_ENTERED",
            "event_id": event_id,
            "timestamp": now,
            "symbol": symbol.upper(),
            "direction": direction.lower(),
            "entry_price": float(entry_price),
            "stop_price": s_price,
            "target_price": t_price,
            "size": float(size),
            "scout_score": round(float(scout_score), 4),
            "effective_confidence": round(eff_conf, 4),
            "learned_conviction_floor": round(float(learned_conviction_floor), 4),
            "tournament_rank": int(tournament_rank),
            "candidates_evaluated": int(candidates_evaluated),
            "regime": str(regime),
            "session": str(session),
            "strategy_id": strategy_id,
            "streams": streams or entry_streams or {},
            "news_assessment": n_assess,
            "news_impact": str(n_assess.get("level") or news_impact or "none"),
            "social_assessment": s_assess,
            "social_risk": str(s_assess.get("level") or social_risk or "none"),
            "portfolio_state": portfolio_state or {},
            "risk_assessment": risk_assessment or {},
            "why_trade_summary": w_summary,
        }
        summary = (
            f"ENTERED #{tournament_rank}/{candidates_evaluated} {direction.upper()} {symbol.upper()} "
            f"(score={scout_score:.3f}, conf={eff_conf:.3f}): {w_summary[:120]}"
        )
        return self._append_record(
            record,
            tags=["oracle_v2", "trade_entered", symbol.upper(), str(regime)],
            summary=summary,
        )

    def record_trade_not_entered(
        self,
        *,
        symbol: str,
        direction: str,
        hypothetical_entry: float = 0.0,
        hypothetical_entry_price: Optional[float] = None,
        hypothetical_stop: float = 0.0,
        hypothetical_target: float = 0.0,
        scout_score: float = 0.0,
        effective_confidence: float = 0.0,
        entry_confidence: Optional[float] = None,
        learned_conviction_floor: float = 0.5,
        tournament_rank: Optional[int] = None,
        candidates_evaluated: int = 1,
        regime: str = "ranging",
        session: str = "london",
        strategy_id: Optional[str] = None,
        stage_rejected: str = "scout",
        rejection_stage: Optional[str] = None,
        reason_code: str = "",
        primary_reason: Optional[str] = None,
        reasons: Optional[List[str]] = None,
        streams: Optional[Dict[str, Any]] = None,
        entry_streams: Optional[Dict[str, Any]] = None,
        news_assessment: Optional[Dict[str, Any]] = None,
        news_impact: Optional[str] = None,
        news_reason: str = "",
        social_assessment: Optional[Dict[str, Any]] = None,
        social_risk: Optional[str] = None,
        social_reason: str = "",
        atr: float = 0.0,
        shadow_observation: bool = False,
        execution_mode: Optional[str] = None,
        broker_symbol: Optional[str] = None,
        **extra: Any,
    ) -> Dict[str, Any]:
        now = time.time()
        event_id = self._make_event_id("SKIPPED", symbol, now)
        h_entry = float(hypothetical_entry_price if hypothetical_entry_price is not None else hypothetical_entry)
        eff_conf = float(entry_confidence if entry_confidence is not None else effective_confidence)
        resolved_reason_code = reason_code or rejection_stage or primary_reason or stage_rejected or "rejected"
        resolved_rejection_stage = rejection_stage or reason_code or stage_rejected or "scout"
        resolved_reasons = list(reasons) if reasons else [primary_reason or resolved_reason_code]
        n_assess = dict(news_assessment or {})
        if news_impact and "level" not in n_assess:
            n_assess["level"] = news_impact
        if news_reason and "reason" not in n_assess:
            n_assess["reason"] = news_reason
        s_assess = dict(social_assessment or {})
        if social_risk and "level" not in s_assess:
            s_assess["level"] = social_risk
        if social_reason and "reason" not in s_assess:
            s_assess["reason"] = social_reason

        resolved_news_impact = str(news_impact or n_assess.get("level") or "none")
        resolved_social_risk = str(social_risk or s_assess.get("level") or "none")

        record = {
            "schema": "oracle.v2.decision_ledger.v1",
            "event_type": "TRADE_NOT_ENTERED",
            "event_id": event_id,
            "timestamp": now,
            "symbol": symbol.upper(),
            "direction": direction.lower(),
            "hypothetical_entry": h_entry,
            "hypothetical_entry_price": h_entry,
            "hypothetical_stop": float(hypothetical_stop or 0.0),
            "hypothetical_target": float(hypothetical_target or 0.0),
            "atr": float(atr or 0.0),
            "scout_score": round(float(scout_score), 4),
            "effective_confidence": round(eff_conf, 4),
            "entry_confidence": round(eff_conf, 4),
            "learned_conviction_floor": round(float(learned_conviction_floor), 4),
            "tournament_rank": tournament_rank,
            "candidates_evaluated": int(candidates_evaluated),
            "regime": str(regime),
            "session": str(session),
            "strategy_id": strategy_id,
            "stage_rejected": stage_rejected,
            "rejection_stage": resolved_rejection_stage,
            "reason_code": resolved_reason_code,
            "primary_reason": primary_reason or (resolved_reasons[0] if resolved_reasons else resolved_reason_code),
            "reasons": resolved_reasons,
            "streams": streams or entry_streams or {},
            "news_assessment": n_assess,
            "news_impact": resolved_news_impact,
            "social_assessment": s_assess,
            "social_risk": resolved_social_risk,
            "counterfactual_evaluated": False,
            "shadow_observation": bool(shadow_observation),
        }
        if execution_mode:
            record["execution_mode"] = str(execution_mode)
        if broker_symbol:
            record["broker_symbol"] = str(broker_symbol)
        summary = (
            f"NOT_ENTERED [{stage_rejected.upper()}:{resolved_reason_code}] {direction.upper()} {symbol.upper()} "
            f"(score={scout_score:.3f}, conf={eff_conf:.3f}): {'; '.join(resolved_reasons)[:120]}"
        )
        return self._append_record(
            record,
            tags=["oracle_v2", "trade_not_entered", stage_rejected, resolved_reason_code, symbol.upper()],
            summary=summary,
        )

    def record_shadow_replay_progress(
        self,
        *,
        original_event_id: str,
        symbol: str,
        last_bar_ts: float,
        bars_observed: int,
        position_state: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Persist resumable state for a still-open shadow observation."""
        now = time.time()
        record = {
            "schema": "oracle.v2.decision_ledger.v1",
            "event_type": "COUNTERFACTUAL_REPLAY_PROGRESS",
            "event_id": self._make_event_id("CF_PROGRESS", symbol, now),
            "original_event_id": str(original_event_id),
            "timestamp": now,
            "symbol": symbol.upper(),
            "last_bar_ts": float(last_bar_ts),
            "bars_observed": max(0, int(bars_observed)),
            "position_state": dict(position_state or {}),
        }
        return self._append_record(
            record,
            tags=["oracle_v2", "counterfactual_progress", "shadow_observation", symbol.upper()],
            summary=f"SHADOW REPLAY PROGRESS {symbol.upper()} ({bars_observed} bars observed)",
        )

    def record_trade_closed(
        self,
        *,
        symbol: str,
        direction: str,
        entry_price: float,
        exit_price: float,
        pnl_r: float,
        won: bool,
        exit_reason: str,
        duration_sec: float,
        entry_regime: str,
        exit_regime: str,
        strategy_id: Optional[str],
        learning_updates: Dict[str, Any],
        close_event_id: Optional[str] = None,
        pnl_basis: Optional[str] = None,
        cost_status: Optional[str] = None,
        source: Optional[str] = None,
    ) -> Dict[str, Any]:
        now = time.time()
        event_id = self._make_event_id("CLOSED", symbol, now)
        outcome_label = "WIN" if won else "LOSS"
        record = {
            "schema": "oracle.v2.decision_ledger.v1",
            "event_type": "TRADE_CLOSED",
            "event_id": event_id,
            "timestamp": now,
            "symbol": symbol.upper(),
            "direction": direction.lower(),
            "entry_price": float(entry_price),
            "exit_price": float(exit_price),
            "pnl_r": round(float(pnl_r), 4),
            "won": bool(won),
            "outcome_label": outcome_label,
            "exit_reason": str(exit_reason),
            "duration_sec": round(float(duration_sec), 1),
            "entry_regime": str(entry_regime),
            "exit_regime": str(exit_regime),
            "strategy_id": strategy_id,
            "close_event_id": close_event_id,
            "pnl_basis": pnl_basis,
            "cost_status": cost_status,
            "outcome_source": source,
            "learning_updates": learning_updates,
        }
        summary = (
            f"CLOSED {outcome_label} {direction.upper()} {symbol.upper()} "
            f"{pnl_r:+.2f}R ({exit_reason}) in {duration_sec / 60.0:.1f}m"
        )
        return self._append_record(
            record,
            tags=["oracle_v2", "trade_closed", outcome_label.lower(), symbol.upper()],
            summary=summary,
        )

    def record_counterfactual_replay(
        self,
        *,
        original_event_id: str,
        symbol: str,
        direction: str,
        stage_rejected: str,
        reason_code: str,
        would_have_won: bool,
        counterfactual_r: float,
        classification: str,  # "AVOIDED_LOSS" | "MISSED_WINNER" | "NEUTRAL"
        learning_adjustments: Dict[str, Any],
        strategy_id: Optional[str] = None,
        shadow_observation: Optional[bool] = None,
        entry_session: Optional[str] = None,
        exit_price: Optional[float] = None,
        exit_reason: Optional[str] = None,
        bars_observed: Optional[int] = None,
        data_source: Optional[str] = None,
        data_timeframe: Optional[str] = None,
        pnl_basis: Optional[str] = None,
        ambiguous_bar: Optional[bool] = None,
        final_stop_price: Optional[float] = None,
        max_favorable_excursion_r: Optional[float] = None,
        max_adverse_excursion_r: Optional[float] = None,
        management_actions: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        now = time.time()
        event_id = self._make_event_id("CF_REPLAY", symbol, now)
        record: Dict[str, Any] = {
            "schema": "oracle.v2.decision_ledger.v1",
            "event_type": "COUNTERFACTUAL_REPLAY",
            "event_id": event_id,
            "original_event_id": original_event_id,
            "timestamp": now,
            "symbol": symbol.upper(),
            "direction": direction.lower(),
            "stage_rejected": stage_rejected,
            "reason_code": reason_code,
            "would_have_won": bool(would_have_won),
            "counterfactual_r": round(float(counterfactual_r), 4),
            "classification": classification,
            "learning_adjustments": learning_adjustments,
        }
        if strategy_id is not None:
            record["strategy_id"] = strategy_id
        if shadow_observation is not None:
            record["shadow_observation"] = bool(shadow_observation)
        if entry_session is not None:
            record["entry_session"] = str(entry_session)
        if exit_price is not None:
            record["exit_price"] = float(exit_price)
        if exit_reason is not None:
            record["exit_reason"] = str(exit_reason)
        if bars_observed is not None:
            record["bars_observed"] = max(0, int(bars_observed))
        if data_source is not None:
            record["data_source"] = str(data_source)
        if data_timeframe is not None:
            record["data_timeframe"] = str(data_timeframe)
        if pnl_basis is not None:
            record["pnl_basis"] = str(pnl_basis)
        if ambiguous_bar is not None:
            record["ambiguous_bar"] = bool(ambiguous_bar)
        if final_stop_price is not None:
            record["final_stop_price"] = float(final_stop_price)
        if max_favorable_excursion_r is not None:
            record["max_favorable_excursion_r"] = float(max_favorable_excursion_r)
        if max_adverse_excursion_r is not None:
            record["max_adverse_excursion_r"] = float(max_adverse_excursion_r)
        if management_actions is not None:
            record["management_actions"] = list(management_actions)
        summary = (
            f"COUNTERFACTUAL {classification} on {symbol.upper()} ({original_event_id}): "
            f"would have realized {counterfactual_r:+.2f}R after {stage_rejected}:{reason_code}"
        )
        return self._append_record(
            record,
            tags=["oracle_v2", "counterfactual_replay", classification.lower(), symbol.upper()],
            summary=summary,
        )

    def record_counterfactual_replay_invalidated(
        self,
        *,
        original_event_id: str,
        symbol: str,
        reason_code: str = "price_scale_mismatch",
        details: str = "",
    ) -> Dict[str, Any]:
        now = time.time()
        event_id = self._make_event_id("CF_INVALIDATED", symbol, now)
        record = {
            "schema": "oracle.v2.decision_ledger.v1",
            "event_type": "COUNTERFACTUAL_REPLAY_INVALIDATED",
            "event_id": event_id,
            "original_event_id": str(original_event_id),
            "timestamp": now,
            "symbol": symbol.upper(),
            "reason_code": str(reason_code),
            "details": str(details),
        }
        summary = (
            f"COUNTERFACTUAL INVALIDATED on {symbol.upper()} ({original_event_id}): {reason_code}"
        )
        return self._append_record(
            record,
            tags=["oracle_v2", "counterfactual_invalidated", symbol.upper()],
            summary=summary,
        )

    def expose_failure(
        self,
        *,
        component: str,
        operation: str,
        error_type: str,
        error_message: str,
        symbol: Optional[str] = None,
        severity: str = "ERROR",
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Constitutional Mandate: Failure is never hidden. Every failure is
        explicitly surfaced in logs, persisted to the decision ledger, and
        stored in Chronicle.
        """
        now = time.time()
        sym = (symbol or "SYSTEM").upper()
        event_id = self._make_event_id("FAILURE", sym, now)
        record = {
            "schema": "oracle.v2.decision_ledger.v1",
            "event_type": "SYSTEM_FAILURE_EXPOSED",
            "event_id": event_id,
            "timestamp": now,
            "severity": severity.upper(),
            "component": component,
            "operation": operation,
            "symbol": sym,
            "error_type": error_type,
            "error_message": error_message,
            "context": context or {},
        }
        log.error(
            "[ORACLE_V2_FAILURE_EXPOSED] [%s] component=%s op=%s symbol=%s error=%s: %s",
            severity.upper(),
            component,
            operation,
            sym,
            error_type,
            error_message,
        )
        summary = f"FAILURE EXPOSED [{severity.upper()}] {component}.{operation} ({sym}): {error_type}: {error_message[:120]}"
        return self._append_record(
            record,
            tags=["oracle_v2", "failure_exposed", component, sym],
            summary=summary,
        )

    def read_all(self, event_type: Optional[str] = None, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        if not self.ledger_path.exists():
            return []
        records: List[Dict[str, Any]] = []
        with self._lock:
            for raw_line in self.ledger_path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError as exc:
                    log.error("[ORACLE_V2_FAILURE_EXPOSED] Corrupted line in decision ledger: %s", exc)
                    continue
                if event_type and item.get("event_type") != event_type:
                    continue
                records.append(item)
        if limit is not None and limit > 0:
            return records[-limit:]
        return records

    def load_records(self, event_type: Optional[str] = None, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        """Alias for read_all(event_type=..., limit=...)."""
        return self.read_all(event_type=event_type, limit=limit)

    def unentered_trades_pending_replay(
        self, max_items: int = 50, shadow_only: bool = False
    ) -> List[Dict[str, Any]]:
        """
        Return TRADE_NOT_ENTERED records that have valid hypothetical entry/stop/target
        levels and have not yet been replayed by Chronicle Night Research / Forge Shadow Runner.
        """
        all_records = self.read_all()
        replayed_ids = {
            r.get("original_event_id")
            for r in all_records
            if r.get("event_type") == "COUNTERFACTUAL_REPLAY" and r.get("original_event_id")
        }
        progress_by_id: Dict[str, Dict[str, Any]] = {}
        for rec in all_records:
            if rec.get("event_type") == "COUNTERFACTUAL_REPLAY_PROGRESS" and rec.get("original_event_id"):
                progress_by_id[str(rec["original_event_id"])] = rec
        pending = []
        for rec in all_records:
            if rec.get("event_type") != "TRADE_NOT_ENTERED":
                continue
            if shadow_only and not rec.get("shadow_observation"):
                continue
            if rec.get("event_id") in replayed_ids:
                continue
            if float(rec.get("hypothetical_entry") or 0.0) <= 0:
                continue
            if float(rec.get("hypothetical_stop") or 0.0) <= 0:
                continue
            progress = progress_by_id.get(str(rec.get("event_id") or ""))
            if progress:
                rec = dict(rec)
                rec["_shadow_bars_observed"] = int(progress.get("bars_observed") or 0)
                rec["_shadow_last_bar_ts"] = progress.get("last_bar_ts")
                rec["_shadow_position_state"] = dict(progress.get("position_state") or {})
                rec["_shadow_progress_at"] = float(progress.get("timestamp") or 0.0)
            else:
                rec = dict(rec)
                rec["_shadow_progress_at"] = 0.0
            pending.append(rec)
        if shadow_only:
            pending.sort(key=lambda item: (float(item.get("_shadow_progress_at") or 0.0),
                                           float(item.get("timestamp") or 0.0)))
            return pending[:max_items]
        return pending[-max_items:]

    def summarize_diagnostics(self) -> Dict[str, Any]:
        """
        Aggregate win/loss performance, unentered trade reasons, counterfactual
        lessons, and exposed failures for Oracle <-> Atlas <-> Forge reviews.
        """
        all_records = self.read_all()
        entered = [r for r in all_records if r.get("event_type") == "TRADE_ENTERED"]
        closed = [r for r in all_records if r.get("event_type") == "TRADE_CLOSED"]
        not_entered = [r for r in all_records if r.get("event_type") == "TRADE_NOT_ENTERED"]
        replays = [r for r in all_records if r.get("event_type") == "COUNTERFACTUAL_REPLAY"]
        failures = [r for r in all_records if r.get("event_type") == "SYSTEM_FAILURE_EXPOSED"]

        by_symbol_regime: Dict[str, Dict[str, Any]] = {}
        for c in closed:
            key = f"{c.get('symbol', 'UNKNOWN')}::{c.get('entry_regime', 'unknown')}"
            bucket = by_symbol_regime.setdefault(
                key,
                {
                    "symbol": c.get("symbol", "UNKNOWN"),
                    "regime": c.get("entry_regime", "unknown"),
                    "trades": 0,
                    "wins": 0,
                    "losses": 0,
                    "total_r": 0.0,
                    "exit_reasons": {},
                },
            )
            bucket["trades"] += 1
            if c.get("won"):
                bucket["wins"] += 1
            else:
                bucket["losses"] += 1
            bucket["total_r"] = round(bucket["total_r"] + float(c.get("pnl_r", 0.0)), 4)
            er = str(c.get("exit_reason", "unknown"))
            bucket["exit_reasons"][er] = bucket["exit_reasons"].get(er, 0) + 1

        losing_buckets = [
            {
                **b,
                "win_rate": round(b["wins"] / b["trades"], 4) if b["trades"] else 0.0,
                "expectancy_r": round(b["total_r"] / b["trades"], 4) if b["trades"] else 0.0,
            }
            for b in by_symbol_regime.values()
            if b["trades"] > 0 and b["total_r"] < 0
        ]
        losing_buckets.sort(key=lambda item: item["total_r"])

        skip_reasons: Dict[str, int] = {}
        for ne in not_entered:
            code = f"{ne.get('stage_rejected', 'unknown')}:{ne.get('reason_code', 'unknown')}"
            skip_reasons[code] = skip_reasons.get(code, 0) + 1

        missed_winners = [r for r in replays if r.get("classification") == "MISSED_WINNER"]
        avoided_losses = [r for r in replays if r.get("classification") == "AVOIDED_LOSS"]

        wins_count = sum(1 for c in closed if c.get("won"))
        losses_count = sum(1 for c in closed if not c.get("won"))
        pending_cf = len(self.unentered_trades_pending_replay(max_items=500))

        return {
            "total_events": len(all_records),
            "trades_entered": len(entered),
            "trades_closed": len(closed),
            "wins": wins_count,
            "losses": losses_count,
            "trades_not_entered": len(not_entered),
            "counterfactuals_replayed": len(replays),
            "missed_winners_count": len(missed_winners),
            "avoided_losses_count": len(avoided_losses),
            "counterfactual_replays": {
                "total_replayed": len(replays),
                "missed_winners": len(missed_winners),
                "avoided_losses": len(avoided_losses),
                "pending_unreplayed": pending_cf,
            },
            "exposed_failures_count": len(failures),
            "exposed_system_failures": len(failures),
            "recent_failures": failures[-10:],
            "skip_reason_counts": skip_reasons,
            "no_trade_reasons": skip_reasons,
            "losing_symbol_regimes": losing_buckets,
            "by_symbol_regime": by_symbol_regime,
        }

    def summary(self, window_sec: Optional[float] = None) -> Dict[str, Any]:
        """Return full diagnostic summary of the Decision Ledger."""
        return self.summarize_diagnostics()

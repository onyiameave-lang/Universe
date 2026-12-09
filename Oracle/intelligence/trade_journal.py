"""
Oracle Trade Journal
====================
Roadmap Phase 3 ("Build Better Intelligence") groundwork: Trade
Explainability. Every trade decision -- entered, held, or rejected --
already has real reasons computed (risk.evaluate()'s rejection list,
News/Social Intelligence's level+reason, entry_streams' per-source
breakdown) but none of it was being kept anywhere reviewable; it only
ever appeared in transient log lines. This module makes that reviewable:
every decision is written first to a local append-only journal, then mirrored
asynchronously to Chronicle. Entries link to their eventual outcome.

Design
------
Chronicle's memory store is append-only (no in-place update), so an
entry and its later outcome are two SEPARATE memory records, linked by a
shared `journal_id` tag rather than editing the original. Chronicle's own
autolink/search can then reconstruct the pair (or a caller can
`memory.search` by the journal_id tag directly).

Chronicle mirroring uses stable memory IDs and disables autolinking for
these events. A journal write must not run a full vector-store search on
Oracle's trade-decision thread.

If Chronicle is unavailable, the local journal remains available and the
trade decision continues. Chronicle retries pending outbox records in the
background.
"""
from __future__ import annotations

import logging
import json
import os
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

log = logging.getLogger("oracle.trade_journal")


class TradeJournal:
    def __init__(self, chronicle_client=None, storage_path=None):
        self.chronicle = chronicle_client
        self.path = Path(storage_path) if storage_path else (
            Path(__file__).resolve().parents[1] / "memory" / "trade_journal.jsonl"
        )
        self.outbox_path = self.path.with_name("trade_journal_chronicle_outbox.jsonl")
        self._lock = threading.RLock()
        self._worker_lock = threading.Lock()
        self._worker: Optional[threading.Thread] = None
        if self.chronicle is not None and self.outbox_path.exists():
            self._start_worker()

    # -- local journal + asynchronous Chronicle mirror ---------------------

    def _write(self, content: str, summary: str, tags: List[str]) -> None:
        event_id = uuid.uuid4().hex
        entry = {
            "event_id": event_id,
            "timestamp": time.time(),
            "content": content,
            "summary": summary,
            "tags": tags,
        }
        try:
            line = json.dumps(entry, sort_keys=True, ensure_ascii=False)
            with self._lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
                    fh.flush()
                if self.chronicle is not None:
                    with self.outbox_path.open("a", encoding="utf-8") as fh:
                        fh.write(line + "\n")
                        fh.flush()
                        os.fsync(fh.fileno())
            if self.chronicle is not None:
                self._start_worker()
        except Exception as exc:
            log.error("Trade journal local/outbox write failed: %s", exc, exc_info=True)

    def _start_worker(self) -> None:
        with self._worker_lock:
            if self._worker is not None and self._worker.is_alive():
                return
            self._worker = threading.Thread(
                target=self._drain_outbox, name="oracle-trade-journal-chronicle-sync",
                daemon=True,
            )
            self._worker.start()

    def _read_outbox(self) -> List[Dict[str, Any]]:
        with self._lock:
            try:
                lines = self.outbox_path.read_text(encoding="utf-8").splitlines()
            except FileNotFoundError:
                return []
        entries = []
        for line in lines:
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                log.error("Invalid JSON in trade journal Chronicle outbox")
                continue
            if isinstance(item, dict) and item.get("event_id"):
                entries.append(item)
        return entries

    def _ack_outbox(self, event_ids: set[str]) -> None:
        if not event_ids:
            return
        with self._lock:
            try:
                lines = self.outbox_path.read_text(encoding="utf-8").splitlines()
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
                prefix=f".{self.outbox_path.name}.", suffix=".tmp",
                dir=str(self.outbox_path.parent),
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                    if remaining:
                        fh.write("\n".join(remaining) + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(temp_name, self.outbox_path)
            finally:
                try:
                    os.unlink(temp_name)
                except FileNotFoundError:
                    pass

    def _drain_outbox(self) -> None:
        entries = self._read_outbox()
        synced_ids = set()
        for entry in entries:
            try:
                store_memory = getattr(self.chronicle, "store_memory", None)
                if not callable(store_memory):
                    raise RuntimeError("Chronicle client has no direct store_memory API")
                result = store_memory(
                    content=entry["content"], pillar="episodic", domain="trade_journal",
                    summary=entry["summary"], tags=entry["tags"],
                    source_repository="oracle", memory_id=f"trade-journal-{entry['event_id']}",
                    autolink=False,
                )
                if isinstance(result, dict) and result.get("status") not in (None, "complete", "stored"):
                    raise RuntimeError(str(result.get("message") or result.get("status")))
                synced_ids.add(str(entry["event_id"]))
            except Exception as exc:
                log.error("Trade journal Chronicle sync failed for %s: %s",
                          entry.get("event_id"), exc)
                break
        self._ack_outbox(synced_ids)
        with self._worker_lock:
            self._worker = None
        if len(synced_ids) < len(entries):
            retry = threading.Timer(30.0, self._start_worker)
            retry.name = "oracle-trade-journal-chronicle-retry"
            retry.daemon = True
            retry.start()
        elif self._read_outbox():
            # A concurrent append may have arrived after the batch read.
            self._start_worker()

    @staticmethod
    def _new_journal_id(symbol: str) -> str:
        return f"{symbol}-{int(time.time())}"

    # -- public API --------------------------------------------------------

    def log_entry(self, symbol: str, direction: str, confidence: float, regime: str,
                  news_level: str, news_reason: str, social_level: str, social_reason: str,
                  entry_streams: Optional[Dict[str, Any]], size: float) -> str:
        """Call once, right when a trade actually opens. Returns a
        journal_id -- keep it (e.g. on the Position) so log_outcome() can
        link back to this exact entry later."""
        journal_id = self._new_journal_id(symbol)
        news_line = f"News: {news_level} — {news_reason}" if news_level != "none" \
            else "News: nothing significant at entry"
        social_line = f"Social: {social_level} — {social_reason}" if social_level != "none" \
            else "Social: no notable coordinated activity at entry"
        streams_line = ", ".join(f"{k}={v}" for k, v in (entry_streams or {}).items()) or "n/a"
        content = (
            f"ENTERED {direction.upper()} {symbol} | confidence={confidence:.2f} "
            f"regime={regime} size={size}\n{news_line}\n{social_line}\n"
            f"Signal breakdown: {streams_line}"
        )
        self._write(content, f"Entered {direction} {symbol} at {confidence:.0%} confidence",
                    ["trade_journal", "entry", symbol, journal_id])
        return journal_id

    def log_hold(self, symbol: str, reason: str, confidence: float, regime: str) -> None:
        """Call from the Continuous Trade Manager's poll loop when a HOLD
        decision fires. Callers should dedup (only call when `reason`
        differs from the last one journaled for this position) -- holds
        fire every poll cycle, and journaling an identical reason every
        15 seconds would drown out everything else."""
        content = f"HELD {symbol} | confidence={confidence:.2f} regime={regime}\nReason: {reason}"
        self._write(content, f"Held {symbol}: {reason[:80]}",
                    ["trade_journal", "hold", symbol])

    def log_rejection(self, symbol: str, direction: str, confidence: float,
                       reasons: List[str]) -> None:
        """Call when risk.evaluate() rejects a proposed trade (approved=False)."""
        reasons_text = "; ".join(reasons) if reasons else "no reason given"
        content = (f"REJECTED {direction.upper()} {symbol} | confidence={confidence:.2f}\n"
                   f"Reasons: {reasons_text}")
        self._write(content, f"Rejected {direction} {symbol}: {reasons_text[:80]}",
                    ["trade_journal", "rejection", symbol])

    def log_outcome(self, journal_id: str, symbol: str, won: bool, pnl_r: float,
                     exit_reason: str, lesson: str = "") -> None:
        """Call once a trade closes (from TradeLearningEngine.record_close()).
        Links back to the original log_entry() call via journal_id -- a
        SEPARATE memory record (Chronicle is append-only), correlated by
        the shared journal_id tag rather than edited in place."""
        result = "WIN" if won else "LOSS"
        content = (f"OUTCOME for {journal_id}: {result} {pnl_r:+.2f}R on {symbol}\n"
                   f"Exit reason: {exit_reason}")
        if lesson:
            content += f"\nLesson: {lesson}"
        self._write(content, f"{result} {pnl_r:+.2f}R on {symbol} ({journal_id})",
                    ["trade_journal", "outcome", symbol, journal_id, result.lower()])

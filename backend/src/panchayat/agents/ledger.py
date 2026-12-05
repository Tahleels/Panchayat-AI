"""Persistent SQLite quota ledger, embedding/evidence caches, and per-session routing telemetry."""

from __future__ import annotations

import contextvars
import hashlib
import json
import re
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _today_utc() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def normalize_query(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _hash_key(*parts: str) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


@dataclass
class FailoverRecord:
    from_model: str
    to_model: str
    reason: str


@dataclass
class SessionTelemetry:
    """Live per-session resilience metrics surfaced to the UI for transparency."""

    tier: str = "standard"
    search_calls: int = 0
    saved_calls: int = 0
    json_calls: int = 0
    embed_calls: int = 0
    cache_hits: int = 0
    models_used: dict[str, int] = field(default_factory=dict)
    retrieval_sources: list[str] = field(default_factory=list)
    failovers: list[dict[str, str]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record_model_call(self, model: str, *, grounded: bool = False) -> None:
        with self._lock:
            self.models_used[model] = self.models_used.get(model, 0) + 1
            if grounded:
                self.search_calls += 1
            else:
                self.json_calls += 1

    def record_saved_call(self, count: int = 1) -> None:
        with self._lock:
            self.saved_calls += count

    def record_cache_hit(self, count: int = 1) -> None:
        with self._lock:
            self.cache_hits += count

    def record_embed_call(self, count: int = 1) -> None:
        with self._lock:
            self.embed_calls += count

    def record_source(self, source: str) -> None:
        with self._lock:
            if source and source not in self.retrieval_sources:
                self.retrieval_sources.append(source)

    def record_failover(self, from_model: str, to_model: str, reason: str) -> None:
        with self._lock:
            entry = {"from": from_model, "to": to_model, "reason": reason}
            if entry not in self.failovers:
                self.failovers.append(entry)

    def to_payload(self) -> dict[str, Any]:
        with self._lock:
            return {
                "tier": self.tier,
                "search_calls": self.search_calls,
                "saved_calls": self.saved_calls,
                "json_calls": self.json_calls,
                "embed_calls": self.embed_calls,
                "cache_hits": self.cache_hits,
                "models_used": dict(self.models_used),
                "retrieval_sources": list(self.retrieval_sources),
                "failovers": list(self.failovers),
            }


_ACTIVE_TELEMETRY: contextvars.ContextVar[SessionTelemetry | None] = contextvars.ContextVar(
    "panchayat_active_telemetry", default=None
)


def current_telemetry() -> SessionTelemetry | None:
    return _ACTIVE_TELEMETRY.get()


def set_telemetry(telemetry: SessionTelemetry | None) -> contextvars.Token[SessionTelemetry | None]:
    return _ACTIVE_TELEMETRY.set(telemetry)


def reset_telemetry(token: contextvars.Token[SessionTelemetry | None]) -> None:
    _ACTIVE_TELEMETRY.reset(token)


class ResilienceLedger:
    """Thread-safe SQLite store for quota blocks, embedding vectors, and retrieved evidence."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._path = str(db_path)
        if self._path != ":memory:":
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS quota_state (
                    model TEXT NOT NULL,
                    day TEXT NOT NULL,
                    requests INTEGER NOT NULL DEFAULT 0,
                    blocked_until REAL NOT NULL DEFAULT 0.0,
                    daily_exhausted INTEGER NOT NULL DEFAULT 0,
                    last_reason TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (model, day)
                );
                CREATE TABLE IF NOT EXISTS embedding_cache (
                    cache_key TEXT PRIMARY KEY,
                    model TEXT NOT NULL,
                    task_type TEXT NOT NULL,
                    vector_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS evidence_cache (
                    query_key TEXT PRIMARY KEY,
                    query TEXT NOT NULL,
                    background TEXT NOT NULL,
                    evidence_json TEXT NOT NULL,
                    source TEXT NOT NULL,
                    expires_at REAL NOT NULL
                );
                """
            )
            self._conn.commit()

    # ------------------------------------------------------------------ quota ledger

    def record_request(self, model: str) -> None:
        day = _today_utc()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO quota_state (model, day, requests)
                VALUES (?, ?, 1)
                ON CONFLICT(model, day) DO UPDATE SET requests = requests + 1
                """,
                (model, day),
            )
            self._conn.commit()

    def record_block(self, model: str, seconds: float, *, daily: bool = False, reason: str = "") -> None:
        day = _today_utc()
        until = time.time() + max(0.0, seconds)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO quota_state (model, day, requests, blocked_until, daily_exhausted, last_reason)
                VALUES (?, ?, 0, ?, ?, ?)
                ON CONFLICT(model, day) DO UPDATE SET
                    blocked_until = MAX(blocked_until, excluded.blocked_until),
                    daily_exhausted = MAX(daily_exhausted, excluded.daily_exhausted),
                    last_reason = excluded.last_reason
                """,
                (model, day, until, 1 if daily else 0, reason[:200]),
            )
            self._conn.commit()

    def active_blocks(self) -> dict[str, float]:
        """Return ``{model: remaining_seconds}`` for blocks still active right now."""
        now = time.time()
        day = _today_utc()
        with self._lock:
            rows = self._conn.execute(
                "SELECT model, blocked_until FROM quota_state WHERE day = ? AND blocked_until > ?",
                (day, now),
            ).fetchall()
        return {m: max(0.0, until - now) for m, until in rows}

    def is_daily_exhausted(self, model: str) -> bool:
        day = _today_utc()
        now = time.time()
        with self._lock:
            row = self._conn.execute(
                "SELECT daily_exhausted, blocked_until FROM quota_state WHERE model = ? AND day = ?",
                (model, day),
            ).fetchone()
        return bool(row and row[0] and row[1] > now)

    def clear_blocks(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM quota_state")
            self._conn.commit()

    # ------------------------------------------------------------------ embedding cache

    def get_embedding(self, model: str, task_type: str, text: str) -> list[float] | None:
        key = _hash_key(model, task_type, text)
        with self._lock:
            row = self._conn.execute(
                "SELECT vector_json FROM embedding_cache WHERE cache_key = ?", (key,)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def put_embedding(self, model: str, task_type: str, text: str, vector: list[float]) -> None:
        key = _hash_key(model, task_type, text)
        payload = json.dumps(vector)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO embedding_cache (cache_key, model, task_type, vector_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET vector_json = excluded.vector_json
                """,
                (key, model, task_type, payload, time.time()),
            )
            self._conn.commit()

    # ------------------------------------------------------------------ evidence cache

    def get_evidence(self, query: str) -> tuple[str, list[dict[str, Any]], str] | None:
        key = _hash_key("ev", normalize_query(query))
        now = time.time()
        with self._lock:
            row = self._conn.execute(
                "SELECT background, evidence_json, source, expires_at FROM evidence_cache WHERE query_key = ?",
                (key,),
            ).fetchone()
        if not row:
            return None
        if row[3] <= now:
            with self._lock:
                self._conn.execute("DELETE FROM evidence_cache WHERE query_key = ?", (key,))
                self._conn.commit()
            return None
        return row[0], json.loads(row[1]), row[2]

    def put_evidence(
        self, query: str, background: str, evidence: list[dict[str, Any]], source: str, ttl_s: int = 86400
    ) -> None:
        if ttl_s <= 0:
            return
        norm = normalize_query(query)
        key = _hash_key("ev", norm)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO evidence_cache (query_key, query, background, evidence_json, source, expires_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(query_key) DO UPDATE SET
                    background = excluded.background,
                    evidence_json = excluded.evidence_json,
                    source = excluded.source,
                    expires_at = excluded.expires_at
                """,
                (key, norm, background, json.dumps(evidence), source, time.time() + ttl_s),
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()


_LEDGERS: dict[str, ResilienceLedger] = {}
_LEDGER_LOCK = threading.Lock()


def get_ledger(db_path: str | Path | None) -> ResilienceLedger:
    key = str(db_path) if db_path else ":memory:"
    with _LEDGER_LOCK:
        ledger = _LEDGERS.get(key)
        if ledger is None:
            ledger = ResilienceLedger(key)
            _LEDGERS[key] = ledger
        return ledger


def reset_ledgers() -> None:
    with _LEDGER_LOCK:
        for ledger in _LEDGERS.values():
            ledger.clear_blocks()

"""Append-only per-session event log (the SSE source of truth) with a single writer per session.

``InMemoryEventLog`` serves dev/tests. ``FirestoreEventLog`` writes ``sessions/{sid}/events/{seq:08d}``
with ``create()``, so a retried append can never duplicate or reorder an event.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any, Protocol

from panchayat.contracts.events import CouncilEvent, EventType


class EventLog(Protocol):
    async def append(self, event: CouncilEvent) -> None: ...
    async def last_seq(self, sid: str) -> int: ...
    def subscribe(self, sid: str, after_seq: int = 0) -> AsyncIterator[CouncilEvent]: ...


class InMemoryEventLog:
    def __init__(self) -> None:
        self._events: dict[str, list[CouncilEvent]] = defaultdict(list)
        self._cond: dict[str, asyncio.Condition] = defaultdict(asyncio.Condition)

    async def append(self, event: CouncilEvent) -> None:
        log = self._events[event.sid]
        if log and event.seq != log[-1].seq + 1:
            raise ValueError(f"non-contiguous seq {event.seq} after {log[-1].seq}")
        log.append(event)
        async with self._cond[event.sid]:
            self._cond[event.sid].notify_all()

    async def last_seq(self, sid: str) -> int:
        return self._events[sid][-1].seq if self._events[sid] else 0

    def events(self, sid: str) -> list[CouncilEvent]:
        return list(self._events[sid])

    async def subscribe(self, sid: str, after_seq: int = 0) -> AsyncIterator[CouncilEvent]:
        cursor = after_seq
        while True:
            pending = [e for e in self._events[sid] if e.seq > cursor]
            for e in pending:
                cursor = e.seq
                yield e
                if e.type == "session.status" and e.payload.get("status") in {"completed", "failed", "replayed"}:
                    return
            async with self._cond[sid]:
                await self._cond[sid].wait_for(lambda c=cursor: bool(self._events[sid]) and self._events[sid][-1].seq > c)


class FirestoreEventLog:
    def __init__(self, db: Any) -> None:  # google.cloud.firestore.AsyncClient
        self._db = db

    def _col(self, sid: str) -> Any:
        return self._db.collection("sessions").document(sid).collection("events")

    async def append(self, event: CouncilEvent) -> None:
        await self._col(event.sid).document(f"{event.seq:08d}").create(event.model_dump(mode="json"))

    async def last_seq(self, sid: str) -> int:
        from google.cloud.firestore import Query

        docs = await self._col(sid).order_by("seq", direction=Query.DESCENDING).limit(1).get()
        return docs[0].to_dict()["seq"] if docs else 0

    async def subscribe(self, sid: str, after_seq: int = 0) -> AsyncIterator[CouncilEvent]:
        # Replay then tail. Production fans out one listener per session per API instance (see §8.1);
        # this polling tail keeps the scaffold dependency-free and correct.
        cursor = after_seq
        while True:
            docs = await self._col(sid).where("seq", ">", cursor).order_by("seq").limit(200).get()
            for d in docs:
                e = CouncilEvent.model_validate(d.to_dict())
                cursor = e.seq
                yield e
                if e.type == "session.status" and e.payload.get("status") in {"completed", "failed", "replayed"}:
                    return
            if not docs:
                await asyncio.sleep(0.3)


class Emitter:
    """The single writer for one session: owns the sequence counter."""

    def __init__(self, sid: str, log: EventLog, start_seq: int = 0) -> None:
        self.sid = sid
        self._log = log
        self._seq = start_seq
        self._lock = asyncio.Lock()

    async def emit(self, type_: EventType, ephemeral: bool = False, **payload: Any) -> CouncilEvent:
        async with self._lock:
            self._seq += 1
            event = CouncilEvent(sid=self.sid, seq=self._seq, type=type_, ephemeral=ephemeral, payload=payload)
            await self._log.append(event)
            return event

"""Tier-1 durable mirror: checkpoint the live blackboard at every round boundary.

ADK ``session.state['bb']`` is authoritative while the orchestrator holds the session lease; this mirror
lets a retried Cloud Task resume, and lets the API serve snapshots without replaying the whole log.
"""

from __future__ import annotations

from typing import Any, Protocol

from panchayat.contracts.council import Blackboard, utcnow


class Checkpointer(Protocol):
    async def save(self, bb: Blackboard, *, seq: int, status: str) -> None: ...
    async def load(self, sid: str) -> Blackboard | None: ...


class InMemoryCheckpointer:
    def __init__(self) -> None:
        self.snapshots: dict[str, dict[str, Any]] = {}

    async def save(self, bb: Blackboard, *, seq: int, status: str) -> None:
        self.snapshots[bb.session_id] = {"bb": bb.model_dump(mode="json"), "seq": seq, "status": status}

    async def load(self, sid: str) -> Blackboard | None:
        snap = self.snapshots.get(sid)
        return Blackboard.model_validate(snap["bb"]) if snap else None


class FirestoreCheckpointer:
    def __init__(self, db: Any) -> None:
        self._db = db

    async def save(self, bb: Blackboard, *, seq: int, status: str) -> None:
        sref = self._db.collection("sessions").document(bb.session_id)
        batch = self._db.batch()
        batch.set(sref, {
            "status": status, "round": bb.round, "seq": seq, "updated_at": utcnow(),
            "blackboard": bb.model_dump(mode="json", exclude={"turns"}),  # turns go to the subcollection
        }, merge=True)
        for t in bb.turns.values():  # idempotent keys: re-saving a round rewrites, never duplicates
            batch.set(sref.collection("turns").document(t.turn_id), t.model_dump(mode="json"))
        await batch.commit()

    async def load(self, sid: str) -> Blackboard | None:
        sref = self._db.collection("sessions").document(sid)
        snap = await sref.get()
        if not snap.exists:
            return None
        data = snap.to_dict()["blackboard"]
        data["turns"] = {t.id: t.to_dict() async for t in sref.collection("turns").stream()}
        return Blackboard.model_validate(data)

"""Orchestrator: owns the ADK Runner, per-session runtimes, and the interjection inbox."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Literal

from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from panchayat.agents.ledger import reset_telemetry, set_telemetry
from panchayat.agents.registry import default_registry
from panchayat.config import Settings
from panchayat.contracts.council import Interjection
from panchayat.council import runtime as rt_mod
from panchayat.council.debate_loop import build_council_workflow
from panchayat.council.runtime import BB_KEY, SessionRuntime
from panchayat.council.steering import SteeringChannel
from panchayat.events.log import Emitter, EventLog, InMemoryEventLog
from panchayat.memory.embeddings import Embedder, make_embedder
from panchayat.memory.long_term import LongTermMemory
from panchayat.memory.short_term import Checkpointer, InMemoryCheckpointer
from panchayat.memory.store import InMemoryVectorStore, VectorStore

log = logging.getLogger(__name__)
APP_NAME = "panchayat"
Visibility = Literal["private", "unlisted", "public"]


@dataclass
class Backends:
    events: EventLog
    vectors: VectorStore
    checkpointer: Checkpointer
    embedder: Embedder

    @classmethod
    def for_settings(cls, settings: Settings) -> Backends:
        if settings.backend == "firestore":
            from google.cloud import firestore

            from panchayat.events.log import FirestoreEventLog
            from panchayat.memory.short_term import FirestoreCheckpointer
            from panchayat.memory.store import FirestoreVectorStore

            db = firestore.AsyncClient(project=settings.gcp_project, database=settings.firestore_database)
            return cls(FirestoreEventLog(db), FirestoreVectorStore(db), FirestoreCheckpointer(db),
                       make_embedder(settings))
        return cls(InMemoryEventLog(), InMemoryVectorStore(), InMemoryCheckpointer(), make_embedder(settings))


def failure_kind(exc: BaseException) -> str:
    from panchayat.agents.models import _chain  # ADK wraps node failures; classify the root cause

    text = " ".join(f"{type(e).__name__} {e}" for e in _chain(exc))
    if "RESOURCE_EXHAUSTED" in text or "429" in text or "ResourceExhausted" in text:
        return "quota"
    if "PERMISSION_DENIED" in text or "API_KEY" in text or "403" in text or "401" in text:
        return "auth"
    if "NOT_FOUND" in text and "model" in text.lower():
        return "model"
    return "internal"


def describe_failure(exc: BaseException) -> str:
    return {
        "quota": "Gemini quota exhausted. The free tier is rate-limited per minute and per day; "
        "wait a minute and retry, lower MODEL_RPM / MAX_SPECIALISTS, or set FAKE_LLM=1 for offline runs",
        "auth": "Gemini rejected the API key. Check GOOGLE_API_KEY in backend/.env",
        "model": "The configured model is not available to this key. Check MODEL_REASONING / MODEL_FAST",
    }.get(failure_kind(exc), f"internal error ({type(exc).__name__}). See the backend logs")


class CouncilService:
    def __init__(self, settings: Settings, backends: Backends | None = None) -> None:
        self.settings = settings
        self.backends = backends or Backends.for_settings(settings)
        self.memory = LongTermMemory(self.backends.vectors, self.backends.embedder, settings)
        self.sessions = InMemorySessionService()
        self.runner = Runner(node=build_council_workflow(settings), app_name=APP_NAME,
                             session_service=self.sessions)
        self._persona_vectors: dict[str, list[float]] = {}  # shared embedding cache across sessions

    async def create(self, question: str, *, uid: str, visibility: Visibility = "private",
                     force_fresh: bool = False) -> str:
        sid = uuid.uuid4().hex
        await self.sessions.create_session(
            app_name=APP_NAME, user_id=uid, session_id=sid,
            state={"question": question, "uid": uid, "force_fresh": force_fresh, BB_KEY: None},
        )
        rt = SessionRuntime(
            sid=sid, uid=uid, visibility=visibility, settings=self.settings,
            registry=default_registry().fork(),
            emitter=Emitter(sid, self.backends.events, await self.backends.events.last_seq(sid)),
            steering=SteeringChannel(), memory=self.memory, checkpointer=self.backends.checkpointer,
            embedder=self.backends.embedder, persona_vectors=self._persona_vectors,
        )
        rt_mod.register(rt)
        return sid

    async def run(self, sid: str) -> None:
        """Drive one deliberation to completion. Called by the Cloud Tasks job handler (or inline in dev)."""
        rt = rt_mod.lookup(sid)
        if rt is None:
            raise KeyError(sid)
        session = await self.sessions.get_session(app_name=APP_NAME, user_id=rt.uid, session_id=sid)
        assert session is not None
        msg = types.Content(role="user", parts=[types.Part(text=session.state["question"])])
        tok = set_telemetry(rt.telemetry)
        try:
            async for _event in self.runner.run_async(user_id=rt.uid, session_id=sid, new_message=msg):
                pass  # domain events are emitted by the nodes; ADK events stay internal
        except Exception as exc:
            # Recorded as a terminal event for the client and not re-raised: re-running the whole
            # deliberation would only burn more quota.
            log.exception("deliberation %s failed", sid)
            await rt.emitter.emit("error", scope="session", message=describe_failure(exc), kind=failure_kind(exc))
            await rt.emitter.emit("session.status", status="failed")
        finally:
            reset_telemetry(tok)
            rt_mod.unregister(sid)

    def interject(self, interjection: Interjection) -> int:
        """In-process inbox. Returns the number of in-flight turns cancelled (redirect barge-in)."""
        rt = rt_mod.lookup(interjection.session_id)
        if rt is None:
            raise KeyError(interjection.session_id)
        return rt.steering.submit(interjection)

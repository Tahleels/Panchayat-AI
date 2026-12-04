"""HTTP surface. One app factory; Cloud Run deploys it as separate services by setting ``SERVICE``
(api | orchestrator | voice). Locally everything runs in one process with inline job dispatch.

    uv run uvicorn --factory panchayat.services.app:create_app --reload --port 8080
"""

from __future__ import annotations

import logging
import uuid
from typing import Literal

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from panchayat.agents.cards import agent_card_json, all_cards
from panchayat.agents.registry import default_registry
from panchayat.config import Settings, get_settings
from panchayat.contracts.council import Interjection
from panchayat.voice.barge_in import BargeInHandler

from .council_service import CouncilService

log = logging.getLogger(__name__)


# ------------------------------------------------------------------ auth (M0 stub)
async def current_uid(x_debug_uid: str | None = Header(default=None),
                      authorization: str | None = Header(default=None)) -> str:
    """Dev: X-Debug-Uid header. Prod: verify the Firebase ID token (wired in M0 with firebase-admin)."""
    settings = get_settings()
    if settings.env != "prod":
        return x_debug_uid or "dev-user"
    raise HTTPException(501, "Firebase ID-token verification not wired yet")


class CreateSession(BaseModel):
    question: str = Field(min_length=8, max_length=1000)
    visibility: Literal["private", "unlisted", "public"] = "private"
    force_fresh: bool = False


class TextInterjection(BaseModel):
    text: str = Field(min_length=2, max_length=1000)
    kind: Literal["constraint", "question", "challenge", "new_angle"] = "constraint"
    urgency: Literal["normal", "redirect"] = "normal"
    target_agent: str | None = None


def create_app(settings: Settings | None = None, service: CouncilService | None = None) -> FastAPI:
    settings = settings or get_settings()
    council = service or CouncilService(settings)
    voice = BargeInHandler(settings, council.interject, council.backends.events)
    app = FastAPI(title="Panchayat AI", version="0.1.0")
    app.state.council = council
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
        expose_headers=["*"],
    )

    @app.post("/v1/sessions", status_code=202)
    async def create_session(body: CreateSession, bg: BackgroundTasks, uid: str = Depends(current_uid)) -> dict:
        sid = await council.create(body.question, uid=uid, visibility=body.visibility, force_fresh=body.force_fresh)
        # Prod: enqueue a Cloud Tasks HTTP task → POST /internal/jobs/{sid} on the orchestrator service.
        bg.add_task(council.run, sid)
        return {"sid": sid, "events_url": f"/v1/sessions/{sid}/events"}

    @app.post("/internal/jobs/{sid}")
    async def run_job(sid: str) -> dict:
        await council.run(sid)
        return {"sid": sid, "status": "done"}

    @app.get("/v1/sessions/{sid}/events")
    async def stream_events(sid: str, request: Request, last_event_id: str | None = Header(default=None)):
        after = int(last_event_id) if last_event_id and last_event_id.isdigit() else 0

        async def gen():
            async for ev in council.backends.events.subscribe(sid, after_seq=after):
                if await request.is_disconnected():
                    return
                yield {"id": str(ev.seq), "event": ev.type, "data": ev.model_dump_json()}

        return EventSourceResponse(gen(), ping=15)

    @app.post("/v1/sessions/{sid}/interjections", status_code=202)
    async def interject(sid: str, body: TextInterjection, uid: str = Depends(current_uid)) -> dict:
        ij = Interjection(interjection_id=uuid.uuid4().hex, session_id=sid, source="text", **body.model_dump())
        try:
            cancelled = council.interject(ij)
        except KeyError:
            raise HTTPException(404, "session is not running") from None
        return {"interjection_id": ij.interjection_id, "turns_interrupted": cancelled}

    @app.websocket("/v1/voice/{sid}")
    async def voice_ws(ws: WebSocket, sid: str) -> None:
        await ws.accept()
        uid = ws.query_params.get("uid", "dev-user")  # prod: short-lived signed ticket from /v1/voice-ticket
        await voice.serve(ws, sid, uid)

    # ------------------------------------------------------------------ A2A discovery
    @app.get("/v1/agents")
    async def list_agents(request: Request) -> list[dict]:
        return all_cards(default_registry(), str(request.base_url).rstrip("/"))

    @app.get("/a2a/{persona_id}/.well-known/agent-card.json")
    async def agent_card(persona_id: str, request: Request) -> dict:
        reg = default_registry()
        if persona_id not in reg:
            raise HTTPException(404)
        return agent_card_json(reg.get(persona_id), str(request.base_url).rstrip("/"))

    @app.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse("/docs")

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"ok": True}

    return app

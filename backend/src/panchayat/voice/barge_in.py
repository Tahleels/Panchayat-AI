"""Voice Barge-In Handler ("Step Into the Panchayat").

Browser ⇄ WebSocket ⇄ ADK ``run_live`` (Gemini Live native audio) — the same pattern as ADK's custom
streaming server, plus three council-specific pieces:

1. **Barge-in on the voice itself.** Live's server-side VAD stops model audio the moment the user speaks
   and ADK surfaces ``event.interrupted``. We forward ``{"type": "interrupted"}`` so the browser flushes
   its playback buffer immediately.
2. **Barge-in on the debate.** The voice Moderator has a ``submit_interjection`` tool. When the user adds
   a constraint or redirects, the model calls it and we push an ``Interjection`` into the session's
   inbox. ``urgency='redirect'`` cancels the in-flight specialist turns of the active round. The
   Moderator node then writes the constraint into ``session.state`` and pivots the council.
3. **Live council context.** Round summaries from the event log are fed into the Live session, so the
   voice Moderator can answer "where is the debate now?" truthfully.

Multilingual: transcription ``language_codes`` hints (auto-detect stays on); the native-audio model answers in
the speaker's language and follows code-switching (e.g. Hindi ↔ English mid-sentence).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from google.adk.agents import LiveRequestQueue, LlmAgent
from google.adk.agents.run_config import RunConfig, StreamingMode
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from panchayat.agents.prompts import VOICE_MODERATOR
from panchayat.config import Settings
from panchayat.contracts.council import Interjection
from panchayat.events.log import EventLog

log = logging.getLogger(__name__)
INPUT_MIME = "audio/pcm;rate=16000"
MAX_AUDIO_CHUNK = 64 * 1024
NARRATED_EVENTS = {"council.assembled", "round.completed", "moderator.question", "report.completed"}

InterjectionSink = Callable[[Interjection], Awaitable[int] | int]


class BargeInHandler:
    def __init__(self, settings: Settings, sink: InterjectionSink, events: EventLog) -> None:
        self._s = settings
        self._sink = sink
        self._events = events

    # ------------------------------------------------------------------ agent + config
    def build_agent(self, sid: str, uid: str) -> LlmAgent:
        sink = self._sink

        async def submit_interjection(
            text: str,
            kind: Literal["constraint", "question", "challenge", "new_angle"] = "constraint",
            urgency: Literal["normal", "redirect"] = "normal",
            target_agent: str = "",
            language: str = "",
        ) -> dict[str, Any]:
            """Send the user's spoken input to the AI council so the debate takes it into account.

            Args:
              text: Faithful summary of what the user wants the council to consider, in their words.
              kind: constraint (a condition to respect), question (for the council), challenge (disputes a
                specific claim), or new_angle (a perspective nobody has raised).
              urgency: 'redirect' if the user wants the current discussion stopped and changed now,
                otherwise 'normal' (applied at the end of the current round).
              target_agent: agent id if the user addressed a specific council member, else empty.
              language: BCP-47 code of the language the user spoke, e.g. 'hi', 'en', 'mr'.
            """
            ij = Interjection(
                interjection_id=uuid.uuid4().hex, session_id=sid, text=text, kind=kind, urgency=urgency,
                target_agent=target_agent or None, language=language or None, source="voice",
            )
            res = sink(ij)
            cancelled = await res if asyncio.iscoroutine(res) else res
            return {"status": "accepted", "interjection_id": ij.interjection_id, "turns_interrupted": cancelled}

        return LlmAgent(
            name="moderator_voice",
            model=self._s.model_live,
            instruction=VOICE_MODERATOR,
            tools=[submit_interjection],
        )

    def run_config(self) -> RunConfig:
        # language_codes are hints for code-switched speech (e.g. Hindi ↔ English); detection stays automatic.
        transcription = types.AudioTranscriptionConfig(language_codes=self._s.voice_language_hints)
        return RunConfig(
            streaming_mode=StreamingMode.BIDI,
            response_modalities=[types.Modality.AUDIO],
            input_audio_transcription=transcription,
            output_audio_transcription=types.AudioTranscriptionConfig(),
            session_resumption=types.SessionResumptionConfig(),  # standard handles on the Gemini API
            context_window_compression=types.ContextWindowCompressionConfig(
                trigger_tokens=100_000, sliding_window=types.SlidingWindow(target_tokens=80_000)
            ),
            max_llm_calls=200,
        )

    # ------------------------------------------------------------------ session
    async def serve(self, ws: Any, sid: str, uid: str) -> None:
        """``ws`` is a FastAPI/Starlette WebSocket (already accepted and authenticated)."""
        agent = self.build_agent(sid, uid)
        sessions = InMemorySessionService()
        runner = Runner(agent=agent, app_name="panchayat-voice", session_service=sessions)
        session = await sessions.create_session(app_name="panchayat-voice", user_id=uid)
        queue = LiveRequestQueue()

        async def upstream() -> None:
            while True:
                msg = json.loads(await ws.receive_text())
                match msg.get("type"):
                    case "audio":
                        if msg.get("mime_type", INPUT_MIME) != INPUT_MIME:
                            continue
                        data = base64.b64decode(msg["data"], validate=True)
                        if len(data) <= MAX_AUDIO_CHUNK:
                            queue.send_realtime(types.Blob(data=data, mime_type=INPUT_MIME))
                    case "text":
                        queue.send_content(types.Content(role="user", parts=[types.Part(text=msg["text"])]))
                    case "activity_start":
                        queue.send_activity_start()
                    case "activity_end":
                        queue.send_activity_end()
                    case "audio_end":
                        queue.send_audio_stream_end()
                    case "close":
                        return

        async def downstream() -> None:
            async for event in runner.run_live(
                user_id=uid, session_id=session.id, live_request_queue=queue, run_config=self.run_config()
            ):
                if getattr(event, "interrupted", False):
                    await ws.send_text(json.dumps({"type": "interrupted"}))
                for kind, tr in (("user", event.input_transcription), ("model", event.output_transcription)):
                    if tr is not None and tr.text:
                        await ws.send_text(json.dumps({"type": "transcript", "role": kind, "text": tr.text,
                                                       "final": bool(getattr(tr, "finished", False))}))
                for part in (event.content.parts if event.content and event.content.parts else []):
                    if part.inline_data and part.inline_data.data:
                        await ws.send_text(json.dumps({
                            "type": "audio", "mime_type": part.inline_data.mime_type or "audio/pcm;rate=24000",
                            "data": base64.b64encode(part.inline_data.data).decode(),
                        }))
                    if part.function_call and part.function_call.name == "submit_interjection":
                        await ws.send_text(json.dumps({"type": "interjection", "args": part.function_call.args}))
                if getattr(event, "turn_complete", False):
                    await ws.send_text(json.dumps({"type": "turn_complete"}))

        async def council_feed() -> None:
            async for ev in self._events.subscribe(sid, after_seq=await self._events.last_seq(sid)):
                if ev.type in NARRATED_EVENTS:
                    queue.send_content(types.Content(role="user", parts=[types.Part(
                        text=f"COUNCIL UPDATE ({ev.type}): {summarize_event(ev.type, ev.payload)} "
                             "Mention it in one short sentence only if the user is not speaking."
                    )]))

        tasks = [asyncio.create_task(c()) for c in (upstream, downstream, council_feed)]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                if t.exception() and not isinstance(t.exception(), asyncio.CancelledError):
                    log.warning("voice task ended: %r", t.exception())
        finally:
            queue.close()
            for t in tasks:
                t.cancel()
            for t in tasks:
                with contextlib.suppress(BaseException):
                    await t


def summarize_event(type_: str, p: dict[str, Any]) -> str:
    if type_ == "council.assembled":
        return "Council seated: " + ", ".join(s["display_name"] for s in p.get("seats", []))
    if type_ == "round.completed":
        return (f"Round {p.get('round')} done; consensus {p.get('consensus', 0):.2f}. "
                f"{p.get('moderator_note', '')}")
    if type_ == "moderator.question":
        return f"Moderator asked: {p.get('question')}"
    if type_ == "report.completed":
        r = p.get("report", {})
        return f"Final verdict: {r.get('verdict', '')}"
    return ""

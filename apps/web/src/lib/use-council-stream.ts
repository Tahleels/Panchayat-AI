"use client";

import { useEffect } from "react";

import { eventsUrl } from "./api";
import { EVENT_TYPES, type CouncilEvent } from "./contracts";
import { useCouncil } from "./store";

const TERMINAL = new Set(["completed", "failed", "replayed"]);

/**
 * Subscribes to the session's SSE stream. EventSource resends Last-Event-ID on reconnect and the
 * reducer drops already-seen seqs, so reconnects are lossless. Events are batched per animation
 * frame so a burst (e.g. a full replay) causes one render, not hundreds.
 */
export function useCouncilStream(sid: string) {
  const reset = useCouncil((s) => s.reset);
  const ingest = useCouncil((s) => s.ingest);
  const setStatus = useCouncil((s) => s.setStatus);

  useEffect(() => {
    reset(sid);
    const es = new EventSource(eventsUrl(sid));
    let queue: CouncilEvent[] = [];
    let frame = 0;
    let closed = false;

    const flush = () => {
      frame = 0;
      const batch = queue;
      queue = [];
      ingest(batch);
    };

    const onEvent = (msg: MessageEvent<string>) => {
      // The council's own "error" event shares its name with EventSource's native connection-error
      // event, which carries no data; only server-sent messages are parsed.
      if (typeof msg.data !== "string") return;
      let event: CouncilEvent;
      try {
        event = JSON.parse(msg.data) as CouncilEvent;
      } catch {
        return;
      }
      queue.push(event);
      if (!frame) frame = requestAnimationFrame(flush);
      if (event.type === "session.status" && TERMINAL.has(event.payload.status)) {
        closed = true;
        es.close();
      }
    };

    for (const t of EVENT_TYPES) es.addEventListener(t, onEvent as EventListener);
    es.onerror = () => {
      if (!closed && es.readyState === EventSource.CLOSED) setStatus("failed");
    };

    return () => {
      closed = true;
      es.close();
      if (frame) cancelAnimationFrame(frame);
    };
  }, [sid, reset, ingest, setStatus]);
}

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8080").replace(/\/$/, "");

export type Visibility = "private" | "unlisted" | "public";

async function post<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {}
    throw new Error(`${res.status}: ${detail}`);
  }
  return res.json() as Promise<T>;
}

export function createSession(question: string, visibility: Visibility = "public", forceFresh = false) {
  return post<{ sid: string; events_url: string }>("/v1/sessions", {
    question,
    visibility,
    force_fresh: forceFresh,
  });
}

export function sendInterjection(
  sid: string,
  text: string,
  urgency: "normal" | "redirect" = "normal",
  targetAgent?: string,
) {
  return post<{ interjection_id: string; turns_interrupted: number }>(`/v1/sessions/${sid}/interjections`, {
    text,
    urgency,
    kind: "constraint",
    target_agent: targetAgent ?? null,
  });
}

export const eventsUrl = (sid: string) => `${API_URL}/v1/sessions/${sid}/events`;

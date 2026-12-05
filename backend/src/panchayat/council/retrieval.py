"""Keyless external retrieval fallback (Wikipedia + DuckDuckGo Instant Answer).

Used when Gemini Google Search grounding is unavailable or rate-limited, ensuring the council
still cites real retrieved external URLs rather than ungrounded model prose (principle P6 / R3).
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
from urllib.parse import quote

import httpx

from panchayat.contracts.arguments import Evidence

log = logging.getLogger(__name__)
_USER_AGENT = "PanchayatAI/0.1 (+https://github.com/panchayat-ai)"
_TIMEOUT_S = 6.0


def _clean_html(raw: str) -> str:
    return re.sub(r"<[^>]+>", "", html.unescape(raw or "")).strip()


def _search_terms(query: str) -> str:
    q = re.sub(r"^(?:what if|should|could|would)\s+", "", query.strip(), flags=re.IGNORECASE)
    q = re.sub(r"[?!\"'()]+", " ", q)
    q = re.sub(r"\s+", " ", q).strip()
    words = q.split()
    return " ".join(words[:10]) if len(words) > 10 else q


async def _wikipedia_search(client: httpx.AsyncClient, query: str, limit: int) -> list[Evidence]:
    params: dict[str, str | int] = {
        "action": "query",
        "list": "search",
        "srsearch": query,
        "format": "json",
        "utf8": 1,
        "srlimit": limit,
    }
    res = await client.get("https://en.wikipedia.org/w/api.php", params=params)
    res.raise_for_status()
    hits = res.json().get("query", {}).get("search", [])
    out: list[Evidence] = []
    for h in hits:
        title = str(h.get("title") or "").strip()
        if not title:
            continue
        url = f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
        snippet = _clean_html(str(h.get("snippet") or ""))
        out.append(Evidence(ref=len(out) + 1, url=url, title=f"{title} — Wikipedia", snippet=snippet or None))
    return out


async def _ddg_search(client: httpx.AsyncClient, query: str, limit: int) -> list[Evidence]:
    params: dict[str, str | int] = {"q": query, "format": "json", "no_html": 1, "skip_disambig": 1}
    res = await client.get("https://api.duckduckgo.com/", params=params)
    res.raise_for_status()
    data = res.json()
    out: list[Evidence] = []
    abstract_url = str(data.get("AbstractURL") or "").strip()
    abstract_text = str(data.get("AbstractText") or "").strip()
    if abstract_url and abstract_url.startswith("https://"):
        out.append(
            Evidence(
                ref=len(out) + 1,
                url=abstract_url,
                title=str(data.get("Heading") or data.get("AbstractSource") or abstract_url),
                snippet=abstract_text[:280] or None,
            )
        )
    for topic in data.get("RelatedTopics") or []:
        if len(out) >= limit:
            break
        if isinstance(topic, dict) and topic.get("FirstURL") and topic.get("Text"):
            u = str(topic["FirstURL"])
            if u.startswith("https://"):
                txt = str(topic["Text"])
                out.append(
                    Evidence(
                        ref=len(out) + 1,
                        url=u,
                        title=txt.split(" - ")[0][:100],
                        snippet=txt[:280],
                    )
                )
    return out


async def retrieve_fallback_evidence(query: str, max_results: int = 6) -> tuple[list[Evidence], list[str]]:
    """Query keyless sources concurrently; returns (deduplicated Evidence list, source names)."""
    terms = _search_terms(query)
    if not terms:
        return [], []
    sources: list[str] = []
    combined: list[Evidence] = []
    seen_urls: set[str] = set()

    async with httpx.AsyncClient(headers={"User-Agent": _USER_AGENT}, timeout=_TIMEOUT_S, follow_redirects=True) as client:
        wiki_task = asyncio.create_task(_wikipedia_search(client, terms, max_results))
        ddg_task = asyncio.create_task(_ddg_search(client, terms, max_results))
        wiki_res, ddg_res = await asyncio.gather(wiki_task, ddg_task, return_exceptions=True)

        if isinstance(wiki_res, list) and wiki_res:
            sources.append("wikipedia")
            for ev in wiki_res:
                if ev.url not in seen_urls:
                    seen_urls.add(ev.url)
                    combined.append(ev)
        elif isinstance(wiki_res, Exception):
            log.debug("wikipedia fallback failed: %s", wiki_res)

        if isinstance(ddg_res, list) and ddg_res:
            sources.append("duckduckgo")
            for ev in ddg_res:
                if ev.url not in seen_urls:
                    seen_urls.add(ev.url)
                    combined.append(ev)
        elif isinstance(ddg_res, Exception):
            log.debug("duckduckgo fallback failed: %s", ddg_res)

    numbered = [ev.model_copy(update={"ref": i + 1}) for i, ev in enumerate(combined[:max_results])]
    return numbered, sources

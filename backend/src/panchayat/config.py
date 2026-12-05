"""Runtime settings. Every model ID, budget and backend switch lives here, never in code."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"  # backend/.env, whatever the working directory


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"])

    # --- Gemini (Developer API; the SDK reads GOOGLE_API_KEY / GEMINI_API_KEY itself) ---
    model_reasoning: str = "gemini-3.6-flash"  # research + synthesis
    model_fast: str = "gemini-3.6-flash"  # formalize, routing, fact-check verdicts
    model_live: str = "gemini-3.1-flash-live-preview"  # Moderator voice (ADK run_live)
    # Ungrounded JSON calls (framing, planning, formalizing turns, moderator questions). Empty = MODEL_FAST.
    # Good free choices: gemma-4-31b-it (Gemini API, separate quota) or litellm:openrouter/<model>:free
    model_structured: str = ""
    model_embed: str = "gemini-embedding-001"
    embed_dimensions: int = 768
    # Free-tier pacing: client-side requests/minute across all seats, then SDK backoff on 429/5xx.
    model_rpm: int = 10  # per Gemini model: free quotas are counted per model
    gemma_rpm: int = 25  # Gemma on the Gemini API has a far larger free allowance
    openrouter_rpm: int = 18  # OpenRouter free models: 20 requests/minute
    model_retry_attempts: int = 3  # transient 5xx only; 429 is handled by the quota-aware failover
    # Models tried in order when a tier's model is rate-limited (each has its own free quota bucket).
    # Any provider: gemini-*, gemma-*, litellm:openrouter/... A search request only goes to gemini-* members.
    model_fallbacks: list[str] = Field(default_factory=list)
    # auto: one grounded+structured call per turn on Gemini 3+ (half the calls); on | off to force.
    merge_grounded_turns: Literal["auto", "on", "off"] = "auto"

    # --- Quota resilience & shared evidence pool ---
    shared_evidence_pool: bool = True  # retrieve once into shared pool, reason across Gemma/OpenRouter
    cache_db_path: str = str(Path(__file__).resolve().parents[2] / ".panchayat_cache.db")
    evidence_cache_ttl_s: int = 86400
    simulate_gemini_429: bool = False  # hackathon demo toggle: force Gemini 429 to show live failover

    # Offline mode: deterministic fake LLM + hash embeddings (tests, UI work without quota).
    fake_llm: bool = False

    # --- Backends ---
    backend: Literal["memory", "firestore"] = "memory"
    gcp_project: str | None = None
    firestore_database: str = "(default)"

    # --- Council budget defaults (free-tier mode) ---
    max_specialists: int = 4  # specialists seated in addition to the process seats
    max_guest_experts: int = 1  # Co-STORM-style ad-hoc personas generated at warm start
    max_rounds: int = 2  # cross-examination rounds after the opening round
    speakers_per_round: int = 3  # turn policy picks this many per rebuttal round
    turn_timeout_s: float = 60.0
    round_timeout_s: float = 150.0
    max_parallel_model_calls: int = 4
    convergence_epsilon: float = 0.08

    # --- Memory ---
    precedent_replay_similarity: float = 0.95
    memory_merge_similarity: float = 0.90
    memory_recall_limit: int = 12

    # --- Voice ---
    voice_language_hints: list[str] = Field(default_factory=lambda: ["en-IN", "hi-IN", "mr-IN"])

    def effective_cache_db_path(self) -> str:
        if self.env == "test":
            return ":memory:"
        return self.cache_db_path or ":memory:"


@lru_cache
def get_settings() -> Settings:
    # pydantic-settings reads .env into Settings only; the Gemini SDK (and ADK) read GOOGLE_API_KEY from
    # the process environment, so export .env there too. Real env vars still win, except EMPTY ones
    # (e.g. a stray `GOOGLE_API_KEY=` in the shell), which would otherwise hide the key in .env.
    for key, value in dotenv_values(ENV_FILE).items():
        if value and not os.environ.get(key):
            os.environ[key] = value
    return Settings()

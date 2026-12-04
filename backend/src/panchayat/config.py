"""Runtime settings. Every model ID, budget and backend switch lives here, never in code."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"])

    # --- Gemini (Developer API; the SDK reads GOOGLE_API_KEY / GEMINI_API_KEY itself) ---
    model_reasoning: str = "gemini-3.6-flash"  # research + synthesis
    model_fast: str = "gemini-3.6-flash"  # formalize, routing, fact-check verdicts
    model_live: str = "gemini-3.1-flash-live-preview"  # Moderator voice (ADK run_live)
    model_embed: str = "gemini-embedding-001"
    embed_dimensions: int = 768
    # Free-tier pacing: client-side requests/minute across all seats, then SDK backoff on 429/5xx.
    model_rpm: int = 10
    model_retry_attempts: int = 4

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


@lru_cache
def get_settings() -> Settings:
    # pydantic-settings reads .env into Settings only; the Gemini SDK (and ADK) read GOOGLE_API_KEY from
    # the process environment, so export .env there too. Real env vars still win (override=False).
    load_dotenv(override=False)
    return Settings()

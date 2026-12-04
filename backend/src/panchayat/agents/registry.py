"""Persona registry: declarative specs → seated personas (including Co-STORM-style guest experts)."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from panchayat.contracts.council import GuestPersonaDraft

Cluster = Literal["process", "evidence", "economic", "governance", "human", "systems", "values", "guest"]
PROCESS_SEATS = ("moderator", "fact_checker", "skeptic")


class PersonaSpec(BaseModel):
    id: str
    display_name: str
    cluster: Cluster
    role: Literal["process", "speaker"] = "speaker"
    summary: str
    tags: list[str] = Field(default_factory=list)
    dimensions: list[str] = Field(default_factory=list)
    model_tier: Literal["reasoning", "fast"] = "reasoning"
    grounded: bool = True  # may use Google Search grounding
    version: int = 1

    @property
    def skill_text(self) -> str:
        """Text embedded for routing (cosine against the question frame)."""
        return f"{self.display_name}. {self.summary} Topics: {', '.join(self.tags)}."

    @property
    def is_speaker(self) -> bool:
        return self.role == "speaker"


class PersonaRegistry:
    def __init__(self, personas: list[PersonaSpec]):
        self._by_id = {p.id: p for p in personas}
        missing = [s for s in PROCESS_SEATS if s not in self._by_id]
        if missing:
            raise ValueError(f"registry is missing process seats: {missing}")

    def __contains__(self, persona_id: str) -> bool:
        return persona_id in self._by_id

    def get(self, persona_id: str) -> PersonaSpec:
        return self._by_id[persona_id]

    def all(self) -> list[PersonaSpec]:
        return list(self._by_id.values())

    def routable(self) -> list[PersonaSpec]:
        """Specialists the router may seat (everything except process seats)."""
        return [p for p in self._by_id.values() if p.cluster != "process"]

    def clusters(self) -> dict[str, list[PersonaSpec]]:
        out: dict[str, list[PersonaSpec]] = {}
        for p in self._by_id.values():
            out.setdefault(p.cluster, []).append(p)
        return out

    def register_guest(self, draft: GuestPersonaDraft) -> PersonaSpec:
        """Materialize a warm-start guest expert as a session-scoped persona."""
        slug = re.sub(r"[^a-z0-9]+", "_", draft.display_name.lower()).strip("_")[:40] or "guest"
        pid = f"guest_{slug}"
        spec = PersonaSpec(
            id=pid,
            display_name=draft.display_name,
            cluster="guest",
            summary=f"{draft.expertise} (Summoned because: {draft.why_needed})",
            tags=[],
            dimensions=draft.dimensions,
            model_tier="fast",
        )
        self._by_id[pid] = spec
        return spec

    def fork(self) -> PersonaRegistry:
        """Per-session copy, so guest personas never leak across sessions."""
        return PersonaRegistry(list(self._by_id.values()))


@lru_cache
def default_registry() -> PersonaRegistry:
    raw = yaml.safe_load((Path(__file__).parent / "personas.yaml").read_text(encoding="utf-8"))
    return PersonaRegistry([PersonaSpec.model_validate(p) for p in raw["personas"]])

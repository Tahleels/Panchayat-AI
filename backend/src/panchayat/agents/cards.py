"""A2A AgentCards for every council persona.

Each specialist advertises one skill whose output is the ``Argument`` JSON artifact (Claim, Evidence/URL,
Confidence, Counter-Target). Remote specialists that join over A2A must return artifacts that validate
against ``ArgumentDraft``; anything else is treated as a failed turn.
"""

from __future__ import annotations

from typing import Any

from a2a import types as a2a
from google.protobuf.json_format import MessageToDict

from panchayat.contracts.arguments import ArgumentDraft

from .registry import PersonaRegistry, PersonaSpec

ARGUMENT_MEDIA_TYPE = "application/vnd.panchayat.argument+json"
CONTRACT_VERSION = "1"


def build_agent_card(spec: PersonaSpec, base_url: str) -> a2a.AgentCard:
    skill = a2a.AgentSkill(
        id=f"{spec.id}.deliberate",
        name=f"{spec.display_name} deliberation",
        description=spec.summary,
        tags=[spec.cluster, *spec.tags],
        examples=[f"As {spec.display_name}, argue the impact of a proposed policy change."],
        input_modes=["text/plain", "application/json"],
        output_modes=[ARGUMENT_MEDIA_TYPE],
    )
    return a2a.AgentCard(
        name=spec.display_name,
        description=spec.summary,
        version=f"{spec.version}.{CONTRACT_VERSION}",
        supported_interfaces=[
            a2a.AgentInterface(url=f"{base_url}/a2a/{spec.id}", protocol_binding="JSONRPC")
        ],
        provider=a2a.AgentProvider(organization="Panchayat AI", url=base_url),
        capabilities=a2a.AgentCapabilities(streaming=True, push_notifications=False),
        default_input_modes=["text/plain", "application/json"],
        default_output_modes=[ARGUMENT_MEDIA_TYPE],
        skills=[skill],
    )


def agent_card_json(spec: PersonaSpec, base_url: str) -> dict[str, Any]:
    card = MessageToDict(build_agent_card(spec, base_url))
    # Non-standard but useful: publish the argument JSON Schema so remote agents can self-validate.
    card["x-panchayat"] = {
        "cluster": spec.cluster,
        "dimensions": spec.dimensions,
        "argumentSchema": ArgumentDraft.model_json_schema(),
    }
    return card


def all_cards(registry: PersonaRegistry, base_url: str) -> list[dict[str, Any]]:
    return [agent_card_json(p, base_url) for p in registry.all()]

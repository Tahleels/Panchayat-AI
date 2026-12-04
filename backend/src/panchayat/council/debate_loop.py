"""The Debate Loop: the council as an ADK 2.x graph ``Workflow``.

ADK 2.15 deprecates ``SequentialAgent`` / ``ParallelAgent`` / ``LoopAgent`` in favour of ``Workflow``.
The graph below expresses the same three patterns natively:

  sequence  edges chain nodes:                 recall → warm_start → plan → opening_round → …
  parallel  ``node(fn, parallel_worker=True)``  one specialist turn per SpeakerAssignment, concurrently,
                                                over a seat list decided at runtime (bounded by
                                                ``max_parallel_workers`` so free-tier RPM holds)
  loop      a routed back-edge:                 moderator ─"debate"→ rebuttal_round → fact_check → moderator

     START
       │
     recall ──"replay"──► replay                       (debate-synthesis cache hit: instant answer)
       │"fresh"
     warm_start ─► plan_council ─► opening_round ∥ ─► fact_check ─► moderator ──"synthesize"─► report ─► commit_memory
                                                         ▲               │"debate"
                                                         └─ rebuttal_round ∥ ◄┘

Every node that calls ``ctx.run_node`` sets ``rerun_on_resume=True`` (required by ADK, and the reason
a resumed session replays the interrupted node and not the whole graph).
"""

from __future__ import annotations

from google.adk.workflow import START, Workflow, node

from panchayat.config import Settings

from .cluster import speak
from .fact_check import fact_check_node
from .moderator import (
    moderate_node,
    plan_council_node,
    recall_node,
    replay_node,
    warm_start_node,
)
from .report import commit_memory_node, report_node


def build_council_workflow(settings: Settings) -> Workflow:
    def round_node(name: str):
        return node(
            speak,
            name=name,
            parallel_worker=True,
            max_parallel_workers=settings.max_parallel_model_calls,
            timeout=settings.round_timeout_s,  # backstop; per-turn deadlines fire first
            rerun_on_resume=True,
        )

    recall = node(recall_node, name="recall", rerun_on_resume=True)
    replay = node(replay_node, name="replay", rerun_on_resume=True)
    warm_start = node(warm_start_node, name="warm_start", rerun_on_resume=True)
    plan = node(plan_council_node, name="plan_council", rerun_on_resume=True)
    opening = round_node("opening_round")
    rebuttal = round_node("rebuttal_round")
    fact_check = node(fact_check_node, name="fact_check", rerun_on_resume=True)
    moderator = node(moderate_node, name="moderator", rerun_on_resume=True)
    report = node(report_node, name="report", rerun_on_resume=True)
    commit = node(commit_memory_node, name="commit_memory", rerun_on_resume=True)

    return Workflow(
        name="panchayat_council",
        edges=[
            (START, recall, {"replay": replay, "fresh": warm_start}),
            (warm_start, plan, opening, fact_check, moderator),
            (moderator, {"debate": rebuttal, "synthesize": report}),
            (rebuttal, fact_check),
            (report, commit),
        ],
    )

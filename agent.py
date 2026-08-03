"""Agentic plan-review workflow (stretch feature).

A small **decision-making chain with tool-calls**: given an owner's pets and their
schedule, the agent plans a set of checks, then calls real tools — the Scheduler's
conflict finder and next-free-slot solver, a task inspector, and the RAG retriever —
observes each result, and decides on grounded recommendations.

It is deliberately **deterministic and token-free**: the "reasoning" is explicit
Python decisions and the tools are real functions, so the whole workflow runs
without an API call. Every step (thought -> tool -> observation -> decision) is
recorded to a trace that can be saved to Markdown/JSONL and linked from
``ai_interactions.md``.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from pawpal_system import Owner, Scheduler
from retrieval import Retriever

# Categories that count as "daily activity" for a pet.
_ACTIVITY_CATEGORIES = {"walk", "enrichment", "play"}


@dataclass
class TraceStep:
    """One step in the agent's decision chain."""

    step: int
    thought: str
    tool: str | None
    args: dict
    observation: str
    decision: str | None = None


class PlanReviewAgent:
    """Reviews a daily plan via a multi-step, tool-calling decision chain."""

    def __init__(self, owner: Owner, scheduler: Scheduler, retriever: Retriever) -> None:
        self.owner = owner
        self.scheduler = scheduler
        self.retriever = retriever
        self.trace: list[TraceStep] = []
        # The tool registry the agent is allowed to call.
        self._tools = {
            "find_conflicts": self._tool_find_conflicts,
            "pet_has_activity": self._tool_pet_has_activity,
            "next_available_slot": self._tool_next_available_slot,
            "retrieve_guidance": self._tool_retrieve_guidance,
        }

    # -- tools (each returns a (observation_str, raw_value) pair) --------------

    def _tool_find_conflicts(self) -> tuple[str, list[str]]:
        conflicts = self.scheduler.find_conflicts(self.owner.all_tasks())
        obs = f"{len(conflicts)} conflict(s)" + (f": {conflicts}" if conflicts else "")
        return obs, conflicts

    def _tool_pet_has_activity(self, pet_name: str) -> tuple[str, bool]:
        tasks = self.owner.tasks_for_pet(pet_name)
        has = any(t.category in _ACTIVITY_CATEGORIES for t in tasks)
        return ("has an activity task" if has else "no activity task"), has

    def _tool_next_available_slot(self, duration: int) -> tuple[str, str | None]:
        slot = self.scheduler.next_available_slot(self.owner.all_tasks(), duration)
        return (f"earliest {duration}-min slot: {slot}"), slot

    def _tool_retrieve_guidance(self, query: str) -> tuple[str, str]:
        hits = self.retriever.retrieve(query, top_k=1)
        if not hits:
            return "no guidance found", ""
        doc, score = hits[0]
        snippet = doc.text.split(". ")[0].strip(". ") + "."
        return f"[{doc.source}] {doc.title} ({score:.2f})", snippet

    # -- the agent loop -------------------------------------------------------

    def _call(self, tool: str, thought: str, decision: str | None = None, **args):
        """Invoke a registered tool and record the step; return its raw value."""
        observation, value = self._tools[tool](**args)
        self.trace.append(
            TraceStep(len(self.trace) + 1, thought, tool, args, observation, decision)
        )
        return value

    def run(self) -> dict:
        """Run the decision chain and return recommendations + the trace."""
        recommendations: list[str] = []

        # Step 1 — PLAN (no tool): decide what to check.
        self.trace.append(
            TraceStep(
                1,
                "Plan the review: (a) look for schedule conflicts, (b) check each "
                "pet has daily activity, (c) find free time for anything missing.",
                None, {}, "checks: conflicts, per-pet activity, free slot",
            )
        )

        # Step 2 — check conflicts.
        conflicts = self._call(
            "find_conflicts",
            "Check whether any tasks collide at the same time.",
            decision="recommend resolving each conflict" if False else None,
        )
        for warning in conflicts:
            recommendations.append(f"Resolve a schedule conflict: {warning}")
        if conflicts:
            self.trace[-1].decision = f"found {len(conflicts)} conflict(s) -> recommend fixes"
        else:
            self.trace[-1].decision = "no conflicts -> nothing to fix"

        # Step 3 — per-pet activity coverage; if missing, retrieve guidance and
        # propose a concrete time using the scheduler.
        for pet in self.owner.pets:
            has_activity = self._call(
                "pet_has_activity",
                f"Does {pet.name} have a walk/enrichment/play task today?",
                pet_name=pet.name,
            )
            if has_activity:
                self.trace[-1].decision = f"{pet.name}: activity covered -> ok"
                continue
            self.trace[-1].decision = f"{pet.name}: missing activity -> investigate"

            guidance = self._call(
                "retrieve_guidance",
                f"Retrieve activity guidance for a {pet.species}.",
                query=f"{pet.species} exercise enrichment activity play",
                decision="ground the recommendation in this source",
            )
            slot = self._call(
                "next_available_slot",
                f"Find a free 20-minute slot to add activity for {pet.name}.",
                duration=20,
                decision="propose this start time",
            )
            when = f" at {slot}" if slot else ""
            recommendations.append(
                f"Add daily activity for {pet.name} ({pet.species}){when}. "
                f"Guidance: {guidance}"
            )

        # Step 4 — SYNTHESIZE.
        self.trace.append(
            TraceStep(
                len(self.trace) + 1,
                "Synthesize the observations into a recommendation list.",
                None, {},
                f"{len(recommendations)} recommendation(s)",
                decision="return recommendations + trace",
            )
        )
        return {"recommendations": recommendations, "trace": self.trace}

    # -- trace export ---------------------------------------------------------

    def trace_markdown(self) -> str:
        """Render the decision chain as Markdown (for ai_interactions.md)."""
        lines = ["# Agentic plan-review trace", "",
                 "Deterministic, token-free decision chain with tool-calls.", ""]
        for s in self.trace:
            lines.append(f"**Step {s.step} — {s.thought}**")
            if s.tool:
                lines.append(f"- tool-call: `{s.tool}({', '.join(f'{k}={v!r}' for k, v in s.args.items())})`")
                lines.append(f"- observation: {s.observation}")
            if s.decision:
                lines.append(f"- decision: {s.decision}")
            lines.append("")
        return "\n".join(lines)

    def save_trace_markdown(self, path: str | Path) -> None:
        Path(path).write_text(self.trace_markdown(), encoding="utf-8")

    def save_trace_jsonl(self, path: str | Path) -> None:
        with open(path, "w", encoding="utf-8") as handle:
            for s in self.trace:
                handle.write(json.dumps(asdict(s)) + "\n")

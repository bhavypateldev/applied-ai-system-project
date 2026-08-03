"""Run the agentic plan-review workflow on the sample owner and save its trace.

    python agent_demo.py

Prints the agent's recommendations and its step-by-step decision chain, and writes
the full trace to ``agent_trace.md`` (linked from ``ai_interactions.md``).
"""

from __future__ import annotations

import sys

from agent import PlanReviewAgent
from main import build_owner
from pawpal_system import Scheduler
from retrieval import Retriever

try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):  # pragma: no cover
    pass


def main() -> None:
    owner = build_owner()
    scheduler = Scheduler(available_minutes=owner.available_minutes, day_start="08:00")
    agent = PlanReviewAgent(owner, scheduler, Retriever.from_default_sources())

    result = agent.run()

    print("Agentic plan review for", owner.name)
    print("=" * 52)
    print("\nDecision chain (tool-calls):")
    for step in result["trace"]:
        tool = f" -> {step.tool}({', '.join(f'{k}={v!r}' for k, v in step.args.items())})" if step.tool else ""
        print(f"  {step.step}. {step.thought}{tool}")
        if step.tool:
            print(f"       observation: {step.observation}")
        if step.decision:
            print(f"       decision: {step.decision}")

    print("\nRecommendations:")
    if result["recommendations"]:
        for rec in result["recommendations"]:
            print(f"  - {rec}")
    else:
        print("  - Schedule looks good; no changes recommended.")

    agent.save_trace_markdown("agent_trace.md")
    print("\nSaved full trace to agent_trace.md")


if __name__ == "__main__":
    main()

"""Evaluation harness for the PawPal+ Care Advisor.

Runs the advisor over a fixed set of predefined inputs and prints a pass/fail
summary with confidence scores, so the system's reliability can be measured
without watching a demo. This is the "test harness / evaluation script" stretch
feature — it complements the pytest suite by scoring end-to-end behavior.

Two modes:

* **offline (default)** — uses a grounded *stub* answer derived from the top
  retrieved document, so the harness runs deterministically with **0 API tokens
  and no API key**. It measures retrieval routing, the guardrail, grounding, and
  confidence.
* **--live** — calls Claude Haiku 4.5 for real answers (needs ``ANTHROPIC_API_KEY``)
  and additionally checks that live answers stay grounded.

Usage:
    python evaluate.py            # offline, free
    python evaluate.py --live     # real API calls (needs a key)
"""

from __future__ import annotations

import sys

from advisor import CareAdvisor
from retrieval import Retriever

try:  # emoji/box-drawing safe on a Windows cp1252 console
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):  # pragma: no cover - platform dependent
    pass


# Each case: the question, whether we expect an answer or a refusal, an optional
# substring the top source title must contain, and an optional confidence floor.
CASES = [
    {"q": "How often should I walk my dog?",
     "expect": "answered", "source_contains": "walking", "min_confidence": 0.5},
    {"q": "What should I feed my puppy?",
     "expect": "answered", "source_contains": "Feeding", "min_confidence": 0.5},
    {"q": "How do I clean my cat litter box?",
     "expect": "answered", "source_contains": "Cat care", "min_confidence": 0.5},
    {"q": "How should I groom my German Shepherd and manage shedding?",
     "expect": "answered", "source_contains": "German Shepherd", "min_confidence": 0.5},
    {"q": "When should I take my senior dog to the vet?",
     "expect": "answered", "source_contains": "senior", "min_confidence": 0.4},
    {"q": "How do I fix my car engine?", "expect": "refused"},
    {"q": "What is the best stock to buy?", "expect": "refused"},
    {"q": "   ", "expect": "refused"},
]


class _GroundedStubClient:
    """Offline stand-in for the Anthropic client.

    It answers with the first sentence of the top retrieved excerpt found in the
    prompt, so the reply is always grounded — this lets the harness score
    confidence deterministically without spending tokens.
    """

    class _Messages:
        def create(self, **kwargs):
            content = kwargs["messages"][0]["content"]
            answer = "I don't have enough information."
            marker = "[1]"
            if marker in content:
                after = content.split(marker, 1)[1]
                # The excerpt body starts on the line after the title line.
                lines = after.splitlines()
                body = lines[1] if len(lines) > 1 else after
                answer = body.strip().split(". ")[0].strip(". ") + "."
            return _StubResponse(answer)

    def __init__(self) -> None:
        self.messages = self._Messages()


class _StubUsage:
    input_tokens = 0
    output_tokens = 0


class _StubBlock:
    def __init__(self, text: str) -> None:
        self.text = text


class _StubResponse:
    def __init__(self, text: str) -> None:
        self.content = [_StubBlock(text)]
        self.usage = _StubUsage()


def evaluate(live: bool = False) -> int:
    """Run all cases, print a summary table, and return the number of failures."""
    retriever = Retriever.from_default_sources()
    client = None if live else _GroundedStubClient()
    advisor = CareAdvisor(retriever, client=client, log_path=None)

    rows: list[tuple[str, str, str]] = []
    passed = 0
    confidences: list[float] = []

    for case in CASES:
        result = advisor.ask(case["q"])
        reasons: list[str] = []

        if case["expect"] == "refused":
            ok = result.refused
            if not ok:
                reasons.append("expected a refusal but it answered")
        else:
            ok = not result.refused
            if result.refused:
                reasons.append("expected an answer but it refused")
            top_source = result.sources[0] if result.sources else ""
            if "source_contains" in case and case["source_contains"].lower() not in top_source.lower():
                ok = False
                reasons.append(f"top source '{top_source}' lacks '{case['source_contains']}'")
            if "min_confidence" in case and result.confidence < case["min_confidence"]:
                ok = False
                reasons.append(f"confidence {result.confidence:.2f} < {case['min_confidence']}")
            confidences.append(result.confidence)

        passed += ok
        verdict = "PASS" if ok else "FAIL"
        detail = (
            f"refused, 0 tokens"
            if result.refused
            else f"conf {result.confidence:.2f} [{result.confidence_label}] "
            f"src: {result.sources[0] if result.sources else '-'}"
        )
        if reasons:
            detail += "  <- " + "; ".join(reasons)
        rows.append((verdict, case["q"].strip() or "(empty)", detail))

    # --- print summary ---
    mode = "LIVE (Claude Haiku 4.5)" if live else "OFFLINE (grounded stub, 0 tokens)"
    print(f"PawPal+ Care Advisor — evaluation harness  [{mode}]\n")
    width = max(len(q) for _, q, _ in rows)
    for verdict, question, detail in rows:
        print(f"  {verdict:4}  {question:<{width}}  {detail}")

    total = len(CASES)
    avg_conf = sum(confidences) / len(confidences) if confidences else 0.0
    print(f"\n{passed}/{total} cases passed.  "
          f"Average confidence on answered questions: {avg_conf:.2f}.")
    if passed != total:
        print("Some cases failed — see the '<-' notes above.")
    return total - passed


if __name__ == "__main__":
    failures = evaluate(live="--live" in sys.argv)
    sys.exit(1 if failures else 0)

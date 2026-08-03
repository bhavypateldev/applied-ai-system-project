"""Specialization demo — baseline prose vs. a constrained "checklist" style.

This is the "fine-tuning / specialization" stretch feature, done with **few-shot
prompting** rather than training: the "checklist" style appends a format rule plus
a one-shot example to the system prompt (see ``STYLE_INSTRUCTIONS`` in
``advisor.py``), which measurably changes the shape of the output.

Run offline (no key) to prove the *request* specializes and to see the measurable
difference on representative outputs; run ``--live`` to measure real Claude output:

    python specialization_demo.py           # deterministic, 0 tokens
    python specialization_demo.py --live     # real answers (needs ANTHROPIC_API_KEY)
"""

from __future__ import annotations

import sys

from advisor import STYLE_INSTRUCTIONS, SYSTEM_INSTRUCTIONS, CareAdvisor
from retrieval import Retriever

try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):  # pragma: no cover
    pass

QUESTION = "How often should I walk my dog?"

# Representative outputs used when running offline (clearly labeled). The metrics
# computed on them are real; live mode replaces them with actual Claude output.
REPRESENTATIVE = {
    "default": (
        "Most adult dogs need 30 to 60 minutes of walking each day, usually split "
        "into a morning and an evening walk. Puppies do better with shorter, more "
        "frequent walks, and it is best to walk before a meal rather than right after."
    ),
    "checklist": (
        "- Walk 30-60 minutes total (when: morning + evening)\n"
        "- Keep puppy walks short and frequent\n"
        "- Walk before meals, not right after"
    ),
}


def metrics(text: str) -> dict:
    """Deterministic shape metrics that distinguish prose from a checklist."""
    lines = [line for line in text.splitlines() if line.strip()]
    bullets = sum(1 for line in lines if line.strip().startswith("-"))
    return {"lines": len(lines), "bullets": bullets, "words": len(text.split())}


class _RecordingClient:
    """Captures the system prompt actually sent, to prove the request changes."""

    class _Messages:
        def __init__(self) -> None:
            self.systems: list[str] = []

        def create(self, **kwargs):
            self.systems.append(kwargs["system"][0]["text"])
            return type(
                "R", (), {"content": [type("B", (), {"text": ""})()],
                          "usage": type("U", (), {"input_tokens": 0, "output_tokens": 0})()}
            )()

    def __init__(self) -> None:
        self.messages = self._Messages()


def main(live: bool) -> None:
    retriever = Retriever.from_default_sources()
    print(f"Specialization demo — question: {QUESTION!r}")
    print(f"Mode: {'LIVE (Claude Haiku 4.5)' if live else 'OFFLINE (representative, 0 tokens)'}\n")

    # 1) Prove the REQUEST specializes (deterministic, always runs).
    recorder = _RecordingClient()
    probe = CareAdvisor(retriever, client=recorder, log_path=None)
    probe.ask(QUESTION, style="default")
    probe.ask(QUESTION, style="checklist")
    base_len, spec_len = len(recorder.messages.systems[0]), len(recorder.messages.systems[1])
    print("System-prompt specialization (sent to the model):")
    print(f"  default   system prompt: {base_len} chars")
    print(f"  checklist system prompt: {spec_len} chars "
          f"(+{spec_len - base_len}: format rule + one-shot example)")
    print(f"  checklist adds the exemplar: {'ACTION CHECKLIST' in STYLE_INSTRUCTIONS['checklist']}\n")

    # 2) Measure the OUTPUT difference.
    if live:
        advisor = CareAdvisor(retriever, log_path=None)
        outputs = {s: advisor.ask(QUESTION, style=s).answer for s in ("default", "checklist")}
    else:
        outputs = REPRESENTATIVE

    print("Output shape (measurable difference):")
    print(f"  {'style':10} {'lines':>5} {'bullets':>8} {'words':>6}")
    for style, text in outputs.items():
        m = metrics(text)
        print(f"  {style:10} {m['lines']:>5} {m['bullets']:>8} {m['words']:>6}")
    print("\nDefault answers in prose (0 bullets); the checklist style yields a short,"
          "\nbulleted action list — same facts, measurably different format.")


if __name__ == "__main__":
    main(live="--live" in sys.argv)

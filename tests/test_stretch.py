"""Tests for the optional stretch features.

Covers the RAG multi-source enhancement, the answer-style specialization, the
agentic plan-review workflow, and the evaluation harness. All run with fake
clients or purely locally — zero API tokens, no key.
"""

from pathlib import Path

import pytest

from advisor import CareAdvisor
from agent import PlanReviewAgent
from evaluate import evaluate
from pawpal_system import Owner, Pet, Scheduler, Task
from retrieval import Retriever

ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE = ROOT / "knowledge"
CUSTOM = ROOT / "custom_knowledge"


# --- RAG enhancement: multiple data sources -----------------------------------

def test_default_sources_add_custom_docs():
    core = Retriever.from_directory(KNOWLEDGE)
    both = Retriever.from_directories([(KNOWLEDGE, "core KB"), (CUSTOM, "custom docs")])
    assert len(both.documents) > len(core.documents)
    assert any(doc.source == "custom docs" for doc in both.documents)


def test_custom_source_wins_breed_question():
    both = Retriever.from_directories([(KNOWLEDGE, "core KB"), (CUSTOM, "custom docs")])
    hits = both.retrieve("How should I groom my German Shepherd and manage shedding?", top_k=3)
    top_doc, top_score = hits[0]
    # The breed-specific custom doc should outrank the generic grooming doc.
    assert top_doc.source == "custom docs"
    assert "german shepherd" in top_doc.title.lower()


def test_missing_source_directory_is_ignored():
    # A non-existent source contributes no documents rather than erroring.
    r = Retriever.from_directories([(KNOWLEDGE, "core KB"), (ROOT / "nope", "x")])
    assert len(r.documents) == len(Retriever.from_directory(KNOWLEDGE).documents)


# --- Specialization: answer styles --------------------------------------------

class _Recorder:
    class _Messages:
        def __init__(self):
            self.systems = []
            self.calls = 0

        def create(self, **kwargs):
            self.calls += 1
            self.systems.append(kwargs["system"][0]["text"])
            return type("R", (), {
                "content": [type("B", (), {"text": "ok"})()],
                "usage": type("U", (), {"input_tokens": 0, "output_tokens": 0})(),
            })()

    def __init__(self):
        self.messages = self._Messages()


@pytest.fixture
def retriever():
    return Retriever.from_default_sources()


def test_checklist_style_specializes_system_prompt(retriever):
    rec = _Recorder()
    advisor = CareAdvisor(retriever, client=rec, log_path=None)

    advisor.ask("How often should I walk my dog?", style="default")
    advisor.ask("How often should I walk my dog?", style="checklist")

    assert "ACTION CHECKLIST" not in rec.messages.systems[0]
    assert "ACTION CHECKLIST" in rec.messages.systems[1]
    # Different styles are cached separately -> the model is called for each.
    assert rec.messages.calls == 2


# --- Agentic plan-review workflow ---------------------------------------------

def _owner_with_gap() -> Owner:
    owner = Owner("Test", available_minutes=120)
    dog = Pet("Rex", "dog")
    dog.add_task(Task("Walk", 30, category="walk", preferred_time="08:00"))
    dog.add_task(Task("Meds", 5, category="meds", preferred_time="08:00"))  # conflict
    cat = Pet("Tom", "cat")
    cat.add_task(Task("Feed", 10, category="feeding", preferred_time="09:00"))  # no activity
    owner.add_pet(dog)
    owner.add_pet(cat)
    return owner


def test_agent_produces_grounded_recommendations():
    owner = _owner_with_gap()
    scheduler = Scheduler(available_minutes=owner.available_minutes)
    agent = PlanReviewAgent(owner, scheduler, Retriever.from_default_sources())

    result = agent.run()

    recs = result["recommendations"]
    assert any("conflict" in r.lower() for r in recs)  # detected the 08:00 clash
    assert any("Tom" in r and "activity" in r.lower() for r in recs)  # cat gap
    tools_used = {s.tool for s in result["trace"] if s.tool}
    assert {"find_conflicts", "pet_has_activity", "retrieve_guidance",
            "next_available_slot"} <= tools_used


def test_agent_trace_is_exportable(tmp_path):
    owner = _owner_with_gap()
    agent = PlanReviewAgent(owner, Scheduler(), Retriever.from_default_sources())
    agent.run()

    md = agent.trace_markdown()
    assert "tool-call" in md
    out = tmp_path / "trace.md"
    agent.save_trace_markdown(out)
    assert out.read_text(encoding="utf-8").startswith("# Agentic plan-review trace")


def test_clean_schedule_yields_no_activity_gap():
    owner = Owner("Test", available_minutes=120)
    dog = Pet("Rex", "dog")
    dog.add_task(Task("Walk", 30, category="walk", preferred_time="08:00"))
    owner.add_pet(dog)
    agent = PlanReviewAgent(owner, Scheduler(), Retriever.from_default_sources())

    recs = agent.run()["recommendations"]
    assert not any("activity" in r.lower() for r in recs)  # dog is covered


# --- Evaluation harness -------------------------------------------------------

def test_offline_evaluation_harness_all_pass():
    # The offline harness should report zero failures (deterministic, 0 tokens).
    assert evaluate(live=False) == 0

"""Tests for the RAG Care Advisor.

Every test here runs with a **fake Anthropic client**, so the suite costs zero
API tokens and needs no API key. The fake records the kwargs it was called with,
which lets us assert on prompt shape (prompt caching, plan context) and prove
the guardrail / response cache skip the model entirely.
"""

from pathlib import Path

import pytest

from advisor import REFUSAL_MESSAGE, CareAdvisor
from retrieval import Retriever

KNOWLEDGE_DIR = Path(__file__).resolve().parent.parent / "knowledge"

# A grounded answer that reuses words from the walking/feeding docs, so the
# grounding check scores it as well-supported.
GROUNDED_ANSWER = (
    "Most adult dogs need 30 to 60 minutes of walking each day, split across "
    "one or two walks. Puppies need shorter, more frequent walks."
)


class _FakeBlock:
    def __init__(self, text: str) -> None:
        self.text = text


class _FakeUsage:
    def __init__(self, input_tokens: int, output_tokens: int) -> None:
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


class _FakeResponse:
    def __init__(self, text: str) -> None:
        self.content = [_FakeBlock(text)]
        self.usage = _FakeUsage(120, 45)


class _FakeMessages:
    def __init__(self, text: str) -> None:
        self._text = text
        self.calls: list[dict] = []  # every create(...) kwargs, for assertions

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return _FakeResponse(self._text)


class FakeClient:
    """Stand-in for anthropic.Anthropic() that never touches the network."""

    def __init__(self, text: str = GROUNDED_ANSWER) -> None:
        self.messages = _FakeMessages(text)


@pytest.fixture
def retriever() -> Retriever:
    return Retriever.from_directory(KNOWLEDGE_DIR)


def make_advisor(retriever: Retriever, client: FakeClient) -> CareAdvisor:
    """An advisor wired to a fake client with logging disabled."""
    return CareAdvisor(retriever, client=client, log_path=None)


# --- Happy path ---------------------------------------------------------------

def test_on_topic_question_calls_model_and_answers(retriever):
    client = FakeClient()
    advisor = make_advisor(retriever, client)

    result = advisor.ask("How often should I walk my dog?")

    assert result.refused is False
    assert result.answer == GROUNDED_ANSWER
    assert len(client.messages.calls) == 1  # model was called exactly once
    assert "dog-walking" in result.source_ids  # retrieval found the right doc
    assert result.sources  # human-readable titles are populated


def test_confidence_is_high_for_grounded_answer(retriever):
    advisor = make_advisor(retriever, FakeClient())

    result = advisor.ask("How often should I walk my dog?")

    assert 0.0 < result.confidence <= 1.0
    assert result.confidence_label in {"Low", "Medium", "High"}
    # A strongly retrieved, grounded answer should not land in the "Low" bucket.
    assert result.confidence_label in {"Medium", "High"}


def test_ungrounded_answer_scores_lower_confidence(retriever):
    # The model returns text with no knowledge-base words -> low grounding.
    grounded = make_advisor(retriever, FakeClient(GROUNDED_ANSWER))
    ungrounded = make_advisor(
        retriever, FakeClient("Lorem ipsum dolor sit amet consectetur.")
    )

    high = grounded.ask("How often should I walk my dog?").confidence
    low = ungrounded.ask("How often should I walk my dog?").confidence

    assert low < high


# --- Guardrail ----------------------------------------------------------------

def test_off_topic_question_is_refused_without_calling_model(retriever):
    client = FakeClient()
    advisor = make_advisor(retriever, client)

    result = advisor.ask("How do I fix my car engine?")

    assert result.refused is True
    assert result.answer == REFUSAL_MESSAGE
    assert result.confidence == 0.0
    assert client.messages.calls == []  # guardrail spent zero tokens


def test_empty_question_is_refused(retriever):
    client = FakeClient()
    advisor = make_advisor(retriever, client)

    result = advisor.ask("   ")

    assert result.refused is True
    assert client.messages.calls == []


# --- Response cache -----------------------------------------------------------

def test_repeat_question_served_from_cache(retriever):
    client = FakeClient()
    advisor = make_advisor(retriever, client)

    first = advisor.ask("How often should I walk my dog?")
    second = advisor.ask("How often should I walk my dog?")

    assert first.cached is False
    assert second.cached is True
    assert second.answer == first.answer
    assert len(client.messages.calls) == 1  # the repeat did not call the model


def test_cache_key_normalizes_casing_and_spacing(retriever):
    client = FakeClient()
    advisor = make_advisor(retriever, client)

    advisor.ask("How often should I walk my dog?")
    result = advisor.ask("how often should i    WALK my dog")

    assert result.cached is True
    assert len(client.messages.calls) == 1


# --- Prompt shape (caching + plan integration) --------------------------------

def test_system_prompt_is_marked_for_prompt_caching(retriever):
    client = FakeClient()
    advisor = make_advisor(retriever, client)

    advisor.ask("How often should I walk my dog?")

    system = client.messages.calls[0]["system"]
    assert system[0]["cache_control"] == {"type": "ephemeral"}


def test_only_retrieved_snippets_are_sent_not_whole_kb(retriever):
    client = FakeClient()
    advisor = make_advisor(retriever, client)

    advisor.ask("How often should I walk my dog?")

    user_content = client.messages.calls[0]["messages"][0]["content"]
    # The walking doc is relevant and included...
    assert "walking" in user_content.lower()
    # ...but only the top_k (3) excerpts are sent, not the full 10-doc KB.
    assert "[3]" in user_content
    assert "[4]" not in user_content


def test_plan_context_is_included_in_prompt(retriever):
    client = FakeClient()
    advisor = make_advisor(retriever, client)

    advisor.ask("Does my schedule give my dog enough exercise?",
                plan_context="08:00 Morning walk (20 min)")

    user_content = client.messages.calls[0]["messages"][0]["content"]
    assert "Morning walk" in user_content


# --- Logging ------------------------------------------------------------------

def test_each_call_is_logged_as_jsonl(retriever, tmp_path):
    import json

    log_file = tmp_path / "advisor_log.jsonl"
    advisor = CareAdvisor(retriever, client=FakeClient(), log_path=log_file)

    advisor.ask("How often should I walk my dog?")  # answered
    advisor.ask("How do I fix my car engine?")  # refused

    lines = log_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    answered = json.loads(lines[0])
    refused = json.loads(lines[1])
    assert answered["refused"] is False and answered["source_ids"]
    assert refused["refused"] is True and refused["cache_hit"] is False

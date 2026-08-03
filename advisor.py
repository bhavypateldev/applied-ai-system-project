"""PawPal+ Care Advisor — a token-frugal RAG assistant.

This is the "AG" (Augmented Generation) half of RAG, wrapped in guardrails,
confidence scoring, caching, and logging. The whole thing is built to spend as
few Claude API tokens as possible:

1. **Local retrieval (0 tokens).** ``retrieval.py`` finds the most relevant
   knowledge-base snippets with TF-IDF — no embedding API.
2. **Guardrail before the call (0 tokens).** If nothing in the knowledge base is
   relevant enough (top similarity below a threshold), the advisor refuses
   *without* calling the model at all. Off-topic questions cost nothing.
3. **Response cache (0 tokens on repeats).** An identical question returns the
   stored answer instead of paying for it twice.
4. **Cheap model + small prompt.** Answers use Claude Haiku 4.5 (the least
   expensive capable model) and send only the top few retrieved snippets, not
   the whole knowledge base. The stable system prompt is marked for prompt
   caching so its cost drops as the knowledge base grows.
5. **Grounding + confidence (0 extra tokens).** Confidence is derived from the
   retrieval score and how much of the answer is supported by the retrieved
   text — no second "self-critique" model call.

Every call is logged (question, retrieved doc ids, tokens, confidence, whether
it was a cache hit) so cost and behavior are auditable.

The Anthropic client is injected, so tests pass a fake client and run with
**zero tokens and no API key**.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from retrieval import Retriever, tokenize

# Cheapest capable model; a one-line change swaps in Sonnet/Opus if desired.
DEFAULT_MODEL = "claude-haiku-4-5"

# Minimum top retrieval score (cosine, 0..1) to bother calling the model.
# On-topic questions score ~0.19-0.45; off-topic questions score 0.0, so 0.08
# cleanly separates them (see the threshold probe in the README).
DEFAULT_THRESHOLD = 0.08

SYSTEM_INSTRUCTIONS = (
    "You are PawPal+'s Care Advisor, a careful assistant for everyday pet-care "
    "planning. Follow these rules strictly:\n"
    "- Answer using ONLY the knowledge base excerpts provided in the user "
    "message. Do not add facts that are not supported by them.\n"
    "- If the excerpts do not cover the question, say you don't have enough "
    "information rather than guessing.\n"
    "- Keep answers short (2-4 sentences), practical, and specific.\n"
    "- You are not a veterinarian. For emergencies, injuries, or medical "
    "symptoms, tell the owner to contact their vet."
)

# Specialization (stretch feature): swappable answer styles. Each appends a
# constrained-format instruction plus a one-shot example to the system prompt so
# the model's output style measurably changes without any new logic. "default"
# is the standard 2-4 sentence prose answer.
STYLE_INSTRUCTIONS: dict[str, str] = {
    "default": "",
    "checklist": (
        "\n\nOUTPUT STYLE — respond as a SHORT ACTION CHECKLIST, not prose: at "
        "most 3 bullet points, each on its own line starting with '- ' and an "
        "imperative verb. Add a '(when: ...)' hint if timing matters. No intro or "
        "closing sentence.\n"
        "Example question: How often should I walk my dog?\n"
        "Example answer:\n"
        "- Walk 30-60 minutes total (when: morning + evening)\n"
        "- Keep puppy walks short and frequent\n"
        "- Walk before meals, not right after"
    ),
}

# Shown when the guardrail blocks a question before any model call.
REFUSAL_MESSAGE = (
    "I can only help with everyday pet-care topics covered in my knowledge base "
    "(walking, feeding, grooming, dental care, medication, enrichment, senior "
    "pets, puppies/kittens, and vet visits). I don't have information to answer "
    "that. For medical or emergency concerns, please contact your veterinarian."
)


@dataclass
class AdvisorResult:
    """The outcome of one advisor question, safe to display or serialize."""

    question: str
    answer: str
    confidence: float  # 0.0 .. 1.0
    confidence_label: str  # "High" / "Medium" / "Low"
    sources: list[str] = field(default_factory=list)  # human-readable titles
    source_ids: list[str] = field(default_factory=list)  # doc ids
    refused: bool = False  # True when blocked by the guardrail
    cached: bool = False  # True when served from the response cache
    input_tokens: int = 0
    output_tokens: int = 0


def _label_for(confidence: float) -> str:
    """Bucket a numeric confidence into a friendly label."""
    if confidence >= 0.7:
        return "High"
    if confidence >= 0.4:
        return "Medium"
    return "Low"


class CareAdvisor:
    """Retrieval-grounded pet-care advisor with guardrails and confidence."""

    def __init__(
        self,
        retriever: Retriever,
        client: object | None = None,
        model: str = DEFAULT_MODEL,
        threshold: float = DEFAULT_THRESHOLD,
        top_k: int = 3,
        max_tokens: int = 400,
        log_path: str | Path | None = "advisor_log.jsonl",
    ) -> None:
        """Wire up the advisor.

        ``client`` is any object exposing ``messages.create(...)`` like the
        Anthropic SDK; leave it ``None`` in production and it is created lazily
        on the first real call. Tests pass a fake client so nothing hits the
        network. ``log_path=None`` disables logging (used in tests).
        """
        self.retriever = retriever
        self.client = client
        self.model = model
        self.threshold = threshold
        self.top_k = top_k
        self.max_tokens = max_tokens
        self.log_path = Path(log_path) if log_path else None
        # question-key -> AdvisorResult, so repeat questions cost 0 tokens.
        self._cache: dict[str, AdvisorResult] = {}

    # -- public API -----------------------------------------------------------

    def ask(
        self,
        question: str,
        plan_context: str | None = None,
        style: str = "default",
    ) -> AdvisorResult:
        """Answer a pet-care question, grounded in the local knowledge base.

        ``plan_context`` optionally passes the current schedule (e.g. the output
        of ``Scheduler.explain``) so the advisor can review that specific plan.
        ``style`` selects an answer format (see ``STYLE_INSTRUCTIONS``): "default"
        prose or "checklist" for a constrained action list.
        """
        question = (question or "").strip()
        hits = self.retriever.retrieve(question, top_k=self.top_k) if question else []
        top_score = hits[0][1] if hits else 0.0

        # (1) Guardrail: nothing relevant -> refuse without spending any tokens.
        if top_score < self.threshold:
            result = AdvisorResult(
                question=question,
                answer=REFUSAL_MESSAGE,
                confidence=0.0,
                confidence_label="Low",
                refused=True,
            )
            self._log(result, top_score, cache_hit=False)
            return result

        # (2) Response cache: identical question (+ plan + style) -> reuse it.
        key = self._cache_key(question, plan_context, style)
        if key in self._cache:
            cached = replace(self._cache[key], cached=True)
            self._log(cached, top_score, cache_hit=True)
            return cached

        # (3) Generate a grounded answer with the (cheap) model.
        context = self._format_context(hits)
        response = self._create_message(context, question, plan_context, style)
        answer = self._extract_text(response).strip() or REFUSAL_MESSAGE
        in_tokens, out_tokens = self._usage(response)

        # (4) Confidence from retrieval strength + how grounded the answer is.
        grounding = self._grounding_score(answer, hits)
        retrieval_conf = min(1.0, top_score / 0.30)  # ~0.30 cosine ≈ strong match
        confidence = round(0.5 * retrieval_conf + 0.5 * grounding, 2)

        result = AdvisorResult(
            question=question,
            answer=answer,
            confidence=confidence,
            confidence_label=_label_for(confidence),
            sources=[doc.title for doc, _ in hits],
            source_ids=[doc.doc_id for doc, _ in hits],
            input_tokens=in_tokens,
            output_tokens=out_tokens,
        )
        self._cache[key] = result
        self._log(result, top_score, cache_hit=False)
        return result

    # -- model plumbing -------------------------------------------------------

    def _client_or_default(self) -> object:
        """Return the injected client, or lazily build a real Anthropic one.

        The import is local so that importing this module (and running the
        tests) never requires the ``anthropic`` package or an API key.
        """
        if self.client is None:
            import anthropic  # noqa: PLC0415 (intentionally lazy)

            self.client = anthropic.Anthropic()
        return self.client

    def _create_message(
        self,
        context: str,
        question: str,
        plan_context: str | None,
        style: str = "default",
    ) -> object:
        """Call the Messages API with a small, prompt-cached system prompt."""
        user_parts = [f"Knowledge base excerpts:\n{context}"]
        if plan_context:
            user_parts.append(f"The owner's current daily plan:\n{plan_context}")
        user_parts.append(
            f"Question: {question}\n\n"
            "Answer using only the excerpts above. If they don't cover it, say "
            "you don't have enough information."
        )
        system_text = SYSTEM_INSTRUCTIONS + STYLE_INSTRUCTIONS.get(style, "")
        return self._client_or_default().messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=[
                # Stable per style -> mark it for prompt caching so the prefix is
                # billed at a discount as the instructions/KB grow.
                {
                    "type": "text",
                    "text": system_text,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[{"role": "user", "content": "\n\n".join(user_parts)}],
        )

    @staticmethod
    def _extract_text(response: object) -> str:
        """Join the text blocks of a Messages API response."""
        content = getattr(response, "content", None)
        if content is None and isinstance(response, dict):
            content = response.get("content")
        parts: list[str] = []
        for block in content or []:
            text = getattr(block, "text", None)
            if text is None and isinstance(block, dict):
                text = block.get("text")
            if text:
                parts.append(text)
        return "".join(parts)

    @staticmethod
    def _usage(response: object) -> tuple[int, int]:
        """Pull (input_tokens, output_tokens) from a response, defensively."""
        usage = getattr(response, "usage", None)
        if usage is None and isinstance(response, dict):
            usage = response.get("usage")
        if usage is None:
            return 0, 0
        get = (lambda k: getattr(usage, k, 0)) if not isinstance(usage, dict) else usage.get
        return int(get("input_tokens") or 0), int(get("output_tokens") or 0)

    # -- grounding, context, keys, logging ------------------------------------

    @staticmethod
    def _format_context(hits: list[tuple]) -> str:
        """Render retrieved documents as numbered, labeled excerpts."""
        blocks = []
        for index, (doc, score) in enumerate(hits, start=1):
            blocks.append(
                f"[{index}] {doc.title} — source: {doc.source} "
                f"(relevance {score:.2f})\n{doc.text}"
            )
        return "\n\n".join(blocks)

    @staticmethod
    def _grounding_score(answer: str, hits: list[tuple]) -> float:
        """Fraction of the answer's content words that appear in the sources.

        A cheap, no-extra-tokens check that the model stayed on the retrieved
        material instead of inventing facts. Returns 0.0..1.0.
        """
        kb_tokens: set[str] = set()
        for doc, _ in hits:
            kb_tokens.update(tokenize(doc.text))
        answer_tokens = tokenize(answer)
        if not answer_tokens:
            return 0.0
        supported = sum(1 for tok in answer_tokens if tok in kb_tokens)
        return supported / len(answer_tokens)

    @staticmethod
    def _cache_key(question: str, plan_context: str | None, style: str = "default") -> str:
        """Normalize a question (+ plan + style) into a stable cache key."""
        base = " ".join(tokenize(question))
        if plan_context:
            base = f"{base}||{hash(plan_context)}"
        return f"{base}::{style}"

    def _log(self, result: AdvisorResult, top_score: float, cache_hit: bool) -> None:
        """Append one JSON line describing this call (for cost/behavior audits)."""
        if self.log_path is None:
            return
        record = {
            "ts": time.time(),
            "question": result.question,
            "refused": result.refused,
            "cache_hit": cache_hit,
            "top_score": round(top_score, 4),
            "source_ids": result.source_ids,
            "confidence": result.confidence,
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
        }
        with open(self.log_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")

    # -- convenience ----------------------------------------------------------

    def to_dict(self, result: AdvisorResult) -> dict:
        """Expose an AdvisorResult as a plain dict (handy for the UI/tests)."""
        return asdict(result)

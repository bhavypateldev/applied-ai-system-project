# Model Card — PawPal+ Care Advisor

A short, honest description of the AI feature in this project, its limits, and how I
built it. This is my responsible-AI reflection for the Applied AI System.

## System overview

The Care Advisor is a **Retrieval-Augmented Generation (RAG)** assistant added to my
PawPal+ pet-care scheduler. It retrieves relevant facts from a small local knowledge
base (`knowledge/*.md`) with a keyword TF-IDF search (`retrieval.py`), then asks
**Claude Haiku 4.5** to answer using only those facts (`advisor.py`). It attaches a
confidence score and its sources, refuses off-topic questions before ever calling the
model, caches repeats, and logs every call. It is **not** a veterinarian and is
designed for low token cost.

**Configuration**
- Model: `claude-haiku-4-5` (lowest-cost capable model; one-line change to upgrade)
- Retrieval: local TF-IDF + light stemming, top-k = 3, guardrail threshold = 0.08
- Confidence: `0.5 × retrieval_score + 0.5 × grounding_overlap` (a heuristic, 0–1)
- Safeguards: off-topic guardrail, "answer only from the sources" + "defer to a vet"
  system prompt, JSONL logging, injectable client for testing

## Limitations and biases

- **Tiny, general knowledge base.** Only ~10 short documents, focused on **dogs and
  cats** and general US pet-care norms in English. It has little or nothing for birds,
  reptiles, or small mammals, and no breed- or individual-specific detail. Advice is
  generic by design.
- **Keyword retrieval, not semantic.** TF-IDF matches on shared words. A question that
  uses different vocabulary than the docs (e.g. "pooch" instead of "dog") can retrieve
  poorly or be refused, even though the answer exists. Light stemming helps but does not
  solve synonymy.
- **Confidence is a heuristic, not a calibrated probability.** It rewards lexical
  overlap between the answer and the sources. A *correct* answer paraphrased in
  different words scores lower grounding than it deserves, and in principle a
  lexically-overlapping but subtly wrong answer could score high. Treat it as a signal,
  not a guarantee.
- **The model can still be wrong within scope.** Haiku can oversimplify or state
  something not fully supported despite the "use only the sources" instruction; the
  grounding check catches unsupported *wording*, not every unsupported *claim*.
- **Not medical advice.** It cannot assess an individual animal, diagnose, or handle
  emergencies, and it should never be used for those.

## Could the AI be misused, and how I prevent it

- **Misuse: relying on it for medical or emergency decisions.** *Prevention:* the system
  prompt instructs the model to tell owners to contact a vet for injuries, symptoms, or
  emergencies, and the UI carries a "not a substitute for a veterinarian" caption. A
  next step would be explicit emergency-keyword detection that always returns a
  "call your vet" response.
- **Misuse: asking off-topic or manipulative questions to get the model to speak
  outside its knowledge.** *Prevention:* the retrieval **guardrail refuses anything
  below the relevance threshold without calling the model**, and the model is
  constrained to answer only from the retrieved excerpts, which limits made-up content.
- **Misuse: running up API cost.** *Prevention:* off-topic questions and repeats cost
  zero tokens (guardrail + cache), only top-k snippets are sent, and every call is
  logged with its token count so usage is auditable. Rate limiting would be a sensible
  addition for a public deployment.
- **Privacy.** The API key is read from an environment variable or a gitignored
  `.streamlit/secrets.toml`, never committed, and the knowledge base contains no
  personal data.

## What surprised me while testing reliability

- **A stemming quirk quietly defeated the guardrail.** Off-topic questions scored a
  clean 0.000 — except "how do I fix my **car** engine?", which scored ~0.10 because my
  stemmer folded the knowledge-base word "**caring**" down to "car". A naive threshold
  would have let a car-repair question into the pet-care advisor. I only noticed it by
  printing the actual retrieval scores, then fixed the `-ing` rule so it never produces
  a three-letter stem.
- **How cheap "testing an AI" can be.** By making the Anthropic client injectable, 11
  tests exercise the guardrail, cache, grounding, confidence, and prompt shape with a
  fake client — **zero tokens and no API key**. I expected testing an LLM feature to be
  awkward and expensive; the boundary was the whole trick.

## Collaboration with AI during this project

I built this with **Claude (via Claude Code)** as a pair-programmer. I owned the design
decisions and verified everything by running it; Claude accelerated the implementation.

**One helpful suggestion.** Claude proposed the core token-saving architecture: run
local retrieval first and **refuse below a similarity threshold *before* calling the
model**, and make the API client a constructor argument so tests inject a fake. This
single idea gave me three wins at once — off-topic questions cost nothing, the feature
became safer (a hard boundary on what it will answer), and the whole AI test suite runs
for free. I adopted it as the backbone of `advisor.py`.

**One flawed suggestion.** Claude's first version of the retriever's stemmer folded
"caring" → "car", which made the off-topic question "fix my car engine" *falsely match*
the knowledge base — exactly the kind of false positive the guardrail is supposed to
stop. In the same session it also wrote a test asserting the phrase "litter box" would
never appear in the prompt for a dog-walking question; that assumption was wrong,
because the senior-pets document legitimately ranked in the top-3 results. I caught both
by probing the real retrieval scores and running the tests, then fixed the stemmer rule
and rewrote the test to check the invariant that actually matters (only the top-k
documents are sent, not the whole knowledge base). The lesson: when the AI hands you a
test or a "clever" transformation, verify it by running the code — don't trust the
assertion it wrote for itself.

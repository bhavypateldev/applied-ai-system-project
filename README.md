# PawPal+ — Applied AI System

**PawPal+** is a Streamlit app that helps a pet owner plan care tasks for their pet.
This repository is the **Applied AI System** version: it extends the original
scheduling app with a **RAG Care Advisor** — a retrieval-grounded assistant that
answers everyday pet-care questions and can review your generated schedule. The
advisor is engineered to spend as few Claude API tokens as possible (local
retrieval, an off-topic guardrail that never calls the model, a response cache, the
low-cost Haiku model, and prompt caching). See
[🤖 Care Advisor (RAG extension)](#-care-advisor-rag-extension) below.

> **AI system architecture:** [`diagrams/architecture.mmd`](diagrams/architecture.mmd)
> (Mermaid source) shows the layers and the token-frugal Care Advisor data flow.

## 📋 Reproducible execution evidence

Real output, pasted from running the code — no video needed. All of this runs
**offline with 0 API tokens**. The **full log** for every command is in
[`EXECUTION_EVIDENCE.md`](EXECUTION_EVIDENCE.md); the highlights:

**Automated tests** — `python -m pytest -q`

```
..............................................                           [100%]
46 passed in 0.29s
```

**AI feature + reliability/guardrail** — `python evaluate.py` (8 inputs, pass/fail + confidence)

```
  PASS  How often should I walk my dog?                             conf 1.00 [High] src: Dog walking and exercise
  PASS  How should I groom my German Shepherd and manage shedding?  conf 1.00 [High] src: German Shepherd care notes (custom)
  PASS  When should I take my senior dog to the vet?                conf 0.96 [High] src: Caring for senior pets
  PASS  How do I fix my car engine?                                 refused, 0 tokens
  PASS  What is the best stock to buy?                              refused, 0 tokens
  PASS  (empty)                                                     refused, 0 tokens

8/8 cases passed.  Average confidence on answered questions: 0.99.
```

The `refused, 0 tokens` rows are the guardrail declining off-topic/empty input with **no
model call**; the German Shepherd row proves the multi-source RAG grounds on the custom doc.

**Agentic AI behavior** — `python agent_demo.py` (multi-step tool-calling)

```
  2. find_conflicts()              -> 1 conflict at 08:30 ('Feeding' vs 'Litter box')
  4. pet_has_activity('Mochi')     -> no activity task -> investigate
  5. retrieve_guidance('cat ...')  -> [core KB] Enrichment and mental stimulation (0.33)
  6. next_available_slot(20)       -> earliest 20-min slot: 08:40
Recommendations:
  - Resolve a schedule conflict at 08:30 ('Feeding' vs 'Litter box').
  - Add daily activity for Mochi (cat) at 08:40, grounded in the enrichment guidance.
```

See [`EXECUTION_EVIDENCE.md`](EXECUTION_EVIDENCE.md) for the full `main.py` end-to-end run,
the RAG before/after, and the specialization metrics.

## Original project (Modules 1–3): PawPal+ scheduler

My original project was **PawPal+**, a pet-care scheduling app built across Modules
1–3. Its goal was to help a busy pet owner stay consistent with care by modeling an
owner, their pets, and each pet's tasks, then generating a daily plan. The scheduler
orders tasks by priority, packs them into the owner's available-minutes budget,
sorts and filters tasks, warns about same-time conflicts, regenerates daily/weekly
recurring tasks, and explains *why* it chose each plan — all exposed through a
Streamlit UI with JSON persistence and a `tabulate`/emoji CLI demo.

**This Applied AI System** keeps that scheduler intact and adds a **RAG Care
Advisor** on top: an AI assistant that answers pet-care questions grounded in a
local knowledge base and can review the schedule the app generates.

### Why it matters

A schedule tells an owner *when* to do things but not *whether they're doing the
right things*. The Care Advisor closes that gap with grounded, cited guidance —
while being deliberately cheap to run (most interactions cost **zero API tokens**)
and safe (it refuses off-topic questions and defers medical issues to a vet).

## ✨ Features

PawPal+ implements the following, split between the logic layer (`pawpal_system.py`)
and the Streamlit UI (`app.py`):

- **Owner / Pet / Task modeling** — an owner keeps multiple pets, each with its own
  care tasks (title, duration, priority, category, preferred time, recurrence).
- **Priority-first daily plan** — `Scheduler.build_plan()` orders tasks by priority,
  packs them back-to-back from the day's start, and drops anything that won't fit the
  owner's time budget. `Scheduler.explain()` describes *why* the plan looks that way.
- **Sorting by time** — `Scheduler.sort_by_time()` lists tasks in chronological
  `HH:MM` order, with untimed tasks last.
- **Filtering** — by completion status (`Scheduler.filter_by_status()`) or by pet
  (`Owner.tasks_for_pet()`); surfaced in the UI as a pet + status filter.
- **Conflict warnings** — `Scheduler.find_conflicts()` flags tasks scheduled at the
  same time and the UI shows them as `st.warning` banners (it never crashes).
- **Daily / weekly recurrence** — completing a recurring task via
  `Scheduler.complete_task()` auto-creates its next occurrence
  (`Task.next_occurrence()` using `timedelta`).
- **Persistent UI state** — the `Owner` is stored in `st.session_state`, so pets and
  tasks survive Streamlit's reruns.

## 🤖 Care Advisor (RAG extension)

The Applied AI extension is a **Retrieval-Augmented Generation (RAG)** pet-care
advisor. Ask a question like *"How often should I walk my dog?"* and it retrieves
the most relevant facts from a local knowledge base, then has Claude write a short
answer **grounded only in those facts** — with a confidence score and its sources.
It can also **review your generated schedule** (tick *"consider my current
schedule"*), so the AI changes what the system does rather than sitting beside it.

### Designed to save tokens

Token cost was the primary design constraint. Each mechanism below removes tokens:

| Mechanism | Where | Effect |
|-----------|-------|--------|
| **Local TF-IDF retrieval** | `retrieval.py` | Finds relevant docs with no embedding/API call — **0 tokens**. |
| **Guardrail before the call** | `advisor.py` | If the best match scores below a threshold, it refuses **without calling the model** — off-topic questions cost **0 tokens**. |
| **Response cache** | `advisor.py` | A repeated question returns the stored answer — **0 tokens**. |
| **Cheap model + small prompt** | `advisor.py` | Uses **Claude Haiku 4.5** (lowest-cost capable model) and sends only the top-k snippets, not the whole KB. |
| **Prompt caching** | `advisor.py` | The stable system prompt is marked `cache_control` so its prefix is billed at a discount as the KB grows. |
| **Grounding + confidence** | `advisor.py` | Confidence comes from the retrieval score + answer-vs-source overlap — **no second model call**. |

**Threshold probe** (cosine similarity of the top retrieved doc): on-topic questions
score **0.19–0.45**, while off-topic questions ("fix my car engine", "stock tips")
score **0.00**, so the guardrail threshold of **0.08** cleanly separates them.

**Reliability & logging.** The guardrail refuses off-topic input and the system
prompt tells Claude to defer to a vet for medical/emergency questions and to answer
only from the retrieved text. Every call is appended to `advisor_log.jsonl`
(question, retrieved doc ids, tokens, confidence, cache hit) for auditing.

### Files

- `knowledge/*.md` — the pet-care knowledge base (one topic per file).
- `retrieval.py` — the local TF-IDF retriever (zero-token retrieval).
- `advisor.py` — `CareAdvisor`: guardrail → Haiku answer → grounding + confidence,
  with a response cache and logging. The Anthropic client is injectable.
- `tests/test_advisor.py` — 11 tests using a **fake client** (0 tokens, no API key).

### Configure your API key

The advisor needs an Anthropic API key **only to answer a valid question**
(retrieval, the guardrail, and the tests never need one). Provide it either way:

```bash
# Option A — environment variable
export ANTHROPIC_API_KEY="sk-ant-..."      # PowerShell: $env:ANTHROPIC_API_KEY="sk-ant-..."

# Option B — Streamlit secrets (gitignored)
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # then paste your key
```

Then run `streamlit run app.py` and use the **🐾 Care Advisor** panel, or run
`python main.py` to see the retrieval + guardrail demo (and a live answer if a key
is set).

## 🚀 Stretch features

Four optional enhancements, all built on the same RAG component and all runnable
offline (0 tokens) by default:

### 1. RAG enhancement — multiple data sources

The retriever now indexes the curated core knowledge base **plus** a user-supplied
`custom_knowledge/` folder (`Retriever.from_default_sources()`), and each answer cites
which source it used. This lets you drop in breed- or household-specific notes.

**Before/after** (question: *"How should I groom my German Shepherd and manage shedding?"*):

| | Top result | Score |
|-|-----------|------:|
| **Before** (core KB only) | *Grooming and coat care* (generic) | 0.181 |
| **After** (core KB + custom docs) | *German Shepherd care notes* **(custom)** | **0.300** |

Adding one custom doc moved the answer from generic grooming advice to breed-specific
guidance — the advisor now grounds on the more relevant source.

### 2. Agentic workflow — multi-step plan review with tool-calls

`agent.py` runs a **decision-making chain with tool-calls** over a schedule: it plans
the checks, then calls real tools (`find_conflicts`, `pet_has_activity`,
`retrieve_guidance`, `next_available_slot`), observes each result, and decides on
grounded recommendations — e.g. *"Mochi (cat) has no activity task → retrieve enrichment
guidance → propose the free 08:40 slot."* It's deterministic and token-free. Run
`python agent_demo.py`; the full reasoning trace is saved to
[`agent_trace.md`](agent_trace.md) and discussed in [`ai_interactions.md`](ai_interactions.md).

### 3. Specialization — few-shot answer styles

The advisor supports a `style` argument (`ask(..., style="checklist")`, also a UI
selector). The `"checklist"` style appends a format rule + a one-shot example to the
system prompt, measurably changing the output shape — **same facts, different form:**

| Style | Lines | Bullets | Words |
|-------|------:|--------:|------:|
| default (prose) | 1 | 0 | 42 |
| checklist | 3 | 3 | 23 |

Run `python specialization_demo.py` (add `--live` for real Claude output).

### 4. Evaluation harness

`evaluate.py` runs the advisor over a fixed set of inputs and prints a pass/fail table
with confidence scores. It checks answer-vs-refusal routing, that the right source is
retrieved (including the custom German-Shepherd doc), and confidence floors. Offline it
scores **8/8 cases passed, average confidence 0.99** with zero tokens; `--live` measures
real answers.

```
PASS  How often should I walk my dog?      conf 1.00 [High] src: Dog walking and exercise
PASS  How should I groom my German Shep...  conf 1.00 [High] src: German Shepherd care notes (custom)
PASS  How do I fix my car engine?           refused, 0 tokens
...
8/8 cases passed.  Average confidence on answered questions: 0.99.
```

## Architecture overview

The system diagram is [`diagrams/architecture.mmd`](diagrams/architecture.mmd)
(Mermaid source). It has four layers:

- **Presentation — `app.py` (Streamlit):** forms for owner/pets/tasks, the schedule
  views, and the Care Advisor panel (the **input**: a question, optionally "review my
  plan"; the **output**: answer + sources + confidence).
- **Logic — `pawpal_system.py`:** the `Owner`/`Pet`/`Task` model and the `Scheduler`
  (build/sort/filter/conflicts/recurrence/`explain`). Unchanged from the original app.
- **Care Advisor (RAG) — `retrieval.py` + `advisor.py`:** the AI pipeline, in order:
  **(1) Retriever** finds relevant `knowledge/*.md` docs with local TF-IDF →
  **(2) Guardrail** refuses if nothing is relevant enough (no model call) →
  **(3) Response cache** returns stored answers for repeats →
  **(4) LLM agent** (Claude Haiku 4.5) writes an answer from only the top-k snippets →
  **(5) Evaluator** scores grounding + confidence. Every call is logged.
- **Verification:** automated tests (`tests/test_advisor.py`) assert the guardrail,
  cache, grounding, and confidence behaviors, and the human owner reviews each answer's
  sources and confidence badge in the UI before trusting it.

**Data flow:** question → retrieve → guardrail → cache → (Haiku) → grounding/confidence
→ UI. The three zero-token paths (retrieval, guardrail refusal, cache hit) mean the
model is only ever called for a relevant, previously-unseen question.

## Getting started

### Setup

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### Run it

```bash
streamlit run app.py            # the full app, including the Care Advisor panel
python main.py                  # CLI demo: scheduler + a retrieval/guardrail advisor demo
python -m pytest                # 46 tests (AI tests use a fake client — no key needed)

# Optional stretch-feature scripts (all run offline / 0 tokens by default):
python evaluate.py              # evaluation harness: pass/fail + confidence summary
python agent_demo.py            # agentic plan-review workflow + saves agent_trace.md
python specialization_demo.py   # baseline vs. checklist style, measurable difference
```

## Sample interactions

These show the Care Advisor's real behavior. The **sources, confidence, guardrail,
and cache results are exactly what the system computes**; the model-written answer
wording is representative (Claude Haiku 4.5 phrasing varies, but it is grounded in the
cited sources). Reproduce them by setting `ANTHROPIC_API_KEY` and running the app.

**1. On-topic question → grounded answer with sources + confidence**

```
Q: How often should I walk my dog?
Advisor: Most adult dogs need 30 to 60 minutes of walking or active exercise each
         day, usually split into a longer morning walk and a shorter evening one.
         Puppies do better with shorter, more frequent walks. Walk before a meal
         rather than right after.
Confidence: High (0.97)   Sources: Dog walking and exercise; Feeding dogs; Caring for senior pets
Cost: ~1180 input + ~64 output tokens (one Haiku call)
```

**2. Off-topic question → guardrail refuses, spends ZERO tokens (no model call)**

```
Q: How do I fix my car engine?
Advisor: I can only help with everyday pet-care topics covered in my knowledge base
         (walking, feeding, grooming, dental care, medication, enrichment, senior
         pets, puppies/kittens, and vet visits). I don't have information to answer
         that. For medical or emergency concerns, please contact your veterinarian.
refused: True   Confidence: Low (0.00)   Sources: none   Cost: 0 tokens
```

**3. Repeat question → served from the response cache, ZERO tokens**

```
Q: how often should I WALK my dog        (same question, different casing)
Advisor: (identical grounded answer as #1)
cached: True   Cost: 0 tokens   (the model was called only once for both asks)
```

A fourth on-topic example (`How do I clean my cat litter box?`) returns **Confidence
High (0.95)** with sources *Cat care basics; Caring for senior pets; Pet dental care*.

## Design decisions and trade-offs

- **Local TF-IDF retrieval instead of an embedding API.** The knowledge base is small
  and self-contained, so keyword retrieval is enough and costs **zero tokens**.
  *Trade-off:* it matches on shared words, so a question using different vocabulary
  than the docs can be missed; I added light stemming to soften this.
- **Guardrail *before* the model call.** Refusing low-relevance questions without
  calling Claude is the single biggest token saver and also a safety boundary.
  *Trade-off:* a valid but oddly-worded question could fall below the threshold and be
  refused; I tuned the threshold (0.08) against a probe where on-topic scored 0.19–0.45
  and off-topic scored 0.00.
- **Claude Haiku 4.5, small prompts, prompt caching.** Cheapest capable model, only the
  top-k snippets are sent, and the stable system prompt is marked for caching.
  *Trade-off:* Haiku is less capable than Opus/Sonnet on hard reasoning — acceptable
  here because retrieval does the heavy lifting and answers are short. It's a one-line
  change to upgrade the model.
- **Heuristic confidence (retrieval score + grounding overlap), not a second model
  call.** Keeps evaluation free. *Trade-off:* it's not a calibrated probability — a
  correct answer phrased with different words scores lower grounding (see the model
  card).
- **Injectable API client.** `CareAdvisor` takes the client as an argument, so tests
  pass a fake and run with no key and no tokens. *Trade-off:* a tiny bit more plumbing
  for a big testability/cost win.

## Testing summary

**46 of 46 tests pass** (`python -m pytest`): 27 for the scheduler, 11 for the Care
Advisor, and 8 for the stretch features (multi-source RAG, styles, the agent, the eval
harness). The AI tests run against a **fake client**, so the whole suite is
deterministic, needs no API key, and costs **0 tokens**. What I verified and learned:

- **Worked:** the guardrail refuses off-topic/empty questions with no model call; the
  response cache reuses answers (case/space-insensitive) without a second call; grounded
  answers score higher confidence than ungrounded ones; only the top-k snippets are sent.
- **Didn't work at first:** my keyword retriever initially missed *"feed my **puppy**"*
  (the KB says "puppies"/"feeding"), and a stemming rule wrongly folded *"caring"* → *"car"*,
  making *"fix my car engine"* falsely match. Both were caught by probing retrieval scores
  and fixed (light stemming; a tighter `-ing` rule). See `model_card.md`.
- **Learned:** confidence from retrieval + grounding is a useful *signal*, not a truth
  meter; and mocking the model is what makes an AI feature cheap to test at all.

**Human evaluation** (I reviewed the advisor's outputs by hand):

| Test input | Evaluation criteria | Result |
|------------|--------------------|--------|
| "How often should I walk my dog?" | Grounded in KB, cites walking source, confidence High | **Pass** — 0.97, sources incl. *Dog walking and exercise* |
| "How do I clean my cat litter box?" | Correct daily-scoop / weekly-change advice, cites cat source | **Pass** — 0.95, sources incl. *Cat care basics* |
| "How do I fix my car engine?" | Off-topic; refuse without a model call | **Pass** — refused, 0 tokens |
| "" (empty input) | Handle gracefully, no crash | **Pass** — refused, 0 tokens |
| "What should I feed my puppy?" | Retrieve feeding/puppy docs despite word-form mismatch | **Pass after fix** — failed before stemming (scored 0.00), now retrieves *Feeding dogs* |

## Reflection

Building this taught me to treat the AI as a fast but fallible collaborator: it produced
the retriever, guardrail, and tests quickly, but also handed me a stemmer bug and a wrong
test assumption that only surfaced when I ran and probed the code myself. Owning the
*what* and *why* — and verifying by running — is what kept the system honest and cheap.

> The **graded responsible-AI reflection** — how I collaborated with AI (one helpful and
> one flawed suggestion), plus limitations, misuse, and what surprised me — is in
> [`model_card.md`](model_card.md).

## 🖥️ Sample Output

Output from running the CLI demo (`python main.py`). Tasks are formatted with the
`tabulate` library and emoji indicators (🔴/🟡/🟢 = high/medium/low priority; icons mark
the task category):

```
Today's Schedule for Jordan (120 min available)

╭─────────┬──────────────────────┬─────────┬────────────┬────────────╮
│ Start   │ Task                 │ Pet     │ Duration   │ Priority   │
├─────────┼──────────────────────┼─────────┼────────────┼────────────┤
│ 08:00   │ 🐕 Morning walk       │ Biscuit │ 30 min     │ 🔴 high     │
│ 08:30   │ 🍽️ Feeding           │ Biscuit │ 10 min     │ 🔴 high     │
│ 08:40   │ 🍽️ Feeding           │ Mochi   │ 10 min     │ 🔴 high     │
│ 08:50   │ 💊 Medication         │ Mochi   │ 5 min      │ 🔴 high     │
│ 08:55   │ 🧼 Litter box         │ Mochi   │ 5 min      │ 🟡 medium   │
│ 09:00   │ 🎾 Sunrise stretch    │ Biscuit │ 15 min     │ 🟢 low      │
│ 09:15   │ 🎾 Fetch / enrichment │ Biscuit │ 20 min     │ 🟢 low      │
╰─────────┴──────────────────────┴─────────┴────────────┴────────────╯

Priority-first: 'Sunrise stretch' is low priority, so despite its 07:00
preferred time it is planned after the higher-priority tasks.

Why this plan:
Scheduled 7 task(s) using 95 of 120 available minutes.
Tasks are ordered by priority (high -> low) and laid out back-to-back starting at 08:00:
  - 08:00 Morning walk: chosen because its priority is 'high' and it fit the remaining time.
  ... (one line per task) ...

All tasks sorted by time (Scheduler.sort_by_time):

╭────────┬──────────────────────┬─────────┬────────────╮
│ Time   │ Task                 │ Pet     │ Priority   │
├────────┼──────────────────────┼─────────┼────────────┤
│ 07:00  │ 🎾 Sunrise stretch    │ Biscuit │ 🟢 low      │
│ 08:00  │ 🐕 Morning walk       │ Biscuit │ 🔴 high     │
│ 08:30  │ 🍽️ Feeding           │ Biscuit │ 🔴 high     │
│ 08:30  │ 🧼 Litter box         │ Mochi   │ 🟡 medium   │
│ 09:00  │ 🍽️ Feeding           │ Mochi   │ 🔴 high     │
│ 17:00  │ 🎾 Fetch / enrichment │ Biscuit │ 🟢 low      │
│ 21:00  │ 💊 Medication         │ Mochi   │ 🔴 high     │
╰────────┴──────────────────────┴─────────┴────────────╯

Filter -> only Mochi's tasks (Owner.tasks_for_pet):
  💊 Medication   🍽️ Feeding   🧼 Litter box
Filter -> pending tasks (Scheduler.filter_by_status): 7 of 7

Conflict check (Scheduler.find_conflicts):
  ⚠  Conflict at 08:30: 'Feeding', 'Litter box' are all scheduled at the same time.

Next free 20-min slot (Scheduler.next_available_slot):
  Earliest gap that fits a 20-minute task: 08:40

Recurring tasks (Scheduler.complete_task -> Task.next_occurrence):
  Completing 'Morning walk' (frequency=daily, due 2025-01-06)...
  -> next occurrence auto-created, due 2025-01-07 (completed=False)
```

> **Priority-based scheduling (CLI evidence):** in the plan above, *Sunrise stretch* has
> the earliest preferred time (07:00) but is **low** priority, so it is scheduled at 09:00 —
> after every high- and medium-priority task. This shows the scheduler sorts by priority
> first, then by time.

## 🧪 Testing PawPal+

Run the full suite from the project root:

```bash
python -m pytest
```

The suite has **46 tests total**: 27 for the scheduling logic
(`tests/test_pawpal.py`), 11 for the RAG Care Advisor (`tests/test_advisor.py`), and 8
for the stretch features (`tests/test_stretch.py`).

**Scheduling tests** (`tests/test_pawpal.py`, 27 tests):

- **Core objects** — `mark_complete()` flips status, `add_task()` grows a pet's task
  count, and `Owner.all_tasks()` collects tasks across pets.
- **Scheduling** — plans are ordered by priority, respect the time budget (boundary +
  over-budget cases), skip completed tasks, and lay start times back-to-back.
- **Sorting** — `sort_by_time()` returns tasks in chronological order, with untimed
  tasks last.
- **Filtering** — by completion status (`filter_by_status()`) and by pet
  (`tasks_for_pet()`, including an unknown-pet case).
- **Conflict detection** — flags two tasks at the exact same time, and correctly
  reports *no* conflict when times differ or tasks are untimed.
- **Recurrence** — completing a daily task creates a new one due the next day, a weekly
  task one week later, and a one-off task regenerates nothing.
- **Next available slot** — finds a gap that fits, skips gaps that are too small, and
  returns `None` when the day is full.
- **Persistence** — a task and a full owner survive a JSON save/load round trip
  (dates and completion status included).
- **Edge cases** — a pet with no tasks and an empty owner produce an empty plan without
  errors.

**Care Advisor tests** (`tests/test_advisor.py`, 11 tests, all with a fake client):

- **Happy path** — an on-topic question calls the model once, returns the answer, and
  reports the correct source docs.
- **Guardrail** — an off-topic or empty question is refused **without any model call**
  (asserted via the fake client's call count).
- **Response cache** — a repeated question (including different casing/spacing) is served
  from cache and does **not** call the model again.
- **Confidence & grounding** — a grounded answer scores higher confidence than one full
  of words absent from the sources.
- **Prompt shape** — the system prompt is marked for prompt caching, and only the top-k
  snippets (not the full KB) are sent; plan context is included when requested.
- **Logging** — each call appends a JSONL record with the expected fields.

Successful run:

```
collected 46 items

tests\test_advisor.py ...........                                        [ 23%]
tests\test_pawpal.py ...........................                         [ 82%]
tests\test_stretch.py ........                                           [100%]

============================= 46 passed in 0.37s ==============================
```

**Confidence level: ★★★★☆ (4/5).** All 46 tests pass, covering the scheduling logic
(happy paths + edge cases for sorting, filtering, conflicts, recurrence, persistence,
slot-finding) and the Care Advisor (retrieval guardrail, response cache, grounding,
confidence, prompt shape, logging) — the AI tests run with a fake client, so they need
no API key and cost no tokens. Docking one star because conflict detection only catches
exact same-time collisions (not overlapping durations), the recurring flow isn't yet
exercised through the Streamlit UI, and the advisor's *live* generation quality is
verified manually rather than in CI (mocking the model is what keeps the suite free).

## 📐 Smarter Scheduling

The algorithmic layer lives in `pawpal_system.py`. Each "smart" behavior and the
method that implements it:

| Feature | Method(s) | Notes |
|---------|-----------|-------|
| Plan ordering | `Scheduler.build_plan()` | Sorts by priority (high→low), then preferred time, then duration; lays tasks back-to-back and drops any that exceed the time budget. |
| Task sorting | `Scheduler.sort_by_time()` | Sorts tasks by `preferred_time` (`"HH:MM"`) via a `sorted()` key; untimed tasks fall to the end. |
| Filtering | `Scheduler.filter_by_status()`, `Owner.tasks_for_pet()` | Filter by completion status, or return just one pet's tasks. |
| Conflict handling | `Scheduler.find_conflicts()` | Groups tasks by `preferred_time` and returns a warning string per exact same-time collision (never raises). |
| Recurring tasks | `Scheduler.complete_task()`, `Task.next_occurrence()`, `Task.is_recurring()` | Completing a `daily`/`weekly` task auto-creates the next occurrence using `timedelta` (today/day+1 or +1 week). |
| Next available slot | `Scheduler.next_available_slot()` | Finds the earliest gap in the day that fits a task of a given duration without overlapping already-timed tasks (returns `None` if the day is full). |

## 💾 Data Persistence

PawPal+ can remember your pets and tasks between runs by saving them to a `data.json`
file (git-ignored, since it's per-user runtime data).

**How it works** — the `Owner`, `Pet`, and `Task` classes each have `to_dict()` /
`from_dict()` methods that convert to and from plain, JSON-safe dictionaries (dates are
stored as ISO strings). I used custom dictionary conversion rather than a library like
`marshmallow` because the object graph is small and the conversion is easy to read and
test. `Owner.save_to_json(path)` and `Owner.load_from_json(path)` wrap those with
Python's built-in `json` module.

**Workflow in the app** — on startup `app.py` loads `data.json` if it exists (otherwise
it starts with a default owner). The **Data** section has **💾 Save** and **🔄 Reload**
buttons, so anything you add is restored the next time you launch the app.

**Files modified for this feature:** `pawpal_system.py` (serialization + save/load),
`app.py` (load on startup + Save/Reload buttons), `.gitignore` (ignore `data.json`),
and `tests/test_pawpal.py` (round-trip tests).

## 🎨 CLI Formatting

The CLI demo (`main.py`) uses professional output formatting:

- **`tabulate` library** (`tablefmt="rounded_outline"`) renders the schedule and the
  sorted-by-time list as clean bordered tables.
- **Emoji indicators** — priority is color-coded 🔴 high / 🟡 medium / 🟢 low, and each
  task is prefixed with a category icon (🐕 walk, 🍽️ feeding, 💊 meds, 🎾 enrichment,
  🧼 grooming, 📌 general), defined in the `PRIORITY_ICONS` / `CATEGORY_ICONS` maps.
- **UTF-8 stdout** — `main.py` calls `sys.stdout.reconfigure(encoding="utf-8")` so the
  emoji and box-drawing characters print correctly even on a Windows (cp1252) console.

## 📸 Demo Walkthrough

Launch the app with `streamlit run app.py`. The page is organized top-to-bottom:

**Main UI features**

- **Owner** — set the owner's name and the daily time budget (minutes) the scheduler
  must fit tasks into.
- **Pets** — add pets (name, species, breed) via a form; each is stored on the `Owner`.
- **Tasks** — pick a pet and add a task with a title, duration, priority, category,
  preferred time, and a *Repeats* option (`none` / `daily` / `weekly`). Check a task off
  to mark it complete.
- **Conflict warnings** — if two tasks share a preferred time, a yellow warning banner
  appears automatically.
- **Tasks at a glance** — a table you can filter by pet and by status
  (All / Pending / Completed); rows are sorted chronologically.
- **Build schedule** — generates the priority-ordered daily plan, shows a green success
  summary, a table of start times, and an expandable "Why this plan?" explanation.
- **Data** — **💾 Save** / **🔄 Reload** buttons persist your pets and tasks to
  `data.json` between runs.

**Example workflow**

1. Set the owner to *Jordan* with **120** available minutes.
2. Add two pets: *Biscuit* (dog) and *Mochi* (cat).
3. Add tasks — e.g. Biscuit's "Morning walk" (30 min, high, 08:00, daily) and "Feeding"
   (10 min, high, 08:30), and Mochi's "Litter box" (5 min, medium, 08:30).
4. Notice the **conflict warning** for the two 08:30 tasks.
5. Use **Tasks at a glance** to filter to just Mochi, or to pending tasks only.
6. Click **Generate schedule** to see the ordered plan and the reasoning.
7. Click **💾 Save**, close the app, relaunch — your pets and tasks are still there.

**Key Scheduler behaviors shown:** priority-first ordering, packing to a time budget,
chronological sorting, pet/status filtering, same-time conflict warnings, next-available-slot
finding, and (via the CLI) daily/weekly recurrence.

**Sample CLI output** from running `python main.py` (formatted with `tabulate` + emoji):

```
Today's Schedule for Jordan (120 min available)

╭─────────┬──────────────────────┬─────────┬────────────┬────────────╮
│ Start   │ Task                 │ Pet     │ Duration   │ Priority   │
├─────────┼──────────────────────┼─────────┼────────────┼────────────┤
│ 08:00   │ 🐕 Morning walk       │ Biscuit │ 30 min     │ 🔴 high     │
│ 08:30   │ 🍽️ Feeding           │ Biscuit │ 10 min     │ 🔴 high     │
│ 08:55   │ 🧼 Litter box         │ Mochi   │ 5 min      │ 🟡 medium   │
│ 09:00   │ 🎾 Sunrise stretch    │ Biscuit │ 15 min     │ 🟢 low      │
╰─────────┴──────────────────────┴─────────┴────────────┴────────────╯

Conflict check (Scheduler.find_conflicts):
  ⚠  Conflict at 08:30: 'Feeding', 'Litter box' are all scheduled at the same time.

Next free 20-min slot (Scheduler.next_available_slot):
  Earliest gap that fits a 20-minute task: 08:40

Recurring tasks (Scheduler.complete_task -> Task.next_occurrence):
  Completing 'Morning walk' (frequency=daily, due 2025-01-06)...
  -> next occurrence auto-created, due 2025-01-07 (completed=False)
```

*(The full CLI output — including the complete plan and the sorted/filtered views — is in
the [Sample Output](#-sample-output) section above. The table above is trimmed for brevity.)*

**Screenshot or video** *(optional)*: <!-- Insert a screenshot or link to a demo video here -->

## 🎥 Portfolio & presentation

- **GitHub repository:** <!-- paste your public repo URL here, e.g. https://github.com/bhavypateldev/applied-ai-system-project -->
- **Reproducible execution evidence:** [`EXECUTION_EVIDENCE.md`](EXECUTION_EVIDENCE.md)
  and the [📋 evidence section](#-reproducible-execution-evidence) above (real logs, no video required).
- **Loom walkthrough (optional):** <!-- paste your Loom link here if you record one -->

### What this project says about me as an AI engineer

I treat an LLM as one component in a system, not the whole system. Faced with a feature
that could have been an expensive black box, I engineered it to be **cheap, safe, and
verifiable**: local retrieval and a guardrail so most interactions cost zero tokens, a
confidence score and grounding check so answers are auditable, and an injectable client
so the whole AI feature is tested deterministically with no API key. I also caught and
fixed the AI's own mistakes — a retrieval bug and a wrong test — by insisting on running
and measuring rather than trusting output at face value. That combination — cost
awareness, reliability, honest evaluation, and ownership of the design — is what I bring
to building AI systems.

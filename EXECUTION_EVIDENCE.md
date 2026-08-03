# Reproducible Execution Evidence

Real, copy-pasted output from running each command from the repo root. Everything
here runs **offline with zero API tokens and no API key** (the Care Advisor's live
generation step is the only thing that needs a key; retrieval, the guardrail, the
agent, the evaluation harness, and all tests do not). Reproduce with the commands
shown before each block.

Covers, per the rubric:
- ✅ **End-to-end system run** — `python main.py`
- ✅ **AI feature behavior (RAG + agent)** — retrieval routing, multi-source RAG, agentic tool-calls
- ✅ **Reliability / guardrail / evaluation** — `python evaluate.py`, guardrail refusals, `pytest`
- ✅ **Clear outputs for each case**

---

## 1. Automated tests — `python -m pytest -q`

```
..............................................                           [100%]
46 passed in 0.29s
```

46 tests: 27 scheduler + 11 Care Advisor + 8 stretch features. AI tests use a fake
client, so the suite is deterministic and free.

---

## 2. End-to-end system run — `python main.py`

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

Why this plan:
Scheduled 7 task(s) using 95 of 120 available minutes.
Tasks are ordered by priority (high -> low) and laid out back-to-back starting at 08:00.

Conflict check (Scheduler.find_conflicts):
  ⚠  Conflict at 08:30: 'Feeding', 'Litter box' are all scheduled at the same time.

Next free 20-min slot (Scheduler.next_available_slot):
  Earliest gap that fits a 20-minute task: 08:40

Recurring tasks (Scheduler.complete_task -> Task.next_occurrence):
  Completing 'Morning walk' (frequency=daily, due 2025-01-06)...
  -> next occurrence auto-created, due 2025-01-07 (completed=False)

====================================================
🐾 Care Advisor (RAG extension)
====================================================

Question: How often should I walk my dog?
Retrieved from the local knowledge base (0 API tokens):
  🟡 Dog walking and exercise  (relevance 0.46)
  🟡 Caring for senior pets  (relevance 0.15)
  🟡 Feeding dogs  (relevance 0.15)

Guardrail check — asked an off-topic question:
  refused=True (no API call, 0 tokens)
```

---

## 3. AI feature — RAG multi-source before/after

The retriever indexes the core knowledge base plus a user-supplied
`custom_knowledge/` folder. Adding one breed-specific document changes which source
the advisor grounds on. Question: *"How should I groom my German Shepherd and manage
shedding?"*

```
BEFORE (core KB only):
  0.181  [knowledge] Grooming and coat care        <- generic
  0.053  [knowledge] Cat care basics
  0.050  [knowledge] Caring for puppies and kittens

AFTER (core KB + custom docs):
  0.300  [custom docs] German Shepherd care notes (custom)   <- breed-specific, now top
  0.125  [core KB] Grooming and coat care
  0.035  [core KB] Cat care basics
```

---

## 4. AI feature — agentic plan review — `python agent_demo.py`

A multi-step decision chain that calls real tools (the Scheduler + the RAG retriever),
observes each result, and decides on grounded recommendations.

```
Agentic plan review for Jordan
====================================================

Decision chain (tool-calls):
  1. Plan the review: (a) look for schedule conflicts, (b) check each pet has daily activity, (c) find free time for anything missing.
  2. Check whether any tasks collide at the same time. -> find_conflicts()
       observation: 1 conflict(s): ["Conflict at 08:30: 'Feeding', 'Litter box' are all scheduled at the same time."]
       decision: found 1 conflict(s) -> recommend fixes
  3. Does Biscuit have a walk/enrichment/play task today? -> pet_has_activity(pet_name='Biscuit')
       observation: has an activity task
       decision: Biscuit: activity covered -> ok
  4. Does Mochi have a walk/enrichment/play task today? -> pet_has_activity(pet_name='Mochi')
       observation: no activity task
       decision: Mochi: missing activity -> investigate
  5. Retrieve activity guidance for a cat. -> retrieve_guidance(query='cat exercise enrichment activity play')
       observation: [core KB] Enrichment and mental stimulation (0.33)
       decision: ground the recommendation in this source
  6. Find a free 20-minute slot to add activity for Mochi. -> next_available_slot(duration=20)
       observation: earliest 20-min slot: 08:40
       decision: propose this start time
  7. Synthesize the observations into a recommendation list.
       decision: return recommendations + trace

Recommendations:
  - Resolve a schedule conflict: Conflict at 08:30: 'Feeding', 'Litter box' are all scheduled at the same time.
  - Add daily activity for Mochi (cat) at 08:40. Guidance: Pets need mental exercise as well as physical exercise.
```

---

## 5. Reliability / guardrail / evaluation — `python evaluate.py`

Runs the advisor over 8 predefined inputs and scores answer-vs-refusal routing,
correct source retrieval (including the custom breed doc), and confidence floors.

```
PawPal+ Care Advisor — evaluation harness  [OFFLINE (grounded stub, 0 tokens)]

  PASS  How often should I walk my dog?                             conf 1.00 [High] src: Dog walking and exercise
  PASS  What should I feed my puppy?                                conf 1.00 [High] src: Feeding dogs
  PASS  How do I clean my cat litter box?                           conf 1.00 [High] src: Cat care basics
  PASS  How should I groom my German Shepherd and manage shedding?  conf 1.00 [High] src: German Shepherd care notes (custom)
  PASS  When should I take my senior dog to the vet?                conf 0.96 [High] src: Caring for senior pets
  PASS  How do I fix my car engine?                                 refused, 0 tokens
  PASS  What is the best stock to buy?                              refused, 0 tokens
  PASS  (empty)                                                     refused, 0 tokens

8/8 cases passed.  Average confidence on answered questions: 0.99.
```

The three `refused, 0 tokens` rows are the guardrail declining off-topic and empty
input **without any model call**.

---

## 6. Specialization — `python specialization_demo.py`

```
System-prompt specialization (sent to the model):
  default   system prompt: 522 chars
  checklist system prompt: 943 chars (+421: format rule + one-shot example)
  checklist adds the exemplar: True

Output shape (measurable difference):
  style      lines  bullets  words
  default        1        0     42
  checklist      3        3     23
```

---

## How to reproduce everything

```bash
pip install -r requirements.txt
python -m pytest -q            # 46 passed
python main.py                # end-to-end scheduler + advisor demo
python evaluate.py            # guardrail + confidence evaluation (8/8)
python agent_demo.py          # agentic tool-calling workflow
python specialization_demo.py # baseline vs. checklist style
# Optional: set ANTHROPIC_API_KEY and add --live to evaluate.py / specialization_demo.py
# for real Claude Haiku 4.5 answers.
```

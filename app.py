"""PawPal+ Streamlit UI.

This is the presentation layer. All the real logic lives in pawpal_system.py;
this file just imports those classes, keeps a single Owner in session state, and
wires the buttons/forms to the methods built in Phase 2.
"""

import os
from datetime import date

import streamlit as st

from advisor import CareAdvisor
from pawpal_system import Owner, Pet, Scheduler, Task
from retrieval import Retriever

st.set_page_config(page_title="PawPal+", page_icon="🐾", layout="centered")


def ensure_api_key() -> bool:
    """Make ANTHROPIC_API_KEY available to the SDK from env or st.secrets.

    Returns True if a key is configured. Reading st.secrets is wrapped in a
    try/except because it raises when no secrets file exists.
    """
    if os.environ.get("ANTHROPIC_API_KEY"):
        return True
    try:
        key = st.secrets.get("ANTHROPIC_API_KEY")
    except Exception:  # no secrets.toml present
        key = None
    if key:
        os.environ["ANTHROPIC_API_KEY"] = key
        return True
    return False

st.title("🐾 PawPal+")

DATA_FILE = "data.json"

# --- Application memory -------------------------------------------------------
# Streamlit re-runs this whole script on every interaction, so we stash the
# Owner in st.session_state. It is created once and reused on later reruns,
# which keeps pets and tasks from being wiped out each time the page refreshes.
# On first load we also restore from data.json if a previous run saved one.
if "owner" not in st.session_state:
    if os.path.exists(DATA_FILE):
        st.session_state.owner = Owner.load_from_json(DATA_FILE)
    else:
        st.session_state.owner = Owner(name="Jordan", available_minutes=90)
owner: Owner = st.session_state.owner

with st.expander("Scenario", expanded=False):
    st.markdown(
        """
**PawPal+** is a pet care planning assistant. Add an owner and pets, give each pet
some care tasks (with a duration and priority), then generate a daily plan that
fits your available time and explains its choices.
"""
    )

# --- Owner --------------------------------------------------------------------
st.subheader("Owner")
owner.name = st.text_input("Owner name", value=owner.name)
owner.available_minutes = int(
    st.number_input(
        "Daily time available (minutes)",
        min_value=5,
        max_value=600,
        value=owner.available_minutes,
        step=5,
        help="The total time budget the scheduler must fit tasks into.",
    )
)

# One scheduler drives every "smart" view below (conflicts, sorting, the plan).
scheduler = Scheduler(available_minutes=owner.available_minutes, day_start="08:00")


def pet_of(task: Task) -> str:
    """Return the name of the pet that owns this task (identity match)."""
    for pet in owner.pets:
        if any(task is t for t in pet.tasks):
            return pet.name
    return "?"


# --- Add a pet ----------------------------------------------------------------
st.subheader("Pets")
with st.form("add_pet_form", clear_on_submit=True):
    col1, col2, col3 = st.columns(3)
    with col1:
        pet_name = st.text_input("Pet name")
    with col2:
        species = st.selectbox("Species", ["dog", "cat", "other"])
    with col3:
        breed = st.text_input("Breed")
    if st.form_submit_button("Add pet"):
        if pet_name.strip():
            owner.add_pet(Pet(name=pet_name.strip(), species=species, breed=breed.strip()))
            st.success(f"Added {pet_name.strip()}.")
        else:
            st.warning("Please enter a pet name.")

if not owner.pets:
    st.info("No pets yet. Add one above to start planning.")

# --- Add a task ---------------------------------------------------------------
if owner.pets:
    st.subheader("Tasks")
    # Select the target pet by index so pets with the same name don't collide.
    target_index = st.selectbox(
        "Add task to",
        options=list(range(len(owner.pets))),
        format_func=lambda i: owner.pets[i].name,
    )

    with st.form("add_task_form", clear_on_submit=True):
        row1 = st.columns(3)
        with row1[0]:
            title = st.text_input("Task title", value="Morning walk")
        with row1[1]:
            duration = st.number_input("Duration (minutes)", min_value=1, max_value=240, value=20)
        with row1[2]:
            priority = st.selectbox("Priority", ["low", "medium", "high"], index=2)
        row2 = st.columns(3)
        with row2[0]:
            category = st.text_input("Category", value="general")
        with row2[1]:
            preferred_time = st.text_input("Preferred time (HH:MM)", value="")
        with row2[2]:
            frequency = st.selectbox("Repeats", ["none", "daily", "weekly"])
        if st.form_submit_button("Add task"):
            pet = owner.pets[target_index]
            pet.add_task(
                Task(
                    title=title.strip() or "Untitled task",
                    duration_minutes=int(duration),
                    priority=priority,
                    category=category.strip() or "general",
                    preferred_time=preferred_time.strip() or None,
                    frequency=frequency,
                    due_date=date.today() if frequency != "none" else None,
                )
            )
            st.success(f"Added '{title.strip() or 'Untitled task'}' to {pet.name}.")

    # --- Show current pets and tasks (with a done toggle) ---------------------
    st.markdown("### Current pets & tasks")
    for pet_i, pet in enumerate(owner.pets):
        label = f"**{pet.name}** — {pet.species}"
        if pet.breed:
            label += f" ({pet.breed})"
        st.markdown(label)
        if not pet.tasks:
            st.caption("No tasks yet.")
        for task_i, task in enumerate(pet.tasks):
            check_col, text_col = st.columns([0.12, 0.88])
            with check_col:
                done = st.checkbox(
                    "done",
                    value=task.completed,
                    key=f"done_{pet_i}_{task_i}",
                    label_visibility="collapsed",
                )
            with text_col:
                when = f" @ {task.preferred_time}" if task.preferred_time else ""
                repeats = f" · repeats {task.frequency}" if task.is_recurring() else ""
                st.write(
                    f"{task.title} — {task.duration_minutes} min "
                    f"[{task.priority}]{when}{repeats}"
                )
            # Reflect the checkbox back onto the Task object.
            if done:
                task.mark_complete()
            else:
                task.mark_incomplete()

    # --- Conflict warnings (Scheduler.find_conflicts) -------------------------
    conflicts = scheduler.find_conflicts(owner.all_tasks())
    if conflicts:
        st.markdown("#### ⚠️ Schedule conflicts")
        for warning in conflicts:
            st.warning(warning)

    # --- Tasks at a glance: filter + sort (uses the Scheduler's smarts) -------
    st.markdown("### Tasks at a glance")
    glance_col1, glance_col2 = st.columns(2)
    with glance_col1:
        pet_filter = st.selectbox("Filter by pet", ["All pets"] + [p.name for p in owner.pets])
    with glance_col2:
        status_filter = st.radio("Show", ["All", "Pending", "Completed"], horizontal=True)

    overview = owner.all_tasks() if pet_filter == "All pets" else owner.tasks_for_pet(pet_filter)
    if status_filter == "Pending":
        overview = scheduler.filter_by_status(overview, completed=False)
    elif status_filter == "Completed":
        overview = scheduler.filter_by_status(overview, completed=True)
    overview = scheduler.sort_by_time(overview)  # chronological order

    if overview:
        st.table(
            [
                {
                    "Time": task.preferred_time or "any",
                    "Task": task.title,
                    "Pet": pet_of(task),
                    "Priority": task.priority,
                    "Repeats": task.frequency if task.is_recurring() else "—",
                    "Done": "✅" if task.completed else "",
                }
                for task in overview
            ]
        )
    else:
        st.caption("No tasks match this filter.")

# --- Build schedule -----------------------------------------------------------
st.divider()
st.subheader("Build schedule")
st.caption("Generates a daily plan from all pending tasks, ordered by priority.")

if st.button("Generate schedule"):
    for warning in scheduler.find_conflicts(owner.all_tasks()):
        st.warning(warning)

    plan = scheduler.build_plan(owner.all_tasks())
    if not plan:
        st.info(
            "Nothing to schedule. Add some tasks — or they may all be completed "
            "or too long to fit the available time."
        )
    else:
        total = sum(item.task.duration_minutes for item in plan)
        st.success(
            f"Planned {len(plan)} task(s) using {total} of "
            f"{owner.available_minutes} available minutes."
        )
        st.table(
            [
                {
                    "Start": item.start_time,
                    "Task": item.task.title,
                    "Pet": pet_of(item.task),
                    "Duration (min)": item.task.duration_minutes,
                    "Priority": item.task.priority,
                }
                for item in plan
            ]
        )
        with st.expander("Why this plan?", expanded=True):
            st.text(scheduler.explain(plan))

# --- Care Advisor (RAG extension) ---------------------------------------------
st.divider()
st.subheader("🐾 Care Advisor")
st.caption(
    "Ask an everyday pet-care question. Answers are grounded in a small local "
    "knowledge base (retrieval costs no tokens); off-topic questions are declined "
    "before any API call. Not a substitute for a veterinarian."
)

# Build the retriever and advisor once, then keep them in session state so the
# advisor's response cache survives Streamlit's per-interaction reruns.
if "advisor" not in st.session_state:
    # RAG enhancement: retrieve from the curated core KB *and* custom_knowledge/.
    st.session_state.advisor = CareAdvisor(Retriever.from_default_sources())
advisor: CareAdvisor = st.session_state.advisor

if not ensure_api_key():
    st.info(
        "No `ANTHROPIC_API_KEY` found. Retrieval and the off-topic guardrail still "
        "work, but answering a valid question needs a key (set the `ANTHROPIC_API_KEY` "
        "environment variable or add it to `.streamlit/secrets.toml`)."
    )

question = st.text_input(
    "Your question",
    placeholder="e.g. How often should I walk my dog?",
    key="advisor_question",
)
adv_col1, adv_col2 = st.columns(2)
with adv_col1:
    review_plan = st.checkbox(
        "Also consider my current schedule when answering",
        help="Feeds today's generated plan to the advisor so it can comment on it.",
    )
with adv_col2:
    style = st.radio(
        "Answer style",
        ["default", "checklist"],
        horizontal=True,
        help="Specialization (stretch feature): standard prose vs. a short action checklist.",
    )

if st.button("Ask the advisor"):
    if not question.strip():
        st.warning("Type a question first.")
    else:
        plan_context = None
        if review_plan:
            plan_context = scheduler.explain(scheduler.build_plan(owner.all_tasks()))
        try:
            result = advisor.ask(question, plan_context=plan_context, style=style)
        except Exception as error:  # e.g. missing key / network / SDK not installed
            result = None
            st.error(
                "Couldn't get an answer from the Claude API. Check that "
                "`ANTHROPIC_API_KEY` is set and the `anthropic` package is installed.\n\n"
                f"Details: {error}"
            )

        if result is not None:
            if result.refused:
                st.warning(result.answer)
            else:
                st.markdown(f"**Advisor:** {result.answer}")
                badge = {"High": "🟢", "Medium": "🟡", "Low": "🔴"}[result.confidence_label]
                cost = (
                    "⚡ cached (0 tokens)"
                    if result.cached
                    else f"{result.input_tokens}+{result.output_tokens} tokens"
                )
                st.caption(
                    f"{badge} Confidence: {result.confidence_label} "
                    f"({result.confidence:.2f}) · Sources: "
                    f"{', '.join(result.sources)} · {cost}"
                )

# --- Data persistence ---------------------------------------------------------
st.divider()
st.subheader("Data")
st.caption(f"Save your pets and tasks so they're remembered next time (`{DATA_FILE}`).")

save_col, load_col = st.columns(2)
with save_col:
    if st.button("💾 Save"):
        owner.save_to_json(DATA_FILE)
        st.success(f"Saved to {DATA_FILE}.")
with load_col:
    if st.button("🔄 Reload"):
        if os.path.exists(DATA_FILE):
            st.session_state.owner = Owner.load_from_json(DATA_FILE)
            st.success(f"Reloaded from {DATA_FILE}.")
            st.rerun()
        else:
            st.info(f"No {DATA_FILE} yet — click Save first.")

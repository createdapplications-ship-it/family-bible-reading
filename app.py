"""Family Bible app. Run with: streamlit run app.py"""
import hmac
import os
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import streamlit as st

import bible
from store import LEVELS, MIN_PASSWORD, Problem, Store, clean_tag

TIMEZONE = "Asia/Manila"
DEFAULT_START = "2027-01-01"  # First day of the yearly reading plan
APP_NAME = "Family Bible"

st.set_page_config(page_title=APP_NAME, page_icon=":material/menu_book:", layout="centered")


# Helpers
def secret(name):
    try:
        value = st.secrets.get(name, "")
    except FileNotFoundError:
        value = ""
    return str(value or os.environ.get(name.upper(), ""))


@st.cache_resource
def get_store():
    return Store(secret("database_url") or None)


db = get_store()


def today():
    return datetime.now(ZoneInfo(TIMEZONE)).date()


def day_text(value):
    value = date.fromisoformat(value) if isinstance(value, str) else value
    return f"{value:%a}, {value:%b} {value.day}, {value.year}"


def esc(text):
    """Shows typed text exactly as typed."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|$:~<>&])", r"\\\1", text).replace("\n", "  \n")


def finish(message):
    """Keeps a message for the next screen, then reloads."""
    st.session_state["flash"] = message
    st.rerun()


def attempt(action, message):
    """Runs a save. Shows the reason if it is not allowed."""
    try:
        action()
    except Problem as problem:
        st.error(str(problem))
    else:
        finish(message)


def sign_out():
    st.session_state.clear()


# Sign in
def setup_screen():
    st.title(APP_NAME)
    st.subheader("Create the admin account")
    if db.online and not secret("setup_code"):
        st.error("Add setup_code to the app secrets first. The steps are in the README file.")
        return
    with st.form("setup"):
        code = st.text_input("Setup code", type="password") if db.online else ""
        name = st.text_input("Name")
        username = st.text_input("Username")
        password = st.text_input("Password", type="password", help=f"At least {MIN_PASSWORD} characters")
        again = st.text_input("Type the password again", type="password")
        if st.form_submit_button("Create account", type="primary"):
            if db.online and not hmac.compare_digest(code.encode(), secret("setup_code").encode()):
                st.error("The setup code is not correct.")
            elif password != again:
                st.error("The two passwords do not match.")
            else:
                attempt(lambda: db.first_admin(name, username, password, max(DEFAULT_START, today().isoformat())), "Admin account created. Please sign in.")


def sign_in_screen():
    st.title(APP_NAME)
    with st.form("sign_in"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Sign in", type="primary", width="stretch"):
            try:
                user = db.sign_in(username, password)
            except Problem as problem:
                st.error(str(problem))
            else:
                st.session_state["user_id"] = user["id"]
                st.session_state["stamp"] = user["pw"]
                st.rerun()


def password_form(first_time):
    with st.form("password"):
        current = st.text_input("Temporary password" if first_time else "Current password", type="password")
        new = st.text_input("New password", type="password", help=f"At least {MIN_PASSWORD} characters")
        again = st.text_input("Type the new password again", type="password")
        if st.form_submit_button("Save password", type="primary"):
            def save():
                db.change_password(me["id"], current, new, again)
                st.session_state["stamp"] = db.user(me["id"])["pw"]
            attempt(save, "Password changed.")


# Shared reading plan parts
def go_to(key, value):
    st.session_state[key] = value


def pick_day(kind, start, done):
    """Date picker with Previous, Next and First unfinished. Returns the plan day."""
    key = f"{kind}_date"
    last = bible.day_date(start, bible.DAYS)
    chosen = st.session_state.get(key) or today()
    st.session_state[key] = max(start, min(last, chosen))
    chosen = st.session_state[key]
    if today() < start:
        st.info(f"The plan starts on {day_text(start)}. You can already look ahead.")
    elif today() > last:
        st.info("The 365-day plan is complete. Set a new start date to begin again.")
    st.date_input("Reading for", value=None, key=key, min_value=start, max_value=last)
    row = st.container(horizontal=True)
    row.button("Previous", key=f"{kind}_prev", width="stretch", disabled=chosen <= start,
               on_click=go_to, args=(key, chosen - timedelta(days=1)))
    unfinished = next((d for d in range(1, bible.DAYS + 1) if d not in done), None)
    row.button("First unfinished", key=f"{kind}_first", width="stretch", disabled=unfinished is None,
               on_click=go_to, args=(key, bible.day_date(start, unfinished or 1)))
    row.button("Next", key=f"{kind}_next", width="stretch", disabled=chosen >= last,
               on_click=go_to, args=(key, chosen + timedelta(days=1)))
    return bible.day_number(start, st.session_state[key])


def reading_card(kind, day, done):
    """Today's chapters with jw.org links and the finished button."""
    with st.container(border=True):
        st.subheader(f"Day {day}: {bible.summary(day)}")
        for chapter in bible.chapters(day):
            st.link_button(f"Read {bible.chapter_name(chapter)} on jw.org", bible.link(chapter, me["lang"]),
                           icon=":material/menu_book:", width="stretch")
        if day in done:
            st.success("Finished")
            if st.button("Undo", key=f"{kind}_undo_{day}"):
                db.set_done(kind, me["id"], day, False)
                st.rerun()
        elif st.button("Mark as finished", key=f"{kind}_done_{day}", type="primary", width="stretch"):
            db.set_done(kind, me["id"], day, True)
            finish("Marked as finished.")
        tag_box("reading", day)


def progress(done, start):
    due = bible.days_due(start, today())
    missed = len([d for d in range(1, due + 1) if d not in done])
    st.progress(len(done) / bible.DAYS, text=f"{len(done)} of {bible.DAYS} days finished")
    if missed:
        st.caption(f"{missed} earlier day{'s' if missed > 1 else ''} not finished yet")


def start_form(kind, start, save):
    with st.form(f"{kind}_start"):
        value = st.date_input("Start date", value=start, key=f"{kind}_start_{start}")
        text = "Clear my finished days" if kind == "personal" else \
            "Clear everyone's finished days, plus the readers, questions and answers"
        clear = st.checkbox(text)
        if st.form_submit_button("Save start date"):
            st.session_state["next_values"] = {f"{kind}_date": None}
            attempt(lambda: save(value.isoformat(), clear), "Start date saved.")


def person_select(label, people, key, chosen=None):
    ids = [p["id"] for p in people]
    names = {p["id"]: p["name"] for p in people}
    return st.selectbox(label, ids, format_func=names.get, key=key, index=ids.index(chosen) if chosen in ids else 0)


def save_tags(kind, item_id, key):
    try:
        st.session_state[key] = db.set_tags(me["id"], kind, item_id, st.session_state[key])
    except Problem as problem:
        st.session_state[key] = [t["name"] for t in db.tagged(me["id"]) if (t["kind"], t["item_id"]) == (kind, item_id)]
        st.session_state["flash"] = str(problem)


def tag_box(kind, item_id):
    """Lets the signed-in person add their own tags to any item."""
    mine = ITEM_TAGS.get((kind, item_id), [])
    key = f"tags_{kind}_{item_id}"
    with st.popover("My tags", icon=":material/sell:"):
        st.multiselect("Choose a tag, or type a new one and press Enter", MY_TAGS, default=mine, accept_new_options=True,
                       key=key, on_change=save_tags, args=(kind, item_id, key), placeholder="Add a tag")
        st.caption("Only you can see your tags.")
    if mine:
        st.caption("Tags: " + ", ".join(esc(t) for t in mine))


# Pages
def home():
    st.title(f"Hello, {esc(me['name'])}")
    st.caption(day_text(today()))
    if me["level"] == "admin" and not db.online:
        st.warning("This is running on a test file, not the online database. Online, the data can be erased when the app restarts. See the README file.")
    for page, detail in (("study", "Your own yearly reading and private notes"),
                         ("reading", "The reading we do together")):
        with st.container(border=True):
            st.page_link(PAGES[page], width="stretch")
            st.caption(detail)
    with st.container(border=True):
        st.markdown("**Family Worship**")
        for page in ("worship", "topics", "tasks"):
            st.page_link(PAGES[page], width="stretch")
    with st.container(border=True):
        st.page_link(PAGES["tags"], width="stretch")
        st.caption("Everything you tagged, in one place")
    mine = []
    start = date.fromisoformat(db.family_start(DEFAULT_START))
    if start <= today() <= bible.day_date(start, bible.DAYS):
        for r in db.readers(bible.day_number(start, today())):
            if r["user_id"] == me["id"]:
                mine.append(f"Read today: {esc(r['portion'])}")
    for w in db.worship():
        if w["held_on"] >= today().isoformat():
            when = f"{day_text(w['held_on'])}: {esc(w['topic'])}"
            if w["leader_id"] == me["id"]:
                mine.append(f"{when}, leader")
            mine += [f"{when}, {esc(p['title'])}" for p in db.parts(w["id"]) if p["user_id"] == me["id"]]
    if mine:
        st.subheader("Your parts")
        for line in mine:
            st.markdown(f"- {line}")
    my_tasks = [t for t in db.tasks() if t["user_id"] == me["id"] and not t["done_on"]]
    if my_tasks:
        st.subheader("Your tasks")
        for t in my_tasks:
            st.markdown(f"- {esc(t['title'])}, {due_text(t)}")


def due_text(task):
    if task["done_on"]:
        return f"done on {day_text(task['done_on'])}"
    late = " (late)" if task["due"] < today().isoformat() else ""
    return f"due {day_text(task['due'])}{late}"


def study():
    st.title("Personal Study")
    names = ["Reading", "Notes"] + (["Kids' progress"] if grown_up else []) + ["Start date"]
    tabs = dict(zip(names, st.tabs(names)))
    start = date.fromisoformat(me["plan_start"])
    done = db.done_days("personal", me["id"])
    with tabs["Reading"]:
        progress(done, start)
        day = pick_day("personal", start, done)
        reading_card("personal", day, done)
    with tabs["Notes"]:
        st.caption("Only you can see your notes in this app.")
        with st.form("new_note", clear_on_submit=False):
            title = st.text_input("Title", key="note_title")
            body = st.text_area("Note", key="note_body")
            tags = st.multiselect("Tags", MY_TAGS, accept_new_options=True, key="note_tags", placeholder="Choose or type a tag")
            if st.form_submit_button("Save note", type="primary"):
                def save():
                    names = [clean_tag(t) for t in tags]
                    note_id = db.save_note(me["id"], title, body, today().isoformat())
                    db.set_tags(me["id"], "note", note_id, names)
                    st.session_state["next_values"] = {"note_title": "", "note_body": "", "note_tags": []}
                attempt(save, "Note saved.")
        for n in db.notes(me["id"]):
            with st.expander(f"{esc(n['title'])} ({day_text(n['created'])})"):
                with st.form(f"note_{n['id']}"):
                    new_title = st.text_input("Title", value=n["title"])
                    new_body = st.text_area("Note", value=n["body"])
                    if st.form_submit_button("Save changes"):
                        attempt(lambda: db.save_note(me["id"], new_title, new_body, "", n["id"]), "Note saved.")
                tag_box("note", n["id"])
                if st.button("Delete note", key=f"note_delete_{n['id']}"):
                    attempt(lambda: db.delete_note(me["id"], n["id"]), "Note deleted.")
    if grown_up:
        with tabs["Kids' progress"]:
            st.caption("Finished status only. Notes are not shown.")
            kids = [u for u in db.users(active_only=True) if u["level"] == "kid"]
            all_done = db.done_by_user("personal")
            rows = []
            for kid in kids:
                kid_start = date.fromisoformat(kid["plan_start"])
                kid_done = all_done.get(kid["id"], set())
                due = bible.days_due(kid_start, today())
                running = kid_start <= today() <= bible.day_date(kid_start, bible.DAYS)
                state = "Finished" if bible.day_number(kid_start, today()) in kid_done else "Not yet"
                rows.append({"Name": kid["name"], "Today": state if running else "No reading today",
                             "Days finished": len(kid_done),
                             "Earlier days not finished": len([d for d in range(1, due + 1) if d not in kid_done])})
            if rows:
                st.dataframe(rows, hide_index=True, width="stretch")
            else:
                st.info("No kids added yet.")
    with tabs["Start date"]:
        start_form("personal", start, lambda value, clear: db.set_personal_start(me["id"], value, clear))


def reading():
    st.title("Family Bible Reading")
    start = date.fromisoformat(db.family_start(DEFAULT_START))
    everyone_done = db.done_by_user("family")
    done = everyone_done.get(me["id"], set())
    people = db.users(active_only=True)
    progress(done, start)
    day = pick_day("family", start, done)
    reading_card("family", day, done)

    st.subheader("Who reads")
    readers = db.readers(day)
    if not readers:
        st.caption("No readers assigned yet.")
    for r in readers:
        text, button = st.columns([4, 1])
        line = f"{esc(r['portion'])}: {esc(r['name'])}"
        text.markdown(f"**{line}**" if r["user_id"] == me["id"] else line)
        if grown_up and button.button("Remove", key=f"reader_{r['id']}"):
            attempt(lambda: db.delete_reader(r["id"]), "Reader removed.")
    if grown_up:
        with st.expander("Assign readers"):
            chapters = [bible.chapter_name(c) for c in bible.chapters(day)]
            st.caption("Assign in turn gives one chapter to each person and replaces the readers for this day.")
            if st.button("Assign in turn", key=f"turn_{day}"):
                attempt(lambda: db.assign_in_turn(day, chapters, sorted(p["id"] for p in people)), "Readers assigned.")
            with st.form(f"reader_form_{day}", clear_on_submit=True):
                chapter = st.selectbox("Chapter", chapters)
                verses = st.text_input("Verses (optional)", placeholder="1-15")
                who = person_select("Reader", people, f"reader_who_{day}")
                if st.form_submit_button("Add reader"):
                    portion = f"{chapter}:{verses.strip()}" if verses.strip() else chapter
                    attempt(lambda: db.add_reader(day, portion, who), "Reader added.")

    st.subheader("Questions")
    st.caption("The whole family can see the answers.")
    answers = db.answers(day)
    questions = db.questions(day)
    if not questions:
        st.caption("No questions yet.")
    for item in questions:
        with st.container(border=True):
            st.markdown(f"**{esc(item['body'])}**")
            own = ""
            for a in answers:
                if a["question_id"] == item["id"]:
                    st.markdown(f"{esc(a['name'])}: {esc(a['body'])}")
                    if a["user_id"] == me["id"]:
                        own = a["body"]
            with st.form(f"answer_{item['id']}"):
                body = st.text_area("Your answer", value=own, height=80)
                if st.form_submit_button("Save answer"):
                    attempt(lambda: db.save_answer(item["id"], me["id"], body), "Answer saved.")
            tag_box("question", item["id"])
            if grown_up and st.button("Delete question and answers", key=f"question_{item['id']}"):
                attempt(lambda: db.delete_question(item["id"]), "Question deleted.")
    if grown_up:
        with st.form(f"question_form_{day}", clear_on_submit=True):
            body = st.text_input("Add a question")
            if st.form_submit_button("Add question"):
                attempt(lambda: db.add_question(day, body), "Question added.")

    st.subheader("Who has finished")
    st.dataframe([{"Name": p["name"], "Status": "Finished" if day in everyone_done.get(p["id"], set()) else "Not yet",
                   "Days finished": len(everyone_done.get(p["id"], set()))} for p in people],
                 hide_index=True, width="stretch")
    if grown_up:
        with st.expander("Family start date"):
            start_form("family", start, db.set_family_start)


def worship_form(key, people, held_on, item=None):
    """Form for a new or existing Family Worship."""
    with st.form(key):
        when = st.date_input("Date", value=held_on, key=f"{key}_date_{held_on}")
        topic = st.text_input("Topic", value=item["topic"] if item else "", key=f"{key}_topic_{held_on}")
        leader = person_select("Leader", people, f"{key}_leader_{held_on}", item["leader_id"] if item else me["id"])
        notes = st.text_area("Notes", value=item["notes"] if item else "", key=f"{key}_notes_{held_on}")
        if st.form_submit_button("Save", type="primary"):
            attempt(lambda: db.save_worship(when.isoformat(), topic, leader, notes, item["id"] if item else None),
                    "Family Worship saved.")


def worship_card(w, people, tasks):
    with st.container(border=True):
        st.subheader(esc(w["topic"]))
        st.markdown(f"{day_text(w['held_on'])}. Leader: {esc(w['leader'] or 'Not set')}")
        if w["notes"]:
            st.markdown(esc(w["notes"]))
        for p in db.parts(w["id"]):
            text, button = st.columns([4, 1])
            line = f"{esc(p['title'])}: {esc(p['name'])}"
            text.markdown(f"**{line}**" if p["user_id"] == me["id"] else line)
            if grown_up and button.button("Remove", key=f"part_{p['id']}"):
                attempt(lambda: db.delete_part(p["id"]), "Part removed.")
        for m in db.materials(w["id"]):
            text, button = st.columns([4, 1])
            text.link_button(esc(m["title"]), m["url"], icon=":material/open_in_new:", width="stretch")
            if grown_up and button.button("Remove", key=f"material_{m['id']}"):
                attempt(lambda: db.delete_material(m["id"]), "Material removed.")
            tag_box("material", m["id"])
        for t in tasks:
            if t["worship_id"] == w["id"]:
                line = f"Task: {esc(t['title'])}, {esc(t['name'])}, {due_text(t)}"
                st.markdown(f"**{line}**" if t["user_id"] == me["id"] else line)
        st.divider()
        tag_box("worship", w["id"])
        if not grown_up:
            return
        with st.expander("Edit"):
            with st.form(f"part_form_{w['id']}", clear_on_submit=True):
                title = st.text_input("Part", placeholder="Opening prayer, song, Bible story")
                who = person_select("Assigned to", people, f"part_who_{w['id']}")
                if st.form_submit_button("Add part"):
                    attempt(lambda: db.add_part(w["id"], title, who), "Part added.")
            with st.form(f"material_form_{w['id']}", clear_on_submit=True):
                name = st.text_input("Material name")
                url = st.text_input("Link", placeholder="https://www.jw.org/")
                if st.form_submit_button("Add material"):
                    attempt(lambda: db.add_material(w["id"], name, url), "Material added.")
            worship_form(f"worship_{w['id']}", people, date.fromisoformat(w["held_on"]), w)
            sure = st.checkbox("Yes, delete this Family Worship", key=f"worship_sure_{w['id']}")
            if st.button("Delete", key=f"worship_delete_{w['id']}", disabled=not sure):
                attempt(lambda: db.delete_worship(w["id"]), "Family Worship deleted.")


def worship():
    st.title("Family Worship Schedule")
    tasks = db.tasks()
    people = db.users(active_only=True)
    sessions = db.worship()
    now = today().isoformat()
    upcoming = [w for w in sessions if w["held_on"] >= now]
    past = [w for w in reversed(sessions) if w["held_on"] < now]
    tabs = st.tabs(["Coming up", "Past"])
    with tabs[0]:
        if not upcoming:
            st.info("Nothing scheduled yet.")
        for w in upcoming:
            worship_card(w, people, tasks)
        if grown_up:
            with st.expander("Schedule Family Worship", expanded=not upcoming):
                newest = date.fromisoformat(sessions[-1]["held_on"]) + timedelta(days=7) if sessions else today()
                worship_form(f"worship_new_{len(sessions)}", people, max(newest, today()))
    with tabs[1]:
        if not past:
            st.caption("No past sessions yet.")
        for w in past:
            worship_card(w, people, tasks)


def topics_page():
    st.title("Suggested Topics")
    st.caption("Anyone in the family can suggest a topic for Family Worship.")
    with st.form("new_topic"):
        title = st.text_input("Topic", key="topic_title")
        reason = st.text_area("Why this topic? (optional)", key="topic_reason")
        url = st.text_input("Link (optional)", key="topic_url", placeholder="https://www.jw.org/")
        if st.form_submit_button("Suggest topic", type="primary"):
            def save():
                db.add_topic(me["id"], title, reason, url, today().isoformat())
                st.session_state["next_values"] = {"topic_title": "", "topic_reason": "", "topic_url": ""}
            attempt(save, "Topic suggested.")
    people = db.users(active_only=True)
    topics = db.topics()
    waiting = [t for t in topics if not t["worship_id"]]
    used = [t for t in topics if t["worship_id"]]
    waiting_tab, used_tab = st.tabs(["Suggested", "Scheduled"])
    with waiting_tab:
        if not waiting:
            st.caption("No suggestions yet.")
        for t in waiting:
            with st.container(border=True):
                st.subheader(esc(t["title"]))
                st.caption(f"Suggested by {esc(t['name'])} on {day_text(t['created'])}")
                if t["reason"]:
                    st.markdown(esc(t["reason"]))
                if t["url"]:
                    st.link_button("Open link", t["url"], icon=":material/open_in_new:")
                tag_box("topic", t["id"])
                if grown_up:
                    with st.expander("Schedule this topic"):
                        with st.form(f"topic_{t['id']}"):
                            when = st.date_input("Date", value=today(), key=f"topic_date_{t['id']}")
                            leader = person_select("Leader", people, f"topic_leader_{t['id']}", me["id"])
                            if st.form_submit_button("Add to schedule"):
                                attempt(lambda: db.schedule_topic(t["id"], when.isoformat(), leader), "Topic scheduled.")
                if (grown_up or t["user_id"] == me["id"]) and st.button("Delete suggestion", key=f"topic_delete_{t['id']}"):
                    attempt(lambda: db.delete_topic(t["id"]), "Suggestion deleted.")
    with used_tab:
        if not used:
            st.caption("No suggested topic is scheduled yet.")
        for t in used:
            with st.container(border=True):
                st.markdown(f"**{esc(t['title'])}**")
                st.caption(f"Suggested by {esc(t['name'])}. Scheduled for {day_text(t['held_on'])}.")
                tag_box("topic", t["id"])


def task_form(key, people, sessions, item=None):
    by_id = {w["id"]: f"{day_text(w['held_on'])}: {w['topic']}" for w in sessions}
    options = [None] + list(by_id)
    with st.form(key):
        title = st.text_input("Task", value=item["title"] if item else "", key=f"{key}_title")
        details = st.text_area("Details (optional)", value=item["details"] if item else "", key=f"{key}_details")
        who = person_select("Assign to", people, f"{key}_who", item["user_id"] if item else None)
        due = st.date_input("Due date", value=date.fromisoformat(item["due"]) if item else today(), key=f"{key}_due")
        linked = st.selectbox("For which Family Worship? (optional)", options,
                              format_func=lambda i: by_id.get(i, "None"), key=f"{key}_worship",
                              index=options.index(item["worship_id"]) if item and item["worship_id"] in options else 0)
        if st.form_submit_button("Save changes" if item else "Assign task", type="primary"):
            def save():
                db.save_task(title, details, who, due.isoformat(), linked, item["id"] if item else None)
                if not item:
                    st.session_state["next_values"] = {f"{key}_title": "", f"{key}_details": ""}
            attempt(save, "Task saved.")


def tasks_page():
    st.title("Tasks")
    people = db.users(active_only=True)
    sessions = list(reversed(db.worship()))
    tasks = db.tasks()
    if grown_up:
        with st.expander("Assign a task", expanded=not tasks):
            task_form("task_new", people, sessions)
    open_tab, done_tab = st.tabs(["To do", "Done"])
    for tab, items, empty in ((open_tab, [t for t in tasks if not t["done_on"]], "No open tasks."),
                              (done_tab, [t for t in reversed(tasks) if t["done_on"]], "No finished tasks yet.")):
        with tab:
            if not items:
                st.caption(empty)
            for t in items:
                with st.container(border=True):
                    st.markdown(f"**{esc(t['title'])}**")
                    st.markdown(f"{esc(t['name'])}, {due_text(t)}")
                    if t["details"]:
                        st.markdown(esc(t["details"]))
                    if t["worship_id"]:
                        st.caption(f"For Family Worship on {day_text(t['held_on'])}: {esc(t['topic'])}")
                    if grown_up or t["user_id"] == me["id"]:
                        if t["done_on"]:
                            if st.button("Open again", key=f"task_undo_{t['id']}"):
                                attempt(lambda: db.set_task_done(t["id"], ""), "Task opened again.")
                        elif st.button("Mark as done", key=f"task_done_{t['id']}", type="primary"):
                            attempt(lambda: db.set_task_done(t["id"], today().isoformat()), "Task done.")
                    tag_box("task", t["id"])
                    if grown_up:
                        with st.expander("Edit"):
                            keep = people if any(p["id"] == t["user_id"] for p in people) else people + [{"id": t["user_id"], "name": t["name"]}]
                            task_form(f"task_{t['id']}", keep, sessions, t)
                            if st.button("Delete task", key=f"task_delete_{t['id']}"):
                                attempt(lambda: db.delete_task(t["id"]), "Task deleted.")


TAG_GROUPS = (  # kind, heading, page to open
    ("reading", "Bible reading", "reading"), ("note", "My notes", "study"), ("question", "Questions", "reading"),
    ("worship", "Family Worship", "worship"), ("material", "Materials", "worship"),
    ("topic", "Suggested topics", "topics"), ("task", "Tasks", "tasks"))


def tag_text(kind, item):
    """Title and detail for one tagged item."""
    if kind == "note":
        return item["title"], item["body"]
    if kind == "question":
        return item["body"], f"Day {item['day']}: {bible.summary(item['day'])}"
    if kind == "worship":
        return item["topic"], day_text(item["held_on"]) + (f"\n{item['notes']}" if item["notes"] else "")
    if kind == "material":
        return item["title"], f"From {item['topic']}"
    if kind == "topic":
        return item["title"], f"Suggested by {item['name']}" + (f"\n{item['reason']}" if item["reason"] else "")
    return item["title"], f"{item['name']}, {due_text(item)}"


def tags_page():
    st.title("My Tags")
    st.caption("Your tags are saved in your account. Other people do not see them in the app.")
    tags = db.tags(me["id"])
    if not tags:
        st.info("No tags yet. Tap My tags on a reading, note, question, topic, material or task to add one.")
        return
    items = db.tag_items(me["id"])
    found = {}
    for link in db.tagged(me["id"]):
        if link["kind"] == "reading" or link["item_id"] in items[link["kind"]]:  # Skips deleted items
            found.setdefault(link["tag_id"], {}).setdefault(link["kind"], []).append(link["item_id"])
    names = {t["id"]: t["name"] for t in tags}
    counts = {i: sum(len(v) for v in found.get(i, {}).values()) for i in names}
    chosen = st.pills("Choose a tag", list(names), format_func=lambda i: f"{esc(names[i])} ({counts[i]})", key="tag_choice")
    if chosen is None:
        return
    st.header(esc(names[chosen]))
    if not counts[chosen]:
        st.caption("Nothing has this tag now.")
    start = date.fromisoformat(db.family_start(DEFAULT_START))
    for kind, heading, page in TAG_GROUPS:
        ids = found.get(chosen, {}).get(kind, [])
        if ids:
            st.subheader(heading)
        for item_id in sorted(ids):
            item = {} if kind == "reading" else items[kind][item_id]
            with st.container(border=True):
                if kind == "reading":
                    title, detail, day = bible.summary(item_id), f"Day {item_id} of the yearly plan", item_id
                else:
                    title, detail = tag_text(kind, item)
                    day = item.get("day")
                st.markdown(f"**{esc(title)}**")
                st.markdown(esc(detail))
                if item.get("url"):
                    st.link_button("Open link", item["url"], icon=":material/open_in_new:")
                row = st.container(horizontal=True)
                if row.button("Go to page", key=f"go_{kind}_{item_id}"):
                    if day:
                        st.session_state["family_date"] = bible.day_date(start, day)
                    st.switch_page(PAGES[page])
                if row.button("Remove tag", key=f"untag_{kind}_{item_id}"):
                    attempt(lambda: db.untag(me["id"], chosen, kind, item_id), "Tag removed.")
    with st.expander("Rename or delete this tag"):
        with st.form(f"tag_{chosen}"):
            name = st.text_input("Tag name", value=names[chosen])
            if st.form_submit_button("Rename"):
                attempt(lambda: db.rename_tag(me["id"], chosen, name), "Tag renamed.")
        st.caption("Deleting a tag does not delete the items.")
        if st.button("Delete tag", key=f"tag_delete_{chosen}"):
            def delete():
                db.delete_tag(me["id"], chosen)
                st.session_state["next_values"] = {"tag_choice": None}
            attempt(delete, "Tag deleted.")


def users_page():
    st.title("Users")
    groups = db.groups()
    group_ids = [g["id"] for g in groups]
    group_names = {g["id"]: g["name"] for g in groups}
    list_tab, add_tab, group_tab = st.tabs(["Users", "Add user", "Groups"])
    with list_tab:
        users = db.users()
        st.dataframe([{"Name": u["name"], "Username": u["username"], "Group": u["group_name"],
                       "Status": "Active" if u["active"] else "Off",
                       "Password": "Temporary" if u["must_change"] else "Changed"} for u in users],
                     hide_index=True, width="stretch")
        uid = person_select("Choose a user to edit", users, "edit_user")
        user = next(u for u in users if u["id"] == uid)
        with st.form(f"user_{uid}"):
            name = st.text_input("Name", value=user["name"], key=f"user_name_{uid}")
            username = st.text_input("Username", value=user["username"], key=f"user_username_{uid}")
            group = st.selectbox("Group", group_ids, format_func=group_names.get,
                                 index=group_ids.index(user["group_id"]), key=f"user_group_{uid}")
            active = st.checkbox("Active (can sign in)", value=bool(user["active"]), key=f"user_active_{uid}")
            if st.form_submit_button("Save changes", type="primary"):
                attempt(lambda: db.edit_user(uid, name, username, group, active), "User saved.")
        with st.form(f"reset_{uid}", clear_on_submit=True):
            temp = st.text_input("New temporary password", type="password", help="The user must change it at the next sign in.")
            if st.form_submit_button("Reset password"):
                attempt(lambda: db.reset_password(uid, temp), "Password reset.")
    with add_tab:
        with st.form("add_user"):
            name = st.text_input("Name", key="new_name")
            username = st.text_input("Username", key="new_username")
            kid_first = next((i for i, g in enumerate(groups) if g["level"] == "kid"), 0)
            group = st.selectbox("Group", group_ids, format_func=group_names.get, index=kid_first, key="new_group")
            temp = st.text_input("Temporary password", type="password", key="new_password",
                                 help=f"At least {MIN_PASSWORD} characters. The user changes it at the first sign in.")
            if st.form_submit_button("Add user", type="primary"):
                def add():
                    db.add_user(name, username, group, temp, max(DEFAULT_START, today().isoformat()))
                    st.session_state["next_values"] = {"new_name": "", "new_username": "", "new_password": ""}
                attempt(add, "User added.")
    with group_tab:
        st.dataframe([{"Group": g["name"], "Access": LEVELS[g["level"]], "Users": g["members"]} for g in groups],
                     hide_index=True, width="stretch")
        levels = list(LEVELS)
        for g in groups:
            with st.expander(f"Edit {esc(g['name'])}"):
                with st.form(f"group_{g['id']}"):
                    name = st.text_input("Group name", value=g["name"])
                    level = st.selectbox("Access", levels, format_func=LEVELS.get, index=levels.index(g["level"]))
                    if st.form_submit_button("Save group"):
                        attempt(lambda: db.save_group(name, level, g["id"]), "Group saved.")
                if g["members"] == 0 and st.button("Delete group", key=f"group_delete_{g['id']}"):
                    attempt(lambda: db.delete_group(g["id"]), "Group deleted.")
        with st.form("add_group", clear_on_submit=True):
            name = st.text_input("New group name")
            level = st.selectbox("Access", levels, format_func=LEVELS.get, index=levels.index("kid"))
            if st.form_submit_button("Add group"):
                attempt(lambda: db.save_group(name, level), "Group added.")


def account():
    st.title("My Account")
    st.markdown(f"{esc(me['name'])} ({esc(me['username'])}), {esc(me['group_name'])}")
    st.subheader("Bible language")
    codes = list(bible.LANGUAGES.values())
    names = {code: name for name, code in bible.LANGUAGES.items()}
    lang = st.selectbox("Open jw.org in", codes, format_func=names.get, index=codes.index(me["lang"]))
    if lang != me["lang"]:
        db.set_language(me["id"], lang)
        finish("Language saved.")
    st.subheader("Change password")
    password_form(False)
    st.button("Sign out", key="sign_out_page", on_click=sign_out)


# Start
if st.session_state.get("flash"):
    st.toast(st.session_state.pop("flash"))
for field, value in st.session_state.pop("next_values", {}).items():
    st.session_state[field] = value

me = db.user(st.session_state["user_id"]) if "user_id" in st.session_state else None
if me and (not me["active"] or me["pw"] != st.session_state.get("stamp")):
    sign_out()  # Turned off, or the password was reset
    me = None

if not me:
    if db.one("SELECT id FROM users LIMIT 1"):
        sign_in_screen()
    else:
        setup_screen()
    st.stop()

if me["must_change"]:
    st.title("Choose your own password")
    password_form(True)
    st.button("Sign out", on_click=sign_out)
    st.stop()

grown_up = me["level"] in ("admin", "adult")
MY_TAGS = [t["name"] for t in db.tags(me["id"])]
ITEM_TAGS = {}
for link in db.tagged(me["id"]):
    ITEM_TAGS.setdefault((link["kind"], link["item_id"]), []).append(link["name"])
PAGES = {
    "home": st.Page(home, title="Home", icon=":material/home:", default=True),
    "study": st.Page(study, title="Personal Study", icon=":material/auto_stories:", url_path="study"),
    "reading": st.Page(reading, title="Family Bible Reading", icon=":material/menu_book:", url_path="reading"),
    "worship": st.Page(worship, title="Schedule", icon=":material/family_restroom:", url_path="worship"),
    "topics": st.Page(topics_page, title="Suggested Topics", icon=":material/lightbulb:", url_path="topics"),
    "tasks": st.Page(tasks_page, title="Tasks", icon=":material/task_alt:", url_path="tasks"),
    "tags": st.Page(tags_page, title="My Tags", icon=":material/sell:", url_path="tags"),
    "account": st.Page(account, title="My Account", icon=":material/settings:", url_path="account"),
}
if me["level"] == "admin":
    PAGES["users"] = st.Page(users_page, title="Users", icon=":material/group:", url_path="users")
worship_menu = ("worship", "topics", "tasks")
last_menu = [k for k in ("tags", "account", "users") if k in PAGES]
page = st.navigation({
    "Bible Reading": [PAGES[k] for k in ("home", "study", "reading")],
    "Family Worship": [PAGES[k] for k in worship_menu],
    "More": [PAGES[k] for k in last_menu],
}, expanded=True)
st.sidebar.button("Sign out", on_click=sign_out, width="stretch")
page.run()

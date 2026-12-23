"""Database and rules. Uses Neon (Postgres) when a database URL is set, or a local file for testing."""
import hashlib
import hmac
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

LEVELS = {"admin": "Admin access", "adult": "Adult access", "kid": "Kid access"}
MIN_PASSWORD = 8
TAG_KINDS = ("reading", "note", "question", "worship", "material", "topic", "task")
MAX_FAILS = 5
LOCK_MINUTES = 10

SCHEMA = """
CREATE TABLE IF NOT EXISTS groups (id {ID}, name TEXT UNIQUE NOT NULL, level TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
  id {ID}, username TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  group_id INTEGER NOT NULL REFERENCES groups(id), pw TEXT NOT NULL,
  must_change INTEGER NOT NULL DEFAULT 1, active INTEGER NOT NULL DEFAULT 1,
  lang TEXT NOT NULL DEFAULT 'E', plan_start TEXT NOT NULL,
  fails INTEGER NOT NULL DEFAULT 0, locked_until TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS personal_done (user_id INTEGER NOT NULL REFERENCES users(id), day INTEGER NOT NULL, PRIMARY KEY (user_id, day));
CREATE TABLE IF NOT EXISTS family_done (user_id INTEGER NOT NULL REFERENCES users(id), day INTEGER NOT NULL, PRIMARY KEY (user_id, day));
CREATE TABLE IF NOT EXISTS notes (id {ID}, user_id INTEGER NOT NULL REFERENCES users(id), created TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS readers (id {ID}, day INTEGER NOT NULL, portion TEXT NOT NULL, user_id INTEGER NOT NULL REFERENCES users(id));
CREATE TABLE IF NOT EXISTS questions (id {ID}, day INTEGER NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS answers (question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE, user_id INTEGER NOT NULL REFERENCES users(id), body TEXT NOT NULL, PRIMARY KEY (question_id, user_id));
CREATE TABLE IF NOT EXISTS worship (id {ID}, held_on TEXT NOT NULL, topic TEXT NOT NULL, leader_id INTEGER REFERENCES users(id), notes TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS parts (id {ID}, worship_id INTEGER NOT NULL REFERENCES worship(id) ON DELETE CASCADE, title TEXT NOT NULL, user_id INTEGER NOT NULL REFERENCES users(id));
CREATE TABLE IF NOT EXISTS materials (id {ID}, worship_id INTEGER NOT NULL REFERENCES worship(id) ON DELETE CASCADE, title TEXT NOT NULL, url TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS topics (id {ID}, title TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', user_id INTEGER NOT NULL REFERENCES users(id), created TEXT NOT NULL, worship_id INTEGER REFERENCES worship(id) ON DELETE SET NULL);
CREATE TABLE IF NOT EXISTS tasks (id {ID}, title TEXT NOT NULL, details TEXT NOT NULL DEFAULT '', user_id INTEGER NOT NULL REFERENCES users(id), due TEXT NOT NULL, worship_id INTEGER REFERENCES worship(id) ON DELETE SET NULL, done_on TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS tags (id {ID}, user_id INTEGER NOT NULL REFERENCES users(id), name TEXT NOT NULL, UNIQUE (user_id, name));
CREATE TABLE IF NOT EXISTS tagged (tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE, kind TEXT NOT NULL, item_id INTEGER NOT NULL, PRIMARY KEY (tag_id, kind, item_id))
"""


class Problem(Exception):
    """A message that is safe to show to the user."""


def hash_pw(password):
    salt = os.urandom(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return salt.hex() + ":" + key.hex()


def check_pw(password, stored):
    salt, key = stored.split(":")
    test = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return hmac.compare_digest(test.hex(), key)


def check_new_pw(password):
    if len(password) < MIN_PASSWORD:
        raise Problem(f"Use a password with at least {MIN_PASSWORD} characters.")


def clean_link(url):
    url = (url or "").strip()
    if url and not re.match(r"https?://\S+$", url):
        raise Problem("The link must start with https:// and have no spaces.")
    return url


def clean_tag(name):
    """Tags are lower case, so 'Kindness' and '#kindness' are the same tag."""
    name = " ".join((name or "").lstrip("# ").lower().split())
    if not name:
        raise Problem("Please type a tag.")
    if len(name) > 30:
        raise Problem("Keep each tag to 30 characters or fewer.")
    return name


def need(text, label):
    text = (text or "").strip()
    if not text:
        raise Problem(f"Please fill in: {label}.")
    return text


class Store:
    def __init__(self, url=None, path="family.db"):
        self.online = bool(url)
        self.path = path
        if self.online:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool
            self.pool = ConnectionPool(
                url, min_size=0, max_size=4, open=True, timeout=30,
                check=ConnectionPool.check_connection,
                kwargs={"row_factory": dict_row, "prepare_threshold": None},
            )
        auto = "SERIAL PRIMARY KEY" if self.online else "INTEGER PRIMARY KEY AUTOINCREMENT"
        with self.tx() as run:
            for statement in SCHEMA.replace("{ID}", auto).split(";\n"):
                run(statement)
            for name, level in (("Admin", "admin"), ("Adults", "adult"), ("Kids", "kid")):
                if not run("SELECT id FROM groups WHERE level = ?", level):
                    run("INSERT INTO groups (name, level) VALUES (?, ?)", name, level)

    @contextmanager
    def tx(self):
        """One transaction. Everything is undone if an error happens."""
        if self.online:
            with self.pool.connection() as con:
                def run(sql, *params):
                    cur = con.execute(sql.replace("?", "%s"), params)
                    return cur.fetchall() if cur.description else []
                yield run
        else:
            con = sqlite3.connect(self.path, timeout=15)
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA foreign_keys = ON")
            try:
                def run(sql, *params):
                    return [dict(r) for r in con.execute(sql, params).fetchall()]
                yield run
                con.commit()
            except BaseException:
                con.rollback()
                raise
            finally:
                con.close()

    def q(self, sql, *params):
        with self.tx() as run:
            return run(sql, *params)

    def one(self, sql, *params):
        rows = self.q(sql, *params)
        return rows[0] if rows else None

    # Users and groups
    USER_SQL = "SELECT u.*, g.name AS group_name, g.level FROM users u JOIN groups g ON g.id = u.group_id "

    def users(self, active_only=False):
        where = "WHERE u.active = 1 " if active_only else ""
        return self.q(self.USER_SQL + where + "ORDER BY u.name, u.id")

    def user(self, user_id):
        return self.one(self.USER_SQL + "WHERE u.id = ?", user_id)

    def groups(self):
        return self.q("SELECT g.*, (SELECT COUNT(*) FROM users u WHERE u.group_id = g.id) AS members FROM groups g ORDER BY g.id")

    @staticmethod
    def _keep_admin(run):
        if not run("SELECT u.id FROM users u JOIN groups g ON g.id = u.group_id WHERE u.active = 1 AND g.level = 'admin'"):
            raise Problem("At least one active user must keep admin access.")

    @staticmethod
    def _username(run, username, skip=0):
        username = need(username, "username").lower()
        if not re.fullmatch(r"[a-z0-9._-]{3,30}", username):
            raise Problem("Username: 3 to 30 letters, numbers, dots, dashes or underscores. No spaces.")
        if run("SELECT id FROM users WHERE username = ? AND id <> ?", username, skip):
            raise Problem("That username is already used.")
        return username

    def add_user(self, name, username, group_id, password, plan_start, must_change=True):
        name = need(name, "name")
        check_new_pw(password)
        with self.tx() as run:
            username = self._username(run, username)
            run("INSERT INTO users (username, name, group_id, pw, must_change, plan_start) VALUES (?, ?, ?, ?, ?, ?)",
                username, name, group_id, hash_pw(password), int(must_change), plan_start)

    def first_admin(self, name, username, password, plan_start):
        if self.users():
            raise Problem("The admin account already exists. Please sign in.")
        group = self.one("SELECT id FROM groups WHERE level = 'admin' ORDER BY id")
        self.add_user(name, username, group["id"], password, plan_start, must_change=False)

    def edit_user(self, user_id, name, username, group_id, active):
        name = need(name, "name")
        with self.tx() as run:
            username = self._username(run, username, user_id)
            run("UPDATE users SET name = ?, username = ?, group_id = ?, active = ? WHERE id = ?",
                name, username, group_id, int(active), user_id)
            self._keep_admin(run)

    def reset_password(self, user_id, password):
        check_new_pw(password)
        self.q("UPDATE users SET pw = ?, must_change = 1, fails = 0, locked_until = '' WHERE id = ?", hash_pw(password), user_id)

    def change_password(self, user_id, current, new, again):
        user = self.user(user_id)
        if not check_pw(current, user["pw"]):
            raise Problem("The current password is not correct.")
        check_new_pw(new)
        if new != again:
            raise Problem("The two new passwords do not match.")
        if new == current:
            raise Problem("Choose a password that is different from the current one.")
        self.q("UPDATE users SET pw = ?, must_change = 0 WHERE id = ?", hash_pw(new), user_id)

    def save_group(self, name, level, group_id=None):
        name = need(name, "group name")
        if level not in LEVELS:
            raise Problem("Choose an access level.")
        with self.tx() as run:
            if run("SELECT id FROM groups WHERE LOWER(name) = LOWER(?) AND id <> ?", name, group_id or 0):
                raise Problem("That group name is already used.")
            if group_id:
                run("UPDATE groups SET name = ?, level = ? WHERE id = ?", name, level, group_id)
                self._keep_admin(run)
            else:
                run("INSERT INTO groups (name, level) VALUES (?, ?)", name, level)

    def delete_group(self, group_id):
        with self.tx() as run:
            if run("SELECT id FROM users WHERE group_id = ?", group_id):
                raise Problem("Move the users to another group first.")
            level = run("SELECT level FROM groups WHERE id = ?", group_id)[0]["level"]
            if len(run("SELECT id FROM groups WHERE level = ?", level)) == 1:
                raise Problem("Keep at least one group for each access level.")
            run("DELETE FROM groups WHERE id = ?", group_id)

    def sign_in(self, username, password):
        """Returns the user, or raises Problem. Locks for a few minutes after repeated wrong passwords."""
        now = datetime.now(timezone.utc)
        user = self.one(self.USER_SQL + "WHERE u.username = ?", (username or "").strip().lower())
        if user and user["locked_until"] > now.isoformat():
            raise Problem(f"Too many wrong tries. Wait {LOCK_MINUTES} minutes, or ask the admin to reset the password.")
        if not user or not user["active"] or not check_pw(password, user["pw"]):
            if user:
                fails = user["fails"] + 1
                lock = (now + timedelta(minutes=LOCK_MINUTES)).isoformat() if fails >= MAX_FAILS else ""
                self.q("UPDATE users SET fails = ?, locked_until = ? WHERE id = ?", 0 if lock else fails, lock, user["id"])
            raise Problem("Wrong username or password.")
        self.q("UPDATE users SET fails = 0, locked_until = '' WHERE id = ?", user["id"])
        return user

    # Reading plans. kind is "personal" or "family".
    @staticmethod
    def _table(kind):
        return {"personal": "personal_done", "family": "family_done"}[kind]

    def done_days(self, kind, user_id):
        return {r["day"] for r in self.q(f"SELECT day FROM {self._table(kind)} WHERE user_id = ?", user_id)}

    def done_by_user(self, kind):
        result = {}
        for r in self.q(f"SELECT user_id, day FROM {self._table(kind)}"):
            result.setdefault(r["user_id"], set()).add(r["day"])
        return result

    def set_done(self, kind, user_id, day, done):
        table = self._table(kind)
        if done:
            self.q(f"INSERT INTO {table} (user_id, day) VALUES (?, ?) ON CONFLICT DO NOTHING", user_id, day)
        else:
            self.q(f"DELETE FROM {table} WHERE user_id = ? AND day = ?", user_id, day)

    def set_personal_start(self, user_id, start, clear):
        with self.tx() as run:
            run("UPDATE users SET plan_start = ? WHERE id = ?", start, user_id)
            if clear:
                run("DELETE FROM personal_done WHERE user_id = ?", user_id)

    def family_start(self, default):
        row = self.one("SELECT value FROM settings WHERE name = 'family_start'")
        return row["value"] if row else default

    def set_family_start(self, start, clear):
        with self.tx() as run:
            run("INSERT INTO settings (name, value) VALUES ('family_start', ?) ON CONFLICT (name) DO UPDATE SET value = excluded.value", start)
            if clear:
                for table in ("family_done", "readers", "answers", "questions"):
                    run(f"DELETE FROM {table}")

    def set_language(self, user_id, lang):
        self.q("UPDATE users SET lang = ? WHERE id = ?", lang, user_id)

    # Private notes: every query is limited to the owner.
    def notes(self, user_id):
        return self.q("SELECT * FROM notes WHERE user_id = ? ORDER BY id DESC", user_id)

    def save_note(self, user_id, title, body, today, note_id=None):
        title, body = need(title, "title"), need(body, "note")
        if note_id:
            self.q("UPDATE notes SET title = ?, body = ? WHERE id = ? AND user_id = ?", title, body, note_id, user_id)
        else:
            row = self.one("INSERT INTO notes (user_id, created, title, body) VALUES (?, ?, ?, ?) RETURNING id", user_id, today, title, body)
            note_id = row["id"]
        return note_id

    def delete_note(self, user_id, note_id):
        self.q("DELETE FROM notes WHERE id = ? AND user_id = ?", note_id, user_id)

    # Family Bible Reading
    def readers(self, day):
        return self.q("SELECT r.*, u.name FROM readers r JOIN users u ON u.id = r.user_id WHERE r.day = ? ORDER BY r.id", day)

    def add_reader(self, day, portion, user_id):
        self.q("INSERT INTO readers (day, portion, user_id) VALUES (?, ?, ?)", day, need(portion, "portion"), user_id)

    def assign_in_turn(self, day, portions, user_ids):
        """Gives each chapter to the next person, and continues the rotation on the next day."""
        with self.tx() as run:
            run("DELETE FROM readers WHERE day = ?", day)
            shift = (day - 1) * 1189 // 365
            for i, portion in enumerate(portions):
                run("INSERT INTO readers (day, portion, user_id) VALUES (?, ?, ?)", day, portion, user_ids[(shift + i) % len(user_ids)])

    def delete_reader(self, reader_id):
        self.q("DELETE FROM readers WHERE id = ?", reader_id)

    def questions(self, day):
        return self.q("SELECT * FROM questions WHERE day = ? ORDER BY id", day)

    def add_question(self, day, body):
        self.q("INSERT INTO questions (day, body) VALUES (?, ?)", day, need(body, "question"))

    def delete_question(self, question_id):
        self.q("DELETE FROM questions WHERE id = ?", question_id)

    def answers(self, day):
        return self.q("SELECT a.*, u.name FROM answers a JOIN users u ON u.id = a.user_id "
                      "JOIN questions q ON q.id = a.question_id WHERE q.day = ? ORDER BY u.name", day)

    def save_answer(self, question_id, user_id, body):
        self.q("INSERT INTO answers (question_id, user_id, body) VALUES (?, ?, ?) "
               "ON CONFLICT (question_id, user_id) DO UPDATE SET body = excluded.body", question_id, user_id, need(body, "answer"))

    # Family Worship
    def worship(self):
        return self.q("SELECT w.*, u.name AS leader FROM worship w LEFT JOIN users u ON u.id = w.leader_id ORDER BY w.held_on, w.id")

    def save_worship(self, held_on, topic, leader_id, notes, worship_id=None):
        topic, notes = need(topic, "topic"), (notes or "").strip()
        if worship_id:
            self.q("UPDATE worship SET held_on = ?, topic = ?, leader_id = ?, notes = ? WHERE id = ?", held_on, topic, leader_id, notes, worship_id)
        else:
            self.q("INSERT INTO worship (held_on, topic, leader_id, notes) VALUES (?, ?, ?, ?)", held_on, topic, leader_id, notes)

    def delete_worship(self, worship_id):
        self.q("DELETE FROM worship WHERE id = ?", worship_id)

    def parts(self, worship_id):
        return self.q("SELECT p.*, u.name FROM parts p JOIN users u ON u.id = p.user_id WHERE p.worship_id = ? ORDER BY p.id", worship_id)

    def add_part(self, worship_id, title, user_id):
        self.q("INSERT INTO parts (worship_id, title, user_id) VALUES (?, ?, ?)", worship_id, need(title, "part"), user_id)

    def delete_part(self, part_id):
        self.q("DELETE FROM parts WHERE id = ?", part_id)

    def materials(self, worship_id):
        return self.q("SELECT * FROM materials WHERE worship_id = ? ORDER BY id", worship_id)

    def add_material(self, worship_id, title, url):
        url = clean_link(need(url, "link"))
        self.q("INSERT INTO materials (worship_id, title, url) VALUES (?, ?, ?)", worship_id, need(title, "material name"), url)

    def delete_material(self, material_id):
        self.q("DELETE FROM materials WHERE id = ?", material_id)

    # Suggested topics. A topic is open until it is linked to a Family Worship.
    def topics(self):
        return self.q("SELECT t.*, u.name, w.held_on FROM topics t JOIN users u ON u.id = t.user_id "
                      "LEFT JOIN worship w ON w.id = t.worship_id ORDER BY t.id DESC")

    def add_topic(self, user_id, title, reason, url, today):
        self.q("INSERT INTO topics (title, reason, url, user_id, created) VALUES (?, ?, ?, ?, ?)",
               need(title, "topic"), (reason or "").strip(), clean_link(url), user_id, today)

    def delete_topic(self, topic_id):
        self.q("DELETE FROM topics WHERE id = ?", topic_id)

    def schedule_topic(self, topic_id, held_on, leader_id):
        """Makes a Family Worship from a suggestion. The reason and link are copied over."""
        with self.tx() as run:
            rows = run("SELECT * FROM topics WHERE id = ? AND worship_id IS NULL", topic_id)
            if not rows:
                raise Problem("This topic was already scheduled or deleted.")
            topic = rows[0]
            new = run("INSERT INTO worship (held_on, topic, leader_id, notes) VALUES (?, ?, ?, ?) RETURNING id",
                      held_on, topic["title"], leader_id, topic["reason"])[0]["id"]
            if topic["url"]:
                run("INSERT INTO materials (worship_id, title, url) VALUES (?, ?, ?)", new, topic["title"], topic["url"])
            run("UPDATE topics SET worship_id = ? WHERE id = ?", new, topic_id)

    # Tasks
    def tasks(self):
        return self.q("SELECT t.*, u.name, w.topic, w.held_on FROM tasks t JOIN users u ON u.id = t.user_id "
                      "LEFT JOIN worship w ON w.id = t.worship_id ORDER BY t.due, t.id")

    def save_task(self, title, details, user_id, due, worship_id, task_id=None):
        values = (need(title, "task"), (details or "").strip(), user_id, due, worship_id)
        if task_id:
            self.q("UPDATE tasks SET title = ?, details = ?, user_id = ?, due = ?, worship_id = ? WHERE id = ?", *values, task_id)
        else:
            self.q("INSERT INTO tasks (title, details, user_id, due, worship_id) VALUES (?, ?, ?, ?, ?)", *values)

    def set_task_done(self, task_id, done_on):
        """Pass a date when it is done, or an empty text to open it again."""
        self.q("UPDATE tasks SET done_on = ? WHERE id = ?", done_on, task_id)

    def delete_task(self, task_id):
        self.q("DELETE FROM tasks WHERE id = ?", task_id)

    # Tags belong to one person. Every query is limited to the owner.
    def tags(self, user_id):
        return self.q("SELECT id, name FROM tags WHERE user_id = ? ORDER BY name", user_id)

    def tagged(self, user_id):
        return self.q("SELECT g.id AS tag_id, g.name, t.kind, t.item_id FROM tagged t JOIN tags g ON g.id = t.tag_id "
                      "WHERE g.user_id = ? ORDER BY g.name", user_id)

    def set_tags(self, user_id, kind, item_id, names):
        """Replaces this person's tags on one item. New tags are created. Returns the saved names."""
        if kind not in TAG_KINDS:
            raise Problem("This item cannot be tagged.")
        names = sorted({clean_tag(n) for n in names})
        with self.tx() as run:
            if kind == "note" and not run("SELECT id FROM notes WHERE id = ? AND user_id = ?", item_id, user_id):
                raise Problem("This note was not found.")
            run("DELETE FROM tagged WHERE kind = ? AND item_id = ? AND tag_id IN (SELECT id FROM tags WHERE user_id = ?)", kind, item_id, user_id)
            for name in names:
                run("INSERT INTO tags (user_id, name) VALUES (?, ?) ON CONFLICT DO NOTHING", user_id, name)
                tag = run("SELECT id FROM tags WHERE user_id = ? AND name = ?", user_id, name)[0]["id"]
                run("INSERT INTO tagged (tag_id, kind, item_id) VALUES (?, ?, ?) ON CONFLICT DO NOTHING", tag, kind, item_id)
        return names

    def untag(self, user_id, tag_id, kind, item_id):
        self.q("DELETE FROM tagged WHERE kind = ? AND item_id = ? AND tag_id IN (SELECT id FROM tags WHERE id = ? AND user_id = ?)",
               kind, item_id, tag_id, user_id)

    def rename_tag(self, user_id, tag_id, name):
        name = clean_tag(name)
        with self.tx() as run:
            if run("SELECT id FROM tags WHERE user_id = ? AND name = ? AND id <> ?", user_id, name, tag_id):
                raise Problem("You already have a tag with that name.")
            run("UPDATE tags SET name = ? WHERE id = ? AND user_id = ?", name, tag_id, user_id)

    def delete_tag(self, user_id, tag_id):
        self.q("DELETE FROM tags WHERE id = ? AND user_id = ?", tag_id, user_id)

    def tag_items(self, user_id):
        """Details for everything this person can tag, by kind and id."""
        return {
            "note": {r["id"]: r for r in self.notes(user_id)},
            "question": {r["id"]: r for r in self.q("SELECT * FROM questions")},
            "worship": {r["id"]: r for r in self.worship()},
            "material": {r["id"]: r for r in self.q("SELECT m.*, w.topic FROM materials m JOIN worship w ON w.id = m.worship_id")},
            "topic": {r["id"]: r for r in self.topics()},
            "task": {r["id"]: r for r in self.tasks()},
        }

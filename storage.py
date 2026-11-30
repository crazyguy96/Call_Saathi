"""SQLite persistence for the single-owner CallSaathi demo."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from deadlines import resolve_deadline
from post_call import CallAnalysis

OWNER_ID = 'owner_demo'
RETENTION_DAYS = 20

SCHEMA = """
CREATE TABLE IF NOT EXISTS owner (
    id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    business_name TEXT NOT NULL,
    facts TEXT NOT NULL,
    preferred_language TEXT NOT NULL,
    unknown_ai_fallback INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS contacts (
    id TEXT PRIMARY KEY,
    number TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    contact_group TEXT NOT NULL,
    call_handling TEXT NOT NULL DEFAULT 'rules',
    keep_history INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS calls (
    id TEXT PRIMARY KEY,
    caller_display TEXT,
    occurred_at TEXT NOT NULL,
    transcript TEXT NOT NULL,
    analysis_status TEXT NOT NULL,
    analysis TEXT,
    summary TEXT,
    urgency TEXT,
    reviewed INTEGER NOT NULL DEFAULT 0,
    route TEXT NOT NULL DEFAULT 'ai_handle',
    contact_id TEXT REFERENCES contacts(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS call_audio (
    call_id TEXT PRIMARY KEY REFERENCES calls(id) ON DELETE CASCADE,
    media_type TEXT NOT NULL,
    recording BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    call_id TEXT NOT NULL REFERENCES calls(id) ON DELETE CASCADE,
    body TEXT NOT NULL,
    due_at TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tasks_call ON tasks(call_id);
CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY,
    call_id TEXT REFERENCES calls(id) ON DELETE CASCADE,
    reminder_id TEXT,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL,
    reviewed INTEGER NOT NULL DEFAULT 0,
    urgency TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS recap_per_call
ON notifications(call_id) WHERE kind = 'call_recap';
CREATE UNIQUE INDEX IF NOT EXISTS notification_per_reminder
ON notifications(reminder_id) WHERE kind = 'reminder';
CREATE TABLE IF NOT EXISTS reminders (
    id TEXT PRIMARY KEY,
    call_id TEXT REFERENCES calls(id) ON DELETE CASCADE,
    task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    due_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'scheduled'
);
CREATE INDEX IF NOT EXISTS reminder_due ON reminders(status, due_at);
CREATE TABLE IF NOT EXISTS routing_rules (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assistant_conversations (
    id TEXT PRIMARY KEY,
    context TEXT NOT NULL
);
"""


def default_rules() -> dict:
    return dict(default_route='ai_handle', busy_until=None, busy_route='take_message',
                group_routes={}, contact_overrides=[])


class RuleReferenceError(ValueError):
    """A routing override references a contact outside the owner's address book."""


def time_string(value: datetime | None = None) -> str:
    instant = value if value is not None else datetime.now(timezone.utc)
    return instant.astimezone(timezone.utc).isoformat(timespec='microseconds')


def new_id(kind: str) -> str:
    return f'{kind}_{uuid4().hex}'


def encode(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def call_row(row: sqlite3.Row) -> dict:
    return dict(call_id=row['id'], caller_display=row['caller_display'], route=row['route'],
                occurred_at=row['occurred_at'], summary=row['summary'], urgency=row['urgency'],
                reviewed=bool(row['reviewed']), has_audio=bool(row['has_audio']))


def task_row(row: sqlite3.Row) -> dict:
    return dict(json.loads(row['body']), task_id=row['id'], call_id=row['call_id'],
                due_at=row['due_at'], status=row['status'])


def reminder_row(row: sqlite3.Row) -> dict:
    return dict(reminder_id=row['id'], title=row['title'], due_at=row['due_at'],
                status=row['status'], call_id=row['call_id'], task_id=row['task_id'])


def notification_row(row: sqlite3.Row) -> dict:
    return dict(dict(row), reviewed=bool(row['reviewed']))


class ReminderReferenceError(ValueError):
    """The requested call/task link does not exist or is inconsistent."""


def effective_route(rules: dict, contact: sqlite3.Row | None) -> str:
    if contact is not None:
        if contact['call_handling'] != 'rules':
            return contact['call_handling']
        for override in rules['contact_overrides']:
            if override['contact_id'] == contact['id']:
                return override['route']
        group_route = rules['group_routes'].get(contact['contact_group'])
        if group_route is not None:
            return group_route
    if rules['busy_until'] and rules['busy_until'] > time_string():
        return rules['busy_route']
    return rules['default_route']


def contact_row(row: sqlite3.Row, rules: dict) -> dict:
    return dict(contact_id=row['id'], name=row['name'], number=row['number'],
                group=row['contact_group'], call_handling=row['call_handling'], keep_history=bool(row['keep_history']),
                effective_route=effective_route(rules, row))


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect(write=None) as db:
            db.executescript(SCHEMA)
        with self.connect(write=True) as db:
            self.is_new = bool(db.execute(
                'INSERT OR IGNORE INTO owner (id, display_name, business_name, facts, preferred_language) VALUES (?, ?, ?, ?, ?)',
                (OWNER_ID, 'Demo Owner', 'Demo Wholesale', '{}', 'en-IN'),
            ).rowcount)
            db.execute("UPDATE calls SET analysis_status='failed' WHERE analysis_status='pending'")
            call_fields = {column['name'] for column in db.execute('PRAGMA table_info(calls)')}
            contact_fields = {column['name'] for column in db.execute('PRAGMA table_info(contacts)')}
            if not any(column['name'] == 'unknown_ai_fallback' for column in db.execute('PRAGMA table_info(owner)')):
                db.execute('ALTER TABLE owner ADD COLUMN unknown_ai_fallback INTEGER NOT NULL DEFAULT 1')
            if 'route' not in call_fields:
                db.execute("ALTER TABLE calls ADD COLUMN route TEXT NOT NULL DEFAULT 'ai_handle'")
            if 'call_handling' not in contact_fields:
                db.execute("ALTER TABLE contacts ADD COLUMN call_handling TEXT NOT NULL DEFAULT 'rules'")
            if 'keep_history' not in contact_fields:
                db.execute('ALTER TABLE contacts ADD COLUMN keep_history INTEGER NOT NULL DEFAULT 0')
            if 'contact_id' not in call_fields:
                db.execute('ALTER TABLE calls ADD COLUMN contact_id TEXT REFERENCES contacts(id) ON DELETE SET NULL')
                db.execute('UPDATE calls SET contact_id=(SELECT CASE WHEN count(*)=1 THEN min(id) END FROM contacts '
                           'WHERE name=calls.caller_display OR number=calls.caller_display)')
            db.execute('INSERT OR IGNORE INTO routing_rules VALUES (1, ?)', (encode(default_rules()),))

    @contextmanager
    def connect(self, *, write: bool | None = False) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=5)
        try:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys = ON')
            db.execute('PRAGMA secure_delete = ON')
            db.create_function('casefold', 1, lambda s: (s or '').casefold())
            with db:
                if write is not None:
                    db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                yield db
        finally:
            db.close()

    @staticmethod
    def _profile(db: sqlite3.Connection) -> dict:
        row = db.execute('SELECT * FROM owner WHERE id=?', (OWNER_ID,)).fetchone()
        return dict(owner_id=OWNER_ID, display_name=row['display_name'],
                    business_name=row['business_name'], approved_business_facts=json.loads(row['facts']),
                    timezone='Asia/Kolkata')

    def profile(self, update: dict | None = None) -> dict:
        with self.connect(write=update is not None) as db:
            if update is not None:
                db.execute('UPDATE owner SET display_name=?, business_name=?, facts=? WHERE id=?',
                           (update['display_name'], update['business_name'],
                            encode(update['approved_business_facts']), OWNER_ID))
            return self._profile(db)

    def preferences(self, language: str | None = None, unknown_ai_fallback: bool | None = None) -> dict:
        update = language is not None or unknown_ai_fallback is not None
        with self.connect(write=update) as db:
            if update:
                db.execute('UPDATE owner SET preferred_language=COALESCE(?, preferred_language), '
                           'unknown_ai_fallback=COALESCE(?, unknown_ai_fallback) WHERE id=?',
                           (language, unknown_ai_fallback, OWNER_ID))
            row = db.execute('SELECT preferred_language, unknown_ai_fallback FROM owner WHERE id=?', (OWNER_ID,)).fetchone()
            return dict(preferred_language=row['preferred_language'], unknown_ai_fallback=bool(row['unknown_ai_fallback']))

    def preferred_language(self) -> str:
        return self.preferences()['preferred_language']

    def contacts(self) -> list[dict]:
        with self.connect() as db:
            rows = db.execute('SELECT * FROM contacts ORDER BY casefold(name), id')
            rules = self._rules(db)
            return [contact_row(row, rules) for row in rows]

    @staticmethod
    def _rules(db: sqlite3.Connection) -> dict:
        row = db.execute('SELECT body FROM routing_rules WHERE singleton=1').fetchone()
        return json.loads(row['body'])

    def rules(self) -> dict:
        with self.connect() as db:
            return self._rules(db)

    def put_rules(self, rules: dict) -> dict:
        with self.connect(write=True) as db:
            for entry in rules['contact_overrides']:
                if not db.execute('SELECT 1 FROM contacts WHERE id=?', (entry['contact_id'],)).fetchone():
                    raise RuleReferenceError
            db.execute('UPDATE routing_rules SET body=? WHERE singleton=1', (encode(rules),))
            return rules

    def route_call(self, number: str) -> tuple[str, str, str | None]:
        with self.connect() as db:
            rules = self._rules(db)
            contact = db.execute('SELECT id, name, contact_group, call_handling FROM contacts WHERE number=?',
                                 (number,)).fetchone()
        display = contact['name'] if contact is not None else number
        contact_id = contact['id'] if contact is not None else None
        return effective_route(rules, contact), display, contact_id

    def put_contact(self, number: str, name: str, group: str,
                    contact_id: str | None, call_handling: str | None = None, keep_history: bool | None = None) -> dict | None:
        """A supplied ID must exist. Number collisions raise IntegrityError."""
        with self.connect(write=True) as db:
            if contact_id is None:
                db.execute(
                    'INSERT INTO contacts (id, number, name, contact_group, call_handling, keep_history) '
                    "VALUES (?, ?, ?, ?, COALESCE(?, 'rules'), COALESCE(?, 0)) ON CONFLICT(number) "
                    'DO UPDATE SET name=excluded.name, contact_group=excluded.contact_group, '
                    'call_handling=COALESCE(?, contacts.call_handling), keep_history=COALESCE(?, contacts.keep_history)',
                    (new_id('contact'), number, name, group, call_handling, keep_history, call_handling, keep_history),
                )
            elif not db.execute('UPDATE contacts SET number=?, name=?, contact_group=?, '
                                'call_handling=COALESCE(?, call_handling), keep_history=COALESCE(?, keep_history) WHERE id=?',
                                (number, name, group, call_handling, keep_history, contact_id)).rowcount:
                return None
            row = db.execute('SELECT * FROM contacts WHERE number=?', (number,)).fetchone()
            db.execute('UPDATE calls SET contact_id=? WHERE contact_id IS NULL AND caller_display=?', (row['id'], number))
            return contact_row(row, self._rules(db))

    def save_call(self, call_id: str, caller_display: str, occurred_at: str,
                  transcript: list[dict], status: str, *, route: str = 'ai_handle',
                  audio: tuple[str, bytes] | None = None, contact_id: str | None = None) -> None:
        with self.connect(write=True) as db:
            added = db.execute(
                'INSERT INTO calls (id, caller_display, occurred_at, transcript, analysis_status, route, contact_id) '
                'VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING',
                (call_id, caller_display, occurred_at, encode(transcript), status, route, contact_id),
            ).rowcount
            if added and audio is not None:
                db.execute('INSERT INTO call_audio (call_id, media_type, recording) VALUES (?, ?, ?)',
                           (call_id, *audio))

    def call_audio(self, call_id: str) -> tuple[str, bytes] | None:
        with self.connect() as db:
            row = db.execute('SELECT media_type, recording FROM call_audio WHERE call_id=?',
                             (call_id,)).fetchone()
            return (row['media_type'], row['recording']) if row is not None else None

    def delete_audio(self, call_id: str) -> bool:
        with self.connect(write=True) as db:
            if db.execute('SELECT 1 FROM calls WHERE id=?', (call_id,)).fetchone() is None:
                return False
            db.execute('DELETE FROM call_audio WHERE call_id=?', (call_id,))
            return True

    def save_analysis(self, call_id: str, analysis: CallAnalysis | None, status: str) -> str | None:
        with self.connect(write=True) as db:
            return self._save_analysis(db, call_id, analysis, status)

    @staticmethod
    def _save_analysis(db: sqlite3.Connection, call_id: str, analysis: CallAnalysis | None,
                       status: str) -> str | None:
        row = db.execute('SELECT analysis_status, reviewed, occurred_at FROM calls WHERE id=?',
                         (call_id,)).fetchone()
        if row is None:
            return None
        if row['analysis_status'] in ('ready', 'skipped'):
            return row['analysis_status']

        result = analysis.model_dump() if analysis is not None else None
        summary = analysis.summary.text if analysis and analysis.summary else None
        urgency = analysis.urgency.level if analysis and analysis.urgency else None
        db.execute('UPDATE calls SET analysis_status=?, analysis=?, summary=?, urgency=? WHERE id=?',
                   (status, encode(result) if result is not None else None, summary, urgency, call_id))
        if analysis is not None:
            due_tasks = []
            now = time_string()
            for index, task in enumerate(analysis.tasks):
                phrase = analysis.task_time(index)
                due = resolve_deadline(phrase, row['occurred_at']) if phrase else None
                due_tasks.append((new_id('task'), call_id, encode(task.model_dump()),
                                  time_string(due) if due is not None else None, now))
            db.executemany('INSERT INTO tasks (id, call_id, body, due_at, created_at) VALUES (?, ?, ?, ?, ?)',
                           due_tasks)
            db.execute(
                'INSERT INTO notifications (id, call_id, kind, title, body, created_at, reviewed, urgency) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (new_id('notification'), call_id, 'call_recap', 'New call recap',
                 summary or 'A consented call was saved.', now, row['reviewed'], urgency),
            )
        return status

    def seed_demo(self, contacts: tuple,
                  calls: list[tuple[str, str, str, list[dict], str, bool, CallAnalysis, tuple[str, bytes] | None]]) -> None:
        with self.connect(write=True) as db:
            db.executemany('INSERT OR IGNORE INTO contacts (id, number, name, contact_group) VALUES (?, ?, ?, ?)', contacts)
            for call_id, name, occurred_at, transcript, route, reviewed, analysis, audio in calls:
                inserted = db.execute(
                    'INSERT OR IGNORE INTO calls (id, caller_display, occurred_at, transcript, analysis_status, route, reviewed, contact_id) '
                    'VALUES (?, ?, ?, ?, ?, ?, ?, (SELECT CASE WHEN count(*)=1 THEN min(id) END FROM contacts WHERE name=?))',
                    (call_id, name, occurred_at, encode(transcript), 'pending', route, reviewed, name),
                )
                if inserted.rowcount:
                    if audio is not None:
                        db.execute('INSERT INTO call_audio (call_id, media_type, recording) VALUES (?, ?, ?)',
                                   (call_id, *audio))
                    self._save_analysis(db, call_id, analysis, 'ready')

    def calls(self, query: str, *, filter_by: str | None = None,
              limit: int = -1, window: tuple[str, str] | None = None,
              caller_only: bool = False) -> list[dict]:
        term = query.strip().casefold()
        start, end = window or (None, None)
        with self.connect() as db:
            rows = db.execute(
                "SELECT *, EXISTS (SELECT 1 FROM call_audio WHERE call_id=calls.id) AS has_audio "
                "FROM calls WHERE (instr(casefold(caller_display), ?) > 0 "
                "OR instr(casefold(json_extract(analysis, '$.caller_name.text')), ?) > 0 "
                "OR (NOT ? AND (instr(casefold(summary), ?) > 0 OR instr(casefold(transcript), ?) > 0))) "
                "AND CASE ? WHEN 'unreviewed' THEN reviewed=0 WHEN 'urgent' THEN urgency='high' "
                "WHEN 'callbacks' THEN json_extract(analysis, '$.callback.requested')=1 ELSE 1 END "
                "AND (? IS NULL OR (occurred_at >= ? AND occurred_at < ?)) "
                "ORDER BY occurred_at DESC, rowid DESC LIMIT ?",
                (term, term, caller_only, term, term, filter_by, start, start, end, limit),
            )
            return [call_row(row) for row in rows]

    def call_counts(self, window: tuple[str, str] | None) -> tuple[int, int, int]:
        start, end = window or (None, None)
        with self.connect() as db:
            row = db.execute(
                "SELECT count(*), count(DISTINCT CASE "
                "WHEN contact_id IS NOT NULL THEN 'contact:' || contact_id "
                "WHEN nullif(trim(caller_display), '') IS NOT NULL THEN 'caller:' || casefold(trim(caller_display)) END), "
                "count(*) FILTER (WHERE contact_id IS NULL AND nullif(trim(caller_display), '') IS NULL) "
                "FROM calls WHERE ? IS NULL OR (occurred_at >= ? AND occurred_at < ?)",
                (start, start, end),
            ).fetchone()
        return tuple(row)

    def call(self, call_id: str) -> dict | None:
        with self.connect() as db:
            row = db.execute(
                'SELECT *, EXISTS (SELECT 1 FROM call_audio WHERE call_id=calls.id) AS has_audio '
                'FROM calls WHERE id=?', (call_id,),
            ).fetchone()
            if row is None:
                return None
            tasks = db.execute('SELECT * FROM tasks WHERE call_id=? ORDER BY created_at DESC, rowid DESC',
                               (call_id,))
            return dict(call_row(row), transcript=json.loads(row['transcript']),
                        analysis=json.loads(row['analysis']) if row['analysis'] else None,
                        analysis_status=row['analysis_status'], tasks=[task_row(task) for task in tasks])

    def delete_call(self, call_id: str) -> bool:
        with self.connect(write=True) as db:
            if db.execute('SELECT 1 FROM calls WHERE id=?', (call_id,)).fetchone() is None:
                return False
            return self._delete_call(db, call_id)

    @staticmethod
    def _delete_call(db: sqlite3.Connection, call_id: str) -> bool:
        # Remove drafts and result references while the call's task IDs still exist.
        db.execute(
            'DELETE FROM assistant_conversations AS c WHERE instr(c.context, ?) > 0 OR EXISTS '
            '(SELECT 1 FROM tasks AS t WHERE t.call_id=? AND instr(c.context, t.id) > 0)',
            (encode(call_id), call_id),
        )
        return bool(db.execute('DELETE FROM calls WHERE id=?', (call_id,)).rowcount)

    def delete_expired_calls(self, *, now: datetime | None = None) -> int:
        cutoff = time_string((now or datetime.now(timezone.utc)) - timedelta(days=RETENTION_DAYS))
        with self.connect(write=True) as db:
            expired = db.execute(
                "SELECT calls.id FROM calls LEFT JOIN contacts ON contacts.id=calls.contact_id "
                "WHERE calls.occurred_at<=? AND calls.analysis_status!='pending' AND COALESCE(contacts.keep_history, 0)=0",
                (cutoff,),
            ).fetchall()
            for call in expired:
                self._delete_call(db, call['id'])
        if expired:
            with self.connect(write=None) as db:
                db.execute('VACUUM')
        return len(expired)

    def review_call(self, call_id: str, reviewed: bool) -> dict | None:
        with self.connect(write=True) as db:
            if not db.execute('UPDATE calls SET reviewed=? WHERE id=?', (reviewed, call_id)).rowcount:
                return None
            db.execute("UPDATE notifications SET reviewed=? WHERE call_id=? AND kind='call_recap'",
                       (reviewed, call_id))
            return call_row(db.execute(
                'SELECT *, EXISTS (SELECT 1 FROM call_audio WHERE call_id=calls.id) AS has_audio '
                'FROM calls WHERE id=?', (call_id,),
            ).fetchone())

    def inbox(self) -> list[dict]:
        self.promote_due_reminders()
        with self.connect() as db:
            rows = db.execute('SELECT id AS notification_id, call_id, reminder_id, kind, title, '
                              'body, created_at, reviewed, urgency FROM notifications '
                              'ORDER BY created_at DESC, rowid DESC')
            return [notification_row(row) for row in rows]

    def tasks(self, status: str | None, *, call_id: str | None = None, query: str = '',
              limit: int = -1) -> list[dict]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM tasks WHERE (? IS NULL OR status=?) "
                "AND (? IS NULL OR call_id=?) AND instr(casefold(json_extract(body, '$.title')), ?) > 0 "
                "ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (status, status, call_id, call_id, query.strip().casefold(), limit),
            )
            return [task_row(row) for row in rows]

    def task(self, task_id: str) -> dict | None:
        with self.connect() as db:
            row = db.execute('SELECT * FROM tasks WHERE id=?', (task_id,)).fetchone()
            return task_row(row) if row else None

    def patch_task(self, task_id: str, changes: dict) -> dict | None:
        with self.connect(write=True) as db:
            return self.update_task(db, task_id, changes)

    @staticmethod
    def update_task(db: sqlite3.Connection, task_id: str, changes: dict) -> dict | None:
        row = db.execute('SELECT * FROM tasks WHERE id=?', (task_id,)).fetchone()
        if row is None:
            return None
        status = changes.get('status', row['status'])
        due_at = changes.get('due_at', row['due_at'])
        db.execute('UPDATE tasks SET status=?, due_at=? WHERE id=?', (status, due_at, task_id))
        return dict(task_row(row), status=status, due_at=due_at)

    def conversation(self, conversation_id: str) -> dict | None:
        with self.connect() as db:
            row = db.execute('SELECT context FROM assistant_conversations WHERE id=?',
                             (conversation_id,)).fetchone()
            return json.loads(row['context']) if row else None

    @staticmethod
    def save_conversation(db: sqlite3.Connection, conversation_id: str,
                          context: dict, *, existing: bool) -> bool:
        if existing:
            return bool(db.execute('UPDATE assistant_conversations SET context=? WHERE id=?',
                                   (encode(context), conversation_id)).rowcount)
        db.execute('INSERT INTO assistant_conversations VALUES (?, ?)',
                   (conversation_id, encode(context)))
        return True

    def create_reminder(self, title: str, due_at: str, call_id: str | None,
                        task_id: str | None) -> dict:
        with self.connect(write=True) as db:
            return self.insert_reminder(db, title, due_at, call_id, task_id)

    @staticmethod
    def insert_reminder(db: sqlite3.Connection, title: str, due_at: str,
                        call_id: str | None, task_id: str | None) -> dict:
        if task_id is not None:
            task = db.execute('SELECT call_id FROM tasks WHERE id=?', (task_id,)).fetchone()
            if task is None or (call_id is not None and call_id != task['call_id']):
                raise ReminderReferenceError
            call_id = task['call_id']
        if call_id is not None and not db.execute('SELECT 1 FROM calls WHERE id=?',
                                                   (call_id,)).fetchone():
            raise ReminderReferenceError
        reminder_id = new_id('reminder')
        db.execute('INSERT INTO reminders (id, title, due_at, call_id, task_id) VALUES (?, ?, ?, ?, ?)',
                   (reminder_id, title, due_at, call_id, task_id))
        reminder = db.execute('SELECT * FROM reminders WHERE id=?', (reminder_id,)).fetchone()
        return reminder_row(reminder)

    def reminders(self) -> list[dict]:
        self.promote_due_reminders()
        with self.connect() as db:
            return [reminder_row(row) for row in
                    db.execute('SELECT * FROM reminders ORDER BY due_at, rowid')]

    @staticmethod
    def _trigger_reminder(db: sqlite3.Connection, reminder: sqlite3.Row, now: str) -> None:
        db.execute("UPDATE reminders SET status='triggered' WHERE id=?", (reminder['id'],))
        db.execute(
            'INSERT INTO notifications (id, call_id, reminder_id, kind, title, body, created_at) '
            "VALUES (?, ?, ?, 'reminder', 'Reminder due', ?, ?)",
            (new_id('notification'), reminder['call_id'], reminder['id'], reminder['title'], now),
        )

    def trigger_reminder(self, reminder_id: str) -> dict | None:
        with self.connect(write=True) as db:
            reminder = db.execute('SELECT * FROM reminders WHERE id=?', (reminder_id,)).fetchone()
            if reminder is None:
                return None
            if reminder['status'] == 'scheduled':
                self._trigger_reminder(db, reminder, time_string())
            notification = db.execute(
                "SELECT id AS notification_id, call_id, reminder_id, kind, title, body, "
                "created_at, reviewed, urgency FROM notifications WHERE reminder_id=? AND kind='reminder'",
                (reminder_id,),
            ).fetchone()
            return dict(reminder=dict(reminder_row(reminder), status='triggered'),
                        notification=notification_row(notification))

    def promote_due_reminders(self) -> None:
        now = time_string()
        query = "SELECT * FROM reminders WHERE status='scheduled' AND due_at <= ? ORDER BY due_at, rowid"
        with self.connect() as db:
            if db.execute(query + ' LIMIT 1', (now,)).fetchone() is None:
                return
        with self.connect(write=True) as db:
            for reminder in db.execute(query + ' LIMIT 100', (now,)).fetchall():
                self._trigger_reminder(db, reminder, now)

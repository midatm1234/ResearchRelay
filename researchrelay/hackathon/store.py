"""SQLite storage shared by every web and worker process on one host.

WAL mode lets many readers run alongside one writer; every write is a short
`BEGIN IMMEDIATE` transaction, so concurrent processes serialize cleanly instead
of failing. Schema changes are numbered migrations tracked in `user_version`.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import sqlite3
import threading
from typing import Any, Iterator

MIGRATIONS = [
    # 1: initial schema
    """
    CREATE TABLE organizers(
        id TEXT PRIMARY KEY, name TEXT NOT NULL, key_hash TEXT NOT NULL UNIQUE,
        created_at REAL NOT NULL, last_login REAL, disabled INTEGER NOT NULL DEFAULT 0);

    CREATE TABLE sessions(
        token_hash TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('organizer','participant')),
        subject_id TEXT NOT NULL, event_id TEXT, created_at REAL NOT NULL, expires_at REAL NOT NULL);
    CREATE INDEX sessions_subject ON sessions(subject_id);
    CREATE INDEX sessions_expiry ON sessions(expires_at);

    CREATE TABLE events(
        id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
        kind TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'draft',
        timezone TEXT NOT NULL, starts_at REAL NOT NULL, ends_at REAL NOT NULL,
        schedule TEXT NOT NULL, modules TEXT NOT NULL, tracks TEXT NOT NULL DEFAULT '[]',
        settings TEXT NOT NULL, info TEXT NOT NULL DEFAULT '',
        join_hash TEXT UNIQUE, join_secret BLOB, join_open INTEGER NOT NULL DEFAULT 1,
        join_expires REAL, max_participants INTEGER,
        model TEXT NOT NULL DEFAULT '{}', model_key BLOB,
        paused INTEGER NOT NULL DEFAULT 0, results_state TEXT NOT NULL DEFAULT 'none',
        results_due REAL, created_by TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL);
    CREATE INDEX events_status ON events(status);

    CREATE TABLE resources(
        id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
        label TEXT NOT NULL, kind TEXT NOT NULL, secret BLOB NOT NULL, note TEXT NOT NULL DEFAULT '',
        reveal_phase TEXT NOT NULL DEFAULT 'join', position INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL);
    CREATE INDEX resources_event ON resources(event_id);

    CREATE TABLE participants(
        id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
        name TEXT NOT NULL, email TEXT NOT NULL DEFAULT '', level TEXT NOT NULL, goals TEXT NOT NULL DEFAULT '',
        track_pref TEXT NOT NULL DEFAULT '', resume_hash TEXT NOT NULL, resume_secret BLOB NOT NULL,
        team_id TEXT, notes TEXT NOT NULL DEFAULT '[]', joined_at REAL NOT NULL, last_seen REAL NOT NULL,
        last_nudge REAL NOT NULL DEFAULT 0, removed INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX participants_event ON participants(event_id, removed);
    CREATE UNIQUE INDEX participants_resume ON participants(event_id, resume_hash);
    CREATE INDEX participants_team ON participants(team_id);

    CREATE TABLE progress(
        participant_id TEXT NOT NULL REFERENCES participants(id) ON DELETE CASCADE,
        module_id TEXT NOT NULL, status TEXT NOT NULL, section INTEGER NOT NULL DEFAULT 0,
        started_at REAL NOT NULL, updated_at REAL NOT NULL, completed_at REAL,
        PRIMARY KEY(participant_id, module_id));

    CREATE TABLE attempts(
        id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL, participant_id TEXT NOT NULL,
        module_id TEXT NOT NULL, checkpoint_id TEXT NOT NULL, answer TEXT NOT NULL,
        status TEXT NOT NULL, feedback TEXT NOT NULL DEFAULT '', graded_by TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL, graded_at REAL);
    CREATE INDEX attempts_learner ON attempts(participant_id, module_id);
    CREATE INDEX attempts_stats ON attempts(event_id, module_id, checkpoint_id);
    CREATE INDEX attempts_module ON attempts(module_id, checkpoint_id, participant_id);

    CREATE TABLE messages(
        id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL, participant_id TEXT NOT NULL,
        role TEXT NOT NULL, module_id TEXT NOT NULL DEFAULT '', section INTEGER NOT NULL DEFAULT -1,
        body TEXT NOT NULL, source TEXT NOT NULL DEFAULT '', module_version INTEGER, general_version INTEGER,
        rating INTEGER, created_at REAL NOT NULL);
    CREATE INDEX messages_thread ON messages(participant_id, id);
    CREATE INDEX messages_versions ON messages(module_id, module_version);
    CREATE INDEX messages_general ON messages(general_version);

    CREATE TABLE announcements(
        id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
        author TEXT NOT NULL, created_at REAL NOT NULL);
    CREATE INDEX announcements_event ON announcements(event_id, id);

    CREATE TABLE questions(
        id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL, participant_id TEXT,
        body TEXT NOT NULL, status TEXT NOT NULL, answer TEXT NOT NULL DEFAULT '', answered_by TEXT NOT NULL DEFAULT '',
        public INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL, answered_at REAL);
    CREATE INDEX questions_event ON questions(event_id, status);
    CREATE INDEX questions_asker ON questions(participant_id);

    CREATE TABLE teams(
        id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
        name TEXT NOT NULL, track_id TEXT NOT NULL DEFAULT '', code TEXT NOT NULL, formed_by TEXT NOT NULL,
        created_at REAL NOT NULL, UNIQUE(event_id, code), UNIQUE(event_id, name));

    CREATE TABLE checkins(
        id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL, team_id TEXT NOT NULL, round INTEGER NOT NULL,
        participant_id TEXT NOT NULL, body TEXT NOT NULL, reply TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL, replied_at REAL);
    CREATE INDEX checkins_team ON checkins(team_id, id);

    CREATE TABLE submissions(
        id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
        team_id TEXT NOT NULL, title TEXT NOT NULL, repo_url TEXT NOT NULL DEFAULT '', demo_url TEXT NOT NULL DEFAULT '',
        summary TEXT NOT NULL, submitted_by TEXT NOT NULL, submitted_at REAL NOT NULL,
        status TEXT NOT NULL DEFAULT 'submitted', review TEXT NOT NULL DEFAULT '{}', score REAL,
        override_score REAL, override_note TEXT NOT NULL DEFAULT '', updated_at REAL NOT NULL,
        UNIQUE(event_id, team_id));

    CREATE TABLE feedback(
        id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL, participant_id TEXT,
        target_type TEXT NOT NULL, target_id TEXT NOT NULL DEFAULT '', scope TEXT NOT NULL,
        rating INTEGER NOT NULL, comment TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL,
        processed INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX feedback_scope ON feedback(scope, processed);
    CREATE INDEX feedback_event ON feedback(event_id, id);
    CREATE UNIQUE INDEX feedback_once ON feedback(participant_id, target_type, target_id) WHERE target_id != '';

    CREATE TABLE playbook(
        id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL, version INTEGER NOT NULL,
        notes TEXT NOT NULL, rationale TEXT NOT NULL DEFAULT '', author TEXT NOT NULL,
        status TEXT NOT NULL, parent INTEGER, verdict TEXT NOT NULL DEFAULT '', evidence TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL, decided_at REAL, UNIQUE(scope, version));
    CREATE INDEX playbook_active ON playbook(scope, status);

    CREATE TABLE insights(
        id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, kind TEXT NOT NULL, title TEXT NOT NULL,
        body TEXT NOT NULL, action TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL DEFAULT 'open',
        created_at REAL NOT NULL, decided_at REAL);
    CREATE INDEX insights_event ON insights(event_id, status);

    CREATE TABLE activity(
        id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, actor TEXT NOT NULL, level TEXT NOT NULL,
        kind TEXT NOT NULL, summary TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{}',
        acknowledged INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL);
    CREATE INDEX activity_event ON activity(event_id, id);

    CREATE TABLE milestones(
        event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE, key TEXT NOT NULL,
        status TEXT NOT NULL, due_at REAL NOT NULL, done_at REAL NOT NULL, note TEXT NOT NULL DEFAULT '',
        PRIMARY KEY(event_id, key));

    CREATE TABLE jobs(
        id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, event_id TEXT, payload TEXT NOT NULL,
        dedupe TEXT, priority INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'queued',
        attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL DEFAULT 3,
        run_after REAL NOT NULL, lease_until REAL, worker TEXT, error TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL, finished_at REAL);
    CREATE INDEX jobs_ready ON jobs(status, run_after, priority);
    CREATE INDEX jobs_event ON jobs(event_id, status);
    CREATE UNIQUE INDEX jobs_dedupe ON jobs(dedupe) WHERE dedupe IS NOT NULL AND status = 'queued';

    CREATE TABLE usage(
        id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, kind TEXT NOT NULL, provider TEXT NOT NULL,
        model TEXT NOT NULL DEFAULT '', ok INTEGER NOT NULL, input_tokens INTEGER NOT NULL DEFAULT 0,
        output_tokens INTEGER NOT NULL DEFAULT 0, latency_ms INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL);
    CREATE INDEX usage_event ON usage(event_id, created_at);

    CREATE TABLE modules(
        id TEXT PRIMARY KEY, content TEXT NOT NULL, created_by TEXT, created_at REAL NOT NULL,
        updated_at REAL NOT NULL);

    CREATE TABLE leases(name TEXT PRIMARY KEY, holder TEXT NOT NULL, expires_at REAL NOT NULL);
    CREATE TABLE rate_hits(key TEXT NOT NULL, window INTEGER NOT NULL, count INTEGER NOT NULL, PRIMARY KEY(key, window));
    CREATE INDEX rate_hits_window ON rate_hits(window);
    """,
    # 2: organizers who sign in with GitHub instead of a key (key_hash becomes optional)
    """
    CREATE TABLE organizers_v2(
        id TEXT PRIMARY KEY, name TEXT NOT NULL, key_hash TEXT UNIQUE, github_login TEXT, github_id INTEGER,
        created_at REAL NOT NULL, last_login REAL, disabled INTEGER NOT NULL DEFAULT 0);
    INSERT INTO organizers_v2(id, name, key_hash, created_at, last_login, disabled)
        SELECT id, name, key_hash, created_at, last_login, disabled FROM organizers;
    DROP TABLE organizers;
    ALTER TABLE organizers_v2 RENAME TO organizers;
    CREATE INDEX organizers_github_login ON organizers(github_login COLLATE NOCASE);
    CREATE INDEX organizers_github_id ON organizers(github_id);
    """,
]


def dumps(value: Any) -> str:
    return json.dumps(value, separators=(',', ':'), ensure_ascii=False, sort_keys=True)


def loads(text: str | None, default: Any = None) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except ValueError:
        return default


def new_id(prefix: str) -> str:
    return f'{prefix}_{secrets.token_urlsafe(9).replace("-", "x").replace("_", "y")}'


class Store:
    """Thread-local SQLite connections over one database file."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._all: list[sqlite3.Connection] = []
        self._lock = threading.Lock()
        self._migrate()
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def connect(self) -> sqlite3.Connection:
        conn = getattr(self._local, 'conn', None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=30, isolation_level=None, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA journal_mode=WAL')
            conn.execute('PRAGMA synchronous=NORMAL')
            conn.execute('PRAGMA foreign_keys=ON')
            conn.execute('PRAGMA busy_timeout=30000')
            self._local.conn = conn
            with self._lock:
                self._all.append(conn)
        return conn

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        """A write transaction. Nested use joins the outer transaction."""
        conn = self.connect()
        if conn.in_transaction:
            yield conn
            return
        conn.execute('BEGIN IMMEDIATE')
        try:
            yield conn
        except BaseException:
            conn.execute('ROLLBACK')
            raise
        conn.execute('COMMIT')

    def one(self, sql: str, params: tuple | dict = ()) -> dict | None:
        row = self.connect().execute(sql, params).fetchone()
        return dict(row) if row else None

    def all(self, sql: str, params: tuple | dict = ()) -> list[dict]:
        return [dict(row) for row in self.connect().execute(sql, params).fetchall()]

    def scalar(self, sql: str, params: tuple | dict = (), default: Any = None) -> Any:
        row = self.connect().execute(sql, params).fetchone()
        return default if row is None or row[0] is None else row[0]

    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self.tx() as conn:
            return conn.execute(sql, params)

    def _migrate(self) -> None:
        conn = self.connect()
        conn.execute('BEGIN IMMEDIATE')
        try:
            current = conn.execute('PRAGMA user_version').fetchone()[0]
            if current > len(MIGRATIONS):
                raise RuntimeError(f'{self.path} was written by a newer ResearchRelay (schema {current}); upgrade before serving it')
            for number, script in enumerate(MIGRATIONS[current:], start=current+1):
                for statement in [part.strip() for part in script.split(';') if part.strip()]:
                    conn.execute(statement)
                conn.execute(f'PRAGMA user_version={number}')
        except BaseException:
            conn.execute('ROLLBACK')
            raise
        conn.execute('COMMIT')

    def backup(self, destination: Path) -> Path:
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        target = sqlite3.connect(destination)
        try:
            self.connect().backup(target)
        finally:
            target.close()
        return destination

    def close(self) -> None:
        with self._lock:
            for conn in self._all:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            self._all.clear()
        self._local = threading.local()

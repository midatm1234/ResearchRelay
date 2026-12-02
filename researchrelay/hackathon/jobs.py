"""Durable job queue, worker threads and the event scheduler.

* Jobs live in SQLite. A worker claims one atomically with a lease; if the
  process dies, the lease expires and another worker retries the job.
* `dedupe` merges duplicate queued work (for example several messages a learner
  sends before the tutor replies become one reply).
* Exactly one process at a time holds the scheduler lease. It turns due
  milestones into jobs; a milestone row is written in the same transaction as
  its job, so each one runs once even across restarts and several processes.
"""
from __future__ import annotations

import logging
import os
import secrets
import threading
import time
import traceback
from typing import TYPE_CHECKING

from .store import Store, dumps, loads

if TYPE_CHECKING:
    from .service import Hackathon

log = logging.getLogger('researchrelay.hackathon')
LEASE_SECONDS = 300
SCHEDULER_LEASE = 30


class Retry(Exception):
    """Raise from a handler to run the job again later without counting a failure."""

    def __init__(self, delay: float):
        super().__init__(f'retry in {delay}s')
        self.delay = delay


def enqueue(store: Store, kind: str, event_id: str | None, payload: dict, now: float, *, dedupe: str | None = None,
            priority: int = 0, delay: float = 0, max_attempts: int = 3) -> int | None:
    with store.tx() as conn:
        cursor = conn.execute('INSERT OR IGNORE INTO jobs(kind, event_id, payload, dedupe, priority, run_after, max_attempts, created_at) '
                              'VALUES(?,?,?,?,?,?,?,?)', (kind, event_id, dumps(payload), dedupe, priority, now+delay, max_attempts, now))
        return cursor.lastrowid if cursor.rowcount else None


def claim(store: Store, worker: str, now: float, lease: float = LEASE_SECONDS) -> dict | None:
    with store.tx() as conn:
        row = conn.execute(
            "UPDATE jobs SET status='running', lease_until=?, worker=?, attempts=attempts+1 WHERE id = ("
            "  SELECT id FROM jobs WHERE (status='queued' AND run_after<=?) OR (status='running' AND lease_until<?) "
            "  ORDER BY priority DESC, run_after, id LIMIT 1) RETURNING *", (now+lease, worker, now, now)).fetchone()
    return dict(row) if row else None


def finish(store: Store, job: dict, now: float) -> None:
    store.execute("UPDATE jobs SET status='done', finished_at=?, lease_until=NULL WHERE id=? AND worker=?", (now, job['id'], job['worker']))


def reschedule(store: Store, job: dict, now: float, delay: float, error: str = '', count: bool = True) -> None:
    attempts = job['attempts'] if count else job['attempts'] - 1
    store.execute("UPDATE jobs SET status='queued', run_after=?, lease_until=NULL, attempts=?, error=? WHERE id=? AND worker=?",
                  (now+delay, attempts, error[:1000], job['id'], job['worker']))


def fail(store: Store, job: dict, now: float, error: str) -> None:
    store.execute("UPDATE jobs SET status='failed', finished_at=?, lease_until=NULL, error=? WHERE id=? AND worker=?",
                  (now, error[:2000], job['id'], job['worker']))


HANDLERS = {
    'tutor': lambda hk, p: hk.tutor_respond(p),
    'grade': lambda hk, p: hk.grade_attempt(p['attempt_id']),
    'answer': lambda hk, p: hk.answer_question(p['question_id']),
    'checkin': lambda hk, p: hk.reply_checkin(p['checkin_id']),
    'review': lambda hk, p: hk.review(p['submission_id']),
    'milestone': lambda hk, p: hk.run_milestone(p['event_id'], p['key']),
    'supervise': lambda hk, p: hk.supervise(p['event_id']),
    'reflect': lambda hk, p: hk.reflect(p['event_id'], p['scope'], p.get('reason', 'feedback')),
    'retrospective': lambda hk, p: hk.retrospective(p['event_id']),
}


def on_final_failure(hk: 'Hackathon', job: dict, payload: dict) -> None:
    """Never leave a participant waiting on a job that cannot finish."""
    kind = job['kind']
    try:
        if kind == 'grade':
            hk.store.execute("UPDATE attempts SET status='failed', feedback=?, graded_by='error' WHERE id=? AND status='pending'",
                             ('We could not check this answer automatically. Please try again.', payload['attempt_id']))
        elif kind == 'answer':
            hk.store.execute("UPDATE questions SET status='escalated', answer=?, answered_by='agent' WHERE id=? AND status='pending'",
                             ('The organizers will answer this one.', payload['question_id']))
        elif kind == 'tutor':
            participant = hk.store.one('SELECT * FROM participants WHERE id=?', (payload['participant_id'],))
            if participant:
                hk.store.execute("INSERT INTO messages(event_id, participant_id, role, module_id, section, body, source, created_at) "
                                 "VALUES(?,?,'tutor',?,?,?,'error',?)", (participant['event_id'], participant['id'], payload.get('module_id', ''),
                                 payload.get('section', -1), 'Sorry, I could not answer just now. Please try again in a moment.', hk.now()))
    except Exception:  # best effort
        log.exception('final-failure handling failed for job %s', job['id'])
    hk.log(job['event_id'], 'system', 'job', f'{kind} job failed after {job["attempts"]} attempt(s)', {'job': job['id']}, level='error')


def run_one(hk: 'Hackathon', worker: str) -> bool:
    job = claim(hk.store, worker, hk.now())
    if not job:
        return False
    payload = loads(job['payload'], {})
    handler = HANDLERS.get(job['kind'])
    try:
        if handler is None:
            raise RuntimeError(f'No handler for {job["kind"]}')
        handler(hk, payload)
    except Retry as retry:
        if job['attempts'] >= job['max_attempts']:
            fail(hk.store, job, hk.now(), 'gave up waiting')
            on_final_failure(hk, job, payload)
        else:
            reschedule(hk.store, job, hk.now(), retry.delay, count=True)
    except Exception as error:  # a bug or a database problem; retry with backoff
        detail = f'{type(error).__name__}: {error}'
        log.warning('job %s (%s) failed: %s\n%s', job['id'], job['kind'], detail, traceback.format_exc())
        if job['attempts'] >= job['max_attempts']:
            fail(hk.store, job, hk.now(), detail)
            on_final_failure(hk, job, payload)
        else:
            reschedule(hk.store, job, hk.now(), 5 * 3**job['attempts'], detail)
    else:
        finish(hk.store, job, hk.now())
    return True


class Scheduler:
    """Leader-elected clock: due milestones, periodic supervision and housekeeping."""

    def __init__(self, hk: 'Hackathon', holder: str):
        self.hk = hk
        self.holder = holder
        self.last_housekeeping = 0.0

    def lead(self) -> bool:
        now = self.hk.now()
        with self.hk.store.tx() as conn:
            row = conn.execute('SELECT holder, expires_at FROM leases WHERE name=?', ('scheduler',)).fetchone()
            if row and row['holder'] != self.holder and row['expires_at'] > now:
                return False
            conn.execute('INSERT INTO leases(name, holder, expires_at) VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET holder=excluded.holder, '
                         'expires_at=excluded.expires_at', ('scheduler', self.holder, now+SCHEDULER_LEASE))
        return True

    def tick(self) -> int:
        if not self.lead():
            return 0
        hk = self.hk
        now = hk.now()
        started = 0
        for row in hk.store.all("SELECT id FROM events WHERE status='live' AND paused=0"):
            event = hk.event(row['id'])
            for item in hk.milestone_plan(event):
                if item['due'] > now:
                    break
                with hk.store.tx() as conn:
                    inserted = conn.execute("INSERT OR IGNORE INTO milestones(event_id, key, status, due_at, done_at) VALUES(?,?,'started',?,?)",
                                            (event['id'], item['key'], item['due'], now)).rowcount
                    if inserted:
                        conn.execute('INSERT INTO jobs(kind, event_id, payload, priority, run_after, max_attempts, created_at) VALUES(?,?,?,?,?,?,?)',
                                     ('milestone', event['id'], dumps({'event_id': event['id'], 'key': item['key']}), 5, now, 30, now))
                        started += 1
            started += self._supervision(event, now)
        if now - self.last_housekeeping > 600:
            self.last_housekeeping = now
            hk.housekeeping()
        if started:
            hk.wake.set()
        return started

    def _supervision(self, event: dict, now: float) -> int:
        if self.hk.phase_kind(event) not in {'learning', 'building'}:
            return 0
        bucket = int(now // (event['settings']['supervise_minutes'] * 60))
        with self.hk.store.tx() as conn:
            inserted = conn.execute("INSERT OR IGNORE INTO milestones(event_id, key, status, due_at, done_at) VALUES(?,?,'done',?,?)",
                                    (event['id'], f'supervise:{bucket}', now, now)).rowcount
        if inserted:
            self.hk.enqueue('supervise', event['id'], {'event_id': event['id']}, dedupe=f'supervise:{event["id"]}', priority=3)
        return int(bool(inserted))


class Runtime:
    """Worker threads plus the scheduler loop, started by the web app or `hackathon worker`."""

    def __init__(self, hk: 'Hackathon', threads: int = 4, tick_seconds: float = 5.0):
        self.hk = hk
        self.threads = max(0, threads)
        self.tick_seconds = tick_seconds
        self.stop = threading.Event()
        self.holder = f'{os.getpid()}-{secrets.token_hex(4)}'
        self.scheduler = Scheduler(hk, self.holder)
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        if self.threads == 0:
            return
        loop = threading.Thread(target=self._schedule_loop, name='hackathon-scheduler', daemon=True)
        loop.start()
        self._threads.append(loop)
        for number in range(self.threads):
            thread = threading.Thread(target=self._work_loop, args=(f'{self.holder}-w{number}',), name=f'hackathon-worker-{number}', daemon=True)
            thread.start()
            self._threads.append(thread)

    def shutdown(self, timeout: float = 10.0) -> None:
        self.stop.set()
        self.hk.wake.set()
        deadline = time.monotonic() + timeout
        for thread in self._threads:
            thread.join(max(0.1, deadline - time.monotonic()))
        try:
            self.hk.store.execute('DELETE FROM leases WHERE name=? AND holder=?', ('scheduler', self.holder))
        except Exception:
            pass

    def _schedule_loop(self) -> None:
        while not self.stop.is_set():
            try:
                self.scheduler.tick()
            except Exception:
                log.exception('scheduler tick failed')
            self.stop.wait(self.tick_seconds)

    def _work_loop(self, worker: str) -> None:
        while not self.stop.is_set():
            try:
                busy = run_one(self.hk, worker)
            except Exception:
                log.exception('worker loop error')
                busy = False
            if not busy:
                self.hk.wake.wait(1.0)
                self.hk.wake.clear()

    def heartbeat(self) -> dict:
        store = self.hk.store
        return {'workers': self.threads, 'queued': store.scalar("SELECT COUNT(*) FROM jobs WHERE status='queued'", (), 0),
                'running': store.scalar("SELECT COUNT(*) FROM jobs WHERE status='running'", (), 0),
                'scheduler': (store.one('SELECT holder, expires_at FROM leases WHERE name=?', ('scheduler',)) or {}).get('holder') == self.holder}


def drain(hk: 'Hackathon', worker: str = 'drain', limit: int = 10_000) -> int:
    """Run queued jobs on this thread until none are due (tests, demos, CLI)."""
    count = 0
    while count < limit and run_one(hk, worker):
        count += 1
    return count

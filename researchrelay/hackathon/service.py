"""Domain logic shared by the web API and background jobs.

`Hackathon` is safe to use from many threads and processes at once: all state
lives in SQLite, each operation is one short transaction, and anything slow
(model calls) is queued as a job rather than run inside a request.
"""
from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable

from . import learning
from . import agent as agent_tasks
from .building import BuildingMixin
from .curriculum import LEVELS, Library, Module, plan_for
from .github_signin import github_username
from .jobs import enqueue
from .llm import ModelConfig, PROVIDERS, validate_config
from .operations import OperationsMixin
from .schedule import (DEFAULT_RUBRIC, DEFAULT_TRACKS, EVENT_TYPES, ScheduleError, current_phase, default_schedule,
                       parse_local, validate_schedule, zone)
from .security import SecretBox, allow, hits, mask, new_token, normalize_code, random_code
from .store import Store, dumps, loads, new_id

DEFAULT_SETTINGS = {
    'agent_name': 'Relay',
    'persona': 'Warm, patient and concise. Explains with concrete examples and checks understanding with one question at a time.',
    'autonomy': 'auto',            # auto: the agent acts on its own; review: its supervision actions wait for an organizer
    'learning': True,              # improve teaching notes from this event's feedback
    'supervision': True,           # periodic model-written pulse and proposed actions (rule-based nudges always run)
    'supervise_minutes': 15,
    'team_min': 2, 'team_max': 4,
    'checkin_rounds': 2,
    'veto_minutes': 15,
    'fetch_readme': True,
    'budget_calls_per_hour': 600,
    'budget_calls_total': 6000,
    'participant_messages_per_hour': 40,
    'tutor_after_end': False,
    'require_email': False,
}
SETTING_RULES: dict[str, tuple] = {
    'agent_name': ('str', 1, 40), 'persona': ('str', 0, 600), 'autonomy': ('enum', ('auto', 'review')),
    'learning': ('bool',), 'supervision': ('bool',), 'supervise_minutes': ('int', 5, 240),
    'team_min': ('int', 1, 10), 'team_max': ('int', 1, 12), 'checkin_rounds': ('int', 0, 6),
    'veto_minutes': ('int', 0, 1440), 'fetch_readme': ('bool',),
    'budget_calls_per_hour': ('int', 0, 100_000), 'budget_calls_total': ('int', 0, 10_000_000),
    'participant_messages_per_hour': ('int', 1, 1000), 'tutor_after_end': ('bool',), 'require_email': ('bool',),
}
EVENT_STATUSES = ('draft', 'live', 'ended', 'archived')
ORGANIZER_SESSION = 12 * 3600
PARTICIPANT_SESSION = 45 * 86400
TUTOR_MODES = ('ask', 'explain', 'welcome', 'hint')
EMAIL = re.compile(r'^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,24}$')


class HackathonError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _text(value: Any, name: str, minimum: int, maximum: int) -> str:
    value = '' if value is None else str(value).strip()
    if not minimum <= len(value) <= maximum:
        raise HackathonError(f'{name} must be {minimum}-{maximum} characters' if minimum else f'{name} must be at most {maximum} characters', 422)
    if any(ord(ch) < 32 and ch not in '\n\t' for ch in value):
        raise HackathonError(f'{name} contains control characters', 422)
    return value


class Hackathon(BuildingMixin, OperationsMixin):
    def __init__(self, home: Path, *, secret_key: str | None = None, clock: Callable[[], float] = time.time,
                 model_factory: Callable[[ModelConfig], Any] | None = None, fetcher: Callable[[str], str] | None = None,
                 public_url: str = ''):
        self.home = Path(home)
        self.store = Store(self.home/'hackathon.db')
        self.box = SecretBox(self.home/'secret.key', secret_key if secret_key is not None else os.getenv('RESEARCHRELAY_HACKATHON_SECRET_KEY'))
        self.library = Library(self.store)
        self.clock = clock
        self.model_factory = model_factory
        self.fetcher = fetcher
        self.public_url = public_url.rstrip('/')
        self.wake = threading.Event()

    def now(self) -> float:
        return self.clock()

    def close(self) -> None:
        self.store.close()

    # ------------------------------------------------------------ logging
    def log(self, event_id: str | None, actor: str, kind: str, summary: str, detail: dict | None = None, level: str = 'info') -> None:
        self.store.execute('INSERT INTO activity(event_id, actor, level, kind, summary, detail, created_at) VALUES(?,?,?,?,?,?,?)',
                           (event_id, actor, level, kind, summary[:500], dumps(detail or {}), self.now()))

    def alert(self, event_id: str | None, kind: str, summary: str, throttle: int = 900, level: str = 'warn') -> bool:
        """Log a warning for organizers, at most once per `throttle` seconds per kind."""
        recent = self.store.scalar('SELECT 1 FROM activity WHERE event_id IS ? AND kind=? AND created_at>?',
                                   (event_id, kind, self.now()-throttle))
        if recent:
            return False
        self.log(event_id, 'agent', kind, summary, level=level)
        return True

    def insight(self, event_id: str | None, kind: str, title: str, body: dict, action: dict | None = None) -> int:
        with self.store.tx() as conn:
            return conn.execute('INSERT INTO insights(event_id, kind, title, body, action, created_at) VALUES(?,?,?,?,?,?)',
                                (event_id, kind, title[:200], dumps(body), dumps(action or {}), self.now())).lastrowid

    def enqueue(self, kind: str, event_id: str | None, payload: dict, dedupe: str | None = None, priority: int = 0,
                delay: float = 0, max_attempts: int = 3) -> int | None:
        job = enqueue(self.store, kind, event_id, payload, self.now(), dedupe=dedupe, priority=priority, delay=delay,
                      max_attempts=max_attempts)
        self.wake.set()
        return job

    # ------------------------------------------------------------ organizers and sessions
    def add_organizer(self, name: str = '', github: str | None = None) -> tuple[str, str | None]:
        """Add an organizer. With `github` they sign in with that GitHub account and get no key (None)."""
        organizer_id = new_id('org')
        if github:
            try:
                login = github_username(github)
            except ValueError as error:
                raise HackathonError(str(error), 422) from None
            name = _text(name or login, 'Name', 1, 80)
            with self.store.tx() as conn:
                if conn.execute('SELECT 1 FROM organizers WHERE github_login=? COLLATE NOCASE AND disabled=0', (login,)).fetchone():
                    raise HackathonError(f'{login} is already an organizer', 409)
                conn.execute('INSERT INTO organizers(id, name, github_login, created_at) VALUES(?,?,?,?)',
                             (organizer_id, name, login, self.now()))
            self.log(None, 'system', 'organizer', f'Organizer {name} added (GitHub {login})')
            return organizer_id, None
        name = _text(name, 'Name', 1, 80)
        key = 'org_' + new_token()
        self.store.execute('INSERT INTO organizers(id, name, key_hash, created_at) VALUES(?,?,?,?)',
                           (organizer_id, name, self.box.digest(key), self.now()))
        self.log(None, 'system', 'organizer', f'Organizer {name} added')
        return organizer_id, key

    def organizers(self) -> list[dict]:
        rows = self.store.all('SELECT id, name, github_login, created_at, last_login, disabled FROM organizers ORDER BY created_at')
        return [dict(row, sign_in='github' if row['github_login'] else 'key') for row in rows]

    def organizer_github_login(self, account: dict) -> tuple[dict, str]:
        """Sign in the organizer added with this GitHub account. The first sign-in binds GitHub's numeric
        account ID, so a later rename still works and someone who takes over the old username does not."""
        with self.store.tx() as conn:
            row = conn.execute('SELECT * FROM organizers WHERE github_id=? AND disabled=0', (account['id'],)).fetchone()
            if not row:
                row = conn.execute('SELECT * FROM organizers WHERE github_id IS NULL AND github_login=? COLLATE NOCASE AND disabled=0',
                                   (account['login'],)).fetchone()
            if not row:
                raise HackathonError(f'GitHub account {account["login"]} is not an organizer here.', 403)
            conn.execute('UPDATE organizers SET github_id=?, github_login=?, last_login=? WHERE id=?',
                         (account['id'], account['login'], self.now(), row['id']))
        return {'id': row['id'], 'name': row['name']}, self._session('organizer', row['id'], None, ORGANIZER_SESSION)

    def revoke_organizer(self, organizer_id: str) -> None:
        with self.store.tx() as conn:
            if not conn.execute('UPDATE organizers SET disabled=1 WHERE id=?', (organizer_id,)).rowcount:
                raise HackathonError('Unknown organizer', 404)
            conn.execute("DELETE FROM sessions WHERE kind='organizer' AND subject_id=?", (organizer_id,))

    def organizer_login(self, key: str, client: str) -> tuple[dict, str]:
        # Only failures count, so organizers behind one shared address are never locked out by each other.
        if hits(self.store, 'organizer-login-failed', client, 600, self.now()) >= 10:
            raise HackathonError('Too many sign-in attempts. Wait ten minutes and try again.', 429)
        organizer = self.store.one('SELECT * FROM organizers WHERE key_hash=? AND disabled=0', (self.box.digest((key or '').strip()),))
        if not organizer:
            allow(self.store, 'organizer-login-failed', client, 10, 600, self.now())
            raise HackathonError('That organizer key is not valid.', 401)
        self.store.execute('UPDATE organizers SET last_login=? WHERE id=?', (self.now(), organizer['id']))
        return {'id': organizer['id'], 'name': organizer['name']}, self._session('organizer', organizer['id'], None, ORGANIZER_SESSION)

    def _session(self, kind: str, subject: str, event_id: str | None, ttl: int) -> str:
        token = new_token()
        self.store.execute('INSERT INTO sessions(token_hash, kind, subject_id, event_id, created_at, expires_at) VALUES(?,?,?,?,?,?)',
                           (self.box.digest(token), kind, subject, event_id, self.now(), self.now()+ttl))
        return token

    def session(self, token: str | None, kind: str) -> dict | None:
        if not token or len(token) > 200:
            return None
        row = self.store.one('SELECT * FROM sessions WHERE token_hash=? AND kind=? AND expires_at>?', (self.box.digest(token), kind, self.now()))
        if not row:
            return None
        if kind == 'organizer':
            organizer = self.store.one('SELECT id, name FROM organizers WHERE id=? AND disabled=0', (row['subject_id'],))
            return organizer
        participant = self.store.one('SELECT * FROM participants WHERE id=? AND removed=0', (row['subject_id'],))
        if participant and self.now() - participant['last_seen'] > 60:
            self.store.execute('UPDATE participants SET last_seen=? WHERE id=?', (self.now(), participant['id']))
        return participant

    def end_session(self, token: str | None) -> None:
        if token:
            self.store.execute('DELETE FROM sessions WHERE token_hash=?', (self.box.digest(token),))

    # ------------------------------------------------------------ events
    def event(self, event_id: str) -> dict:
        row = self.store.one('SELECT * FROM events WHERE id=?', (event_id,))
        if not row:
            raise HackathonError('Event not found', 404)
        for name, default in (('schedule', []), ('modules', []), ('tracks', []), ('settings', {}), ('model', {})):
            row[name] = loads(row[name], default)
        row['settings'] = {**DEFAULT_SETTINGS, **row['settings']}
        row['features'] = EVENT_TYPES[row['kind']]['features']
        return row

    def events(self) -> list[dict]:
        rows = self.store.all("SELECT e.id, e.name, e.kind, e.status, e.starts_at, e.ends_at, e.timezone, "
                              "(SELECT COUNT(*) FROM participants p WHERE p.event_id=e.id AND p.removed=0) AS participants, "
                              "(SELECT COUNT(*) FROM questions q WHERE q.event_id=e.id AND q.status='escalated') AS escalated "
                              "FROM events e WHERE e.status != 'archived' ORDER BY e.starts_at DESC")
        for row in rows:
            row['type_label'] = EVENT_TYPES[row['kind']]['label']
        return rows

    def create_event(self, organizer_id: str, name: str, kind: str, start: str, timezone: str, description: str = '') -> dict:
        name = _text(name, 'Event name', 3, 120)
        if kind not in EVENT_TYPES:
            raise HackathonError(f'Event type must be one of {", ".join(EVENT_TYPES)}', 422)
        try:
            zone(timezone)
            schedule = default_schedule(kind, parse_local(start, timezone))
        except ScheduleError as error:
            raise HackathonError(str(error), 422) from None
        tracks = [dict(track, rubric=[dict(c) for c in DEFAULT_RUBRIC]) for track in DEFAULT_TRACKS] if EVENT_TYPES[kind]['features']['submissions'] else []
        event_id = new_id('evt')
        code = random_code()
        now = self.now()
        self.store.execute(
            'INSERT INTO events(id, name, description, kind, status, timezone, starts_at, ends_at, schedule, modules, tracks, settings, '
            'join_hash, join_secret, model, created_by, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (event_id, name, _text(description, 'Description', 0, 2000), kind, 'draft', timezone, schedule[0]['start'], schedule[-1]['end'],
             dumps(schedule), dumps(EVENT_TYPES[kind]['modules']), dumps(tracks), dumps({}), self.box.digest(normalize_code(code)),
             self.box.encrypt(code), dumps({'provider': 'offline', 'model': '', 'base_url': ''}), organizer_id, now, now))
        self.log(event_id, 'organizer', 'event', f'Event created ({EVENT_TYPES[kind]["label"]})', {'organizer': organizer_id})
        return self.organizer_view(event_id)

    def update_event(self, event_id: str, changes: dict, organizer_id: str) -> dict:
        event = self.event(event_id)
        updates: dict[str, Any] = {}
        kind = changes.get('kind', event['kind'])
        if kind != event['kind']:
            if event['status'] != 'draft':
                raise HackathonError('Change the event type only while the event is a draft', 409)
            if kind not in EVENT_TYPES:
                raise HackathonError('Unknown event type', 422)
            updates['kind'] = kind
        timezone = changes.get('timezone', event['timezone'])
        try:
            zone(timezone)
        except ScheduleError as error:
            raise HackathonError(str(error), 422) from None
        updates['timezone'] = timezone
        if 'name' in changes:
            updates['name'] = _text(changes['name'], 'Event name', 3, 120)
        if 'description' in changes:
            updates['description'] = _text(changes['description'], 'Description', 0, 2000)
        if 'info' in changes:
            updates['info'] = _text(changes['info'], 'Event information', 0, 20000)
        if 'regenerate_start' in changes:
            try:
                schedule = default_schedule(kind, parse_local(changes['regenerate_start'], timezone))
            except ScheduleError as error:
                raise HackathonError(str(error), 422) from None
        else:
            schedule = changes.get('schedule', event['schedule'])
        try:
            schedule = validate_schedule(schedule, kind)
        except ScheduleError as error:
            raise HackathonError(str(error), 422) from None
        updates.update(schedule=dumps(schedule), starts_at=schedule[0]['start'], ends_at=schedule[-1]['end'])
        if 'modules' in changes:
            modules = changes['modules']
            if not isinstance(modules, list) or len(modules) > 30 or len(set(modules)) != len(modules):
                raise HackathonError('Choose up to 30 distinct modules', 422)
            for module_id in modules:
                if not isinstance(module_id, str) or not self.library.exists(module_id):
                    raise HackathonError(f'Unknown module {module_id}', 422)
            updates['modules'] = dumps(modules)
        if 'tracks' in changes:
            updates['tracks'] = dumps(self._tracks(changes['tracks']))
        if 'settings' in changes:
            updates['settings'] = dumps(self._settings(event['settings'], changes['settings']))
        assignments = ', '.join(f'{column}=?' for column in updates)
        self.store.execute(f'UPDATE events SET {assignments}, updated_at=? WHERE id=?', (*updates.values(), self.now(), event_id))
        self.log(event_id, 'organizer', 'event', 'Event settings changed: ' + ', '.join(sorted(k for k in changes)), {'organizer': organizer_id})
        return self.organizer_view(event_id)

    @staticmethod
    def _settings(current: dict, changes: Any) -> dict:
        if not isinstance(changes, dict):
            raise HackathonError('settings must be an object', 422)
        merged = dict(current)
        for key, value in changes.items():
            rule = SETTING_RULES.get(key)
            if not rule:
                raise HackathonError(f'Unknown setting {key}', 422)
            kind = rule[0]
            if kind == 'bool' and not isinstance(value, bool):
                raise HackathonError(f'{key} must be true or false', 422)
            if kind == 'int' and (not isinstance(value, int) or isinstance(value, bool) or not rule[1] <= value <= rule[2]):
                raise HackathonError(f'{key} must be a whole number from {rule[1]} to {rule[2]}', 422)
            if kind == 'str':
                value = _text(value, key, rule[1], rule[2])
            if kind == 'enum' and value not in rule[1]:
                raise HackathonError(f'{key} must be one of {", ".join(rule[1])}', 422)
            merged[key] = value
        if merged['team_min'] > merged['team_max']:
            raise HackathonError('Minimum team size cannot exceed the maximum', 422)
        return {key: merged[key] for key in DEFAULT_SETTINGS}

    @staticmethod
    def _tracks(tracks: Any) -> list[dict]:
        if not isinstance(tracks, list) or len(tracks) > 10:
            raise HackathonError('Up to 10 tracks', 422)
        clean, ids = [], set()
        for raw in tracks:
            if not isinstance(raw, dict):
                raise HackathonError('Each track must be an object', 422)
            title = _text(raw.get('title'), 'Track title', 1, 80)
            track_id = str(raw.get('id') or re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-'))[:40] or 'track'
            if not re.match(r'^[a-z0-9][a-z0-9-]*$', track_id) or track_id in ids:
                raise HackathonError('Track ids must be unique lowercase words joined by hyphens', 422)
            ids.add(track_id)
            rubric = raw.get('rubric') or [dict(c) for c in DEFAULT_RUBRIC]
            if not isinstance(rubric, list) or not 1 <= len(rubric) <= 8:
                raise HackathonError('A rubric needs 1-8 criteria', 422)
            criteria, criterion_ids = [], set()
            for item in rubric:
                criterion_id = str(item.get('id') or re.sub(r'[^a-z0-9]+', '-', str(item.get('label', '')).lower()).strip('-'))[:30]
                if not criterion_id or criterion_id in criterion_ids:
                    raise HackathonError('Rubric criteria need unique names', 422)
                criterion_ids.add(criterion_id)
                weight = item.get('weight')
                if not isinstance(weight, int) or not 1 <= weight <= 100:
                    raise HackathonError('Rubric weights must be whole numbers from 1 to 100', 422)
                criteria.append({'id': criterion_id, 'label': _text(item.get('label'), 'Criterion', 1, 40), 'weight': weight,
                                 'guide': _text(item.get('guide', ''), 'Criterion guide', 0, 300)})
            clean.append({'id': track_id, 'title': title, 'brief': _text(raw.get('brief', ''), 'Track brief', 0, 1000), 'rubric': criteria})
        return clean

    def set_status(self, event_id: str, status: str, organizer_id: str) -> dict:
        event = self.event(event_id)
        if status not in EVENT_STATUSES:
            raise HackathonError('Unknown status', 422)
        if status == 'live' and event['status'] == 'draft' and not event['modules']:
            raise HackathonError('Choose at least one module before going live', 409)
        self.store.execute('UPDATE events SET status=?, updated_at=? WHERE id=?', (status, self.now(), event_id))
        if status == 'live' and event['status'] == 'draft':
            # Milestones that are already long past (an event published late) are recorded as skipped, not replayed.
            for item in self.milestone_plan(event):
                if item['due'] < self.now() - 3600:
                    self.store.execute("INSERT OR IGNORE INTO milestones(event_id, key, status, due_at, done_at, note) VALUES(?,?,'skipped',?,?,?)",
                                       (event_id, item['key'], item['due'], self.now(), 'Before the event went live'))
        self.log(event_id, 'organizer', 'event', f'Event is now {status}', {'organizer': organizer_id})
        return self.organizer_view(event_id)

    def set_paused(self, event_id: str, paused: bool, organizer_id: str) -> None:
        self.event(event_id)
        self.store.execute('UPDATE events SET paused=? WHERE id=?', (int(paused), event_id))
        self.log(event_id, 'organizer', 'automation', 'Automation paused' if paused else 'Automation resumed', {'organizer': organizer_id})

    def delete_event(self, event_id: str) -> None:
        event = self.event(event_id)
        if event['status'] not in {'draft', 'archived'}:
            raise HackathonError('Archive the event before deleting it', 409)
        with self.store.tx() as conn:
            for table in ('attempts', 'messages', 'announcements', 'questions', 'checkins', 'feedback', 'insights', 'activity', 'jobs', 'usage'):
                conn.execute(f'DELETE FROM {table} WHERE event_id=?', (event_id,))
            conn.execute("DELETE FROM sessions WHERE event_id=?", (event_id,))
            conn.execute('DELETE FROM events WHERE id=?', (event_id,))

    def clone_event(self, event_id: str, organizer_id: str, name: str, start: str) -> dict:
        source = self.event(event_id)
        created = self.create_event(organizer_id, name, source['kind'], start, source['timezone'], source['description'])
        offset = created['schedule'][0]['start'] - source['schedule'][0]['start']
        schedule = [dict(phase, start=phase['start']+offset, end=phase['end']+offset) for phase in source['schedule']]
        faq = self.store.all("SELECT body, answer FROM questions WHERE event_id=? AND public=1 AND answer != ''", (event_id,))
        info = source['info']
        if faq:
            info = (info + '\n\n## FAQ from the last edition\n' + '\n'.join(f'- **{q["body"][:200]}** {q["answer"][:600]}' for q in faq)).strip()[:20000]
        self.update_event(created['id'], {'schedule': schedule, 'modules': source['modules'], 'tracks': source['tracks'],
                                          'settings': source['settings'], 'info': info}, organizer_id)
        with self.store.tx() as conn:
            conn.execute('UPDATE events SET model=?, model_key=? WHERE id=?', (dumps(source['model']), source['model_key'], created['id']))
            for resource in conn.execute('SELECT * FROM resources WHERE event_id=?', (event_id,)).fetchall():
                conn.execute('INSERT INTO resources(id, event_id, label, kind, secret, note, reveal_phase, position, created_at) VALUES(?,?,?,?,?,?,?,?,?)',
                             (new_id('res'), created['id'], resource['label'], resource['kind'], resource['secret'], resource['note'],
                              resource['reveal_phase'], resource['position'], self.now()))
        self.log(created['id'], 'organizer', 'event', f'Created as the next edition of {source["name"]}', {'from': event_id})
        return self.organizer_view(created['id'])

    def local(self, timestamp: float | None, timezone: str) -> str:
        if timestamp is None:
            return ''
        moment = datetime.fromtimestamp(timestamp, zone(timezone))
        return f'{moment:%a %b} {moment.day}, {moment:%H:%M}'

    def phase(self, event: dict) -> dict:
        info = current_phase(event['schedule'], self.now())
        return {'state': info['state'], 'phase': info['phase'], 'next': info['next'], 'now': self.now()}

    def phase_kind(self, event: dict) -> str:
        info = current_phase(event['schedule'], self.now())
        return info['phase']['kind'] if info['phase'] else info['state']

    def phase_started(self, event: dict, kind: str) -> bool:
        return any(p['kind'] == kind and p['start'] <= self.now() for p in event['schedule'])

    def facts(self, event: dict) -> dict:
        tz = event['timezone']
        faq = self.store.all("SELECT body AS question, answer FROM questions WHERE event_id=? AND public=1 AND answer != '' "
                             'ORDER BY answered_at DESC LIMIT 30', (event['id'],))
        phase = self.phase(event)
        return {'name': event['name'], 'type': EVENT_TYPES[event['kind']]['label'], 'timezone': tz,
                'now_local': self.local(self.now(), tz),
                'current_phase': phase['phase']['title'] if phase['phase'] else phase['state'],
                'schedule': [{'title': p['title'], 'start_local': self.local(p['start'], tz), 'end_local': self.local(p['end'], tz)}
                             for p in event['schedule']],
                'organizer_information': event['info'][:8000],
                'tracks': [{'title': t['title'], 'brief': t['brief']} for t in event['tracks']],
                'lessons': [m.title for m in self.event_modules(event)],
                'faq': [{'question': q['question'][:400], 'answer': q['answer'][:1200]} for q in faq]}

    def public_event(self, event: dict) -> dict:
        return {'id': event['id'], 'name': event['name'], 'description': event['description'], 'kind': event['kind'],
                'type_label': EVENT_TYPES[event['kind']]['label'], 'status': event['status'], 'timezone': event['timezone'],
                'schedule': event['schedule'], 'tracks': [{'id': t['id'], 'title': t['title'], 'brief': t['brief'],
                                                           'rubric': [{'label': c['label'], 'weight': c['weight'], 'guide': c['guide']} for c in t['rubric']]}
                                                          for t in event['tracks']],
                'features': event['features'], 'info': event['info'], 'agent_name': event['settings']['agent_name'],
                'require_email': event['settings']['require_email'], 'phase': self.phase(event),
                'results_state': 'published' if event['results_state'] == 'published' else 'pending'}

    def organizer_view(self, event_id: str) -> dict:
        event = self.event(event_id)
        resources = self.store.all('SELECT id, label, kind, secret, note, reveal_phase FROM resources WHERE event_id=? ORDER BY position', (event_id,))
        return {**{key: event[key] for key in ('id', 'name', 'description', 'kind', 'status', 'timezone', 'starts_at', 'ends_at', 'schedule',
                                               'modules', 'tracks', 'settings', 'info', 'paused', 'results_state', 'results_due', 'features')},
                'type_label': EVENT_TYPES[event['kind']]['label'],
                'join_code': self.box.decrypt(event['join_secret']), 'join_open': bool(event['join_open']),
                'join_expires': event['join_expires'], 'max_participants': event['max_participants'],
                'join_url': f'{self.public_url}/?code={self.box.decrypt(event["join_secret"])}' if self.public_url else '',
                'model': {**event['model'], 'has_key': bool(event['model_key']),
                          'key_hint': mask(self.box.decrypt(event['model_key'])) if event['model_key'] else ''},
                'resources': [{'id': r['id'], 'label': r['label'], 'kind': r['kind'], 'note': r['note'], 'reveal_phase': r['reveal_phase'],
                               'hint': mask(self.box.decrypt(r['secret']))} for r in resources],
                'phase': self.phase(event)}

    # ------------------------------------------------------------ access, keys and resources
    def rotate_code(self, event_id: str, organizer_id: str) -> str:
        self.event(event_id)
        code = random_code()
        self.store.execute('UPDATE events SET join_hash=?, join_secret=?, updated_at=? WHERE id=?',
                           (self.box.digest(normalize_code(code)), self.box.encrypt(code), self.now(), event_id))
        self.log(event_id, 'organizer', 'access', 'Join code changed; the old code no longer works', {'organizer': organizer_id})
        return code

    def set_access(self, event_id: str, join_open: bool, join_expires: float | None, max_participants: int | None, organizer_id: str) -> None:
        self.event(event_id)
        if max_participants is not None and not 1 <= max_participants <= 100_000:
            raise HackathonError('Participant limit must be between 1 and 100000', 422)
        self.store.execute('UPDATE events SET join_open=?, join_expires=?, max_participants=?, updated_at=? WHERE id=?',
                           (int(join_open), join_expires, max_participants, self.now(), event_id))
        self.log(event_id, 'organizer', 'access', f'Joining {"open" if join_open else "closed"}', {'organizer': organizer_id})

    def set_model(self, event_id: str, provider: str, model: str, base_url: str, api_key: str | None, clear_key: bool, organizer_id: str) -> dict:
        event = self.event(event_id)
        try:
            config = validate_config(provider, model, base_url)
        except ValueError as error:
            raise HackathonError(str(error), 422) from None
        key_blob = event['model_key']
        if clear_key:
            key_blob = None
        if api_key:
            api_key = api_key.strip()
            if len(api_key) > 4000 or any(ch.isspace() for ch in api_key):
                raise HackathonError('That does not look like an API key', 422)
            key_blob = self.box.encrypt(api_key)
        if PROVIDERS[provider]['needs_key'] and not key_blob:
            raise HackathonError('This provider needs an API key', 422)
        self.store.execute('UPDATE events SET model=?, model_key=?, updated_at=? WHERE id=?', (dumps(config), key_blob, self.now(), event_id))
        self.log(event_id, 'organizer', 'model', f'Agent model set to {provider}' + (f' / {config["model"]}' if config['model'] else ''),
                 {'organizer': organizer_id})
        return self.organizer_view(event_id)['model']

    def model_config(self, event: dict) -> ModelConfig:
        model = event['model']
        return ModelConfig(provider=model.get('provider', 'offline'), model=model.get('model', ''), base_url=model.get('base_url', ''),
                           api_key=self.box.decrypt(event['model_key']) if event.get('model_key') else '')

    def test_model(self, event_id: str) -> dict:
        event = self.event(event_id)
        config = self.model_config(event)
        if config.provider == 'offline':
            return {'ok': True, 'model': 'offline', 'note': 'Built-in rules need no model.'}
        result = agent_tasks.probe(config, self.model_factory, event)
        self.log(event_id, 'organizer', 'model', 'Model connection test ' + ('passed' if result['ok'] else f'failed: {result.get("error")}'),
                 level='info' if result['ok'] else 'warn')
        return result

    def set_resources(self, event_id: str, resources: list, organizer_id: str) -> list[dict]:
        event = self.event(event_id)
        if not isinstance(resources, list) or len(resources) > 30:
            raise HackathonError('Up to 30 resources', 422)
        existing = {r['id']: r for r in self.store.all('SELECT * FROM resources WHERE event_id=?', (event_id,))}
        phases = {'join'} | {p['kind'] for p in event['schedule']}
        rows = []
        for position, raw in enumerate(resources):
            if not isinstance(raw, dict):
                raise HackathonError('Each resource must be an object', 422)
            kind = raw.get('kind', 'text')
            if kind not in {'api_key', 'link', 'text'}:
                raise HackathonError('Resource kind must be api_key, link or text', 422)
            reveal = raw.get('reveal_phase', 'join')
            if reveal not in phases:
                raise HackathonError('Reveal resources on joining or at the start of one of the event phases', 422)
            value = raw.get('value')
            if value:
                value = _text(value, 'Resource value', 1, 4000)
                if kind == 'link' and not re.match(r'^https://\S+$', value):
                    raise HackathonError('Links must start with https://', 422)
                secret = self.box.encrypt(value)
            elif raw.get('id') in existing:
                secret = existing[raw['id']]['secret']
            else:
                raise HackathonError('Give each new resource a value', 422)
            rows.append((raw.get('id') if raw.get('id') in existing else new_id('res'), event_id, _text(raw.get('label'), 'Resource label', 1, 80),
                         kind, secret, _text(raw.get('note', ''), 'Resource note', 0, 500), reveal, position, self.now()))
        with self.store.tx() as conn:
            conn.execute('DELETE FROM resources WHERE event_id=?', (event_id,))
            conn.executemany('INSERT INTO resources(id, event_id, label, kind, secret, note, reveal_phase, position, created_at) VALUES(?,?,?,?,?,?,?,?,?)', rows)
        self.log(event_id, 'organizer', 'resources', f'{len(rows)} participant resource(s) saved', {'organizer': organizer_id})
        return self.organizer_view(event_id)['resources']

    def reveal_resource(self, event_id: str, resource_id: str) -> str:
        row = self.store.one('SELECT secret FROM resources WHERE event_id=? AND id=?', (event_id, resource_id))
        if not row:
            raise HackathonError('Unknown resource', 404)
        return self.box.decrypt(row['secret'])

    def participant_resources(self, event: dict) -> list[dict]:
        rows = self.store.all('SELECT id, label, kind, secret, note, reveal_phase FROM resources WHERE event_id=? ORDER BY position', (event['id'],))
        out = []
        for row in rows:
            visible = row['reveal_phase'] == 'join' or self.phase_started(event, row['reveal_phase'])
            phase = next((p for p in event['schedule'] if p['kind'] == row['reveal_phase']), None)
            out.append({'id': row['id'], 'label': row['label'], 'kind': row['kind'], 'note': row['note'], 'available': visible,
                        'available_at': phase['start'] if phase and not visible else None,
                        'value': self.box.decrypt(row['secret']) if visible else None})
        return out

    # ------------------------------------------------------------ joining
    def _joinable(self, code: str, client: str) -> dict:
        # Count only wrong codes: a whole venue usually shares one public address, and successful joins must never be throttled.
        if hits(self.store, 'join-failed', client, 600, self.now()) >= 60:
            raise HackathonError('Too many wrong codes from this network. Wait ten minutes and try again.', 429)
        normalized = normalize_code(code)
        row = self.store.one('SELECT id FROM events WHERE join_hash=?', (self.box.digest(normalized),)) if len(normalized) >= 8 else None
        if not row:
            allow(self.store, 'join-failed', client, 60, 600, self.now())
            raise HackathonError('No event matches that code. Check it with the organizers.', 404)
        event = self.event(row['id'])
        if event['status'] == 'draft':
            raise HackathonError('This event has not opened yet.', 403)
        if event['status'] in {'ended', 'archived'} or self.now() >= event['ends_at']:
            raise HackathonError('This event has ended.', 403)
        return event

    def check_code(self, code: str, client: str) -> dict:
        event = self._joinable(code, client)
        card = self.public_event(event)
        card['joining_open'] = bool(event['join_open']) and not (event['join_expires'] and self.now() > event['join_expires'])
        return card

    def join(self, code: str, client: str, name: str, email: str, level: str, goals: str, track_pref: str) -> tuple[dict, str, str]:
        event = self._joinable(code, client)
        if not event['join_open'] or (event['join_expires'] and self.now() > event['join_expires']):
            raise HackathonError('Joining is closed for this event. Ask the organizers.', 403)
        name = _text(name, 'Name', 1, 60)
        email = _text(email, 'Email', 0, 200)
        if email and not EMAIL.match(email):
            raise HackathonError('Enter a valid email address, or leave it empty', 422)
        if event['settings']['require_email'] and not email:
            raise HackathonError('This event asks for your email address', 422)
        if level not in LEVELS:
            raise HackathonError('Choose your experience level', 422)
        if track_pref and track_pref not in {t['id'] for t in event['tracks']}:
            track_pref = ''
        resume = random_code(groups=2)
        participant_id = new_id('p')
        now = self.now()
        with self.store.tx() as conn:
            count = conn.execute('SELECT COUNT(*) FROM participants WHERE event_id=? AND removed=0', (event['id'],)).fetchone()[0]
            if event['max_participants'] and count >= event['max_participants']:
                raise HackathonError('This event is full. Ask the organizers about a spot.', 403)
            conn.execute('INSERT INTO participants(id, event_id, name, email, level, goals, track_pref, resume_hash, resume_secret, joined_at, last_seen) '
                         'VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                         (participant_id, event['id'], name, email, level, _text(goals, 'Goals', 0, 500), track_pref,
                          self.box.digest(normalize_code(resume)), self.box.encrypt(resume), now, now))
        self.log(event['id'], 'system', 'join', f'{name} joined ({level})')
        token = self._session('participant', participant_id, event['id'], PARTICIPANT_SESSION)
        return self.store.one('SELECT * FROM participants WHERE id=?', (participant_id,)), token, resume

    def resume(self, code: str, resume_code: str, client: str) -> tuple[dict, str]:
        event = self._joinable(code, client)
        participant = self.store.one('SELECT * FROM participants WHERE event_id=? AND resume_hash=? AND removed=0',
                                     (event['id'], self.box.digest(normalize_code(resume_code))))
        if not participant:
            raise HackathonError('That personal code does not match anyone in this event.', 404)
        return participant, self._session('participant', participant['id'], event['id'], PARTICIPANT_SESSION)

    def me(self, participant: dict) -> dict:
        event = self.event(participant['event_id'])
        modules = self.event_modules(event)
        progress = {row['module_id']: row for row in self.store.all('SELECT * FROM progress WHERE participant_id=?', (participant['id'],))}
        plan = plan_for(participant['level'], modules)
        for item in plan:
            item['status'] = progress.get(item['id'], {}).get('status', 'not_started')
        return {'participant': {k: participant[k] for k in ('id', 'name', 'email', 'level', 'goals', 'track_pref', 'team_id', 'joined_at')}
                | {'resume_code': self.box.decrypt(participant['resume_secret'])},
                'event': self.public_event(event), 'plan': plan, 'resources': self.participant_resources(event),
                'team': self.team_view(participant, event) if event['features']['teams'] else None}

    def update_profile(self, participant: dict, changes: dict) -> None:
        updates = {}
        if 'name' in changes:
            updates['name'] = _text(changes['name'], 'Name', 1, 60)
        if 'level' in changes:
            if changes['level'] not in LEVELS:
                raise HackathonError('Unknown level', 422)
            updates['level'] = changes['level']
        if 'goals' in changes:
            updates['goals'] = _text(changes['goals'], 'Goals', 0, 500)
        if 'track_pref' in changes:
            event = self.event(participant['event_id'])
            if changes['track_pref'] and changes['track_pref'] not in {t['id'] for t in event['tracks']}:
                raise HackathonError('Unknown track', 422)
            updates['track_pref'] = changes['track_pref']
        if updates:
            self.store.execute(f'UPDATE participants SET {", ".join(f"{k}=?" for k in updates)} WHERE id=?', (*updates.values(), participant['id']))

    def remove_participant(self, event_id: str, participant_id: str, organizer_id: str) -> None:
        with self.store.tx() as conn:
            if not conn.execute('UPDATE participants SET removed=1, team_id=NULL WHERE id=? AND event_id=?', (participant_id, event_id)).rowcount:
                raise HackathonError('Unknown participant', 404)
            conn.execute("DELETE FROM sessions WHERE kind='participant' AND subject_id=?", (participant_id,))
        self.log(event_id, 'organizer', 'participant', 'Participant removed', {'participant': participant_id, 'organizer': organizer_id})

    # ------------------------------------------------------------ lessons and checkpoints
    def event_modules(self, event: dict) -> list[Module]:
        modules = []
        for module_id in event['modules']:
            try:
                modules.append(self.library.get(module_id))
            except KeyError:
                continue  # a custom module deleted after the event was set up
        return modules

    def _event_module(self, event: dict, module_id: str) -> Module:
        if module_id not in event['modules']:
            raise HackathonError('That lesson is not part of this event', 404)
        try:
            return self.library.get(module_id)
        except KeyError:
            raise HackathonError('That lesson is no longer available', 404) from None

    def module_view(self, participant: dict, module_id: str) -> dict:
        event = self.event(participant['event_id'])
        module = self._event_module(event, module_id)
        progress = self.store.one('SELECT * FROM progress WHERE participant_id=? AND module_id=?', (participant['id'], module_id))
        attempts = self.store.all('SELECT id, checkpoint_id, answer, status, feedback, created_at FROM attempts WHERE participant_id=? AND module_id=? '
                                  'ORDER BY id', (participant['id'], module_id))
        state: dict[str, dict] = {}
        for attempt in attempts:
            item = state.setdefault(attempt['checkpoint_id'], {'attempts': 0, 'status': 'open', 'last': None})
            item['attempts'] += 1
            item['last'] = attempt
            if attempt['status'] == 'passed' or item['status'] != 'passed':
                item['status'] = attempt['status']
        return {'module': module.public(), 'progress': progress or {'status': 'not_started', 'section': 0}, 'checkpoints': state}

    def set_progress(self, participant: dict, module_id: str, section: int) -> dict:
        event = self.event(participant['event_id'])
        module = self._event_module(event, module_id)
        section = max(0, min(int(section), len(module.sections)-1))
        now = self.now()
        with self.store.tx() as conn:
            conn.execute("INSERT INTO progress(participant_id, module_id, status, section, started_at, updated_at) VALUES(?,?,'in_progress',?,?,?) "
                         "ON CONFLICT(participant_id, module_id) DO UPDATE SET section=excluded.section, updated_at=excluded.updated_at, "
                         "status=CASE WHEN status='not_started' THEN 'in_progress' ELSE status END", (participant['id'], module_id, section, now, now))
        if not module.checkpoints and section == len(module.sections)-1:
            self._complete(participant, event, module)
        return self.module_view(participant, module_id)['progress']

    def _complete(self, participant: dict, event: dict, module: Module) -> None:
        with self.store.tx() as conn:
            changed = conn.execute("UPDATE progress SET status='completed', completed_at=? WHERE participant_id=? AND module_id=? AND status!='completed'",
                                   (self.now(), participant['id'], module.id)).rowcount
        if changed:
            self.log(event['id'], 'system', 'progress', f'{participant["name"]} completed {module.title}')

    def submit_checkpoint(self, participant: dict, module_id: str, checkpoint_id: str, answer: str) -> dict:
        event = self.event(participant['event_id'])
        self._require_open(event)
        module = self._event_module(event, module_id)
        try:
            checkpoint = module.checkpoint(checkpoint_id)
        except KeyError:
            raise HackathonError('Unknown checkpoint', 404) from None
        answer = _text(answer, 'Answer', 1, 3000)
        if not allow(self.store, 'attempt', participant['id'], 60, 3600, self.now()):
            raise HackathonError('That is a lot of attempts. Take a short break, or ask the tutor for help.', 429)
        if self.store.scalar("SELECT 1 FROM attempts WHERE participant_id=? AND module_id=? AND checkpoint_id=? AND status='pending'",
                             (participant['id'], module_id, checkpoint_id)):
            raise HackathonError('Your previous answer is still being checked.', 409)
        self.set_progress(participant, module_id, checkpoint.section-1)
        now = self.now()
        with self.store.tx() as conn:
            attempt_id = conn.execute("INSERT INTO attempts(event_id, participant_id, module_id, checkpoint_id, answer, status, created_at) "
                                      "VALUES(?,?,?,?,?,'pending',?)", (event['id'], participant['id'], module_id, checkpoint_id, answer, now)).lastrowid
        if checkpoint.kind == 'choice':
            self.grade_attempt(attempt_id)
        else:
            self.enqueue('grade', event['id'], {'attempt_id': attempt_id}, priority=8)
        return self.store.one('SELECT id, checkpoint_id, status, feedback FROM attempts WHERE id=?', (attempt_id,))

    def grade_attempt(self, attempt_id: int) -> None:
        attempt = self.store.one('SELECT * FROM attempts WHERE id=?', (attempt_id,))
        if not attempt or attempt['status'] != 'pending':
            return
        participant = self.store.one('SELECT * FROM participants WHERE id=?', (attempt['participant_id'],))
        event = self.event(attempt['event_id'])
        module = self.library.get(attempt['module_id'])
        checkpoint = module.checkpoint(attempt['checkpoint_id'])
        notes, _, _ = learning.notes_for(self.store, module.id)
        result, source = agent_tasks.grade(agent_tasks.Brain(self, event, self.model_factory), module, checkpoint, attempt['answer'],
                                           participant['level'], notes)
        self.store.execute('UPDATE attempts SET status=?, feedback=?, graded_by=?, graded_at=? WHERE id=?',
                           ('passed' if result['passed'] else 'failed', result['feedback'], source, self.now(), attempt_id))
        passed = {row['checkpoint_id'] for row in self.store.all("SELECT DISTINCT checkpoint_id FROM attempts WHERE participant_id=? AND module_id=? "
                                                                 "AND status='passed'", (participant['id'], module.id))}
        if passed >= {c.id for c in module.checkpoints}:
            self._complete(participant, event, module)
        elif not result['passed']:
            failures = self.store.scalar("SELECT COUNT(*) FROM attempts WHERE participant_id=? AND module_id=? AND checkpoint_id=? AND status='failed'",
                                         (participant['id'], module.id, checkpoint.id), 0)
            if failures >= 2 and self.now() - participant['last_nudge'] > 600:
                # The agent notices repeated misses and offers a hint without being asked.
                self.store.execute('UPDATE participants SET last_nudge=? WHERE id=?', (self.now(), participant['id']))
                self.enqueue('tutor', event['id'], {'participant_id': participant['id'], 'mode': 'hint', 'module_id': module.id,
                                                    'checkpoint_id': checkpoint.id}, dedupe=f'tutor:{participant["id"]}', priority=9)

    def _require_open(self, event: dict) -> None:
        if event['status'] == 'archived' or (event['status'] == 'ended' and not event['settings']['tutor_after_end']):
            raise HackathonError('This event has ended; lessons are read-only now.', 403)

    # ------------------------------------------------------------ tutor
    def tutor_messages(self, participant: dict, after: int = 0, limit: int = 100) -> dict:
        rows = self.store.all('SELECT id, role, module_id, section, body, source, rating, created_at FROM messages WHERE participant_id=? AND id>? '
                              'ORDER BY id DESC LIMIT ?', (participant['id'], after, limit))
        return {'messages': list(reversed(rows)), 'pending': self.tutor_pending(participant['id'])}

    def tutor_pending(self, participant_id: str) -> bool:
        return bool(self.store.scalar("SELECT 1 FROM jobs WHERE dedupe=? AND status IN ('queued','running')", (f'tutor:{participant_id}',)))

    def tutor_send(self, participant: dict, mode: str, text: str, module_id: str, section: int) -> dict:
        event = self.event(participant['event_id'])
        self._require_open(event)
        if mode not in ('ask', 'explain', 'welcome'):
            raise HackathonError('Unknown tutor request', 422)
        if module_id:
            module = self._event_module(event, module_id)
            section = max(0, min(int(section or 0), len(module.sections)-1))
        else:
            module, section = None, -1
        text = _text(text, 'Message', 1 if mode == 'ask' else 0, 4000)
        hour_ago = self.now() - 3600
        sent = self.store.scalar("SELECT COUNT(*) FROM messages WHERE participant_id=? AND role='learner' AND created_at>?", (participant['id'], hour_ago), 0)
        if sent >= event['settings']['participant_messages_per_hour']:
            raise HackathonError('You have sent a lot of messages this hour. Keep reading the lesson and try again in a little while.', 429)
        if mode == 'explain' and module:
            text = f'Explain “{module.sections[section].title}”' + (f': {text}' if text else '')
        message = None
        if mode != 'welcome':
            with self.store.tx() as conn:
                message_id = conn.execute('INSERT INTO messages(event_id, participant_id, role, module_id, section, body, source, created_at) '
                                          "VALUES(?,?,'learner',?,?,?,?,?)", (event['id'], participant['id'], module_id or '', section, text, mode,
                                                                              self.now())).lastrowid
            message = self.store.one('SELECT id, role, module_id, section, body, source, rating, created_at FROM messages WHERE id=?', (message_id,))
        elif self.store.scalar("SELECT 1 FROM messages WHERE participant_id=? AND module_id=? AND role='tutor'", (participant['id'], module_id)):
            return {'message': None, 'pending': self.tutor_pending(participant['id'])}
        self.enqueue('tutor', event['id'], {'participant_id': participant['id'], 'mode': mode, 'module_id': module_id or '', 'section': section},
                     dedupe=f'tutor:{participant["id"]}', priority=10)
        return {'message': message, 'pending': True}

    def tutor_respond(self, payload: dict) -> None:
        participant = self.store.one('SELECT * FROM participants WHERE id=? AND removed=0', (payload['participant_id'],))
        if not participant:
            return
        event = self.event(participant['event_id'])
        last_tutor = self.store.scalar("SELECT MAX(id) FROM messages WHERE participant_id=? AND role='tutor'", (participant['id'],), 0)
        unanswered = self.store.all("SELECT * FROM messages WHERE participant_id=? AND role='learner' AND id>? ORDER BY id", (participant['id'], last_tutor))
        if unanswered:
            latest = unanswered[-1]
            mode, module_id, section = latest['source'] or 'ask', latest['module_id'], latest['section']
            text = '\n\n'.join(m['body'] for m in unanswered)
        else:
            mode, module_id, section, text = payload.get('mode', 'welcome'), payload.get('module_id', ''), payload.get('section', 0), ''
            if mode == 'ask':
                return
        module = None
        if module_id:
            try:
                module = self.library.get(module_id)
            except KeyError:
                module = None
        failed = None
        if mode == 'hint' and module and payload.get('checkpoint_id'):
            checkpoint = module.checkpoint(payload['checkpoint_id'])
            failed = {'id': checkpoint.id, 'question': checkpoint.question,
                      'untrusted_last_answer': self.store.scalar('SELECT answer FROM attempts WHERE participant_id=? AND checkpoint_id=? AND module_id=? '
                                                                 'ORDER BY id DESC LIMIT 1', (participant['id'], checkpoint.id, module.id), '')[:1000]}
            section = checkpoint.section - 1
        status: dict[str, str] = {}
        if module:
            for row in self.store.all('SELECT checkpoint_id, status FROM attempts WHERE participant_id=? AND module_id=? ORDER BY id',
                                      (participant['id'], module.id)):
                if status.get(row['checkpoint_id']) != 'passed':
                    status[row['checkpoint_id']] = row['status']
        notes, module_version, general_version = learning.notes_for(self.store, module.id if module else None)
        cutoff = unanswered[0]['id'] if unanswered else 1 << 62
        history = self.store.all('SELECT role, body FROM messages WHERE participant_id=? AND id<? ORDER BY id DESC LIMIT 12',
                                 (participant['id'], cutoff))[::-1]
        context = {'mode': mode, 'phase': self.phase_kind(event), 'module': module, 'section': section if section is not None else 0,
                   'learner': {'name': participant['name'], 'level': participant['level'], 'goals': participant['goals'],
                               'notes': loads(participant['notes'], [])},
                   'notes': notes, 'history': history, 'message': text,
                   'checkpoint_status': status, 'failed_checkpoint': failed, 'modules': self.event_modules(event)}
        result, source = agent_tasks.tutor_reply(agent_tasks.Brain(self, event, self.model_factory), context)
        with self.store.tx() as conn:
            conn.execute('INSERT INTO messages(event_id, participant_id, role, module_id, section, body, source, module_version, general_version, created_at) '
                         "VALUES(?,?,'tutor',?,?,?,?,?,?,?)", (event['id'], participant['id'], module_id or '', section if section is not None else -1,
                                                               result['reply'], source, module_version, general_version, self.now()))
            if result['learner_level'] in LEVELS and result['learner_level'] != participant['level']:
                conn.execute('UPDATE participants SET level=? WHERE id=?', (result['learner_level'], participant['id']))
            if result['learner_note']:
                notes_list = (loads(participant['notes'], []) + [result['learner_note']])[-10:]
                conn.execute('UPDATE participants SET notes=? WHERE id=?', (dumps(notes_list), participant['id']))
        if result['learner_level'] in LEVELS and result['learner_level'] != participant['level']:
            self.log(event['id'], 'agent', 'tutor', f'Adjusted {participant["name"]}\'s level to {result["learner_level"]}')
        if result['escalate']:
            self._question(event, participant, f'{result["escalate"]}\n\n(from the tutor chat)', status='escalated',
                           answer='The tutor passed this to the organizers.', answered_by='agent')
            self.alert(event['id'], f'escalation:{participant["id"]}', f'The tutor escalated a question from {participant["name"]}', throttle=60)

    def rate_message(self, participant: dict, message_id: int, rating: int, comment: str) -> None:
        message = self.store.one("SELECT * FROM messages WHERE id=? AND participant_id=? AND role='tutor'", (message_id, participant['id']))
        if not message:
            raise HackathonError('Unknown message', 404)
        if rating not in (-1, 1):
            raise HackathonError('Rate a reply with thumbs up (1) or down (-1)', 422)
        self.store.execute('UPDATE messages SET rating=? WHERE id=?', (rating, message_id))
        self.feedback(participant, 'message', str(message_id), rating, comment, scope=message['module_id'] or 'general')

    # ------------------------------------------------------------ questions and announcements
    def _question(self, event: dict, participant: dict | None, body: str, status: str = 'pending', answer: str = '', answered_by: str = '') -> int:
        with self.store.tx() as conn:
            return conn.execute('INSERT INTO questions(event_id, participant_id, body, status, answer, answered_by, created_at) VALUES(?,?,?,?,?,?,?)',
                                (event['id'], participant['id'] if participant else None, body, status, answer, answered_by, self.now())).lastrowid

    def ask(self, participant: dict, text: str) -> dict:
        event = self.event(participant['event_id'])
        text = _text(text, 'Question', 3, 3000)
        if not allow(self.store, 'question', participant['id'], 20, 3600, self.now()):
            raise HackathonError('You have asked a lot of questions this hour; please wait a little.', 429)
        question_id = self._question(event, participant, text)
        self.enqueue('answer', event['id'], {'question_id': question_id}, priority=7)
        return self.store.one('SELECT * FROM questions WHERE id=?', (question_id,))

    def answer_question(self, question_id: int) -> None:
        question = self.store.one('SELECT * FROM questions WHERE id=?', (question_id,))
        if not question or question['status'] != 'pending':
            return
        event = self.event(question['event_id'])
        result, source = agent_tasks.answer_question(agent_tasks.Brain(self, event, self.model_factory), question['body'], self.facts(event),
                                                     self.event_modules(event))
        status = 'escalated' if result['needs_organizer'] else 'answered'
        self.store.execute('UPDATE questions SET status=?, answer=?, answered_by=?, answered_at=? WHERE id=? AND status=?',
                           (status, result['answer'], 'agent', self.now(), question_id, 'pending'))
        if status == 'escalated':
            self.alert(event['id'], f'question:{question_id}', f'A participant question needs an organizer: {question["body"][:120]}', throttle=1)

    def organizer_answer(self, event_id: str, question_id: int, answer: str, public: bool, organizer_id: str) -> dict:
        answer = _text(answer, 'Answer', 1, 5000)
        if not self.store.execute("UPDATE questions SET status='answered', answer=?, answered_by='organizer', public=?, answered_at=? "
                                  'WHERE id=? AND event_id=?', (answer, int(public), self.now(), question_id, event_id)).rowcount:
            raise HackathonError('Unknown question', 404)
        self.log(event_id, 'organizer', 'question', 'Answered a question' + (' and added it to the FAQ' if public else ''), {'organizer': organizer_id})
        return self.store.one('SELECT * FROM questions WHERE id=?', (question_id,))

    def close_question(self, event_id: str, question_id: int) -> None:
        self.store.execute("UPDATE questions SET status='closed' WHERE id=? AND event_id=?", (question_id, event_id))

    def questions_for(self, participant: dict) -> dict:
        mine = self.store.all('SELECT id, body, status, answer, answered_by, created_at, answered_at FROM questions WHERE participant_id=? '
                              'ORDER BY id DESC LIMIT 100', (participant['id'],))
        faq = self.store.all("SELECT id, body, answer, answered_at FROM questions WHERE event_id=? AND public=1 AND answer != '' "
                             'ORDER BY answered_at DESC LIMIT 100', (participant['event_id'],))
        return {'mine': mine, 'faq': faq}

    def announce(self, event_id: str, title: str, body: str, author: str) -> dict:
        title = _text(title, 'Title', 1, 120)
        body = _text(body, 'Announcement', 1, 5000)
        with self.store.tx() as conn:
            announcement_id = conn.execute('INSERT INTO announcements(event_id, title, body, author, created_at) VALUES(?,?,?,?,?)',
                                           (event_id, title, body, author, self.now())).lastrowid
        if author != 'agent':
            self.log(event_id, 'organizer', 'announcement', f'Posted: {title}')
        return self.store.one('SELECT * FROM announcements WHERE id=?', (announcement_id,))

    def announcements(self, event_id: str, after: int = 0) -> list[dict]:
        return self.store.all('SELECT * FROM announcements WHERE event_id=? AND id>? ORDER BY id DESC LIMIT 100', (event_id, after))

    def delete_announcement(self, event_id: str, announcement_id: int) -> None:
        row = self.store.one('SELECT title FROM announcements WHERE id=? AND event_id=?', (announcement_id, event_id))
        if not row:
            raise HackathonError('Announcement not found', 404)
        self.store.execute('DELETE FROM announcements WHERE id=?', (announcement_id,))
        self.log(event_id, 'organizer', 'announcement', f'Deleted: {row["title"]}')

    # ------------------------------------------------------------ feedback
    def feedback(self, participant: dict, target_type: str, target_id: str, rating: int, comment: str, scope: str | None = None) -> None:
        event = self.event(participant['event_id'])
        comment = _text(comment, 'Comment', 0, 2000)
        if target_type in {'message', 'answer'}:
            if rating not in (-1, 1):
                raise HackathonError('Rate with thumbs up or down', 422)
        elif target_type in {'module', 'event'}:
            if not isinstance(rating, int) or not 1 <= rating <= 5:
                raise HackathonError('Rate from 1 to 5', 422)
        else:
            raise HackathonError('Unknown feedback type', 422)
        if target_type == 'module':
            self._event_module(event, target_id)
            scope = target_id
        elif target_type == 'event':
            target_id, scope = event['id'], 'general'
        elif target_type == 'answer':
            if not self.store.scalar("SELECT 1 FROM questions WHERE id=? AND participant_id=? AND answered_by='agent'", (target_id, participant['id'])):
                raise HackathonError('Unknown answer', 404)
            scope = 'general'
        processed = 0 if event['settings']['learning'] else 1
        self.store.execute('INSERT INTO feedback(event_id, participant_id, target_type, target_id, scope, rating, comment, created_at, processed) '
                           'VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(participant_id, target_type, target_id) WHERE target_id != \'\' '
                           'DO UPDATE SET rating=excluded.rating, comment=excluded.comment, created_at=excluded.created_at, processed=excluded.processed',
                           (event['id'], participant['id'], target_type, str(target_id), scope, rating, comment, self.now(), processed))
        if processed == 0 and scope in learning.due_scopes(self.store):
            self.enqueue('reflect', event['id'], {'event_id': event['id'], 'scope': scope, 'reason': 'feedback'}, dedupe=f'reflect:{scope}',
                         priority=2, delay=30)

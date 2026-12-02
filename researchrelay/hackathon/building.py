"""Teams, check-ins, submissions, judging and results (hackathon and build-sprint events)."""
from __future__ import annotations

import math
import re
import secrets
from typing import TYPE_CHECKING

import httpx

from . import agent as agent_tasks
from .curriculum import LEVELS
from .security import CODE_ALPHABET
from .store import dumps, loads, new_id

if TYPE_CHECKING:
    from .service import Hackathon

ADJECTIVES = ['Agile', 'Bright', 'Curious', 'Daring', 'Eager', 'Fearless', 'Gentle', 'Humble', 'Ingenious', 'Jolly', 'Keen', 'Lucid',
              'Mighty', 'Nimble', 'Open', 'Patient', 'Quick', 'Radiant', 'Steady', 'Tidy', 'Upbeat', 'Vivid', 'Witty', 'Zesty']
NOUNS = ['Agents', 'Bytes', 'Comets', 'Dolphins', 'Engines', 'Foxes', 'Gears', 'Herons', 'Islands', 'Kites', 'Lanterns', 'Meteors',
         'Nodes', 'Otters', 'Pilots', 'Quarks', 'Rockets', 'Sparrows', 'Tigers', 'Voyagers', 'Wizards', 'Yaks', 'Zebras']
GITHUB_REPO = re.compile(r'^https://github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100})/?$')


def fetch_github_readme(url: str, timeout: float = 15.0) -> str:
    """A public repository's README (at most 200 KB), or '' if it cannot be fetched. Code is never run."""
    match = GITHUB_REPO.match(url.removesuffix('.git'))
    if not match:
        return ''
    try:
        with httpx.Client(timeout=timeout, trust_env=False, follow_redirects=True) as client:
            response = client.get(f'https://api.github.com/repos/{match[1]}/{match[2]}/readme',
                                  headers={'Accept': 'application/vnd.github.raw', 'User-Agent': 'researchrelay-hackathon'})
        if response.status_code != 200:
            return ''
        return response.content[:200_000].decode('utf-8', errors='replace')
    except httpx.HTTPError:
        return ''


class BuildingMixin:
    # ------------------------------------------------------------ teams
    def _team_code(self: 'Hackathon') -> str:
        return ''.join(secrets.choice(CODE_ALPHABET) for _ in range(6))

    def _team_name(self: 'Hackathon', conn, event_id: str) -> str:
        for _ in range(50):
            name = f'{secrets.choice(ADJECTIVES)} {secrets.choice(NOUNS)}'
            if not conn.execute('SELECT 1 FROM teams WHERE event_id=? AND name=?', (event_id, name)).fetchone():
                return name
        return f'Team {secrets.token_hex(2).upper()}'

    def _require_teams(self: 'Hackathon', event: dict) -> None:
        if not event['features']['teams']:
            from .service import HackathonError
            raise HackathonError('This event has no teams', 404)

    def team_view(self: 'Hackathon', participant: dict, event: dict) -> dict | None:
        team_id = self.store.scalar('SELECT team_id FROM participants WHERE id=?', (participant['id'],))
        if not team_id:
            return None
        team = self.store.one('SELECT * FROM teams WHERE id=?', (team_id,))
        if not team:
            return None
        members = self.store.all('SELECT id, name, level FROM participants WHERE team_id=? AND removed=0 ORDER BY joined_at', (team_id,))
        checkins = self.store.all('SELECT id, round, participant_id, body, reply, status, created_at, replied_at FROM checkins WHERE team_id=? '
                                  'ORDER BY id DESC LIMIT 20', (team_id,))
        submission = self.store.one('SELECT id, title, repo_url, demo_url, summary, submitted_at, status FROM submissions WHERE team_id=?', (team_id,))
        track = next((t for t in event['tracks'] if t['id'] == team['track_id']), None)
        return {'id': team['id'], 'name': team['name'], 'code': team['code'], 'track': track, 'members': members,
                'checkins': checkins, 'submission': submission, 'round': self.current_round(event),
                'can_submit': self.phase_kind(event) == 'building'}

    def create_team(self: 'Hackathon', participant: dict, name: str, track_id: str) -> dict:
        from .service import HackathonError, _text
        event = self.event(participant['event_id'])
        self._require_teams(event)
        if self.phase_started(event, 'judging'):
            raise HackathonError('Teams are fixed once judging starts', 409)
        if track_id not in {t['id'] for t in event['tracks']}:
            raise HackathonError('Choose a track', 422)
        name = _text(name, 'Team name', 0, 40)
        with self.store.tx() as conn:
            if conn.execute('SELECT team_id FROM participants WHERE id=?', (participant['id'],)).fetchone()[0]:
                raise HackathonError('Leave your current team first', 409)
            name = name or self._team_name(conn, event['id'])
            if conn.execute('SELECT 1 FROM teams WHERE event_id=? AND name=?', (event['id'], name)).fetchone():
                raise HackathonError('Another team already has that name', 409)
            team_id = new_id('team')
            conn.execute('INSERT INTO teams(id, event_id, name, track_id, code, formed_by, created_at) VALUES(?,?,?,?,?,?,?)',
                         (team_id, event['id'], name, track_id, self._team_code(), 'participant', self.now()))
            conn.execute('UPDATE participants SET team_id=? WHERE id=?', (team_id, participant['id']))
        self.log(event['id'], 'system', 'team', f'{participant["name"]} created team {name}')
        return self.team_view(participant, event)

    def join_team(self: 'Hackathon', participant: dict, code: str) -> dict:
        from .service import HackathonError
        event = self.event(participant['event_id'])
        self._require_teams(event)
        if self.phase_started(event, 'judging'):
            raise HackathonError('Teams are fixed once judging starts', 409)
        with self.store.tx() as conn:
            team = conn.execute('SELECT * FROM teams WHERE event_id=? AND code=?', (event['id'], re.sub(r'[^A-Z0-9]', '', code.upper()))).fetchone()
            if not team:
                raise HackathonError('No team has that code', 404)
            if conn.execute('SELECT team_id FROM participants WHERE id=?', (participant['id'],)).fetchone()[0]:
                raise HackathonError('Leave your current team first', 409)
            size = conn.execute('SELECT COUNT(*) FROM participants WHERE team_id=? AND removed=0', (team['id'],)).fetchone()[0]
            if size >= event['settings']['team_max']:
                raise HackathonError('That team is full', 409)
            conn.execute('UPDATE participants SET team_id=? WHERE id=?', (team['id'], participant['id']))
        return self.team_view(participant, event)

    def leave_team(self: 'Hackathon', participant: dict) -> None:
        from .service import HackathonError
        event = self.event(participant['event_id'])
        if self.phase_started(event, 'judging'):
            raise HackathonError('Teams are fixed once judging starts', 409)
        with self.store.tx() as conn:
            team_id = conn.execute('SELECT team_id FROM participants WHERE id=?', (participant['id'],)).fetchone()[0]
            conn.execute('UPDATE participants SET team_id=NULL WHERE id=?', (participant['id'],))
            if team_id and not conn.execute('SELECT 1 FROM participants WHERE team_id=? AND removed=0', (team_id,)).fetchone() \
                    and not conn.execute('SELECT 1 FROM submissions WHERE team_id=?', (team_id,)).fetchone():
                conn.execute('DELETE FROM teams WHERE id=?', (team_id,))

    def move_participant(self: 'Hackathon', event_id: str, participant_id: str, team_id: str | None, organizer_id: str) -> None:
        from .service import HackathonError
        with self.store.tx() as conn:
            if team_id and not conn.execute('SELECT 1 FROM teams WHERE id=? AND event_id=?', (team_id, event_id)).fetchone():
                raise HackathonError('Unknown team', 404)
            if not conn.execute('UPDATE participants SET team_id=? WHERE id=? AND event_id=?', (team_id, participant_id, event_id)).rowcount:
                raise HackathonError('Unknown participant', 404)
        self.log(event_id, 'organizer', 'team', 'Moved a participant', {'participant': participant_id, 'team': team_id, 'organizer': organizer_id})

    def form_teams(self: 'Hackathon', event: dict) -> list[dict]:
        """Place everyone without a team: grouped by preferred track, levels spread across teams."""
        settings = event['settings']
        tracks = [t['id'] for t in event['tracks']] or ['']
        rank = {level: index for index, level in enumerate(LEVELS)}
        formed = []
        with self.store.tx() as conn:
            loose = [dict(r) for r in conn.execute('SELECT id, level, track_pref, joined_at FROM participants WHERE event_id=? AND removed=0 '
                                                   'AND team_id IS NULL ORDER BY joined_at', (event['id'],)).fetchall()]
            groups: dict[str, list[dict]] = {}
            for person in loose:
                track = person['track_pref'] if person['track_pref'] in tracks else min(tracks, key=lambda t: len(groups.get(t, [])))
                groups.setdefault(track, []).append(person)
            for track, people in groups.items():
                people.sort(key=lambda p: (-rank.get(p['level'], 0), p['joined_at']))
                if len(people) < settings['team_min']:
                    # Too few for a team of their own: join existing teams on the track that have room.
                    open_teams = conn.execute('SELECT t.id, COUNT(p.id) AS size FROM teams t LEFT JOIN participants p ON p.team_id=t.id AND p.removed=0 '
                                              'WHERE t.event_id=? AND t.track_id=? GROUP BY t.id HAVING size < ? ORDER BY size',
                                              (event['id'], track, settings['team_max'])).fetchall()
                    for person, team in zip(people, open_teams):
                        conn.execute('UPDATE participants SET team_id=? WHERE id=?', (team['id'], person['id']))
                    people = people[len(open_teams):]
                    if not people:
                        continue
                count = max(1, math.ceil(len(people) / settings['team_max']))
                teams = []
                for _ in range(count):
                    team_id = new_id('team')
                    name = self._team_name(conn, event['id'])
                    conn.execute("INSERT INTO teams(id, event_id, name, track_id, code, formed_by, created_at) VALUES(?,?,?,?,?,'agent',?)",
                                 (team_id, event['id'], name, track, self._team_code(), self.now()))
                    teams.append({'id': team_id, 'name': name, 'track': track, 'members': []})
                for index, person in enumerate(people):  # round-robin spreads levels evenly
                    team = teams[index % count]
                    conn.execute('UPDATE participants SET team_id=? WHERE id=?', (team['id'], person['id']))
                    team['members'].append(person['id'])
                formed += teams
        if formed or loose:
            self.log(event['id'], 'agent', 'team', f'Placed {len(loose)} participant(s) without a team; formed {len(formed)} new team(s)')
        return formed

    # ------------------------------------------------------------ check-ins
    def current_round(self: 'Hackathon', event: dict) -> int:
        keys = [row['key'] for row in self.store.all("SELECT key FROM milestones WHERE event_id=? AND key LIKE 'checkin:%' AND status='done'",
                                                     (event['id'],))]
        return max((int(key.split(':')[1]) for key in keys), default=0)

    def checkin(self: 'Hackathon', participant: dict, text: str) -> dict:
        from .service import HackathonError, _text
        event = self.event(participant['event_id'])
        self._require_teams(event)
        if self.phase_kind(event) != 'building':
            raise HackathonError('Check-ins are open during building', 409)
        team_id = self.store.scalar('SELECT team_id FROM participants WHERE id=?', (participant['id'],))
        if not team_id:
            raise HackathonError('Join a team first', 409)
        text = _text(text, 'Update', 10, 3000)
        if self.store.scalar('SELECT 1 FROM checkins WHERE team_id=? AND created_at>?', (team_id, self.now()-300)) is not None:
            raise HackathonError('Your team checked in a few minutes ago. Give it a little longer.', 429)
        with self.store.tx() as conn:
            checkin_id = conn.execute('INSERT INTO checkins(event_id, team_id, round, participant_id, body, created_at) VALUES(?,?,?,?,?,?)',
                                      (event['id'], team_id, self.current_round(event), participant['id'], text, self.now())).lastrowid
        self.enqueue('checkin', event['id'], {'checkin_id': checkin_id}, priority=6)
        return self.store.one('SELECT * FROM checkins WHERE id=?', (checkin_id,))

    def reply_checkin(self: 'Hackathon', checkin_id: int) -> None:
        checkin = self.store.one('SELECT * FROM checkins WHERE id=?', (checkin_id,))
        if not checkin or checkin['reply']:
            return
        event = self.event(checkin['event_id'])
        team = self.store.one('SELECT * FROM teams WHERE id=?', (checkin['team_id'],))
        track = next(({'title': t['title'], 'brief': t['brief']} for t in event['tracks'] if t['id'] == team['track_id']), None)
        building = next((p for p in event['schedule'] if p['kind'] == 'building'), None)
        minutes = max(0, int(((building['end'] if building else self.now()) - self.now()) // 60))
        time_left = f'{minutes // 60} h {minutes % 60} min' if minutes >= 60 else f'{minutes} minutes'
        history = self.store.all('SELECT body, reply FROM checkins WHERE team_id=? AND id<? ORDER BY id', (team['id'], checkin_id))
        result, _ = agent_tasks.checkin_reply(agent_tasks.Brain(self, event, self.model_factory), team, track, checkin['body'], time_left, history)
        self.store.execute('UPDATE checkins SET reply=?, status=?, replied_at=? WHERE id=?', (result['reply'], result['status'], self.now(), checkin_id))
        if result['status'] == 'blocked':
            self.alert(event['id'], f'blocked:{team["id"]}', f'Team {team["name"]} reports being blocked: {checkin["body"][:160]}', throttle=1800)

    # ------------------------------------------------------------ submissions and judging
    def submit(self: 'Hackathon', participant: dict, title: str, repo_url: str, demo_url: str, summary: str) -> dict:
        from .service import HackathonError, _text
        event = self.event(participant['event_id'])
        if not event['features']['submissions']:
            raise HackathonError('This event has no submissions', 404)
        if self.phase_kind(event) != 'building':
            raise HackathonError('Submissions are open during building only', 409)
        team_id = self.store.scalar('SELECT team_id FROM participants WHERE id=?', (participant['id'],))
        if not team_id:
            raise HackathonError('Join a team first', 409)
        title = _text(title, 'Title', 3, 120)
        summary = _text(summary, 'Summary', 20, 5000)
        repo_url, demo_url = _text(repo_url, 'Repository URL', 0, 500), _text(demo_url, 'Demo URL', 0, 500)
        for label, url in (('Repository URL', repo_url), ('Demo URL', demo_url)):
            if url and not re.match(r'^https://[^\s/]+\.[^\s]+$', url):
                raise HackathonError(f'{label} must be an https:// link', 422)
        now = self.now()
        self.store.execute('INSERT INTO submissions(id, event_id, team_id, title, repo_url, demo_url, summary, submitted_by, submitted_at, updated_at) '
                           'VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(event_id, team_id) DO UPDATE SET title=excluded.title, repo_url=excluded.repo_url, '
                           'demo_url=excluded.demo_url, summary=excluded.summary, submitted_by=excluded.submitted_by, submitted_at=excluded.submitted_at, '
                           "updated_at=excluded.updated_at, status='submitted'",
                           (new_id('sub'), event['id'], team_id, title, repo_url, demo_url, summary, participant['id'], now, now))
        self.log(event['id'], 'system', 'submission', f'{participant["name"]} submitted "{title}"')
        return self.store.one('SELECT * FROM submissions WHERE team_id=?', (team_id,))

    def start_judging(self: 'Hackathon', event: dict) -> int:
        submissions = self.store.all('SELECT id FROM submissions WHERE event_id=?', (event['id'],))
        self.store.execute("UPDATE events SET results_state='judging' WHERE id=? AND results_state IN ('none','judging')", (event['id'],))
        for submission in submissions:
            self.store.execute("UPDATE submissions SET status='reviewing' WHERE id=?", (submission['id'],))
            self.enqueue('review', event['id'], {'submission_id': submission['id']}, dedupe=f'review:{submission["id"]}', priority=4, max_attempts=4)
        self.log(event['id'], 'agent', 'judging', f'Judging started for {len(submissions)} submission(s)')
        return len(submissions)

    def review(self: 'Hackathon', submission_id: str) -> None:
        submission = self.store.one('SELECT * FROM submissions WHERE id=?', (submission_id,))
        if not submission:
            return
        event = self.event(submission['event_id'])
        team = self.store.one('SELECT * FROM teams WHERE id=?', (submission['team_id'],))
        track = next((t for t in event['tracks'] if t['id'] == team['track_id']), event['tracks'][0] if event['tracks'] else
                     {'id': 'general', 'title': 'General', 'brief': '', 'rubric': []})
        from .schedule import DEFAULT_RUBRIC
        rubric = track['rubric'] or DEFAULT_RUBRIC
        readme = ''
        if event['settings']['fetch_readme'] and submission['repo_url']:
            readme = (self.fetcher or fetch_github_readme)(submission['repo_url'])
        review, source = agent_tasks.review_submission(agent_tasks.Brain(self, event, self.model_factory), submission, track, rubric, readme)
        review['readme_fetched'] = bool(readme)
        self.store.execute("UPDATE submissions SET status='reviewed', review=?, score=?, updated_at=? WHERE id=?",
                           (dumps(review), review['total'], self.now(), submission_id))
        if review['concerns'] and source == 'model':
            self.alert(event['id'], f'review:{submission_id}', f'The judge flagged "{submission["title"]}": {review["concerns"][0]}', throttle=1)
        left = self.store.scalar("SELECT COUNT(*) FROM submissions WHERE event_id=? AND status!='reviewed'", (event['id'],), 0)
        if not left:
            moved = self.store.execute("UPDATE events SET results_state='provisional' WHERE id=? AND results_state='judging'", (event['id'],)).rowcount
            if moved:
                due = next((m['due'] for m in self.milestone_plan(event) if m['key'] == 'results'), self.now())
                self.store.execute('UPDATE events SET results_due=? WHERE id=?', (due, event['id']))
                self.log(event['id'], 'agent', 'judging', f'Provisional results are ready. They publish at {self.local(due, event["timezone"])} '
                         'unless you hold them.', level='warn')

    def override_score(self: 'Hackathon', event_id: str, submission_id: str, score: float | None, note: str, organizer_id: str) -> None:
        from .service import HackathonError, _text
        if score is not None and not 0 <= score <= 100:
            raise HackathonError('Score must be between 0 and 100', 422)
        if not self.store.execute('UPDATE submissions SET override_score=?, override_note=?, updated_at=? WHERE id=? AND event_id=?',
                                  (score, _text(note, 'Note', 0, 1000), self.now(), submission_id, event_id)).rowcount:
            raise HackathonError('Unknown submission', 404)
        self.log(event_id, 'organizer', 'judging', 'Adjusted a score', {'submission': submission_id, 'score': score, 'organizer': organizer_id})

    def set_results(self: 'Hackathon', event_id: str, action: str, organizer_id: str) -> str:
        from .service import HackathonError
        event = self.event(event_id)
        if action == 'hold':
            if event['results_state'] == 'published':
                raise HackathonError('Results are already published', 409)
            state = 'held'
        elif action == 'publish':
            state = 'published'
        elif action == 'rejudge':
            self.start_judging(event)
            return 'judging'
        else:
            raise HackathonError('Unknown action', 422)
        self.store.execute('UPDATE events SET results_state=? WHERE id=?', (state, event_id))
        if state == 'published':
            title, body = agent_tasks.ANNOUNCEMENTS['results']
            self.announce(event_id, title, body, 'agent')
        self.log(event_id, 'organizer', 'judging', f'Results {state}', {'organizer': organizer_id})
        return state

    def results(self: 'Hackathon', event: dict, team_id: str | None = None, organizer: bool = False) -> dict:
        rows = self.store.all('SELECT s.*, t.name AS team_name, t.track_id FROM submissions s JOIN teams t ON t.id=s.team_id WHERE s.event_id=?', (event['id'],))
        tracks = {t['id']: t['title'] for t in event['tracks']}
        entries = []
        for row in rows:
            review = loads(row['review'], {})
            final = row['override_score'] if row['override_score'] is not None else row['score']
            entry = {'submission_id': row['id'], 'team_id': row['team_id'], 'team': row['team_name'], 'track': tracks.get(row['track_id'], ''),
                     'title': row['title'], 'repo_url': row['repo_url'], 'demo_url': row['demo_url'], 'score': final,
                     'summary': review.get('summary', '')}
            if organizer or row['team_id'] == team_id:
                entry.update(review=review, agent_score=row['score'], override_score=row['override_score'], override_note=row['override_note'],
                             status=row['status'], description=row['summary'])
            entries.append(entry)
        entries.sort(key=lambda e: -(e['score'] if e['score'] is not None else -1))
        for rank, entry in enumerate(entries, start=1):
            entry['rank'] = rank
        return {'state': event['results_state'], 'due': event['results_due'], 'entries': entries}

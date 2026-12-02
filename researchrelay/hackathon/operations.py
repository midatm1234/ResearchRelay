"""What the agent does on the schedule, how it supervises, and what organizers see."""
from __future__ import annotations

from typing import TYPE_CHECKING

from . import agent as agent_tasks
from . import learning
from .jobs import Retry
from .schedule import EVENT_TYPES, milestones
from .store import dumps, loads

if TYPE_CHECKING:
    from .service import Hackathon


class OperationsMixin:
    def milestone_plan(self: 'Hackathon', event: dict) -> list[dict]:
        return milestones(event['schedule'], event['features'], event['settings'])

    # ------------------------------------------------------------ milestones
    def run_milestone(self: 'Hackathon', event_id: str, key: str) -> None:
        event = self.event(event_id)
        item = next((m for m in self.milestone_plan(event) if m['key'] == key), None)
        if not item:
            self._milestone_done(event_id, key, 'skipped', 'No longer in the schedule')
            return
        late = self.now() - item['due']
        stale = item['stale_after'] is not None and late > item['stale_after']
        tz = event['timezone']
        facts = self.facts(event)
        note = ''
        if item['action'] == 'phase_start':
            phase = next(p for p in event['schedule'] if p['id'] == item['phase'])
            if phase['kind'] == 'building' and event['features']['teams']:
                self.form_teams(event)
            if phase['kind'] == 'judging' and event['features']['submissions']:
                self.start_judging(event)
            if stale:
                note = f'Announcement skipped: {int(late // 60)} minutes late'
            else:
                post, _ = agent_tasks.announce(agent_tasks.Brain(self, event, self.model_factory), phase['kind'], facts,
                                               {'phase': phase['title'], 'end_local': self.local(phase['end'], tz)})
                self.announce(event_id, post['title'], post['body'], 'agent')
        elif item['action'] == 'checkin':
            if stale:
                note = 'Check-in announcement skipped (late)'
            else:
                post, _ = agent_tasks.announce(agent_tasks.Brain(self, event, self.model_factory), 'checkin', facts, {'round': item['round']})
                self.announce(event_id, post['title'], post['body'], 'agent')
            self._milestone_done(event_id, key, 'done', note)  # marks the round as current before replies arrive
            return
        elif item['action'] == 'publish_results':
            if event['results_state'] == 'judging' and self.store.scalar(
                    "SELECT 1 FROM jobs WHERE event_id=? AND kind='review' AND status IN ('queued','running')", (event_id,)):
                raise Retry(60)  # wait for the judge to finish
            if event['results_state'] in {'judging', 'provisional'}:
                self.store.execute("UPDATE events SET results_state='published' WHERE id=?", (event_id,))
                title, body = agent_tasks.ANNOUNCEMENTS['results']
                self.announce(event_id, title, body, 'agent')
                self.log(event_id, 'agent', 'judging', 'Results published after the veto window')
            elif event['results_state'] == 'held':
                note = 'Held by an organizer'
        elif item['action'] == 'close':
            self.store.execute("UPDATE events SET status='ended' WHERE id=? AND status='live'", (event_id,))
            if event['settings']['learning']:
                for scope in {row['scope'] for row in self.store.all('SELECT DISTINCT scope FROM feedback WHERE event_id=? AND processed=0', (event_id,))}:
                    self.enqueue('reflect', event_id, {'event_id': event_id, 'scope': scope, 'reason': 'event closed'}, dedupe=f'reflect:{scope}', priority=1)
            self.enqueue('retrospective', event_id, {'event_id': event_id}, dedupe=f'retro:{event_id}', priority=1)
            self.log(event_id, 'agent', 'event', 'Event ended; reflecting on feedback and writing the retrospective')
        self._milestone_done(event_id, key, 'done', note)

    def _milestone_done(self: 'Hackathon', event_id: str, key: str, status: str, note: str = '') -> None:
        self.store.execute('INSERT INTO milestones(event_id, key, status, due_at, done_at, note) VALUES(?,?,?,?,?,?) '
                           'ON CONFLICT(event_id, key) DO UPDATE SET status=excluded.status, done_at=excluded.done_at, note=excluded.note',
                           (event_id, key, status, self.now(), self.now(), note))

    def run_milestone_now(self: 'Hackathon', event_id: str, key: str, organizer_id: str) -> None:
        from .service import HackathonError
        event = self.event(event_id)
        if not any(m['key'] == key for m in self.milestone_plan(event)):
            raise HackathonError('Unknown milestone', 404)
        with self.store.tx() as conn:
            conn.execute("INSERT INTO milestones(event_id, key, status, due_at, done_at) VALUES(?,?,'started',?,?) "
                         "ON CONFLICT(event_id, key) DO UPDATE SET status='started', done_at=excluded.done_at", (event_id, key, self.now(), self.now()))
        self.enqueue('milestone', event_id, {'event_id': event_id, 'key': key}, priority=6, max_attempts=30)
        self.log(event_id, 'organizer', 'automation', f'Ran milestone {key} now', {'organizer': organizer_id})

    def timeline(self: 'Hackathon', event: dict) -> list[dict]:
        done = {row['key']: row for row in self.store.all("SELECT * FROM milestones WHERE event_id=? AND key NOT LIKE 'supervise:%'", (event['id'],))}
        labels = {p['id']: p['title'] for p in event['schedule']}
        out = []
        for item in self.milestone_plan(event):
            label = {'phase_start': f'{labels.get(item.get("phase"), "")} starts', 'checkin': f'Check-in #{item.get("round")}',
                     'publish_results': 'Results publish', 'close': 'Event closes'}[item['action']]
            record = done.get(item['key'])
            out.append({'key': item['key'], 'label': label, 'due': item['due'], 'status': record['status'] if record else 'scheduled',
                        'note': record['note'] if record else ''})
        return out

    # ------------------------------------------------------------ supervision
    def supervise(self: 'Hackathon', event_id: str) -> None:
        event = self.event(event_id)
        now = self.now()
        settings = event['settings']
        # 1. Rule-based help that always runs: hints for repeated misses, a check-in for quiet learners.
        struggling = self.store.all(
            "SELECT a.participant_id, a.module_id, a.checkpoint_id, COUNT(*) AS misses FROM attempts a JOIN participants p ON p.id=a.participant_id "
            "WHERE a.event_id=? AND a.status='failed' AND a.created_at>? AND p.removed=0 AND p.last_nudge<? "
            "AND NOT EXISTS (SELECT 1 FROM attempts b WHERE b.participant_id=a.participant_id AND b.checkpoint_id=a.checkpoint_id "
            "               AND b.module_id=a.module_id AND b.status='passed') "
            "GROUP BY a.participant_id, a.module_id, a.checkpoint_id HAVING misses >= 2 LIMIT 50", (event_id, now-1800, now-1200))
        for row in struggling:
            self.store.execute('UPDATE participants SET last_nudge=? WHERE id=?', (now, row['participant_id']))
            self.enqueue('tutor', event_id, {'participant_id': row['participant_id'], 'mode': 'hint', 'module_id': row['module_id'],
                                             'checkpoint_id': row['checkpoint_id']}, dedupe=f'tutor:{row["participant_id"]}', priority=9)
        quiet = []
        if self.phase_kind(event) == 'learning':
            quiet = self.store.all(
                "SELECT p.id, p.name, pr.module_id FROM participants p JOIN progress pr ON pr.participant_id=p.id "
                "WHERE p.event_id=? AND p.removed=0 AND p.last_seen>? AND p.last_nudge<? AND pr.status='in_progress' AND pr.updated_at<? "
                "AND NOT EXISTS (SELECT 1 FROM messages m WHERE m.participant_id=p.id AND m.created_at>?) GROUP BY p.id LIMIT 50",
                (event_id, now-600, now-2700, now-1500, now-1500))
            for person in quiet:
                module = next((m for m in self.event_modules(event) if m.id == person['module_id']), None)
                body = (f'Hi {person["name"]}, how is **{module.title if module else "the lesson"}** going? If something is unclear, ask me here, '
                        'or press **Explain this section**. Short on time? Skim, then try the checkpoints.')
                with self.store.tx() as conn:
                    conn.execute("INSERT INTO messages(event_id, participant_id, role, module_id, section, body, source, created_at) "
                                 "VALUES(?,?,'tutor',?,-1,?,'rules',?)", (event_id, person['id'], person['module_id'], body, now))
                    conn.execute('UPDATE participants SET last_nudge=? WHERE id=?', (now, person['id']))
        stale = self.store.all("SELECT id, body FROM questions WHERE event_id=? AND status='pending' AND created_at<?", (event_id, now-600))
        for question in stale:
            self.store.execute("UPDATE questions SET status='escalated' WHERE id=? AND status='pending'", (question['id'],))
            self.alert(event_id, f'question:{question["id"]}', f'Unanswered for 10 minutes: {question["body"][:120]}', throttle=1)
        learning.evaluate(self, event_id)
        # 2. Model-written pulse and proposed actions, when there is something worth looking at.
        recent_questions = self.store.all('SELECT body FROM questions WHERE event_id=? AND created_at>? ORDER BY id DESC LIMIT 20',
                                          (event_id, now - settings['supervise_minutes']*60))
        negative = self.store.all('SELECT comment FROM feedback WHERE event_id=? AND created_at>? AND ((target_type IN (\'message\',\'answer\') AND rating<0) '
                                  "OR (target_type IN ('module','event') AND rating<=2)) AND comment!='' LIMIT 20",
                                  (event_id, now - settings['supervise_minutes']*60))
        stuck = [{'participant_id': r['participant_id'], 'lesson': r['module_id'], 'checkpoint': r['checkpoint_id'], 'misses': r['misses']}
                 for r in struggling] + [{'participant_id': q['id'], 'lesson': q['module_id'], 'checkpoint': '', 'misses': 0} for q in quiet]
        active = self.store.scalar('SELECT COUNT(*) FROM participants WHERE event_id=? AND removed=0 AND last_seen>?', (event_id, now-900), 0)
        headline = (f'{active} participant(s) active in the last 15 minutes; {len(stuck)} needed a nudge; '
                    f'{len(recent_questions)} new question(s); {len(negative)} critical comment(s).')
        self.log(event_id, 'agent', 'supervise', headline)
        if not settings['supervision'] or (len(recent_questions) < 3 and len(negative) < 2 and len(stuck) < 3):
            return
        brain = agent_tasks.Brain(self, event, self.model_factory)
        if not brain.live:
            return
        snapshot = {'headline': headline, 'phase': self.phase_kind(event), 'event_facts': self.facts(event),
                    'untrusted_recent_questions': [q['body'][:300] for q in recent_questions],
                    'untrusted_critical_comments': [c['comment'][:300] for c in negative], 'stuck_learners': stuck[:20]}
        result, source = agent_tasks.supervise(brain, snapshot)
        if source != 'model':
            return
        self.insight(event_id, 'pulse', 'How the event is going', {'summary': result['summary']})
        for action in result['actions']:
            if settings['autonomy'] == 'review':
                self.insight(event_id, 'action', action['title'] or 'Suggested nudge', {'summary': action['body']}, action)
            else:
                self.apply_action(event_id, action)

    def apply_action(self: 'Hackathon', event_id: str, action: dict) -> None:
        if action['type'] == 'announce':
            self.announce(event_id, action['title'] or 'A quick tip', action['body'], 'agent')
            self.log(event_id, 'agent', 'supervise', f'Posted a clarification: {action["title"]}')
        elif action['type'] == 'nudge':
            participant = self.store.one('SELECT * FROM participants WHERE id=? AND event_id=? AND removed=0', (action['participant_id'], event_id))
            if participant:
                self.store.execute("INSERT INTO messages(event_id, participant_id, role, body, source, created_at) VALUES(?,?,'tutor',?,'model',?)",
                                   (event_id, participant['id'], action['body'], self.now()))
                self.store.execute('UPDATE participants SET last_nudge=? WHERE id=?', (self.now(), participant['id']))

    def decide_insight(self: 'Hackathon', event_id: str, insight_id: int, approve: bool, organizer_id: str) -> None:
        from .service import HackathonError
        row = self.store.one("SELECT * FROM insights WHERE id=? AND event_id=? AND status='open'", (insight_id, event_id))
        if not row:
            raise HackathonError('Unknown or already decided', 404)
        action = loads(row['action'], {})
        if approve and action.get('type'):
            self.apply_action(event_id, action)
        self.store.execute('UPDATE insights SET status=?, decided_at=? WHERE id=?', ('applied' if approve else 'dismissed', self.now(), insight_id))
        self.log(event_id, 'organizer', 'insight', f'{"Approved" if approve else "Dismissed"}: {row["title"]}', {'organizer': organizer_id})

    # ------------------------------------------------------------ learning and retrospective
    def reflect(self: 'Hackathon', event_id: str, scope: str, reason: str) -> dict:
        return learning.run_reflection(self, scope, self.event(event_id), reason)

    def retrospective(self: 'Hackathon', event_id: str) -> None:
        event = self.event(event_id)
        stats = self.stats(event)
        comments = self.store.all("SELECT target_type, target_id, rating, comment FROM feedback WHERE event_id=? AND target_type IN ('module','event') "
                                  "AND comment != '' ORDER BY id DESC LIMIT 60", (event_id,))
        escalated = self.store.all("SELECT body FROM questions WHERE event_id=? AND answered_by='organizer' ORDER BY id DESC LIMIT 30", (event_id,))
        data = {'event': {'name': event['name'], 'type': EVENT_TYPES[event['kind']]['label'], 'schedule': self.facts(event)['schedule']},
                'stats': stats, 'untrusted_comments': [dict(c, comment=c['comment'][:300]) for c in comments],
                'untrusted_questions_that_needed_organizers': [q['body'][:200] for q in escalated]}
        result, source = agent_tasks.retrospective(agent_tasks.Brain(self, event, self.model_factory), data)
        self.insight(event_id, 'retrospective', 'Event retrospective', dict(result, source=source))
        self.log(event_id, 'agent', 'retrospective', 'Retrospective written')

    def stats(self: 'Hackathon', event: dict) -> dict:
        event_id = event['id']
        q = self.store.scalar
        module_ratings = self.store.all("SELECT target_id AS module, AVG(rating) AS rating, COUNT(*) AS n FROM feedback WHERE event_id=? "
                                        "AND target_type='module' GROUP BY target_id ORDER BY rating DESC", (event_id,))
        titles = {m.id: m.title for m in self.event_modules(event)}
        rated = [r for r in module_ratings if r['n'] >= 2]
        event_rating = q("SELECT AVG(rating) FROM feedback WHERE event_id=? AND target_type='event'", (event_id,))
        return {'participants': q('SELECT COUNT(*) FROM participants WHERE event_id=? AND removed=0', (event_id,), 0),
                'modules_completed': q("SELECT COUNT(*) FROM progress pr JOIN participants p ON p.id=pr.participant_id WHERE p.event_id=? "
                                       "AND pr.status='completed'", (event_id,), 0),
                'checkpoint_attempts': q('SELECT COUNT(*) FROM attempts WHERE event_id=?', (event_id,), 0),
                'checkpoint_pass_rate': round(q("SELECT AVG(status='passed') FROM attempts WHERE event_id=? AND status IN ('passed','failed')",
                                                (event_id,), 0) or 0, 2),
                'tutor_messages': q("SELECT COUNT(*) FROM messages WHERE event_id=? AND role='learner'", (event_id,), 0),
                'reply_up': q("SELECT COUNT(*) FROM messages WHERE event_id=? AND rating>0", (event_id,), 0),
                'reply_down': q("SELECT COUNT(*) FROM messages WHERE event_id=? AND rating<0", (event_id,), 0),
                'questions': q('SELECT COUNT(*) FROM questions WHERE event_id=?', (event_id,), 0),
                'escalated': q("SELECT COUNT(*) FROM questions WHERE event_id=? AND (status='escalated' OR answered_by='organizer')", (event_id,), 0),
                'teams': q('SELECT COUNT(*) FROM teams WHERE event_id=?', (event_id,), 0),
                'submissions': q('SELECT COUNT(*) FROM submissions WHERE event_id=?', (event_id,), 0),
                'event_rating': round(event_rating, 2) if event_rating else None,
                'module_ratings': [dict(r, title=titles.get(r['module'], r['module']), rating=round(r['rating'], 2)) for r in module_ratings],
                'best_module': titles.get(rated[0]['module']) if rated else None,
                'worst_module': titles.get(rated[-1]['module']) if len(rated) > 1 else None}

    def housekeeping(self: 'Hackathon') -> None:
        from .security import prune_rate_hits
        now = self.now()
        with self.store.tx() as conn:
            conn.execute('DELETE FROM sessions WHERE expires_at<?', (now,))
            conn.execute("DELETE FROM jobs WHERE status='done' AND finished_at<?", (now - 7*86400,))
        prune_rate_hits(self.store, now)
        learning.evaluate(self)

    # ------------------------------------------------------------ organizer views
    def dashboard(self: 'Hackathon', event_id: str) -> dict:
        event = self.event(event_id)
        now = self.now()
        q = self.store.scalar
        modules = self.event_modules(event)
        progress = {row['module_id']: row for row in self.store.all(
            "SELECT pr.module_id, SUM(pr.status='completed') AS completed, SUM(pr.status='in_progress') AS active "
            "FROM progress pr JOIN participants p ON p.id=pr.participant_id WHERE p.event_id=? AND p.removed=0 GROUP BY pr.module_id", (event_id,))}
        passes = {row['module_id']: row['rate'] for row in self.store.all(
            "SELECT module_id, AVG(status='passed') AS rate FROM attempts WHERE event_id=? AND status IN ('passed','failed') GROUP BY module_id", (event_id,))}
        return {
            'event': self.organizer_view(event_id),
            'timeline': self.timeline(event),
            'counts': {'participants': q('SELECT COUNT(*) FROM participants WHERE event_id=? AND removed=0', (event_id,), 0),
                       'active': q('SELECT COUNT(*) FROM participants WHERE event_id=? AND removed=0 AND last_seen>?', (event_id, now-600), 0),
                       'escalated': q("SELECT COUNT(*) FROM questions WHERE event_id=? AND status='escalated'", (event_id,), 0),
                       'teams': q('SELECT COUNT(*) FROM teams WHERE event_id=?', (event_id,), 0),
                       'submissions': q('SELECT COUNT(*) FROM submissions WHERE event_id=?', (event_id,), 0),
                       'jobs_waiting': q("SELECT COUNT(*) FROM jobs WHERE event_id=? AND status IN ('queued','running')", (event_id,), 0),
                       'jobs_failed': q("SELECT COUNT(*) FROM jobs WHERE event_id=? AND status='failed' AND finished_at>?", (event_id, now-86400), 0)},
            'usage': {'calls_hour': q('SELECT COUNT(*) FROM usage WHERE event_id=? AND created_at>?', (event_id, now-3600), 0),
                      'calls_total': q('SELECT COUNT(*) FROM usage WHERE event_id=?', (event_id,), 0),
                      'failures_hour': q('SELECT COUNT(*) FROM usage WHERE event_id=? AND ok=0 AND created_at>?', (event_id, now-3600), 0),
                      'tokens_in': q('SELECT SUM(input_tokens) FROM usage WHERE event_id=?', (event_id,), 0),
                      'tokens_out': q('SELECT SUM(output_tokens) FROM usage WHERE event_id=?', (event_id,), 0),
                      'budget_hour': event['settings']['budget_calls_per_hour'], 'budget_total': event['settings']['budget_calls_total']},
            'modules': [{'id': m.id, 'title': m.title, 'completed': (progress.get(m.id) or {}).get('completed') or 0,
                         'active': (progress.get(m.id) or {}).get('active') or 0,
                         'pass_rate': round(passes[m.id], 2) if m.id in passes else None} for m in modules],
            'alerts': self.store.all("SELECT id, level, kind, summary, created_at FROM activity WHERE event_id=? AND level IN ('warn','error') "
                                     'AND acknowledged=0 ORDER BY id DESC LIMIT 30', (event_id,)),
            'activity': self.store.all('SELECT id, actor, level, kind, summary, created_at FROM activity WHERE event_id=? ORDER BY id DESC LIMIT 40', (event_id,)),
            'insights': [dict(row, body=loads(row['body'], {}), action=loads(row['action'], {})) for row in self.store.all(
                "SELECT * FROM insights WHERE event_id=? AND (status='open' OR kind IN ('retrospective')) ORDER BY id DESC LIMIT 20", (event_id,))],
            'stats': self.stats(event),
        }

    def acknowledge(self: 'Hackathon', event_id: str, alert_id: int | None) -> None:
        if alert_id is None:
            self.store.execute('UPDATE activity SET acknowledged=1 WHERE event_id=?', (event_id,))
        else:
            self.store.execute('UPDATE activity SET acknowledged=1 WHERE event_id=? AND id=?', (event_id, alert_id))

    def participants_admin(self: 'Hackathon', event_id: str) -> list[dict]:
        rows = self.store.all(
            "SELECT p.id, p.name, p.email, p.level, p.goals, p.track_pref, p.team_id, t.name AS team, p.joined_at, p.last_seen, "
            "(SELECT COUNT(*) FROM progress pr WHERE pr.participant_id=p.id AND pr.status='completed') AS completed, "
            "(SELECT module_id FROM progress pr WHERE pr.participant_id=p.id ORDER BY updated_at DESC LIMIT 1) AS current_module, "
            "(SELECT COUNT(*) FROM attempts a WHERE a.participant_id=p.id AND a.status='failed') AS misses, "
            "(SELECT COUNT(*) FROM messages m WHERE m.participant_id=p.id AND m.role='learner') AS messages "
            "FROM participants p LEFT JOIN teams t ON t.id=p.team_id WHERE p.event_id=? AND p.removed=0 ORDER BY p.joined_at LIMIT 5000", (event_id,))
        return rows

    def questions_admin(self: 'Hackathon', event_id: str) -> list[dict]:
        return self.store.all('SELECT q.*, p.name AS asker FROM questions q LEFT JOIN participants p ON p.id=q.participant_id WHERE q.event_id=? '
                              "ORDER BY CASE q.status WHEN 'escalated' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END, q.id DESC LIMIT 500", (event_id,))

    def teams_admin(self: 'Hackathon', event_id: str) -> list[dict]:
        teams = self.store.all('SELECT * FROM teams WHERE event_id=? ORDER BY created_at', (event_id,))
        for team in teams:
            team['members'] = self.store.all('SELECT id, name, level FROM participants WHERE team_id=? AND removed=0', (team['id'],))
            team['checkins'] = self.store.all('SELECT round, body, reply, status, created_at FROM checkins WHERE team_id=? ORDER BY id DESC LIMIT 5', (team['id'],))
        return teams

    def feedback_admin(self: 'Hackathon', event_id: str) -> dict:
        return {'recent': self.store.all('SELECT f.target_type, f.target_id, f.scope, f.rating, f.comment, f.created_at, f.processed '
                                         "FROM feedback f WHERE f.event_id=? ORDER BY f.id DESC LIMIT 200", (event_id,)),
                'playbook': learning.scopes(self.store)}

    def export(self: 'Hackathon', event_id: str) -> dict:
        event = self.organizer_view(event_id)
        event.pop('join_code', None)
        event.pop('join_url', None)
        tables = {}
        for table, columns in (('participants', 'id, name, email, level, goals, track_pref, team_id, joined_at, last_seen, removed'),
                               ('announcements', '*'), ('questions', '*'), ('teams', 'id, name, track_id, formed_by, created_at'),
                               ('checkins', '*'), ('submissions', '*'), ('feedback', '*'), ('attempts', '*'), ('activity', '*')):
            tables[table] = self.store.all(f'SELECT {columns} FROM {table} WHERE event_id=?', (event_id,))
        tables['progress'] = self.store.all('SELECT pr.* FROM progress pr JOIN participants p ON p.id=pr.participant_id WHERE p.event_id=?', (event_id,))
        tables['messages'] = self.store.all('SELECT id, participant_id, role, module_id, body, source, rating, created_at FROM messages WHERE event_id=?', (event_id,))
        return {'exported_at': self.now(), 'event': event, **tables}

    # ------------------------------------------------------------ participant polling
    def pulse(self: 'Hackathon', participant: dict) -> dict:
        """Cheap change cursors; the page fetches details only when one moves."""
        event = self.event(participant['event_id'])
        team_id = participant['team_id']
        q = self.store.scalar
        return {'phase': self.phase(event), 'status': event['status'],
                'announcements': q('SELECT MAX(id) FROM announcements WHERE event_id=?', (event['id'],), 0),
                'tutor': q('SELECT MAX(id) FROM messages WHERE participant_id=?', (participant['id'],), 0),
                'tutor_pending': self.tutor_pending(participant['id']),
                'questions': q('SELECT MAX(COALESCE(answered_at, created_at)) FROM questions WHERE participant_id=? OR (event_id=? AND public=1)',
                               (participant['id'], event['id']), 0),
                'attempts': q("SELECT COUNT(*) FROM attempts WHERE participant_id=? AND status='pending'", (participant['id'],), 0),
                'team': (q('SELECT MAX(COALESCE(replied_at, created_at)) FROM checkins WHERE team_id=?', (team_id,), 0) if team_id else 0),
                'team_id': team_id, 'results': event['results_state'] == 'published'}

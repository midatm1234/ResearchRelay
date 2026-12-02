"""A full simulated hackathon with scripted participants, on a simulated clock.

Runs in seconds with the built-in (offline) agent, or with any model factory.
The simulated day ends at the real current time, so serving the demo's home
afterwards shows a finished event with every view populated.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import random

from .jobs import Scheduler, drain
from .service import Hackathon

PEOPLE = [('Ada', 'advanced', 'mcp-server'), ('Grace', 'beginner', 'agent-skill'), ('Linus', 'intermediate', 'agent'),
          ('Katherine', 'beginner', 'mcp-server'), ('Alan', 'advanced', 'agent'), ('Margaret', 'intermediate', 'agent-skill'),
          ('Tim', 'beginner', ''), ('Barbara', 'intermediate', 'mcp-server'), ('Dennis', 'beginner', 'agent'),
          ('Frances', 'advanced', 'agent-skill'), ('Ken', 'intermediate', ''), ('Radia', 'beginner', 'mcp-server')]
QUESTIONS = ['When does building start?', 'Is there lunch?', 'Can I use my own laptop and model?',
             'What is the difference between an MCP tool and a resource?', 'How are projects judged?']
TUTOR_QUESTIONS = ['What is a context window?', 'Why should a stdio server not print to stdout?', 'When should I write a skill instead of an MCP server?',
                   'What does the agent loop look like?', 'What is progressive disclosure?']
README = """# Notes MCP server
An MCP server with `add_note` and `search_notes` tools so an agent can keep project notes.
## Run
pip install "mcp[cli]" then `python notes_server.py`; test with `mcp dev notes_server.py`.
## Safety
Keys come from environment variables; the server is read-only except add_note.
"""


class SimClock:
    def __init__(self, start: float):
        self.t = start

    def __call__(self) -> float:
        return self.t


def run_demo(home: Path, model_factory=None, seed: int = 7) -> dict:
    home = Path(home)
    if home.exists() and any(home.iterdir()):
        raise ValueError(f'{home} is not empty; choose a new folder for the demo')
    rng = random.Random(seed)
    real_now = datetime.now(timezone.utc).timestamp()
    length = 8 * 3600 + 15 * 60  # registration hour + 7h45 day + veto window
    clock = SimClock(real_now - length)
    hk = Hackathon(home, clock=clock, model_factory=model_factory, fetcher=lambda url: README)
    organizer_id, key = hk.add_organizer('Demo organizer')
    kickoff = datetime.fromtimestamp(clock.t + 3600, timezone.utc).strftime('%Y-%m-%dT%H:%M')
    event = hk.create_event(organizer_id, 'Agents Hack Day (demo)', 'hackathon', kickoff, 'UTC',
                            'A rehearsal with twelve scripted participants. Everything here was produced by the agent on a simulated clock.')
    hk.update_event(event['id'], {'info': '## Logistics\n- Lunch is at 12:00 in the atrium.\n- Bring a laptop and access to a model.\n\n'
                                          '## Rules\n- Teams of 2-4.\n- Submit a public GitHub repository with a README.'}, organizer_id)
    hk.set_status(event['id'], 'live', organizer_id)
    scheduler = Scheduler(hk, 'demo')
    join_code = event['join_code']
    event = hk.event(event['id'])
    phases = {p['kind']: p for p in event['schedule']}
    people: list[dict] = []

    def advance(until: float, step: float = 300) -> None:
        while clock.t < until:
            clock.t = min(until, clock.t + step)
            scheduler.tick()
            drain(hk)

    # Registration: everyone joins.
    advance(phases['registration']['start'] + 600)
    for name, level, track in PEOPLE:
        person, _, _ = hk.join(join_code, f'10.0.0.{len(people)+1}', name, f'{name.lower()}@example.org', level,
                               'Build something useful with agents', track)
        people.append(person)
        clock.t += 60
    advance(phases['learning']['start'] + 300)

    # Learning: lessons, checkpoints, the tutor, questions and ratings.
    for person in people:
        person = hk.store.one('SELECT * FROM participants WHERE id=?', (person['id'],))
        plan = [m for m in hk.event_modules(event)][:4 if person['level'] == 'beginner' else 3]
        for module in plan:
            hk.tutor_send(person, 'welcome', '', module.id, 0)
            for checkpoint in module.checkpoints:
                good = rng.random() < {'beginner': .55, 'intermediate': .75, 'advanced': .9}[person['level']]
                if checkpoint.kind == 'choice':
                    answer = str(checkpoint.answer if good else (checkpoint.answer + 1) % len(checkpoint.choices))
                else:
                    answer = checkpoint.reference if good else 'I am not sure about this one yet'
                hk.submit_checkpoint(person, module.id, checkpoint.id, answer)
                drain(hk)
                if not good:
                    hk.submit_checkpoint(person, module.id, checkpoint.id,
                                         str(checkpoint.answer) if checkpoint.kind == 'choice' else checkpoint.reference)
                    drain(hk)
            hk.feedback(person, 'module', module.id, rng.choice([3, 4, 4, 5] if person['level'] != 'beginner' else [2, 3, 4, 4]),
                        rng.choice(['', 'More examples please', 'Clear and practical', 'The checkpoint wording was confusing']))
            clock.t += 20  # participants work in parallel; keep simulated time moving slowly
            scheduler.tick()
            drain(hk)
        hk.tutor_send(person, 'ask', rng.choice(TUTOR_QUESTIONS), plan[0].id, 0)
        drain(hk)
        for message in hk.tutor_messages(person)['messages']:
            if message['role'] == 'tutor' and message['source'] != 'error' and rng.random() < .7:
                hk.rate_message(person, message['id'], 1 if rng.random() < .75 else -1, rng.choice(['', 'too long', 'helpful example']))
        if rng.random() < .5:
            hk.ask(person, rng.choice(QUESTIONS))
            drain(hk)
    advance(phases['building']['start'] - 600)

    # Two people form a team themselves before building; the agent places everyone else.
    hk.create_team(people[0], 'Context Crafters', 'mcp-server')
    code = hk.team_view(people[0], event)['code']
    hk.join_team(hk.store.one('SELECT * FROM participants WHERE id=?', (people[3]['id'],)), code)
    advance(phases['building']['start'] + 1200)

    # Building: check-ins after each round, then submissions.
    for number in (1, 2):
        due = next(m['due'] for m in hk.milestone_plan(event) if m['key'] == f'checkin:{number}')
        advance(due + 600)
        for team in hk.teams_admin(event['id']):
            member = hk.store.one('SELECT * FROM participants WHERE team_id=? ORDER BY joined_at LIMIT 1', (team['id'],))
            update = rng.choice(['The server lists tools and add_note works. Next: search and a README.',
                                 'We are stuck on an error connecting the server to Claude Code.',
                                 'Our skill loads, but only sometimes. Working on the description.'])
            hk.checkin(member, update)
            drain(hk)
    advance(phases['building']['end'] - 1800)
    for team in hk.teams_admin(event['id']):
        member = hk.store.one('SELECT * FROM participants WHERE team_id=? ORDER BY joined_at LIMIT 1', (team['id'],))
        hk.submit(member, f'{team["name"]} project', f'https://github.com/example/{team["name"].lower().replace(" ", "-")}', '',
                  'An agent tool that helps our lab keep project notes, built as an MCP server with two tools and a README. '
                  'It is for researchers who lose track of decisions between meetings.')
    for person in people:
        hk.feedback(hk.store.one('SELECT * FROM participants WHERE id=?', (person['id'],)), 'event', '', rng.choice([4, 4, 5, 3]),
                    rng.choice(['', 'Great pacing', 'Building time was too short', 'Loved the tutor']))

    # Judging, the veto window, publication and close.
    advance(clock.t + length)  # runs out the rest of the day
    drain(hk)
    stats = hk.stats(event)
    results = hk.results(hk.event(event['id']), organizer=True)
    summary = {
        'home': str(home), 'event': event['id'], 'organizer_key': key, 'join_code': join_code,
        'participants': stats['participants'], 'lessons_completed': stats['modules_completed'],
        'checkpoint_pass_rate': stats['checkpoint_pass_rate'], 'questions': stats['questions'], 'escalated': stats['escalated'],
        'announcements': [a['title'] for a in reversed(hk.announcements(event['id']))],
        'teams': [{'name': t['name'], 'members': [m['name'] for m in t['members']]} for t in hk.teams_admin(event['id'])],
        'results_state': results['state'], 'ranking': [{'rank': e['rank'], 'team': e['team'], 'score': e['score']} for e in results['entries']],
        'playbook': [{'scope': s['scope'], 'version': s['active_version'], 'notes': len(s['notes'])} for s in hk.feedback_admin(event['id'])['playbook']],
        'status': hk.event(event['id'])['status'],
        'model_calls': hk.store.scalar('SELECT COUNT(*) FROM usage WHERE event_id=?', (event['id'],), 0),
        'view': f'researchrelay hackathon serve --home {home}  (then open /organize and sign in with the organizer key)',
    }
    hk.close()
    return summary

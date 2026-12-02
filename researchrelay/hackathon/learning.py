"""How the agent learns from feedback, and how a bad lesson learned gets undone.

The agent keeps a *playbook*: short teaching notes per lesson (scope = module
id) plus a 'general' scope. Notes are injected into every tutoring prompt, and
each tutor message records which playbook versions produced it.

1. Participants rate tutor replies, answers, lessons and the event.
2. Once enough new feedback arrives for a scope, the agent reflects: it
   rewrites the notes from ratings, comments, checkpoint pass rates and
   learners' questions (or derives notes from the statistics if no model is
   available). Unsafe or injected text is filtered out.
3. The new version goes live. When it has enough rated replies, its average
   rating is compared with the previous version's; if it is clearly worse it is
   rolled back automatically. Organizers can also edit or roll back by hand.

The playbook is shared across events, so each event starts from what earlier
ones taught the agent.
"""
from __future__ import annotations

from .agent import Brain, clean_notes, reflect
from .store import dumps, loads

MIN_NEW_FEEDBACK = 5
MIN_SAMPLES = 8
TOLERANCE = 0.25  # on the -1..+1 reply rating scale


def active(store, scope: str) -> dict:
    row = store.one("SELECT * FROM playbook WHERE scope=? AND status='active' ORDER BY version DESC LIMIT 1", (scope,))
    if not row:
        return {'scope': scope, 'version': 0, 'notes': [], 'author': '', 'verdict': ''}
    return dict(row, notes=loads(row['notes'], []), evidence=loads(row['evidence'], {}))


def notes_for(store, module_id: str | None) -> tuple[list[str], int, int]:
    general = active(store, 'general')
    module = active(store, module_id) if module_id else {'notes': [], 'version': 0}
    return module['notes'] + general['notes'], module['version'], general['version']


def history(store, scope: str) -> list[dict]:
    rows = store.all('SELECT * FROM playbook WHERE scope=? ORDER BY version DESC', (scope,))
    for row in rows:
        row['notes'] = loads(row['notes'], [])
        row['evidence'] = loads(row['evidence'], {})
        row['ratings'] = rating_stats(store, scope, row['version'])
    return rows


def scopes(store) -> list[dict]:
    rows = store.all("SELECT scope, MAX(version) AS latest FROM playbook GROUP BY scope")
    pending = {r['scope']: r['n'] for r in store.all('SELECT scope, COUNT(*) AS n FROM feedback WHERE processed=0 GROUP BY scope')}
    found = {row['scope']: row for row in rows}
    for scope in pending:
        found.setdefault(scope, {'scope': scope, 'latest': 0})
    out = []
    for scope, row in sorted(found.items()):
        current = active(store, scope)
        out.append({'scope': scope, 'latest': row['latest'], 'active_version': current['version'], 'notes': current['notes'],
                    'verdict': current.get('verdict', ''), 'pending_feedback': pending.get(scope, 0)})
    return out


def rating_stats(store, scope: str, version: int) -> dict:
    where = 'general_version=?' if scope == 'general' else 'module_id=? AND module_version=?'
    params = (version,) if scope == 'general' else (scope, version)
    row = store.one(f"SELECT COUNT(rating) AS n, AVG(rating) AS mean, SUM(rating>0) AS up, SUM(rating<0) AS down "
                    f"FROM messages WHERE role='tutor' AND rating IS NOT NULL AND {where}", params)
    return {'n': row['n'] or 0, 'mean': round(row['mean'], 3) if row['mean'] is not None else None,
            'up': row['up'] or 0, 'down': row['down'] or 0}


def due_scopes(store, minimum: int = MIN_NEW_FEEDBACK) -> list[str]:
    return [row['scope'] for row in store.all(
        'SELECT scope FROM feedback WHERE processed=0 GROUP BY scope HAVING COUNT(*) >= ?', (minimum,))]


def gather(hk, scope: str) -> dict:
    store = hk.store
    current = active(store, scope)
    items = store.all('SELECT target_type, rating, comment FROM feedback WHERE scope=? AND processed=0 ORDER BY id DESC LIMIT 80', (scope,))
    feedback = [{'about': item['target_type'], 'rating': item['rating'], 'scale': '-1..1' if item['target_type'] in {'message', 'answer'} else '1..5',
                 'negative': item['rating'] < 0 if item['target_type'] in {'message', 'answer'} else item['rating'] <= 2,
                 'comment': item['comment'][:400]} for item in items]
    data = {'scope': scope, 'current_notes': current['notes'], 'untrusted_feedback': feedback,
            'ratings': rating_stats(store, scope, current['version'])}
    if scope != 'general':
        try:
            module = hk.library.get(scope)
        except KeyError:
            module = None
        if module:
            data['lesson'] = {'title': module.title, 'objectives': module.objectives,
                              'sections': [{'number': s.index, 'title': s.title} for s in module.sections]}
            checkpoints = []
            for checkpoint in module.checkpoints:
                firsts = store.all('SELECT status FROM attempts WHERE module_id=? AND checkpoint_id=? AND status IN (\'passed\',\'failed\') '
                                   'AND id IN (SELECT MIN(id) FROM attempts WHERE module_id=? AND checkpoint_id=? GROUP BY participant_id)',
                                   (scope, checkpoint.id, scope, checkpoint.id))
                attempts = len(firsts)
                checkpoints.append({'id': checkpoint.id, 'question': checkpoint.question, 'section': checkpoint.section,
                                    'attempts': attempts,
                                    'first_try_rate': round(sum(r['status'] == 'passed' for r in firsts)/attempts, 2) if attempts else 1.0})
            data['checkpoints'] = checkpoints
            data['untrusted_learner_questions'] = [row['body'][:200] for row in store.all(
                "SELECT body FROM messages WHERE module_id=? AND role='learner' ORDER BY id DESC LIMIT 30", (scope,))]
    return data


def run_reflection(hk, scope: str, event: dict, reason: str) -> dict:
    """Rewrite the notes for one scope and make the result the active version."""
    data = gather(hk, scope)
    if not data['untrusted_feedback'] and reason != 'organizer':
        return {'scope': scope, 'status': 'skipped', 'reason': 'no new feedback'}
    result, source = reflect(Brain(hk, event, hk.model_factory), data)
    feedback_ids = [row['id'] for row in hk.store.all('SELECT id FROM feedback WHERE scope=? AND processed=0', (scope,))]
    current = active(hk.store, scope)
    outcome = {'scope': scope, 'source': source}
    with hk.store.tx() as conn:
        if feedback_ids:
            conn.execute(f'UPDATE feedback SET processed=1 WHERE id IN ({",".join("?"*len(feedback_ids))})', feedback_ids)
        if not result['notes'] or result['notes'] == current['notes']:
            outcome['status'] = 'unchanged'
        else:
            version = new_version(conn, scope, result['notes'], result['rationale'], 'agent', current['version'],
                                  {'feedback': len(feedback_ids), 'source': source, 'reason': reason}, hk.now())
            outcome.update(status='updated', version=version)
    if result['lesson_suggestions'] and scope != 'general':
        hk.insight(event['id'], 'lesson', f'Suggested edits for {scope}', {'module': scope, 'suggestions': result['lesson_suggestions']})
    hk.log(event['id'], 'agent', 'learning', f'Reflected on {len(feedback_ids)} feedback item(s) for {scope}: {outcome["status"]}'
           + (f' (v{outcome["version"]})' if outcome.get('version') else ''), {'rationale': result['rationale'], **outcome})
    return outcome


def new_version(conn, scope: str, notes: list[str], rationale: str, author: str, parent: int, evidence: dict, now: float) -> int:
    version = (conn.execute('SELECT MAX(version) FROM playbook WHERE scope=?', (scope,)).fetchone()[0] or 0) + 1
    conn.execute("UPDATE playbook SET status='superseded' WHERE scope=? AND status='active'", (scope,))
    conn.execute('INSERT INTO playbook(scope, version, notes, rationale, author, status, parent, evidence, created_at, verdict) '
                 "VALUES(?,?,?,?,?,'active',?,?,?,?)",
                 (scope, version, dumps(notes), rationale, author, parent or None, dumps(evidence), now,
                  'set by organizer' if author == 'organizer' else ''))
    return version


def evaluate(hk, event_id: str | None = None) -> list[dict]:
    """Keep or roll back agent-written versions once they have enough rated replies."""
    decisions = []
    for row in hk.store.all("SELECT * FROM playbook WHERE status='active' AND author='agent' AND verdict=''"):
        scope, version, parent = row['scope'], row['version'], row['parent'] or 0
        mine = rating_stats(hk.store, scope, version)
        base = rating_stats(hk.store, scope, parent)  # version 0: replies given before any notes existed
        if mine['n'] < MIN_SAMPLES:
            continue
        if base['n'] >= MIN_SAMPLES and mine['mean'] < base['mean'] - TOLERANCE:
            with hk.store.tx() as conn:
                conn.execute("UPDATE playbook SET status='rolled_back', verdict=?, decided_at=? WHERE id=?",
                             (f'worse: {mine["mean"]:+.2f} vs {base["mean"]:+.2f} over {mine["n"]} rated replies', hk.now(), row['id']))
                if parent:
                    conn.execute("UPDATE playbook SET status='active' WHERE scope=? AND version=?", (scope, parent))
            decisions.append({'scope': scope, 'version': version, 'verdict': 'rolled_back'})
            hk.log(event_id, 'agent', 'learning', f'Rolled back teaching notes {scope} v{version}: replies were rated lower than v{parent}',
                   {'new': mine, 'previous': base}, level='warn')
        elif base['n'] >= MIN_SAMPLES or mine['n'] >= 2*MIN_SAMPLES:
            verdict = (f'kept: {mine["mean"]:+.2f} vs {base["mean"]:+.2f}' if base['n'] >= MIN_SAMPLES
                       else f'kept: {mine["mean"]:+.2f} with no earlier baseline')
            hk.store.execute('UPDATE playbook SET verdict=?, decided_at=? WHERE id=?', (verdict, hk.now(), row['id']))
            decisions.append({'scope': scope, 'version': version, 'verdict': 'kept'})
    return decisions


def organizer_edit(hk, scope: str, notes: list[str], organizer_id: str) -> int:
    cleaned = clean_notes(notes, limit=12)
    if not cleaned and notes:
        raise ValueError('Each note must be 12-280 characters of teaching guidance, without links or secrets')
    with hk.store.tx() as conn:
        version = new_version(conn, scope, cleaned, f'Edited by organizer {organizer_id}', 'organizer', active(hk.store, scope)['version'],
                              {'organizer': organizer_id}, hk.now())
    hk.log(None, 'organizer', 'learning', f'Organizer set teaching notes for {scope} (v{version})')
    return version


def rollback(hk, scope: str, version: int, organizer_id: str) -> int:
    target = hk.store.one('SELECT * FROM playbook WHERE scope=? AND version=?', (scope, version))
    if not target:
        raise KeyError('Unknown playbook version')
    with hk.store.tx() as conn:
        new = new_version(conn, scope, loads(target['notes'], []), f'Restored v{version} by organizer {organizer_id}', 'organizer',
                          active(hk.store, scope)['version'], {'restored_from': version}, hk.now())
    hk.log(None, 'organizer', 'learning', f'Organizer restored {scope} v{version} as v{new}')
    return new

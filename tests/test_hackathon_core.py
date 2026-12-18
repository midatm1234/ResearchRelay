"""Storage, secrets, curriculum, schedule and the job queue."""
import json
import os
from pathlib import Path
import re
import stat

import pytest

from researchrelay.hackathon import curriculum, schedule, visuals
from researchrelay.hackathon.jobs import Retry, Scheduler, claim, drain, enqueue, run_one, HANDLERS
from researchrelay.hackathon.security import SecretBox, allow, normalize_code, random_code
from researchrelay.hackathon.store import MIGRATIONS, Store

from hackathon_support import Clock, START, at_phase, join, live_event, make_hk


# ---------------------------------------------------------------- storage and secrets

def test_store_migrates_once_and_reopens(tmp_path):
    store = Store(tmp_path/'db.sqlite')
    assert store.scalar('PRAGMA user_version') == len(MIGRATIONS)
    store.execute("INSERT INTO leases(name, holder, expires_at) VALUES('x','y',1)")
    store.close()
    again = Store(tmp_path/'db.sqlite')
    assert again.scalar('SELECT holder FROM leases') == 'y'
    assert again.scalar('PRAGMA journal_mode') == 'wal'
    if os.name != 'nt':
        assert stat.S_IMODE(os.stat(tmp_path/'db.sqlite').st_mode) == 0o600


def test_newer_schema_is_refused(tmp_path):
    store = Store(tmp_path/'db.sqlite')
    store.execute('PRAGMA user_version=99')
    store.close()
    with pytest.raises(RuntimeError, match='newer'):
        Store(tmp_path/'db.sqlite')


def test_secret_box_key_file_digests_and_encryption(tmp_path):
    box = SecretBox(tmp_path/'secret.key')
    if os.name != 'nt':
        assert stat.S_IMODE(os.stat(tmp_path/'secret.key').st_mode) == 0o600
    blob = box.encrypt('sk-very-secret')
    assert b'sk-very-secret' not in blob and box.decrypt(blob) == 'sk-very-secret'
    same = SecretBox(tmp_path/'secret.key')
    assert same.digest('abc') == box.digest('abc') != SecretBox(tmp_path/'other.key').digest('abc')
    with pytest.raises(ValueError, match='Fernet'):
        SecretBox(tmp_path/'unused', env_key='not-a-key')


def test_codes_are_unambiguous_and_normalized():
    code = random_code()
    assert len(code) == 14 and not set(code) & set('01IO')
    assert normalize_code(code.lower().replace('-', ' ')) == code.replace('-', '')


def test_rate_limit_is_shared_through_the_database(tmp_path):
    store = Store(tmp_path/'db.sqlite')
    assert all(allow(store, 'join', 'ip', 3, 60, 1000.0) for _ in range(3))
    assert not allow(Store(tmp_path/'db.sqlite'), 'join', 'ip', 3, 60, 1001.0)  # another "process"
    assert allow(store, 'join', 'ip', 3, 60, 1061.0)  # next window


# ---------------------------------------------------------------- curriculum

def test_builtin_modules_are_valid_and_cover_the_topics():
    modules = curriculum.builtin_modules()
    assert {'agents-101', 'tool-use', 'context-engineering', 'agent-skills', 'mcp-basics', 'build-mcp-server', 'okf',
            'multi-agent', 'evals-safety', 'earth-science-agents'} <= set(modules)
    for module in modules.values():
        assert module.sections and module.checkpoints and module.objectives
        for checkpoint in module.checkpoints:
            if checkpoint.kind == 'short':  # the reference answer itself must pass offline grading
                assert curriculum.grade_offline(checkpoint, checkpoint.reference)['passed'], (module.id, checkpoint.id)
    for event_type in schedule.EVENT_TYPES.values():
        assert set(event_type['modules']) <= set(modules)


def test_module_parser_keeps_fenced_headings_and_rejects_bad_modules():
    text = ('---\nid: demo-lesson\ntitle: Demo\nlevel: beginner\ncheckpoints:\n  - id: q\n    section: 1\n    kind: choice\n'
            '    question: Pick\n    choices: [a, b]\n    answer: 1\n---\n## One\n```markdown\n## not a section\n```\ntext\n')
    module = curriculum.parse_module(text)
    assert len(module.sections) == 1 and '## not a section' in module.sections[0].body
    assert 'answer' not in module.public()['checkpoints'][0]
    for broken, message in [(text.replace('id: demo-lesson', 'id: Bad Id'), 'id must'),
                            (text.replace('answer: 1', 'answer: 5'), 'answer must'),
                            (text.replace('section: 1', 'section: 3'), 'section must'),
                            (text.replace('## One', 'intro\n## One'), 'section heading'),
                            ('no front matter', 'front matter'),
                            (text.replace('title: Demo', 'title: Demo\nsurprise: 1'), 'Unknown front matter')]:
        with pytest.raises(curriculum.ModuleError, match=message):
            curriculum.parse_module(broken)


VISUAL_LESSON = """---
id: visual-lesson
title: Visuals
---
## Sort it
Before.

```visual sort
title: Which is which?
buckets: [Tool, Resource]
items:
  - {text: create_issue, bucket: Tool, why: The model calls it.}
  - {text: 'file:///a.md', bucket: Resource}
```

```python
print("plain code stays code")
```
"""


def test_visual_blocks_compile_for_the_browser_and_describe_themselves_to_the_tutor():
    module = curriculum.parse_module(VISUAL_LESSON)
    section = module.sections[0]
    assert section.visuals == 1 and module.card()['visuals'] == 1
    view = module.public()['sections'][0]['body']
    lines = view.split('\n')
    start = lines.index('```visual sort')
    options = json.loads(lines[start+1])  # one line of JSON between the fences
    assert lines[start+2] == '```'
    assert options['title'] == 'Which is which?' and options['items'][1] == {'text': 'file:///a.md', 'bucket': 'Resource', 'why': ''}
    assert '```python' in view and 'plain code stays code' in view
    assert 'buckets:' not in section.text and '[Interactive visual, "Which is which?": Learners sort 2 cards into: Tool, Resource.]' in section.text
    assert 'buckets:' in section.body  # offline tutoring and retrieval keep the authored text, which skips fenced blocks


def test_visual_blocks_report_mistakes_when_the_lesson_is_saved():
    def broken(block):
        return VISUAL_LESSON.replace(VISUAL_LESSON[VISUAL_LESSON.index('```visual'):VISUAL_LESSON.index('```python')], block + '\n\n')
    cases = [
        ('```visual spinner\n```', 'Unknown visual "spinner"'),
        ('```visual sort\nbuckets: [a, b\n```', 'not valid YAML'),
        ('```visual sort\nbuckets: [a, b]\nitems:\n  - {text: x, bucket: c}\n  - {text: y, bucket: a}\n```', r'items\[1\]\.bucket must be one of the buckets'),
        ('```visual sort\nbuckets: [a, b]\nitems: []\nsurprise: 1\n```', 'unknown option surprise'),
        ('```visual sequence\nactors: [A, B]\nsteps:\n  - {from: A, to: C, label: hi}\n```', r'steps\[1\]\.to must be one of the actors'),
        ('```visual code-trace\ncode: "x = 1"\nsteps:\n  - {line: 3, note: n}\n```', 'within the 1 lines'),
        ('```visual code-map\nleft: {code: abc}\nright: {code: xyz}\nlinks:\n  - {left: q, label: L}\n```', 'appears in the left code'),
        ('```visual files\nfiles:\n  - {path: ../secret}\n```', 'relative path'),
        ('```visual agent-loop\nsteps:\n  - {tool: t, result: r}\n```', 'last step must be the final answer'),
    ]
    for block, message in cases:
        with pytest.raises(curriculum.ModuleError, match=f'Section 1: .*{message}'):
            curriculum.parse_module(broken(block))


def test_builtin_lessons_use_visuals_the_browser_knows():
    script = (Path(curriculum.__file__).parent/'static'/'hk-visuals.js').read_text(encoding='utf-8')
    block = script[script.index('Object.assign(HK.visuals, {'):].split('{', 1)[1].split('}', 1)[0]
    registered = {entry.split(':')[0].strip().strip("'") for entry in block.split(',') if entry.strip()}
    assert registered == set(visuals.VISUALS)
    used = {name for module in curriculum.builtin_modules().values() for section in module.sections
            for name in re.findall(r'^```visual ([a-z-]+)$', section.view, re.M)}
    assert used == set(visuals.VISUALS)  # every visual appears in at least one built-in lesson
    for module in curriculum.builtin_modules().values():  # every built-in section teaches with at least one visual
        assert all(section.visuals for section in module.sections), (module.id, [s.visuals for s in module.sections])


def test_offline_grading_and_plans():
    module = curriculum.builtin_modules()['agents-101']
    four = module.checkpoint('four-parts')
    assert curriculum.grade_offline(four, 'It calls tools in a loop until the goal is done')['passed']
    failed = curriculum.grade_offline(four, 'it is clever')
    assert not failed['passed'] and 'Think about' in failed['feedback']
    assert not curriculum.grade_offline(module.checkpoint('model-alone'), 'nonsense')['passed']
    plan = curriculum.plan_for('advanced', list(curriculum.builtin_modules().values()))
    assert {p['recommended'] for p in plan if p['level'] == 'beginner'} == {False}


# ---------------------------------------------------------------- schedule

def test_schedules_validate_and_compute_phases():
    phases = schedule.default_schedule('hackathon', START)
    assert schedule.validate_schedule(phases, 'hackathon') == phases
    assert schedule.current_phase(phases, START - 7200)['state'] == 'upcoming'
    assert schedule.current_phase(phases, START + 60)['phase']['kind'] == 'kickoff'
    assert schedule.current_phase(phases, phases[-1]['end'] + 1)['state'] == 'ended'
    overlapping = [dict(p) for p in phases]
    overlapping[2]['start'] = overlapping[1]['start']
    with pytest.raises(schedule.ScheduleError, match='overlaps'):
        schedule.validate_schedule(overlapping, 'hackathon')
    with pytest.raises(schedule.ScheduleError, match='Building'):
        schedule.validate_schedule([p for p in phases if p['kind'] != 'judging'], 'hackathon')
    plan = schedule.milestones(phases, {'teams': True, 'submissions': True}, {'checkin_rounds': 2, 'veto_minutes': 15})
    keys = [m['key'] for m in plan]
    assert keys.index('checkin:1') < keys.index('checkin:2') < keys.index('start:judging') < keys.index('results') < keys.index('close')
    with pytest.raises(schedule.ScheduleError, match='time zone'):
        schedule.parse_local('2030-01-01T09:00', 'Mars/Olympus')


# ---------------------------------------------------------------- jobs and scheduler

def test_dedupe_merges_queued_jobs_only(tmp_path):
    store = Store(tmp_path/'db.sqlite')
    assert enqueue(store, 'tutor', None, {}, 1.0, dedupe='tutor:p') is not None
    assert enqueue(store, 'tutor', None, {}, 1.0, dedupe='tutor:p') is None
    job = claim(store, 'w1', 2.0)
    assert job and job['status'] == 'running'
    assert enqueue(store, 'tutor', None, {}, 3.0, dedupe='tutor:p') is not None  # a new message while the reply runs


def test_expired_leases_are_reclaimed(tmp_path):
    store = Store(tmp_path/'db.sqlite')
    enqueue(store, 'x', None, {}, 1.0)
    first = claim(store, 'w1', 2.0, lease=10)
    assert claim(store, 'w2', 5.0) is None
    second = claim(store, 'w2', 13.0)
    assert second['id'] == first['id'] and second['worker'] == 'w2' and second['attempts'] == 2


def test_failures_retry_then_unblock_the_participant(tmp_path, monkeypatch):
    clock = Clock()
    hk = make_hk(tmp_path, clock)
    _, _, event = live_event(hk)
    person, _, _ = join(hk, event)
    calls = []

    def broken(hk_, payload):
        calls.append(payload)
        raise RuntimeError('boom')
    monkeypatch.setitem(HANDLERS, 'tutor', broken)
    hk.tutor_send(person, 'ask', 'hello?', '', 0)
    for _ in range(3):
        assert run_one(hk, 'w')
        clock.t += 1000
    assert len(calls) == 3
    assert hk.store.scalar("SELECT status FROM jobs WHERE kind='tutor'") == 'failed'
    last = hk.tutor_messages(person)['messages'][-1]
    assert last['role'] == 'tutor' and last['source'] == 'error'
    assert not hk.tutor_pending(person['id'])


def test_retry_does_not_fail_until_attempts_run_out(tmp_path, monkeypatch):
    clock = Clock()
    hk = make_hk(tmp_path, clock)
    monkeypatch.setitem(HANDLERS, 'wait', lambda hk_, p: (_ for _ in ()).throw(Retry(30)))
    hk.enqueue('wait', None, {}, max_attempts=2)
    run_one(hk, 'w')
    assert hk.store.one('SELECT status, run_after FROM jobs')['status'] == 'queued'
    clock.t += 31
    run_one(hk, 'w')
    assert hk.store.scalar('SELECT status FROM jobs') == 'failed'


def test_only_one_scheduler_leads_and_milestones_run_once(tmp_path):
    clock = Clock()
    hk = make_hk(tmp_path, clock)
    _, _, event = live_event(hk)
    a, b = Scheduler(hk, 'a'), Scheduler(hk, 'b')
    assert a.tick() == 1 and b.tick() == 0  # registration; b is not the leader
    assert a.tick() == 0  # already started: never twice
    drain(hk)
    at_phase(hk, clock, event['id'], 'kickoff')
    assert b.tick() == 1  # a stopped renewing its lease, so b took over
    assert a.tick() == 0 and b.tick() == 0
    drain(hk)
    assert [x['title'] for x in hk.announcements(event['id'])] == ["We're starting", 'Welcome!']


def test_stale_milestones_skip_announcements_but_keep_their_effects(tmp_path):
    clock = Clock()
    hk = make_hk(tmp_path, clock)
    organizer_id, _, event = live_event(hk)
    join(hk, event, 'A', track='mcp-server')
    join(hk, event, 'B', track='mcp-server', client='10.0.0.2')
    building = at_phase(hk, clock, event['id'], 'building', offset=3 * 3600)  # the server was down for hours
    Scheduler(hk, 's').tick()
    drain(hk)
    assert hk.store.scalar('SELECT COUNT(*) FROM teams') == 1  # teams still formed
    assert 'Start building' not in [a['title'] for a in hk.announcements(event['id'])]
    assert 'late' in hk.store.scalar("SELECT note FROM milestones WHERE key='start:building'")
    assert building

"""A whole simulated hackathon, the CLI, and the served app in a real process."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import httpx
import pytest

from researchrelay import cli
from researchrelay.hackathon.demo import run_demo
from researchrelay.hackathon.store import Store


def test_demo_runs_a_complete_event_without_failures(tmp_path):
    summary = run_demo(tmp_path/'demo')
    assert summary['participants'] == 12 and summary['status'] == 'ended' and summary['results_state'] == 'published'
    assert summary['announcements'][:4] == ['Welcome!', "We're starting", 'Learning time', 'Start building']
    assert summary['announcements'][-1] == 'Results are in'
    assert sum(len(t['members']) for t in summary['teams']) == 12
    assert all(2 <= len(t['members']) <= 4 for t in summary['teams'])
    assert summary['ranking'] and summary['playbook'] and summary['model_calls'] == 0
    store = Store(tmp_path/'demo'/'hackathon.db')
    assert store.scalar("SELECT COUNT(*) FROM jobs WHERE status != 'done'") == 0
    assert store.scalar("SELECT COUNT(*) FROM activity WHERE level='error'") == 0
    assert store.scalar("SELECT COUNT(*) FROM insights WHERE kind='retrospective'") == 1
    with pytest.raises(ValueError, match='not empty'):
        run_demo(tmp_path/'demo')


def test_cli_organizers_events_and_backup(tmp_path, capsys):
    home = str(tmp_path/'home')
    cli.main(['hackathon', 'organizer', 'add', '--home', home, '--name', 'Ada'])
    added = json.loads(capsys.readouterr().out)
    assert added['key'].startswith('org_')
    cli.main(['hackathon', 'organizer', 'list', '--home', home])
    assert json.loads(capsys.readouterr().out)[0]['name'] == 'Ada'
    cli.main(['hackathon', 'events', '--home', home])
    assert json.loads(capsys.readouterr().out) == []
    cli.main(['hackathon', 'backup', '--home', home, '--to', str(tmp_path/'copy.db')])
    assert Store(tmp_path/'copy.db').scalar('SELECT COUNT(*) FROM organizers') == 1
    with pytest.raises(SystemExit):
        cli.main(['hackathon', 'status', '--home', home, '--event', 'evt_missing'])


def test_serving_beyond_loopback_requires_https(tmp_path):
    with pytest.raises(SystemExit):
        cli.main(['hackathon', 'serve', '--home', str(tmp_path/'h'), '--host', '0.0.0.0'])


def free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def test_served_app_starts_prints_the_first_key_and_runs_agents(tmp_path):
    port = free_port()
    env = {k: v for k, v in os.environ.items() if not k.startswith('RESEARCHRELAY_')}
    env.update(RESEARCHRELAY_HACKATHON_GITHUB_CLIENT_ID='', RESEARCHRELAY_HACKATHON_GITHUB_CLIENT_SECRET='')  # .env must not turn on GitHub sign-in
    process = subprocess.Popen([sys.executable, '-m', 'researchrelay', 'hackathon', 'serve', '--home', str(tmp_path/'h'), '--port', str(port),
                                '--agent-threads', '2'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                               cwd=Path(__file__).resolve().parents[1])
    try:
        lines = []
        while not any(line.strip() == '}' for line in lines):
            line = process.stdout.readline()
            assert line, process.stderr.read()
            lines.append(line)
        banner = json.loads(''.join(lines))
        assert banner['organizer_key'].startswith('org_')
        base = f'http://127.0.0.1:{port}'
        for _ in range(100):
            try:
                if httpx.get(f'{base}/api/health', timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        health = httpx.get(f'{base}/api/health').json()
        assert health['agent']['workers'] == 2
        with httpx.Client(base_url=base, headers={'X-Hackathon': '1'}) as org, httpx.Client(base_url=base, headers={'X-Hackathon': '1'}) as person:
            assert org.post('/api/org/login', json={'key': banner['organizer_key']}).status_code == 200
            event = org.post('/api/org/events', json={'name': 'Live check', 'kind': 'course', 'start': '2026-01-01T09:00', 'timezone': 'UTC'}).json()
            org.patch(f'/api/org/events/{event["id"]}', json={'regenerate_start': time.strftime('%Y-%m-%dT%H:%M', time.gmtime(time.time() - 3600))})
            assert org.post(f'/api/org/events/{event["id"]}/status', json={'status': 'live'}).status_code == 200
            assert person.post('/api/join', json={'code': event['join_code'], 'name': 'Grace', 'level': 'beginner'}).status_code == 200
            person.post('/api/tutor', json={'mode': 'ask', 'text': 'What is an MCP server?', 'module_id': 'mcp-basics'})
            for _ in range(100):  # background worker threads answer without any drain() call
                messages = person.get('/api/tutor').json()['messages']
                if messages and messages[-1]['role'] == 'tutor':
                    break
                time.sleep(0.1)
            assert messages[-1]['role'] == 'tutor'
            assert person.get('/learn').status_code == 200
    finally:
        process.terminate()
        process.wait(timeout=20)

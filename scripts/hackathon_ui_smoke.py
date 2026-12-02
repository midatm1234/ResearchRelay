"""Browser check of the hackathon pages: organizer console and participant portal, end to end.

Requires the browser extra (`python -m pip install -e ".[browser]"`) and either
`python -m playwright install chromium` or an installed Chrome passed with --browser.

    python scripts/hackathon_ui_smoke.py --browser "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --out .runtime/ui-smoke

Starts its own server on a free port with a fresh data folder, uses the built-in
(offline) agent, fails on any page error, and saves screenshots to --out.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import httpx
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def start_server(home: Path, port: int, log: Path) -> tuple[subprocess.Popen, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith('RESEARCHRELAY_')}
    env.update(RESEARCHRELAY_HACKATHON_GITHUB_CLIENT_ID='', RESEARCHRELAY_HACKATHON_GITHUB_CLIENT_SECRET='')  # .env must not turn on GitHub sign-in
    process = subprocess.Popen([sys.executable, '-m', 'researchrelay', 'hackathon', 'serve', '--home', str(home), '--port', str(port),
                                '--agent-threads', '2'], stdout=subprocess.PIPE, stderr=log.open('w'), text=True, env=env, cwd=ROOT)
    lines = []
    while not any(line.strip() == '}' for line in lines):
        line = process.stdout.readline()
        if not line:
            raise SystemExit(f'server did not start; see {log}')
        lines.append(line)
    key = json.loads(''.join(lines))['organizer_key']
    for _ in range(100):
        try:
            if httpx.get(f'http://127.0.0.1:{port}/api/health', timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    return process, key


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--browser', help='Path to a Chrome/Chromium executable (default: Playwright\'s chromium)')
    parser.add_argument('--out', default='.runtime/hackathon-ui-smoke')
    parser.add_argument('--headed', action='store_true')
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix='hackathon-ui-'))
    port = free_port()
    process, key = start_server(home, port, out/'server.log')
    base = f'http://127.0.0.1:{port}'
    problems: list[str] = []
    try:
        with sync_playwright() as p:
            launch = {'headless': not args.headed, **({'executable_path': args.browser} if args.browser else {})}
            browser = p.chromium.launch(**launch)

            def context(name: str, width: int = 1280):
                ctx = browser.new_context(viewport={'width': width, 'height': 900}, timezone_id='UTC')
                page = ctx.new_page()
                page.on('pageerror', lambda error: problems.append(f'{name}: {error}'))
                page.on('console', lambda msg: problems.append(f'{name} console: {msg.text}') if msg.type == 'error' else None)
                page.on('dialog', lambda dialog: dialog.accept())
                return page

            # ---------------- organizer: sign in, create an event, go live
            org = context('organizer')
            org.goto(f'{base}/organize')
            org.fill('#key', key)
            org.click('#login-form button[type=submit]')
            expect(org.get_by_role('heading', name='Run your first event')).to_be_visible()
            org.get_by_role('button', name='Create an event').click()
            dialog = org.locator('dialog')
            dialog.locator('input[type=text]').first.fill('Agents Day')
            dialog.locator('input[value=hackathon]').check()
            kickoff = (datetime.now(timezone.utc) - timedelta(minutes=40)).strftime('%Y-%m-%dT%H:%M')
            dialog.locator('input[type=datetime-local]').fill(kickoff)
            dialog.locator('input[list]').fill('UTC')
            dialog.get_by_role('button', name='Create event').click()
            expect(org.get_by_role('heading', name='What to teach')).to_be_visible()
            schedule_card = org.locator('.card').filter(has=org.get_by_role('heading', name='Schedule', exact=True))
            expect(schedule_card.locator('.phase-row')).to_have_count(6)
            org.screenshot(path=str(out/'organizer-setup.png'), full_page=True)
            org.get_by_role('tab', name='Access & keys').click()
            expect(org.get_by_role('heading', name='Agent model')).to_be_visible()
            org.get_by_role('button', name='Add resource').click()
            resource = org.locator('.card.flat').last
            resource.locator('input[type=text]').first.fill('Event API key')
            resource.locator('input[type=password]').fill('sk-shared-event-key-0001')
            org.get_by_role('button', name='Save resources').click()
            expect(org.locator('.toast').last).to_contain_text('Saved')
            org.screenshot(path=str(out/'organizer-access.png'), full_page=True)
            org.get_by_role('tab', name='Overview').click()
            org.get_by_role('button', name='Go live').click()
            expect(org.locator('.badge', has_text='live').first).to_be_visible()
            code = org.locator('.code-big').inner_text().strip()
            assert len(code) == 14, code

            # ---------------- participant: join, learn, ask the tutor, team
            person = context('participant', width=1280)
            person.goto(f'{base}/?code={code}')
            person.get_by_role('button', name='Continue').click()
            expect(person.get_by_role('heading', name='Agents Day')).to_be_visible()
            person.fill('#name', 'Grace')
            person.locator('input[value=beginner]').check()
            person.locator('#track').select_option('mcp-server')
            person.get_by_role('button', name='Join the event').click()
            expect(person.get_by_role('heading', name="You're in!")).to_be_visible()
            assert len(person.locator('#resume-display').inner_text().strip()) == 9  # personal code, for example ABCD-EFGH
            person.screenshot(path=str(out/'participant-joined.png'))
            person.get_by_role('link', name='Go to the event').click()
            expect(person.get_by_role('heading', name='Hi Grace')).to_be_visible()
            expect(person.get_by_role('heading', name='Announcements')).to_be_visible()
            person.screenshot(path=str(out/'participant-home.png'), full_page=True)
            person.get_by_role('tab', name='Lessons').click()
            person.locator('.plan-item').first.click()
            expect(person.get_by_role('heading', name='What is an AI agent?')).to_be_visible()
            person.locator('.checkpoint input[type=radio]').nth(1).check()
            person.locator('.checkpoint').first.get_by_role('button', name='Check').click()
            expect(person.locator('.checkpoint .badge', has_text='Passed')).to_be_visible()
            expect(person.locator('.msg.tutor').last).to_contain_text('What is an AI agent?', timeout=15000)  # the welcome
            person.fill('#tutor-input', 'What is a context window?')
            person.press('#tutor-input', 'Enter')
            expect(person.locator('.msg.learner').last).to_contain_text('context window')
            expect(person.locator('.msg.tutor').last).to_contain_text('Context window', timeout=15000)
            person.locator('.msg.tutor .meta button[aria-label=Helpful]').last.click()
            person.screenshot(path=str(out/'participant-lesson.png'))  # viewport: sticky header and tutor as people see them
            overlaps = person.evaluate('''() => { const m = [...document.querySelectorAll('#tutor-log > *')].map(e => e.getBoundingClientRect());
                return m.some((r, i) => i && r.top < m[i-1].bottom - 1); }''')
            if overlaps:
                problems.append('tutor messages overlap')
            person.locator('.lesson-body h2').click()  # arrow keys move between sections when no field has focus
            for n in (2, 3, 4):
                person.keyboard.press('ArrowRight')
                expect(person.get_by_text(f'Section {n} of 4')).to_be_visible()
            expect(person.get_by_role('link', name='Start next lesson')).to_be_visible()
            person.screenshot(path=str(out/'participant-lesson-end.png'), full_page=True)
            person.get_by_role('tab', name='Ask').click()
            expect(person.get_by_role('heading', name='Ask a question')).to_be_visible()
            person.locator('#view textarea').fill('Is there lunch?')
            person.get_by_role('button', name='Ask', exact=True).click()
            expect(person.locator('#view .list li').first).to_contain_text('Is there lunch?')
            person.get_by_role('tab', name='Team').click()
            person.get_by_role('button', name='Create team').click()
            expect(person.get_by_text('Team code')).to_be_visible()
            person.screenshot(path=str(out/'participant-team.png'), full_page=True)
            person.get_by_role('tab', name='Resources').click()
            expect(person.get_by_text('sk-shared-event-key-0001')).to_be_visible()
            person.get_by_role('tab', name='Feedback').click()
            person.locator('.stars button').nth(4).click()
            person.locator('#view').get_by_role('button', name='Send', exact=True).click()
            expect(person.locator('.toast').last).to_contain_text('Thank you')
            person.goto(f'{base}/')  # the join page offers a way straight back in
            expect(person.locator('#already')).to_contain_text('Agents Day')
            person.locator('#already').get_by_role('link', name='Continue').click()
            expect(person.get_by_role('heading', name='Hi Grace')).to_be_visible()

            # ---------------- organizer sees it all
            org.reload()
            expect(org.locator('.tile', has_text='Participants').locator('.value')).to_have_text('1')
            org.get_by_role('tab', name='People').click()
            expect(org.get_by_role('cell', name='Grace', exact=True)).to_be_visible()
            org.get_by_role('tab', name='Questions').click()
            expect(org.get_by_text('Is there lunch?')).to_be_visible()
            org.get_by_role('tab', name='Teams & judging').click()
            expect(org.get_by_role('heading', name='1 team', exact=True)).to_be_visible()
            org.get_by_role('tab', name='Learning').click()
            expect(org.get_by_role('heading', name='Teaching notes')).to_be_visible()
            org.get_by_role('tab', name='Overview').click()
            expect(org.get_by_role('heading', name='What the agent does, and when')).to_be_visible()
            org.screenshot(path=str(out/'organizer-overview.png'), full_page=True)
            org.get_by_role('button', name='Present').first.click()
            screen = org.locator('.present')
            expect(screen.locator('.code')).to_have_text(code)
            expect(screen.locator('.qr svg path')).to_have_count(1)
            org.screenshot(path=str(out/'organizer-present.png'))
            org.keyboard.press('Escape')
            expect(screen).to_have_count(0)
            # A draft announcement survives the overview's automatic refresh, then posts.
            announce = org.locator('form', has=org.get_by_role('heading', name='Announce to everyone'))
            announce.locator('input[type=text]').fill('Lunch is here')
            org.wait_for_timeout(9000)
            expect(announce.locator('input[type=text]')).to_have_value('Lunch is here')
            announce.locator('textarea').fill('Pizza in the atrium.')
            announce.get_by_role('button', name='Post announcement').click()
            posted = org.locator('.card', has=org.get_by_role('heading', name='Posted announcements'))
            expect(posted).to_contain_text('Lunch is here')
            org.locator('[data-route=library]').click()
            expect(org.get_by_role('heading', name='Lesson library')).to_be_visible()
            org.locator('.list li', has_text='Open Knowledge Format').get_by_role('button', name='Preview').click()
            expect(org.locator('dialog h2', has_text='Open Knowledge Format')).to_be_visible()

            # ---------------- phone width
            phone = context('phone', width=390)
            phone.context.add_cookies(person.context.cookies())
            phone.goto(f'{base}/learn')
            expect(phone.get_by_role('heading', name='Hi Grace')).to_be_visible()
            width = phone.evaluate('document.documentElement.scrollWidth')
            if width > 400:
                problems.append(f'phone layout scrolls horizontally ({width}px)')
            phone.screenshot(path=str(out/'participant-phone.png'), full_page=True)
            browser.close()
    finally:
        process.terminate()
        process.wait(timeout=20)
    if problems:
        print(json.dumps({'ok': False, 'problems': problems}, indent=2))
        raise SystemExit(1)
    print(json.dumps({'ok': True, 'screenshots': str(out)}, indent=2))


if __name__ == '__main__':
    main()

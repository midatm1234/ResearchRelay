"""Organizer sign-in with GitHub: the OAuth round trip, who may sign in, and upgrading key-only databases."""
import base64
import hashlib
import sqlite3
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient
import httpx
import pytest

from researchrelay.hackathon.api import create_app
from researchrelay.hackathon.github_signin import GitHubSignIn, github_username
from researchrelay.hackathon.security import SecretBox
from researchrelay.hackathon.service import HackathonError
from researchrelay.hackathon.store import MIGRATIONS

from hackathon_support import Clock, make_hk

H = {'X-Hackathon': '1'}


class FakeGitHub:
    """GitHub's token and user endpoints; `account` is who the next sign-in turns out to be."""

    def __init__(self):
        self.account = {'id': 101, 'login': 'ada-l', 'name': 'Ada Lovelace'}
        self.exchanges = []
        self.token_status = 200
        self.offline = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.offline:
            raise httpx.ConnectError('offline', request=request)
        if request.url == 'https://github.com/login/oauth/access_token':
            form = parse_qs(request.content.decode())
            self.exchanges.append({k: v[0] for k, v in form.items()})
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={'error': 'bad_verification_code'})
            return httpx.Response(200, json={'access_token': 'gho_token', 'token_type': 'bearer', 'scope': ''})
        if request.url == 'https://api.github.com/user':
            assert request.headers['authorization'] == 'Bearer gho_token'
            return httpx.Response(200, json=self.account)
        return httpx.Response(404)


@pytest.fixture
def site(tmp_path):
    clock = Clock()
    hk = make_hk(tmp_path, clock)
    fake = FakeGitHub()
    github = GitHubSignIn('client-id', 'client-secret', 'http://testserver', hk.box, clock=clock, transport=httpx.MockTransport(fake))
    app = create_app(hk, agent_threads=0, address='http://testserver', github=github)
    with TestClient(app, headers=H, follow_redirects=False) as browser:
        yield {'hk': hk, 'clock': clock, 'github': fake, 'browser': browser, 'app': app}
    hk.close()


def sign_in(browser, error=None):
    """Start sign-in, check what is sent to GitHub, and come back as GitHub would. Returns where it lands."""
    start = browser.get('/api/org/github/login')
    assert start.status_code == 303
    sent = urlparse(start.headers['location'])
    assert f'{sent.scheme}://{sent.netloc}{sent.path}' == 'https://github.com/login/oauth/authorize'
    query = {k: v[0] for k, v in parse_qs(sent.query).items()}
    assert query['client_id'] == 'client-id' and query['redirect_uri'] == 'http://testserver/api/org/github/callback'
    assert 'scope' not in query and query['code_challenge_method'] == 'S256'
    assert 'hk_gh' in browser.cookies
    back = browser.get('/api/org/github/callback', params={'error': error} if error else {'code': 'one-time', 'state': query['state']})
    assert back.status_code == 303
    assert 'hk_gh' not in browser.cookies  # the pending cookie is used once
    return back.headers['location'], query


def test_session_reports_github_and_an_added_organizer_signs_in(site):
    hk, browser, fake = site['hk'], site['browser'], site['github']
    assert browser.get('/api/org/session').json() == {'organizer': None, 'github': True,
                                                      'github_callback': 'http://testserver/api/org/github/callback'}
    organizer_id, key = hk.add_organizer(github='@Ada-L')
    assert key is None
    landed, query = sign_in(browser)
    assert landed == '/organize'
    assert browser.get('/api/org/session').json()['organizer'] == {'id': organizer_id, 'name': 'Ada-L'}
    assert browser.get('/api/org/events').status_code == 200
    # The verifier sent with the code matches the challenge sent to GitHub, and the token is not kept.
    exchange = fake.exchanges[-1]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(exchange['code_verifier'].encode()).digest()).decode().rstrip('=')
    assert challenge == query['code_challenge'] and exchange['code'] == 'one-time'
    assert exchange['redirect_uri'] == 'http://testserver/api/org/github/callback'
    row = hk.store.one('SELECT * FROM organizers WHERE id=?', (organizer_id,))
    assert row['github_id'] == 101 and row['github_login'] == 'ada-l' and row['key_hash'] is None and row['last_login']
    assert 'gho_token' not in (hk.home/'hackathon.db').read_bytes().decode('latin-1')
    # A GitHub organizer has no key to sign in with.
    assert browser.post('/api/org/login', json={'key': ''}).status_code == 401


def test_people_who_are_not_organizers_are_turned_away(site):
    hk, browser = site['hk'], site['browser']
    landed, _ = sign_in(browser)
    assert landed == '/organize?signin=not-organizer&login=ada-l'
    assert browser.get('/api/org/session').json()['organizer'] is None
    # Revoked organizers are refused too.
    organizer_id, _ = hk.add_organizer(github='ada-l')
    hk.revoke_organizer(organizer_id)
    assert sign_in(browser)[0].startswith('/organize?signin=not-organizer')


def test_the_account_is_bound_by_id_after_the_first_sign_in(site):
    hk, browser, fake = site['hk'], site['browser'], site['github']
    organizer_id, _ = hk.add_organizer('Ada', github='ada-l')
    assert sign_in(browser)[0] == '/organize'
    browser.post('/api/org/logout')
    fake.account = {'id': 101, 'login': 'ada-renamed'}  # renamed on GitHub: still Ada
    assert sign_in(browser)[0] == '/organize'
    assert hk.store.scalar('SELECT github_login FROM organizers WHERE id=?', (organizer_id,)) == 'ada-renamed'
    browser.post('/api/org/logout')
    fake.account = {'id': 202, 'login': 'ada-l'}  # someone else took the old username
    assert sign_in(browser)[0].startswith('/organize?signin=not-organizer')


def test_failed_round_trips_sign_no_one_in(site):
    hk, browser, fake, clock = site['hk'], site['browser'], site['github'], site['clock']
    hk.add_organizer(github='ada-l')
    assert sign_in(browser, error='access_denied')[0] == '/organize?signin=cancelled'
    # A callback without the browser's pending cookie, or with another state, is refused before any exchange.
    with TestClient(site['app'], headers=H, follow_redirects=False) as other:
        assert other.get('/api/org/github/callback', params={'code': 'x', 'state': 'y' * 40}).headers['location'] == '/organize?signin=expired'
    assert browser.get('/api/org/github/login').status_code == 303
    assert browser.get('/api/org/github/callback', params={'code': 'x', 'state': 'forged'}).headers['location'] == '/organize?signin=expired'
    # The pending cookie lapses after ten minutes.
    state = parse_qs(urlparse(browser.get('/api/org/github/login').headers['location']).query)['state'][0]
    clock.t += 601
    assert browser.get('/api/org/github/callback', params={'code': 'x', 'state': state}).headers['location'] == '/organize?signin=expired'
    assert fake.exchanges == []
    fake.token_status = 401
    assert sign_in(browser)[0] == '/organize?signin=failed'
    fake.token_status, fake.offline = 200, True
    assert sign_in(browser)[0] == '/organize?signin=unavailable'
    assert browser.get('/api/org/session').json()['organizer'] is None


def test_sign_in_starts_from_the_registered_address_and_needs_configuration(tmp_path):
    hk = make_hk(tmp_path, Clock())
    github = GitHubSignIn('client-id', 'client-secret', 'http://127.0.0.1:8100', hk.box)
    with TestClient(create_app(hk, agent_threads=0, github=github), headers=H, follow_redirects=False) as browser:
        # Opened as http://testserver (like localhost vs 127.0.0.1): restart on the address GitHub returns to.
        assert browser.get('/api/org/github/login').headers['location'] == 'http://127.0.0.1:8100/api/org/github/login'
    unset = GitHubSignIn('', '', 'http://testserver', hk.box)
    with TestClient(create_app(hk, agent_threads=0, github=unset), headers=H, follow_redirects=False) as browser:
        # Not set up: the sign-in page still learns which callback URL to register.
        assert browser.get('/api/org/session').json() == {'organizer': None, 'github': False,
                                                          'github_callback': 'http://testserver/api/org/github/callback'}
        assert browser.get('/api/org/github/login').headers['location'] == '/organize?signin=unconfigured'
    all_interfaces = GitHubSignIn('id', 'secret', 'http://0.0.0.0:8100', hk.box)
    assert not all_interfaces.configured and not all_interfaces.address_usable
    hk.close()


def test_adding_github_organizers(tmp_path):
    hk = make_hk(tmp_path, Clock())
    assert github_username('@octo-cat') == 'octo-cat'
    for bad in ('', '-x', 'a--b', 'a_b', 'x' * 40, 'evil/../x'):
        with pytest.raises(ValueError):
            github_username(bad)
    with pytest.raises(HackathonError):
        hk.add_organizer(github='not valid')
    hk.add_organizer(github='Octo-Cat')
    with pytest.raises(HackathonError, match='already'):
        hk.add_organizer(github='octo-cat')
    _, key = hk.add_organizer('Grace')
    assert key.startswith('org_')
    assert [(o['name'], o['sign_in'], o['github_login']) for o in hk.organizers()] == [('Octo-Cat', 'github', 'Octo-Cat'), ('Grace', 'key', None)]
    hk.close()


def test_key_only_databases_upgrade_and_keep_their_keys(tmp_path):
    home = tmp_path/'home'
    home.mkdir()
    box = SecretBox(home/'secret.key')
    old = sqlite3.connect(home/'hackathon.db')
    for statement in [part.strip() for part in MIGRATIONS[0].split(';') if part.strip()]:
        old.execute(statement)
    old.execute("INSERT INTO organizers(id, name, key_hash, created_at) VALUES('org_old', 'Ada', ?, 1)", (box.digest('org_secret'),))
    old.execute('PRAGMA user_version=1')
    old.commit()
    old.close()
    hk = make_hk(tmp_path, Clock())  # opens the same home and migrates its version-1 database
    assert hk.store.scalar('PRAGMA user_version') == len(MIGRATIONS)
    assert hk.organizer_login('org_secret', 'test')[0] == {'id': 'org_old', 'name': 'Ada'}
    assert hk.organizers()[0]['sign_in'] == 'key'
    hk.close()

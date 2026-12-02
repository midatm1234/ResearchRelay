"""Organizer sign-in with GitHub (the OAuth web flow), used only to learn who is signing in.

* No scopes are requested, so the grant covers public profile data only. The access token
  reads the account once and is then dropped; it is never stored.
* The state value and the PKCE verifier travel in an encrypted HttpOnly cookie that lapses
  after ten minutes, so a callback completes only in the browser that started sign-in.
* Who may sign in is decided by `Hackathon.organizer_github_login`: organizers are matched by
  GitHub's numeric account ID once they have signed in, and before that by the username
  they were added with.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from typing import Callable
from urllib.parse import urlencode, urlparse

import httpx

from .security import SecretBox

AUTHORIZE = 'https://github.com/login/oauth/authorize'
TOKEN = 'https://github.com/login/oauth/access_token'
USER = 'https://api.github.com/user'
LOGIN_PATH = '/api/org/github/login'
CALLBACK_PATH = '/api/org/github/callback'
PENDING_SECONDS = 600
USERNAME = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$')


def github_username(text: str) -> str:
    """A GitHub username as typed (a leading @ is fine), or ValueError."""
    login = (text or '').strip().removeprefix('@')
    if not USERNAME.match(login):
        raise ValueError(f'"{text}" is not a GitHub username')
    return login


class SignInError(Exception):
    """`code` selects the message the console shows: cancelled, expired, failed or unavailable."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class GitHubSignIn:
    def __init__(self, client_id: str, client_secret: str, address: str, box: SecretBox, *,
                 clock: Callable[[], float] = time.time, transport: httpx.BaseTransport | None = None):
        self.client_id = (client_id or '').strip()
        self._client_secret = (client_secret or '').strip()
        self.address = (address or '').rstrip('/')
        self.box = box
        self.clock = clock
        self.transport = transport

    @classmethod
    def from_env(cls, address: str, box: SecretBox, clock: Callable[[], float] = time.time) -> 'GitHubSignIn':
        return cls(os.getenv('RESEARCHRELAY_HACKATHON_GITHUB_CLIENT_ID', ''), os.getenv('RESEARCHRELAY_HACKATHON_GITHUB_CLIENT_SECRET', ''),
                   address, box, clock=clock)

    @property
    def requested(self) -> bool:
        """A client ID and secret are set (whether or not the address can use them)."""
        return bool(self.client_id and self._client_secret)

    @property
    def address_usable(self) -> bool:
        """Browsers can reach this address, so GitHub can return to it (not 0.0.0.0, which only binds)."""
        target = urlparse(self.address)
        return (target.scheme in {'http', 'https'} and bool(target.hostname) and target.hostname not in {'0.0.0.0', '::'}
                and not target.path and not target.query)

    @property
    def configured(self) -> bool:
        return self.requested and self.address_usable

    @property
    def redirect_uri(self) -> str:
        return self.address + CALLBACK_PATH

    def begin(self) -> tuple[str, str]:
        """The GitHub authorization URL to send the browser to, and the value of its pending cookie."""
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        pending = self.box.encrypt(json.dumps({'state': state, 'verifier': verifier, 'at': self.clock()})).decode()
        query = urlencode({'client_id': self.client_id, 'redirect_uri': self.redirect_uri, 'state': state,
                           'code_challenge': challenge, 'code_challenge_method': 'S256', 'allow_signup': 'false'})
        return f'{AUTHORIZE}?{query}', pending

    def finish(self, code: str, state: str, pending: str | None) -> dict:
        """Exchange the callback's code and return the account: {'id', 'login', 'name'}."""
        try:
            saved = json.loads(self.box.decrypt((pending or '').encode()))
            fresh = 0 <= self.clock() - float(saved['at']) <= PENDING_SECONDS
            matches = hmac.compare_digest(str(saved['state']).encode(), (state or '').encode())
        except (ValueError, TypeError, KeyError):
            raise SignInError('expired') from None
        if not (fresh and matches):
            raise SignInError('expired')
        if not code or len(code) > 512:
            raise SignInError('failed')
        headers = {'Accept': 'application/json', 'User-Agent': 'ResearchRelay-Events'}
        try:
            with httpx.Client(transport=self.transport, timeout=20, trust_env=False, follow_redirects=False) as client:
                exchange = client.post(TOKEN, headers=headers, data={
                    'client_id': self.client_id, 'client_secret': self._client_secret, 'code': code,
                    'redirect_uri': self.redirect_uri, 'code_verifier': saved['verifier']})
                token = exchange.json().get('access_token') if exchange.status_code == 200 else None
                if not isinstance(token, str) or not token:
                    raise SignInError('failed')
                user = client.get(USER, headers={**headers, 'Accept': 'application/vnd.github+json', 'Authorization': f'Bearer {token}',
                                                 'X-GitHub-Api-Version': '2022-11-28'})
                account = user.json() if user.status_code == 200 else None
        except httpx.HTTPError:
            raise SignInError('unavailable') from None
        except (ValueError, AttributeError):
            raise SignInError('failed') from None
        if (not isinstance(account, dict) or type(account.get('id')) is not int or account['id'] <= 0
                or not isinstance(account.get('login'), str) or not USERNAME.match(account['login'])):
            raise SignInError('failed')
        name = account.get('name') if isinstance(account.get('name'), str) else ''
        return {'id': account['id'], 'login': account['login'], 'name': name.strip()[:80]}

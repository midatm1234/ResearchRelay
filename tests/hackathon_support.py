"""Shared helpers for hackathon tests: a controllable clock, a scripted model, and event setup."""
from __future__ import annotations

import json

from researchrelay.hackathon import Hackathon
from researchrelay.hackathon.llm import ModelError

START = 1_900_000_000.0  # a fixed instant; events are scheduled relative to it


class Clock:
    def __init__(self, t: float = START):
        self.t = t

    def __call__(self) -> float:
        return self.t


class FakeModel:
    """Factory and client in one: records every call and answers from a script per task name."""

    def __init__(self, **script):
        self.script = script
        self.calls: list[dict] = []

    def __call__(self, config):
        self.config = config
        return self

    def complete(self, system, user, schema, name, max_tokens=16000):
        payload = json.loads(user)
        self.calls.append({'task': name, 'system': system, 'payload': payload})
        answer = self.script.get(name)
        if answer is None:
            raise ModelError('not scripted', 'unavailable')
        if isinstance(answer, Exception):
            raise answer
        if callable(answer):
            answer = answer(payload)
        return answer, {'input_tokens': 100, 'output_tokens': 20}


def make_hk(tmp_path, clock=None, model=None, **kwargs) -> Hackathon:
    return Hackathon(tmp_path/'home', clock=clock or Clock(), model_factory=model, secret_key=None, **kwargs)


def live_event(hk: Hackathon, kind: str = 'hackathon', model: dict | None = None):
    """An organizer and a live event whose kickoff is one hour after START (registration is open at START)."""
    organizer_id, key = hk.add_organizer('Ada')
    # START is 2030-03-17 17:46:40 UTC, so registration (from 17:30 for a hackathon) is already open.
    event = hk.create_event(organizer_id, 'Agents Day', kind, '2030-03-17T18:30', 'UTC')
    hk.set_status(event['id'], 'live', organizer_id)
    if model:
        hk.set_model(event['id'], model.get('provider', 'openai'), model.get('model', 'test-model'), model.get('base_url', ''),
                     model.get('api_key', 'sk-test-secret-value-123456789'), False, organizer_id)
    return organizer_id, key, hk.organizer_view(event['id'])


def join(hk: Hackathon, event: dict, name: str = 'Grace', level: str = 'beginner', track: str = '', client: str = '10.0.0.1'):
    person, token, resume = hk.join(event['join_code'], client, name, '', level, 'learn agents', track)
    return person, token, resume


def at_phase(hk: Hackathon, clock: Clock, event_id: str, kind: str, offset: float = 60) -> dict:
    phase = next(p for p in hk.event(event_id)['schedule'] if p['kind'] == kind)
    clock.t = phase['start'] + offset
    return phase

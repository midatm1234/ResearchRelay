"""Event types, their default schedules, and the milestones the agent acts on.

The current phase is always computed from the schedule and the clock, never
stored, so editing times in the console takes effect immediately and a restart
cannot leave an event stuck in the wrong phase. Milestones are keyed so each one
runs at most once (see jobs.Scheduler).
"""
from __future__ import annotations

from datetime import datetime
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

PHASE_KINDS = {
    'registration': 'Registration',
    'kickoff': 'Kickoff',
    'learning': 'Learning',
    'building': 'Building',
    'judging': 'Judging',
    'closing': 'Wrap-up',
}
MINUTE, HOUR, DAY = 60, 3600, 86400

EVENT_TYPES = {
    'workshop': {
        'label': 'Workshop',
        'description': 'A guided learning session: kickoff, a few hours of lessons with the tutor, and a wrap-up. No teams or judging.',
        'phases': [('registration', -30*MINUTE, 0), ('kickoff', 0, 15*MINUTE), ('learning', 15*MINUTE, 3*HOUR),
                   ('closing', 3*HOUR, 3*HOUR + 20*MINUTE)],
        'features': {'teams': False, 'submissions': False},
        'modules': ['agents-101', 'tool-use', 'agent-skills', 'mcp-basics'],
    },
    'hackathon': {
        'label': 'Hackathon',
        'description': 'Learn the basics, then build in teams with agent check-ins, submit, and get judged against a rubric.',
        'phases': [('registration', -HOUR, 0), ('kickoff', 0, 20*MINUTE), ('learning', 20*MINUTE, 2*HOUR),
                   ('building', 2*HOUR, 6*HOUR + 30*MINUTE), ('judging', 6*HOUR + 30*MINUTE, 7*HOUR + 15*MINUTE),
                   ('closing', 7*HOUR + 15*MINUTE, 7*HOUR + 45*MINUTE)],
        'features': {'teams': True, 'submissions': True},
        'modules': ['agents-101', 'tool-use', 'context-engineering', 'agent-skills', 'mcp-basics', 'build-mcp-server', 'evals-safety'],
    },
    'build-sprint': {
        'label': 'Build sprint',
        'description': 'For people who know the basics: a short primer, a long build in teams, then judging.',
        'phases': [('registration', -30*MINUTE, 0), ('kickoff', 0, 15*MINUTE), ('learning', 15*MINUTE, 45*MINUTE),
                   ('building', 45*MINUTE, 4*HOUR + 45*MINUTE), ('judging', 4*HOUR + 45*MINUTE, 5*HOUR + 15*MINUTE),
                   ('closing', 5*HOUR + 15*MINUTE, 5*HOUR + 30*MINUTE)],
        'features': {'teams': True, 'submissions': True},
        'modules': ['build-mcp-server', 'multi-agent', 'evals-safety'],
    },
    'course': {
        'label': 'Self-paced course',
        'description': 'Lessons and the tutor stay open for days or weeks; people learn at their own pace. No teams or judging.',
        'phases': [('registration', -DAY, 0), ('learning', 0, 14*DAY), ('closing', 14*DAY, 14*DAY + HOUR)],
        'features': {'teams': False, 'submissions': False},
        'modules': ['agents-101', 'tool-use', 'context-engineering', 'agent-skills', 'mcp-basics', 'build-mcp-server',
                    'okf', 'multi-agent', 'evals-safety', 'earth-science-agents'],
    },
}

DEFAULT_TRACKS = [
    {'id': 'mcp-server', 'title': 'MCP server',
     'brief': 'Build an MCP server that gives an agent a useful new capability through two or three well-described tools.',
     'rubric': None},
    {'id': 'agent-skill', 'title': 'Agent skill',
     'brief': 'Write a skill (SKILL.md plus any scripts) that reliably teaches an agent a procedure your team repeats.',
     'rubric': None},
    {'id': 'agent', 'title': 'Small agent',
     'brief': 'Build an agent that uses tools in a loop with a clear goal, limits and a stopping condition.',
     'rubric': None},
]
DEFAULT_RUBRIC = [
    {'id': 'works', 'label': 'It works', 'weight': 30, 'guide': 'Evidence that it runs end to end: instructions, a demo, screenshots or test output.'},
    {'id': 'useful', 'label': 'Usefulness', 'weight': 25, 'guide': 'Solves a real problem someone has; clear who it is for.'},
    {'id': 'design', 'label': 'Design', 'weight': 20, 'guide': 'Clear tool/skill descriptions, sensible scope, good structure.'},
    {'id': 'safety', 'label': 'Safety', 'weight': 10, 'guide': 'Least privilege, secrets kept out of code, confirmation for risky actions.'},
    {'id': 'presentation', 'label': 'Presentation', 'weight': 15, 'guide': 'README explains what, why and how to run it.'},
]


class ScheduleError(ValueError):
    pass


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ScheduleError(f'Unknown time zone {name!r}; use an IANA name such as America/Denver or UTC') from None


def parse_local(text: str, timezone: str) -> float:
    """'2026-12-05T09:00' in the event's zone (or an ISO time with offset) to epoch seconds."""
    try:
        value = datetime.fromisoformat(str(text).strip().replace('Z', '+00:00'))
    except ValueError:
        raise ScheduleError(f'Not a date and time: {text!r}') from None
    if value.tzinfo is None:
        value = value.replace(tzinfo=zone(timezone))
    return value.timestamp()


def default_schedule(kind: str, start: float) -> list[dict]:
    if kind not in EVENT_TYPES:
        raise ScheduleError(f'Event type must be one of {", ".join(EVENT_TYPES)}')
    phases = []
    for kind_name, begin, end in EVENT_TYPES[kind]['phases']:
        phases.append({'id': kind_name, 'kind': kind_name, 'title': PHASE_KINDS[kind_name],
                       'start': start + begin, 'end': start + end})
    return phases


def validate_schedule(phases: list, kind: str) -> list[dict]:
    if not isinstance(phases, list) or not 1 <= len(phases) <= 20:
        raise ScheduleError('A schedule needs 1-20 phases')
    clean = []
    for raw in phases:
        if not isinstance(raw, dict):
            raise ScheduleError('Each phase must be an object')
        phase_kind = raw.get('kind')
        if phase_kind not in PHASE_KINDS:
            raise ScheduleError(f'Phase kind must be one of {", ".join(PHASE_KINDS)}')
        phase_id = str(raw.get('id') or phase_kind)
        if not re.match(r'^[a-z0-9][a-z0-9-]{0,40}$', phase_id):
            raise ScheduleError('Phase ids are lowercase letters, digits and hyphens')
        title = str(raw.get('title') or PHASE_KINDS[phase_kind]).strip()[:80]
        try:
            start, end = float(raw['start']), float(raw['end'])
        except (KeyError, TypeError, ValueError):
            raise ScheduleError(f'Phase {title} needs a start and an end time') from None
        if end <= start:
            raise ScheduleError(f'Phase {title} must end after it starts')
        clean.append({'id': phase_id, 'kind': phase_kind, 'title': title, 'start': start, 'end': end})
    clean.sort(key=lambda phase: phase['start'])
    if len({phase['id'] for phase in clean}) != len(clean):
        raise ScheduleError('Phase ids must be unique')
    for before, after in zip(clean, clean[1:]):
        if after['start'] < before['end']:
            raise ScheduleError(f'{before["title"]} overlaps {after["title"]}; phases must not overlap')
    features = EVENT_TYPES[kind]['features']
    kinds = [phase['kind'] for phase in clean]
    if features['submissions'] and ('building' not in kinds or 'judging' not in kinds):
        raise ScheduleError('This event type needs a Building and a Judging phase')
    if features['submissions'] and kinds.index('judging') < kinds.index('building'):
        raise ScheduleError('Judging must come after Building')
    if clean[-1]['end'] - clean[0]['start'] > 120*DAY:
        raise ScheduleError('An event can last at most 120 days')
    return clean


def current_phase(phases: list[dict], now: float) -> dict:
    """{'state': upcoming|live|between|ended, 'phase': phase or None, 'next': phase or None}."""
    if not phases or now < phases[0]['start']:
        return {'state': 'upcoming', 'phase': None, 'next': phases[0] if phases else None}
    for index, phase in enumerate(phases):
        if phase['start'] <= now < phase['end']:
            return {'state': 'live', 'phase': phase, 'next': phases[index+1] if index+1 < len(phases) else None}
        if index+1 < len(phases) and phase['end'] <= now < phases[index+1]['start']:
            return {'state': 'between', 'phase': None, 'next': phases[index+1]}
    return {'state': 'ended', 'phase': None, 'next': None}


def find_phase(phases: list[dict], kind: str) -> dict | None:
    return next((phase for phase in phases if phase['kind'] == kind), None)


def milestones(phases: list[dict], features: dict, settings: dict) -> list[dict]:
    """Everything the agent does at a set time, in due order.

    `stale_after` is how late a milestone may still run its announcement after
    downtime; its other effects (forming teams, judging, publishing) always run.
    """
    items = []
    for phase in phases:
        items.append({'key': f'start:{phase["id"]}', 'action': 'phase_start', 'phase': phase['id'],
                      'due': phase['start'], 'stale_after': 45*MINUTE})
    building = find_phase(phases, 'building')
    if building and features.get('teams'):
        rounds = max(0, min(6, int(settings.get('checkin_rounds', 2))))
        span = building['end'] - building['start']
        for number in range(1, rounds+1):
            items.append({'key': f'checkin:{number}', 'action': 'checkin', 'round': number,
                          'due': building['start'] + span*number/(rounds+1), 'stale_after': 30*MINUTE})
    judging = find_phase(phases, 'judging')
    if judging and features.get('submissions'):
        items.append({'key': 'results', 'action': 'publish_results', 'due': judging['end'] + 60*max(0, int(settings.get('veto_minutes', 15))),
                      'stale_after': None})
    if phases:
        items.append({'key': 'close', 'action': 'close', 'due': phases[-1]['end'], 'stale_after': None})
    items.sort(key=lambda item: item['due'])
    return items

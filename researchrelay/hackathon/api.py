"""Web app: the join page, the participant portal and the organizer console.

Security model
* Sessions are random tokens in HttpOnly, SameSite=Lax cookies (Secure behind HTTPS),
  stored server-side only as keyed digests. Participants and organizers use
  separate cookies and can never reach each other's routes.
* Every state-changing request must carry `X-Hackathon: 1` (a custom header a
  cross-site form cannot send) and, when present, a same-origin Origin header.
* Responses carry a strict Content-Security-Policy; pages load only local assets.
* Secrets (model keys, resources) are write-only in the API except for explicit,
  logged reveal calls by organizers.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
import hashlib
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlencode, urlparse

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .curriculum import LEVELS, ModuleError
from .github_signin import CALLBACK_PATH, LOGIN_PATH, PENDING_SECONDS, GitHubSignIn, SignInError
from .jobs import Runtime
from .learning import history as playbook_history, organizer_edit, rollback as playbook_rollback, scopes as playbook_scopes
from .llm import PROVIDERS
from .schedule import EVENT_TYPES, PHASE_KINDS, ScheduleError, parse_local, zone
from .service import ORGANIZER_SESSION, Hackathon, HackathonError

STATIC = Path(__file__).parent/'static'
PARTICIPANT_COOKIE, ORGANIZER_COOKIE, GITHUB_COOKIE = 'hk_p', 'hk_o', 'hk_gh'
MAX_BODY = 1_000_000
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'")


class Body(BaseModel):
    model_config = {'extra': 'forbid'}


class CodeIn(Body):
    code: str = Field(max_length=64)


class JoinIn(Body):
    code: str = Field(max_length=64)
    name: str = Field(max_length=60)
    email: str = Field(default='', max_length=200)
    level: str
    goals: str = Field(default='', max_length=500)
    track_pref: str = Field(default='', max_length=40)


class ResumeIn(Body):
    code: str = Field(max_length=64)
    resume_code: str = Field(max_length=32)


class ProfileIn(Body):
    name: str | None = Field(default=None, max_length=60)
    level: str | None = None
    goals: str | None = Field(default=None, max_length=500)
    track_pref: str | None = Field(default=None, max_length=40)


class SectionIn(Body):
    section: int = Field(ge=0, le=500)


class AnswerIn(Body):
    answer: str = Field(max_length=3000)


class TutorIn(Body):
    mode: str
    text: str = Field(default='', max_length=4000)
    module_id: str = Field(default='', max_length=64)
    section: int = Field(default=0, ge=0, le=500)


class RatingIn(Body):
    rating: int
    comment: str = Field(default='', max_length=2000)


class TextIn(Body):
    text: str = Field(max_length=5000)


class FeedbackIn(Body):
    target_type: str
    target_id: str = Field(default='', max_length=80)
    rating: int
    comment: str = Field(default='', max_length=2000)


class TeamIn(Body):
    name: str = Field(default='', max_length=40)
    track_id: str = Field(max_length=40)


class SubmissionIn(Body):
    title: str = Field(max_length=120)
    repo_url: str = Field(default='', max_length=500)
    demo_url: str = Field(default='', max_length=500)
    summary: str = Field(max_length=5000)


class KeyIn(Body):
    key: str = Field(max_length=200)


class EventIn(Body):
    name: str = Field(max_length=120)
    kind: str
    start: str = Field(max_length=40)
    timezone: str = Field(max_length=64)
    description: str = Field(default='', max_length=2000)


class EventPatch(Body):
    name: str | None = None
    description: str | None = None
    kind: str | None = None
    timezone: str | None = None
    info: str | None = None
    schedule: list[dict] | None = None
    regenerate_start: str | None = None
    modules: list[str] | None = None
    tracks: list[dict] | None = None
    settings: dict[str, Any] | None = None


class StatusIn(Body):
    status: str


class FlagIn(Body):
    paused: bool


class CloneIn(Body):
    name: str = Field(max_length=120)
    start: str = Field(max_length=40)


class AccessIn(Body):
    join_open: bool
    join_expires: str | None = Field(default=None, max_length=40)
    max_participants: int | None = None


class ModelIn(Body):
    provider: str
    model: str = Field(default='', max_length=200)
    base_url: str = Field(default='', max_length=500)
    api_key: str | None = Field(default=None, max_length=4000)
    clear_key: bool = False


class ResourcesIn(Body):
    resources: list[dict] = Field(max_length=30)


class OrgAnswerIn(Body):
    answer: str = Field(max_length=5000)
    public: bool = False


class AnnouncementIn(Body):
    title: str = Field(max_length=120)
    body: str = Field(max_length=5000)


class MoveIn(Body):
    team_id: str | None = None


class ScoreIn(Body):
    score: float | None = None
    note: str = Field(default='', max_length=1000)


class ResultsIn(Body):
    action: str


class DecisionIn(Body):
    approve: bool


class AckIn(Body):
    id: int | None = None


class ModuleIn(Body):
    content: str = Field(max_length=200_000)


class NotesIn(Body):
    notes: list[str] = Field(max_length=12)


class VersionIn(Body):
    version: int = Field(ge=1)


class ReflectIn(Body):
    event_id: str = Field(max_length=40)


def _page(name: str) -> HTMLResponse:
    html = (STATIC/name).read_text(encoding='utf-8')

    def version(match: re.Match) -> str:
        asset = STATIC/match['name']
        if not asset.is_file():
            return match.group(0)
        return f'{match["attr"]}="/static/hk/{match["name"]}?v={hashlib.sha256(asset.read_bytes()).hexdigest()[:12]}"'
    html = re.sub(r'(?P<attr>src|href)="/static/hk/(?P<name>[\w.-]+)"', version, html)
    return HTMLResponse(html, headers={'Cache-Control': 'no-store'})


def _iso_local(timestamp: float | None, timezone: str) -> str | None:
    if timestamp is None:
        return None
    from datetime import datetime
    return datetime.fromtimestamp(timestamp, zone(timezone)).strftime('%Y-%m-%dT%H:%M')


def _with_local(view: dict) -> dict:
    """Add datetime-local strings so the console can edit times in the event's own time zone."""
    tz = view['timezone']
    view['schedule'] = [dict(p, start_local=_iso_local(p['start'], tz), end_local=_iso_local(p['end'], tz)) for p in view['schedule']]
    if 'join_expires' in view:
        view['join_expires_local'] = _iso_local(view['join_expires'], tz)
    return view


def create_app(hk: Hackathon, *, agent_threads: int = 4, secure_cookies: bool = False, tick_seconds: float = 5.0,
               address: str = '', github: GitHubSignIn | None = None) -> FastAPI:
    """`address` is the origin browsers use (the public URL, or http://host:port on this computer); GitHub
    sign-in returns there. `github` defaults to the RESEARCHRELAY_HACKATHON_GITHUB_CLIENT_ID/SECRET settings."""
    runtime = Runtime(hk, threads=agent_threads, tick_seconds=tick_seconds)
    address = (address or hk.public_url).rstrip('/')
    github = github or GitHubSignIn.from_env(address, hk.box, hk.now)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        runtime.start()
        try:
            yield
        finally:
            runtime.shutdown()

    app = FastAPI(title='ResearchRelay Hackathon', lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.hk = hk
    app.state.runtime = runtime
    app.state.github = github
    app.mount('/static/hk', StaticFiles(directory=STATIC), name='hk-static')

    @app.exception_handler(HackathonError)
    async def domain_error(request: Request, error: HackathonError):
        return JSONResponse({'detail': str(error)}, status_code=error.status)

    @app.middleware('http')
    async def guard(request: Request, call_next):
        path = request.url.path
        if path.startswith('/api/') and request.method not in {'GET', 'HEAD', 'OPTIONS'}:
            if request.headers.get('x-hackathon') != '1':
                return JSONResponse({'detail': 'Missing request header; use the event pages.'}, status_code=403)
            origin = request.headers.get('origin')
            if origin and urlparse(origin).netloc != request.headers.get('host', ''):
                return JSONResponse({'detail': 'Cross-site request refused.'}, status_code=403)
            length = request.headers.get('content-length')
            if length and length.isdigit() and int(length) > MAX_BODY:
                return JSONResponse({'detail': 'Request too large.'}, status_code=413)
        response = await call_next(request)
        response.headers['Content-Security-Policy'] = CSP
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        if path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    def client(request: Request) -> str:
        return request.client.host if request.client else 'unknown'

    def set_cookie(response: Response, name: str, token: str, max_age: int) -> None:
        response.set_cookie(name, token, max_age=max_age, httponly=True, samesite='lax', secure=secure_cookies, path='/')

    def participant(request: Request) -> dict:
        person = hk.session(request.cookies.get(PARTICIPANT_COOKIE), 'participant')
        if not person:
            raise HackathonError('Join the event first.', 401)
        return person

    def organizer(request: Request) -> dict:
        person = hk.session(request.cookies.get(ORGANIZER_COOKIE), 'organizer')
        if not person:
            raise HackathonError('Sign in as an organizer.', 401)
        return person

    def event_local(event_id: str, text: str | None) -> float | None:
        if not text:
            return None
        try:
            return parse_local(text, hk.event(event_id)['timezone'])
        except ScheduleError as error:
            raise HackathonError(str(error), 422) from None

    # ---------------------------------------------------------------- pages
    @app.get('/', include_in_schema=False)
    def join_page():
        return _page('join.html')

    @app.get('/learn', include_in_schema=False)
    def learn_page(request: Request):
        if not hk.session(request.cookies.get(PARTICIPANT_COOKIE), 'participant'):
            return RedirectResponse('/', status_code=303)
        return _page('learn.html')

    @app.get('/organize', include_in_schema=False)
    def organize_page():
        return _page('organize.html')

    @app.get('/favicon.ico', include_in_schema=False)
    def favicon():
        return RedirectResponse('/static/hk/favicon.svg')

    @app.get('/api/health')
    def health():
        return {'ok': True, 'agent': runtime.heartbeat()}

    @app.get('/api/meta')
    def meta():
        return {'event_types': {k: {'label': v['label'], 'description': v['description'], 'features': v['features']} for k, v in EVENT_TYPES.items()},
                'providers': PROVIDERS, 'levels': LEVELS, 'phase_kinds': PHASE_KINDS}

    # ---------------------------------------------------------------- participants
    @app.post('/api/join/check')
    def check(body: CodeIn, request: Request):
        return hk.check_code(body.code, client(request))

    @app.post('/api/join')
    def join(body: JoinIn, request: Request):
        person, token, resume = hk.join(body.code, client(request), body.name, body.email, body.level, body.goals, body.track_pref)
        response = JSONResponse({'participant_id': person['id'], 'resume_code': resume})
        set_cookie(response, PARTICIPANT_COOKIE, token, 45*86400)
        return response

    @app.post('/api/resume')
    def resume(body: ResumeIn, request: Request):
        person, token = hk.resume(body.code, body.resume_code, client(request))
        response = JSONResponse({'participant_id': person['id']})
        set_cookie(response, PARTICIPANT_COOKIE, token, 45*86400)
        return response

    @app.post('/api/logout')
    def logout(request: Request):
        hk.end_session(request.cookies.get(PARTICIPANT_COOKIE))
        response = JSONResponse({'ok': True})
        response.delete_cookie(PARTICIPANT_COOKIE, path='/')
        return response

    @app.get('/api/me')
    def me(person: dict = Depends(participant)):
        return hk.me(person)

    @app.get('/api/session')
    def participant_session(request: Request):
        """Who this browser has joined as, if anyone, without an error status the join page would log."""
        person = hk.session(request.cookies.get(PARTICIPANT_COOKIE), 'participant')
        event = hk.store.one('SELECT name, status FROM events WHERE id=?', (person['event_id'],)) if person else None
        if not event:
            return {'participant': None}
        return {'participant': {'name': person['name']}, 'event': event}

    @app.patch('/api/me')
    def update_me(body: ProfileIn, person: dict = Depends(participant)):
        hk.update_profile(person, body.model_dump(exclude_none=True))
        return hk.me(hk.store.one('SELECT * FROM participants WHERE id=?', (person['id'],)))

    @app.get('/api/pulse')
    def pulse(person: dict = Depends(participant)):
        return hk.pulse(person)

    @app.get('/api/modules/{module_id}')
    def module(module_id: str, person: dict = Depends(participant)):
        return hk.module_view(person, module_id)

    @app.post('/api/modules/{module_id}/progress')
    def progress(module_id: str, body: SectionIn, person: dict = Depends(participant)):
        return hk.set_progress(person, module_id, body.section)

    @app.post('/api/modules/{module_id}/checkpoints/{checkpoint_id}')
    def attempt(module_id: str, checkpoint_id: str, body: AnswerIn, person: dict = Depends(participant)):
        return hk.submit_checkpoint(person, module_id, checkpoint_id, body.answer)

    @app.get('/api/tutor')
    def tutor(after: int = 0, person: dict = Depends(participant)):
        return hk.tutor_messages(person, after)

    @app.post('/api/tutor')
    def tutor_send(body: TutorIn, person: dict = Depends(participant)):
        return hk.tutor_send(person, body.mode, body.text, body.module_id, body.section)

    @app.post('/api/tutor/{message_id}/rating')
    def tutor_rating(message_id: int, body: RatingIn, person: dict = Depends(participant)):
        hk.rate_message(person, message_id, body.rating, body.comment)
        return {'ok': True}

    @app.get('/api/announcements')
    def announcements(after: int = 0, person: dict = Depends(participant)):
        return hk.announcements(person['event_id'], after)

    @app.get('/api/questions')
    def questions(person: dict = Depends(participant)):
        return hk.questions_for(person)

    @app.post('/api/questions')
    def ask(body: TextIn, person: dict = Depends(participant)):
        return hk.ask(person, body.text)

    @app.post('/api/feedback')
    def feedback(body: FeedbackIn, person: dict = Depends(participant)):
        hk.feedback(person, body.target_type, body.target_id, body.rating, body.comment)
        return {'ok': True}

    @app.get('/api/team')
    def team(person: dict = Depends(participant)):
        event = hk.event(person['event_id'])
        return {'team': hk.team_view(person, event), 'tracks': hk.public_event(event)['tracks']}

    @app.post('/api/team')
    def create_team(body: TeamIn, person: dict = Depends(participant)):
        return hk.create_team(person, body.name, body.track_id)

    @app.post('/api/team/join')
    def join_team(body: CodeIn, person: dict = Depends(participant)):
        return hk.join_team(person, body.code)

    @app.post('/api/team/leave')
    def leave_team(person: dict = Depends(participant)):
        hk.leave_team(person)
        return {'ok': True}

    @app.post('/api/team/checkin')
    def checkin(body: TextIn, person: dict = Depends(participant)):
        return hk.checkin(person, body.text)

    @app.post('/api/team/submission')
    def submission(body: SubmissionIn, person: dict = Depends(participant)):
        return hk.submit(person, body.title, body.repo_url, body.demo_url, body.summary)

    @app.get('/api/results')
    def results(person: dict = Depends(participant)):
        event = hk.event(person['event_id'])
        if event['results_state'] != 'published':
            return {'state': 'pending', 'entries': []}
        return hk.results(event, team_id=person['team_id'])

    # ---------------------------------------------------------------- organizers
    @app.post('/api/org/login')
    def org_login(body: KeyIn, request: Request):
        person, token = hk.organizer_login(body.key, client(request))
        response = JSONResponse(person)
        set_cookie(response, ORGANIZER_COOKIE, token, ORGANIZER_SESSION)
        return response

    @app.get(LOGIN_PATH, include_in_schema=False)
    def org_github_login(request: Request):
        if not github.configured:
            return RedirectResponse('/organize?signin=unconfigured', status_code=303)
        # Served on this computer, the same server answers to 127.0.0.1 and localhost, but cookies and the
        # registered callback belong to one of them: start from the address GitHub will return to.
        if not hk.public_url and request.headers.get('host', '') != urlparse(github.address).netloc:
            return RedirectResponse(github.address + LOGIN_PATH, status_code=303)
        url, pending = github.begin()
        response = RedirectResponse(url, status_code=303)
        set_cookie(response, GITHUB_COOKIE, pending, PENDING_SECONDS)
        return response

    @app.get(CALLBACK_PATH, include_in_schema=False)
    def org_github_callback(request: Request, code: str = '', state: str = '', error: str = ''):
        request.scope['query_string'] = b''  # keep the one-time code out of access logs
        target, token, account = '/organize', None, None
        try:
            if error:
                raise SignInError('cancelled')
            account = github.finish(code, state, request.cookies.get(GITHUB_COOKIE))
            _, token = hk.organizer_github_login(account)
        except SignInError as failure:
            target = f'/organize?signin={failure.code}'
        except HackathonError:
            target = '/organize?' + urlencode({'signin': 'not-organizer', 'login': account['login']})
        response = RedirectResponse(target, status_code=303)
        response.delete_cookie(GITHUB_COOKIE, path='/')
        if token:
            set_cookie(response, ORGANIZER_COOKIE, token, ORGANIZER_SESSION)
        return response

    @app.post('/api/org/logout')
    def org_logout(request: Request):
        hk.end_session(request.cookies.get(ORGANIZER_COOKIE))
        response = JSONResponse({'ok': True})
        response.delete_cookie(ORGANIZER_COOKIE, path='/')
        return response

    @app.get('/api/org/session')
    def org_session(request: Request):
        """Whether this browser is signed in, without an error status the console would log."""
        # github_callback lets the sign-in page say how to set GitHub sign-in up when it is not.
        return {'organizer': hk.session(request.cookies.get(ORGANIZER_COOKIE), 'organizer'), 'github': github.configured,
                'github_callback': github.redirect_uri if github.address_usable else ''}

    @app.get('/api/org/events')
    def org_events(person: dict = Depends(organizer)):
        return hk.events()

    @app.post('/api/org/events')
    def org_create(body: EventIn, person: dict = Depends(organizer)):
        return _with_local(hk.create_event(person['id'], body.name, body.kind, body.start, body.timezone, body.description))

    @app.get('/api/org/events/{event_id}')
    def org_event(event_id: str, person: dict = Depends(organizer)):
        return _with_local(hk.organizer_view(event_id))

    @app.patch('/api/org/events/{event_id}')
    def org_update(event_id: str, body: EventPatch, person: dict = Depends(organizer)):
        changes = body.model_dump(exclude_none=True)
        if 'schedule' in changes:
            tz = changes.get('timezone') or hk.event(event_id)['timezone']
            phases = []
            for phase in changes['schedule']:
                phase = dict(phase)
                for side in ('start', 'end'):
                    if isinstance(phase.get(f'{side}_local'), str):
                        try:
                            phase[side] = parse_local(phase.pop(f'{side}_local'), tz)
                        except ScheduleError as error:
                            raise HackathonError(str(error), 422) from None
                    phase.pop(f'{side}_local', None)
                phases.append(phase)
            changes['schedule'] = phases
        return _with_local(hk.update_event(event_id, changes, person['id']))

    @app.delete('/api/org/events/{event_id}')
    def org_delete(event_id: str, person: dict = Depends(organizer)):
        hk.delete_event(event_id)
        return {'ok': True}

    @app.post('/api/org/events/{event_id}/status')
    def org_status(event_id: str, body: StatusIn, person: dict = Depends(organizer)):
        return _with_local(hk.set_status(event_id, body.status, person['id']))

    @app.post('/api/org/events/{event_id}/pause')
    def org_pause(event_id: str, body: FlagIn, person: dict = Depends(organizer)):
        hk.set_paused(event_id, body.paused, person['id'])
        return {'ok': True}

    @app.post('/api/org/events/{event_id}/clone')
    def org_clone(event_id: str, body: CloneIn, person: dict = Depends(organizer)):
        return _with_local(hk.clone_event(event_id, person['id'], body.name, body.start))

    @app.post('/api/org/events/{event_id}/code/rotate')
    def org_rotate(event_id: str, person: dict = Depends(organizer)):
        return {'join_code': hk.rotate_code(event_id, person['id'])}

    @app.put('/api/org/events/{event_id}/access')
    def org_access(event_id: str, body: AccessIn, person: dict = Depends(organizer)):
        hk.set_access(event_id, body.join_open, event_local(event_id, body.join_expires), body.max_participants, person['id'])
        return _with_local(hk.organizer_view(event_id))

    @app.put('/api/org/events/{event_id}/model')
    def org_model(event_id: str, body: ModelIn, person: dict = Depends(organizer)):
        return hk.set_model(event_id, body.provider, body.model, body.base_url, body.api_key, body.clear_key, person['id'])

    @app.post('/api/org/events/{event_id}/model/test')
    def org_model_test(event_id: str, person: dict = Depends(organizer)):
        return hk.test_model(event_id)

    @app.put('/api/org/events/{event_id}/resources')
    def org_resources(event_id: str, body: ResourcesIn, person: dict = Depends(organizer)):
        return hk.set_resources(event_id, body.resources, person['id'])

    @app.post('/api/org/events/{event_id}/resources/{resource_id}/reveal')
    def org_reveal(event_id: str, resource_id: str, person: dict = Depends(organizer)):
        value = hk.reveal_resource(event_id, resource_id)
        hk.log(event_id, 'organizer', 'resources', 'Revealed a resource value', {'resource': resource_id, 'organizer': person['id']})
        return {'value': value}

    @app.get('/api/org/events/{event_id}/dashboard')
    def org_dashboard(event_id: str, person: dict = Depends(organizer)):
        view = hk.dashboard(event_id)
        view['event'] = _with_local(view['event'])
        return view

    @app.post('/api/org/events/{event_id}/alerts/ack')
    def org_ack(event_id: str, body: AckIn, person: dict = Depends(organizer)):
        hk.acknowledge(event_id, body.id)
        return {'ok': True}

    @app.get('/api/org/events/{event_id}/participants')
    def org_participants(event_id: str, person: dict = Depends(organizer)):
        return hk.participants_admin(event_id)

    @app.patch('/api/org/events/{event_id}/participants/{participant_id}')
    def org_move(event_id: str, participant_id: str, body: MoveIn, person: dict = Depends(organizer)):
        hk.move_participant(event_id, participant_id, body.team_id, person['id'])
        return {'ok': True}

    @app.delete('/api/org/events/{event_id}/participants/{participant_id}')
    def org_remove(event_id: str, participant_id: str, person: dict = Depends(organizer)):
        hk.remove_participant(event_id, participant_id, person['id'])
        return {'ok': True}

    @app.get('/api/org/events/{event_id}/questions')
    def org_questions(event_id: str, person: dict = Depends(organizer)):
        return hk.questions_admin(event_id)

    @app.post('/api/org/events/{event_id}/questions/{question_id}/answer')
    def org_answer(event_id: str, question_id: int, body: OrgAnswerIn, person: dict = Depends(organizer)):
        return hk.organizer_answer(event_id, question_id, body.answer, body.public, person['id'])

    @app.post('/api/org/events/{event_id}/questions/{question_id}/close')
    def org_close_question(event_id: str, question_id: int, person: dict = Depends(organizer)):
        hk.close_question(event_id, question_id)
        return {'ok': True}

    @app.get('/api/org/events/{event_id}/announcements')
    def org_announcements(event_id: str, person: dict = Depends(organizer)):
        return hk.announcements(event_id)

    @app.post('/api/org/events/{event_id}/announcements')
    def org_announce(event_id: str, body: AnnouncementIn, person: dict = Depends(organizer)):
        hk.event(event_id)
        return hk.announce(event_id, body.title, body.body, 'organizer')

    @app.delete('/api/org/events/{event_id}/announcements/{announcement_id}')
    def org_delete_announcement(event_id: str, announcement_id: int, person: dict = Depends(organizer)):
        hk.delete_announcement(event_id, announcement_id)
        return {'ok': True}

    @app.get('/api/org/events/{event_id}/teams')
    def org_teams(event_id: str, person: dict = Depends(organizer)):
        return hk.teams_admin(event_id)

    @app.post('/api/org/events/{event_id}/teams/form')
    def org_form_teams(event_id: str, person: dict = Depends(organizer)):
        return hk.form_teams(hk.event(event_id))

    @app.get('/api/org/events/{event_id}/results')
    def org_results(event_id: str, person: dict = Depends(organizer)):
        return hk.results(hk.event(event_id), organizer=True)

    @app.patch('/api/org/events/{event_id}/submissions/{submission_id}')
    def org_score(event_id: str, submission_id: str, body: ScoreIn, person: dict = Depends(organizer)):
        hk.override_score(event_id, submission_id, body.score, body.note, person['id'])
        return {'ok': True}

    @app.post('/api/org/events/{event_id}/results')
    def org_set_results(event_id: str, body: ResultsIn, person: dict = Depends(organizer)):
        return {'state': hk.set_results(event_id, body.action, person['id'])}

    @app.post('/api/org/events/{event_id}/milestones/{key}/run')
    def org_run(event_id: str, key: str, person: dict = Depends(organizer)):
        hk.run_milestone_now(event_id, key, person['id'])
        return {'ok': True}

    @app.post('/api/org/events/{event_id}/insights/{insight_id}')
    def org_decide(event_id: str, insight_id: int, body: DecisionIn, person: dict = Depends(organizer)):
        hk.decide_insight(event_id, insight_id, body.approve, person['id'])
        return {'ok': True}

    @app.get('/api/org/events/{event_id}/feedback')
    def org_feedback(event_id: str, person: dict = Depends(organizer)):
        return hk.feedback_admin(event_id)

    @app.get('/api/org/events/{event_id}/export')
    def org_export(event_id: str, person: dict = Depends(organizer)):
        hk.log(event_id, 'organizer', 'export', 'Exported event data', {'organizer': person['id']})
        return JSONResponse(hk.export(event_id), headers={'Content-Disposition': f'attachment; filename="{event_id}.json"'})

    # ---------------------------------------------------------------- library and playbook
    @app.get('/api/org/modules')
    def org_modules(person: dict = Depends(organizer)):
        return [m.card() for m in hk.library.all()]

    @app.get('/api/org/modules/{module_id}')
    def org_module(module_id: str, person: dict = Depends(organizer)):
        try:
            module = hk.library.get(module_id)
        except KeyError:
            raise HackathonError('Unknown module', 404) from None
        view = module.public()
        view['checkpoints'] = [dict(c.public(), explanation=c.explanation, answer=c.answer, reference=c.reference) for c in module.checkpoints]
        return dict(view, content=module.text)

    @app.post('/api/org/modules/validate')
    def org_validate(body: ModuleIn, person: dict = Depends(organizer)):
        from .curriculum import parse_module
        try:
            return {'ok': True, 'module': parse_module(body.content).card()}
        except ModuleError as error:
            return {'ok': False, 'error': str(error)}

    @app.post('/api/org/modules')
    def org_module_create(body: ModuleIn, person: dict = Depends(organizer)):
        try:
            return hk.library.save_custom(body.content, person['id'], hk.now()).card()
        except ModuleError as error:
            raise HackathonError(str(error), 422) from None

    @app.put('/api/org/modules/{module_id}')
    def org_module_update(module_id: str, body: ModuleIn, person: dict = Depends(organizer)):
        try:
            return hk.library.save_custom(body.content, person['id'], hk.now(), replace=module_id).card()
        except ModuleError as error:
            raise HackathonError(str(error), 422) from None

    @app.delete('/api/org/modules/{module_id}')
    def org_module_delete(module_id: str, person: dict = Depends(organizer)):
        hk.library.delete_custom(module_id)
        return {'ok': True}

    @app.get('/api/org/playbook')
    def org_playbook(person: dict = Depends(organizer)):
        return playbook_scopes(hk.store)

    @app.get('/api/org/playbook/{scope}')
    def org_playbook_scope(scope: str, person: dict = Depends(organizer)):
        return playbook_history(hk.store, scope)

    @app.put('/api/org/playbook/{scope}')
    def org_playbook_edit(scope: str, body: NotesIn, person: dict = Depends(organizer)):
        if scope != 'general' and not hk.library.exists(scope):
            raise HackathonError('Unknown lesson', 404)
        try:
            return {'version': organizer_edit(hk, scope, body.notes, person['id'])}
        except ValueError as error:
            raise HackathonError(str(error), 422) from None

    @app.post('/api/org/playbook/{scope}/rollback')
    def org_playbook_rollback(scope: str, body: VersionIn, person: dict = Depends(organizer)):
        try:
            return {'version': playbook_rollback(hk, scope, body.version, person['id'])}
        except KeyError:
            raise HackathonError('Unknown version', 404) from None

    @app.post('/api/org/playbook/{scope}/reflect')
    def org_playbook_reflect(scope: str, body: ReflectIn, person: dict = Depends(organizer)):
        hk.event(body.event_id)
        hk.enqueue('reflect', body.event_id, {'event_id': body.event_id, 'scope': scope, 'reason': 'organizer'}, dedupe=f'reflect:{scope}', priority=3)
        return {'queued': True}

    return app


def app_from_env() -> FastAPI:
    """Factory for `uvicorn --factory` and multi-process serving; configuration comes from the environment."""
    home = Path(os.getenv('RESEARCHRELAY_HACKATHON_HOME', '.runtime/hackathon')).expanduser()
    public_url = os.getenv('RESEARCHRELAY_HACKATHON_PUBLIC_URL', '')
    hk = Hackathon(home, public_url=public_url)
    return create_app(hk, agent_threads=int(os.getenv('RESEARCHRELAY_HACKATHON_AGENT_THREADS', '4')),
                      secure_cookies=public_url.startswith('https://'), address=os.getenv('RESEARCHRELAY_HACKATHON_ADDRESS', ''))

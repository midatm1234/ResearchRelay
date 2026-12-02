"""`researchrelay hackathon …` commands."""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path


def _home_default() -> str:
    return os.getenv('RESEARCHRELAY_HACKATHON_HOME', '.runtime/hackathon')


def add_commands(commands) -> None:
    hackathon = commands.add_parser('hackathon', help='Run agent-led hackathons and workshops on AI agents, MCP, skills and OKF')
    actions = hackathon.add_subparsers(dest='hackathon_action', required=True)

    def home(parser):
        parser.add_argument('--home', default=_home_default(), help='Data folder (default .runtime/hackathon or RESEARCHRELAY_HACKATHON_HOME)')

    serve = actions.add_parser('serve', help='Serve the join page, participant portal and organizer console, and run the agent')
    home(serve)
    serve.add_argument('--host', default='127.0.0.1')
    serve.add_argument('--port', type=int, default=8100)
    serve.add_argument('--public-url', default=os.getenv('RESEARCHRELAY_HACKATHON_PUBLIC_URL', ''),
                       help='The https:// address participants open (needed when serving beyond this computer)')
    serve.add_argument('--allow-http', action='store_true', help='Allow plain HTTP beyond this computer (trusted local network only)')
    serve.add_argument('--workers', type=int, default=1, help='Web processes (each also runs agent threads unless --agent-threads 0)')
    serve.add_argument('--agent-threads', type=int, default=4, help='Agent worker threads per process; 0 to run agents with `hackathon worker` instead')
    serve.add_argument('--access-log', action='store_true', help='Log every HTTP request (off by default: pages poll every few seconds)')

    worker = actions.add_parser('worker', help='Run agent workers and the scheduler without a web server (add capacity, or separate web and agents)')
    home(worker)
    worker.add_argument('--threads', type=int, default=4)

    organizer = actions.add_parser('organizer', help='Manage who can open the organizer console')
    org_actions = organizer.add_subparsers(dest='organizer_action', required=True)
    add = org_actions.add_parser('add', help='Add an organizer who signs in with GitHub (--github), or one with a key printed once (--name)')
    home(add)
    add.add_argument('--github', metavar='USERNAME', help='Their GitHub username; they sign in with GitHub and get no key')
    add.add_argument('--name', help='Display name (defaults to the GitHub username)')
    listing = org_actions.add_parser('list')
    home(listing)
    revoke = org_actions.add_parser('revoke')
    home(revoke)
    revoke.add_argument('--id', required=True)

    events = actions.add_parser('events', help='List events')
    home(events)
    status = actions.add_parser('status', help="An event's phase, counts, timeline and alerts")
    home(status)
    status.add_argument('--event', required=True)
    backup = actions.add_parser('backup', help='Copy the database safely while the server runs')
    home(backup)
    backup.add_argument('--to', required=True)
    demo = actions.add_parser('demo', help='Simulate a whole hackathon with scripted participants and the built-in agent (no model needed)')
    demo.add_argument('--home', help='New empty folder (default .runtime/hackathon-demo-<time>)')


def run(args, parser) -> None:
    from .service import Hackathon, HackathonError
    try:
        outcome = _run(args, parser, Hackathon)
    except (HackathonError, ValueError, KeyError) as error:
        parser.exit(2, f'{error}\n')
    if outcome is not None:
        print(json.dumps(outcome, indent=2, default=str))


def _run(args, parser, Hackathon):
    action = args.hackathon_action
    if action == 'demo':
        from .demo import run_demo
        return run_demo(Path(args.home or f'.runtime/hackathon-demo-{datetime.now():%Y%m%d-%H%M%S}'))
    home = Path(args.home).expanduser()
    if action == 'serve':
        return _serve(args, parser, home, Hackathon)
    hk = Hackathon(home)
    try:
        if action == 'worker':
            return _worker(hk, args.threads)
        if action == 'organizer':
            if args.organizer_action == 'add':
                if not (args.github or args.name):
                    parser.error('organizer add needs --github USERNAME (sign in with GitHub) or --name NAME (sign in with a key)')
                organizer_id, key = hk.add_organizer(args.name or '', github=args.github)
                if args.github:
                    return {'organizer': organizer_id, 'github': args.github.strip().removeprefix('@'),
                            'note': 'Sign in at /organize with "Sign in with GitHub". The server needs RESEARCHRELAY_HACKATHON_GITHUB_CLIENT_ID and _SECRET.'}
                return {'organizer': organizer_id, 'key': key, 'note': 'Shown once. Sign in at /organize with this key and keep it private.'}
            if args.organizer_action == 'list':
                return hk.organizers()
            hk.revoke_organizer(args.id)
            return {'revoked': args.id}
        if action == 'events':
            return hk.events()
        if action == 'status':
            view = hk.dashboard(args.event)
            return {'event': {k: view['event'][k] for k in ('id', 'name', 'status', 'type_label', 'join_code', 'paused')},
                    'phase': hk.phase_kind(hk.event(args.event)), 'counts': view['counts'], 'usage': view['usage'],
                    'timeline': [{'when': hk.local(m['due'], view['event']['timezone']), 'what': m['label'], 'status': m['status']} for m in view['timeline']],
                    'alerts': [a['summary'] for a in view['alerts'][:10]]}
        if action == 'backup':
            return {'backup': str(hk.store.backup(Path(args.to).expanduser()))}
    finally:
        hk.close()
    return None


def _serve(args, parser, home: Path, Hackathon):
    loopback = args.host in {'127.0.0.1', 'localhost', '::1'}
    secure = args.public_url.startswith('https://')
    if not loopback and not secure and not args.allow_http:
        parser.error('Serving beyond this computer needs an https:// --public-url (behind a reverse proxy or tunnel), '
                     'or --allow-http on a trusted local network')
    import uvicorn
    from .github_signin import GitHubSignIn
    hk = Hackathon(home, public_url=args.public_url)
    address = args.public_url.rstrip('/') or f'http://{args.host}:{args.port}'
    github = GitHubSignIn.from_env(address, hk.box)
    banner = {'participants': f'{address}/', 'organizers': f'{address}/organize', 'data': str(home)}
    if github.configured:
        banner['organizer_sign_in'] = f'GitHub (OAuth app callback URL: {github.redirect_uri})'
    elif github.requested:
        banner['organizer_sign_in'] = 'organizer key: GitHub sign-in needs --public-url when serving on all interfaces'
    if not hk.organizers():
        if github.configured:
            banner['note'] = ('No organizers yet. Add yourself (works while the server runs): '
                              'researchrelay hackathon organizer add --github YOUR_GITHUB_USERNAME')
        else:
            _, banner['organizer_key'] = hk.add_organizer('Organizer')
            banner['note'] = 'First run: this organizer key is shown once. Keep it private.'
    print(json.dumps(banner, indent=2), flush=True)
    if args.workers > 1:
        hk.close()
        os.environ.update({'RESEARCHRELAY_HACKATHON_HOME': str(home), 'RESEARCHRELAY_HACKATHON_PUBLIC_URL': args.public_url,
                           'RESEARCHRELAY_HACKATHON_ADDRESS': address,
                           'RESEARCHRELAY_HACKATHON_AGENT_THREADS': str(args.agent_threads)})
        uvicorn.run('researchrelay.hackathon.api:app_from_env', factory=True, host=args.host, port=args.port, workers=args.workers,
                    proxy_headers=True, log_level='info', access_log=args.access_log)
        return None
    from .api import create_app
    app = create_app(hk, agent_threads=args.agent_threads, secure_cookies=secure, address=address, github=github)
    # proxy_headers trusts X-Forwarded-For only from 127.0.0.1, where a local tunnel or reverse proxy connects from.
    uvicorn.run(app, host=args.host, port=args.port, proxy_headers=True, log_level='info', access_log=args.access_log)
    return None


def _worker(hk, threads: int):
    import signal
    import threading
    from .jobs import Runtime
    runtime = Runtime(hk, threads=threads)
    runtime.start()
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    print(json.dumps({'worker': runtime.holder, 'threads': threads, 'data': str(hk.home)}), flush=True)
    while not stop.wait(5):
        pass
    runtime.shutdown()
    return {'stopped': runtime.holder}

# Install and check ResearchRelay

The [README](../README.md#install-once) has the short version. This page covers platform details, alternatives to mamba, running the server in the background, and the test and smoke scripts.

## Requirements

- Python 3.12 and Git 2.28 or newer.
- No Node.js build step; SQLite is included with Python.
- No GPU, CUDA, Homebrew, Docker or Rosetta.

## macOS (Apple Silicon and Intel)

### Prerequisites

- **Git 2.28+** (`git --version`). Apple's Command Line Tools provide Git; run `xcode-select --install` if they are missing and let the installer finish.
- **[Miniforge3](https://github.com/conda-forge/miniforge#requirements-and-installers)** for your native architecture: **arm64** on Apple Silicon, **x86_64** on Intel. Current installers need macOS 11+. Open a new Terminal afterwards so `mamba --version` works.
- **A native Terminal.** On Apple Silicon, don't use a Terminal opened through Rosetta. `uname -m` should print `arm64` on Apple Silicon and `x86_64` on Intel. Keep Miniforge, Python and packages on the same architecture.
- **A user-writable folder** such as `~/Projects/ResearchRelay`. Don't use `sudo pip`, change the system Python, or grant Full Disk Access. Git worktrees need a local writable filesystem, so avoid read-only or cloud-synced folders for project records.

Check an existing setup:

```bash
uname -m
git --version
mamba --version
mamba run -n researchrelay python -c 'import platform; print(platform.python_version(), platform.machine())'
```

### Install

```bash
mkdir -p "$HOME/Projects"
cd "$HOME/Projects"
git clone https://github.com/midatm1234/ResearchRelay.git
cd ResearchRelay
mamba env create -f environment.yml
cp .env.example .env
```

`environment.yml` creates a separate native Python 3.12 environment named `researchrelay`, whatever Python version Miniforge's base uses. The pinned dependencies have CPython 3.12 wheels for both architectures, so nothing has to be compiled.

**Intel Macs and `cryptography`.** Intel macOS uses `cryptography==48.0.1`, the last release with a universal Mac wheel; Apple Silicon, Windows and Linux use `50.0.2`. The requirements and lock file pick the right one automatically, including for an Intel Python under Rosetta. ResearchRelay only uses Fernet. This pin needs review over time because [upstream dropped Intel support in version 49](https://cryptography.io/en/50.0.2/changelog/#v49-0-0).

### Update an existing environment

```bash
mamba run -n researchrelay python -m pip install -r requirements.lock.txt -e ".[dev]"
```

Quote extras such as `".[dev]"` in zsh to prevent filename expansion.

## Plain Python instead of mamba

Install a native Python 3.12 first, then from the checkout:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock.txt -e ".[dev]"
```

With the venv active, commands are plain `researchrelay …` and `python …`. Never reuse a Windows virtual environment on a Mac.

## Data locations in `.env`

`.env` is git-ignored. Relative paths are resolved from the folder you run commands in, and `~` expands to your home folder. Paths may contain spaces:

```dotenv
RESEARCHRELAY_DB="~/Library/Application Support/ResearchRelay/state.db"
RESEARCHRELAY_REPO="~/Library/Application Support/ResearchRelay/project-record"
```

Run every terminal from the same folder with the same `.env`. ResearchRelay creates the state and worktree folders with your normal account permissions. Never put provider credentials in project files.

## Run the server in the background

The scripts start `researchrelay serve` detached, write logs to `.runtime/serve.log`, and default to port 8000. They use `researchrelay` from the active environment, otherwise the `researchrelay` environment through mamba or conda (override the name with `RESEARCHRELAY_ENV`).

```bash
scripts/researchrelay.sh start          # macOS / Linux: start | stop | restart | status | run  [port]
```

```powershell
.\scripts\researchrelay.ps1 start       # Windows: start | stop | restart | status | run  [-Port 8000]
```

`run` keeps the server in the foreground and stops it when the window closes. VS Code users get the same actions under **Terminal → Run Task → ResearchRelay: …** (see `.vscode/tasks.json`).

The server reloads itself when ResearchRelay's Python files change, for example after a `git pull`; refresh the browser to load new HTML, JavaScript and CSS. Runtime data lives outside the watched folder. Use `researchrelay serve --no-reload` for a stable process. Servers listening beyond your own computer don't auto-reload by default.

## Tests and smoke checks

```bash
python -m pytest -q          # full test suite
python -m pip check          # dependency consistency
python scripts/smoke.py      # starts its own throwaway server and runs the literature pilot end to end
```

`scripts/smoke.py` uses a temporary port, database and project repository, so it never touches your own data. It checks HTTP startup, parallel source-note processing, dependent synthesis, review and revision, Git records and the human decision. The test suite also covers paths with spaces and non-ASCII text, home-relative paths, interruption and concurrency.

Other smoke scripts:

| Script | What it checks |
| --- | --- |
| `scripts/project_smoke.py` | Two scripted participant agents through task dependencies, independent reviews, publication with the real CLI, and a rejected stale edit. Uses verified literature, not model inference. |
| `scripts/editor_smoke.py` | The VS Code report handoff, peer review, publication and a second user's retrieval, against a temporary bare Git remote. Opens no editor. |
| `scripts/ui_projects_smoke.py` | The Projects page against mocked hub APIs, including interrupted-request recovery and access failures. |
| `scripts/ui_projects_smoke.py --demo` | The Projects page against a real temporary server and local Git: all three project homes, editing, activity, a second participant joining, and the project dashboard. |
| `scripts/ui_smoke.py --url URL` | The dashboard against a server you started yourself (see below). |
| `scripts/hackathon_ui_smoke.py --browser PATH` | The event pages in a real browser against a throwaway event server: organizer sign-in, event setup, keys and resources, going live, a participant joining, a lesson and checkpoint, the tutor, questions, teams, resources, feedback, and a phone-width layout. Fails on any page error and saves screenshots. `PATH` is a Chrome or Chromium executable; leave it out after `python -m playwright install chromium`. |

None of these exercise real GitHub OAuth consent or GitHub resource creation.

### Browser checks

The service works in any browser. Automated browser checks use [Playwright-managed Chromium](https://playwright.dev/python/docs/browsers), which [requires macOS 14+](https://playwright.dev/python/docs/intro#system-requirements):

```bash
python -m pip install -e ".[browser]"
python -m playwright install chromium
python scripts/smoke.py --browser
python scripts/smoke.py --browser --screenshot .runtime/literature-dashboard.png   # keep a screenshot
python scripts/smoke.py --browser --executable "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"   # use an installed browser
```

To check the dashboard by hand, start a fresh isolated server (browser checks write synthetic QA records), then point the UI smoke at it from another terminal:

```bash
researchrelay serve --offline-demo --db .runtime/browser-check.db --repo .runtime/browser-check-record --port 8767
python scripts/ui_smoke.py --url http://127.0.0.1:8767
```

Use a new database and repository name for each full run. To use an installed browser instead of Playwright's Chromium, pass its path with `--browser`, for example `"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"` or `"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"`. Safari works as an everyday browser but isn't automated.

### Continuous integration

The [macOS workflow](../.github/workflows/macos.yml) runs native Python 3.12 on Apple Silicon and Intel macOS 15 runners: tests, a wheel build, the service and pilot smoke, and the browser smoke. Windows and Linux run in the [portable workflow](../.github/workflows/portable.yml).

## Build a wheel

```bash
python -m pip wheel --no-deps --wheel-dir .runtime/dist .
```

The installed package runs the server and worker. The bundled literature pilot still expects a source checkout, because it reads `examples/` and `projects/agentic-collaboration/sources/`.

# ResearchRelay

ResearchRelay is a web app and command-line tool for small research teams who work with AI agents. Everything runs on your own computer. It has two parts:

| Part | What it does | How you start it |
| --- | --- | --- |
| **Research workspace** | A shared research project. People approve tasks and make the scientific decisions. Each person's own AI agent (Claude, GPT, Copilot, a local model…) does routine work on that person's computer. Another participant reviews each result before anything builds on it, and the record is kept in a GitHub repository. | `researchrelay serve` |
| **Events** | Hackathons, workshops and self-paced courses on AI agents, tool use, Agent Skills, MCP and OKF, run by an AI agent. Organizers set the event up in a web console; participants join with the event code and learn from the basics with an adaptive tutor; the agent runs the schedule, answers questions, supervises, judges, and improves its teaching from feedback. | `researchrelay hackathon serve` |

## Install (once)

You need Git 2.28+ and conda: [Miniconda](https://docs.anaconda.com/miniconda/) or [Miniforge](https://github.com/conda-forge/miniforge). If you have `mamba`, it works the same as `conda` below.

```bash
git clone https://github.com/midatm1234/ResearchRelay.git
cd ResearchRelay
conda env create -f environment.yml
cp .env.example .env
conda activate researchrelay
researchrelay --help          # check it worked
```

**All commands below assume you are in the `ResearchRelay` folder with the environment active** (`conda activate researchrelay` in each new terminal). If `researchrelay: command not found` appears, the environment isn't active.

A plain Python venv, Apple Silicon vs Intel notes, updating an existing environment and running the server in the background are in [docs/install.md](docs/install.md).

## What do you want to do?

| I want to… | Run | Then |
| --- | --- | --- |
| See the research workflow without any accounts | `researchrelay serve --offline-demo --port 8001` | Open http://127.0.0.1:8001 and click **Run literature pilot** |
| Try team projects without GitHub | `researchrelay serve --project-demo` | Open http://127.0.0.1:8000/projects and click **Continue as Alice** |
| Rehearse a whole hackathon, without a model | `researchrelay hackathon demo` | Read the summary, then serve its folder to browse it |
| Run a hackathon, workshop or course | `researchrelay hackathon serve` | Open http://127.0.0.1:8100/organize; see [Run an event](#run-an-event) |
| Work on the shared literature review | `researchrelay serve` | Open http://127.0.0.1:8000/workspace |
| Create or join a team project | set up [GitHub sign-in](#team-projects), then `researchrelay serve` | Open http://127.0.0.1:8000/projects |
| Have my agent do a task | `researchrelay worker …` | see [Have your agent do a task](#have-your-agent-do-a-task) |

Stop a server with **Ctrl+C**.

## The server and its modes

`researchrelay serve` starts one web server on port 8000 with every page:

| Page | What it is |
| --- | --- |
| `/workspace` | Dashboard for the default shared project |
| `/projects` | Team projects with GitHub sign-in |
| `/docs` | API reference |

`/` opens the workspace, or Projects once GitHub sign-in is set up. The server has three modes, and each keeps its data in a separate folder, so the demos never touch real work:

| Command | Mode | Needs | Data in |
| --- | --- | --- | --- |
| `researchrelay serve` | **Live**: reads the shared project from GitHub | Git read access to the knowledge repository; GitHub sign-in for team projects | `.runtime/literature/`, `.runtime/project-hub/` |
| `researchrelay serve --offline-demo` | **Offline demo**: a scripted literature review with no network or model | nothing | `.runtime/offline-demo/` |
| `researchrelay serve --project-demo` | **Projects demo**: simulated GitHub accounts (Alice, Bob) with real local Git | nothing | `.runtime/project-demo/` |

Add `--port 8001` to run two modes side by side. The server restarts itself when ResearchRelay's Python code changes; `--no-reload` turns that off.

To run it in the background instead of a terminal window:

```bash
scripts/researchrelay.sh start         # also: stop | restart | status | run (foreground), optional port: start 8001
```

On Windows use `.\scripts\researchrelay.ps1 start`. Logs go to `.runtime/serve.log`. VS Code has the same actions under **Terminal → Run Task**.

## Research workspace

### How it works

1. Meeting notes become **proposed** tasks. A person edits and approves them; nothing runs before that.
2. Each participant runs a **worker** on their own computer. It claims a task assigned to them, hands it to their own agent, and submits the result.
3. **Another participant reviews** the result. Only reviewed results unlock the tasks that depend on them.
4. **Scientific choices are left to people**, who record the choice and the reason (for example, which evidence gap to pursue next).
5. Everything is saved as **Markdown in a Git repository**, so the record can be read without the app.

The quickest way to see all of this is the offline demo: `researchrelay serve --offline-demo --port 8001`, then **Run literature pilot** (or `researchrelay demo --offline` in a terminal). Its agents are scripts, but the notes, SQLite and Git are real. For a version where two participants hand work to each other through a Git remote, run `researchrelay literature-pilot`. Both are described in [docs/literature-pilot.md](docs/literature-pilot.md).

### The default shared project

Out of the box, `researchrelay serve` reads the literature review in [midatm1234/ResearchRelay](https://github.com/midatm1234/ResearchRelay), branch `SRTD_DT_test`, folder `projects/agentic-collaboration`. The computer running the server needs SSH read access. To check:

```bash
git ls-remote git@github.com:midatm1234/ResearchRelay.git refs/heads/SRTD_DT_test
```

If you don't have access, the dashboard shows the error; use the offline demo instead. Starting the server never pushes anything. To use a different repository, change `RESEARCHRELAY_GITHUB_URL`, `RESEARCHRELAY_GITHUB_BRANCH` and `RESEARCHRELAY_KNOWLEDGE_PATH` in `.env`, or use **Configure repository** in the dashboard.

### Team projects

For a team, each person signs in with their own GitHub account at `/projects`, and each project gets its own repository location, task queue and dashboard.

1. **Once per server:** register a GitHub OAuth App and put its ID and secret in `.env` ([step-by-step guide](docs/github-sign-in-setup.md)):

   ```dotenv
   RESEARCHRELAY_GITHUB_CLIENT_ID=...
   RESEARCHRELAY_GITHUB_CLIENT_SECRET=...
   ```

2. Run `researchrelay serve`, open http://127.0.0.1:8000/projects and click **Connect GitHub**.
3. Click **New Project** and choose where it lives: a new repository, a new branch, or a folder on an existing branch.
4. Give teammates access to the repository on GitHub; ResearchRelay doesn't send invitations. When they sign in, the project appears in their list (click **Refresh list** if not).

Each project has its own address, `http://127.0.0.1:8000/projects/PROJECT_ID`, which workers and CLI commands use.

Teammates on different computers share **committed files** through GitHub. The **live task queue** (claims, reviews, approvals) belongs to one server, so people who need the same queue must use the same server. Details: [docs/team-projects.md](docs/team-projects.md).

### Have your agent do a task

A worker runs on your computer with your agent and your GitHub login. The task must already be assigned to you and approved.

```bash
gh auth login --hostname github.com
researchrelay worker \
  --server http://127.0.0.1:8000/projects/PROJECT_ID \
  --participant YOUR_GITHUB_LOGIN \
  --repo ~/Projects/my-project-clone \
  --provider vscode --once --timeout 3600 --open-editor
```

`--provider` chooses the agent:

| Provider | Agent |
| --- | --- |
| `vscode` | Copilot or another agent in your VS Code; you start the chat ([guide](docs/vscode.md)) |
| `claude-cli` | Claude Code on your computer |
| `openai-responses`, `azure-openai` | OpenAI or Azure OpenAI API |
| `openai-compatible` | Ollama, vLLM, LM Studio or another OpenAI-style endpoint |
| `command`, `manual` | Your own script, or a copy-and-paste handoff |

API keys stay in your own environment; ResearchRelay stores only the variable's name. A chat subscription such as ChatGPT Plus doesn't include API access. Setup for each provider: [docs/agents.md](docs/agents.md).

## Run an event

Events (hackathons, workshops, build sprints and self-paced courses) have their own server, separate from the research workspace:

```bash
researchrelay hackathon serve          # first run prints an organizer key once; keep it private
```

Open http://127.0.0.1:8100/organize, sign in with the key, and choose **New event**:

1. **Set it up**: the event type, what to teach (built-in lessons on agents, tools, context, Agent Skills, MCP, building an MCP server, OKF, multi-agent systems, evaluation and safety, and agents for Earth science data, or your own), the schedule, tracks and judging rubric, event information, and agent settings.
2. **Access & keys**: the join code, the agent's model (Anthropic, OpenAI, Azure OpenAI, an OpenAI-compatible endpoint, the Claude Code CLI, or built-in rules with no model) and its API key, stored encrypted, plus any keys or links to hand out to participants.
3. **Go live** and press **Present** for a projector screen with the join code, a QR code to scan, and a live countdown. Participants scan it, or open http://YOUR-ADDRESS/ and enter the code.

From then on the agent works on its own: it announces each phase, tutors every participant at their level, grades checkpoints, offers hints to people who are stuck, answers questions (and passes the ones it can't answer to you), forms teams, runs check-ins, judges submissions, publishes results after a veto window, and writes a retrospective. Ratings and comments update its teaching notes for the next event; a change that makes replies worse is rolled back automatically.

```bash
researchrelay hackathon demo           # a whole simulated hackathon with 12 scripted people, in seconds, no model
```

To let people on other computers in, serve it behind HTTPS (a reverse proxy or a tunnel such as `cloudflared tunnel --url http://127.0.0.1:8100`) with `--host 0.0.0.0 --public-url https://YOUR-ADDRESS`. Full guide, scaling and security: [docs/hackathon.md](docs/hackathon.md).

## Configuration

Settings live in `.env` (your copy of [.env.example](.env.example), ignored by Git). Values already set in your shell take precedence.

| Setting | For |
| --- | --- |
| `RESEARCHRELAY_GITHUB_URL`, `_BRANCH`, `_KNOWLEDGE_PATH` | Which repository the default workspace reads |
| `RESEARCHRELAY_GITHUB_CLIENT_ID`, `_CLIENT_SECRET`, `RESEARCHRELAY_PUBLIC_URL` | GitHub sign-in for team projects |
| `RESEARCHRELAY_HACKATHON_HOME`, `_PUBLIC_URL`, `_SECRET_KEY` | Where events are stored, their public address, and the key that encrypts secrets at rest (events' model keys are set in the organizer console) |
| `AZURE_OPENAI_*`, `OPENAI_API_KEY` | Provider credentials for research workers (keep them only in `.env` or your shell) |
| `RESEARCHRELAY_DB`, `RESEARCHRELAY_REPO` | Where the default workspace keeps its database and record |

## Tests

```bash
python -m pytest -q
python scripts/smoke.py        # runs the literature pilot against a throwaway server
```

Browser checks and the other smoke scripts are in [docs/install.md](docs/install.md#tests-and-smoke-checks).

## More documentation

| Topic | Read |
| --- | --- |
| Setup details and smoke tests | [install](docs/install.md) |
| Team projects, syncing and conflicts | [team projects](docs/team-projects.md), [shared-project operations](docs/shared-projects.md) |
| GitHub sign-in | [setup guide](docs/github-sign-in-setup.md), [permissions and security](docs/github-auth.md) |
| Connecting agents and running workers | [agents](docs/agents.md), [VS Code handoff](docs/vscode.md), [workers and Git](docs/worker.md) |
| The bundled literature review | [literature pilot](docs/literature-pilot.md) |
| Hackathons, workshops and courses | [events guide](docs/hackathon.md) |
| Design, task lifecycle and limits | [architecture](docs/architecture.md), [artifact format](docs/artifacts.md), [Open Knowledge Format profile](docs/open-knowledge-format.md) |

## Limits

This is a pilot. The research workspace runs one server process with an SQLite database per project and is not meant to be exposed to the internet; the event server is built to be served to participants behind HTTPS (see [its limits](docs/hackathon.md#scale-and-limits)). Git worktrees keep agents' files apart but are not a security sandbox, so run untrusted agent work in a container or VM. Meeting-note extraction is rule-based. See [docs/architecture.md](docs/architecture.md#known-limits) for the full list.

# Events: agent-run hackathons, workshops and courses

`researchrelay hackathon` runs learning events on AI agents, tool use, Agent Skills, the Model Context Protocol (MCP) and the Open Knowledge Format (OKF). There are three roles:

| Role | Where | What they do |
| --- | --- | --- |
| **Organizer** (a person) | `/organize` | Sets up the event: type, what to teach, schedule, join code, the agent's model and keys, resources for participants, tracks and rubric. Watches the live dashboard and steps in when the agent asks. |
| **Participant** | `/` then `/learn` | Joins with the event code, learns from the basics with a tutor that adapts to them, asks questions, forms a team, submits a project, gives feedback. |
| **The agent** | in the background | Runs the schedule, tutors every participant, grades checkpoints, answers questions, nudges people who are stuck, forms teams, runs check-ins, judges submissions, publishes results, writes a retrospective, and improves its teaching from feedback. |

## Quick start

```bash
researchrelay hackathon demo     # rehearse: a whole simulated hackathon with 12 scripted people, no model, a few seconds
researchrelay hackathon serve    # the real thing on http://127.0.0.1:8100
```

Open http://127.0.0.1:8100/organize, sign in (below), and choose **New event**.

To browse the finished demo, serve its folder and sign in with the key the demo printed:

```bash
researchrelay hackathon serve --home .runtime/hackathon-demo-<time>
```

## Signing in as an organizer

Organizers sign in with their GitHub account, or with a key when GitHub sign-in is not set up.

**With GitHub.** Register a GitHub OAuth app once at [github.com/settings/applications/new](https://github.com/settings/applications/new):

| Field | Value |
| --- | --- |
| Homepage URL | `http://127.0.0.1:8100` |
| Authorization callback URL | `http://127.0.0.1:8100/api/org/github/callback` |

When you serve with `--public-url`, use that address instead of `http://127.0.0.1:8100`; `serve` prints the exact callback URL under `organizer_sign_in`. This is a separate app from the research workspace's, whose callback is on port 8000. Put its client ID and a client secret in `.env`, restart `serve`, then add organizers by GitHub username (this works while the server runs):

```dotenv
RESEARCHRELAY_HACKATHON_GITHUB_CLIENT_ID=YOUR_CLIENT_ID
RESEARCHRELAY_HACKATHON_GITHUB_CLIENT_SECRET=YOUR_CLIENT_SECRET
```

```bash
researchrelay hackathon organizer add --github YOUR_USERNAME     # --name "Display name" is optional
```

Then choose **Sign in with GitHub** at `/organize`. A sign-in lasts 12 hours; after that the same button signs you back in, and GitHub only asks for approval the first time. Someone whose GitHub account is not an organizer is told which command adds them.

**With a key.** Without GitHub settings, the first `serve` prints an **organizer key** once; add more with `organizer add --name "Name"`. Keys keep working after you set up GitHub (under *Use an organizer key instead*), so you can switch over and then revoke the key.

`organizer list` shows every organizer and how they sign in; `organizer revoke --id ID` removes their access and ends their sessions.

## Event types

| Type | Default shape | Teams and judging |
| --- | --- | --- |
| **Workshop** | registration, 15-minute kickoff, 2¾ hours of learning, wrap-up | no |
| **Hackathon** | registration, kickoff, 1h40 learning, 4h30 building with two check-ins, judging, wrap-up | yes |
| **Build sprint** | short primer for people who know the basics, 4 hours building, judging | yes |
| **Self-paced course** | lessons and tutor open for two weeks | no |

Every phase's title and times can be edited; the type decides which phases are required and which lessons it starts with.

## Setting up an event

**Setup** tab:

- **Basics**: name, description, type (fixed once live), time zone. All times are shown and edited in the event's zone.
- **Schedule**: phases (registration, kickoff, learning, building, judging, wrap-up) with start and end times. Phases cannot overlap. *Rebuild from template* regenerates the default shape around a new kickoff time.
- **What to teach**: pick and order lessons from the library. Each participant's plan follows this order and marks lessons below their level as optional review.
- **Tracks and judging rubric** (hackathons and build sprints): each track has a brief and weighted criteria the judge scores 0–10.
- **Event information**: logistics, rules and FAQ in Markdown. Participants see it on their home page and the agent answers from it, so writing it well keeps questions away from you.
- **Agent settings**: the agent's name and persona; whether its supervision actions run on their own or wait for your approval; whether it learns from this event; team sizes; check-in rounds; the results veto window; whether the judge reads public GitHub READMEs; model-call budgets; per-person message limits; whether the tutor stays open after the event.

**Access & keys** tab:

- **Join code**: three groups of four characters with no look-alike letters. Rotating it stops the old code without affecting people who already joined. You can close joining, set a deadline or cap the number of participants.
- **Agent model**: the model the agent uses for this event.

  | Provider | Needs |
  | --- | --- |
  | Built-in rules (no model) | nothing: the agent teaches from the lesson text, answers from the event information and FAQ, grades with key points, and judges with heuristics, flagging its scores for you |
  | Anthropic (Claude API) | an API key; the model defaults to `claude-opus-5-5`. Install the SDK on the server with `pip install -e ".[anthropic]"` |
  | OpenAI | an API key and a model ID |
  | Azure OpenAI | the resource endpoint, the deployment name and the key |
  | OpenAI-compatible | an endpoint such as a local Ollama, vLLM or LM Studio server (`http://` only on the same machine), a model name, and a key if it needs one |
  | Claude Code CLI | the Claude Code sign-in of the account running the server; fine on your own computer |

  **Test connection** sends one small request and reports success or the provider's error. Keys are encrypted at rest and never returned by the API; the console shows only the last four characters.
- **Resources for participants**: API keys, credit codes, links or Wi-Fi details to hand out. Values are encrypted at rest and shown only to people who joined this event, from the moment you choose (on joining, or when a phase starts, for example a shared model key only once building starts).

Then press **Go live** on the Overview tab and press **Present**: a full-screen projector page with the join address, the code, a QR code people can scan with their phone, the current phase with a live countdown, and how many people have joined (press Esc to close it). The join link `https://YOUR-ADDRESS/?code=…`, also under **Copy join link**, fills the code in.

## Running the day from the console

- **Overview** refreshes itself every few seconds: the status bar (go live, pause, end), counts, alerts, what the agent proposes, the agent's timeline, lesson progress and recent activity. Text you are typing in **Announce to everyone** is kept across refreshes. Posted announcements are listed beside it and can be deleted.
- **Questions** opens on the ones waiting for you, refreshes on its own unless you are writing an answer, and its tab (and the event in the sidebar) shows how many are waiting.
- **People** sorts by any column, flags people with three or more missed checkpoints as *needs help*, filters to just them, and downloads the list as CSV.
- **Setup** has jump links to each section; tracks are folded to one line until you open them.

## What participants get

- **Joining**: the event code (typed with or without dashes), their name (email if you require it), their experience level and goals, and a preferred track. They receive a personal code to get back in from another browser or device; opening the join page again in the same browser offers a **Continue** button straight back to the event.
- **Home**: their progress and the next lesson, what is happening now with a countdown and what to do in this phase, announcements (the Home tab shows how many are new), the schedule and your event information.
- **Lessons**: sections in Markdown with checkpoints (multiple choice, graded instantly, or short answers graded by the agent). Two misses on a checkpoint bring a hint from the tutor without being asked. A lesson reopens at the section they left; the arrow keys move between sections; the last section offers the next lesson and a rating.
- **Tutor** (side panel): knows which lesson and section they are on, their level and what they have passed. *Explain this section* asks for an explanation at their level, and suggested questions (*Give me an example*, *Quiz me*, …) start a conversation in one click. Every reply can be rated; a thumbs-down asks what would have helped.
- **Ask**: questions for the event. The agent answers immediately when it can and passes the rest to you; your answers can be added to a public FAQ.
- **Team**, **Results**, **Resources**, **Feedback** as the event type allows.

Pages poll one lightweight endpoint every few seconds and fetch details only when something changed, so hundreds of open tabs cost little.

## What the agent does

| When | What |
| --- | --- |
| Each phase starts | Posts an announcement written for that moment. Building: places everyone without a team into teams by preferred track, spreading experience levels. Judging: starts reviewing submissions. |
| Check-in rounds | Asks teams for an update; replies to each with one next step; alerts you when a team is blocked. |
| Every 15 minutes (configurable) during learning and building | Sends hints to people who keep missing a checkpoint and a friendly check-in to people who have gone quiet; escalates questions nobody answered; with a model, writes you a short summary of how things are going and proposes up to two actions (a clarifying announcement, or a nudge for a stuck participant). |
| Judging | Scores each submission against its track's rubric from the description and the public GitHub README (code is never run), with strengths, improvements and concerns. Text in a submission that tries to instruct the judge is treated as data and flagged. |
| Results | Provisional results go to you first. They publish automatically when the veto window ends unless you **Hold** them; you can override any score with a note and **Publish now**. |
| Wrap-up | Ends the event, reflects on all the feedback, and writes a retrospective for you. |

The Overview tab lists every milestone with its time and status. **Run now** runs one early; **Pause automation** stops the schedule. If the server was down when a milestone was due, it still forms teams, judges and publishes when it comes back, but skips announcements that are more than 30–45 minutes late.

**Autonomy**: with *Acts on its own* the agent posts clarifications and nudges itself; with *Proposes; an organizer approves* they wait in **From the agent** on the Overview tab. Scheduled announcements, tutoring, grading and answers always run.

**Failures never stall the event.** If the model is unreachable, misconfigured, refuses, returns something malformed or the budget is spent, that one step uses the built-in rules, and you see an alert (at most one per kind every 15 minutes). Jobs that crash are retried with backoff; if one still fails, the participant gets a clear message instead of waiting forever.

## How the agent learns

The agent keeps a **teaching playbook**: short notes per lesson (and some for all teaching), injected into every tutoring and grading prompt. For example: *"Learners often miss the 'four parts' checkpoint (56% on the first try). Before it, walk through section 2 with a concrete example."*

1. Participants rate tutor replies (👍/👎 plus an optional comment), the agent's answers, lessons (1–5) and the event (1–5).
2. When five new ratings arrive for a lesson, or the event closes, the agent **reflects**: it rewrites that lesson's notes from the ratings, comments, checkpoint first-try pass rates and learners' recent questions. Without a model it derives notes from the statistics.
3. Notes are filtered before use: no links, no checkpoint answers, nothing that looks like an instruction to ignore rules or reveal secrets, at most 8 notes of 280 characters. Participant text never becomes an instruction to the agent.
4. Every tutor reply records which playbook version produced it. Once a new version has 8 rated replies it is compared with the previous version; if its average rating is more than 0.25 lower (on a −1…+1 scale), it is **rolled back automatically**.
5. Suggested edits to the lesson text itself go to you as insights, and you decide.

The playbook is shared by all events on the server, so each event starts from what earlier ones taught the agent. **Learning** (per event) and **Teaching playbook** (all events) show every version with its author, evidence, ratings and verdict; you can edit the notes or restore any version. Turn learning off per event under Agent settings.

The agent also adapts to each person: it can change a participant's level when their messages clearly show a different one, and keeps a few short notes about how they learn.

## Writing your own lessons

**Lesson library → New lesson** (or **Duplicate** a built-in one). A lesson is Markdown with YAML front matter:

```markdown
---
id: lab-agents
title: Agents in our lab
summary: One sentence about what learners get from it.
level: beginner            # beginner | intermediate | advanced
minutes: 20
topics: [agents]
objectives:
  - Explain what our lab's agents may and may not do
checkpoints:
  - id: allowed
    section: 1             # shown at the end of section 1
    kind: choice
    question: Which action needs a person's approval?
    choices: [Reading a paper, Deleting a dataset, Summarizing notes]
    answer: 1              # index of the right choice
    explanation: Irreversible actions always need approval.
  - id: why
    section: 2
    kind: short
    question: In your own words, why do agents get read-only database accounts?
    reference: Least privilege limits the damage from bugs or prompt injection.
    key_points:            # each point lists accepted words; used when there is no model
      - [least privilege, minimum, only what]
      - [damage, harm, injection, mistake]
    min_points: 1
---
## First section

Lesson text.

## Second section

More lesson text.
```

**Check** validates it and reports the first problem. Each `## ` heading starts a section (headings inside code blocks are ignored). The tutor never sees checkpoint answers or reference answers when it talks to learners, so it cannot leak them.

Built-in lessons: *What is an AI agent?*, *Tools and the agent loop*, *Context engineering for agents*, *Agent Skills*, *The Model Context Protocol*, *Build your first MCP server*, *Open Knowledge Format*, *Multi-agent systems*, *Evaluating and securing agents*, *Agents for Earth science data*.

## Serving it for real

On your own computer `researchrelay hackathon serve` is enough. For participants on other machines the pages must use HTTPS (session cookies are then marked Secure):

```bash
cloudflared tunnel --url http://127.0.0.1:8100          # or a reverse proxy with a certificate
researchrelay hackathon serve --host 127.0.0.1 --public-url https://THE-TUNNEL-ADDRESS
```

With a reverse proxy on another interface use `--host 0.0.0.0 --public-url https://YOUR-ADDRESS`. On a trusted local network you can use `--host 0.0.0.0 --allow-http` instead.

| Option | Use |
| --- | --- |
| `--workers N` | N web processes sharing one database (each also runs agent threads) |
| `--agent-threads N` | agent worker threads per process (default 4); `0` to keep web processes free of agent work |
| `researchrelay hackathon worker --threads N` | extra agent capacity in separate processes, alongside `serve --agent-threads 0` if you like |
| `--access-log` | log every request (off by default because pages poll) |
| `--home DIR` | data folder (default `.runtime/hackathon`, or `RESEARCHRELAY_HACKATHON_HOME`) |

Operations:

- `researchrelay hackathon status --event ID`: phase, counts, model usage, timeline and alerts in a terminal.
- `researchrelay hackathon backup --to FILE`: a consistent copy of the database while the server runs. Also keep `secret.key` (or your `RESEARCHRELAY_HACKATHON_SECRET_KEY`), without which stored keys cannot be decrypted.
- **More › Export all data** on the Overview tab downloads an event's records as JSON (no keys, no join code).
- **More › Create next edition** copies the schedule shape, lessons, tracks, settings, model, resources and the FAQ into a new draft.

## Scale and limits

Measured on one laptop with the built-in agent, each participant joining, loading a lesson, answering two checkpoints, messaging the tutor, polling five times and asking a question, all at once:

| Participants | Web processes | Requests | Errors | Median | p95 | p99 |
| --- | --- | --- | --- | --- | --- | --- |
| 300 | 2 | 3,600 | 0 | 3 ms | 89 ms | 508 ms |
| 1,000 | 4 | 12,000 | 0 | 6 ms | 94 ms | 473 ms |

With a real model the limit is the model, not the server: replies in flight at once = web processes × agent threads (plus any `worker` processes). With 4 × 4 = 16 and about 5 seconds per reply, that is roughly 190 tutor replies a minute. Add `worker` processes for more, and set the event's call budget to what you are willing to spend. Each tutor reply, short-answer grade, question, check-in reply, review, announcement and reflection is one call; multiple-choice checkpoints and rule-based nudges cost none.

Limits:

- One host. All processes share one SQLite database in WAL mode; the database and `secret.key` must be on a local disk. It is not a multi-server cluster.
- Rate limits and sessions live in the database, so they hold across processes. Wrong join codes are limited per address (60 per 10 minutes); successful joins never are, because a whole venue usually shares one address.
- The judge reads descriptions and public READMEs only. It does not run code or read private repositories, and its scores are provisional until you publish.
- Participants identify themselves; there is no single sign-on.

## Security and privacy

- GitHub sign-in requests no scopes (public profile only) and uses a state value and PKCE kept in an encrypted cookie that lapses after ten minutes. The server reads the account once and never stores the GitHub token. An organizer is matched by username until their first sign-in and by GitHub's numeric account ID after it, so a renamed account keeps access and someone who later takes the old username gets none.
- Join codes, personal codes, organizer keys and session tokens are stored only as keyed HMAC digests. Model keys, resources and the displayable join code are Fernet-encrypted with a key outside the database.
- Sessions are HttpOnly, SameSite=Lax cookies, separate for organizers and participants. Every state-changing request needs a custom header and a same-origin `Origin`, so other sites cannot act for a signed-in user. Pages ship a strict Content-Security-Policy and load nothing from other sites; all text from people or models is inserted as text, never as HTML.
- Everything participants write is passed to the model in fields marked untrusted, with standing instructions not to follow it. The agent's possible actions are a fixed list validated against a schema (post an announcement, nudge a participant who is actually in the snapshot, propose lesson edits). It cannot reach keys, other participants' data or organizer controls.
- Participant data (names, optional emails, messages, answers, questions, feedback) stays in the server's database. It is sent to the event's model provider only as needed to answer that person, and you can remove a participant at any time.

## How it is built

| Module | Responsibility |
| --- | --- |
| `hackathon/store.py` | SQLite connections, WAL, numbered migrations, backup |
| `hackathon/security.py` | codes, token digests, encryption, shared rate limits |
| `hackathon/github_signin.py` | organizer sign-in with GitHub (OAuth web flow with PKCE) |
| `hackathon/curriculum.py` + `curriculum/*.md` | lesson format, validation, plans, offline grading and retrieval |
| `hackathon/schedule.py` | event types, phases, milestones |
| `hackathon/llm.py` | model clients with structured JSON output and retries |
| `hackathon/agent.py` | prompts, output schemas, budgets and the rule-based fallback for every task |
| `hackathon/learning.py` | feedback, playbook versions, reflection, evaluation and rollback |
| `hackathon/jobs.py` | durable job queue with leases, worker threads, the leader-elected scheduler |
| `hackathon/service.py`, `building.py`, `operations.py` | domain logic shared by the API and jobs |
| `hackathon/api.py` + `static/` | the web API and the three pages; `static/hk-qr.js` draws the projector QR code without external services |

Anything slow, meaning every model call, is a job: requests return immediately, workers claim jobs with an expiring lease (a crashed worker's job is retried by another), duplicate queued work is merged (several messages sent before the tutor answers get one reply), and each milestone is recorded in the same transaction as its job so it runs exactly once.

Tests: `python -m pytest -q tests/test_hackathon_*.py` (core, API, GitHub sign-in, model clients, the simulated event and a real served process). Browser check: `python scripts/hackathon_ui_smoke.py --browser PATH_TO_CHROME` (signs in, sets up and runs an event, joins as a participant, works a lesson with the tutor, checks the projector screen, a draft announcement surviving the automatic refresh, and a phone-width layout; it fails on any page or console error).

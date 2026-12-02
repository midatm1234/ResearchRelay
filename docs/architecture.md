# Architecture, reliability and limits

How the research workspace is built, how tasks move through it, and what it doesn't do yet. For artifact formats see [artifacts](artifacts.md); for workers and Git see [worker integration](worker.md). The HTTP API is documented by the running server at `/docs`.

## Overview

```mermaid
flowchart LR
    H[Scientist / browser] --> API[FastAPI coordination API]
    W1[Alice's worker + chosen agent] --> API
    W2[Bob's worker + own tools] --> API
    API --> DB[(SQLite: authoritative workflow state)]
    API --> A[Immutable Markdown / YAML artifacts]
    W1 --> G[Isolated Git task branches]
    W2 --> G
    A --> G
    G --> PR[GitHub draft PR / repository review policy]
    PR --> I[Fetch + validate + import evidence]
    I --> API
```

- **One server process, one database per project.** The project hub keeps each project's catalog entry, workflow database and repository location separate. SQLite WAL transactions keep concurrent claims and submissions safe. Institutional SSO, high availability and large-scale hosting are out of scope.
- **Coordination is separate from execution.** The server serves the dashboard and API and fetches knowledge from GitHub. Participants' workers poll for tasks and run in their own environments. The offline demo's runner only launches the bundled literature workflow.
- **SQLite owns execution state.** Tasks, attempts, leases, events, artifact versions, submissions, reviews, decisions, measures and demo job status survive browser closes and restarts. There is no in-memory queue.
- **Git holds the project record.** Artifact exports, task code and results, and dashboard snapshots can be reviewed outside the app. Editing a snapshot doesn't change task state. Imported artifact changes become evidence; changes to execution or scope still go through explicit API calls.
- **Meeting extraction is conservative.** The parser recognizes explicit decision and question markers, structured task lines and simple named assignments. Inferred owners, criteria, outputs and dependencies are shown and editable. It keeps the source notes and doesn't claim full language understanding.
- **Scientific authority stays with people.** A submission waits for review; an independent agent's approval lets dependent work start. A scientific decision needs a participant's choice and rationale, and resolving one never starts new scientific work by itself.

Browser polling picks up other participants' changes, so nobody needs to keep a browser open and no messaging service is needed.

## Task lifecycle

```mermaid
stateDiagram-v2
    [*] --> queued: human approves scope
    queued --> running: atomic claim + expiring token
    running --> queued: expired lease / attempts remain
    running --> failed: expired lease / budget exhausted
    running --> blocked: worker needs clarification
    blocked --> queued: human reconciles and retries
    failed --> queued: human retry within budget
    running --> awaiting_review: validated idempotent submission
    awaiting_review --> queued: review requests revision
    awaiting_review --> blocked: review budget exhausted
    awaiting_review --> completed: independent review approves
    queued --> canceled
    running --> canceled
```

### Claims and attempts

Claims last 120 seconds by default and heartbeats renew them; only the current claim token can submit. An expired lease cuts off the previous worker and uses up an attempt. A task gets five attempts by default (at most ten) and at most two requested revisions; any further disagreement becomes a visible human decision. Workers stop submitting after losing a claim or timing out, and stop the local subprocesses they started.

### Submissions

Every submission carries an idempotency key. The submission, its artifact, the event and the task transition commit together. Replaying exactly the same submission returns the stored response, even after a restart; reusing a key with different content is rejected. Artifact versions are immutable and numbered in order, and reviews name the exact version they reviewed. Task dependencies form a validated graph and require reviewed completion. Each worker uses a private, git-ignored exchange folder and commits task-specific records, so separate output branches merge without conflicts.

### Pinned inputs

Input versions are pinned when a task is claimed. A newer input version makes the task not ready, or blocks its submission, and shows both versions. In the task details, a person can compare them and approve the new pins for queued or blocked work; the API also accepts explicitly reconciled `input_refs`. The evidence under a running task is never swapped silently.

### Recovery

The demo job launcher saves its status. Jobs interrupted by a restart are labeled `interrupted`, and rerunning the pilot resumes the supported stages. Other workers recover by polling task state after the lease expires. Worktrees and saved submission payloads remain available for recovery.

## Worker branches and GitHub review

Each participant brings their own clone, agent connection, local tools and GitHub account. The server stores connection settings only, never provider or editor credentials.

```powershell
# In Alice's own environment and project clone:
$env:RESEARCHRELAY_SERVER = "http://127.0.0.1:8000/projects/PROJECT_ID"
researchrelay worker --participant alice --repo D:/research/project --server http://127.0.0.1:8000/projects/PROJECT_ID --once
```

The default Claude tools read and write artifacts. To let a worker run code, set `--allowed-tools` to match the commands you authorize and your local Claude permission rules; see [worker integration](worker.md). API-only and manual connections use the same task, claim, heartbeat, submit, block and review endpoints with no provider dependency.

Publishing to GitHub is opt-in. Point `origin` at the project, sign in to `gh` in the participant's environment, and publish the task branch as a draft PR. ResearchRelay checks the destination, reuses an open PR and never merges; repository protection and review rules apply. Fetching is fast-forward only. New versions edited directly on GitHub can be fetched and imported; conflicting edits to immutable versions and diverged branches need reconciliation.

```powershell
researchrelay publish --repo D:/research/project --github TEAM/PROJECT --branch tasks/human-ai-evidence/attempt-1 --title 'Review human-agent collaboration evidence' --body-file proposal.md
```

Run fetch, import and export on the **server computer**, against its database and the project-record clone in `RESEARCHRELAY_REPO`. Remote participants publish their task branches; they don't keep a second task database. The server can fetch reviewed changes and export updated records to a separate branch for another draft PR:

```powershell
researchrelay fetch --repo D:/research/project-record --branch main
git -C D:/research/project-record switch -c records/session-1
researchrelay export --repo D:/research/project-record
researchrelay publish --repo D:/research/project-record --github TEAM/PROJECT --branch records/session-1 --title 'Session project record' --body-file record-proposal.md
```

The Claude connection uses Claude Code's [programmatic CLI](https://code.claude.com/docs/en/headless); PR operations use the [GitHub CLI](https://cli.github.com/manual/gh_pr_create). Live model runs and remote publication need a configured participant session and aren't part of the credential-free smoke test.

## Access, data and backups

- Git worktrees separate files and branches; they are **not a security sandbox**. Run untrusted agent work in a container, VM or restricted account. The system trusts participants who have project access. Don't expose this pilot directly to the internet.
- Keep datasets, model checkpoints and large outputs in external storage. Provenance should include a storage URI, checksum or version, access instructions, code commit, parameters, environment, evidence, assumptions and limitations.
- Credentials never belong in notes, results, tracked files or storage URLs. Validation rejects named secret fields in metadata, but free text and file contents still need your normal repository secret scanning.
- Back up the database together with its project repository. Use SQLite's backup feature or stop the server before copying; copying a live `.db` file alone can miss recent transactions.
- Runtime state, `.env` and credentials are git-ignored.

## Open Knowledge Format

ResearchRelay adopts [GoogleCloudPlatform/open-knowledge-format, specification 0.2](https://github.com/GoogleCloudPlatform/open-knowledge-format) as a documented assumption. Its workflow profile is **provisional** and not certified as conformant. Its Markdown carries YAML metadata, attribution, generation and provenance fields, source-keyed citations and relationships. Read [format selection and validation boundaries](open-knowledge-format.md) before adding artifact types. Task snapshots written into the shared record are views of SQLite, not a second scheduler.

## Verification

The test suite covers the scientific pilot and its Git history, interrupted execution and claim fencing, competing claims, duplicate and conflicting submissions, dependency gating and stale versions, review and revision limits, artifact validation, cancellation, repository update conflicts, direct Git imports, and GitHub identity and permission scope. The project hub adds OAuth and credential handling, initialization, concurrency and recovery, and two-user HTTP and local Git checks.

How to run the suite, the smoke scripts and the browser checks is in [install](install.md#tests-and-smoke-checks). None of them perform live GitHub OAuth consent, GitHub resource creation or paid model inference.

## Known limits

- One server process and a separate database per project.
- Rule-based meeting extraction.
- Worker worktrees are not security sandboxes.
- Scope changes imported from Git must be reconciled by hand.
- Sign-in is static tokens for the default workspace and GitHub OAuth for team projects; there is no institutional SSO.
- Live model inference and separate GitHub accounts need configured participant sessions.
- The installed package runs the server and worker, but the bundled pilot needs the source checkout's `examples/` and `projects/agentic-collaboration/sources/`.

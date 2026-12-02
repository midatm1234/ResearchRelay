# The literature pilot

ResearchRelay ships with a small literature review on human–agent collaboration that you can run end to end. There are two versions:

- the **offline demo** (`researchrelay serve --offline-demo` or `researchrelay demo --offline`): the full workflow from meeting notes to a human decision, with scripted agents;
- the **two-participant pilot** (`researchrelay literature-pilot`): two participants' agents hand work to each other through a real Git remote.

Neither performs a fresh literature search or calls a model.

## Inputs

- [Meeting notes](../examples/meeting-notes.txt)
- [Verified literature source notes](../projects/agentic-collaboration/sources)
- The 2026-11-04 [search record](../projects/agentic-collaboration/search-record.md), which records what was searched and inspected

## Offline demo

```bash
researchrelay serve --offline-demo --port 8001
```

Open http://127.0.0.1:8001 and choose **Run literature pilot**, or run the same workflow from a terminal:

```bash
researchrelay demo --offline
```

Use one or the other; they share the same offline database (`.runtime/offline-demo/state.db`) and record (`.runtime/offline-demo/project-record`). For another independent session, give both commands matching `--db .runtime/session-2.db --repo .runtime/session-2-record`. Offline mode disables browser sign-in and only listens on your own computer. It refuses a database already bound to a shared project rather than erasing it. Closing the browser doesn't stop the server; press Ctrl+C.

### What happens

1. Meeting notes become an attributed summary, decisions with rationale, editable task proposals and open questions. In the demo, approval of the scope is scripted and labeled as such; normally a participant edits and approves the proposals.
2. Alice inventories evidence on human–AI collaboration while Bob inventories multi-agent coordination evidence, at the same time, in separate Git worktrees. Local Python scripts read the verified notes and record the exact data and code hashes and the environment.
3. Carol reviews both inventories. Only reviewed results unlock Alice's synthesis, which pins the exact versions it used.
4. Carol asks for a revision because the first synthesis leaves out publication status and source-access limits. The revised synthesis separates 7 published papers, 2 preprints, 2 specifications and 1 software manual, and explains the limits of abstract-based evidence.
5. Reviewed results, sources, completion notes and meeting, task, review and decision records are committed to local Git with a dashboard snapshot.
6. The dashboard asks a person which evidence gap to pursue next: update the search, audit full-text methods, or design a small-team handoff evaluation. Their choice and reasoning become a new decision record.

The agents are deterministic scripts; note processing, SQLite and Git are real; pull requests are simulated. Nothing is pushed to GitHub. The source notes keep the access limits of the original search, so this run is not a systematic review and doesn't establish productivity gains.

The **Run literature pilot** button is hidden when the server is bound to a shared project, to protect that project's scope.

## Two-participant pilot

```bash
researchrelay literature-pilot
```

This needs no model, API key, GitHub account or running server. Each run creates a fresh `.runtime/literature-pilot-<run>` folder with `summary.json`, the SQLite state, each participant's workspace and a local bare Git remote. To choose the folder, pass `--workspace .runtime/literature-session-1` (it must be new or empty).

What it does:

- Alice's agent reads the verified source notes and publishes a finding.
- Bob retrieves Alice's commit, reviews it independently, runs the dependent extension task and publishes a related file.
- Alice reviews Bob's result and retrieves his publication.
- An intentionally stale update is submitted and must be resolved as a conflict.

The three task documents in the literature bundle stay **proposals**; importing or opening them never starts work. The pilot creates and approves its own test scope, which is scripted authorization, not a record of a real meeting.

### Pushing to the real GitHub test branch

```bash
researchrelay literature-pilot --remote git@github.com:midatm1234/ResearchRelay.git --branch SRTD_DT_test --live
```

This writes new, uniquely named files under `projects/agentic-collaboration/pilot/` plus the workflow record, using your Git access. Both participants push through **one** Git identity, so it doesn't demonstrate two GitHub accounts, and the agents are still local scripts, so it is **not** live Claude or GPT inference. Check `github_transport_live`, `model_inference_live`, commit hashes, file paths and the stale-edit status in the printed summary rather than assuming which parts ran live.

## Size limits

Project context is limited to **1,000 Markdown documents**, **1,000,000 UTF-8 bytes per document** and **50,000,000 bytes in total**. A publication holds at most **30 documents** and **2,000,000 bytes**. Keep large data and model outputs in external storage and publish versioned references to them. Direct publication uses a normal push; if branch protection rejects it, use your PR and review path (for example `researchrelay publish`). Protection is never bypassed.

## Evaluating a working session

The dashboard's assessment records actual human coordination minutes, a 1–5 rating of handoff clarity and a short observation. Workers can also record clarification requests. Derived measures include task execution time, review cycles, rework and unresolved blockers. Measures from the demo are labeled scripted or derived; human measures you didn't record stay blank.

A suggested offline session: inspect the supplied notes, correct the proposed scope, run the pilot, compare the first and revised synthesis, resolve the decision with a rationale, and note whether you can tell what others finished and what needs attention. Compare coordination time and understanding with your current process before claiming any productivity gain.

The most useful next step is a real two-participant session with each scientist's own editor agent or API/CLI worker, recording source corrections, handoff clarity and coordination time.

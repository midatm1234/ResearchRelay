---
id: multi-agent
title: Multi-agent systems
summary: When to split work across several agents, the common patterns, and how to keep them coordinated and affordable.
level: intermediate
minutes: 25
topics: [agents, multi-agent]
objectives:
  - Name common multi-agent patterns and when each fits
  - Explain why subagents with separate context help on large tasks
  - Coordinate agents through explicit, shared state
  - Weigh the extra cost and failure modes
checkpoints:
  - id: pattern
    section: 2
    kind: choice
    question: You need to research ten competitors independently and then write one comparison. Which pattern fits best?
    choices:
      - One agent doing everything in a single long conversation
      - An orchestrator that sends each competitor to a worker agent in parallel, then combines their summaries
      - Ten agents that all edit the same document at once with no coordinator
      - A fixed workflow with no model calls
    answer: 1
    explanation: Independent sub-tasks fan out well to workers with their own context; the orchestrator gets short summaries back and writes the comparison.
  - id: costs
    section: 4
    kind: short
    question: Give two reasons not to use multiple agents for a task one agent can handle.
    reference: Multiple agents multiply token cost and latency, add coordination overhead and new failure modes such as conflicting edits or lost context between handoffs, and are harder to debug and evaluate.
    key_points:
      - [cost, costs, tokens, expensive, money, price]
      - [latency, slow, slower, time]
      - [coordination, conflict, conflicts, handoff, communication, lost context, overhead]
      - [debug, debugging, harder, complex, complexity, evaluate, testing]
    min_points: 2
    explanation: Every extra agent costs tokens and time and adds ways to fail. Use more agents only when the task parallelizes or truly exceeds one context.
---
## Why more than one agent?

A single agent works in one context window. Large tasks strain it: research across dozens of sources, or changes across a big codebase, fill the context with material that is irrelevant to the next step.

Splitting work across agents can help when:

- **Sub-tasks are independent** and can run in parallel, saving wall-clock time.
- **Each sub-task needs a lot of reading** that the rest of the task does not need. A worker reads 50 pages and returns a one-paragraph summary.
- **A fresh perspective helps**: a separate reviewer agent, with no stake in the first draft, catches more mistakes.
- **Different tools or permissions** are needed. For example, only one agent may write to production.

```visual subagent-context
caption: Token counts are illustrative. Watch where the reading ends up.
```

## Common patterns

- **Orchestrator and workers (subagents)**: a lead agent plans, sends sub-tasks to workers with their own context, and combines the results. The most common pattern.
- **Pipeline or handoff**: agent A produces something, agent B takes it from there (for example research, then writing, then editing).
- **Parallel fan-out**: the same instructions applied to many items at once (each file, each document, each customer).
- **Generator and reviewer**: one agent drafts, another critiques against criteria, and the first revises. Stop after a fixed number of rounds or when the reviewer approves.


```visual agent-patterns
```

Many agent tools build some of this in. Claude Code, for example, can start **subagents** for focused sub-tasks and receive their summaries.

## Coordinating through shared state

Agents do not share memory. They coordinate through what you give them:

- **Clear task briefs**: each worker gets a self-contained goal, inputs, output format and limits. A vague brief is the main cause of poor worker results.
- **Structured results**: ask workers for a fixed shape (for example JSON with `findings`, `sources` and `open_questions`) so the orchestrator can combine them reliably.
- **Shared files or a repository**: notes, task lists and results in files (often in Git) let agents, and people, see what others did. This is how ResearchRelay coordinates participants' agents: tasks, results and reviews are recorded artifacts, not chat.
- **One writer per resource**: avoid two agents editing the same file at once; give each its own branch or folder and merge deliberately.

```visual files
title: Shared state for a small agent team
open: tasks/compare-frameworks.md
files:
  - path: tasks/compare-frameworks.md
    note: A self-contained brief. The worker starts with nothing else, so the brief states the goal, inputs, output shape and limits.
    content: |
      # Brief: compare three agent frameworks

      Goal: decide which framework fits our support bot.
      Inputs: the documentation links in sources.md. Ignore blog posts.
      Output: results/compare-frameworks.json, in this shape:
        {"findings": [...], "sources": [...], "open_questions": [...]}
      Limits: at most 20 tool calls; read-only; no code changes.
  - path: tasks/summarize-tickets.md
    note: Another worker's brief. Each worker has its own task and its own output file.
    content: |
      # Brief: summarize last week's support tickets

      Goal: list the five most common problems, with a count for each.
      Output: results/summarize-tickets.json, same shape as above.
  - path: results/compare-frameworks.json
    note: A structured result. Because every worker uses the same shape, the orchestrator can combine results reliably.
    content: |
      {
        "findings": ["Framework B has built-in retries and tracing"],
        "sources": ["https://example.org/framework-b/docs"],
        "open_questions": ["Does B support our single sign-on setup?"]
      }
  - path: results/summarize-tickets.json
    note: Written only by the ticket worker. One writer per file keeps agents from overwriting each other. Still running, so it is empty.
  - path: NOTES.md
    note: The orchestrator's progress notes. People and agents can both see what is done and what is left.
    content: |
      # Progress
      - [x] compare-frameworks (worker 1)
      - [ ] summarize-tickets (worker 2, running)
      - [ ] write the recommendation (after both)
```

## Costs and failure modes

Multi-agent systems typically use **several times more tokens** than a single agent, and they fail in new ways:

- workers misunderstand an underspecified brief,
- important context is lost in a handoff,
- agents duplicate work or produce conflicting changes,
- errors compound across a pipeline,
- it is harder to see why the final answer is wrong.

So: start with one agent. Move to several when you can point to a specific benefit (parallelism, context isolation, independent review), keep briefs explicit, set limits per agent, and log every handoff so you can debug it.

```visual sort
title: One agent or several?
prompt: Start with one agent. Which tasks have a specific reason to split?
buckets: [One agent is enough, Several agents help]
items:
  - text: Fix a typo in one documentation page
    bucket: One agent is enough
    why: Small and sequential; splitting adds cost and handoffs.
  - text: Answer a customer's billing question
    bucket: One agent is enough
    why: One context holds everything it needs.
  - text: Write a short email reply
    bucket: One agent is enough
    why: No parallelism, isolation or review benefit to point to.
  - text: Summarize 40 independent contracts by tomorrow
    bucket: Several agents help
    why: Independent items can fan out in parallel.
  - text: Research five sub-topics that each need 50 pages of reading
    bucket: Several agents help
    why: Workers keep the reading in their own context and return summaries.
  - text: Have a fresh reviewer check a risky database migration
    bucket: Several agents help
    why: An independent reviewer with no stake in the draft catches more mistakes.
```

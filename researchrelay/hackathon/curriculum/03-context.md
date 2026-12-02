---
id: context-engineering
title: Context engineering for agents
summary: What to put in front of the model at each step - instructions, examples, retrieved knowledge and memory - and what to leave out.
level: beginner
minutes: 20
topics: [agents, prompting]
objectives:
  - Write a system prompt that states role, goal, rules and output format
  - Explain why a bigger context is not always better
  - Choose between putting knowledge in the prompt, retrieving it, or giving a tool to fetch it
  - Keep long-running agents on track with notes and summaries
checkpoints:
  - id: system-prompt
    section: 1
    kind: short
    question: Name three things a good system prompt for an agent should state.
    reference: Its role, the goal or task, the rules and limits (what it may and may not do), the tools it should prefer, and the output format.
    key_points:
      - [role, persona, who]
      - [goal, task, purpose, objective, job]
      - [rule, rules, constraint, constraints, limit, limits, must not, never, boundaries]
      - [format, output, structure, json, style]
      - [tool, tools, when to use]
    min_points: 3
    explanation: Role, goal, rules or limits, and output format are the backbone; mention which tools to prefer and when to stop or ask for help.
  - id: more-context
    section: 2
    kind: choice
    question: Your agent gets worse after you paste your whole 300-page manual into its prompt. What is the most likely reason?
    choices:
      - Models cannot read manuals
      - The relevant facts are buried in a lot of irrelevant text, which dilutes attention and raises cost
      - The manual needs to be in JSON
      - System prompts are ignored when they are long
    answer: 1
    explanation: Context is a budget. Irrelevant text costs tokens and makes it harder for the model to find what matters. Retrieve or fetch only what the current step needs.
  - id: retrieval-choice
    section: 3
    kind: choice
    question: Your agent needs today's stock levels from a warehouse database that changes every minute. What fits best?
    choices:
      - Paste a daily export into the system prompt
      - Fine-tune the model on last month's data
      - Give the agent a tool that queries the current stock level
      - Ask the user to type the numbers in
    answer: 2
    explanation: Fast-changing data belongs behind a tool, so the agent fetches fresh values exactly when it needs them.
---
## The system prompt

The **context** is everything the model sees in one request: the system prompt, the conversation so far, tool definitions and tool results. The model knows nothing else, so **what you put in the context decides what it can do.**

The system prompt sets the frame. For an agent, state:

- **Role and goal**: *"You are a support agent for Acme's billing system. Resolve the customer's billing question."*
- **Rules and limits**: what it must never do (*"Never issue refunds over $100; escalate those to a human"*).
- **Tool guidance**: which tools to prefer and when (*"Look up the account before answering"*).
- **When to stop or ask**: *"If you cannot verify the account, ask the customer for their invoice number."*
- **Output format**: plain text, Markdown, or a JSON schema.

Write it like a briefing for a smart new colleague: explain *why* a rule exists, give one or two short examples of good output, and avoid shouting in capital letters. Clear reasons generalize better than long lists of absolute rules.

```visual sort
title: Build a system prompt
prompt: Each line comes from a support agent's system prompt. Which job does it do?
buckets: [Role and goal, Rules and limits, Tool guidance, When to stop or ask, Output format]
items:
  - text: You are a support agent for Acme's billing system.
    bucket: Role and goal
    why: It tells the model who it is.
  - text: Resolve the customer's billing question in this conversation.
    bucket: Role and goal
    why: It states what success looks like.
  - text: Never issue refunds over $100; escalate those to a person, because larger refunds need a manager's sign-off.
    bucket: Rules and limits
    why: A firm limit, with its reason, so the model applies it sensibly.
  - text: Look up the account before answering anything about charges.
    bucket: Tool guidance
    why: It says which tool to use, and when.
  - text: If you cannot verify the account, ask for the invoice number.
    bucket: When to stop or ask
    why: It tells the model what to do when it is stuck.
  - text: Reply in plain text, in at most three short paragraphs.
    bucket: Output format
    why: It fixes the shape of the answer.
```

## Context is a budget

More context is not automatically better:

- Every token costs money and time, on every step of the loop.
- Long, mostly irrelevant context makes it harder for the model to notice the few facts that matter.
- Old tool results pile up. After twenty steps, the start of the conversation may be mostly noise.

So, at each step, aim for **the smallest set of high-signal information** that lets the model take the right next action.


```visual context-window
caption: Token counts are illustrative. Real windows range from tens of thousands to over a million tokens, but the shape of the problem is the same.
```

Practical habits:

- Return **short tool results**: summaries, the top few search hits, or an ID the model can use to fetch details.
- **Trim or summarize** old steps in long sessions.
- Put **stable** content (instructions, tool definitions) first and **changing** content last. Many providers can cache a repeated prefix, which makes repeated requests cheaper and faster.

## Where knowledge should live

| Kind of knowledge | Put it… |
| --- | --- |
| Small, always needed (rules, style, key facts) | In the system prompt |
| Large, but only a slice is needed per question (manuals, docs) | **Retrieve** the relevant passages and add them per step |
| Changes often, or must be exact (stock levels, account data) | Behind a **tool** the agent calls when it needs it |
| Reusable know-how for a kind of task (how to write a release note) | A **skill** that loads only when relevant (see the Agent Skills lesson) |


```visual sort
title: Where should it live?
buckets: [System prompt, Retrieval, A tool, A skill]
items:
  - text: Never issue refunds over $100
    bucket: System prompt
    why: A small rule needed on every request.
  - text: Write in a friendly tone without jargon
    bucket: System prompt
    why: Small, stable and always relevant.
  - text: The 400-page product manual
    bucket: Retrieval
    why: Large, and each question needs only a slice of it.
  - text: Ten years of support articles
    bucket: Retrieval
    why: Find the few passages that match and add only those.
  - text: A flight's live departure time
    bucket: A tool
    why: It changes constantly, so fetch it when needed.
  - text: The customer's current account balance
    bucket: A tool
    why: It must be exact and current.
  - text: How our team writes release notes
    bucket: A skill
    why: Reusable know-how for one kind of task, loaded only when relevant.
  - text: The steps for filling in the expense-report form
    bucket: A skill
    why: A procedure for some tasks, not for every request.
```

**Retrieval** usually means: split documents into passages, find the passages most related to the question (by keywords or by vector similarity, called *embeddings*), and paste only those into the prompt.

## Memory for long tasks

The model forgets everything between requests, so long-running agents need deliberate memory:

- **Conversation history**: the simplest memory, but it grows without bound.
- **Summaries**: periodically replace old turns with a short summary of decisions and open questions.
- **Notes files**: let the agent write a progress file (for example `NOTES.md`) and read it back later. Coding agents use this to pick up work across sessions.
- **Structured state**: store facts the agent must not get wrong, such as a customer ID or a budget, in your application, and pass them in explicitly.

```visual sequence
title: Picking up after a restart
actors: [Session 1, NOTES.md, Session 2]
steps:
  - from: Session 1
    to: Session 1
    label: works through steps 1-3 of a migration
    note: Everything the agent knows lives in this session's context.
  - from: Session 1
    to: NOTES.md
    label: writes progress, decisions, next step
    note: Before the session ends or the context fills up, it saves what matters.
    detail: |
      # Migration notes
      Done: 1. schema copied  2. users migrated  3. orders migrated
      Decision: keep old IDs in a legacy_id column
      Next: migrate invoices; watch for currency rounding
  - from: Session 1
    to: Session 1
    label: session ends, its context is gone
    note: Nothing from session 1's conversation carries over.
  - from: NOTES.md
    to: Session 2
    label: reads the notes first
    note: A fresh session starts from the notes instead of from zero.
  - from: Session 2
    to: Session 2
    label: continues with step 4, invoices
    note: It passes the test below. Restarted with only its notes, the agent could continue.
```

A good test: if the agent were restarted right now, with only its notes, could it continue? If not, it is relying on context that will eventually be lost.

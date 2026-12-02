---
id: agent-skills
title: Agent Skills
summary: Package reusable know-how as a SKILL.md folder that an agent loads only when a task needs it.
level: beginner
minutes: 25
topics: [skills]
objectives:
  - Describe what a skill is and the problem it solves
  - Write a SKILL.md with valid name and description front matter
  - Explain progressive disclosure and why the description matters most
  - Choose between a skill, an MCP server and a system prompt
checkpoints:
  - id: required-fields
    section: 2
    kind: choice
    question: Which front matter fields does every SKILL.md need?
    choices:
      - title and version
      - name and description
      - id and tools
      - author and license
    answer: 1
    explanation: A skill needs a name (lowercase letters, numbers and hyphens) and a description that says what it does and when to use it.
  - id: progressive
    section: 3
    kind: short
    question: Why can an agent have dozens of skills installed without filling its context window?
    reference: Progressive disclosure - at startup only each skill's name and description are loaded; the full SKILL.md body and any bundled files are read only when a task needs that skill.
    key_points:
      - [name, description, metadata, summary, short]
      - [only when, when needed, on demand, relevant, needed, later, loaded when]
      - [progressive, disclosure, lazy, lazily]
    min_points: 2
    explanation: Only names and descriptions sit in context up front. The body and extra files load on demand, so unused skills cost almost nothing.
  - id: skill-or-mcp
    section: 4
    kind: choice
    question: Your team wants the agent to follow your house style for writing incident reports. What fits best?
    choices:
      - An MCP server
      - A skill with the template and guidelines
      - Fine-tuning a new model
      - A cron job
    answer: 1
    explanation: Know-how, procedures and templates are what skills are for. An MCP server is for connecting the agent to external systems and live data.
---
## What a skill is

A **skill** is a folder that teaches an agent how to do a particular kind of task: instructions, plus optional scripts, templates and reference files. Think of it as an onboarding guide you hand to a capable new colleague, which they open only when the task calls for it.

Skills solve a common problem: you keep pasting the same long instructions ("here is how we write release notes", "here is how to fill in this form") into prompts. A skill packages that know-how once, and the agent pulls it in automatically when relevant.

Agent Skills is an open format. Claude Code, the Claude apps and API, and a growing number of other agent tools can load the same skill folders.

```visual files
title: Inside a skill folder
open: release-notes/SKILL.md
files:
  - path: release-notes/SKILL.md
    note: Required. The name and description in the front matter are always in the agent's context; the rest loads only when a task matches.
    content: |
      ---
      name: release-notes
      description: Write release notes from merged pull requests in our house style. Use when the user asks for release notes, a changelog entry, or a summary of what shipped.
      ---

      # Release notes
      1. Run `python scripts/changelog.py --since <last tag>`.
      2. Group changes into Added, Changed and Fixed.
      3. Fill in template.md, one line per change.
  - path: release-notes/template.md
    note: Optional reference file. The agent opens it only because SKILL.md tells it to.
    content: |
      ## What's new in {version}

      ### Added
      - ...

      ### Changed
      - ...

      ### Fixed
      - ...
  - path: release-notes/scripts/changelog.py
    note: Optional script. The agent runs it instead of reading it, so only its output uses context, and the result is exact every time.
    content: |
      """List pull requests merged since a tag."""
      import subprocess
      import sys

      since = sys.argv[sys.argv.index("--since") + 1]
      log = subprocess.run(["git", "log", f"{since}..HEAD", "--merges", "--format=%s"],
                           capture_output=True, text=True, check=True).stdout
      for line in log.splitlines():
          print("-", line)
```

## Writing SKILL.md

`SKILL.md` starts with YAML front matter, followed by Markdown instructions:

```visual code-map
title: What the agent sees, and when
caption: At startup only the front matter is in context. The rest of the file waits until a task matches.
left:
  title: SKILL.md
  code: |
    ---
    name: release-notes
    description: Write release notes from merged pull requests in our house style. Use when the user asks for release notes, a changelog entry, or a summary of what shipped.
    ---

    # Release notes

    ## Steps
    1. Run `python scripts/changelog.py --since <last tag>` to list merged pull requests.
    2. Group changes into Added, Changed and Fixed. Skip internal refactors.
    3. Fill in `template.md`. One line per change, written for users, not developers.

    ## Style
    - Lead with the user benefit: "You can now export reports as CSV."
    - Link each item to its pull request.
right:
  title: In the agent's context at startup
  code: |
    Available skills:
    - release-notes: Write release notes from merged pull requests in our house style. Use when the user asks for release notes, a changelog entry, or a summary of what shipped.
    - (one line like this for every installed skill)
links:
  - left: 'name: release-notes'
    right: 'release-notes:'
    label: 'name: lowercase letters, digits and hyphens'
  - left: 'description: Write release notes from merged pull requests in our house style. Use when the user asks for release notes, a changelog entry, or a summary of what shipped.'
    right: 'Write release notes from merged pull requests in our house style. Use when the user asks for release notes, a changelog entry, or a summary of what shipped.'
    label: 'description: what it does and when to use it'
  - left: '# Release notes'
    label: The body loads only when a task matches
  - left: 'scripts/changelog.py'
    label: Scripts and files load only if the steps need them
```

The two required fields:

- **name**: lowercase letters, numbers and hyphens (for example `release-notes`), at most 64 characters.
- **description**: what the skill does **and when to use it**, at most 1024 characters. This is the most important line you will write, because it is how the agent decides whether to load the skill.

In Claude Code, project skills live in `.claude/skills/<name>/SKILL.md` (shared with your team through the repository) and personal skills in `~/.claude/skills/<name>/SKILL.md`.

## Progressive disclosure

Skills load in stages, so an agent can have many installed at little cost:

1. **At startup**: only each skill's `name` and `description` go into the context.
2. **When a task matches**: the agent reads the full `SKILL.md` body.
3. **Only if needed**: it opens the extra files or runs the scripts that `SKILL.md` points to.


```visual skill-loading
caption: 'Token counts are illustrative. The point is the shape: metadata for every skill, full instructions for one.'
```

This is why the description must be specific. *"Helps with documents"* will be loaded at the wrong times or not at all. *"Fill in the Acme expense-report PDF from receipts. Use when the user mentions expenses, receipts or reimbursement"* tells the agent exactly when it applies.

Tips for good skills:

- Keep `SKILL.md` focused; move long reference material into separate files and say when to read them.
- Prefer **scripts** for steps that must be exact (parsing, calculations, file conversion); the agent runs the script instead of improvising.
- Test the trigger: ask for the task in a few different phrasings and check that the skill loads.
- Treat third-party skills like code: read them before installing, especially any scripts.

## Skills, MCP servers and prompts

| Use | When you want to… |
| --- | --- |
| **System prompt** | Set rules and context that apply to every request |
| **Skill** | Teach a procedure, template or house style that applies to some tasks |
| **MCP server** | Connect the agent to an external system: an API, a database, live data or actions |


```visual sort
title: Prompt, skill or MCP server?
buckets: [System prompt, Skill, MCP server]
items:
  - text: Always answer in British English
    bucket: System prompt
    why: A rule for every request.
  - text: You are the support agent for Acme's billing system
    bucket: System prompt
    why: Role and goal apply to everything the agent does.
  - text: Our seven-step release checklist
    bucket: Skill
    why: A procedure for one kind of task.
  - text: How our team triages bug reports
    bucket: Skill
    why: Know-how that loads only when triaging.
  - text: Read and create GitHub issues
    bucket: MCP server
    why: Access to an external system.
  - text: Query the sales database
    bucket: MCP server
    why: Live data behind an API or a database.
```

They work well together. For example, an MCP server gives access to your ticket system, and a skill explains how your team triages tickets using that server's tools.

---
id: okf
title: Open Knowledge Format (OKF)
summary: Keep knowledge that people and agents share as plain Markdown files with typed front matter, provenance and history, reviewable in Git.
level: intermediate
minutes: 20
topics: [okf, knowledge]
objectives:
  - Explain why agents benefit from a shared, plain-text knowledge format
  - Describe an OKF concept - Markdown with YAML front matter and a type
  - Recognize the reserved index.md and log.md files in a bundle
  - Record provenance so readers can tell sources, authors and verification apart
checkpoints:
  - id: required-key
    section: 2
    kind: choice
    question: Which front matter key does every OKF concept need?
    choices:
      - id
      - title
      - type
      - author
    answer: 2
    explanation: OKF requires only a nonempty type. Tools such as ResearchRelay add their own extra fields on top.
  - id: identity
    section: 2
    kind: choice
    question: In an OKF bundle, what identifies a concept?
    choices:
      - A random UUID in its front matter
      - Its file path relative to the bundle, without the .md extension
      - The first heading in the file
      - The Git commit that created it
    answer: 1
    explanation: A concept's identity is its bundle-relative filename without .md, which is why plain relative links between concepts work.
  - id: provenance
    section: 4
    kind: short
    question: Why should an agent-written concept record both who generated it and whether anyone verified it?
    reference: So readers can tell machine-produced content from human-checked content and judge how far to trust it; generation is not verification, and sources show where each claim came from.
    key_points:
      - [trust, reliable, reliability, confidence, judge]
      - [verified, verify, verification, checked, review, reviewed, human]
      - [generated, agent, machine, produced, author, who wrote]
      - [source, sources, evidence, citation, where]
    min_points: 2
    explanation: Recording generation separately from verification, plus sources for claims, lets people and other agents decide how much to rely on a document.
---
## Why a knowledge format for agents?

Agents are good at reading and writing text, but they forget everything between sessions. Teams that work with agents need somewhere to keep what they have learned: findings, decisions, definitions and sources, in a form that:

- **people can read and review**, for example in a pull request,
- **agents can read and update** without a special database or API,
- **records where each claim came from**, and who checked it.

```visual sort
title: Chat memory or a knowledge bundle?
prompt: Which one has each property?
buckets: [Only in a chat session, In an OKF bundle]
items:
  - text: Gone when the session ends
    bucket: Only in a chat session
    why: Models forget everything between sessions.
  - text: Reviewed by a teammate in a pull request
    bucket: In an OKF bundle
    why: Plain files in Git have diffs, authors and history.
  - text: Each claim points to the source it came from
    bucket: In an OKF bundle
    why: Concepts list sources and can footnote their claims.
  - text: Records who checked a claim, separately from who wrote it
    bucket: In an OKF bundle
    why: generated and verified are separate fields.
  - text: Buried somewhere in a long transcript
    bucket: Only in a chat session
    why: Nothing organizes it into findings, decisions or definitions.
  - text: Readable by the next agent without a special database or API
    bucket: In an OKF bundle
    why: It is just Markdown files in a folder.
```

The **Open Knowledge Format (OKF)** is an open specification for exactly this: knowledge as a folder of plain Markdown files with structured front matter. Because it is plain files, it works naturally with Git: every change has an author, a diff and a history.

This lesson follows OKF 0.2 as selected by ResearchRelay (see `docs/open-knowledge-format.md` in the repository for the exact version and how ResearchRelay applies it).

## Concepts and bundles

A **bundle** is a folder of knowledge. Each piece of knowledge is a **concept**: a UTF-8 Markdown file that starts with YAML front matter.

```markdown
---
type: finding
sources:
  - resource: https://example.org/paper-on-agent-handoffs
---
# Handoff notes reduce rework

Teams that left a short written handoff note between agent sessions
repeated less work in the small study we reviewed.[^1]

[^1]: See the source listed above.
```

Key rules:

- The only required front matter key is **`type`**, and it must not be empty. Type names are open: `finding`, `decision`, `glossary-term`, or your own.
- A concept's **identity is its file path within the bundle, without `.md`**. So `findings/handoff-notes.md` is the concept `findings/handoff-notes`, and other concepts link to it with an ordinary relative Markdown link.
- Unknown types and extra keys are allowed and should be preserved by tools, so the format can be extended without breaking readers.

```visual code-map
title: Read a concept like a tool does
caption: The right side is illustrative. OKF defines the files, not a JSON shape for tools.
left:
  title: findings/handoff-notes.md
  code: |
    ---
    type: finding
    sources:
      - resource: https://example.org/paper-on-agent-handoffs
    team_rating: 4
    ---
    # Handoff notes reduce rework

    Teams that left a short handoff note repeated less work.
    This supports [our decision](../decisions/use-okf.md).
right:
  title: What a tool reading the bundle learns
  code: |
    {
      "concept": "findings/handoff-notes",
      "type": "finding",
      "sources": ["https://example.org/paper-on-agent-handoffs"],
      "team_rating": 4,
      "links_to": ["decisions/use-okf"]
    }
links:
  - right: '"concept": "findings/handoff-notes"'
    label: Identity is the file path without .md
  - left: 'type: finding'
    right: '"type": "finding"'
    label: type is the only required key
  - left: 'resource: https://example.org/paper-on-agent-handoffs'
    right: '"sources": ["https://example.org/paper-on-agent-handoffs"]'
    label: sources say where the claim came from
  - left: 'team_rating: 4'
    right: '"team_rating": 4'
    label: Unknown keys are kept, so the format can grow
  - left: '[our decision](../decisions/use-okf.md)'
    right: '"links_to": ["decisions/use-okf"]'
    label: Ordinary relative links connect concepts
```

## Reserved files: index and log

Two filenames have special meaning and are not concepts:

- **`index.md`**: a listing that helps readers navigate the bundle. Index files have no front matter, except that the bundle's root index may declare `okf_version`.
- **`log.md`**: the bundle's history, with newest-first ISO date headings (for example `## 2026-11-04`) and no front matter.

Links that point to missing concepts are allowed by the format, so good tools **report** broken links rather than refusing the whole bundle.


```visual files
title: Explore a small bundle
open: findings/handoff-notes.md
files:
  - path: index.md
    note: Reserved, not a concept. The root index helps readers navigate and may declare okf_version.
    content: |
      ---
      okf_version: "0.2"
      ---
      # Team knowledge

      - [Handoff notes reduce rework](findings/handoff-notes.md)
      - [We keep knowledge as OKF](decisions/use-okf.md)
      - [Glossary: concept](glossary/concept.md)
  - path: log.md
    note: Reserved, not a concept. The bundle's history, newest date first, with no front matter.
    content: |
      # Log

      ## 2026-11-04
      - Added findings/handoff-notes (draft, written by an agent).

      ## 2026-10-28
      - Recorded decisions/use-okf.
  - path: findings/handoff-notes.md
    note: 'A concept. Its identity is its path without .md: findings/handoff-notes. Only type is required.'
    content: |
      ---
      type: finding
      sources:
        - resource: https://example.org/paper-on-agent-handoffs
      ---
      # Handoff notes reduce rework

      Teams that left a short handoff note between agent sessions
      repeated less work in the small study we reviewed.[^1]

      [^1]: See the source listed above.
  - path: decisions/use-okf.md
    note: 'Another concept: decisions/use-okf. Type names are open, so "decision" is just a name this team chose.'
    content: |
      ---
      type: decision
      ---
      # We keep knowledge as OKF

      Plain Markdown files in Git: every change has an author, a diff and a history.
      This follows from [the handoff finding](../findings/handoff-notes.md).
  - path: glossary/concept.md
    note: Concepts link to each other with ordinary relative Markdown links.
    content: |
      ---
      type: glossary-term
      ---
      # Concept

      One piece of knowledge: a Markdown file with YAML front matter.
```

## Provenance and lifecycle

OKF separates *where knowledge came from* from *whether someone checked it*:

- **`sources`**: a list of entries, each naming a `resource` (such as a URL). Claims can point to sources with footnotes.
- **`generated`**: who or what produced the document, for example an agent and its version.
- **`verified`**: optional records of someone checking it. Generation is not verification; never record a verification that did not happen.
- **Lifecycle**: a concept can be `draft`, `stable` or `deprecated`.

For agents, this matters a lot. An agent can draft a finding with sources and mark it as generated by itself; a scientist reviews it and adds a verification; a later agent reading the bundle can tell which claims a person has checked.


```visual sequence
title: From agent draft to verified knowledge
caption: Field shapes follow ResearchRelay's OKF profile; actors are written as producer/version for agents and human:id for people.
actors: [Agent, Bundle in Git, Scientist, Later agent]
steps:
  - from: Agent
    to: Bundle in Git
    label: draft + sources + generated
    note: The agent writes a draft concept, cites its source and records that it produced the text.
    detail: |
      type: finding
      status: draft
      sources:
        - resource: https://example.org/paper-on-agent-handoffs
      generated:
        by: research-agent/1.3
        at: 2026-11-04T10:12:00Z
  - from: Scientist
    to: Bundle in Git
    label: reviews the pull request
    note: A person reads the claim and checks it against the source.
  - from: Scientist
    to: Bundle in Git
    label: adds verified, marks stable
    note: Verification is its own record. Generation is not verification, so it is never inferred.
    detail: |
      status: stable
      verified:
        - by: human:rivera
          at: 2026-11-06T15:40:00Z
  - from: Later agent
    to: Bundle in Git
    label: reads the bundle
    note: A new session starts from what the team already knows.
  - from: Bundle in Git
    to: Later agent
    label: finding (stable, verified)
    note: It can tell which claims a person has checked and which are still drafts.
```

## Using OKF with agents

A practical pattern for a hackathon project:

1. Keep a `knowledge/` bundle in your repository with an `index.md`.
2. Give your agent a **skill** that explains your concept types and the front matter to use.
3. Let the agent write **draft** concepts with `sources` and `generated`; review them in pull requests.
4. Point other agents (or an MCP server that exposes the bundle as resources) at the same folder so they start from what the team already knows.

Because it is just files, you can validate it in CI: check that each concept has a `type`, that `index.md` and `log.md` follow their rules, and report links that do not resolve.

```visual terminal
title: Check the bundle on every pull request
caption: Output from an example validator script; the checks follow the rules in this lesson.
steps:
  - command: python scripts/check_bundle.py knowledge/
    output: |
      ✓ 14 concepts, each with a non-empty type
      ✓ index.md has no front matter except okf_version
      ✓ log.md uses newest-first date headings and no front matter
      ! findings/handoff-notes.md links to glossary/handoff.md, which does not exist
      0 errors, 1 warning. Broken links are reported, not fatal.
    note: Because a bundle is plain files, a short script can check it in CI. Broken links are reported rather than failing the build.
```

"""Lesson modules: Markdown sections plus checkpoints declared in YAML front matter.

A module file looks like::

    ---
    id: mcp-basics
    title: The Model Context Protocol
    summary: One sentence.
    level: beginner            # beginner | intermediate | advanced
    minutes: 30
    topics: [mcp]
    objectives: [ ... ]
    checkpoints:
      - id: primitives
        section: 2             # shown at the end of section 2 (1-based)
        kind: choice           # choice | short
        question: ...
        choices: [ ... ]
        answer: 1              # index into choices
        explanation: ...
      - id: why
        section: 3
        kind: short
        question: ...
        reference: A model answer the grader compares against.
        key_points:            # each point is a list of words or phrases; any one counts
          - [stdout, standard output]
          - [protocol, json-rpc, corrupt]
        min_points: 1
        explanation: ...
    ---
    ## First section
    ...

Sections may embed interactive visuals as ```visual <name> fenced blocks (see `visuals.py`).
Built-in modules ship in `curriculum/`; organizers add their own from the console.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
import re
from typing import Any

import yaml

from .store import Store
from .visuals import VisualError, compile_body

LEVELS = ('beginner', 'intermediate', 'advanced')
BUILTIN_ROOT = Path(__file__).parent/'curriculum'
ID_PATTERN = re.compile(r'^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$')
MAX_MODULE_BYTES = 200_000
STOPWORDS = set('a an and are as at be but by can do does for from how i if in into is it its of on or so that the their them then there these this to was what when where which who why will with you your'.split())


class ModuleError(ValueError):
    pass


@dataclass
class Checkpoint:
    id: str
    section: int
    kind: str
    question: str
    explanation: str = ''
    choices: list[str] = field(default_factory=list)
    answer: int = -1
    reference: str = ''
    key_points: list[list[str]] = field(default_factory=list)
    min_points: int = 1

    def public(self) -> dict:
        view = {'id': self.id, 'section': self.section, 'kind': self.kind, 'question': self.question}
        if self.kind == 'choice':
            view['choices'] = list(self.choices)
        return view


@dataclass
class Section:
    index: int
    title: str
    body: str  # as written: offline tutoring and retrieval skip its fenced blocks
    view: str = ''  # for the browser: visual options as one line of JSON
    text: str = ''  # for the model tutor: each visual replaced by a one-line description
    visuals: int = 0


@dataclass
class Module:
    id: str
    title: str
    summary: str
    level: str
    minutes: int
    topics: list[str]
    objectives: list[str]
    sections: list[Section]
    checkpoints: list[Checkpoint]
    source: str  # 'builtin' or 'custom'
    text: str

    def checkpoint(self, checkpoint_id: str) -> Checkpoint:
        for item in self.checkpoints:
            if item.id == checkpoint_id:
                return item
        raise KeyError('Unknown checkpoint')

    def card(self) -> dict:
        return {'id': self.id, 'title': self.title, 'summary': self.summary, 'level': self.level,
                'minutes': self.minutes, 'topics': self.topics, 'source': self.source,
                'sections': len(self.sections), 'checkpoints': len(self.checkpoints), 'visuals': sum(s.visuals for s in self.sections)}

    def public(self) -> dict:
        return dict(self.card(), objectives=self.objectives,
                    sections=[{'index': s.index, 'title': s.title, 'body': s.view, 'visuals': s.visuals} for s in self.sections],
                    checkpoints=[c.public() for c in self.checkpoints])


def _strings(value: Any, name: str, limit: int = 40, size: int = 400) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > limit or any(not isinstance(v, str) or not v.strip() or len(v) > size for v in value):
        raise ModuleError(f'{name} must be a list of short text items')
    return [v.strip() for v in value]


def parse_module(text: str, source: str = 'custom') -> Module:
    if len(text.encode('utf-8')) > MAX_MODULE_BYTES:
        raise ModuleError('Module is too large (200 KB maximum)')
    match = re.match(r'^---\s*\n(.*?)\n---\s*\n(.*)$', text.replace('\r\n', '\n'), re.S)
    if not match:
        raise ModuleError('Start the module with YAML front matter between --- lines')
    try:
        meta = yaml.safe_load(match[1]) or {}
    except yaml.YAMLError as error:
        raise ModuleError(f'Front matter is not valid YAML: {str(error).splitlines()[0]}') from None
    if not isinstance(meta, dict):
        raise ModuleError('Front matter must be a mapping')
    unknown = set(meta) - {'id', 'title', 'summary', 'level', 'minutes', 'topics', 'objectives', 'checkpoints'}
    if unknown:
        raise ModuleError(f'Unknown front matter field: {sorted(unknown)[0]}')
    module_id = str(meta.get('id', ''))
    if not ID_PATTERN.match(module_id):
        raise ModuleError('id must be 3-64 lowercase letters, digits or hyphens')
    title = str(meta.get('title', '')).strip()
    if not title or len(title) > 120:
        raise ModuleError('title is required (120 characters maximum)')
    level = meta.get('level', 'beginner')
    if level not in LEVELS:
        raise ModuleError('level must be beginner, intermediate or advanced')
    minutes = meta.get('minutes', 20)
    if not isinstance(minutes, int) or not 1 <= minutes <= 600:
        raise ModuleError('minutes must be a whole number from 1 to 600')
    sections = []
    for index, (heading, body) in enumerate(_split_sections(match[2]), start=1):
        if not heading.strip() or not body.strip():
            raise ModuleError(f'Section {index} needs a heading and some content')
        try:
            view, text, count = compile_body(body.strip())
        except VisualError as error:
            raise ModuleError(f'Section {index}: {error}') from None
        sections.append(Section(index, heading.strip(), body.strip(), view, text, count))
    if not sections:
        raise ModuleError('Add at least one section starting with "## "')
    checkpoints = []
    raw_checkpoints = meta.get('checkpoints') or []
    if not isinstance(raw_checkpoints, list) or len(raw_checkpoints) > 20:
        raise ModuleError('checkpoints must be a list (20 maximum)')
    for raw in raw_checkpoints:
        checkpoints.append(_checkpoint(raw, len(sections)))
    if len({c.id for c in checkpoints}) != len(checkpoints):
        raise ModuleError('Checkpoint ids must be unique within a module')
    return Module(module_id, title, str(meta.get('summary', '')).strip()[:300], level, minutes,
                  _strings(meta.get('topics'), 'topics', 10, 40), _strings(meta.get('objectives'), 'objectives', 12, 300),
                  sections, checkpoints, source, text)


def _split_sections(body: str) -> list[tuple[str, str]]:
    """Split on level-2 headings, ignoring '## ' lines inside fenced code blocks."""
    sections: list[tuple[str, list[str]]] = []
    preamble: list[str] = []
    fence = None
    for line in body.split('\n'):
        marker = re.match(r'^\s*(```+|~~~+)', line)
        if marker:
            if fence is None:
                fence = marker[1][0]
            elif marker[1][0] == fence:
                fence = None
        if fence is None and not marker and line.startswith('## '):
            sections.append((line[3:], []))
        elif sections:
            sections[-1][1].append(line)
        else:
            preamble.append(line)
    if '\n'.join(preamble).strip():
        raise ModuleError('Put all lesson text under a "## " section heading')
    return [(heading, '\n'.join(lines)) for heading, lines in sections]


def _checkpoint(raw: Any, section_count: int) -> Checkpoint:
    if not isinstance(raw, dict):
        raise ModuleError('Each checkpoint must be a mapping')
    unknown = set(raw) - {'id', 'section', 'kind', 'question', 'explanation', 'choices', 'answer', 'reference', 'key_points', 'min_points'}
    if unknown:
        raise ModuleError(f'Unknown checkpoint field: {sorted(unknown)[0]}')
    checkpoint_id = str(raw.get('id', ''))
    if not re.match(r'^[a-z0-9][a-z0-9-]{0,40}$', checkpoint_id):
        raise ModuleError('Checkpoint id must be lowercase letters, digits or hyphens')
    section = raw.get('section', section_count)
    if not isinstance(section, int) or not 1 <= section <= section_count:
        raise ModuleError(f'Checkpoint {checkpoint_id}: section must be between 1 and {section_count}')
    question = str(raw.get('question', '')).strip()
    if not question or len(question) > 600:
        raise ModuleError(f'Checkpoint {checkpoint_id}: question is required')
    kind = raw.get('kind')
    item = Checkpoint(checkpoint_id, section, kind, question, str(raw.get('explanation', '')).strip()[:1200])
    if kind == 'choice':
        item.choices = _strings(raw.get('choices'), f'Checkpoint {checkpoint_id} choices', 8, 300)
        if len(item.choices) < 2:
            raise ModuleError(f'Checkpoint {checkpoint_id}: give at least two choices')
        if not isinstance(raw.get('answer'), int) or not 0 <= raw['answer'] < len(item.choices):
            raise ModuleError(f'Checkpoint {checkpoint_id}: answer must be the index of the correct choice')
        item.answer = raw['answer']
    elif kind == 'short':
        item.reference = str(raw.get('reference', '')).strip()
        if not item.reference:
            raise ModuleError(f'Checkpoint {checkpoint_id}: short answers need a reference answer')
        points = raw.get('key_points') or []
        if not isinstance(points, list) or not points or len(points) > 8:
            raise ModuleError(f'Checkpoint {checkpoint_id}: list 1-8 key_points, each a list of accepted words')
        item.key_points = [_strings(point if isinstance(point, list) else [point], 'key_points', 12, 60) for point in points]
        item.key_points = [[word.lower() for word in point] for point in item.key_points]
        item.min_points = raw.get('min_points', 1)
        if not isinstance(item.min_points, int) or not 1 <= item.min_points <= len(item.key_points):
            raise ModuleError(f'Checkpoint {checkpoint_id}: min_points must be between 1 and the number of key points')
    else:
        raise ModuleError(f'Checkpoint {checkpoint_id}: kind must be choice or short')
    return item


@lru_cache(maxsize=1)
def builtin_modules() -> dict[str, Module]:
    modules = {}
    for path in sorted(BUILTIN_ROOT.glob('*.md')):
        module = parse_module(path.read_text(encoding='utf-8'), 'builtin')
        modules[module.id] = module
    return modules


class Library:
    """Built-in modules plus organizer-written ones stored in the database."""

    def __init__(self, store: Store):
        self.store = store

    def get(self, module_id: str) -> Module:
        builtin = builtin_modules().get(module_id)
        if builtin:
            return builtin
        row = self.store.one('SELECT content FROM modules WHERE id=?', (module_id,))
        if not row:
            raise KeyError(f'Unknown module {module_id}')
        return _cached_custom(row['content'])

    def exists(self, module_id: str) -> bool:
        return module_id in builtin_modules() or self.store.scalar('SELECT 1 FROM modules WHERE id=?', (module_id,)) is not None

    def all(self) -> list[Module]:
        custom = [_cached_custom(row['content']) for row in self.store.all('SELECT content FROM modules ORDER BY id')]
        return list(builtin_modules().values()) + custom

    def save_custom(self, text: str, organizer_id: str, now: float, replace: str | None = None) -> Module:
        module = parse_module(text, 'custom')
        if module.id in builtin_modules():
            raise ModuleError('That id belongs to a built-in module; choose another id')
        with self.store.tx() as conn:
            exists = conn.execute('SELECT 1 FROM modules WHERE id=?', (module.id,)).fetchone()
            if exists and replace != module.id:
                raise ModuleError('A custom module with that id already exists')
            if replace and replace != module.id:
                raise ModuleError('Keep the same id when editing a module')
            conn.execute('INSERT INTO modules(id, content, created_by, created_at, updated_at) VALUES(?,?,?,?,?) '
                         'ON CONFLICT(id) DO UPDATE SET content=excluded.content, updated_at=excluded.updated_at',
                         (module.id, text, organizer_id, now, now))
        return module

    def delete_custom(self, module_id: str) -> None:
        self.store.execute('DELETE FROM modules WHERE id=?', (module_id,))


@lru_cache(maxsize=256)
def _cached_custom(text: str) -> Module:
    return parse_module(text, 'custom')


def plan_for(level: str, modules: list[Module]) -> list[dict]:
    """Every event module in order, marking ones below the learner's level as optional review."""
    rank = {name: index for index, name in enumerate(LEVELS)}
    learner = rank.get(level, 0)
    plan = []
    for module in modules:
        optional = rank[module.level] < learner
        plan.append({'id': module.id, 'title': module.title, 'level': module.level, 'minutes': module.minutes,
                     'visuals': sum(s.visuals for s in module.sections), 'recommended': not optional,
                     'why': 'Optional review at your level' if optional else
                            ('A stretch: ask the tutor for background as you go' if rank[module.level] > learner else 'Core for you')})
    return plan


def _normalize(text: str) -> str:
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9+#./ -]', ' ', text.lower())).strip()


def grade_offline(checkpoint: Checkpoint, answer: str) -> dict:
    """Deterministic grading: exact for choices, key-point matching for short answers."""
    if checkpoint.kind == 'choice':
        try:
            chosen = int(answer)
        except (TypeError, ValueError):
            return {'passed': False, 'feedback': 'Pick one of the options.'}
        passed = chosen == checkpoint.answer
        return {'passed': passed, 'feedback': checkpoint.explanation if passed else
                'Not quite. Re-read the section and try again, or ask the tutor for a hint.'}
    text = f' {_normalize(answer)} '
    hits = [point for point in checkpoint.key_points if any(f' {_normalize(word)}' in text for word in point)]
    passed = len(hits) >= checkpoint.min_points and len(answer.split()) >= 3
    if passed:
        return {'passed': True, 'feedback': 'Good. ' + (checkpoint.explanation or f'A model answer: {checkpoint.reference}')}
    missing = [point[0] for point in checkpoint.key_points if point not in hits]
    hint = f' Think about: {missing[0]}.' if missing else ''
    return {'passed': False, 'feedback': 'Not there yet.' + hint + ' Try again in your own words, or ask the tutor.'}


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith('ies'):
        return word[:-3] + 'y'
    if len(word) > 3 and word.endswith('s') and not word.endswith('ss'):
        return word[:-1]
    return word


def keywords(text: str) -> set[str]:
    return {_stem(word) for word in re.findall(r'[a-z0-9][a-z0-9+#-]{2,}', text.lower()) if word not in STOPWORDS}


def excerpts(query: str, modules: list[Module], limit: int = 3, size: int = 1200) -> list[dict]:
    """Sections that share the most words with the query (cheap retrieval for Q&A and the offline tutor)."""
    wanted = keywords(query)
    if not wanted:
        return []
    scored = []
    for module in modules:
        for section in module.sections:
            words = keywords(section.title + ' ' + section.body)
            score = len(wanted & words) + 2*len(wanted & keywords(section.title))
            if score:
                scored.append((score, module.id, section))
    scored.sort(key=lambda item: -item[0])
    return [{'module': module_id, 'section': section.index, 'title': section.title, 'text': section.body[:size], 'score': score}
            for score, module_id, section in scored[:limit]]

"""Interactive visuals inside lesson Markdown: a fenced block whose info string is ``visual <name>``.

The block holds YAML options (or nothing, for visuals that bring their own content)::

    ```visual sort
    title: Which design fits?
    buckets: [A single model call, A workflow, An agent]
    items:
      - text: Translate one paragraph
        bucket: A single model call
        why: One question, one answer.
    ```

When a lesson is parsed each block is validated, so authors see mistakes when they save. The browser gets the
options re-serialized as one line of JSON (`static/hk-visuals.js` draws them), and the tutor gets a short
description instead of the raw options.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable

import yaml

FENCE = re.compile(r'^\s*(```|~~~)\s*([\w+-]*)\s*(.*?)\s*$')
COMMON = {'title', 'caption'}
DESCRIPTION_LIMIT = 2500  # per visual, in what the tutor sees


class VisualError(ValueError):
    pass


def _text(value: Any, name: str, size: int = 400, required: bool = True) -> str:
    if value is None and not required:
        return ''
    if not isinstance(value, (str, int, float)) or isinstance(value, bool) or not str(value).strip():
        raise VisualError(f'{name} must be text')
    value = str(value).rstrip()
    if len(value) > size:
        raise VisualError(f'{name} is too long ({size} characters maximum)')
    return value


def _list(value: Any, name: str, low: int, high: int) -> list:
    if not isinstance(value, list) or not low <= len(value) <= high:
        raise VisualError(f'{name} must be a list of {low} to {high} entries')
    return value


def _mapping(value: Any, name: str, keys: set[str], required: set[str]) -> dict:
    if not isinstance(value, dict):
        raise VisualError(f'{name} must be a mapping')
    unknown = set(value) - keys
    if unknown:
        raise VisualError(f'{name}: unknown field {sorted(map(str, unknown))[0]}')
    missing = required - set(value)
    if missing:
        raise VisualError(f'{name}: {sorted(missing)[0]} is required')
    return value


# ---------------------------------------------------------------- data-driven visuals

def _sort(options: dict) -> tuple[dict, str]:
    buckets = [_text(b, 'buckets', 60) for b in _list(options.get('buckets'), 'buckets', 2, 5)]
    if len(set(buckets)) != len(buckets):
        raise VisualError('buckets must be different from each other')
    items = []
    for n, raw in enumerate(_list(options.get('items'), 'items', 2, 14), start=1):
        item = _mapping(raw, f'items[{n}]', {'text', 'bucket', 'why'}, {'text', 'bucket'})
        bucket = _text(item['bucket'], f'items[{n}].bucket', 60)
        if bucket not in buckets:
            raise VisualError(f'items[{n}].bucket must be one of the buckets')
        items.append({'text': _text(item['text'], f'items[{n}].text', 200), 'bucket': bucket,
                      'why': _text(item.get('why'), f'items[{n}].why', 300, False)})
    prompt = _text(options.get('prompt'), 'prompt', 300, False)
    return {'buckets': buckets, 'items': items, 'prompt': prompt}, f'Learners sort {len(items)} cards into: {", ".join(buckets)}.'


def _sequence(options: dict) -> tuple[dict, str]:
    actors = [_text(a, 'actors', 40) for a in _list(options.get('actors'), 'actors', 2, 5)]
    if len(set(actors)) != len(actors):
        raise VisualError('actors must be different from each other')
    steps = []
    for n, raw in enumerate(_list(options.get('steps'), 'steps', 1, 24), start=1):
        step = _mapping(raw, f'steps[{n}]', {'from', 'to', 'label', 'detail', 'note'}, {'from', 'to', 'label'})
        for end in ('from', 'to'):
            if _text(step[end], f'steps[{n}].{end}', 40) not in actors:
                raise VisualError(f'steps[{n}].{end} must be one of the actors')
        steps.append({'from': str(step['from']), 'to': str(step['to']), 'label': _text(step['label'], f'steps[{n}].label', 160),
                      'detail': _text(step.get('detail'), f'steps[{n}].detail', 3000, False),
                      'note': _text(step.get('note'), f'steps[{n}].note', 400, False)})
    summary = '; '.join(f'{s["from"]} → {s["to"]}: {s["label"]}' for s in steps)
    return {'actors': actors, 'steps': steps}, f'An animated message sequence. {summary}'


def _line_range(value: Any, name: str, count: int) -> list[int]:
    text = str(value).strip() if isinstance(value, (int, str)) and not isinstance(value, bool) else ''
    match = re.fullmatch(r'(\d+)(?:\s*-\s*(\d+))?', text)
    if not match:
        raise VisualError(f'{name} must be a line number like 4 or a range like 4-6')
    first, last = int(match[1]), int(match[2] or match[1])
    if not 1 <= first <= last <= count:
        raise VisualError(f'{name} must be within the {count} lines of code')
    return [first, last]


def _code_trace(options: dict) -> tuple[dict, str]:
    code = _text(options.get('code'), 'code', 6000)
    count = len(code.split('\n'))
    if count > 80:
        raise VisualError('code is too long (80 lines maximum)')
    steps = []
    for n, raw in enumerate(_list(options.get('steps'), 'steps', 1, 40), start=1):
        step = _mapping(raw, f'steps[{n}]', {'line', 'note', 'vars'}, {'line', 'note'})
        variables = step.get('vars') or {}
        if not isinstance(variables, dict) or len(variables) > 8:
            raise VisualError(f'steps[{n}].vars must be a mapping of up to 8 names')
        steps.append({'line': _line_range(step['line'], f'steps[{n}].line', count), 'note': _text(step['note'], f'steps[{n}].note', 400),
                      'vars': {_text(k, f'steps[{n}].vars', 40): _text(v, f'steps[{n}].vars.{k}', 300) for k, v in variables.items()}})
    return ({'code': code, 'steps': steps, 'lang': _text(options.get('lang'), 'lang', 20, False)},
            f'A step-by-step trace of this code:\n{code}\nSteps: ' + ' '.join(s['note'] for s in steps))


def _files(options: dict) -> tuple[dict, str]:
    files, paths = [], set()
    for n, raw in enumerate(_list(options.get('files'), 'files', 1, 24), start=1):
        item = _mapping(raw, f'files[{n}]', {'path', 'content', 'note'}, {'path'})
        path = _text(item['path'], f'files[{n}].path', 160)
        if not re.fullmatch(r'[\w.-]+(/[\w.-]+)*', path) or '..' in path.split('/'):
            raise VisualError(f'files[{n}].path must be a relative path like docs/notes.md')
        if path in paths:
            raise VisualError(f'files[{n}].path is listed twice')
        paths.add(path)
        files.append({'path': path, 'content': _text(item.get('content'), f'files[{n}].content', 4000, False),
                      'note': _text(item.get('note'), f'files[{n}].note', 500, False)})
    opened = _text(options.get('open'), 'open', 160, False)
    if opened and opened not in paths:
        raise VisualError('open must be one of the file paths')
    return {'files': files, 'open': opened}, 'An explorable folder: ' + ', '.join(f['path'] for f in files)


def _code_map(options: dict) -> tuple[dict, str]:
    panes = {}
    for side in ('left', 'right'):
        pane = _mapping(options.get(side), side, {'title', 'code'}, {'code'})
        panes[side] = {'title': _text(pane.get('title'), f'{side}.title', 60, False), 'code': _text(pane['code'], f'{side}.code', 4000)}
    links = []
    for n, raw in enumerate(_list(options.get('links'), 'links', 1, 8), start=1):
        link = _mapping(raw, f'links[{n}]', {'left', 'right', 'label'}, {'label'})
        entry = {'label': _text(link['label'], f'links[{n}].label', 200)}
        for side in ('left', 'right'):
            part = _text(link.get(side), f'links[{n}].{side}', 300, False)
            if part and part not in panes[side]['code']:
                raise VisualError(f'links[{n}].{side} must be text that appears in the {side} code')
            entry[side] = part
        if not entry['left'] and not entry['right']:
            raise VisualError(f'links[{n}] needs left or right text to highlight')
        links.append(entry)
    return dict(panes, links=links), 'Two code panes with linked highlights: ' + '; '.join(link['label'] for link in links)


def _terminal(options: dict) -> tuple[dict, str]:
    steps = []
    for n, raw in enumerate(_list(options.get('steps'), 'steps', 1, 12), start=1):
        step = _mapping(raw, f'steps[{n}]', {'command', 'output', 'note', 'prompt'}, {'command'})
        steps.append({'command': _text(step['command'], f'steps[{n}].command', 400), 'output': _text(step.get('output'), f'steps[{n}].output', 2000, False),
                      'note': _text(step.get('note'), f'steps[{n}].note', 400, False), 'prompt': _text(step.get('prompt'), f'steps[{n}].prompt', 12, False)})
    session = '; '.join(f'`{s["command"]}`' + (f' prints: {s["output"][:300]}' if s['output'] else '') for s in steps)
    return {'steps': steps, 'prompt': _text(options.get('prompt'), 'prompt', 12, False)}, f'A terminal session, typed out command by command: {session}'


def _agent_loop(options: dict) -> tuple[dict, str]:
    goal = _text(options.get('goal'), 'goal', 300, False)
    raw_steps = options.get('steps')
    if raw_steps is None:
        return {'goal': goal, 'steps': []}, 'The agent loop, animated: model, tool call, result, back to the model, until a final answer.'
    steps = []
    for n, raw in enumerate(_list(raw_steps, 'steps', 1, 12), start=1):
        step = _mapping(raw, f'steps[{n}]', {'tool', 'input', 'result', 'think', 'answer'}, set())
        if 'answer' in step:
            if n != len(raw_steps) or set(step) - {'answer', 'think'}:
                raise VisualError('Only the last step may be an answer, and it holds just answer (and think)')
            steps.append({'answer': _text(step['answer'], f'steps[{n}].answer', 400), 'think': _text(step.get('think'), f'steps[{n}].think', 200, False)})
        else:
            if 'tool' not in step or 'result' not in step:
                raise VisualError(f'steps[{n}] needs tool and result (or, for the last step, answer)')
            steps.append({'tool': _text(step['tool'], f'steps[{n}].tool', 40), 'input': _text(step.get('input'), f'steps[{n}].input', 160, False),
                          'result': _text(step['result'], f'steps[{n}].result', 300), 'think': _text(step.get('think'), f'steps[{n}].think', 200, False)})
    if 'answer' not in steps[-1]:
        raise VisualError('The last step must be the final answer')
    summary = ' → '.join(f'{s["tool"]}: {s["result"]}' if 'tool' in s else f'answer: {s["answer"]}' for s in steps)
    return {'goal': goal, 'steps': steps}, f'The agent loop for the goal "{goal}": {summary}'


def _fixed(description: str) -> Callable[[dict], tuple[dict, str]]:
    def check(options: dict) -> tuple[dict, str]:
        return {}, description
    return check


# name → (default title, extra option fields, validator returning (options for the browser, text for the tutor))
VISUALS: dict[str, tuple[str, set[str], Callable[[dict], tuple[dict, str]]]] = {
    'sort': ('Sort the cards', {'buckets', 'items', 'prompt'}, _sort),
    'sequence': ('Step through the messages', {'actors', 'steps'}, _sequence),
    'code-trace': ('Trace the code', {'code', 'steps', 'lang'}, _code_trace),
    'files': ('Explore the folder', {'files', 'open'}, _files),
    'code-map': ('What maps to what', {'left', 'right', 'links'}, _code_map),
    'terminal': ('Try it in a terminal', {'steps', 'prompt'}, _terminal),
    'agent-loop': ('The agent loop', {'goal', 'steps'}, _agent_loop),
    'next-token': ('Predict the next token', set(), _fixed(
        'Learners watch a model predict one token at a time, with probability bars and a temperature slider.')),
    'context-window': ('Fill the context window', set(), _fixed(
        'A context window filling up step by step during an agent run, with toggles for short tool results, '
        'summarizing old steps and caching the stable prefix.')),
    'skill-loading': ('How skills load', set(), _fixed(
        'Progressive disclosure: only skill names and descriptions sit in context until a task matches; then SKILL.md and its files load.')),
    'n-by-m': ('N × M integrations', set(), _fixed(
        'Apps and services connected one-to-one (N × M integrations) versus through MCP (N + M).')),
    'mcp-transports': ('stdio or HTTP', set(), _fixed(
        'Animated diagrams of the two MCP transports: stdio (the host runs the server as a subprocess; stdin, stdout, stderr) '
        'and Streamable HTTP (many clients share one server; OAuth sign-in).')),
    'subagent-context': ('One context or several', set(), _fixed(
        'One agent reading three topics into a single context window, next to a lead agent whose three workers read in parallel '
        'and return short summaries.')),
    'agent-patterns': ('Multi-agent patterns', set(), _fixed(
        'Animated diagrams of orchestrator-workers, pipeline, fan-out and generator-reviewer patterns.')),
    'eval-runner': ('Run an eval suite', set(), _fixed(
        'A suite of 12 support tasks run repeatedly against two prompt versions, showing pass rate, variance and cost.')),
    'injection-defense': ('Layer the defenses', set(), _fixed(
        'A web page with hidden instructions attacks an agent 20 times; learners switch on defenses and see which layer stops the attack.')),
}


def compile_visual(name: str, source: str) -> tuple[dict, str]:
    """Validate one block; returns (options for the browser, description for the tutor)."""
    if name not in VISUALS:
        raise VisualError(f'Unknown visual "{name}". Available: {", ".join(sorted(VISUALS))}')
    title, fields, check = VISUALS[name]
    try:
        options = yaml.safe_load(source) if source.strip() else {}
    except yaml.YAMLError as error:
        raise VisualError(f'Visual {name}: options are not valid YAML: {str(error).splitlines()[0]}') from None
    options = options or {}
    if not isinstance(options, dict):
        raise VisualError(f'Visual {name}: options must be a mapping')
    unknown = set(map(str, options)) - fields - COMMON
    if unknown:
        raise VisualError(f'Visual {name}: unknown option {sorted(unknown)[0]}')
    try:
        view, description = check(options)
    except VisualError as error:
        raise VisualError(f'Visual {name}: {error}') from None
    view['title'] = _text(options.get('title'), 'title', 80, False) or title
    view['caption'] = _text(options.get('caption'), 'caption', 400, False)
    if len(description) > DESCRIPTION_LIMIT:
        description = description[:DESCRIPTION_LIMIT-1].rstrip() + '…'
    return view, f'[Interactive visual, "{view["title"]}": {description}]'


def compile_body(body: str) -> tuple[str, str, int]:
    """Returns (body for the browser with JSON options, text for the tutor, number of visuals).

    Fences follow the browser renderer: a block opens with ``` or ~~~ and closes at the next line starting with the same marker.
    """
    view: list[str] = []
    text: list[str] = []
    count = 0
    lines = body.split('\n')
    i = 0
    while i < len(lines):
        match = FENCE.match(lines[i])
        if not match:
            view.append(lines[i]); text.append(lines[i]); i += 1
            continue
        end = i + 1
        while end < len(lines) and not lines[end].strip().startswith(match[1]):
            end += 1
        block = lines[i:end+1]
        if match[2] == 'visual':
            options, description = compile_visual(match[3], '\n'.join(lines[i+1:end]))
            view += [f'{match[1]}visual {match[3]}', json.dumps(options, ensure_ascii=False, separators=(',', ':')), match[1]]
            text.append(description)
            count += 1
        else:
            view += block; text += block
        i = end + 1
    return '\n'.join(view), '\n'.join(text), count

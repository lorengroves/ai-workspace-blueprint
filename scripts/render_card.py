#!/usr/bin/env python3
"""Render compact, deterministic communication snapshots using only the stdlib.

Common JSON fields: layout, observed_at (ISO 8601 with timezone), rev, next.
Optional: eta_source (required for any ETA text). Layout fields:
  progress: tasks [{name, status, phases?: [{name, status}]}], bottleneck,
            changed; optional scope_change, recovery.
  decision: title, options [{label, detail, recommended?: bool, paid?: bool}],
            paused, still_running, waiting_since; optional usage, reset_at,
            shared_ground, disputed_claim, decisive_test.
  observation: stages [{name, status, observed_at}], input_freshness,
               output_lag, backlog, errors; optional stale_after_s (default 60),
               last_good, missed_runs, next_run.
  evidence: title, rows [{label, detail, status}], landing, coverage, untested;
            optional limitation (becomes hero), build, device, before, after.

Statuses: blocked, error, lagging, active, current, proven, pending, unknown.
At most three task/evidence rows are shown; complete counts remain visible.
HTML fields are limited to 160 characters, with 1,000 visible characters total.
Oversized HTML raises ValueError; callers can retry with format='markdown'.
Ledger hashes cover exactly the UTF-8 output, without an added newline. Ledger
records are rendering receipts, not authorization or artifact registration.
"""
import argparse
import hashlib
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path

MAX_CHARS = 4000
STATUS = {
    'blocked': ('!', 'Blocked', 'warning'),
    'error': ('×', 'Error', 'error'),
    'lagging': ('!', 'Lagging', 'warning'),
    'active': ('▶', 'Active', 'primary'),
    'current': ('✓', 'Current', 'success'),
    'proven': ('✓', 'Proven', 'success'),
    'pending': ('○', 'Pending', 'muted-foreground'),
    'unknown': ('?', 'Unknown', 'muted-foreground'),
}
CSS = (
    '<style>.ac{background: transparent; margin: 0; padding: 0;'
    'color:var(--foreground);font:14px/1.35 system-ui;overflow-wrap:anywhere}'
    '.ac *{box-sizing:border-box}.ac h2{font-size:24px;line-height:1.2;margin:4px 0 8px}'
    '.ac p{margin:5px 0}.ac small,.ac footer{font-size:12px;color:var(--muted-foreground)}'
    '.ac footer{border-top:1px solid var(--border);padding-top:6px;margin-top:8px}'
    '.ac ul{list-style:none;padding:0;margin:6px 0}.ac li{padding:4px 0;'
    'border-top:1px solid var(--card-border)}.ac .rail{display:flex;gap:3px;flex-wrap:wrap}'
    '.ac .seg{flex:1;min-width:8px;border-bottom:3px solid;padding:2px}'
    '.ac .pick{background:var(--card);border-left:3px solid var(--primary);padding-left:8px}'
    '.ac .chip{border:1px solid var(--border);border-radius:4px;padding:2px 5px}'
    '</style>'
)
AGE_SCRIPT = (
    '<script>(()=>{const c=document.currentScript.parentElement,'
    's=c.querySelector("[data-ts]"),t=Date.parse(s.dataset.ts),'
    'limit=Number(s.dataset.stale);if(!Number.isFinite(t))return;'
    'function tick(){const n=Math.max(0,Math.floor((Date.now()-t)/1000)),'
    'old=n>limit;s.textContent=(old?"! Stale · ":"◷ ")+"Observed "+n+"s ago";'
    's.style.color=old?"var(--warning)":"var(--muted-foreground)"}'
    'tick();const timer=setInterval(()=>{if(!c.isConnected){clearInterval(timer);return}'
    'tick()},1000)})();</script>'
)
COMMON = {'layout', 'observed_at', 'rev', 'next', 'eta_source'}
FIELDS = {
    'progress': {'tasks', 'bottleneck', 'changed', 'scope_change', 'recovery'},
    'decision': {'title', 'options', 'paused', 'still_running', 'waiting_since',
                 'usage', 'reset_at', 'shared_ground', 'disputed_claim', 'decisive_test'},
    'observation': {'stages', 'input_freshness', 'output_lag', 'backlog', 'errors',
                    'stale_after_s', 'last_good', 'missed_runs', 'next_run'},
    'evidence': {'title', 'rows', 'landing', 'coverage', 'untested', 'limitation',
                 'build', 'device', 'before', 'after'},
}


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Expected a nonempty text field')
    if any(ord(c) < 32 for c in value):
        raise ValueError('Text fields must be single-line, without control characters')
    value.encode('utf-8')  # Reject unpaired JSON surrogates before any publication.
    return value


def _timestamp(value):
    value = _text(value)
    if not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,3})?(?:Z|[+-]\d\d:\d\d)', value):
        raise ValueError('Timestamp must be ISO 8601 with timezone')
    if value[-1] != 'Z' and (int(value[-5:-3]) > 23 or int(value[-2:]) > 59):
        raise ValueError('Invalid timezone offset')
    try:
        datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError as exc:
        raise ValueError('Invalid timestamp') from exc
    return value


def _object(value, allowed, required):
    if not isinstance(value, dict) or set(value) - allowed or required - set(value):
        raise ValueError('Missing or unknown payload fields')


def _list(value, maximum=None, minimum=1):
    if not isinstance(value, list) or len(value) < minimum or (maximum and len(value) > maximum):
        raise ValueError('Invalid row count')
    return value


def _status(value):
    if not isinstance(value, str) or value not in STATUS:
        raise ValueError('Unknown status')


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def validate(payload):
    """Fail closed on malformed facts, unknown fields and forbidden copy."""
    if not isinstance(payload, dict) or not isinstance(payload.get('layout'), str):
        raise ValueError('Payload must be an object with a layout')
    layout = payload['layout']
    if layout not in FIELDS:
        raise ValueError('Unknown layout')
    _object(payload, COMMON | FIELDS[layout], {'layout', 'observed_at', 'rev', 'next'})
    for key, value in payload.items():
        if key not in {'tasks', 'options', 'stages', 'rows', 'stale_after_s'}:
            _text(value)
    _timestamp(payload['observed_at'])
    for value in _strings(payload):
        if chr(0x2014) in value or re.search(r'#[0-9a-fA-F]{3,8}', value):
            raise ValueError('Forbidden punctuation or hex color')
        if re.search(r'\b(?:LIVE|Approve)\b', value, re.I):
            raise ValueError('Forbidden snapshot or action label')
        if re.search(r'\bETA\b', value, re.I) and not payload.get('eta_source'):
            raise ValueError('ETA requires eta_source')
    required = {
        'progress': {'tasks', 'bottleneck', 'changed'},
        'decision': {'title', 'options', 'paused', 'still_running', 'waiting_since'},
        'observation': {'stages', 'input_freshness', 'output_lag', 'backlog', 'errors'},
        'evidence': {'title', 'rows', 'landing', 'coverage', 'untested'},
    }[layout]
    if required - payload.keys():
        raise ValueError('Missing layout fields')
    if layout == 'progress':
        for task in _list(payload['tasks']):
            _object(task, {'name', 'status', 'phases'}, {'name', 'status'})
            _text(task['name'])
            _status(task['status'])
            for phase in _list(task.get('phases', []), maximum=4, minimum=0):
                _object(phase, {'name', 'status'}, {'name', 'status'})
                _text(phase['name'])
                _status(phase['status'])
    elif layout == 'decision':
        options = _list(payload['options'], maximum=3, minimum=2)
        for option in options:
            _object(option, {'label', 'detail', 'recommended', 'paid'}, {'label', 'detail'})
            _text(option['label'])
            _text(option['detail'])
            for key in ('recommended', 'paid'):
                if key in option and type(option[key]) is not bool:
                    raise ValueError('Option flags must be boolean')
            if option.get('recommended') and option.get('paid'):
                raise ValueError('Paid fallback cannot be preselected')
        if sum(bool(o.get('recommended')) for o in options) > 1:
            raise ValueError('Only one option can be recommended')
        _timestamp(payload['waiting_since'])
        if 'reset_at' in payload:
            _timestamp(payload['reset_at'])
    elif layout == 'observation':
        for stage in _list(payload['stages'], maximum=3):
            _object(stage, {'name', 'status', 'observed_at'}, {'name', 'status', 'observed_at'})
            _text(stage['name'])
            _status(stage['status'])
            _timestamp(stage['observed_at'])
        threshold = payload.get('stale_after_s', 60)
        if type(threshold) is not int or not 0 <= threshold <= 86400:
            raise ValueError('stale_after_s must be an integer from 0 to 86400')
    else:
        for row in _list(payload['rows'], minimum=0):
            _object(row, {'label', 'detail', 'status'}, {'label', 'detail', 'status'})
            _text(row['label'])
            _text(row['detail'])
            _status(row['status'])


def _badge(status):
    glyph, label, token = STATUS[status]
    return f'<span style="color:var(--{token})">{glyph} {label}</span>'


class _Writer:
    def __init__(self, markdown):
        self.markdown = markdown
        self.parts = []

    def heading(self, text):
        self.parts.append('### ' + self.escape(text) if self.markdown else '<h2>' + html.escape(text) + '</h2>')

    def escape(self, text):
        text = html.escape(text)
        if self.markdown:
            text = re.sub(r'([\\`*_\[\]()#!|])', r'\\\1', text)
        return text

    def line(self, label, text):
        content = self.escape(text)
        self.parts.append(f'**{label}:** {content}' if self.markdown else f'<p><b>{label}:</b> {content}</p>')

    def rail(self, items):
        if self.markdown:
            self.parts.append(' → '.join(self.escape(name) + ': ' + ' '.join(STATUS[status][:2]) for name, status in items))
        else:
            self.parts.append('<div class="rail">' + ''.join(
                f'<span class="seg" style="color:var(--{STATUS[status][2]})">'
                f'{html.escape(name)} {STATUS[status][0]} {STATUS[status][1]}</span>'
                for name, status in items) + '</div>')

    def rows(self, rows):
        if not self.markdown:
            self.parts.append('<ul>')
        for label, detail, status, phases, recommended in rows[:3]:
            badge = '★ Recommended' if recommended else (' '.join(STATUS[status][:2]) if status else '○ Option')
            content = self.escape(label) + ' · ' + badge + (': ' + self.escape(detail) if detail else '')
            if self.markdown:
                self.parts.append('- ' + content)
            else:
                badge_html = _badge(status) if status else badge
                self.parts.append(('<li class="pick">' if recommended else '<li>') +
                                  '<b>' + html.escape(label) + '</b> · ' + badge_html +
                                  (': ' + html.escape(detail) if detail else ''))
            if phases:
                self.rail(phases)
            if not self.markdown:
                self.parts.append('</li>')
        if not self.markdown:
            self.parts.append('</ul>')
        if len(rows) > 3:
            self.line('Details', f'+{len(rows) - 3} more in tracker')


def render_card(payload, format='html'):
    """Return deterministic output; never read a clock or mutate the payload."""
    validate(payload)
    if format not in {'html', 'markdown'}:
        raise ValueError('Unknown format')
    p, w = payload, _Writer(format == 'markdown')
    layout = p['layout']
    if layout == 'progress':
        tasks = p['tasks']
        w.heading(f'{sum(t["status"] == "proven" for t in tasks)} of {len(tasks)} proven')
        w.line('Bottleneck', p['bottleneck'])
        # Countable master segments preserve input order; task rows prioritize urgency.
        w.rail([(str(i + 1), t['status']) for i, t in enumerate(tasks)])
        w.line('Changed since', p['changed'])
        order = {'blocked': 0, 'error': 0, 'lagging': 0, 'active': 1, 'current': 1, 'proven': 2}
        rows = sorted(tasks, key=lambda t: order.get(t['status'], 3))
        w.rows([(t['name'], '', t['status'],
                 [(x['name'], x['status']) for x in t.get('phases', [])], False) for t in rows])
        extras = ('scope_change', 'recovery')
    elif layout == 'decision':
        w.heading(p['title'])
        options = sorted(p['options'], key=lambda o: not o.get('recommended', False))
        w.rows([(o['label'], o['detail'], None, [], o.get('recommended', False)) for o in options])
        w.line('Paused', p['paused'])
        w.line('Still running', p['still_running'])
        w.line('Waiting since', p['waiting_since'])
        extras = ('usage', 'reset_at', 'shared_ground', 'disputed_claim', 'decisive_test')
    elif layout == 'observation':
        stages = p['stages']
        delayed = [s['name'] for s in stages if s['status'] in {'lagging', 'error', 'blocked'}]
        title = 'Attention: ' + ', '.join(delayed) if delayed else (
            'All stages current as of ' + p['observed_at'][11:19] if all(s['status'] == 'current' for s in stages) else 'Stage freshness unconfirmed')
        w.heading(title)
        if w.markdown:
            w.line('Snapshot', p['observed_at'])
        else:
            w.parts.append(f'<p><span class="chip" data-ts="{html.escape(p["observed_at"])}" '
                           f'data-stale="{p.get("stale_after_s", 60)}">◷ Snapshot · '
                           f'{html.escape(p["observed_at"])}</span></p>')
        w.rail([(s['name'], s['status']) for s in stages])
        for stage in stages:
            w.line('Stage observed', stage['name'] + ' · ' + stage['observed_at'])
        w.line('Flow', f'Input: {p["input_freshness"]} · Output lag: {p["output_lag"]} · '
                      f'Backlog: {p["backlog"]} · Errors: {p["errors"]}')
        extras = ('last_good', 'missed_runs', 'next_run')
    else:
        w.heading(p.get('limitation', p['title']))
        if 'limitation' in p:
            w.line('Usable outcome', p['title'])
        w.rows([(r['label'], r['detail'], r['status'], [], False) for r in p['rows']])
        for key in ('landing', 'coverage', 'untested'):
            w.line(key.capitalize(), p[key])
        extras = ('build', 'device', 'before', 'after')
    for key in extras:
        if key in p:
            w.line(key.replace('_', ' ').capitalize(), p[key])
    if 'eta_source' in p:
        w.line('Estimate source', p['eta_source'])
    w.line('Next', p['next'])
    footer = 'Observed at ' + p['observed_at'] + ' · Revision ' + p['rev']
    if w.markdown:
        w.parts.append(w.escape(footer))
        return '\n\n'.join(w.parts) + '\n'
    result = ('<agent-embed><section class="ac">' + CSS + ''.join(w.parts) +
              '<footer>' + html.escape(footer) + '</footer>' +
              (AGE_SCRIPT if layout == 'observation' else '') + '</section></agent-embed>')
    if len(result) > MAX_CHARS:
        raise ValueError(f'HTML card is {len(result)} characters; limit is {MAX_CHARS}. Use markdown.')
    # Content budgets discourage tall walls of text without clipping or shrinking.
    # Browser zoom and host fonts still control physical height.
    if any(len(value) > 160 for value in _strings(p)):
        raise ValueError('HTML text fields exceed 160 characters. Use markdown.')
    visible = re.sub(r'<(?:style|script)>.*?</(?:style|script)>', '', result)
    visible = html.unescape(re.sub(r'<[^>]*>', '', visible))
    if len(visible) > 1000:
        raise ValueError('HTML visible text exceeds 1000 characters. Use markdown.')
    return result


def append_ledger(path, rendered, payload):
    """Append a receipt whose ts is the source observation, for reproducibility."""
    record = {'sha256': hashlib.sha256(rendered.encode('utf-8')).hexdigest(),
              'layout': payload['layout'], 'rev': payload['rev'],
              'chars': len(rendered), 'ts': payload['observed_at']}
    with Path(path).open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + '\n')
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, help='JSON path, or - for stdin')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--format', choices=('html', 'markdown'), default='html')
    parser.add_argument('--ledger', type=Path)
    args = parser.parse_args(argv)
    try:
        raw = sys.stdin.read() if args.input == '-' else Path(args.input).read_text(encoding='utf-8')
        payload = json.loads(raw)
        rendered = render_card(payload, args.format)
        if args.output:
            args.output.write_text(rendered, encoding='utf-8')
        else:
            sys.stdout.write(rendered)
        if args.ledger:
            append_ledger(args.ledger, rendered, payload)
    except (ValueError, OSError, UnicodeError) as exc:
        print(f'render_card: {exc}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())

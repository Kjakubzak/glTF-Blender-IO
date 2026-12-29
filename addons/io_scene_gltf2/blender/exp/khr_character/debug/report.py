# Copyright 2018-2021 The glTF-Blender-IO authors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


# BL-2: export report. After a successful export with export_khr_report, the written file is read back and
# summarised (summary.py: layers file and spec-calc), then Blender's
# derived entries, this exporter's policy rules (policy.py) and the export's events are added. Written as
# <name>.khr_report.json (khr-character-semantics/1) and <name>.khr_report.html (self-contained, offline).

import datetime
import hashlib
import html
import json
import os

import bpy

from . import khr_debug_style as style
from . import policy
from . import summary as x1_summary

last_error = None  # 'Type: message' of the last report that could not be written, else None


def report_paths(filepath):
    base = os.path.splitext(filepath)[0]
    return base + '.khr_report.json', base + '.khr_report.html'


def summarise(path, tool='blender'):
    """X-1 file and spec-calc sections of a written glTF/GLB, with file.state 'written'."""
    gltf, raw = x1_summary.load(path)
    out = x1_summary.summary(gltf, os.path.basename(path), hashlib.sha256(raw).hexdigest(), tool)
    out['toolVersion'] = (gltf.get('asset') or {}).get('generator')
    out['file']['state'] = 'written'
    out['file']['writtenAt'] = datetime.datetime.now().strftime('%H:%M')
    return out


def derived_entries(ctx, scene):
    data = scene.khr_character
    sources = {}
    for e in data.expressions:
        sources[e.source] = sources.get(e.source, 0) + 1
    out = [
        {'layer': 'derived', 'tool': 'blender', 'key': 'expression-sources', 'value': sources,
         'text': 'Expressions authored from shape keys or actions'},
        {'layer': 'derived', 'tool': 'blender', 'key': 'kept-bones', 'value': getattr(ctx, 'kept_bones', 0),
         'text': 'Mapped non-deform bones kept by the deform-bones filter'},
        {'layer': 'derived', 'tool': 'blender', 'key': 'export-format', 'value': ctx.settings.get('gltf_format'),
         'text': 'Export format'},
        {'layer': 'derived', 'tool': 'blender', 'key': 'strict', 'value': bool(ctx.strict),
         'text': 'Strict validation (abort on a failed rule)'},
    ]
    return out


def build(ctx, path, scene=None):
    scene = scene or bpy.context.scene
    out = summarise(path)
    out['derived'] = derived_entries(ctx, scene)
    out['policy'] = policy.entries(scene)
    out['events'] = list(ctx.events)
    return out


def build_failed(ctx, path, stage, scene=None):
    """Report for an export that strict validation aborted: nothing was written, so file.state is 'predicted',
    only the extension listing gathered so far is known, and each failed rule becomes an issue."""
    scene = scene or bpy.context.scene
    gltf = ctx.gltf
    listing = {'extensionsUsed': list(getattr(gltf, 'extensions_used', None) or ctx.declared),
               'extensionsRequired': list(getattr(gltf, 'extensions_required', None) or [])}
    out = x1_summary.summary(listing, os.path.basename(path), None, 'blender')
    out['file']['state'] = 'predicted'
    out['file']['existingFile'] = os.path.isfile(path)  # a file from an earlier export, not this one
    out['notes'].insert(0, {'text': 'strict validation failed during {}: no file was written; only the extension '
                                    'listing is known, so the other sections are empty'.format(stage)})
    for x in ctx.events:
        if x.get('severity') == 'error':
            issue = {'code': 'EXPORT_RULE_' + x['key'].upper().replace('-', '_'), 'severity': 'error',
                     'message': x['text']}
            if x.get('specRef'):
                issue['specRef'] = x['specRef']
            out['issues'].append(issue)
    out['derived'] = derived_entries(ctx, scene)
    out['policy'] = policy.entries(scene)
    out['events'] = list(ctx.events)
    return out


def clear(path):
    """Remove the sidecars of an earlier export, so a report that fails leaves none behind."""
    for p in report_paths(path):
        if os.path.isfile(p):
            os.remove(p)


def write(report, path):
    """Write both sidecars, or neither: each is rendered first, written to a temporary name, then renamed."""
    json_path, html_path = report_paths(path)
    contents = ((json_path, json.dumps(report, indent=1, ensure_ascii=False) + '\n'), (html_path, render_html(report)))
    temporary, replaced = [], []
    try:
        for target, text in contents:
            with open(target + '.tmp', 'w', encoding='utf-8') as f:
                temporary.append(target + '.tmp')
                f.write(text)
        for target, _text in contents:
            os.replace(target + '.tmp', target)
            replaced.append(target)
    except BaseException:
        for p in replaced:
            if os.path.isfile(p):
                os.remove(p)
        raise
    finally:
        for p in temporary:
            if os.path.isfile(p):
                os.remove(p)
    return json_path, html_path


# HTML page (X-2 layout for Blender): File / Exporter transforms / Policy and checks tabs.

def _e(value):
    return html.escape('' if value is None else str(value), quote=True)


def _chip(cls, text=None, title=None):
    word = text if text is not None else style.badge(cls)
    return '<span class="chip {}"{}>{}</span>'.format(cls, ' title="{}"'.format(_e(title)) if title else '',
                                                      _e(word))


def _ref(spec_ref):
    return '<span class="ref" title="{}">{}</span>'.format(_e(spec_ref), _e(style.short_ref(spec_ref))) \
        if spec_ref else ''


def _absent(text='—'):
    return '<span class="absent">{}</span>'.format(_e(text))


def _table(headers, rows, empty):
    if not rows:
        return '<p class="empty">{}</p>'.format(_e(empty))
    head = ''.join('<th>{}</th>'.format(_e(h)) for h in headers)
    body = ''.join('<tr>{}</tr>'.format(''.join('<td>{}</td>'.format(c) for c in row)) for row in rows)
    return '<div class="scroll"><table><thead><tr>{}</tr></thead><tbody>{}</tbody></table></div>'.format(head, body)


def _section(title, what, body, count=None):
    n = '' if count is None else ' <span class="count">{}</span>'.format(count)
    return '<section><h2>{}{}</h2><p class="what">{}</p>{}</section>'.format(_e(title), n, _e(what), body)


def _file_tab(r):
    d = r['designation']
    parts = []
    chips = [_chip('file', 'listed in extensionsUsed' if d['listed'] else 'not listed')]
    chips.append(_chip('file', 'listing-only designation') if d['listed'] and not d['legacyObject'] else '')
    chips.append(_chip('file', 'in extensionsRequired') if d['required'] else _absent('not required'))
    if d['legacyObject']:
        chips.append(_chip('violation', '✖ SPEC legacy KHR_character object', 'KHR_character:39'))
    parts.append(_section('Designation', 'Whether the file designates a character (CH:37). It is a listing, '
                          'never an object.', '<div class="chips">{}</div>'.format(' '.join(c for c in chips if c))))
    ext = r['extensions']
    rows = [[_e(n), _chip('file', 'required') if n in ext['required'] else _absent('used only')] for n in ext['used']]
    parts.append(_section('Extensions', 'Verbatim extensionsUsed and extensionsRequired.',
                          _table(['Extension', 'Listing'], rows, 'No extensions listed.'), len(ext['used'])))
    a = r['animations']
    total = max(a['total'], 1)
    bar = ''.join('<span class="seg {}" style="width:{:.3f}%" title="{} {}"></span>'.format(
        cls, 100.0 * len(a[key]) / total, len(a[key]), label) for key, cls, label in (
        ('expression', 'expr', 'expression'), ('referencePose', 'pose', 'reference pose'), ('other', 'other', 'other')))
    legend = ('<div class="barlegend"><span class="sw expr"></span>expression {} · <span class="sw pose"></span>'
              'reference pose {} · <span class="sw other"></span>other {}</div>').format(
        len(a['expression']), len(a['referencePose']), len(a['other']))
    others = ''.join('<li>#{} {}</li>'.format(i, _e(n)) for i, n in zip(a['other'], a['otherNames']))
    body = '<div class="bar">{}</div>{}'.format(bar, legend)
    if others:
        body += '<details><summary>Other animations ({})</summary><ul>{}</ul></details>'.format(len(a['other']),
                                                                                                others)
    parts.append(_section('Animations', 'How the animation array splits between expression entries, reference '
                          'poses and ordinary clips. Ordinary playback is outside KHR_character.', body, a['total']))
    rows = []
    for x in r['expressions']['items']:
        sup = ', '.join('{}→#{}{}{}'.format(s['type'], s['target'],
                                            ' ×{:g}'.format(s['amount']) if 'amount' in s else '',
                                            ' >{:g}'.format(s['threshold']) if 'threshold' in s else '')
                        for s in x['suppressions'])
        t = x['specCalc']['T']
        rows.append(['#{}'.format(x['index']), _e(x['name']), '#{}'.format(x['animation']),
                     ' '.join(_chip('file', k) for k in x['kinds']) or _absent(),
                     _e(', '.join('{} {}'.format(k, len(v)) for k, v in x.get('channels', {}).items())),
                     _e(sup) if sup else _absent(),
                     '<span class="calc" title="{}">{}</span>'.format(_e(x['specCalc'].get('inputs')),
                                                                      '{:g} s'.format(t) if t is not None else '—')])
    parts.append(_section('Expressions', 'Expression entries as written (identity is the index, EX:106). T is a '
                          'spec formula of the file.', _table(['#', 'Name', 'Animation', 'Kinds', 'Channels',
                                                               'Suppressions', 'T (SPEC-CALC)'], rows,
                                                              'No expressions in this file.'),
                          r['expressions']['count']))
    rows = [[_e(m['set']), _e(i['name']), _e(', '.join('#{} ×{:g}'.format(s['expression'], s['weight'] or 0)
                                                       for s in i['sources']))]
            for m in r['expressionMappings']['items'] for i in m['inputs']]
    parts.append(_section('Expression mapping', 'Inputs of each mapping set and the expressions they drive.',
                          _table(['Set', 'Input', 'Sources'], rows, 'No expression mapping in this file.'),
                          len(rows)))
    rows = [[_e(s['set']), _e(x['role']), '#{}'.format(x['node']), _e(x['nodeName'])]
            for s in r['skeletonMappings']['items'] for x in s['roles']]
    parts.append(_section('Skeleton mapping', 'Role → node associations. Mapping-set selection is host-defined '
                          '(SK:45).', _table(['Set', 'Role', 'Node', 'Node name'], rows,
                                             'No skeleton mapping in this file.'), len(rows)))
    rows = [['#{}'.format(p['animation']), _e(p['name']), _e(p['poseType']), str(p['targetNodes'])]
            for p in r['referencePoses']['items']]
    parts.append(_section('Reference poses', 'Animations tagged as reference poses. Tagging changes no playback.',
                          _table(['Animation', 'Name', 'poseType', 'Nodes'], rows,
                                 'No reference poses in this file.'), len(rows)))
    hints = r['cameraHints']['items']
    default = min((h['node'] for h in hints if h['role'] == 'default_view'), default=None)
    rows = [['#{}'.format(h['node']), _e(h['displayName']) + (' <span class="star" title="SHOULD; automatic '
                                                              'choice only (CAM:103)">★</span>'
                                                              if h['node'] == default else ''),
             _e(h['role']), _e(h['projection']) if h['camera'] is not None else _absent('no projection'),
             '#{}'.format(h['targetNode']) if h['targetNode'] is not None else _absent()] for h in hints]
    body = '<h3>Camera hints</h3>' + _table(['Node', 'Display name (CAM:119)', 'Role', 'Projection',
                                             'Subject node'], rows, 'No camera hints in this file.')
    looks = r['lookAtMarkers']['items']
    if looks:
        body += '<h3>Look-at markers</h3>' + _table(
            ['Node', 'Name', 'hint'], [['#{}'.format(x['node']), _e(x['nodeName']),
                                        _e(x['hint']) if x.get('hint') else _absent('no hint')] for x in looks], '')
    vis = [['node #{}'.format(x['node']), _e(x['displayName']), _e(', '.join(x['roles']))]
           for x in r['nodeVisibilityHints']['items']]
    vis += [['mesh #{} primitive {}'.format(x['mesh'], x['primitive']), _e(x['displayName']),
             _e(', '.join(x['roles']))] for x in r['primitiveVisibilityHints']['items']]
    if vis:
        body += '<h3>Visibility hints</h3>' + _table(['Owner', 'Display name (NVH:89, PVH:78)', 'Roles'], vis, '')
    parts.append(_section('Hints', 'Camera hints, look-at markers and visibility hints. All are advisory; '
                          'framing and aspect are host-defined (CAM:25, CAM:131).', body,
                          len(hints) + len(looks) + len(vis)))
    notes = ''.join('<li>{} {} {}</li>'.format(_chip('host'), _e(n['text']), _ref(n.get('specRef')))
                    for n in r['notes'])
    written = r['file'].get('state') == 'written'
    issues = ''.join('<li>{} {} {}</li>'.format(
        _chip('warning', '⚠ BLENDER refused · ' + i['code']) if i['code'].startswith('EXPORT_RULE_') else
        _chip('violation', '✖ SPEC ' + i['code']) if written else _would_break(i['code']),
        _e(i.get('message', '')), _ref(i.get('specRef'))) for i in r['issues'])
    parts.append(_section('Notes and file issues', 'Reminders of what the spec leaves to the host, and spec '
                          'MUSTs the file breaks.', '<ul class="plain">{}{}</ul>'.format(notes, issues) if notes or
                          issues else '<p class="empty">Nothing to note.</p>', len(r['notes']) + len(r['issues'])))
    return ''.join(parts)


def _would_break(ref):
    """A spec MUST that data would have broken had it been written (red is only for written files)."""
    return _chip('wouldbreak', '⚠ would break ' + ref)


def _event_row(x, written=True):
    if x.get('violation') and not written:
        tag = _would_break(style.short_ref(x['specRef']))
    elif x.get('violation'):
        tag = _chip('violation', '✖ SPEC ' + style.short_ref(x['specRef']))
    elif x['layer'] == 'policy':
        tag = _chip('policy')
    elif x.get('severity'):
        tag = _chip('warning', '⚠ ' + style.badge('warning'))
    else:
        tag = _chip('derived')
    return [tag, '<span class="key">{}</span>'.format(_e(x['key'])), _e(x['text']),
            _ref(x.get('specRef')) if not x.get('violation') else '']


def _transforms_tab(r):
    events = [x for x in r['events'] if x['layer'] == 'derived' and not x.get('violation')
              and x.get('severity') != 'error']
    body = _table(['Class', 'Event', 'What Blender did', 'Spec'], [_event_row(x) for x in events],
                  'The exporter made no recorded transforms.')
    derived = _table(['Key', 'Value', 'Meaning'], [[_e(x['key']), _e(json.dumps(x['value'])), _e(x['text'])]
                                                   for x in r['derived']], '')
    return (_section('Exporter transforms', 'What Blender did to the authoring data on the way to the file. '
                     'These are not file content.', body, len(events)) +
            _section('Blender state', 'Authoring facts that shaped this export.', derived, len(r['derived'])))


def _is_check(x):
    return bool(x.get('violation') or x.get('severity') == 'error' or (x['layer'] == 'policy' and x.get('severity')))


def _policy_tab(r):
    checks = [x for x in r['events'] if _is_check(x)]
    written = r['file'].get('state') == 'written'
    body = _table(['Class', 'Rule', 'Message', 'Spec'], [_event_row(x, written) for x in checks],
                  'Every check passed.')
    applied = [x for x in r['events'] if x['layer'] == 'policy' and not _is_check(x)]
    body_applied = _table(['Class', 'Rule', 'What this exporter chose', 'Spec'],
                          [_event_row(x, written) for x in applied], 'No exporter choice was recorded for this export.')
    rows = [[_chip('policy'), _e(p['text']), _e(p['code']),
             '{} {}'.format(_ref(p.get('specRef')), _e(p['specText'])),
             {True: '<span class="yes">yes</span>', False: _absent('no'), None: _absent('authoring')}[p['value']]]
            for p in r['policy']]
    rules = _table(['Class', 'Rule', 'Applied in', 'What the spec says', 'Affects this scene'], rows, '')
    return (_section('Checks', 'Failed rules and warnings. Red shows only when the file does not obey a spec MUST, with its line. '
                     'Orange shows a rule of this exporter. Purple shows that Blender refused the data.', body, len(checks)) +
            _section('Applied in this export', 'Exporter choices recorded while writing this file.', body_applied,
                     len(applied)) +
            _section('Exporter policy', 'Choices this exporter makes that the spec does not require.', rules,
                     len(r['policy'])))


CSS = """
:root{{--bg:{background};--surface:{surface};--raised:{surfaceRaised};--border:{border};--text:{textPrimary};
--text2:{textSecondary};--muted:{textMuted};--accent:{accent};--radius:{radius}px;--fs:{fontSize}px;
--fss:{fontSizeSmall}px;--file:{file};--filet:{filet};--derived:{derived};--policy:{policy};--viol:{viol};
--absent:{absent};--host:{host}}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--text2);font:var(--fs)/1.45 system-ui,-apple-system,"Segoe UI",
Roboto,sans-serif}}
header{{padding:18px 24px 12px;border-bottom:1px solid var(--border);background:var(--surface)}}
h1{{margin:0 0 6px;font-size:18px;color:var(--text);font-weight:600}}
h2{{margin:0 0 4px;font-size:14px;color:var(--text);font-weight:600}}
h3{{margin:12px 0 6px;font-size:var(--fss);color:var(--text2);font-weight:600;text-transform:uppercase;
letter-spacing:.06em}}
.meta{{color:var(--muted);font-size:var(--fss)}} .meta b{{color:var(--text2);font-weight:500}}
.legend{{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:10px;font-size:var(--fss);color:var(--muted)}}
.chip{{display:inline-block;padding:1px 7px;border-radius:999px;font-size:var(--fss);font-weight:600;
letter-spacing:.02em;white-space:nowrap;vertical-align:baseline}}
.chip.file{{background:var(--file);color:#fff}}
.chip.specCalc{{border:1px dashed var(--file);color:var(--filet);font-style:italic}}
.chip.predicted{{border:1px dashed var(--file);color:var(--filet)}}
.chip.wouldbreak{{border:1px dashed var(--derived);color:var(--derived)}}
.key{{white-space:nowrap;font-family:ui-monospace,Menlo,monospace;font-size:var(--fss)}}
.chip.derived{{background:var(--derived);color:#000}}
.chip.warning{{border:1px solid var(--derived);color:var(--derived)}}
.chip.policy{{background:var(--policy);color:#000}}
.chip.violation{{background:var(--viol);color:#fff}}
.chip.host{{color:var(--host);border-bottom:1px dotted var(--host);border-radius:0;padding:0 2px}}
.chip.absent{{color:var(--absent);font-style:italic}}
.chips{{display:flex;flex-wrap:wrap;gap:6px}}
.tabs{{padding:0 24px 32px}}
.tabs>input{{position:absolute;opacity:0;pointer-events:none}}
.tabs>label{{display:inline-block;margin:14px 4px 0 0;padding:7px 14px;border:1px solid var(--border);
border-bottom:none;border-radius:var(--radius) var(--radius) 0 0;background:var(--surface);color:var(--muted);
cursor:pointer;font-weight:600}}
.tabs>input:checked+label{{background:var(--raised);color:var(--text);box-shadow:inset 0 2px 0 var(--accent)}}
.tabs>input:focus-visible+label{{outline:2px solid var(--accent)}}
.panel{{display:none;border:1px solid var(--border);border-radius:0 var(--radius) var(--radius) var(--radius);
background:var(--raised);padding:6px 16px 16px}}
#t1:checked~#p1,#t2:checked~#p2,#t3:checked~#p3{{display:block}}
section{{padding:12px 0;border-bottom:1px solid var(--border)}} section:last-child{{border-bottom:none}}
.what{{margin:0 0 8px;color:var(--muted);font-size:var(--fss)}}
.count{{display:inline-block;min-width:20px;padding:0 6px;border-radius:999px;background:var(--surface);
color:var(--muted);font-size:var(--fss);text-align:center;font-weight:500}}
.scroll{{max-height:420px;overflow:auto;border:1px solid var(--border);border-radius:6px}}
table{{border-collapse:collapse;width:100%}}
th{{position:sticky;top:0;z-index:1;background:var(--surface);color:var(--text);text-align:left;font-weight:600;
font-size:var(--fss);padding:6px 10px;border-bottom:1px solid var(--border)}}
td{{padding:5px 10px;border-bottom:1px solid var(--border);vertical-align:top;color:var(--text2)}}
#p1 td{{color:var(--filet)}}
tr:last-child td{{border-bottom:none}} tbody tr:hover td{{background:rgba(255,255,255,.03)}}
.calc{{color:var(--filet);font-style:italic;border-bottom:1px dashed var(--file)}}
.absent{{color:var(--absent);font-style:italic}} .yes{{color:var(--policy);font-weight:600}}
.ref{{color:var(--muted);font-size:var(--fss);font-family:ui-monospace,Menlo,monospace}}
.star{{color:var(--policy)}}
.empty{{color:var(--muted);font-style:italic;margin:4px 0}}
.bar{{display:flex;height:12px;border-radius:6px;overflow:hidden;background:var(--surface);
border:1px solid var(--border)}}
.seg.expr,.sw.expr{{background:var(--file)}} .seg.pose,.sw.pose{{background:repeating-linear-gradient(45deg,
var(--file) 0 3px,transparent 3px 6px)}} .seg.other,.sw.other{{background:var(--absent)}}
.barlegend{{margin-top:6px;font-size:var(--fss);color:var(--muted)}}
.sw{{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px;vertical-align:-1px}}
details{{margin-top:8px}} summary{{cursor:pointer;color:var(--text2)}}
ul.plain{{list-style:none;padding:0;margin:0}} ul.plain li{{padding:3px 0}}
footer{{padding:0 24px 24px;color:var(--muted);font-size:var(--fss)}}
.banner{{margin:14px 24px 0;padding:10px 14px;border:1px solid var(--derived);border-radius:var(--radius);
color:var(--text);background:var(--surface)}}
"""


def _banner(r):
    f = r['file']
    parts = ['Strict validation failed: no file was written. The failed rules are under Policy and checks.']
    if f.get('existingFile'):
        parts.append('The {} in this folder is from an earlier export, not this one.'.format(_e(f['name'])))
    if any(d['key'] == 'export-format' and d['value'] == 'GLTF_SEPARATE' for d in r['derived']):
        parts.append('With glTF Separate, textures may already have been written to the folder before '
                     'validation stopped the export.')
    return ' '.join(parts)


def render_html(r):
    c = style.CLASSES
    css = CSS.format(file=c['file']['fill'], filet=c['file']['text'], derived=c['derived']['fill'],
                     policy=c['policy']['fill'], viol=c['violation']['fill'], absent=c['absent']['fill'],
                     host=c['host']['fill'], **style.PANEL)
    legend = ''.join('<span>{} {}</span>'.format(_chip(k, style.badge(k) if k not in ('violation', 'warning') else
                                                       c[k]['glyph'] + ' ' + style.badge(k)), _e(style.legend(k)))
                     for k in ('file', 'specCalc', 'derived', 'policy', 'violation', 'warning', 'host'))
    f = r['file']
    checks = sum(1 for x in r['events'] if _is_check(x))
    transforms = sum(1 for x in r['events'] if x['layer'] == 'derived' and not x.get('violation')
                     and x.get('severity') != 'error')
    return ''.join((
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>KHR_character report · {}</title><style>{}</style></head><body>'.format(_e(f['name']), css),
        '<header><h1>KHR_character export report</h1>',
        '<div class="meta">{}</div>'.format(' · '.join(part for part in (
            '<b>{}</b>'.format(_e(f['name'])),
            _chip('file', 'FILE written {}'.format(f.get('writtenAt', ''))) if f.get('state') == 'written' else
            _chip('predicted', 'FILE predicted · not written'),
            'sha256 ' + _e(f['sha256'][:12]) if f.get('sha256') else '',
            'generator ' + _e(r['toolVersion']) if r.get('toolVersion') else '',
            'spec ' + _e(r['specRevision']), _e(style.VERSION)) if part)),
        '<div class="legend">{}</div></header>'.format(legend),
        '' if f.get('state') == 'written' else '<div class="banner">{}</div>'.format(_banner(r)),
        '<main class="tabs">',
        '<input type="radio" name="tab" id="t1" checked><label for="t1">File</label>',
        '<input type="radio" name="tab" id="t2"><label for="t2">Exporter transforms <span class="count">{}</span>'
        '</label>'.format(transforms),
        '<input type="radio" name="tab" id="t3"><label for="t3">Policy and checks <span class="count">{}</span>'
        '</label>'.format(checks),
        '<div class="panel" id="p1">{}</div>'.format(_file_tab(r)),
        '<div class="panel" id="p2">{}</div>'.format(_transforms_tab(r)),
        '<div class="panel" id="p3">{}</div>'.format(_policy_tab(r)),
        '</main><footer>File and SPEC-CALC values come from reading the written file back; transforms and policy '
        'come from this export. Words carry the meaning; colour is a second cue.</footer></body></html>\n',
    ))

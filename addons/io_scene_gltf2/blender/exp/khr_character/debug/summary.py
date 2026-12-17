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


# X-1 summariser (khr-character-semantics/1): the FILE and SPEC-CALC layers of a glTF/GLB, ported from the
# shared reference summariser so the add-on carries no outside dependency. Its output for the same bytes must
# equal the reference (tests/khr_character/test_debug_report.py cross-checks it when the reference is present).
# Tool-made ('derived') and app-choice ('policy') entries are added by the caller.

import json
import struct

SCHEMA = 'khr-character-semantics/1'
SPEC_REVISION = 'd854c22f'
EXPR = 'KHR_character_expression'
KINDS = ('morphtarget', 'joint', 'texture_transform')
HINT_NOT_REQUIRED = ('KHR_node_camera_hint', 'KHR_node_visibility_hint', 'KHR_mesh_primitive_visibility_hint')


def load(path):
    """(glTF JSON, file bytes) of a .glb or .gltf file."""
    with open(path, 'rb') as f:
        data = f.read()
    if data[:4] == b'glTF':
        (n,) = struct.unpack_from('<I', data, 12)
        return json.loads(data[20:20 + n]), data
    return json.loads(data), data


def duration(gltf, anim):
    """T = max(last(s)) over the samplers referenced by the animation's channels (EX:135-153), from accessor
    max; None when an index is invalid or a max is missing."""
    samplers = anim.get('samplers', [])
    accessors = gltf.get('accessors', [])
    best = None
    for ch in anim.get('channels', []):
        s = ch.get('sampler')
        if not isinstance(s, int) or not 0 <= s < len(samplers):
            return None
        acc = samplers[s].get('input')
        if not isinstance(acc, int) or not 0 <= acc < len(accessors):
            return None
        mx = accessors[acc].get('max')
        if not mx:
            return None
        best = mx[0] if best is None else max(best, mx[0])
    return best


def _valid(index, table):
    return isinstance(index, int) and 0 <= index < len(table)


def _expressions(gltf, ext, anims):
    rows, used = [], set()
    for i, e in enumerate((ext.get(EXPR, {}) or {}).get('expressions', []) or []):
        es = e.get('extensions', {}) or {}
        a = e.get('animation')
        if isinstance(a, int):
            used.add(a)
        sup = (es.get(EXPR + '_suppression', {}) or {}).get('suppressions', []) or []
        rows.append({
            'index': i,
            'name': e.get('name'),
            'animation': a,
            'kinds': [k for k in KINDS if '{}_{}'.format(EXPR, k) in es],
            'channels': {k: es['{}_{}'.format(EXPR, k)].get('channels', []) for k in KINDS
                         if '{}_{}'.format(EXPR, k) in es},
            'suppressions': [{k: s[k] for k in ('target', 'type', 'amount', 'threshold') if k in s} for s in sup],
            'pointer': '/extensions/{}/expressions/{}'.format(EXPR, i),
            'specCalc': {
                'T': duration(gltf, anims[a]) if _valid(a, anims) else None,
                'inputs': "max(last(s)) over the animation's channel samplers (accessor max)",
            },
        })
    return rows, used


def _reference_poses(anims):
    out = []
    for i, a in enumerate(anims):
        rp = (a.get('extensions', {}) or {}).get('KHR_character_reference_pose')
        if rp is None:
            continue
        nodes = {c.get('target', {}).get('node') for c in a.get('channels', [])
                 if isinstance(c.get('target', {}).get('node'), int)}
        out.append({'animation': i, 'name': a.get('name'), 'poseType': rp.get('poseType'), 'targetNodes': len(nodes),
                    'pointer': '/animations/{}/extensions/KHR_character_reference_pose'.format(i)})
    return out


def _mappings(ext):
    out = []
    sets = (ext.get('KHR_character_expression_mapping', {}) or {}).get('expressionSetMappings', {}) or {}
    for set_name, inputs in sets.items():
        out.append({
            'set': set_name,
            'pointer': '/extensions/KHR_character_expression_mapping/expressionSetMappings/{}'.format(set_name),
            'inputs': [{'name': k, 'sources': [{'expression': s.get('source'), 'weight': s.get('weight')} for s in v]}
                       for k, v in inputs.items()],
        })
    return out


def _skeletons(ext, nodes):
    out = []
    sets = (ext.get('KHR_character_skeleton_mapping', {}) or {}).get('skeletalRigMappings', {}) or {}
    for set_name, roles in sets.items():
        rows = []
        for role, assoc in roles.items():
            n = assoc.get('node') if isinstance(assoc, dict) else None
            rows.append({'role': role, 'node': n, 'nodeName': nodes[n].get('name') if _valid(n, nodes) else None})
        out.append({'set': set_name,
                    'pointer': '/extensions/KHR_character_skeleton_mapping/skeletalRigMappings/{}'.format(set_name),
                    'roles': rows})
    return out


def _node_hints(gltf, nodes):
    cams, looks, nvh = [], [], []
    cameras = gltf.get('cameras', []) or []
    for i, n in enumerate(nodes):
        ne = n.get('extensions', {}) or {}
        if 'KHR_node_camera_hint' in ne:
            h = ne['KHR_node_camera_hint']
            cams.append({
                'node': i,
                'nodeName': n.get('name'),
                'role': h.get('role'),
                'camera': h.get('camera'),
                'targetNode': h.get('targetNode'),
                'label': h.get('label'),
                'displayName': h.get('label') or n.get('name') or h.get('role'),
                'nodeCamera': n.get('camera'),
                'projection': cameras[h['camera']].get('type') if _valid(h.get('camera'), cameras) else None,
                'pointer': '/nodes/{}/extensions/KHR_node_camera_hint'.format(i),
            })
        if 'KHR_node_lookat_target' in ne:
            marker = ne['KHR_node_lookat_target']
            looks.append(dict(marker if isinstance(marker, dict) else {}, node=i, nodeName=n.get('name'),
                              pointer='/nodes/{}/extensions/KHR_node_lookat_target'.format(i)))
        if 'KHR_node_visibility_hint' in ne:
            h = ne['KHR_node_visibility_hint']
            nvh.append({'node': i, 'nodeName': n.get('name'), 'roles': h.get('roles', []), 'label': h.get('label'),
                        'displayName': h.get('label') or n.get('name') or ','.join(h.get('roles', [])),
                        'pointer': '/nodes/{}/extensions/KHR_node_visibility_hint'.format(i)})
    return cams, looks, nvh


def _primitive_hints(gltf):
    out = []
    for m, mesh in enumerate(gltf.get('meshes', []) or []):
        for p, prim in enumerate(mesh.get('primitives', []) or []):
            h = (prim.get('extensions', {}) or {}).get('KHR_mesh_primitive_visibility_hint')
            if h is not None:
                out.append({
                    'mesh': m, 'primitive': p, 'roles': h.get('roles', []), 'label': h.get('label'),
                    'displayName': h.get('label') or ','.join(h.get('roles', [])),
                    'pointer': '/meshes/{}/primitives/{}/extensions/KHR_mesh_primitive_visibility_hint'.format(m, p),
                })
    return out


def summary(gltf, name=None, sha256=None, tool='reference'):
    ext = gltf.get('extensions', {}) or {}
    used = gltf.get('extensionsUsed', []) or []
    required = gltf.get('extensionsRequired', []) or []
    nodes = gltf.get('nodes', []) or []
    anims = gltf.get('animations', []) or []

    designation = {'layer': 'file', 'pointer': '/extensionsUsed', 'listed': 'KHR_character' in used,
                   'required': 'KHR_character' in required, 'legacyObject': 'KHR_character' in ext}
    issues = []
    if designation['legacyObject']:
        issues.append({'code': 'KHR_CHARACTER_LEGACY_OBJECT', 'severity': 'error',
                       'pointer': '/extensions/KHR_character', 'specRef': 'KHR_character:39'})
    for h in HINT_NOT_REQUIRED:
        if h in required:
            issues.append({'code': 'PROHIBITED_EXTENSION_REQUIRED', 'severity': 'error',
                           'pointer': '/extensionsRequired', 'message': h})

    expressions, expr_anims = _expressions(gltf, ext, anims)
    ref_poses = _reference_poses(anims)
    rp_set = {p['animation'] for p in ref_poses}
    other = [i for i in range(len(anims)) if i not in expr_anims and i not in rp_set]
    cams, looks, nvh = _node_hints(gltf, nodes)

    notes = []
    if any(c['role'] == 'default_view' for c in cams):
        notes.append({'text': 'default_view is a SHOULD for automatic choice only',
                      'specRef': 'KHR_node_camera_hint:103'})
    if expressions:
        notes.append({'text': 'How expression results combine with other writers is left to the host',
                      'specRef': 'KHR_character_expression:264'})

    return {
        'schema': SCHEMA,
        'specRevision': SPEC_REVISION,
        'tool': tool,
        'file': {'name': name, 'sha256': sha256},
        'designation': designation,
        'extensions': {'layer': 'file', 'used': used, 'required': required},
        'animations': {'layer': 'file', 'total': len(anims), 'expression': sorted(expr_anims),
                       'referencePose': sorted(rp_set), 'other': other,
                       'otherNames': [anims[i].get('name') for i in other]},
        'expressions': {'layer': 'file', 'count': len(expressions), 'items': expressions},
        'expressionMappings': {'layer': 'file', 'items': _mappings(ext)},
        'skeletonMappings': {'layer': 'file', 'items': _skeletons(ext, nodes)},
        'referencePoses': {'layer': 'file', 'items': ref_poses},
        'cameraHints': {'layer': 'file', 'items': cams},
        'lookAtMarkers': {'layer': 'file', 'items': looks},
        'nodeVisibilityHints': {'layer': 'file', 'items': nvh},
        'primitiveVisibilityHints': {'layer': 'file', 'items': _primitive_hints(gltf)},
        'derived': [],
        'policy': [],
        'notes': notes,
        'issues': issues,
    }

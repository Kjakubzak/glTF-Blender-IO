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

# BL-2: export report (X-1 JSON sidecar and HTML page) and structured exporter events.
# Optional cross-checks against the shared debug-tool folder (vendored copies, reference summariser, goldens):
#   KHR_DEBUG_SHARED=<folder with x1_summary.py, debug-tokens.json, the schema and goldens/>
#   KHR_DEBUG_SAMPLES=<folder with the GLBs the goldens were made from>

import hashlib
import json
import os
import subprocess
import unittest

import bpy

import khr_test_utils as u
from test_expression import add_expression
from test_hints import hint_scene
from test_reference_pose import a_pose_rig
from test_suppression import suppress
from io_scene_gltf2.blender.exp.khr_character import ExportContext, features
from io_scene_gltf2.blender.exp.khr_character.debug import khr_debug_style as style
from io_scene_gltf2.blender.exp.khr_character.debug import summary as x1_summary

HERE = os.path.dirname(os.path.abspath(__file__))
DEBUG_DIR = os.path.dirname(x1_summary.__file__)
with open(os.path.join(DEBUG_DIR, 'khr-character-semantics-1.schema.json'), encoding='utf-8') as f:
    SCHEMA = json.load(f)
# sections a tool adds on top of the reference summariser (shared/README.md), plus toolVersion
TOOL_KEYS = ('tool', 'toolVersion', 'file', 'derived', 'policy', 'events')
TYPES = {'object': dict, 'array': list, 'string': str, 'boolean': bool, 'null': type(None),
         'integer': int, 'number': (int, float)}


def schema_errors(value, schema, path='$'):
    """Errors of value against the draft-07 subset the X-1 schema uses ($ref, type, const, enum, required,
    properties, items)."""
    if '$ref' in schema:
        schema = SCHEMA['definitions'][schema['$ref'].rsplit('/', 1)[1]]
    out = []
    if 'type' in schema:
        kinds = schema['type'] if isinstance(schema['type'], list) else [schema['type']]
        ok = any(isinstance(value, TYPES[k]) and not (k in ('integer', 'number') and isinstance(value, bool))
                 for k in kinds)
        if not ok:
            return ['{}: {!r} is not {}'.format(path, value, kinds)]
    if 'const' in schema and value != schema['const']:
        out.append('{}: {!r} != {!r}'.format(path, value, schema['const']))
    if 'enum' in schema and value not in schema['enum']:
        out.append('{}: {!r} not in {}'.format(path, value, schema['enum']))
    if isinstance(value, dict):
        out += ['{}: missing {}'.format(path, k) for k in schema.get('required', []) if k not in value]
        for k, sub in schema.get('properties', {}).items():
            if k in value:
                out += schema_errors(value[k], sub, path + '.' + k)
    if isinstance(value, list) and 'items' in schema:
        for i, item in enumerate(value):
            out += schema_errors(item, schema['items'], '{}[{}]'.format(path, i))
    return out


def captured_stdout(fn):
    """Run fn and return what was written to the process's stdout (operator reports print there headless)."""
    import sys
    import tempfile
    sys.stdout.flush()
    saved = os.dup(1)
    with tempfile.TemporaryFile(mode='w+b') as f:
        os.dup2(f.fileno(), 1)
        try:
            fn()
        finally:
            sys.stdout.flush()
            os.dup2(saved, 1)
            os.close(saved)
        f.seek(0)
        return f.read().decode('utf-8', 'replace')


def file_sections(summary):
    return {k: v for k, v in summary.items() if k not in TOOL_KEYS}


def report_paths(glb):
    base = os.path.splitext(glb)[0]
    return base + '.khr_report.json', base + '.khr_report.html'


def export_with_report(name, **kwargs):
    for p in report_paths(os.path.join(u.TMP, name + '.glb')):
        if os.path.exists(p):
            os.remove(p)
    glb = u.export(name, export_khr_character=True, export_khr_report=True, **kwargs)
    json_path, html_path = report_paths(glb)
    with open(json_path, encoding='utf-8') as f:
        return glb, json.load(f), html_path


def face_scene():
    """hint_scene() plus a face mesh with three shape-key expressions."""
    hint_scene()
    u.shape_key_mesh('Face', ['blink', 'lookUp', 'smile'], location=(0, 0, 0.5))
    return {k: add_expression(k, (k, 1.0)) for k in ('blink', 'lookUp', 'smile')}


class AddRequired:
    """Test feature that lists one extension in extensionsRequired before the checks run."""
    name = None

    @classmethod
    def root(cls, ctx, gltf):
        gltf.extensions_required = list(gltf.extensions_required or []) + [cls.name]


class Report(unittest.TestCase):
    def setUp(self):
        u.clear_scene()

    def test_off_by_default(self):
        bpy.ops.mesh.primitive_cube_add()
        glb = u.export('report_off', export_khr_character=True)
        for p in report_paths(glb):
            self.assertFalse(os.path.exists(p))

    def test_json_matches_schema_and_reference_summary(self):
        e = face_scene()
        suppress(e['blink'], 'lookUp', 'block', 1.0, threshold=0.0)
        glb, report, _html = export_with_report('report_schema', export_cameras=True)
        self.assertEqual(schema_errors(report, SCHEMA), [])
        self.assertEqual(report['tool'], 'blender')
        self.assertEqual(report['file']['state'], 'written')
        self.assertEqual(report['file']['name'], 'report_schema.glb')
        with open(glb, 'rb') as f:
            raw = f.read()
        self.assertEqual(report['file']['sha256'], hashlib.sha256(raw).hexdigest())
        self.assertRegex(report['file']['writtenAt'], r'^\d\d:\d\d$')
        reference = x1_summary.summary(u.Glb(glb).json, 'report_schema.glb', None, 'blender')
        self.assertEqual(file_sections(report), file_sections(reference))
        self.assertEqual(report['expressions']['count'], 3)
        self.assertEqual([c['displayName'] for c in report['cameraHints']['items']], ['full_body', 'Close-up'])
        for entry in report['derived'] + report['policy'] + report['events']:
            self.assertEqual(entry['tool'], 'blender')
        self.assertIn('khr-character-never-required', [p['key'] for p in report['policy']])

    def test_port_matches_the_reference_on_a_synthetic_fixture(self):
        # data/x1_fixture.expected.json is the shared reference summariser's output for data/x1_fixture.gltf
        path = os.path.join(HERE, 'data', 'x1_fixture.gltf')
        with open(os.path.join(HERE, 'data', 'x1_fixture.expected.json'), encoding='utf-8') as f:
            expected = json.load(f)
        gltf, raw = x1_summary.load(path)
        mine = x1_summary.summary(gltf, 'x1_fixture.gltf', hashlib.sha256(raw).hexdigest())
        self.assertEqual(mine, expected)
        self.assertEqual(mine['lookAtMarkers']['items'][0]['node'], 2)  # the file's own "node" key loses

    def test_reference_summariser_cross_check(self):
        shared = os.environ.get('KHR_DEBUG_SHARED')
        if not shared:
            self.skipTest('KHR_DEBUG_SHARED is not set')
        face_scene()
        glb, report, _html = export_with_report('report_cross')
        r = subprocess.run(['python3', '-I', os.path.join(shared, 'x1_summary.py'), glb],
                           capture_output=True, text=True, check=True)
        self.assertEqual(file_sections(report), file_sections(json.loads(r.stdout)))

    def test_blend_threshold_is_dropped_with_an_event(self):
        e = face_scene()
        suppress(e['blink'], 'lookUp', 'blend', 0.5, threshold=0.3, use_threshold=True)
        glb, report, _html = export_with_report('report_threshold')
        dropped = [x for x in report['events'] if x['key'] == 'threshold-dropped']
        self.assertEqual(len(dropped), 1)
        self.assertEqual(dropped[0]['layer'], 'derived')
        self.assertEqual(dropped[0]['specRef'], 'KHR_character_expression_suppression:94')
        self.assertIn('threshold dropped (SU:94)', dropped[0]['text'])
        self.assertNotIn('violation', dropped[0])
        sup = report['expressions']['items'][0]['suppressions']
        self.assertEqual(sup, [{'target': 1, 'type': 'blend', 'amount': 0.5}])
        self.assertEqual(report['issues'], [])

    def test_exporter_transform_events(self):
        face_scene()
        rig, _expected = a_pose_rig()
        bpy.context.view_layer.objects.active = rig
        self.assertEqual(bpy.ops.khr_character.make_t_pose('EXEC_DEFAULT'), {'FINISHED'})
        _glb, report, html_path = export_with_report('report_events', export_cameras=True)
        keys = [x['key'] for x in report['events']]
        self.assertEqual(keys.count('shape-key-animation'), 3)
        self.assertEqual(keys.count('camera-moved'), 2)
        self.assertEqual(keys.count('reference-pose-sliced'), 1)
        layers = {x['key']: x['layer'] for x in report['events']}
        self.assertEqual(layers['expressions-after-clips'], 'policy')
        self.assertEqual(layers['reference-poses-last'], 'policy')
        self.assertEqual(layers['camera-moved'], 'derived')
        with open(html_path, encoding='utf-8') as f:
            html = f.read()
        self.assertIn('sliced to its first key', html)

    def test_dropped_data_cites_the_spec_without_a_violation(self):
        cams = hint_scene()
        cams['portrait'].khr_hints.camera.target = cams['portrait']
        rig, _expected = a_pose_rig()
        rig.khr_skeleton_mapping.sets[0].entries[0].role = 'notARole'
        _glb, report, html_path = export_with_report('report_dropped', export_cameras=True, export_khr_strict=False)
        by_key = {}
        for x in report['events']:
            by_key.setdefault(x['key'], []).append(x)
        unknown = [x for x in by_key['mapping'] if 'SK:59' in x['text']]
        self.assertEqual(len(unknown), 1)
        self.assertEqual(unknown[0]['specRef'], 'KHR_character_skeleton_mapping:59')
        self.assertEqual(unknown[0]['severity'], 'error')
        self.assertNotIn('violation', unknown[0])
        self_target = [x for x in by_key['camera-hint'] if 'CAM:68' in x['text']]
        self.assertEqual(len(self_target), 1)
        self.assertNotIn('violation', self_target[0])
        self.assertNotIn('notARole', [r['role'] for s in report['skeletonMappings']['items'] for r in s['roles']])
        portrait = next(h for h in report['cameraHints']['items'] if h['role'] == 'portrait')
        self.assertIsNone(portrait['targetNode'])
        with open(html_path, encoding='utf-8') as f:
            html = f.read()
        self.assertNotIn('✖ SPEC SK:59', html)
        self.assertNotIn('✖ SPEC CAM:68', html)
        self.assertIn('<span class="chip warning">⚠ BLENDER</span></td><td><span class="key">mapping</span></td>', html)

    def test_animation_order_cites_no_spec_line(self):
        face_scene()
        _glb, report, _html = export_with_report('report_order')
        order = next(x for x in report['events'] if x['key'] == 'expressions-after-clips')
        self.assertNotIn('specRef', order)
        rule = next(p for p in report['policy'] if p['key'] == 'animation-order')
        self.assertNotIn('specRef', rule)

    def test_report_failure_never_fails_the_export(self):
        from io_scene_gltf2.blender.exp.khr_character.debug import report
        face_scene()
        build = report.build

        def broken(*_args, **_kwargs):
            raise ValueError('boom')
        report.build = broken
        try:
            for strict in (True, False):
                glb = os.path.join(u.TMP, 'report_broken.glb')
                for p in (glb,) + report_paths(glb):
                    if os.path.exists(p):
                        os.remove(p)
                u.export('report_broken', export_khr_character=True, export_khr_report=True,
                         export_khr_strict=strict)
                self.assertTrue(os.path.exists(glb))
                self.assertFalse(os.path.exists(report_paths(glb)[0]))
                self.assertEqual(report.last_error, 'ValueError: boom')
        finally:
            report.build = build
        export_with_report('report_after_broken')
        self.assertIsNone(report.last_error)

    def test_report_render_failure_leaves_no_stale_or_empty_sidecar_and_warns(self):
        from io_scene_gltf2.blender.exp.khr_character.debug import report
        face_scene()
        glb, _report, html_path = export_with_report('report_stale')
        json_path = report_paths(glb)[0]
        self.assertTrue(os.path.exists(json_path) and os.path.exists(html_path))
        render = report.render_html

        def broken(_report):
            raise ValueError('render broke')
        report.render_html = broken
        try:
            out = captured_stdout(lambda: u.export('report_stale', export_khr_character=True, export_khr_report=True))
        finally:
            report.render_html = render
        self.assertFalse(os.path.exists(json_path))
        self.assertFalse(os.path.exists(html_path))
        self.assertEqual([f for f in os.listdir(u.TMP) if f.startswith('report_stale') and f.endswith('.tmp')], [])
        self.assertIn('KHR_character semantic report not written: ValueError: render broke', out)

    def test_report_unwritable_target_leaves_nothing_partial_and_warns(self):
        face_scene()
        glb = os.path.join(u.TMP, 'report_unwritable.glb')
        json_path, html_path = report_paths(glb)
        for p in (glb, html_path):
            if os.path.exists(p):
                os.remove(p)
        os.makedirs(json_path, exist_ok=True)  # a folder where the JSON sidecar would go
        try:
            out = captured_stdout(lambda: u.export('report_unwritable', export_khr_character=True,
                                                   export_khr_report=True))
            self.assertTrue(os.path.exists(glb))
            self.assertFalse(os.path.exists(html_path))
            self.assertEqual([f for f in os.listdir(u.TMP) if f.startswith('report_unwritable') and
                              f.endswith('.tmp')], [])
            self.assertIn('KHR_character semantic report not written', out)
        finally:
            os.rmdir(json_path)

    def test_failed_strict_export_writes_a_predicted_report_and_no_file(self):
        cams = hint_scene(resolution=(1600, 900), source_aspect=1.0)
        glb = os.path.join(u.TMP, 'report_strict_failed.glb')
        for p in (glb,) + report_paths(glb):
            if os.path.exists(p):
                os.remove(p)
        with self.assertRaises(RuntimeError):
            u.export('report_strict_failed', export_khr_character=True, export_khr_report=True, export_cameras=True)
        self.assertFalse(os.path.exists(glb))
        json_path, html_path = report_paths(glb)
        with open(json_path, encoding='utf-8') as f:
            report = json.load(f)
        self.assertEqual(schema_errors(report, SCHEMA), [])
        self.assertEqual(report['file']['state'], 'predicted')
        self.assertEqual(report['file']['name'], 'report_strict_failed.glb')
        self.assertIsNone(report['file']['sha256'])
        self.assertTrue(report['designation']['listed'])
        failed = [i for i in report['issues'] if i['code'] == 'EXPORT_RULE_HINT_ASPECT']
        self.assertEqual(len(failed), 2)
        self.assertTrue(all(i['severity'] == 'error' and cams['full_body'].name in ' '.join(
            x['message'] for x in failed) for i in failed))
        self.assertIn('strict validation failed', report['notes'][0]['text'])
        with open(html_path, encoding='utf-8') as f:
            html = f.read()
        self.assertIn('<span class="chip predicted">FILE predicted · not written</span>', html)
        meta = html[html.index('<div class="meta">'):html.index('<div class="legend">')]
        self.assertNotIn('sha256', meta)
        self.assertNotIn('generator', meta)
        self.assertIn('Strict validation failed: no file was written', html)

    def test_failed_strict_report_shows_would_break_not_red_and_names_a_stale_file(self):
        bpy.ops.mesh.primitive_cube_add()
        glb = os.path.join(u.TMP, 'report_strict_stale.glb')
        with open(glb, 'wb') as f:
            f.write(b'earlier export')
        AddRequired.name = 'KHR_node_camera_hint'
        features.FEATURES.insert(0, AddRequired)
        try:
            with self.assertRaises(RuntimeError):  # not u.export(), which removes an existing file first
                bpy.ops.export_scene.gltf(filepath=glb, export_format='GLB', export_khr_character=True,
                                          export_khr_report=True)
            with self.assertRaises(RuntimeError):
                bpy.ops.export_scene.gltf(filepath=os.path.join(u.TMP, 'report_strict_sep.gltf'),
                                          export_format='GLTF_SEPARATE', export_khr_character=True,
                                          export_khr_report=True)
        finally:
            features.FEATURES.remove(AddRequired)
        with open(glb, 'rb') as f:
            self.assertEqual(f.read(), b'earlier export')
        with open(report_paths(glb)[0], encoding='utf-8') as f:
            self.assertTrue(json.load(f)['file']['existingFile'])
        with open(report_paths(glb)[1], encoding='utf-8') as f:
            html = f.read()
        self.assertNotIn('✖ SPEC CAM:31', html)
        self.assertNotIn('✖ SPEC PROHIBITED_EXTENSION_REQUIRED', html)
        self.assertIn('would break CAM:31', html)
        self.assertIn('report_strict_stale.glb in this folder is from an earlier export', html)
        start = html.index('class="banner"')
        self.assertNotIn('textures', html[start:html.index('</div>', start)])
        with open(os.path.join(u.TMP, 'report_strict_sep.khr_report.html'), encoding='utf-8') as f:
            sep = f.read()
        banner = sep[sep.index('class="banner"'):sep.index('</div>', sep.index('class="banner"'))]
        self.assertIn('textures', banner)
        self.assertNotIn('earlier export', banner)

    def test_auto_map_policy_cites_no_spec_line(self):
        from io_scene_gltf2.blender.exp.khr_character.debug import policy
        rule = next(p for p in policy.entries(bpy.context.scene) if p['key'] == 'auto-map-all-or-nothing')
        self.assertNotIn('specRef', rule)
        self.assertEqual(rule['specText'], 'not addressed by the spec')

    def test_failed_strict_export_with_a_spec_rule_cites_it(self):
        bpy.ops.mesh.primitive_cube_add()
        AddRequired.name = 'KHR_node_camera_hint'
        features.FEATURES.insert(0, AddRequired)
        try:
            with self.assertRaises(RuntimeError):
                u.export('report_strict_required', export_khr_character=True, export_khr_report=True)
        finally:
            features.FEATURES.remove(AddRequired)
        self.assertFalse(os.path.exists(os.path.join(u.TMP, 'report_strict_required.glb')))
        with open(os.path.join(u.TMP, 'report_strict_required.khr_report.json'), encoding='utf-8') as f:
            report = json.load(f)
        issue = next(i for i in report['issues'] if i['code'] == 'EXPORT_RULE_HINT_REQUIRED')
        self.assertEqual(issue['specRef'], 'KHR_node_camera_hint:31')
        self.assertIn('KHR_node_camera_hint', report['extensions']['required'])

    def test_hint_in_required_cites_each_hint(self):
        bpy.ops.mesh.primitive_cube_add()
        for name, ref in (('KHR_node_camera_hint', 'CAM:31'), ('KHR_node_visibility_hint', 'NVH:34'),
                          ('KHR_mesh_primitive_visibility_hint', 'PVH:32')):
            with self.subTest(hint=name):
                AddRequired.name = name
                features.FEATURES.insert(0, AddRequired)
                try:
                    with self.assertRaisesRegex(RuntimeError, ref):
                        u.export('hint_required_strict', export_khr_character=True)
                    _glb, report, _html = export_with_report('hint_required', export_khr_strict=False)
                finally:
                    features.FEATURES.remove(AddRequired)
                checks = [x for x in report['events'] if x['key'] == 'hint-required']
                self.assertEqual(len(checks), 1)
                self.assertTrue(checks[0]['violation'])
                self.assertEqual(checks[0]['severity'], 'error')
                self.assertEqual(checks[0]['specRef'], '{}:{}'.format(name, ref.split(':')[1]))
                self.assertIn(ref, checks[0]['text'])

    def test_html_is_offline_styled_and_escaped(self):
        e = face_scene()
        e['smile'].name = '<b>smile</b>'
        _glb, report, html_path = export_with_report('report_html')
        with open(html_path, encoding='utf-8') as f:
            html = f.read()
        self.assertTrue(html.startswith('<!DOCTYPE html>'))
        for word in ('File', 'Exporter transforms', 'Policy and checks', style.VERSION, 'report_html.glb',
                     style.TOKENS['panel']['background'], style.TOKENS['classes']['file']['fill']):
            self.assertIn(word, html)
        self.assertNotIn('<b>smile</b>', html)
        self.assertIn('&lt;b&gt;smile&lt;/b&gt;', html)
        for bad in ('http://', 'https://', '<link', ' src=', u.TMP):
            self.assertNotIn(bad, html)

    def test_style_tokens_and_srgb_colours(self):
        self.assertEqual(style.VERSION, 'khr-debug-tokens/1')
        self.assertEqual(style.TOKENS['specRevision'], 'd854c22f')
        self.assertEqual(SCHEMA['$id'], 'khr-character-semantics/1')
        self.assertEqual(style.srgb('#FFFFFF'), (1.0, 1.0, 1.0, 1.0))
        self.assertEqual(style.srgb('#000000', 0.5), (0.0, 0.0, 0.0, 0.5))
        self.assertFalse(hasattr(style, 'linear'))  # viewport drawing takes sRGB too
        self.assertEqual(style.badge('derived'), 'BLENDER')
        self.assertEqual(style.short_ref('KHR_character_expression_suppression:94'), 'SU:94')
        self.assertEqual(style.short_ref('KHR_node_camera_hint:31'), 'CAM:31')

    def test_summary_of_a_synthetic_file(self):
        acc = [{'max': [0.5]}, {'max': [1.25]}]
        gltf = {
            'extensionsUsed': ['KHR_character', 'KHR_node_camera_hint'],
            'extensionsRequired': ['KHR_node_camera_hint'],
            'extensions': {
                'KHR_character_expression': {'expressions': [
                    {'name': 'a', 'animation': 0, 'extensions': {
                        'KHR_character_expression_morphtarget': {'channels': [0]},
                        'KHR_character_expression_suppression': {'suppressions': [
                            {'target': 1, 'type': 'block', 'amount': 1, 'threshold': 0, 'extra': 1}]}}},
                    {'name': 'b', 'animation': 1, 'extensions': {
                        'KHR_character_expression_joint': {'channels': [0]}}}]},
                'KHR_character_expression_mapping': {'expressionSetMappings': {
                    'set': {'in': [{'source': 1, 'weight': 0.5}]}}},
                'KHR_character_skeleton_mapping': {'skeletalRigMappings': {'rig': {'hips': {'node': 1}}}},
            },
            'accessors': acc,
            'animations': [
                {'channels': [{'sampler': 0, 'target': {'node': 0, 'path': 'weights'}}], 'samplers': [{'input': 0}]},
                {'channels': [{'sampler': 0, 'target': {'node': 1, 'path': 'rotation'}}], 'samplers': [{'input': 1}]},
                {'name': 'pose', 'channels': [{'sampler': 0, 'target': {'node': 1, 'path': 'rotation'}}],
                 'samplers': [{'input': 1}], 'extensions': {'KHR_character_reference_pose': {'poseType': 't_pose'}}},
                {'name': 'clip', 'channels': [], 'samplers': []}],
            'cameras': [{'type': 'orthographic'}],
            'nodes': [
                {'name': 'cam', 'extensions': {'KHR_node_camera_hint': {'role': 'default_view', 'camera': 0,
                                                                        'targetNode': 1}}},
                {'name': 'hips', 'extensions': {'KHR_node_lookat_target': {'hint': 'eyes'},
                                                'KHR_node_visibility_hint': {'roles': ['first_person']}}}],
            'meshes': [{'primitives': [{'extensions': {
                'KHR_mesh_primitive_visibility_hint': {'roles': ['third_person'], 'label': 'Hair'}}}]}],
        }
        s = x1_summary.summary(gltf, 'x.glb', 'ab', 'blender')
        self.assertEqual(schema_errors(s, SCHEMA), [])
        self.assertEqual(s['issues'], [{'code': 'PROHIBITED_EXTENSION_REQUIRED', 'severity': 'error',
                                        'pointer': '/extensionsRequired', 'message': 'KHR_node_camera_hint'}])
        self.assertEqual((s['animations']['expression'], s['animations']['referencePose'],
                          s['animations']['other'], s['animations']['otherNames']), ([0, 1], [2], [3], ['clip']))
        e = s['expressions']['items']
        self.assertEqual([x['kinds'] for x in e], [['morphtarget'], ['joint']])
        self.assertEqual([x['specCalc']['T'] for x in e], [0.5, 1.25])
        self.assertEqual(e[0]['suppressions'], [{'target': 1, 'type': 'block', 'amount': 1, 'threshold': 0}])
        self.assertEqual(s['expressionMappings']['items'][0]['inputs'],
                         [{'name': 'in', 'sources': [{'expression': 1, 'weight': 0.5}]}])
        self.assertEqual(s['skeletonMappings']['items'][0]['roles'], [{'role': 'hips', 'node': 1, 'nodeName': 'hips'}])
        self.assertEqual(s['referencePoses']['items'][0]['targetNodes'], 1)
        cam = s['cameraHints']['items'][0]
        self.assertEqual((cam['displayName'], cam['projection'], cam['targetNode']), ('cam', 'orthographic', 1))
        self.assertEqual(s['lookAtMarkers']['items'][0]['hint'], 'eyes')
        self.assertEqual(s['nodeVisibilityHints']['items'][0]['displayName'], 'hips')
        self.assertEqual(s['primitiveVisibilityHints']['items'][0]['displayName'], 'Hair')
        self.assertEqual([n['specRef'] for n in s['notes']], ['KHR_node_camera_hint:103',
                                                              'KHR_character_expression:264'])
        legacy = x1_summary.summary({'extensionsUsed': ['KHR_character'], 'extensions': {'KHR_character': {}}})
        self.assertTrue(legacy['designation']['legacyObject'])
        self.assertEqual(legacy['issues'][0]['code'], 'KHR_CHARACTER_LEGACY_OBJECT')
        self.assertEqual(legacy['issues'][0]['specRef'], 'KHR_character:39')

    def test_context_event_api(self):
        ctx = ExportContext({})
        ctx.event('derived', 'shape-key-animation', 'two keys', subject='blink', value=1.0)
        ctx.error('hint-required', 'listed (CAM:31)', spec_ref='KHR_node_camera_hint:31', violation=True)
        ctx.warning('plain warning')
        ctx.error('mapping', 'dropped (SK:59)', spec_ref='KHR_character_skeleton_mapping:59')
        self.assertNotIn('violation', ctx.events[3])
        self.assertEqual(ctx.events[3]['specRef'], 'KHR_character_skeleton_mapping:59')
        self.assertEqual(ctx.errors, ['hint-required: listed (CAM:31)', 'mapping: dropped (SK:59)'])
        self.assertEqual(ctx.warnings, ['plain warning'])
        self.assertEqual(ctx.events[0], {'layer': 'derived', 'tool': 'blender', 'key': 'shape-key-animation',
                                         'text': 'two keys', 'subject': 'blink', 'value': 1.0})
        self.assertEqual(ctx.events[1]['severity'], 'error')
        self.assertTrue(ctx.events[1]['violation'])
        self.assertEqual(ctx.events[2]['severity'], 'warning')
        self.assertEqual(ctx.events[2]['layer'], 'derived')

    def test_vendored_files_match_shared(self):
        shared = os.environ.get('KHR_DEBUG_SHARED')
        if not shared:
            self.skipTest('KHR_DEBUG_SHARED is not set')
        for mine, theirs in ((os.path.join(DEBUG_DIR, 'debug-tokens.json'), 'debug-tokens.json'),
                             (os.path.join(DEBUG_DIR, 'khr-character-semantics-1.schema.json'),
                              'khr-character-semantics-1.schema.json')):
            with open(mine, 'rb') as a, open(os.path.join(shared, theirs), 'rb') as b:
                self.assertEqual(a.read(), b.read(), theirs)

    def test_vendored_summariser_matches_goldens(self):
        shared, samples = os.environ.get('KHR_DEBUG_SHARED'), os.environ.get('KHR_DEBUG_SAMPLES')
        if not shared or not samples:
            self.skipTest('KHR_DEBUG_SHARED or KHR_DEBUG_SAMPLES is not set')
        checked = 0
        for name in sorted(os.listdir(os.path.join(shared, 'goldens'))):
            glb = os.path.join(samples, name.replace('.semantics.json', '.glb'))
            if not os.path.exists(glb):
                continue
            with open(os.path.join(shared, 'goldens', name), encoding='utf-8') as f:
                golden = json.load(f)
            gltf, _raw = x1_summary.load(glb)
            self.assertEqual(file_sections(x1_summary.summary(gltf)), file_sections(golden), name)
            checked += 1
        self.assertGreater(checked, 0)


if __name__ == '__main__':
    unittest.main()

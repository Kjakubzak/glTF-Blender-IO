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


# BL-1 + BL-6: the "KHR Inspect" sidebar (3D viewport, tab KHR), gated by the khr_character_debug_ui preference.
# Panels cannot be drawn headless; draw() runs against a recording layout to catch errors and check the text.

import os
import re
import types
import unittest

import bpy

import khr_test_utils as u
from test_debug_report import face_scene
from test_reference_pose import a_pose_rig
from test_suppression import suppress
from io_scene_gltf2.blender.exp.khr_character.debug import inspect
from io_scene_gltf2.blender.exp.khr_character.debug import summary as x1_summary

PANELS = ('KHR_PT_inspect', 'KHR_PT_inspect_designation', 'KHR_PT_inspect_expressions', 'KHR_PT_inspect_mapping',
          'KHR_PT_inspect_skeleton', 'KHR_PT_inspect_reference_poses', 'KHR_PT_inspect_hints',
          'KHR_PT_inspect_policy', 'KHR_PT_inspect_overlay')


def prefs():
    return bpy.context.preferences.addons['io_scene_gltf2'].preferences


def op_exists(idname):
    module, _, op = idname.partition('.')
    try:
        getattr(getattr(bpy.ops, module), op).get_rna_type()
        return True
    except (AttributeError, KeyError):
        return False


ICON_LOG = []  # (text, icon) of every labelled call drawn by draw_all
UI = bpy.types.UILayout.bl_rna
ICONS = set(UI.functions['label'].parameters['icon'].enum_items.keys())


class Layout:
    """Stands in for bpy.types.UILayout: records texts and checks every call against the real UILayout API
    (function names, attributes, icons, operators and properties), since panels cannot be drawn headless."""

    def __init__(self, texts, errors):
        object.__setattr__(self, 'texts', texts)
        object.__setattr__(self, 'errors', errors)

    def __getattr__(self, name):
        if name not in UI.functions:
            self.errors.append('UILayout has no function ' + name)

        def call(*args, **kwargs):
            if kwargs.get('text'):
                self.texts.append(kwargs['text'])
                ICON_LOG.append((kwargs['text'], kwargs.get('icon', 'NONE')))
            if kwargs.get('icon') and kwargs['icon'] not in ICONS:
                self.errors.append('unknown icon ' + kwargs['icon'])
            if name in ('prop', 'prop_search') and args[1] not in args[0].bl_rna.properties:
                self.errors.append('no property {}.{}'.format(type(args[0]).__name__, args[1]))
            if name == 'operator' and not op_exists(args[0]):
                self.errors.append('no operator ' + args[0])
            if name == 'template_list' and not hasattr(bpy.types, args[0]):
                self.errors.append('no UIList ' + args[0])
            child = Layout(self.texts, self.errors)
            return (child, Layout(self.texts, self.errors)) if name == 'panel' else child
        return call

    def __setattr__(self, name, value):
        if name not in UI.properties:
            self.errors.append('UILayout has no attribute ' + name)
        if name == 'alert' and value:
            self.texts.append('<ALERT>')
        object.__setattr__(self, name, value)


def draw_all(test, context, invalidate=True):
    if invalidate:
        inspect.invalidate()
    texts, errors = [], []
    for name in PANELS:
        cls = getattr(bpy.types, name)
        panel = types.SimpleNamespace(layout=Layout(texts, errors), count=getattr(cls, 'count', None))
        if hasattr(cls, 'draw_header'):
            cls.draw_header(panel, context)
        cls.draw(panel, context)
    for name in dir(bpy.types):
        if name.startswith('KHR_UL_inspect'):
            ui_list = getattr(bpy.types, name)
            for item in context.scene.khr_character.expressions:
                ui_list.draw_item(None, context, Layout(texts, errors), None, item, 0, None, None, 0)
    test.assertEqual(errors, [])
    return texts


def rich_scene():
    e = face_scene()
    suppress(e['blink'], 'lookUp', 'block', 1.0, threshold=0.0)
    rig, _expected = a_pose_rig()
    bpy.context.view_layer.objects.active = rig
    assert bpy.ops.khr_character.make_t_pose('EXEC_DEFAULT') == {'FINISHED'}
    ms = bpy.context.scene.khr_character.mapping_sets.add()
    entry = ms.entries.add()
    entry.name = 'blink'
    entry.sources.add().expression = 'blink'
    return rig


class Inspect(unittest.TestCase):
    def setUp(self):
        u.clear_scene()

    def tearDown(self):
        prefs().khr_character_debug_ui = False

    def test_preference_gates_the_sidebar(self):
        self.assertFalse(prefs().khr_character_debug_ui)
        for name in PANELS:
            self.assertFalse(hasattr(bpy.types, name), name)
        prefs().khr_character_debug_ui = True
        for name in PANELS:
            cls = getattr(bpy.types, name)
            self.assertEqual((cls.bl_space_type, cls.bl_region_type, cls.bl_category), ('VIEW_3D', 'UI', 'KHR'))
        self.assertTrue(op_exists('khr_character.inspect_preview'))
        prefs().khr_character_debug_ui = False
        for name in PANELS:
            self.assertFalse(hasattr(bpy.types, name), name)
        self.assertFalse(op_exists('khr_character.inspect_preview'))

    def test_prediction_agrees_with_preview_counts(self):
        rich_scene()
        bpy.context.scene.khr_character.expressions['smile'].shape_key_weights[0].key_name = 'nope'
        p = inspect.predict(bpy.context.scene)
        self.assertTrue(p['designation']['listed'])
        self.assertFalse(p['designation']['required'])
        self.assertEqual([x['name'] for x in p['expressions']], ['blink', 'lookUp', 'smile'])
        self.assertEqual(p['expressions'][0]['kinds'], ['morphtarget'])
        self.assertEqual(p['expressions'][0]['T'], 1.0)
        self.assertEqual(p['expressions'][2]['problems'], ['shape key "nope" is on no mesh'])
        self.assertEqual(sum(len(s['roles']) for s in p['skeletons']), 52)
        self.assertEqual(p['skeletons'][0]['vocabulary'], 55)
        self.assertEqual([r['poseType'] for r in p['referencePoses']], ['t_pose'])
        self.assertEqual([h['displayName'] for h in p['cameraHints']], ['full_body', 'Close-up'])
        self.assertEqual(len(p['lookAtMarkers']), 1)
        self.assertEqual(len(p['nodeVisibilityHints']), 1)
        self.assertEqual(len(p['primitiveVisibilityHints']), 1)
        self.assertEqual(p['mappings'][0]['inputs'], 1)

        prefs().khr_character_debug_ui = True
        bpy.context.window_manager.operator_properties_last('export_scene.gltf').export_cameras = True
        bpy.context.scene.khr_character.expressions['smile'].shape_key_weights[0].key_name = 'smile'
        self.assertEqual(bpy.ops.khr_character.inspect_preview(), {'FINISHED'})
        w = inspect.preview(bpy.context.scene)
        s = w['summary']
        self.assertEqual(s['file']['state'], 'written')
        self.assertRegex(w['time'], r'^\d\d:\d\d$')
        p = inspect.predict(bpy.context.scene)
        self.assertEqual(s['expressions']['count'], len(p['expressions']))
        self.assertEqual(sum(len(x['roles']) for x in s['skeletonMappings']['items']),
                         sum(len(x['roles']) for x in p['skeletons']))
        self.assertEqual(len(s['referencePoses']['items']), len(p['referencePoses']))
        self.assertEqual([h['displayName'] for h in s['cameraHints']['items']],
                         [h['displayName'] for h in p['cameraHints']])
        self.assertFalse(os.path.exists(w['path']))

    def test_preview_leaves_export_settings_and_undo_alone(self):
        rich_scene()
        prefs().khr_character_debug_ui = True
        scene = bpy.context.scene
        scene['glTF2ExportSettings'] = {'export_format': 'GLTF_SEPARATE', 'export_cameras': True}
        last = bpy.context.window_manager.operator_properties_last('export_scene.gltf')
        last.export_format, last.export_khr_character, last.export_khr_report = 'GLTF_SEPARATE', False, False
        last.export_khr_strict, last.filepath = True, 'user.gltf'
        before = {k: getattr(last, k) for k in ('export_format', 'export_khr_character', 'export_khr_report',
                                                'export_khr_strict', 'filepath')}
        ob = bpy.data.objects['Face']
        bpy.ops.ed.undo_push(message='before move')
        ob.location.x = 5.0
        bpy.ops.ed.undo_push(message='move')
        frame = scene.frame_current
        self.assertEqual(bpy.ops.khr_character.inspect_preview(), {'FINISHED'})
        self.assertEqual(scene['glTF2ExportSettings'].to_dict(),
                         {'export_format': 'GLTF_SEPARATE', 'export_cameras': True})
        last = bpy.context.window_manager.operator_properties_last('export_scene.gltf')
        self.assertEqual({k: getattr(last, k) for k in before}, before)
        self.assertEqual(scene.frame_current, frame)
        self.assertEqual(bpy.ops.ed.undo(), {'FINISHED'})
        self.assertEqual(bpy.data.objects['Face'].location.x, 0.0)

    def test_panels_draw_predicted_then_written(self):
        rich_scene()
        prefs().khr_character_debug_ui = True
        texts = draw_all(self, bpy.context)
        for word in ('BLENDER', 'FILE (predicted)', 'POLICY', 'Run Preview Export', 'listing-only'):
            self.assertIn(word, texts)
        self.assertIn('#0 blink', texts)
        self.assertIn('S40', ' '.join(texts))
        bpy.ops.khr_character.inspect_preview()
        texts = draw_all(self, bpy.context)
        self.assertTrue(any(re.match(r'^FILE \(written \d\d:\d\d\)$', t) for t in texts), texts[:20])

    def test_hints_warn_when_the_next_export_skips_cameras(self):
        rich_scene()
        prefs().khr_character_debug_ui = True
        bpy.context.window_manager.operator_properties_last('export_scene.gltf').export_cameras = False
        self.assertIn('Cameras are off in your export settings: camera hints will not be written',
                      draw_all(self, bpy.context))
        bpy.context.window_manager.operator_properties_last('export_scene.gltf').export_cameras = True
        self.assertNotIn('Cameras are off in your export settings: camera hints will not be written',
                         draw_all(self, bpy.context))

    def test_preview_says_why_camera_hints_are_missing(self):
        rich_scene()
        prefs().khr_character_debug_ui = True
        note = 'Camera hints not written: cameras are off in the export settings'
        bpy.context.scene.pop('glTF2ExportSettings', None)
        last = bpy.context.window_manager.operator_properties_last('export_scene.gltf')
        last.export_cameras = False
        self.assertNotIn(note, draw_all(self, bpy.context))
        self.assertEqual(bpy.ops.khr_character.inspect_preview(), {'FINISHED'})
        self.assertEqual(inspect.preview(bpy.context.scene)['summary']['cameraHints']['items'], [])
        self.assertIn(note, draw_all(self, bpy.context))
        last.export_cameras = True
        self.assertIn(note, draw_all(self, bpy.context))
        self.assertEqual(bpy.ops.khr_character.inspect_preview(), {'FINISHED'})
        self.assertNotEqual(inspect.preview(bpy.context.scene)['summary']['cameraHints']['items'], [])
        self.assertNotIn(note, draw_all(self, bpy.context))

    def test_camera_hint_added_after_the_preview_is_not_blamed_on_the_setting(self):
        rich_scene()
        prefs().khr_character_debug_ui = True
        note = 'Camera hints not written: cameras are off in the export settings'
        cams = [ob for ob in bpy.context.scene.objects if ob.khr_hints.camera.enabled]
        self.assertTrue(cams)
        for ob in cams:
            ob.khr_hints.camera.enabled = False
        bpy.context.scene.pop('glTF2ExportSettings', None)
        bpy.context.window_manager.operator_properties_last('export_scene.gltf').export_cameras = False
        self.assertEqual(bpy.ops.khr_character.inspect_preview(), {'FINISHED'})
        cams[0].khr_hints.camera.enabled = True
        self.assertNotIn(note, draw_all(self, bpy.context))

    def test_saved_settings_without_cameras_still_explain_missing_hints(self):
        rich_scene()
        prefs().khr_character_debug_ui = True
        note = 'Camera hints not written: cameras are off in the export settings'
        bpy.context.window_manager.operator_properties_last('export_scene.gltf').export_cameras = True
        bpy.context.scene['glTF2ExportSettings'] = {'export_yup': True}
        self.assertEqual(bpy.ops.khr_character.inspect_preview(), {'FINISHED'})
        self.assertEqual(inspect.preview(bpy.context.scene)['summary']['cameraHints']['items'], [])
        self.assertIn(note, draw_all(self, bpy.context))

    def test_dropped_role_is_a_blender_warning_not_red(self):
        rig = rich_scene()
        prefs().khr_character_debug_ui = True
        rig.khr_skeleton_mapping.sets[0].entries[0].role = 'notARole'
        texts = draw_all(self, bpy.context)
        self.assertIn('notARole: not in vrm1_humanoid → dropped by the exporter (SK:59)', texts)
        self.assertNotIn('<ALERT>', texts)
        self.assertIn('Entry → animation; identity is the index (EX:106)', texts)

    def test_prediction_is_cached_until_the_scene_changes(self):
        rich_scene()
        prefs().khr_character_debug_ui = True
        calls = []
        predict = inspect.predict

        def counting(scene):
            calls.append(scene.name)
            return predict(scene)
        inspect.predict = counting
        try:
            inspect.invalidate()
            first = inspect.cached(bpy.context.scene)
            self.assertIs(inspect.cached(bpy.context.scene), first)
            self.assertEqual(len(calls), 1)
            draw_all(self, bpy.context, invalidate=False)  # one sidebar redraw: one prediction
            self.assertEqual(len(calls), 2)
            bpy.context.scene.khr_character.expressions['blink'].name = 'blinkRenamed'
            texts = draw_all(self, bpy.context, invalidate=False)
            self.assertIn('#0 blinkRenamed', texts)
            self.assertEqual(len(calls), 3)
        finally:
            inspect.predict = predict

    def test_preview_operator_never_pushes_undo(self):
        prefs().khr_character_debug_ui = True
        self.assertNotIn('UNDO', bpy.types.KHR_CHARACTER_OT_inspect_preview.bl_options)
        self.assertNotIn('UNDO', bpy.types.EXPORT_SCENE_OT_gltf.bl_options)

    def test_preview_restores_mode_and_frame(self):
        rig = rich_scene()
        prefs().khr_character_debug_ui = True
        scene = bpy.context.scene
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode='POSE')
        scene.frame_set(7)
        self.assertEqual(bpy.ops.khr_character.inspect_preview(), {'FINISHED'})
        self.assertEqual((rig.mode, scene.frame_current), ('POSE', 7))
        run = inspect._run_export
        made = []
        mkdtemp = inspect.tempfile.mkdtemp

        def recording(**kwargs):
            made.append(mkdtemp(**kwargs))
            return made[-1]

        def dying(path, kwargs):
            bpy.ops.object.mode_set(mode='OBJECT')
            scene.frame_set(0)
            open(path, 'wb').close()
            raise RuntimeError('injected export failure')
        inspect._run_export, inspect.tempfile.mkdtemp = dying, recording
        try:  # an operator that reports an error raises RuntimeError when called from Python
            with self.assertRaisesRegex(RuntimeError, 'injected export failure'):
                bpy.ops.khr_character.inspect_preview()
        finally:
            inspect._run_export, inspect.tempfile.mkdtemp = run, mkdtemp
        self.assertEqual((rig.mode, scene.frame_current), ('POSE', 7))
        self.assertIn('injected export failure', inspect.last_error())
        self.assertEqual(len(made), 1)
        self.assertFalse(os.path.exists(made[0]))
        bpy.ops.object.mode_set(mode='OBJECT')

    def test_preview_surfaces_a_report_failure(self):
        from io_scene_gltf2.blender.exp.khr_character.debug import report
        face_scene()
        prefs().khr_character_debug_ui = True
        write = report.write

        def broken(*_args):
            raise OSError('disk full')
        report.write = broken
        try:
            with self.assertRaisesRegex(RuntimeError, 'disk full'):
                bpy.ops.khr_character.inspect_preview()
        finally:
            report.write = write
        self.assertIn('OSError: disk full', inspect.last_error())
        self.assertIsNone(inspect.preview(bpy.context.scene))

    def test_stale_saved_setting_is_dropped_alone(self):
        rich_scene()
        prefs().khr_character_debug_ui = True
        bpy.context.scene['glTF2ExportSettings'] = {'export_cameras': True, 'export_image_format': 'NO_SUCH_FORMAT'}
        kwargs, dropped = inspect._export_kwargs(bpy.context)
        self.assertEqual(dropped, ['export_image_format'])
        self.assertTrue(kwargs['export_cameras'])
        self.assertEqual(bpy.ops.khr_character.inspect_preview(), {'FINISHED'})
        self.assertEqual(len(inspect.preview(bpy.context.scene)['summary']['cameraHints']['items']), 2)

    def test_addon_disable_and_enable(self):
        import addon_utils
        from io_scene_gltf2.blender.exp.khr_character.debug import overlay
        prefs().khr_character_debug_ui = True
        bpy.context.window_manager.khr_debug.overlay = True
        addon_utils.disable('io_scene_gltf2', default_set=True)
        try:
            self.assertFalse([n for n in dir(bpy.types) if n.startswith('KHR_PT_inspect')])
            self.assertFalse(hasattr(bpy.types.WindowManager, 'khr_debug'))
            self.assertEqual(overlay.handlers(), [])
            names = [f.__name__ for f in bpy.app.handlers.load_post]
            self.assertNotIn('on_load', names)
            self.assertNotIn('_forget_previews', names)
        finally:
            addon_utils.enable('io_scene_gltf2', default_set=True)
        prefs().khr_character_debug_ui = True
        self.assertTrue(hasattr(bpy.types, 'KHR_PT_inspect'))
        self.assertFalse(bpy.context.window_manager.khr_debug.overlay)

    def test_narrow_sidebar_stacks_columns_and_wraps_text(self):
        rich_scene()
        prefs().khr_character_debug_ui = True
        inspect.LAYOUT_OVERRIDE.update(chars=42, wide=False)
        try:
            texts = draw_all(self, bpy.context)
        finally:
            inspect.LAYOUT_OVERRIDE.clear()
        self.assertIn('Marks the file as a character: a listing,', texts)
        self.assertIn('never an object (CH:37)', texts)
        policy = [t for t in texts if 'aspect-ratio handling' in t or t.startswith("S40: a hint camera's")]
        self.assertTrue(policy)
        self.assertTrue(all(len(t) <= 42 for t in policy), policy)
        self.assertNotIn('FILE (predicted)', texts[texts.index('Marks the file as a character: a listing,'):])
        self.assertIn('FILE (pred.)', texts[texts.index('Marks the file as a character: a listing,'):])
        wide = draw_all(self, bpy.context)
        self.assertIn('Marks the file as a character: a listing, never an object (CH:37)', wide)

    def test_policy_checks_use_the_policy_icon(self):
        from test_hints import hint_scene
        hint_scene(resolution=(1600, 900), source_aspect=1.0)
        prefs().khr_character_debug_ui = True
        bpy.context.window_manager.operator_properties_last('export_scene.gltf').export_cameras = True
        self.assertEqual(bpy.ops.khr_character.inspect_preview(), {'FINISHED'})
        ICON_LOG.clear()
        draw_all(self, bpy.context)
        aspect = [icon for text, icon in ICON_LOG if text.startswith('hint-aspect: hint camera')]
        self.assertTrue(aspect)
        self.assertEqual(set(aspect), {'PREFERENCES'})

    def test_width_measure_follows_the_region_and_ui_scale(self):
        def ctx(width, scale):
            return types.SimpleNamespace(region=types.SimpleNamespace(width=width), preferences=types.SimpleNamespace(
                system=types.SimpleNamespace(ui_scale=scale)))
        inspect._measure(ctx(300, 1.0))
        narrow = dict(inspect._LAYOUT)
        self.assertFalse(narrow['wide'])
        inspect._measure(ctx(600, 2.0))
        self.assertEqual(inspect._LAYOUT, narrow)
        inspect._measure(ctx(900, 1.0))
        self.assertTrue(inspect._LAYOUT['wide'])
        inspect._measure(ctx(300, 0.0))
        self.assertFalse(inspect._LAYOUT['wide'])
        inspect._measure(types.SimpleNamespace(region=None))
        self.assertTrue(inspect._LAYOUT['wide'])

    def test_preview_reports_a_failed_restore_with_the_original_error(self):
        rig = rich_scene()
        prefs().khr_character_debug_ui = True
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode='POSE')
        run, restore = inspect._run_export, inspect._restore_mode

        def dying(path, kwargs):
            bpy.ops.object.mode_set(mode='OBJECT')
            raise RuntimeError('injected export failure')

        def stuck(context, active, mode):
            raise RuntimeError('mode change refused')
        inspect._run_export, inspect._restore_mode = dying, stuck
        try:
            with self.assertRaisesRegex(RuntimeError, 'injected export failure'):
                bpy.ops.khr_character.inspect_preview()
        finally:
            inspect._run_export, inspect._restore_mode = run, restore
        self.assertIn('injected export failure', inspect.last_error())
        self.assertIn('mode change refused', inspect.last_error())

    def test_panels_draw_empty_scene_with_next_steps(self):
        prefs().khr_character_debug_ui = True
        texts = ' '.join(draw_all(self, bpy.context))
        self.assertIn('No expressions yet', texts)
        self.assertIn('No skeleton mapping yet', texts)

    def test_preview_matches_reference_summary(self):
        face_scene()
        prefs().khr_character_debug_ui = True
        bpy.ops.khr_character.inspect_preview()
        w = inspect.preview(bpy.context.scene)
        self.assertEqual(w['summary']['tool'], 'blender')
        self.assertEqual(set(x1_summary.summary({}).keys()) - set(w['summary'].keys()), set())


if __name__ == '__main__':
    unittest.main()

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


# BL-3: viewport overlay. Registration and the overlay items (labels, lines, predicted projection) are tested
# headless; the gpu/blf drawing itself needs a window and is not exercised here.

import math
import types
import unittest

import bpy

import khr_test_utils as u
from test_debug_inspect import Layout, prefs, rich_scene
from io_scene_gltf2.blender.exp.khr_character.debug import inspect, khr_debug_style as style, overlay


def items(kind=None):
    out = overlay.collect(bpy.context)
    return [x for x in out if kind is None or x['kind'] == kind]


class Overlay(unittest.TestCase):
    def setUp(self):
        u.clear_scene()
        prefs().khr_character_debug_ui = True

    def tearDown(self):
        prefs().khr_character_debug_ui = False

    def test_handler_registers_and_unregisters_cleanly(self):
        wm = bpy.context.window_manager
        self.assertFalse(wm.khr_debug.overlay)
        self.assertEqual(overlay.handlers(), [])
        wm.khr_debug.overlay = True
        self.assertEqual(len(overlay.handlers()), 2)
        wm.khr_debug.overlay = True
        self.assertEqual(len(overlay.handlers()), 2)
        wm.khr_debug.overlay = False
        self.assertEqual(overlay.handlers(), [])
        wm.khr_debug.overlay = True
        prefs().khr_character_debug_ui = False
        self.assertEqual(overlay.handlers(), [])
        self.assertFalse(hasattr(bpy.types.WindowManager, 'khr_debug'))
        prefs().khr_character_debug_ui = True
        self.assertFalse(bpy.context.window_manager.khr_debug.overlay)
        self.assertEqual(overlay.handlers(), [])

    def test_header_popover_registers_and_unregisters(self):
        header = bpy.types.VIEW3D_HT_header
        self.assertIn(overlay.draw_header_button, header._dyn_ui_initialize())
        popover = bpy.types.KHR_PT_overlay_popover
        self.assertEqual((popover.bl_space_type, popover.bl_region_type), ('VIEW_3D', 'HEADER'))
        texts, errors = [], []
        overlay.draw_header_button(types.SimpleNamespace(layout=Layout(texts, errors)), bpy.context)
        popover.draw(types.SimpleNamespace(layout=Layout(texts, errors)), bpy.context)
        self.assertEqual(errors, [])
        self.assertIn('KHR', texts)
        prefs().khr_character_debug_ui = False
        self.assertNotIn(overlay.draw_header_button, header._dyn_ui_initialize())
        self.assertFalse(hasattr(bpy.types, 'KHR_PT_overlay_popover'))

    def test_labels_never_overlap(self):
        def overlaps(a, b):
            return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]
        hint = [{'x': 100, 'y': 100, 'text': 'portrait · portrait', 'kind': 'hint-label'},
                {'x': 100, 'y': 100, 'text': 'BLENDER lens 50 mm', 'kind': 'blender-camera'}]
        fingers = [{'x': 300 + i, 'y': 300 + i, 'text': 'leftIndexProximal', 'kind': 'role'} for i in range(15)]
        placed = overlay.layout_labels(hint + fingers, size=11, scale=1.0)
        texts = [e['text'] for _r, e in placed]
        self.assertIn('portrait · portrait', texts)
        self.assertIn('BLENDER lens 50 mm', texts)
        self.assertEqual(texts.count('leftIndexProximal'), 1)
        rects = [r for r, _e in placed]
        for i, a in enumerate(rects):
            for b in rects[i + 1:]:
                self.assertFalse(overlaps(a, b), (a, b))

    def test_warning_role_survives_crowded_neighbours(self):
        plain = [{'x': 200 + i, 'y': 200, 'text': 'leftRingProximal', 'kind': 'role', 'cls': 'file'}
                 for i in range(8)]
        warn = {'x': 204, 'y': 200, 'text': 'notARole ⚠ dropped (SK:59)', 'kind': 'role', 'cls': 'warning'}
        placed = [e for _r, e in overlay.layout_labels(plain + [warn], size=11, scale=1.0)]
        self.assertIn(warn, placed)

    def test_every_role_keeps_a_dot(self):
        roles = [{'x': 50 + i, 'y': 50, 'text': 'r{}'.format(i), 'kind': 'role', 'cls': 'file'} for i in range(10)]
        labels = overlay.layout_labels(roles + [{'x': 5, 'y': 5, 'text': 'look-at', 'kind': 'lookat',
                                                 'cls': 'file'}], size=11, scale=1.0)
        self.assertLess(len([e for _r, e in labels if e['kind'] == 'role']), 10)
        dots = overlay.role_dots(roles + [{'x': 5, 'y': 5, 'text': 'look-at', 'kind': 'lookat', 'cls': 'file'}])
        self.assertEqual(sorted((x, y) for x, y, _cls in dots), sorted((e['x'], e['y']) for e in roles))

    def test_declutter_is_roughly_linear(self):
        n = 1000
        spread = [{'x': (i % 40) * 120, 'y': (i // 40) * 30, 'text': 'role{:04d}'.format(i), 'kind': 'role',
                   'cls': 'file'} for i in range(n)]
        stats = {}
        placed = overlay.layout_labels(spread, size=11, scale=1.0, stats=stats)
        self.assertEqual(len(placed), n)
        self.assertLess(stats['comparisons'], 20 * n)

    def test_draw_callbacks_return_without_a_region(self):
        overlay.draw_view()
        overlay.draw_pixel()

    def test_draw_callbacks_return_when_the_overlay_is_off(self):
        rich_scene()
        context = types.SimpleNamespace(window_manager=bpy.context.window_manager, region=object(),
                                        region_data=object(), scene=bpy.context.scene,
                                        preferences=bpy.context.preferences)
        collect = overlay.collect

        def fail(_context):
            raise AssertionError('collect() called while the overlay is off')
        overlay.collect = fail
        try:
            self.assertFalse(bpy.context.window_manager.khr_debug.overlay)
            overlay.draw_view(context)
            overlay.draw_pixel(context)
        finally:
            overlay.collect = collect

    def test_handlers_resync_after_file_load(self):
        wm = bpy.context.window_manager
        self.assertIn(overlay.on_load, bpy.app.handlers.load_post)
        wm.khr_debug.overlay = True
        overlay._disable()
        overlay.on_load(None)
        self.assertEqual(len(overlay.handlers()), 2)
        wm.khr_debug.overlay = False
        overlay._enable()
        overlay.on_load(None)
        self.assertEqual(overlay.handlers(), [])
        prefs().khr_character_debug_ui = False
        self.assertNotIn(overlay.on_load, bpy.app.handlers.load_post)

    def test_line_and_text_colours_share_the_srgb_convention(self):
        for cls in ('file', 'derived', 'policy', 'violation', 'warning', 'specCalc'):
            self.assertEqual(overlay.line_colour(cls), style.srgb(style.CLASSES[cls]['fill'], 0.95))
            self.assertEqual(overlay.text_colour(cls), style.srgb(style.CLASSES[cls]['text']))
        self.assertEqual(overlay.label_backing(), style.srgb(style.PANEL['background'], 0.8))

    def test_pano_camera_has_no_projection(self):
        rich_scene()
        cam = bpy.data.objects['full_body']
        cam.data.type = 'PANO'
        self.assertIsNone(overlay.predicted_projection(cam, bpy.context.scene))
        frusta = {x['object'] for x in items('projection')}
        self.assertNotIn('full_body', frusta)
        self.assertIn('portrait', frusta)
        label = next(x for x in items('hint-label') if x['object'] == 'full_body')
        self.assertEqual(label['text'], 'full_body · full_body')
        self.assertIsNone(next(c for c in inspect.predict(bpy.context.scene)['cameraHints']
                               if c['object'] == 'full_body')['projection'])

    def test_projection_stays_predicted_after_a_preview(self):
        rich_scene()
        bpy.context.window_manager.operator_properties_last('export_scene.gltf').export_cameras = True
        self.assertEqual(bpy.ops.khr_character.inspect_preview(), {'FINISHED'})
        for x in items('projection'):
            self.assertTrue(x['dashed'])
            self.assertTrue(x['text'].startswith('FILE (predicted)'), x['text'])

    def test_role_labels_on_bones(self):
        rig = rich_scene()
        roles = items('role')
        self.assertEqual(len(roles), 52)
        hips = next(x for x in roles if x['text'] == 'hips')
        self.assertEqual(hips['cls'], 'file')
        bone = rig.pose.bones[rig.khr_skeleton_mapping.sets[0].entries[0].bone]
        self.assertLess((hips['pos'] - rig.matrix_world @ bone.head).length, 1e-6)
        rig.khr_skeleton_mapping.sets[0].entries[0].role = 'notARole'
        bad = next(x for x in items('role') if x['text'].startswith('notARole'))
        self.assertEqual(bad['cls'], 'warning')
        self.assertIn('SK:59', bad['text'])
        self.assertIn('⚠', bad['text'])
        bpy.context.window_manager.khr_debug.roles = False
        self.assertEqual(items('role'), [])

    def test_camera_hint_labels_subject_line_and_star(self):
        rich_scene()
        portrait = bpy.data.objects['portrait']
        bpy.data.objects['full_body'].khr_hints.camera.role = 'default_view'
        labels = {x['object']: x for x in items('hint-label')}
        self.assertEqual(labels['portrait']['text'], 'Close-up · portrait')
        self.assertEqual(labels['portrait']['cls'], 'file')
        star = items('default-star')
        self.assertEqual(len(star), 1)
        self.assertEqual(star[0]['object'], 'full_body')
        self.assertIn('SHOULD; automatic choice only', star[0]['text'])
        subject = items('subject')
        self.assertEqual(len(subject), 1)
        a, b = subject[0]['lines'][0]
        self.assertLess((a - portrait.matrix_world.translation).length, 1e-6)
        self.assertLess((b - bpy.data.objects['EyeTarget'].matrix_world.translation).length, 1e-6)
        self.assertIn('does not orient the camera (CAM:72)', subject[0]['text'])
        blender = {x['object']: x for x in items('blender-camera')}
        self.assertTrue(blender['full_body']['text'].startswith('BLENDER'))
        self.assertIn('lens', blender['full_body']['text'])
        self.assertIn('ortho scale', blender['portrait']['text'])
        self.assertEqual(blender['full_body']['cls'], 'derived')
        bpy.context.window_manager.khr_debug.hints = False
        self.assertEqual(items('hint-label') + items('subject') + items('default-star'), [])

    def test_lookat_crosshair(self):
        rich_scene()
        look = items('lookat')
        self.assertEqual(len(look), 1)
        self.assertLess((look[0]['pos'] - bpy.data.objects['EyeTarget'].matrix_world.translation).length, 1e-6)
        self.assertIn('no gaze implied', look[0]['caption'])
        self.assertEqual(len(look[0]['lines']), 3)

    def test_predicted_projection_matches_the_exported_camera(self):
        rich_scene()
        bpy.context.scene.render.resolution_x = 1600
        bpy.context.scene.render.resolution_y = 900
        for ob in bpy.data.objects:
            if ob.type == 'CAMERA':
                ob.khr_hints.camera.source_aspect = 0.0
        g = u.Glb(u.export('overlay_cameras', export_khr_character=True, export_cameras=True))
        cams = {}
        for n in g.json['nodes']:
            h = n.get('extensions', {}).get('KHR_node_camera_hint')
            if h is not None:
                cams[n['name']] = g.json['cameras'][h['camera']]
        frusta = {x['object']: x for x in items('projection')}
        for name, cam in cams.items():
            with self.subTest(camera=name):
                p = frusta[name]['projection']
                self.assertEqual(p['type'], cam['type'])
                for k, v in cam[cam['type']].items():
                    self.assertAlmostEqual(p[k], v, places=5, msg=k)
                self.assertEqual(frusta[name]['cls'], 'file')
                self.assertTrue(frusta[name]['dashed'])
        persp = frusta['full_body']
        m = bpy.data.objects['full_body'].matrix_world
        apex = m.translation
        corners = [m.inverted() @ b for a, b in persp['lines'] if (a - apex).length < 1e-6]
        self.assertEqual(len(corners), 4)
        for c in corners:
            c.x = 0.0  # angle in the camera's YZ plane
        corners.sort(key=lambda c: c.y)
        self.assertAlmostEqual(corners[0].angle(corners[-1]), persp['projection']['yfov'], places=4)
        self.assertIn('FILE (predicted)', persp['text'])
        self.assertIn('{:.1f}°'.format(math.degrees(persp['projection']['yfov'])), persp['text'])


if __name__ == '__main__':
    unittest.main()

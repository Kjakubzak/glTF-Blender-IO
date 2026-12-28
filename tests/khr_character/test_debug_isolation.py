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


# The debug mode is one subpackage (blender/exp/khr_character/debug) that the exporter reaches only through
# ExportContext.event() and a lazy import when export_khr_report is on. With the report and the debug UI off
# nothing from it is imported or registered, and the exported bytes do not depend on it.

import os
import sys
import unittest

import bpy

import khr_test_utils as u
from test_debug_report import face_scene
from io_scene_gltf2.blender.exp import khr_character as khr_exp

DEBUG = 'io_scene_gltf2.blender.exp.khr_character.debug'
PACKAGE = os.path.join(os.path.dirname(khr_exp.__file__), 'debug')
ADDON = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(khr_exp.__file__))))


class Isolation(unittest.TestCase):
    def setUp(self):
        u.clear_scene()

    def test_debug_code_lives_in_its_subpackage(self):
        for name in ('__init__.py', 'README.md', 'debug-tokens.json', 'khr-character-semantics-1.schema.json',
                     'khr_debug_style.py', 'summary.py', 'policy.py', 'report.py'):
            self.assertTrue(os.path.isfile(os.path.join(PACKAGE, name)), name)
        for old in ('blender/com/khr_character/x1_summary.py', 'blender/com/khr_character/khr_debug_style.py',
                    'blender/com/khr_character/debug-tokens.json', 'blender/exp/khr_character/report.py',
                    'blender/exp/khr_character/policy.py'):
            self.assertFalse(os.path.exists(os.path.join(ADDON, *old.split('/'))), old)

    def test_off_imports_nothing_and_output_is_byte_identical(self):
        face_scene()
        saved = {k: m for k, m in sys.modules.items() if k == DEBUG or k.startswith(DEBUG + '.')}
        for k in saved:
            del sys.modules[k]
        try:
            off = u.Glb(u.export('isolation_off', export_khr_character=True, export_cameras=True))
            self.assertEqual([k for k in sys.modules if k == DEBUG or k.startswith(DEBUG + '.')], [])
        finally:
            sys.modules.update(saved)
        self.assertFalse(hasattr(bpy.types.WindowManager, 'khr_debug'))
        self.assertFalse([n for n in dir(bpy.types) if n.startswith('KHR_PT_inspect')])
        on = u.Glb(u.export('isolation_on', export_khr_character=True, export_cameras=True, export_khr_report=True))
        self.assertEqual(off.bytes, on.bytes)
        self.assertTrue(os.path.exists(os.path.join(u.TMP, 'isolation_on.khr_report.json')))
        self.assertFalse(os.path.exists(os.path.join(u.TMP, 'isolation_off.khr_report.json')))


if __name__ == '__main__':
    unittest.main()

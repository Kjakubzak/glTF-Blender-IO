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

# Runs the KHR_character unit tests inside Blender against this checkout's add-on:
#   blender -b --factory-startup --python tests/khr_character/run_tests.py
# (an "--addons io_scene_gltf2" argument is harmless). The checkout's addons/ directory goes first on sys.path,
# any other io_scene_gltf2 (such as the one bundled with Blender) is disabled and unloaded, and the checkout's
# add-on is enabled; the run fails if the loaded package is not the checkout's.
# Exit status 0 only if every test passes.

import os
import sys
import unittest

import addon_utils

PKG = 'io_scene_gltf2'
here = os.path.dirname(os.path.abspath(__file__))
addons = os.path.realpath(os.path.join(here, '..', '..', 'addons'))

addon_utils.disable(PKG, default_set=True)
for name in [m for m in sys.modules if m == PKG or m.startswith(PKG + '.')]:
    del sys.modules[name]
while addons in sys.path:
    sys.path.remove(addons)
sys.path.insert(0, addons)
addon_utils.enable(PKG, default_set=True, handle_error=None)
loaded = os.path.realpath(sys.modules[PKG].__file__) if PKG in sys.modules else ''
if not loaded.startswith(addons + os.sep):
    print('run_tests: {} was loaded from {!r}, not from this checkout ({})'.format(PKG, loaded, addons))
    sys.exit(2)

sys.path.insert(0, here)
suite = unittest.defaultTestLoader.discover(here, pattern='test_*.py')
result = unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)

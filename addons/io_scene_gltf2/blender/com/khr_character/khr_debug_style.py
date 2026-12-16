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


# The shared KHR_character debug vocabulary (debug-tokens.json, vendored verbatim beside this file) for the
# Blender debug views: badge words, colours as sRGB hex for HTML and as linear floats for gpu drawing.

import json
import os

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'debug-tokens.json'), encoding='utf-8') as f:
    TOKENS = json.load(f)

VERSION = TOKENS['version']
SPEC_REVISION = TOKENS['specRevision']
TOOL = 'blender'
CLASSES = TOKENS['classes']
PANEL = TOKENS['panel']

# Short citation keys of the plan (KEY:line at specRevision)
SPEC_KEYS = {
    'KHR_character': 'CH',
    'KHR_character_expression': 'EX',
    'KHR_character_expression_morphtarget': 'MT',
    'KHR_character_expression_joint': 'JT',
    'KHR_character_expression_texture_transform': 'TT',
    'KHR_character_expression_suppression': 'SU',
    'KHR_character_expression_mapping': 'MP',
    'KHR_character_skeleton_mapping': 'SK',
    'KHR_character_reference_pose': 'RP',
    'KHR_node_camera_hint': 'CAM',
    'KHR_node_lookat_target': 'LA',
    'KHR_node_visibility_hint': 'NVH',
    'KHR_mesh_primitive_visibility_hint': 'PVH',
}


def short_ref(spec_ref):
    """'KHR_node_camera_hint:31' -> 'CAM:31'."""
    name, _, line = spec_ref.rpartition(':')
    return '{}:{}'.format(SPEC_KEYS.get(name, name), line)


def badge(cls, tool=TOOL):
    """Badge word of a token class; tool-made and tool-warning classes take the tool tag."""
    word = CLASSES[cls]['badge']
    return TOKENS['toolTags'][tool] if word == '{TOOL}' else word


def legend(cls, tool=TOOL):
    if cls == 'derived':
        return TOKENS['toolLegends'][tool]
    if cls == 'policy':
        return TOKENS['policyLegends'][tool]
    return CLASSES[cls]['legend'].replace('{tool}', 'Blender').replace('{ref}', 'the cited spec line')


def srgb(hex_colour, alpha=1.0):
    h = hex_colour.lstrip('#')
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)) + (alpha,)


def _to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def linear(hex_colour, alpha=1.0):
    """Linear 0-1 RGBA from an sRGB hex colour (IEC 61966-2-1)."""
    r, g, b, _a = srgb(hex_colour)
    return (_to_linear(r), _to_linear(g), _to_linear(b), alpha)

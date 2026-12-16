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


# BL-6: the rules this exporter applies that the spec does not require (class POLICY). Each row names the
# module that applies it and the spec line that leaves the choice open; applies(scene) says whether the
# current scene is affected (None: the rule belongs to an authoring operator, not to export).

import bpy

from ....com import khr_character as khr


def _hint_cameras():
    return [ob for ob in bpy.data.objects if ob.type == 'CAMERA' and ob.khr_hints.camera.enabled]


def _custom_roles():
    from ..hints import STANDARD_CAMERA_ROLES, VENDOR_VALUE
    return [ob for ob in _hint_cameras() if ob.khr_hints.camera.role.strip() not in STANDARD_CAMERA_ROLES
            and not VENDOR_VALUE.match(ob.khr_hints.camera.role.strip())]


def _duplicate_pose_types():
    from ..reference_pose import flagged_actions
    labels = list(flagged_actions().values())
    return len(labels) != len(set(labels))


def _shape_key_expressions(scene):
    return any(e.source == 'SHAPE_KEYS' for e in scene.khr_character.expressions)


def _ordering(scene):
    from ..reference_pose import flagged_actions
    return bool(len(scene.khr_character.expressions)) or bool(flagged_actions())


def _primitive_hints():
    return any(m.khr_primitive_hint.enabled for m in bpy.data.materials)


def _humanoid_sets():
    return any(s.set_id == 'vrm1_humanoid' for ob in bpy.data.objects if ob.type == 'ARMATURE'
               for s in ob.khr_skeleton_mapping.sets)


POLICIES = (
    ('khr-character-never-required', 'KHR_character is never written to extensionsRequired', 'marker.py',
     khr.KHR_CHARACTER + ':37', 'MAY be required; guidance against it at CH:171', lambda scene: True),
    ('hint-aspect-s40', 'S40: a hint camera\'s source aspect equals the render aspect, and all hints share one',
     'hints.py', khr.CAMERA_HINT + ':131', 'aspect-ratio handling is host-defined',
     lambda scene: any(ob.khr_hints.camera.source_aspect > 0.0 for ob in _hint_cameras())),
    ('custom-camera-role-warning', 'A camera role that is neither standard nor vendor-qualified is a warning',
     'hints.py', khr.CAMERA_HINT + ':113', 'custom roles are allowed; hosts may ignore unrecognized ones',
     lambda scene: bool(_custom_roles())),
    ('duplicate-pose-type', 'Two reference poses with one poseType on one skeleton are an export error',
     'reference_pose.py', khr.REFERENCE_POSE + ':93', 'multiple tagged animations may use the same label',
     lambda scene: _duplicate_pose_types()),
    ('shape-key-duration', 'Shape-key expressions get T = 1 s; t = 0 holds the initial weights', 'expression.py',
     khr.EXPRESSION + ':189', 'any T; t = 0 SHOULD be the authored initial state', _shape_key_expressions),
    ('animation-order', 'Expression animations follow the other clips; reference poses come last',
     'expression.py, reference_pose.py', khr.EXPRESSION + ':117', 'order is not specified; indices are authoritative',
     _ordering),
    ('default-camera-hints', 'Add Default Camera Hints assumes a character facing -Y: full_body and portrait, '
     'square render', 'ui.py', khr.CAMERA_HINT + ':25', 'no framing is defined', lambda scene: None),
    ('hints-from-cameras', 'Hints from Cameras: role from the camera name, else default_view', 'ui.py', None,
     'not addressed by the spec', lambda scene: None),
    ('primitive-hint-by-material', 'A material hint applies to every primitive that uses the material',
     'hints.py', khr.PRIMITIVE_VISIBILITY_HINT + ':32', 'the hint is per primitive', lambda scene: _primitive_hints()),
    ('auto-map-all-or-nothing', 'Auto-Map assigns all vrm1_humanoid roles or none', 'ui.py',
     khr.SKELETON_MAPPING + ':45', 'mapping-set selection is host-defined', lambda scene: _humanoid_sets()),
)


def entries(scene):
    """X-1 policy entries (layer 'policy'); value is whether the rule affects this scene."""
    out = []
    for key, text, code, spec_ref, spec_text, applies in POLICIES:
        entry = {'layer': 'policy', 'tool': 'blender', 'key': key, 'text': text, 'value': applies(scene),
                 'code': code, 'specText': spec_text}
        if spec_ref:
            entry['specRef'] = spec_ref
        out.append(entry)
    return out

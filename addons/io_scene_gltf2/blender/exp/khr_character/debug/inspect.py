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


# BL-1 + BL-6: the "KHR Inspect" sidebar (3D Viewport > sidebar > KHR). Each section has three columns:
# BLENDER (authoring state), FILE (predicted from authoring data, or written by the last preview export) and
# POLICY (this exporter's choices). predict() is a cheap pass over the authoring data that keeps only what can
# be known before export; "Run Preview Export" writes a temporary file with the report on and reads it back,
# which makes the FILE column authoritative.

import json
import os
import shutil
import tempfile
import textwrap

import bpy

from ....com.data_path import get_sk_exported
from ....com.khr_character import automap
from .. import hints as hint_rules
from .. import reference_pose
from . import policy

CATEGORY = 'KHR'
SHAPE_KEY_DURATION = 1.0  # expression.DURATION
_PREVIEWS = {}  # scene name -> last preview export (not saved with the .blend)
_LIST_ROWS = {}  # scene name -> expression rows of the current redraw (the list draws one item per call)
# scene name -> predict() result for one redraw: KHR_PT_inspect (drawn before its sub-panels) drops it at the
# start of each sidebar redraw; Python edits to the authoring PropertyGroups do not tag the depsgraph, so a
# depsgraph handler alone would leave it stale.
_PREDICTIONS = {}


def invalidate(*_args):
    _PREDICTIONS.clear()
    _LIST_ROWS.clear()


def cached(scene):
    """predict(scene), computed once per redraw (panels and the overlay read it many times)."""
    if scene.name not in _PREDICTIONS:
        _PREDICTIONS[scene.name] = predict(scene)
    return _PREDICTIONS[scene.name]


def preview(scene):
    """The last preview export of a scene: {'time', 'path', 'summary', 'cameraHintsDropped'} (summary is the X-1
    report; cameraHintsDropped is whether it ran with cameras off while the scene had camera hints), or None."""
    return _PREVIEWS.get(scene.name)


def _hint_display(ob):
    h = ob.khr_hints.camera
    return h.label or ob.name or h.role


def predict(scene):
    """What the next export is expected to write, from authoring data only (counts and names; no traversal)."""
    sc = scene.khr_character
    objects = list(scene.objects)
    keys = {}
    for ob in objects:
        if ob.type == 'MESH' and ob.data.shape_keys is not None:
            for k in get_sk_exported(ob.data.shape_keys.key_blocks):
                keys.setdefault(k.name, []).append(ob.name)
    expressions, index = [], 0
    for e in sc.expressions:
        problems = []
        if e.source == 'SHAPE_KEYS':
            missing = [w.key_name for w in e.shape_key_weights if w.key_name not in keys]
            problems = ['shape key "{}" is on no mesh'.format(k) for k in missing]
            kinds = ['morphtarget'] if len(missing) < len(e.shape_key_weights) else []
            exported, t = bool(kinds), SHAPE_KEY_DURATION
        else:
            kinds, t = None, None  # joint and morph channels are decided while the action is sampled
            exported = e.action is not None
            if not exported:
                problems.append('no action')
        expressions.append({'index': index if exported else None, 'name': e.name, 'source': e.source,
                            'kinds': kinds, 'T': t, 'suppressions': len(e.suppressions), 'problems': problems})
        index += 1 if exported else 0
    exported_names = {x['name'] for x in expressions if x['index'] is not None}
    mappings = [{'set': s.set_id, 'inputs': len(s.entries),
                 'missing': sorted({src.expression for entry in s.entries for src in entry.sources
                                    if src.expression not in exported_names})} for s in sc.mapping_sets]
    vocab = automap.vocabulary()
    skeletons = []
    for ob in objects:
        if ob.type != 'ARMATURE':
            continue
        for s in ob.khr_skeleton_mapping.sets:
            known = vocab['parent'] if s.set_id == 'vrm1_humanoid' else None
            roles = []
            for entry in s.entries:
                bone = ob.data.bones.get(entry.bone)
                if known is not None and entry.role not in known:
                    status = 'unknown role'
                elif bone is None:
                    status = 'no such bone'
                else:
                    status = 'non-deform' if not bone.use_deform else 'ok'
                roles.append({'role': entry.role, 'bone': entry.bone, 'status': status})
            mapped = {r['role'] for r in roles}
            skeletons.append({'armature': ob.name, 'set': s.set_id, 'roles': roles,
                              'vocabulary': len(known) if known is not None else None,
                              'missingRequired': [r for r in vocab['required'] if r not in mapped]
                              if known is not None else []})
    order = reference_pose.POSE_ORDER
    poses = sorted(({'action': a, 'poseType': label} for a, label in reference_pose.flagged_actions().items()),
                   key=lambda p: (order.get(p['poseType'], 3), p['action']))
    render = hint_rules.render_aspect(scene)
    cams = []
    for ob in objects:
        h = ob.khr_hints.camera
        if ob.type != 'CAMERA' or not h.enabled:
            continue
        cams.append({'object': ob.name, 'role': h.role.strip(), 'label': h.label, 'displayName': _hint_display(ob),
                     'projection': {'ORTHO': 'orthographic', 'PERSP': 'perspective'}.get(ob.data.type),
                     'target': h.target.name if h.target else None,
                     'targetBone': h.target_bone if h.target and h.target.type == 'ARMATURE' else '',
                     'keepCore': h.keep_core_camera, 'sourceAspect': h.source_aspect,
                     'aspectOk': h.source_aspect <= 0.0 or abs(h.source_aspect - render) <= hint_rules.ASPECT_TOLERANCE,
                     'customRole': h.role.strip() not in hint_rules.STANDARD_CAMERA_ROLES
                     and not hint_rules.VENDOR_VALUE.match(h.role.strip())})
    looks = [{'object': ob.name, 'hint': ob.khr_hints.lookat.hint} for ob in objects if ob.khr_hints.lookat.enabled]
    nvh = [{'object': ob.name, 'roles': hint_rules._roles(ob.khr_hints.visibility.roles),
            'label': ob.khr_hints.visibility.label} for ob in objects if ob.khr_hints.visibility.enabled]
    pvh = [{'material': m.name, 'roles': hint_rules._roles(m.khr_primitive_hint.roles),
            'label': m.khr_primitive_hint.label,
            'meshes': sum(1 for ob in objects if ob.type == 'MESH' and m.name in ob.data.materials)}
           for m in bpy.data.materials if m.khr_primitive_hint.enabled]
    return {'designation': {'listed': True, 'required': False}, 'expressions': expressions, 'mappings': mappings,
            'skeletons': skeletons, 'referencePoses': poses, 'cameraHints': cams, 'lookAtMarkers': looks,
            'nodeVisibilityHints': nvh, 'primitiveVisibilityHints': pvh}


def _valid(p, value):
    if p.type == 'BOOLEAN':
        return isinstance(value, (bool, int))
    if p.type == 'INT':
        return isinstance(value, int) and not isinstance(value, bool)
    if p.type == 'FLOAT':
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if p.type == 'STRING':
        return isinstance(value, str)
    return isinstance(value, str) and value in p.enum_items.keys()


def _export_kwargs(context):
    """(options, dropped names): the export options the user's next export would start from (the scene's
    remembered settings if any, else the dialog's last-used values), plain values only. A remembered value the
    operator no longer accepts is dropped on its own."""
    rna = bpy.ops.export_scene.gltf.get_rna_type()
    saved = context.scene.get('glTF2ExportSettings')
    source = saved.to_dict() if saved is not None else None
    last = context.window_manager.operator_properties_last('export_scene.gltf')
    skip = {'filepath', 'filter_glob', 'export_format', 'will_save_settings', 'gltf_export_id', 'export_khr_character',
            'export_khr_strict', 'export_khr_report', 'check_existing'}
    out, dropped = {}, []
    for p in rna.properties:
        name = p.identifier
        if name in skip or name == 'rna_type' or p.type not in {'BOOLEAN', 'INT', 'FLOAT', 'STRING', 'ENUM'}:
            continue
        if getattr(p, 'is_array', False) or getattr(p, 'is_enum_flag', False) or getattr(p, 'array_length', 0):
            continue
        if source is not None:
            if name not in source:
                continue
            if _valid(p, source[name]):
                out[name] = source[name]
            else:
                dropped.append(name)
        elif last is not None:
            out[name] = getattr(last, name)
    return out, dropped


def _run_export(path, kwargs):
    bpy.ops.export_scene.gltf(filepath=path, export_format='GLB', export_khr_character=True, export_khr_strict=False,
                              export_khr_report=True, will_save_settings=False, gltf_export_id='khr_inspect_preview',
                              **kwargs)


_LAST_ERROR = []


def _restore_mode(context, active, mode):
    context.view_layer.objects.active = active
    bpy.ops.object.mode_set(mode=mode)


def last_error():
    """Message of the last failed preview export, or None."""
    return _LAST_ERROR[0] if _LAST_ERROR else None


class KHR_OT_inspect_preview(bpy.types.Operator):
    """Export to a temporary file with the semantic report on and show what was written (FILE column).
    Your export settings, files, mode, frame and undo history are not changed"""
    bl_idname = 'khr_character.inspect_preview'
    bl_label = 'Run Preview Export'
    bl_options = {'INTERNAL'}

    def execute(self, context):
        from . import report
        scene = context.scene
        active = context.view_layer.objects.active
        mode = active.mode if active is not None else 'OBJECT'
        frame, subframe = scene.frame_current, scene.frame_subframe
        folder = tempfile.mkdtemp(prefix='khr_inspect_')
        path = os.path.join(folder, 'preview.glb')
        _LAST_ERROR[:] = []
        failure, restore_failure, summary = None, None, None
        try:
            kwargs, dropped = _export_kwargs(context)
            if dropped:
                self.report({'WARNING'}, 'Ignored saved export settings that are no longer valid: ' +
                            ', '.join(dropped))
            report.last_error = None
            _run_export(path, kwargs)
            if report.last_error:
                raise RuntimeError('the semantic report could not be written: ' + report.last_error)
            with open(report.report_paths(path)[0], encoding='utf-8') as f:
                summary = json.load(f)
        except Exception as e:  # any failure is reported; the user's state is restored below
            failure = '{}: {}'.format(type(e).__name__, e)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
            try:
                if scene.frame_current != frame or scene.frame_subframe != subframe:
                    scene.frame_set(frame, subframe=subframe)
                if active is not None and active.name in context.view_layer.objects and active.mode != mode:
                    _restore_mode(context, active, mode)
            except Exception as e:  # never hide the export's own error
                restore_failure = 'could not restore the frame or {} mode: {}: {}'.format(mode, type(e).__name__, e)
        if failure:
            _LAST_ERROR[:] = ['; '.join(x for x in (failure, restore_failure) if x)]
            self.report({'ERROR'}, 'Preview export failed: ' + _LAST_ERROR[0])
            return {'CANCELLED'}
        if restore_failure:
            _LAST_ERROR[:] = [restore_failure]
            self.report({'WARNING'}, 'Preview export written, but it ' + restore_failure)
        cameras = bool(kwargs.get('export_cameras', False))
        _PREVIEWS[scene.name] = {'time': summary['file']['writtenAt'], 'path': path, 'summary': summary,
                                 'cameraHintsDropped': not cameras and bool(predict(scene)['cameraHints'])}
        invalidate()
        failed = sum(1 for x in summary['events'] if x.get('severity') == 'error')
        self.report({'WARNING'} if failed else {'INFO'},
                    'Preview export written at {}: {} failed rule(s)'.format(summary['file']['writtenAt'], failed))
        return {'FINISHED'}


class KHR_OT_inspect_clear(bpy.types.Operator):
    """Forget the preview export and show the prediction again"""
    bl_idname = 'khr_character.inspect_clear'
    bl_label = 'Clear Preview'
    bl_options = {'INTERNAL'}

    def execute(self, context):
        _PREVIEWS.pop(context.scene.name, None)
        return {'FINISHED'}


# Drawing helpers. Icons stand for the class: FILE_BLANK file, BLENDER tool-made, PREFERENCES policy,
# ERROR a Blender warning or refusal, CANCEL (red row) a broken spec MUST, INFO host-defined, BLANK1 absent.

def _file_word(scene):
    p = preview(scene)
    return 'FILE (written {})'.format(p['time']) if p else 'FILE (predicted)'


# Sidebar width: three columns when there is room, otherwise one stacked block per row with the FILE and
# POLICY values indented under the BLENDER value; long sentences are wrapped (labels never wrap by themselves).
WIDE_PX = 440
LAYOUT_OVERRIDE = {}  # tests: {'chars': n, 'wide': bool}
_LAYOUT = {'chars': 200, 'wide': True}


def _measure(context):
    region = getattr(context, 'region', None)
    if LAYOUT_OVERRIDE:
        _LAYOUT.update(LAYOUT_OVERRIDE)
    elif region is None or region.width <= 1:
        _LAYOUT.update(chars=200, wide=True)
    else:
        scale = context.preferences.system.ui_scale or 1.0
        _LAYOUT.update(chars=max(20, int((region.width - 30 * scale) / (6.5 * scale))),
                       wide=region.width >= WIDE_PX * scale)


def _wrap(layout, text, icon='NONE', active=True, alert=False):
    width = _LAYOUT['chars'] - (3 if icon != 'NONE' else 0)
    col = layout.column(align=True)
    col.active = active
    col.alert = alert
    for i, line in enumerate(textwrap.wrap(text, width) or ['']):
        col.label(text=line, icon=icon if i == 0 else ('BLANK1' if icon != 'NONE' else 'NONE'))


def _columns(layout):
    split = layout.split(factor=0.34, align=True)
    left = split.column(align=True)
    rest = split.split(factor=0.55, align=True)
    return left, rest.column(align=True), rest.column(align=True)


def _header(layout, scene):
    if _LAYOUT['wide']:
        a, b, c = _columns(layout)
        file_word = _file_word(scene)
    else:
        row = layout.row()
        a, b, c = row, row, row
        p = preview(scene)
        file_word = 'FILE ({})'.format(p['time']) if p else 'FILE (pred.)'
    a.label(text='BLENDER', icon='BLENDER')
    b.label(text=file_word, icon='FILE_BLANK')
    c.label(text='POLICY', icon='PREFERENCES')


def _row(layout, blender, file, policy_text='', blender_icon='NONE', file_icon='NONE', policy_icon='NONE'):
    if _LAYOUT['wide']:
        a, b, c = _columns(layout)
        a.label(text=blender, icon=blender_icon)
        b.label(text=file, icon=file_icon)
        c.label(text=policy_text, icon=policy_icon)
        return
    col = layout.column(align=True)
    if blender:
        col.label(text=blender, icon=blender_icon)
    for text, icon in ((file, file_icon if file_icon != 'NONE' else 'FILE_BLANK'),
                       (policy_text, policy_icon if policy_icon != 'NONE' else 'PREFERENCES')):
        if text:
            split = col.split(factor=0.08, align=True)
            split.label(text='')
            split.label(text=text, icon=icon)


def _what(layout, text):
    _wrap(layout, text, active=False)


def _empty(layout, text, hint):
    box = layout.box()
    box.label(text=text, icon='INFO')
    _wrap(box, hint, active=False)
    return box


def _problem(layout, text, spec=False, policy=False):
    """A failed rule: red CANCEL for a broken spec MUST, PREFERENCES for this exporter's rule, else ERROR
    (Blender refusing or warning)."""
    _wrap(layout, text, icon='CANCEL' if spec else ('PREFERENCES' if policy else 'ERROR'), alert=spec)


def _written(scene, section):
    p = preview(scene)
    return p['summary'][section]['items'] if p else None


class _Section:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_parent_id = 'KHR_PT_inspect'
    bl_options = {'DEFAULT_CLOSED'}

    @staticmethod
    def count(context):
        return None

    def draw_header(self, context):
        n = self.count(context)
        if n is not None:
            row = self.layout.row()
            row.active = False
            row.label(text=str(n))


class KHR_PT_inspect(bpy.types.Panel):
    bl_label = 'KHR Inspect'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY

    def draw(self, context):
        _measure(context)
        invalidate()
        layout = self.layout
        scene = context.scene
        p = preview(scene)
        row = layout.row(align=True)
        row.scale_y = 1.3
        row.operator(KHR_OT_inspect_preview.bl_idname, text='Run Preview Export', icon='EXPORT')
        if p:
            row.operator(KHR_OT_inspect_clear.bl_idname, text='', icon='X')
        box = layout.box()
        col = box.column(align=True)
        col.label(text=_file_word(scene), icon='FILE_BLANK')
        sub = col.row()
        sub.active = False
        if p:
            events = p['summary']['events']
            failed = sum(1 for x in events if x.get('severity') == 'error')
            sub.label(text='{} exporter events · {} failed rules'.format(len(events), failed))
            if p['cameraHintsDropped']:
                _wrap(col, 'Camera hints not written: cameras are off in the export settings', icon='ERROR')
        else:
            sub.label(text='Predicted from authoring data; run a preview export for the written file')
        header, body = layout.panel('KHR_PT_inspect_legend', default_closed=True)
        header.label(text='Legend')
        if body:
            flow = body.column_flow(columns=2, align=True)
            for icon, word, meaning in (('FILE_BLANK', 'FILE', 'In the file'),
                                        ('DRIVER_DISTANCE', 'SPEC-CALC', 'Spec formula of the file'),
                                        ('BLENDER', 'BLENDER', 'Made by Blender'),
                                        ('PREFERENCES', 'POLICY', 'Chosen by this exporter'),
                                        ('CANCEL', 'SPEC', 'Does not obey a spec MUST'),
                                        ('ERROR', 'BLENDER', 'Blender says ...'),
                                        ('INFO', 'HOST-DEFINED', 'The host decides')):
                flow.label(text='{}  {}'.format(word, meaning), icon=icon)


class KHR_PT_inspect_designation(_Section, bpy.types.Panel):
    bl_label = 'Designation'
    bl_options = set()

    def draw(self, context):
        _measure(context)
        layout = self.layout
        scene = context.scene
        _what(layout, 'Marks the file as a character: a listing, never an object (CH:37)')
        _header(layout, scene)
        p = preview(scene)
        d = p['summary']['designation'] if p else cached(scene)['designation']
        _row(layout, 'KHR_character export option', 'listed in extensionsUsed' if d['listed'] else 'not listed',
             'never in extensionsRequired', 'CHECKBOX_HLT', 'FILE_BLANK', 'PREFERENCES')
        _row(layout, '', 'listing-only', '')
        if p:
            _row(layout, 'generator stamp', p['summary'].get('toolVersion') or '', '', file_icon='FILE_BLANK')
            if d.get('legacyObject'):
                _problem(layout, 'KHR_character object present (CH:39)', spec=True)


def _expression_rows(scene):
    rows = {x['name']: x for x in cached(scene)['expressions']}
    rows.update({x['name']: x for x in (_written(scene, 'expressions') or [])})
    return rows


class KHR_UL_inspect_expressions(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        rows = _LIST_ROWS.get(context.scene.name) or _expression_rows(context.scene)
        x = rows.get(item.name) or {}
        split = layout.split(factor=0.5, align=True)
        number = '#{}'.format(x['index']) if x.get('index') is not None else '—'
        split.label(text='{} {}'.format(number, item.name), icon='FILE_BLANK' if x.get('index') is not None
                    else 'ERROR')
        rest = split.split(factor=0.5, align=True)
        rest.label(text='SHAPE KEYS' if item.source == 'SHAPE_KEYS' else 'ACTION',
                   icon='SHAPEKEY_DATA' if item.source == 'SHAPE_KEYS' else 'ACTION')
        kinds = x.get('kinds')
        rest.label(text=' '.join(k.replace('morphtarget', 'morph') for k in kinds) if kinds else
                   ('at export' if kinds is None else '—'))


class KHR_PT_inspect_expressions(_Section, bpy.types.Panel):
    bl_label = 'Expressions'

    @staticmethod
    def count(context):
        return len(context.scene.khr_character.expressions)

    def draw(self, context):
        _measure(context)
        layout = self.layout
        scene = context.scene
        sc = scene.khr_character
        _what(layout, 'Entry → animation; identity is the index (EX:106)')
        if not len(sc.expressions):
            _empty(layout, 'No expressions yet', 'Scene properties > KHR_character Expressions')
            return
        _LIST_ROWS[scene.name] = _expression_rows(scene)
        layout.template_list('KHR_UL_inspect_expressions', '', sc, 'expressions', sc, 'active_expression', rows=5)
        e = sc.expressions[min(sc.active_expression, len(sc.expressions) - 1)]
        predicted = {x['name']: x for x in cached(scene)['expressions']}[e.name] if e.name else None
        written = {x['name']: x for x in (_written(scene, 'expressions') or [])}.get(e.name)
        box = layout.box()
        x = written or predicted or {}
        number = '#{}'.format(x['index']) if x.get('index') is not None else '—'
        box.label(text='{} {}'.format(number, e.name), icon='FILE_BLANK')
        _header(box, scene)
        if e.source == 'SHAPE_KEYS':
            sources = ['{} ×{:g}'.format(w.key_name, w.weight) for w in e.shape_key_weights] or ['no shape keys']
        else:
            sources = [e.action.name if e.action else 'no action']
        if written:
            t = written['specCalc']['T']
            file_rows = ['animation #{}'.format(written['animation']),
                         'T = {} (SPEC-CALC)'.format('{:g} s'.format(t) if t is not None else '—')]
            file_rows += ['{} channels {}'.format(k, v) for k, v in written.get('channels', {}).items()]
            file_rows += ['{} → #{}'.format(s['type'], s['target']) for s in written['suppressions']]
        elif predicted and predicted['index'] is not None:
            file_rows = ['new animation' if e.source == 'SHAPE_KEYS' else 'rebuilt from the action',
                         'T = {}'.format('{:g} s'.format(predicted['T']) if predicted['T'] else 'from the action'),
                         'kinds: {}'.format(', '.join(predicted['kinds']) if predicted['kinds'] else 'at export'),
                         '{} suppression(s)'.format(predicted['suppressions'])]
        else:
            file_rows = ['not exported']
        policy_rows = (['T = 1 s for shape keys', 'placed after clips'] if e.source == 'SHAPE_KEYS'
                       else ['allow-lists filter channels', 'placed after clips'])
        sources = ['{} ({})'.format(e.source.replace('_', ' ').lower(), sources[0])] + sources[1:]
        if _LAYOUT['wide']:
            for i in range(max(len(sources), len(file_rows), len(policy_rows))):
                _row(box, sources[i] if i < len(sources) else '', file_rows[i] if i < len(file_rows) else '',
                     policy_rows[i] if i < len(policy_rows) else '')
        else:  # stacked: each class as one block
            for text in sources:
                _row(box, text, '')
            for text in file_rows:
                _row(box, '', text)
            for text in policy_rows:
                _row(box, '', '', text)
        for problem in (predicted or {}).get('problems', []):
            _problem(box, problem)


class KHR_PT_inspect_mapping(_Section, bpy.types.Panel):
    bl_label = 'Mapping'

    @staticmethod
    def count(context):
        return len(context.scene.khr_character.mapping_sets)

    def draw(self, context):
        _measure(context)
        layout = self.layout
        scene = context.scene
        sc = scene.khr_character
        _what(layout, 'Inputs of a mapping set drive native expressions (MP)')
        if not len(sc.mapping_sets):
            _empty(layout, 'No expression mapping yet', 'Scene properties > KHR_character Expression Mapping')
            return
        predicted = cached(scene)
        index = {x['name']: x['index'] for x in predicted['expressions']}
        _header(layout, scene)
        for s, info in zip(sc.mapping_sets, predicted['mappings']):
            box = layout.box()
            box.label(text='{} · {} inputs'.format(s.set_id, len(s.entries)), icon='LINKED')
            for entry in s.entries:
                sources = ', '.join('#{} {} ×{:g}'.format(index.get(src.expression) if index.get(src.expression)
                                                          is not None else '—', src.expression, src.weight)
                                    for src in entry.sources)
                _row(box, entry.name, sources, '')
            for name in info['missing']:
                _problem(box, 'source "{}" is not exported (export fails)'.format(name))


class KHR_PT_inspect_skeleton(_Section, bpy.types.Panel):
    bl_label = 'Skeleton'

    @staticmethod
    def count(context):
        return sum(len(s.entries) for ob in context.scene.objects if ob.type == 'ARMATURE'
                   for s in ob.khr_skeleton_mapping.sets)

    def draw(self, context):
        _measure(context)
        layout = self.layout
        scene = context.scene
        _what(layout, 'Role → bone associations; set selection is host-defined (SK:45)')
        skeletons = cached(scene)['skeletons']
        if not skeletons:
            _empty(layout, 'No skeleton mapping yet', 'Select the armature: Armature properties > Auto-Map')
            return
        written = {}
        for s in _written(scene, 'skeletonMappings') or []:
            for r in s['roles']:
                written[(s['set'], r['role'])] = r
        for s in skeletons:
            box = layout.box()
            box.label(text='{} · {}'.format(s['armature'], s['set']), icon='ARMATURE_DATA')
            if s['vocabulary']:
                ok = sum(1 for r in s['roles'] if r['status'] != 'unknown role')
                box.progress(factor=ok / s['vocabulary'], type='BAR',
                             text='{} / {} roles of {} (POLICY)'.format(ok, s['vocabulary'], s['set']))
            for role in s['missingRequired']:
                box.label(text='required by the vocabulary, unmapped: ' + role, icon='PREFERENCES')
            header, body = box.panel('KHR_PT_inspect_roles_{}_{}'.format(s['armature'], s['set']),
                                     default_closed=True)
            header.label(text='Roles ({})'.format(len(s['roles'])))
            if not body:
                continue
            _header(body, scene)
            for r in s['roles']:
                w = written.get((s['set'], r['role']))
                if r['status'] == 'unknown role':
                    _problem(body, '{}: not in {} → dropped by the exporter (SK:59)'.format(r['role'], s['set']))
                    continue
                if r['status'] == 'no such bone':
                    _problem(body, '{}: bone "{}" not found'.format(r['role'], r['bone']))
                    continue
                if not _LAYOUT['wide']:
                    split = body.split(factor=0.7, align=True)
                    split.label(text='{} → {}'.format(r['role'], r['bone']),
                                icon='PREFERENCES' if r['status'] == 'non-deform' else 'BONE_DATA')
                    split.label(text='#{}'.format(w['node']) if w else '', icon='FILE_BLANK' if w else 'NONE')
                    continue
                _row(body, '{} → {}'.format(r['role'], r['bone']),
                     'node #{}'.format(w['node']) if w else 'node', 'kept (non-deform)' if r['status'] ==
                     'non-deform' else '', 'BONE_DATA', 'FILE_BLANK', 'PREFERENCES' if r['status'] == 'non-deform'
                     else 'NONE')


class KHR_PT_inspect_reference_poses(_Section, bpy.types.Panel):
    bl_label = 'Reference Poses'

    @staticmethod
    def count(context):
        return len(reference_pose.flagged_actions())

    def draw(self, context):
        _measure(context)
        layout = self.layout
        scene = context.scene
        _what(layout, 'Tagged animations; tagging changes no playback (RP)')
        poses = cached(scene)['referencePoses']
        if not poses:
            _empty(layout, 'No reference poses yet', 'Armature properties > Make T-Pose or Capture Reference Pose')
            return
        written = {x['name']: x for x in _written(scene, 'referencePoses') or []}
        _header(layout, scene)
        labels = [p['poseType'] for p in poses]
        for p in poses:
            w = written.get(p['action'])
            _row(layout, p['action'], '#{} {}'.format(w['animation'], w['poseType']) if w else p['poseType'],
                 'moved last', 'ACTION', 'FILE_BLANK', 'PREFERENCES')
            _row(layout, 'sliced to first key, TRS only', '{} nodes'.format(w['targetNodes']) if w else '', '',
                 'BLENDER')
            if labels.count(p['poseType']) > 1:
                _problem(layout, 'poseType {} used twice: this exporter refuses (POLICY; RP:93 allows it)'.format(
                    p['poseType']), policy=True)


class KHR_PT_inspect_hints(_Section, bpy.types.Panel):
    bl_label = 'Hints'

    @staticmethod
    def count(context):
        p = cached(context.scene)
        return sum(len(p[k]) for k in ('cameraHints', 'lookAtMarkers', 'nodeVisibilityHints',
                                       'primitiveVisibilityHints'))

    def draw(self, context):
        _measure(context)
        layout = self.layout
        scene = context.scene
        p = cached(scene)
        _what(layout, 'Advisory; framing and aspect are host-defined (CAM:25)')
        if not any(p[k] for k in ('cameraHints', 'lookAtMarkers', 'nodeVisibilityHints', 'primitiveVisibilityHints')):
            _empty(layout, 'No hints yet', 'Object properties > KHR_character Hints')
            return
        written = {x['nodeName']: x for x in _written(scene, 'cameraHints') or []}
        if p['cameraHints'] and not _export_kwargs(context)[0].get('export_cameras', False):
            _problem(layout, 'Cameras are off in your export settings: camera hints will not be written')
        _header(layout, scene)
        default = min((w['node'] for w in written.values() if w['role'] == 'default_view'), default=None)
        if default is None and not written:
            default = next((c['object'] for c in p['cameraHints'] if c['role'] == 'default_view'), None)
        for c in p['cameraHints']:
            w = written.get(c['object'])
            star = (w['node'] == default) if w else (c['object'] == default)
            box = layout.box()
            box.label(text='{} · {}'.format(c['displayName'], c['role']) + ('  ★ default_view: SHOULD; automatic '
                                                                            'choice only' if star else ''),
                      icon='OUTLINER_OB_CAMERA')
            projection = c['projection'] or 'no projection (camera type not exported)'
            if w:
                projection = 'node #{} {}'.format(w['node'], w['projection'] or 'no projection')
            _row(box, c['object'], projection, 'S40 ok' if c['aspectOk'] else 'S40 fails (aspect)', 'OBJECT_DATA',
                 'FILE_BLANK', 'PREFERENCES')
            _row(box, 'camera kept on node' if c['keepCore'] else 'camera moved into the hint',
                 'subject #{}'.format(w['targetNode']) if w and w['targetNode'] is not None else
                 ('subject: ' + c['target'] if c['target'] else 'no subject'),
                 'custom role (warning)' if c['customRole'] else '', 'BLENDER', 'NONE',
                 'PREFERENCES' if c['customRole'] else 'NONE')
        for x in p['lookAtMarkers']:
            _row(layout, x['object'], 'look-at target' + (' "{}"'.format(x['hint']) if x['hint'] else ''), '',
                 'EMPTY_AXIS', 'FILE_BLANK')
        for x in p['nodeVisibilityHints']:
            _row(layout, x['object'], '{} · {}'.format(x['label'] or x['object'], ', '.join(x['roles'])), '',
                 'HIDE_OFF', 'FILE_BLANK')
        for x in p['primitiveVisibilityHints']:
            _row(layout, 'material ' + x['material'], '{} · {} mesh(es)'.format(
                x['label'] or ', '.join(x['roles']), x['meshes']), 'every primitive of the material', 'MATERIAL',
                'FILE_BLANK', 'PREFERENCES')
        row = layout.row()
        row.active = False
        row.label(text='HOST-DEFINED: framing, aspect, transitions (CAM:25, CAM:131)', icon='INFO')


class KHR_PT_inspect_policy(_Section, bpy.types.Panel):
    bl_label = 'Policy'

    @staticmethod
    def count(context):
        return sum(1 for x in policy.entries(context.scene) if x['value'])

    def draw(self, context):
        _measure(context)
        from . import khr_debug_style as style
        layout = self.layout
        scene = context.scene
        _what(layout, 'Rules of this exporter that the spec does not require')
        p = preview(scene)
        if p:
            checks = [x for x in p['summary']['events'] if x.get('severity')]
            header, body = layout.panel('KHR_PT_inspect_checks', default_closed=not checks)
            header.label(text='Checks from the preview ({})'.format(len(checks)),
                         icon='CANCEL' if any(x.get('violation') for x in checks) else 'CHECKMARK')
            if body:
                if not checks:
                    body.label(text='Every check passed')
                for x in checks:
                    _problem(body, '{}: {}'.format(x['key'], x['text']), spec=bool(x.get('violation')),
                             policy=x['layer'] == 'policy')
        for x in policy.entries(scene):
            col = layout.column(align=True)
            _wrap(col, x['text'], icon='PREFERENCES')
            affects = {True: 'affects this scene', False: 'not used here', None: 'authoring operator'}[x['value']]
            _wrap(col, '{}{} · {}'.format(style.short_ref(x['specRef']) + ' ' if x.get('specRef') else '',
                                          x['specText'], affects), icon='BLANK1', active=False)


classes = (
    KHR_OT_inspect_preview,
    KHR_OT_inspect_clear,
    KHR_UL_inspect_expressions,
    KHR_PT_inspect,
    KHR_PT_inspect_designation,
    KHR_PT_inspect_expressions,
    KHR_PT_inspect_mapping,
    KHR_PT_inspect_skeleton,
    KHR_PT_inspect_reference_poses,
    KHR_PT_inspect_hints,
    KHR_PT_inspect_policy,
)


@bpy.app.handlers.persistent
def _forget_previews(_dummy):
    _PREVIEWS.clear()
    invalidate()


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.app.handlers.load_post.append(_forget_previews)


def unregister():
    if _forget_previews in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_forget_previews)
    _PREVIEWS.clear()
    invalidate()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)

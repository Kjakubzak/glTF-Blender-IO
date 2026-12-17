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


# BL-3: viewport overlay of the KHR_character semantics: role labels on mapped bones, camera-hint labels with
# the subject line, the default_view star, look-at crosshairs, and next to Blender's own camera frustum
# (labelled BLENDER) the projection the export is predicted to write, drawn dashed in the FILE colour.
# collect() builds the items without drawing (tested headless); draw_view()/draw_pixel() draw them with gpu
# and blf from SpaceView3D draw handlers that exist only while the overlay is switched on.

import math

import bpy
import blf
import gpu
from bpy.props import BoolProperty
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

from ....com.conversion import yvof_blender_to_gltf
from . import inspect
from . import khr_debug_style as style

MAX_ROLE_LABELS = 80  # above this, labels show only for selected armatures
CROSS = 0.03
_handlers = []
_frame = []  # items collected by draw_view() for the draw_pixel() call of the same viewport redraw


def handlers():
    return list(_handlers)


def _redraw():
    for window in getattr(bpy.context.window_manager, 'windows', []):
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _overlay_update(self, context):
    if self.overlay:
        _enable()
    else:
        _disable()
    _redraw()


def _layer_update(self, context):
    _redraw()


class KHR_DebugOverlaySettings(bpy.types.PropertyGroup):
    overlay: BoolProperty(name='KHR Overlay', default=False, update=_overlay_update,
                          description='Draw KHR_character roles, hints and markers in the 3D Viewport')
    roles: BoolProperty(name='Skeleton Roles', default=True, update=_layer_update,
                        description='Role labels on mapped bones')
    hints: BoolProperty(name='Camera Hints', default=True, update=_layer_update,
                        description='Hint labels, subject lines, default_view star and the predicted projection')
    lookat: BoolProperty(name='Look-at Markers', default=True, update=_layer_update,
                         description='Crosshairs at look-at target markers')


def predicted_projection(ob, scene):
    """The glTF camera the exporter writes for a Blender camera (blender/exp/cameras.py), or None: only
    perspective and orthographic cameras are exported."""
    cam, r = ob.data, scene.render
    if cam.type not in ('PERSP', 'ORTHO'):
        return None
    width, height = r.resolution_x * r.pixel_aspect_x, r.resolution_y * r.pixel_aspect_y
    if cam.type == 'ORTHO':
        square = max(width, height)
        return {'type': 'orthographic', 'xmag': cam.ortho_scale * (width / square) / 2,
                'ymag': cam.ortho_scale * (height / square) / 2, 'znear': cam.clip_start, 'zfar': cam.clip_end}
    return {'type': 'perspective', 'yfov': yvof_blender_to_gltf(cam.angle, width, height, cam.sensor_fit),
            'aspectRatio': width / height, 'znear': cam.clip_start, 'zfar': cam.clip_end}


def _frustum(ob, projection, depth):
    """World-space segments of a projection seen from a camera object: local -Z forward, +Y up (CAM:48-50)."""
    m = ob.matrix_world
    if projection['type'] == 'perspective':
        hh = depth * math.tan(projection['yfov'] / 2)
        hw = hh * projection['aspectRatio']
        near = []
    else:
        hh, hw = projection['ymag'], projection['xmag']
        near = [m @ Vector((x, y, 0.0)) for x, y in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))]
    far = [m @ Vector((x, y, -depth)) for x, y in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))]
    apex = m.translation.copy()
    lines = [(far[i], far[(i + 1) % 4]) for i in range(4)]
    if near:
        lines += [(near[i], near[(i + 1) % 4]) for i in range(4)] + [(near[i], far[i]) for i in range(4)]
    else:
        lines += [(apex, c) for c in far]
    return lines, far[2]


def _cross(pos, size=CROSS):
    return [(pos - Vector(axis) * size, pos + Vector(axis) * size) for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]


def _blender_camera_text(cam):
    if cam.type == 'ORTHO':
        return 'BLENDER  ortho scale {:.2f} · shift {:.2f}, {:.2f}'.format(cam.ortho_scale, cam.shift_x, cam.shift_y)
    return 'BLENDER  lens {:.0f} mm · sensor {} {:.0f} mm · shift {:.2f}, {:.2f}'.format(
        cam.lens, cam.sensor_fit, cam.sensor_height if cam.sensor_fit == 'VERTICAL' else cam.sensor_width,
        cam.shift_x, cam.shift_y)


def collect(context):
    """Overlay items: dicts with kind, cls (token class), text, pos (world) and/or lines (world segments)."""
    inspect.invalidate()
    scene = context.scene
    settings = context.window_manager.khr_debug
    predicted = inspect.cached(scene)
    out = []
    if settings.roles:
        for s in predicted['skeletons']:
            ob = scene.objects.get(s['armature'])
            if ob is None or (len(s['roles']) > MAX_ROLE_LABELS and not ob.select_get()):
                continue
            for r in s['roles']:
                pb = ob.pose.bones.get(r['bone'])
                pos = ob.matrix_world @ (pb.head if pb else Vector())
                if r['status'] == 'unknown role':
                    item = {'cls': 'warning', 'text': '{} ⚠ not in {}, dropped by the exporter (SK:59)'.format(
                        r['role'], s['set'])}
                elif pb is None:
                    item = {'cls': 'warning', 'text': '{} ⚠ bone "{}" not found'.format(r['role'], r['bone'])}
                elif r['status'] == 'non-deform':
                    item = {'cls': 'derived', 'text': '{} (kept by exporter)'.format(r['role'])}
                else:
                    item = {'cls': 'file', 'text': r['role']}
                out.append(dict(item, kind='role', pos=pos, object=ob.name))
    if settings.hints:
        written = {x['nodeName']: x for x in (inspect.preview(scene) or {}).get('summary', {}).get(
            'cameraHints', {}).get('items', [])}
        defaults = [c for c in predicted['cameraHints'] if c['role'] == 'default_view']
        if written:
            nodes = {c['object']: written[c['object']]['node'] for c in defaults if c['object'] in written}
            star = min(nodes, key=nodes.get) if nodes else None
        else:
            star = defaults[0]['object'] if defaults else None
        for c in predicted['cameraHints']:
            ob = scene.objects[c['object']]
            pos = ob.matrix_world.translation.copy()
            out.append({'kind': 'hint-label', 'cls': 'file', 'object': ob.name, 'pos': pos,
                        'text': '{} · {}'.format(c['displayName'], c['role'])})
            out.append({'kind': 'blender-camera', 'cls': 'derived', 'object': ob.name, 'pos': pos,
                        'text': _blender_camera_text(ob.data)})
            projection = predicted_projection(ob, scene)
            if projection is not None:
                # always the prediction: it is recomputed from the scene, never read from a written file
                lines, corner = _frustum(ob, projection, ob.data.display_size)
                if projection['type'] == 'perspective':
                    detail = 'yfov {:.1f}° · aspect {:.3f}'.format(math.degrees(projection['yfov']),
                                                                   projection['aspectRatio'])
                else:
                    detail = 'xmag {:.3f} · ymag {:.3f}'.format(projection['xmag'], projection['ymag'])
                out.append({'kind': 'projection', 'cls': 'file', 'object': ob.name, 'pos': corner, 'lines': lines,
                            'dashed': True, 'projection': projection,
                            'text': 'FILE (predicted)  {} {}'.format(projection['type'], detail)})
            if not c['aspectOk']:
                out.append({'kind': 'policy-badge', 'cls': 'policy', 'object': ob.name, 'pos': pos,
                            'text': 'POLICY  S40: source aspect differs from the render aspect'})
            if c['object'] == star:
                out.append({'kind': 'default-star', 'cls': 'specCalc', 'object': ob.name, 'pos': pos,
                            'text': '★ default_view: SHOULD; automatic choice only' +
                            ('' if written else ' (order predicted)')})
            target = scene.objects.get(c['target']) if c['target'] else None
            if target is not None:
                if c['targetBone'] and target.pose and target.pose.bones.get(c['targetBone']):
                    point = target.matrix_world @ target.pose.bones[c['targetBone']].head
                else:
                    point = target.matrix_world.translation.copy()
                out.append({'kind': 'subject', 'cls': 'file', 'object': ob.name, 'pos': point,
                            'lines': [(pos, point)] + _cross(point), 'dashed': True,
                            'text': 'subject point; does not orient the camera (CAM:72)'})
    if settings.lookat:
        for x in predicted['lookAtMarkers']:
            ob = scene.objects[x['object']]
            pos = ob.matrix_world.translation.copy()
            out.append({'kind': 'lookat', 'cls': 'file', 'object': ob.name, 'pos': pos, 'lines': _cross(pos, 2 * CROSS),
                        'text': 'look-at' + (' "{}"'.format(x['hint']) if x['hint'] else ''),
                        'caption': 'global translation is the target point; no gaze implied (LA:25)'})
    return out


# Drawing. The builtin POLYLINE_UNIFORM_COLOR shader, like blf text, takes sRGB colours: its fragment shader
# passes the colour through blender_srgb_to_framebuffer_space(), which linearises it only for an sRGB target.

def line_colour(cls):
    return style.srgb(style.CLASSES[cls]['fill'], 0.95)


def text_colour(cls):
    return style.srgb(style.CLASSES[cls]['text'])


def _dashes(lines, dash=0.04):
    out = []
    for a, b in lines:
        n = max(1, int((b - a).length / dash))
        out += [(a.lerp(b, i / n), a.lerp(b, min(1.0, (i + 0.5) / n))) for i in range(0, n, 1)]
    return out


def _active(context):
    settings = getattr(context.window_manager, 'khr_debug', None)
    return settings is not None and settings.overlay and context.region_data is not None


def draw_view(context=None):
    context = context or bpy.context
    if not _active(context):
        return
    groups = {}
    _frame[:] = collect(context)
    for x in _frame:
        if x.get('lines'):
            key = (x['cls'], bool(x.get('dashed')))
            groups.setdefault(key, []).extend(_dashes(x['lines']) if x.get('dashed') else x['lines'])
    shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    shader.uniform_float('viewportSize', gpu.state.viewport_get()[2:])
    shader.uniform_float('lineWidth', 2.0)
    for (cls, _dashed), lines in groups.items():
        shader.uniform_float('color', line_colour(cls))
        batch_for_shader(shader, 'LINES', {'pos': [p for seg in lines for p in seg]}).draw(shader)
    gpu.state.blend_set('NONE')


LABEL_BACKING_ALPHA = 0.8


def label_backing():
    """Colour of the translucent plate behind each label, so the token text colours read on light and dark
    viewports alike."""
    return style.srgb(style.PANEL['background'], LABEL_BACKING_ALPHA)


def _backings(rects, scale):
    pad = 3 * scale
    coords = []
    for x, y, w, h in rects:
        x0, y0, x1, y1 = x - pad, y - pad - 1 * scale, x + w + pad, y + h - pad
        coords += [(x0, y0), (x1, y0), (x1, y1), (x0, y0), (x1, y1), (x0, y1)]
    if not coords:
        return
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    shader.uniform_float('color', label_backing())
    batch_for_shader(shader, 'TRIS', {'pos': coords}).draw(shader)
    gpu.state.blend_set('NONE')


def _text(font, x, y, text, colour):
    blf.color(font, *colour)
    blf.position(font, x, y, 0)
    blf.draw(font, text)


STACK_LINES = 6  # hint and marker labels at one point stack downwards up to this many lines


def _priority(e):
    if e['kind'] != 'role':
        return 0
    return 1 if e.get('cls') in ('warning', 'violation') else 2


def layout_labels(entries, size, scale, measure=None, stats=None):
    """Greedy declutter in region pixels (y up): [(rect (x, y, w, h), entry)] without overlaps. Hint, marker
    and caption labels are placed first and move down to the next free line, then role labels with a warning,
    then the other role labels; a role label that would overlap is left out (role_dots() still marks its bone).
    Placed rectangles are kept in a grid of cells, so each test only looks at nearby labels."""
    measure = measure or (lambda text: len(text) * 0.58 * size)
    line = size + 4 * scale
    cell = 8 * line
    grid, placed = {}, []
    count = [0]

    def cells(r):
        for cx in range(int(r[0] // cell), int((r[0] + r[2]) // cell) + 1):
            for cy in range(int(r[1] // cell), int((r[1] + r[3]) // cell) + 1):
                yield cx, cy

    def free(r):
        for key in cells(r):
            for q in grid.get(key, ()):
                count[0] += 1
                if r[0] < q[0] + q[2] and q[0] < r[0] + r[2] and r[1] < q[1] + q[3] and q[1] < r[1] + r[3]:
                    return False
        return True
    for e in sorted(entries, key=_priority):
        for row in range(1 if e['kind'] == 'role' else STACK_LINES):
            r = (e['x'] + 8 * scale, e['y'] + 8 * scale - row * line, measure(e['text']), line)
            if free(r):
                placed.append((r, e))
                for key in cells(r):
                    grid.setdefault(key, []).append(r)
                break
    if stats is not None:
        stats['comparisons'] = count[0]
    return placed


def role_dots(entries):
    """(x, y, cls) of every role, labelled or not."""
    return [(e['x'], e['y'], e.get('cls', 'file')) for e in entries if e['kind'] == 'role']


def _dots(dots, scale):
    half = 2.5 * scale
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    by_cls = {}
    for x, y, cls in dots:
        by_cls.setdefault(cls, []).extend([(x - half, y - half), (x + half, y - half), (x + half, y + half),
                                           (x - half, y - half), (x + half, y + half), (x - half, y + half)])
    gpu.state.blend_set('ALPHA')
    for cls, coords in by_cls.items():
        shader.uniform_float('color', line_colour(cls))
        batch_for_shader(shader, 'TRIS', {'pos': coords}).draw(shader)
    gpu.state.blend_set('NONE')


def draw_pixel(context=None):
    from bpy_extras.view3d_utils import location_3d_to_region_2d
    context = context or bpy.context
    if not _active(context):
        return
    region, rv3d = context.region, context.region_data
    font = 0
    scale = context.preferences.system.ui_scale
    size = style.PANEL['fontSizeSmall'] * scale
    blf.size(font, size)
    blf.enable(font, blf.SHADOW)
    blf.shadow(font, 3, 0.0, 0.0, 0.0, 0.9)
    blf.shadow_offset(font, 1, -1)
    frame, _frame[:] = (list(_frame) or collect(context)), []
    entries = []
    for x in frame:
        p = location_3d_to_region_2d(region, rv3d, x['pos']) if 'pos' in x else None
        if p is None:
            continue
        entries.append({'x': p.x, 'y': p.y, 'text': x['text'], 'kind': x['kind'], 'cls': x['cls']})
        if x.get('caption'):
            entries.append({'x': p.x, 'y': p.y, 'text': x['caption'], 'kind': 'caption', 'cls': 'host'})
    placed = layout_labels(entries, size, scale, lambda text: blf.dimensions(font, text)[0])
    _dots(role_dots(entries), scale)
    _backings([r for r, _e in placed], scale)
    for (x, y, _w, _h), e in placed:
        _text(font, x, y, e['text'], text_colour(e['cls']))
    lines = ['KHR overlay · ' + inspect._file_word(context.scene),
             'HOST-DEFINED: framing, aspect, transitions (CAM:25, CAM:131)']
    for i, line in enumerate(lines):
        _text(font, 16 * scale, 16 * scale + (len(lines) - 1 - i) * (size + 6 * scale), line,
              style.srgb(style.PANEL['textSecondary']) if i == 0 else text_colour('host'))
    blf.disable(font, blf.SHADOW)


def _enable():
    if not _handlers:
        _handlers.append(bpy.types.SpaceView3D.draw_handler_add(draw_view, (), 'WINDOW', 'POST_VIEW'))
        _handlers.append(bpy.types.SpaceView3D.draw_handler_add(draw_pixel, (), 'WINDOW', 'POST_PIXEL'))


def _disable():
    while _handlers:
        bpy.types.SpaceView3D.draw_handler_remove(_handlers.pop(), 'WINDOW')


@bpy.app.handlers.persistent
def on_load(_dummy):
    """Match the draw handlers to the overlay setting after a file load (handlers outlive files)."""
    settings = getattr(bpy.context.window_manager, 'khr_debug', None)
    if settings is not None and settings.overlay:
        _enable()
    else:
        _disable()


class KHR_PT_inspect_overlay(inspect._Section, bpy.types.Panel):
    bl_label = 'Overlay'
    bl_options = set()

    def draw_header(self, context):
        self.layout.prop(context.window_manager.khr_debug, 'overlay', text='')

    def draw(self, context):
        inspect._what(self.layout, 'Draws roles, hints and markers in the viewport; off by default')
        _draw_toggles(self.layout, context.window_manager.khr_debug)


def _draw_toggles(layout, settings):
    col = layout.column(align=True)
    col.active = settings.overlay
    col.prop(settings, 'roles', icon='BONE_DATA')
    col.prop(settings, 'hints', icon='OUTLINER_OB_CAMERA')
    col.prop(settings, 'lookat', icon='EMPTY_AXIS')
    row = layout.row()
    row.active = False
    row.label(text='Dashed blue: projection the export will write', icon='FILE_BLANK')


class KHR_PT_overlay_popover(bpy.types.Panel):
    """The overlay toggles in the 3D Viewport header (the same settings as the sidebar's Overlay section)"""
    bl_label = 'KHR Overlay'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'HEADER'

    def draw(self, context):
        settings = context.window_manager.khr_debug
        self.layout.prop(settings, 'overlay')
        _draw_toggles(self.layout, settings)


def draw_header_button(self, context):
    settings = context.window_manager.khr_debug
    row = self.layout.row(align=True)
    row.prop(settings, 'overlay', text='', icon='OVERLAY')
    row.popover(panel='KHR_PT_overlay_popover', text='KHR')


def register():
    bpy.utils.register_class(KHR_DebugOverlaySettings)
    bpy.utils.register_class(KHR_PT_inspect_overlay)
    bpy.utils.register_class(KHR_PT_overlay_popover)
    bpy.types.WindowManager.khr_debug = bpy.props.PointerProperty(type=KHR_DebugOverlaySettings)
    bpy.types.VIEW3D_HT_header.append(draw_header_button)
    bpy.app.handlers.load_post.append(on_load)


def unregister():
    if on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(on_load)
    _disable()
    wm = bpy.context.window_manager
    if wm is not None:  # the settings outlive the type; start from the defaults when registered again
        for name in ('overlay', 'roles', 'hints', 'lookat'):
            wm.khr_debug.property_unset(name)
    bpy.types.VIEW3D_HT_header.remove(draw_header_button)
    del bpy.types.WindowManager.khr_debug
    bpy.utils.unregister_class(KHR_PT_overlay_popover)
    bpy.utils.unregister_class(KHR_PT_inspect_overlay)
    bpy.utils.unregister_class(KHR_DebugOverlaySettings)
    _redraw()

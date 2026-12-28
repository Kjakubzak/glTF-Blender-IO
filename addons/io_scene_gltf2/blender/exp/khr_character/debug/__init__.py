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


# KHR_character debug mode (see README.md beside this file). Nothing here runs unless it is asked for:
# - the export report: the exporter imports report.py only when export_khr_report is on;
# - the debug UI: registered by the add-on preference khr_character_debug_ui.
# The exporter's side of the interface is ExportContext.event() (and error()/warning(), which also record events).

_registered = False


def register():
    """Register the debug UI (called by the khr_character_debug_ui preference)."""
    global _registered
    if _registered:
        return
    from . import inspect, overlay
    inspect.register()
    overlay.register()
    _registered = True


def unregister():
    global _registered
    if not _registered:
        return
    from . import inspect, overlay
    overlay.unregister()
    inspect.unregister()
    _registered = False

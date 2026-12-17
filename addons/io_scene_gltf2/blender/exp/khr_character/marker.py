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

# I0: the KHR_character designation. It is a listing in extensionsUsed with no extension object
# (KhronosGroup glTF pull request 2512 at d854c22f), kept through
# gltf_declaration_only_extensions.

from ...com import khr_character as khr


def root(ctx, gltf):
    ctx.declare(khr.KHR_CHARACTER)


def validate(ctx, gltf):
    if khr.KHR_CHARACTER in (gltf.extensions_required or []):
        ctx.error('marker', 'KHR_character is not written to extensionsRequired by this exporter', layer='policy')
    if khr.KHR_CHARACTER in (gltf.extensions or {}):
        ctx.error('marker', 'KHR_character defines no extension object; it is only listed in extensionsUsed '
                  '(CH:39)', spec_ref=khr.KHR_CHARACTER + ':39', violation=True)

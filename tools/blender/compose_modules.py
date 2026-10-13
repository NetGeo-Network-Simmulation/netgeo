"""Compose standalone FRU GLBs into named host anchors for QA renders/bounds."""
import os
import sys

import bpy

host, output, *mounts = sys.argv[sys.argv.index('--') + 1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=os.path.abspath(host))

for item in mounts:
    anchor_name, module_path = item.split('=', 1)
    anchor = bpy.data.objects.get(anchor_name)
    if anchor is None:
        raise SystemExit(f'missing anchor: {anchor_name}')
    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=os.path.abspath(module_path))
    for obj in set(bpy.context.scene.objects) - before:
        obj.matrix_world = anchor.matrix_world @ obj.matrix_world
        obj.name = f'{anchor_name}-{obj.name}'

bpy.ops.object.select_all(action='SELECT')
os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)
bpy.ops.export_scene.gltf(
    filepath=os.path.abspath(output), use_selection=True, export_format='GLB', export_apply=True,
    export_yup=True, export_image_format='AUTO', export_meshopt_compression_enable=True,
)
print('wrote', output, os.path.getsize(output), 'bytes')

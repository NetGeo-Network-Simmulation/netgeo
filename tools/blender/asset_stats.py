"""Print deterministic GLB size, triangle, draw-call and bounds measurements."""
import json
import os
import sys

import bpy
from mathutils import Vector


def measure(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=os.path.abspath(path))
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == 'MESH']
    corners = [obj.matrix_world @ Vector(corner) for obj in meshes for corner in obj.bound_box]
    lo = [min(c[i] for c in corners) for i in range(3)]
    hi = [max(c[i] for c in corners) for i in range(3)]
    return {
        'file': path.replace('\\', '/'),
        'kb': round(os.path.getsize(path) / 1024, 1),
        'triangles': sum(len(obj.data.loop_triangles) or (obj.data.calc_loop_triangles() or len(obj.data.loop_triangles)) for obj in meshes),
        'draw_calls': sum(max(1, len(obj.data.materials)) for obj in meshes),
        'bbox_mm': [round((hi[i] - lo[i]) * 1000, 2) for i in range(3)],
    }


args = sys.argv[sys.argv.index('--') + 1:]
output = args[args.index('--output') + 1] if '--output' in args else None
paths = args[:args.index('--output')] if output else args
report = json.dumps([measure(path) for path in paths], indent=2)
if output:
    with open(output, 'w', encoding='utf-8') as handle:
        handle.write(report + '\n')
print(report)

"""QA renderer: import a committed GLB (the exact bytes the app loads) and render evidence PNGs.

Run it through the memory-safe runner (one Blender at a time, thread cap, RAM guard):

  python3 tools/blender/run_blender.py render <file.glb> <out-prefix> [view ...] [--width 1600] [--samples 48]
  python3 tools/blender/run_blender.py render-many <outdir> <a.glb> <b.glb> ... [view ...]   # up to 4 GLBs per process

Views: front (straight-on, orthographic), 34 (front three-quarter, auto-fitted), rear34,
zoomL / zoomC / zoomR (orthographic close-ups of the left / centre / right third).
Eevee with a gradient studio world and three softboxes gives PBR metals
something to reflect. Output: <out-prefix>-<view>.png.
"""
import argparse
import gc
import math
import sys
import traceback
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

ap = argparse.ArgumentParser()
ap.add_argument('glb', nargs='?')
ap.add_argument('prefix', nargs='?')
ap.add_argument('views', nargs='*', default=[])
ap.add_argument('--job', nargs=2, action='append', metavar=('GLB', 'PREFIX'), help='repeatable: render several GLBs in this process')
ap.add_argument('--width', type=int, default=1600, help='render width in px for front/3-4 views (zooms use 0.75x)')
ap.add_argument('--samples', type=int, default=48, help='Eevee TAA render samples (16 left visible grain in soft shadows)')
args = ap.parse_intermixed_args(sys.argv[sys.argv.index('--') + 1:])
jobs = args.job or [(args.glb, args.prefix)]
views = ([v for v in (args.glb, args.prefix, *args.views) if v] if args.job else args.views) or ['front', '34']  # with --job the leading positionals are views


def reset():
    """Back to an empty file: nothing of the previous GLB (meshes, images, lights, world) survives into the next render."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
    gc.collect()


def render_job(glb, prefix):
    output_dir = Path(prefix).resolve().parent
    output_dir.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.edit.undo_steps = 0
    bpy.context.preferences.filepaths.temporary_directory = str(output_dir)
    bpy.ops.import_scene.gltf(filepath=glb)
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    corners = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
    lo = Vector(min(c[i] for c in corners) for i in range(3))
    hi = Vector(max(c[i] for c in corners) for i in range(3))
    centre, size = (lo + hi) / 2, hi - lo

    scene = bpy.context.scene
    # Blender 4.2-4.5 call Eevee 'BLENDER_EEVEE_NEXT'; 5.x (verified on 5.2.2) went back to 'BLENDER_EEVEE'.
    scene.render.engine = ('BLENDER_EEVEE_NEXT' if 'BLENDER_EEVEE_NEXT' in scene.render.bl_rna.properties['engine'].enum_items
                           else 'BLENDER_EEVEE')
    scene.eevee.taa_render_samples = args.samples
    # Soft area-light shadows are what grains: more rays and march steps per sample, then average over TAA samples.
    scene.eevee.shadow_ray_count, scene.eevee.shadow_step_count = 4, 12
    scene.eevee.shadow_pool_size = '128'  # default 512 MB of shadow atlas; three softboxes need a fraction
    scene.render.image_settings.file_format = 'PNG'
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.exposure = -0.4  # was -0.7; dark-object boost below is QA lighting only, the GLB is untouched

    world = bpy.data.worlds.new('studio')
    scene.world = world
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    coord, ramp, bg = nodes.new('ShaderNodeTexCoord'), nodes.new('ShaderNodeValToRGB'), nodes['Background']
    sep = nodes.new('ShaderNodeSeparateXYZ')
    links.new(coord.outputs['Generated'], sep.inputs['Vector'])
    links.new(sep.outputs['Z'], ramp.inputs['Fac'])
    ramp.color_ramp.elements[0].color = (.05, .05, .06, 1)
    ramp.color_ramp.elements[1].color = (.85, .88, .92, 1)
    links.new(ramp.outputs['Color'], bg.inputs['Color'])
    bg.inputs['Strength'].default_value = .45


    def softbox(name, loc, energy, scale):
        bpy.ops.object.light_add(type='AREA', location=loc)
        light = bpy.context.object
        light.name, light.data.energy, light.data.size = name, energy, scale
        light.rotation_euler = (centre - Vector(loc)).to_track_quat('-Z', 'Y').to_euler()


    softbox('key', centre + Vector((-.35, -.7, .55)), 28, .7)
    softbox('fill', centre + Vector((.6, -.6, .1)), 10, .7)
    softbox('rim', centre + Vector((.1, .8, .5)), 16, .6)

    # Dark objects (black cabinets, black chassis) vanish against the dark backdrop: mean base-colour luminance below
    # ~0.12 gets a low frontal fill and two grazing side rims so edges and perforation still read.
    lums = []
    for m in bpy.data.materials:
        if m.use_nodes and 'Principled BSDF' in m.node_tree.nodes:
            sock = m.node_tree.nodes['Principled BSDF'].inputs['Base Color']
            if sock.links:  # textured (rails, perforation): the factor is white and says nothing about the paint
                continue
            c = sock.default_value
            lums.append(.2126 * c[0] + .7152 * c[1] + .0722 * c[2])
    if lums and sum(lums) / len(lums) < .12:
        # RC4 round 4: 220-260 W blew dark matte boxes (GRG-4361, IP-50GP, N60L) out to hazy light grey; a dark device
        # must still read dark, so the boost only lifts edges.
        softbox('dark-fill', centre + Vector((0, -1.0, .05)), 35, 1.2)
        softbox('dark-rim-l', centre + Vector((-.9, .1, .3)), 60, .6)
        softbox('dark-rim-r', centre + Vector((.9, .1, .3)), 60, .6)

    bpy.ops.mesh.primitive_plane_add(size=3, location=(centre.x, centre.y, lo.z - .03))
    floor = bpy.context.object
    mat = bpy.data.materials.new('floor')
    mat.use_nodes = True
    mat.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (.06, .065, .07, 1)
    mat.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = .6
    floor.data.materials.append(mat)


    def shoot(view):
        bpy.ops.object.camera_add()
        cam = bpy.context.object
        scene.camera = cam
        w = size.x
        if view.startswith(('vz', 'v34z')):
            # Tall narrow devices (0U PDUs): a window of the length at height fraction f (0 = bottom, 1 = top),
            # either straight-on orthographic (vz<f>) or a front three-quarter close-up (v34z<f>).
            frac = float(view.split('z')[-1])
            cz = lo.z + size.z * frac
            scene.render.resolution_x, scene.render.resolution_y = round(args.width * .6), round(args.width * .6)
            if view.startswith('vz'):
                cam.data.type = 'ORTHO'
                cam.data.ortho_scale = .42
                cam.location = (centre.x, lo.y - 1, cz)
                cam.rotation_euler = (math.pi / 2, 0, 0)
            else:
                cam.data.lens = 55
                aim = Vector((centre.x, centre.y, cz))
                cam.location = aim + Vector((-.5, -.86, .22)).normalized() * .55
                cam.rotation_euler = (aim - cam.location).to_track_quat('-Z', 'Y').to_euler()
        elif view in ('front', 'rear', 'zoomL', 'zoomC', 'zoomR'):
            cam.data.type = 'ORTHO'
            span = {'front': w * 1.03, 'rear': w * 1.03, 'zoomL': w * .36, 'zoomC': w * .36, 'zoomR': w * .36}[view]
            cx = centre.x + {'front': 0, 'rear': 0, 'zoomL': -w * .32, 'zoomC': 0, 'zoomR': w * .32}[view]
            cam.location = (cx, lo.y - 1, centre.z)
            cam.rotation_euler = (math.pi / 2, 0, 0)
            if view == 'rear':  # straight-on from +Y (QA compare against the official rear photo)
                cam.location = (cx, hi.y + 1, centre.z)
                cam.rotation_euler = (math.pi / 2, 0, math.pi)
            res_x = round(args.width * (1 if view in ('front', 'rear') else .75))
            res_y = round(res_x * (size.z * (1.35 if view in ('front', 'rear') else 1.9)) / span)
            if res_y > args.width:  # tall, narrow devices (DIN-rail units): keep the frame no taller than it is wide
                res_x, res_y = round(res_x * args.width / res_y), args.width
            scene.render.resolution_x, scene.render.resolution_y = res_x, res_y
            cam.data.ortho_scale = span * max(1, res_y / res_x)  # Blender applies ortho_scale to the longer image side
        else:
            # Product-shot front three-quarter: low elevation, ~35 degrees off the faceplate, looking a little
            # in front of the centre so the faceplate dominates; the camera backs off until the whole bbox fits.
            cam.data.lens = 55
            cam.data.clip_start = .002  # millimetre-scale parts (transceivers) sit well inside the default 0.1 m near plane
            sign = 1 if view == '34' else -1
            aim = Vector((centre.x, centre.y - sign * size.y * .12, centre.z))
            way = Vector((-.5 * sign, -.86 * sign, .22)).normalized()
            scene.render.resolution_x, scene.render.resolution_y = args.width, round(args.width * .55)
            dist = size.x * .6
            for _ in range(200):
                cam.location = aim + way * dist
                cam.rotation_euler = (aim - cam.location).to_track_quat('-Z', 'Y').to_euler()
                bpy.context.view_layer.update()
                pts = [world_to_camera_view(scene, cam, c) for c in corners]
                if all(.05 < p.x < .95 and .06 < p.y < .94 and p.z > 0 for p in pts):
                    break
                dist *= 1.03
        scene.render.filepath = str(Path(f'{prefix}-{view}.png').resolve())
        bpy.ops.render.render(write_still=True)
        bpy.data.objects.remove(cam, do_unlink=True)


    for v in views:
        shoot(v)


failed = []
for glb, prefix in jobs:
    try:
        render_job(glb, prefix)
    except Exception:  # noqa: BLE001 - one bad GLB must not stop the others in this process
        traceback.print_exc()
        failed.append(glb)
    finally:
        reset()
if failed:
    print('FAILED', *failed)
    raise SystemExit(1)

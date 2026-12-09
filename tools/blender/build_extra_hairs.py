"""Author the sculpted ponytail in the catalogue construction frame:
  - ponytail.glb   (high swept ponytail + gold tie)

Reuses the measured skull-fitted crown/fringe from `bun.glb` so the cut sits
flush on both Noa and Mila with zero forehead or nape gaps, keeps its flowing
volume cleanly below z=1.69 m under hats, and recolours with all 7 shop hair
colours while preserving the gold tie (`hair pin`).

Run:
  flatpak run --cwd="$PWD" org.blender.Blender -b --factory-startup \
    --python-exit-code 1 --python "$PWD/tools/blender/build_extra_hairs.py"
"""
import math
import os
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parents[2]
HAIR_DIR = ROOT / 'assets' / 'characters-refit' / 'hair'
# HAIR_OUT writes the GLBs elsewhere for review; sources are always read from HAIR_DIR.
OUT_DIR = Path(os.environ.get('HAIR_OUT', HAIR_DIR))
TAU = math.tau


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def import_hair_parts(filename, keep_names=None, drop_names=None):
    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(HAIR_DIR / filename))
    imported = [o for o in set(bpy.context.scene.objects) - before if o.type == 'MESH']
    kept = []
    for obj in imported:
        m = obj.matrix_world.copy()
        obj.parent = None
        obj.data.transform(m)
        obj.matrix_world = Matrix.Identity(4)
        drop = False
        if keep_names is not None and obj.name not in keep_names:
            drop = True
        if drop_names is not None and obj.name in drop_names:
            drop = True
        if drop:
            bpy.data.objects.remove(obj, do_unlink=True)
        else:
            kept.append(obj)
    # Remove any leftover empties.
    for o in list(bpy.context.scene.objects):
        if o.type != 'MESH':
            bpy.data.objects.remove(o, do_unlink=True)
    return kept


def _catmull_rom(pts, samples_per_seg=8):
    P = [Vector(p) for p in pts]
    out = []
    n = len(P)
    for j in range(n - 1):
        p0, p1 = P[max(0, j - 1)], P[j]
        p2, p3 = P[j + 1], P[min(n - 1, j + 2)]
        for k in range(samples_per_seg):
            t = k / samples_per_seg
            p = 0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                       + (-p0 + 3 * p1 - 3 * p2 + p3) * t * t * t)
            out.append((p, (j + t) / (n - 1)))
    out.append((P[-1], 1.0))
    return out


def make_lock_mesh(name, control_pts, widths, depths, mat, n_ring=14, samples=7, twist=0.0):
    """Sculpted tapered lens-profile hair lock with longitudinal strand UVs."""
    sampled = _catmull_rom(control_pts, samples)
    pts = [p for p, _t in sampled]
    ts = [t for _p, t in sampled]

    def interp(vals, t):
        pos = t * (len(vals) - 1)
        i0 = min(len(vals) - 2, int(pos))
        f = pos - i0
        return vals[i0] * (1.0 - f) + vals[i0 + 1] * f

    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new('UVMap')
    rings = []
    for idx, (c, t) in enumerate(zip(pts, ts)):
        tang = (pts[min(len(pts) - 1, idx + 1)] - pts[max(0, idx - 1)]).normalized()
        side = tang.cross(Vector((0, -1, 0)))
        if side.length < 0.05:
            side = tang.cross(Vector((1, 0, 0)))
        side.normalize()
        depth_v = tang.cross(side).normalized()
        if twist:
            ang = twist * t
            s2 = side * math.cos(ang) + depth_v * math.sin(ang)
            d2 = -side * math.sin(ang) + depth_v * math.cos(ang)
            side, depth_v = s2, d2
        w = max(0.0008, interp(widths, t))
        d = max(0.0006, interp(depths, t))
        ring = []
        for k in range(n_ring):
            a = k * TAU / n_ring
            # Ribbed almond/lens hair clump section (reads as sculpted strands, never tubes).
            ridge = 1.0 + 0.14 * math.cos(3 * a)
            x = math.cos(a) * w * ridge
            y = math.sin(a) * d * (0.88 + 0.18 * math.cos(2 * a))
            ring.append(bm.verts.new(c + side * x + depth_v * y))
        rings.append((ring, t))

    for j in range(len(rings) - 1):
        r0, t0 = rings[j]
        r1, t1 = rings[j + 1]
        for k in range(n_ring):
            nk = (k + 1) % n_ring
            try:
                f = bm.faces.new((r0[k], r0[nk], r1[nk], r1[k]))
                u0, u1 = k / n_ring, (k + 1) / n_ring
                for lp, (u, v) in zip(f.loops, ((u0, t0), (u1, t0), (u1, t1), (u0, t1))):
                    lp[uv_layer].uv = (u, v * 2.5)
            except ValueError:
                pass
    # Cap both ends cleanly.
    try:
        bm.faces.new(list(reversed(rings[0][0])))
    except ValueError:
        pass
    try:
        bm.faces.new(rings[-1][0])
    except ValueError:
        pass
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me); bm.free()
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    if mat:
        ob.data.materials.append(mat)
    return ob


def make_band_mesh(name, center, axis, radius, height, mat, bulge=0.18):
    """Clean sculpted gold hair tie / cuff (`hair pin` name keeps gold in build-items-3d.py!).

    `radius` is one radius or (across, up): a tie hugging a flattened bundle."""
    axis = Vector(axis).normalized()
    side = axis.cross(Vector((0, -1, 0)))
    if side.length < 0.05:
        side = axis.cross(Vector((1, 0, 0)))
    side.normalize()
    depth_v = axis.cross(side).normalized()
    across, up = radius if isinstance(radius, tuple) else (radius, radius)
    bm = bmesh.new()
    n_u, n_v = 36, 9
    rings = []
    for j in range(n_v):
        v = j / (n_v - 1) - 0.5
        swell = 1.0 + bulge * math.cos(v * math.pi)
        c = Vector(center) + axis * (v * height)
        rings.append([bm.verts.new(c + (side * (across * math.cos(i * TAU / n_u)) + depth_v * (up * math.sin(i * TAU / n_u))) * swell)
                      for i in range(n_u)])
    for j in range(n_v - 1):
        for i in range(n_u):
            ni = (i + 1) % n_u
            bm.faces.new((rings[j][i], rings[j][ni], rings[j + 1][ni], rings[j + 1][i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me); bm.free()
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    if mat:
        ob.data.materials.append(mat)
    return ob


def join_objects(obs, name):
    bpy.ops.object.select_all(action='DESELECT')
    for o in obs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = obs[0]
    if len(obs) > 1:
        bpy.ops.object.join()
    res = bpy.context.view_layer.objects.active
    res.name = name
    res.data.name = name
    return res


def export_glb(filename):
    bpy.ops.object.select_all(action='DESELECT')
    for o in bpy.context.scene.objects:
        if o.type == 'MESH':
            o.select_set(True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / filename
    bpy.ops.export_scene.gltf(filepath=str(out), export_format='GLB', use_selection=True,
                              export_apply=True, export_yup=True, export_animations=False)
    print(f'EXPORTED_HAIR {out.name} ({out.stat().st_size} bytes)')


def build_ponytail():
    """Queue de cheval: sleek combed crown, soft curtain fringe, lush high cascading ponytail + gold cuff."""
    clear_scene()
    base = import_hair_parts('bun.glb', drop_names={'knotted bun', 'hair pin'})
    hair_mat = base[0].data.materials[0] if base and base[0].data.materials else None

    # Ponytail root at high occiput (z=1.655, safely below z=1.69 hat cut plane!).
    root = Vector((0.0, 0.120, 1.652))
    tail_obs = []
    # Rich outer curtain of 12 layered wavy locks + 6 inner volume locks cascading down the back!
    for ring_idx, (count, r_spread, z_end_base, y_arc, w_scale) in enumerate((
        (12, 0.022, 1.245, 0.255, 1.00),
        (6,  0.011, 1.285, 0.215, 0.88),
    )):
        for k in range(count):
            a = k * TAU / count + ring_idx * 0.26
            ca, sa = math.cos(a), math.sin(a)
            # Slight natural length variation per lock for organic silhouette!
            wave_x = 0.014 * math.sin(k * 1.9 + ring_idx)
            z_end = z_end_base + 0.032 * math.sin(k * 2.3) - 0.015 * max(0.0, sa)
            pts = [
                root + Vector((ca * r_spread * 0.55, sa * r_spread * 0.35 - 0.008, 0.005)),
                root + Vector((ca * r_spread * 1.45, 0.048 + sa * r_spread * 0.85, 0.012 - 0.014 * (1 - sa) * 0.4)),
                Vector((ca * (0.048 + 0.016 * ring_idx) + wave_x * 0.5, y_arc + sa * 0.028, 1.525)),
                Vector((ca * 0.062 - wave_x, y_arc + 0.012 + sa * 0.024, 1.385)),
                Vector((ca * 0.044 + wave_x * 1.2, y_arc - 0.012 + sa * 0.018, z_end)),
            ]
            widths = [0.016 * w_scale, 0.024 * w_scale, 0.027 * w_scale, 0.021 * w_scale, 0.002]
            depths = [0.011 * w_scale, 0.016 * w_scale, 0.017 * w_scale, 0.013 * w_scale, 0.0015]
            tail_obs.append(make_lock_mesh(f'ponytail lock {ring_idx}_{k}', pts, widths, depths, hair_mat, n_ring=12, samples=6, twist=0.35 * ca))

    join_objects(tail_obs, 'ponytail cascading locks')
    # The gold tie hugs the gathered hair where the tail leaves the crown
    # (crown surface at y=0.115 on the midline): its front edge touches the
    # crown, its oval follows the flattened bundle, it tilts with the tail.
    make_band_mesh('ponytail gold hair pin cuff', Vector((0.0, 0.1235, 1.662)), Vector((0, 0.98, 0.20)),
                   (0.034, 0.0215), 0.015, hair_mat, bulge=0.08)
    export_glb('ponytail.glb')


BUILDERS = {'ponytail': build_ponytail}

if __name__ == '__main__':
    wanted = [name.strip() for name in os.environ.get('EXTRA_HAIRS', ','.join(BUILDERS)).split(',') if name.strip()]
    for name in wanted:
        BUILDERS[name]()
    print('EXTRA_HAIRS_BUILT', ','.join(wanted))

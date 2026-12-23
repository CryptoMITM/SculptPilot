# -*- coding: utf-8 -*-
"""
SculptPilot Unified Agent Workflow Tool (tools/workflow.py)

Single entrypoint for all automated inspection, profiling, window cutting,
and scene manipulation tasks via the SculptPilot chat bridge.

Usage:
  python tools/workflow.py inspect [--objects] [--geometry]
  python tools/workflow.py cut-windows --target IMP_Egg_TOP --source IMP_Discs_TOP --template IMP_Egg_BOT
  python tools/workflow.py render --view iso --out preview.png
"""

import argparse
import json
import os
import sys
import time
import traceback
from collections import defaultdict

# Ensure UTF-8 output in agent terminals
for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def run_inspect(args):
    import bpy
    from mathutils import Vector

    scene = bpy.context.scene
    res = {
        "scene": scene.name,
        "file": bpy.data.filepath,
        "unit_scale": scene.unit_settings.scale_length,
        "objects": [],
    }
    for o in scene.objects:
        d = {
            "name": o.name,
            "type": o.type,
            "colls": [c.name for c in o.users_collection],
            "parent": o.parent.name if o.parent else None,
            "loc": [round(v, 4) for v in o.location],
            "dims": [round(v, 4) for v in o.dimensions] if o.type == "MESH" else None,
            "hidden": o.hide_get(),
        }
        res["objects"].append(d)
    return res


def run_cut_windows(args):
    import bpy
    import bmesh
    from mathutils.bvhtree import BVHTree

    egg = bpy.data.objects.get(args.target)
    discs = bpy.data.objects.get(args.source)
    if not egg or not discs:
        raise RuntimeError(f"Target '{args.target}' or source '{args.source}' not found")

    me = egg.data
    dme = discs.data

    # 1. Group discs into components
    n2 = len(dme.vertices)
    par = list(range(n2))

    def f2(a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a

    for e in dme.edges:
        ra, rb = f2(e.vertices[0]), f2(e.vertices[1])
        if ra != rb:
            par[ra] = rb
    comps2 = defaultdict(list)
    for i in range(n2):
        comps2[f2(i)].append(i)

    def pca_axis(pts):
        import numpy as np

        P = np.array([tuple(p) for p in pts])
        c = P.mean(axis=0)
        w, vecs = np.linalg.eigh(np.cov((P - c).T))
        return Vector(vecs[:, 0]).normalized()

    def circle_fit(pts, axis, origin):
        import numpy as np

        u = axis.orthogonal().normalized()
        v = axis.cross(u)
        xs = np.array([(p - origin).dot(u) for p in pts])
        ys = np.array([(p - origin).dot(v) for p in pts])
        A = np.column_stack([xs, ys, np.ones_like(xs)])
        b = -(xs ** 2 + ys ** 2)
        sol, *_ = np.linalg.lstsq(A, b, rcond=None)
        a = -sol[0] / 2
        bb = -sol[1] / 2
        R = math.sqrt(max(0.0, a * a + bb * bb - sol[2]))
        return origin + u * a + v * bb, R

    bvh_top = BVHTree.FromObject(egg, bpy.context.evaluated_depsgraph_get())
    frames = []
    for idxs in comps2.values():
        pts = [dme.vertices[i].co.copy() for i in idxs]
        c = sum(pts, Vector()) / len(pts)
        out_dir = (c - Vector((0, 0, 0.012))).normalized()
        axis = out_dir
        S = []
        for it in range(6):
            S = []
            for i in idxs:
                v = dme.vertices[i]
                d = v.co - c
                h = d.dot(axis)
                rt = (d - axis * h).length
                if abs(v.normal.dot(axis)) < 0.4 and 0.0085 < rt < 0.0125:
                    S.append(v.co.copy())
            if len(S) < 20:
                break
            axis = pca_axis(S)
            if axis.dot(out_dir) < 0:
                axis = -axis
        c0, R = circle_fit(S, axis, c)
        for it in range(3):
            axis = pca_axis(S)
            if axis.dot(out_dir) < 0:
                axis = -axis
            c0, R = circle_fit(S, axis, c0)

        h1 = bvh_top.ray_cast(c0 + axis * 0.05, -axis, 0.1)
        h2 = bvh_top.ray_cast(c0 - axis * 0.08, axis, 0.16)
        if h1[0] is None or h2[0] is None:
            continue
        h_out = 0.05 - h1[3]
        h_in = h2[3] - 0.08
        frames.append({"c0": c0, "axis": axis, "h_out": h_out, "h_in": h_in})

    # 2. Build cutters
    R_OUT = 0.00442
    R_IN = 0.00523
    EXT = 0.003
    SEG = 64
    verts = []
    faces = []
    for fr in frames:
        c0 = fr["c0"]
        n = fr["axis"]
        h_out = fr["h_out"]
        h_in = fr["h_in"]
        t = h_out - h_in
        u = n.orthogonal().normalized()
        v = n.cross(u)
        ptop = c0 + n * (h_out + EXT)
        pbot = c0 + n * (h_in - EXT)
        base = len(verts)
        for k in range(SEG):
            a = 2 * math.pi * k / SEG
            off = u * math.cos(a) + v * math.sin(a)
            verts.append(tuple(ptop + off * R_OUT))
        for k in range(SEG):
            a = 2 * math.pi * k / SEG
            off = u * math.cos(a) + v * math.sin(a)
            verts.append(tuple(pbot + off * R_IN))
        for k in range(SEG):
            k2 = (k + 1) % SEG
            faces.append((base + k, base + k2, base + SEG + k2, base + SEG + k))
        faces.append(tuple(base + k for k in range(SEG - 1, -1, -1)))
        faces.append(tuple(base + SEG + k for k in range(SEG)))

    cme = bpy.data.meshes.new("CUT_Windows_Unified")
    cme.from_pydata(verts, [], faces)
    bmc = bmesh.new()
    bmc.from_mesh(cme)
    bmesh.ops.recalc_face_normals(bmc, faces=bmc.faces)
    if bmc.calc_volume(signed=True) < 0:
        bmesh.ops.reverse_faces(bmc, faces=bmc.faces)
    bmc.to_mesh(cme)
    bmc.free()
    cme.update()

    cutter = bpy.data.objects.get("CUT_Windows_Unified")
    if cutter:
        bpy.data.objects.remove(cutter, do_unlink=True)
    target_coll = egg.users_collection[0] if egg.users_collection else bpy.context.scene.collection
    cutter = bpy.data.objects.new("CUT_Windows_Unified", cme)
    target_coll.objects.link(cutter)
    cutter.hide_render = True

    # 3. Boolean on work copy
    work_mesh = egg.data.copy()
    work_obj = bpy.data.objects.new("_sculta_work", work_mesh)
    bpy.context.scene.collection.objects.link(work_obj)
    view_layer = bpy.context.view_layer
    for o in view_layer.objects:
        o.select_set(False)
    work_obj.select_set(True)
    view_layer.objects.active = work_obj

    mod = work_obj.modifiers.new("ScultaWindows", "BOOLEAN")
    mod.operation = "DIFFERENCE"
    mod.solver = "EXACT"
    mod.object = cutter
    view_layer.update()
    bpy.ops.object.modifier_apply(modifier=mod.name)

    # 4. Clean & validate
    bm = bmesh.new()
    bm.from_mesh(work_mesh)
    bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=0.000001)
    bm.to_mesh(work_mesh)
    nonman = sum(1 for e in bm.edges if len(e.link_faces) != 2)
    bound = sum(1 for e in bm.edges if len(e.link_faces) == 1)
    bm.free()

    if nonman == 0 and bound == 0:
        old_data = egg.data
        work_mesh.name = args.target
        egg.data = work_mesh
        view_layer.update()
        if old_data.users == 0:
            bpy.data.meshes.remove(old_data)
        bpy.data.objects.remove(work_obj, do_unlink=True)
        bpy.data.objects.remove(cutter, do_unlink=True)
        if cme.users == 0:
            bpy.data.meshes.remove(cme)
        return {"success": True, "discs": len(frames), "verts": len(egg.data.vertices)}
    else:
        bpy.data.objects.remove(work_obj, do_unlink=True)
        if work_mesh.users == 0:
            bpy.data.meshes.remove(work_mesh)
        return {"success": False, "nonman": nonman, "bound": bound}


def main():
    parser = argparse.ArgumentParser(description="SculptPilot Unified Workflow Tool")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("inspect", help="Inspect current Blender scene objects")

    p_cut = subparsers.add_parser("cut-windows", help="Cut disc windows into target shell")
    p_cut.add_argument("--target", default="IMP_Egg_TOP")
    p_cut.add_argument("--source", default="IMP_Discs_TOP")

    args = parser.parse_args()

    # When executed through the chat bridge, we print result as JSON
    try:
        if args.command == "inspect":
            res = run_inspect(args)
        elif args.command == "cut-windows":
            res = run_cut_windows(args)
        else:
            res = {"error": f"Unknown command {args.command}"}
        global result
        result = res
        print(json.dumps(res, ensure_ascii=False, indent=2))
    except Exception as exc:
        err = traceback.format_exc()
        global error
        error = err
        print(json.dumps({"success": False, "error": err}, ensure_ascii=False))
        sys.exit(1)


if __name__ == "__main__":
    main()

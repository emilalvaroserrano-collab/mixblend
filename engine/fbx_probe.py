"""Blender-side FBX probe. Run with: blender -b --factory-startup --python engine/fbx_probe.py -- <input_json> <output_jsonl>

Deterministic extraction of measurable animation metadata. No LLM calls, no invention.
Every numeric field is sampled from the imported Blender scene.
"""
import bpy
import json
import math
import os
import re
import sys
import traceback

M_PER_UNIT = 0.01  # Mixamo FBX is centimetre-based; documented assumption in config.
SAMPLE_COUNT = 24
KEY_BONES = [
    "Hips", "Spine", "Spine1", "Spine2", "Neck", "Head",
    "LeftShoulder", "LeftArm", "LeftForeArm", "LeftHand",
    "RightShoulder", "RightArm", "RightForeArm", "RightHand",
    "LeftUpLeg", "LeftLeg", "LeftFoot", "LeftToeBase",
    "RightUpLeg", "RightLeg", "RightFoot", "RightToeBase",
]


def resolve_bone(arm, short):
    # Mixamo FBX namespaces vary (mixamorig:, mixamorig6:, etc.); resolve by suffix.
    direct = arm.pose.bones.get(short)
    if direct is not None:
        return direct
    for pb in arm.pose.bones:
        if pb.name.split(":")[-1] == short:
            return pb
    return None


def vec(v, scale=1.0):
    return [round(float(x) * scale, 4) for x in v]


def pose_snapshot(arm, frame):
    snap = {}
    for short in KEY_BONES:
        pb = resolve_bone(arm, short)
        if pb is not None:
            snap[short] = vec(pb.matrix.translation, M_PER_UNIT)
    return snap


def probe(path, asset_id):
    rec = {
        "asset_id": asset_id,
        "schema_version": "1.0",
        "measured": {},
        "evidence": {"method": "blender_5_fbx_import_and_frame_sampling",
                     "limitations": []},
    }
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=path, use_anim=True, ignore_leaf_bones=False)
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    actions = list(bpy.data.actions)
    if not arms:
        rec["evidence"]["limitations"].append("no_armature_in_import")
        return rec

    arm = arms[0]
    bones = list(arm.data.bones)
    parent_map = {b.name: (b.parent.name if b.parent else None) for b in bones}
    def is_mixamo(n):
        return bool(re.match(r"^mixamorig\d*:", n)) or n in KEY_BONES

    has_prefix = any(is_mixamo(n) for n in parent_map)
    mixamo_bones = [n for n in parent_map if is_mixamo(n)]
    short_names = {n.split(":")[-1] for n in mixamo_bones}
    missing = sorted(set(KEY_BONES) - short_names)

    action = arm.animation_data.action if arm.animation_data else None
    if action is None and actions:
        action = actions[0]
    if action is None:
        rec["evidence"]["limitations"].append("no_action_found")
        return rec
    f_start = int(round(action.frame_range[0]))
    f_end = int(round(action.frame_range[1]))
    if f_end <= f_start:
        f_end = f_start + 1

    scene = bpy.context.scene
    hip = resolve_bone(arm, "Hips")
    lf = resolve_bone(arm, "LeftFoot")
    rf = resolve_bone(arm, "RightFoot")

    samples = []
    n = max(2, min(SAMPLE_COUNT, f_end - f_start + 1))
    frames = sorted(set([f_start, f_end] + [round(f_start + i * (f_end - f_start) / (n - 1)) for i in range(n)]))
    for f in frames:
        scene.frame_set(f)
        samples.append({
            "frame": f,
            "hips": vec(hip.matrix.translation, M_PER_UNIT) if hip else [],
            "left_foot": vec(lf.matrix.translation, M_PER_UNIT) if lf else [],
            "right_foot": vec(rf.matrix.translation, M_PER_UNIT) if rf else [],
        })

    hips_pts = [s["hips"] for s in samples if s["hips"]]
    first, last = hips_pts[0], hips_pts[-1]
    disp = [round(last[i] - first[i], 4) for i in range(3)]
    path = sum(math.dist(a, b) for a, b in zip(hips_pts, hips_pts[1:]))
    disp_mag = round(math.dist(first, last), 4)
    axis_idx = max(range(3), key=lambda i: abs(disp[i]))
    axis_names = ["X", "Y", "Z"]

    foot_z = [s["left_foot"][1] if s["left_foot"] else 0 for s in samples]
    foot_z_r = [s["right_foot"][1] if s["right_foot"] else 0 for s in samples]
    baseline = min(foot_z + foot_z_r) if (foot_z or foot_z_r) else 0.0
    tol = 0.03
    contact_l = sum(1 for z in foot_z if z <= baseline + tol)
    contact_r = sum(1 for z in foot_z_r if z <= baseline + tol)

    scene.frame_set(f_start)
    start_pose = pose_snapshot(arm, f_start)
    scene.frame_set(f_end)
    end_pose = pose_snapshot(arm, f_end)
    pose_delta = round(sum(math.dist(start_pose[k], end_pose[k])
                           for k in start_pose if k in end_pose), 4)

    rec["measured"] = {
        "blender_version": bpy.app.version_string,
        "armatures": [{"name": a.name, "bone_count": len(a.data.bones)} for a in arms],
        "bone_parent_map": parent_map,
        "bone_count": len(bones),
        "has_mixamo_prefix": bool(has_prefix),
        "mixamo_bone_count": len(mixamo_bones),
        "missing_common_bones": missing,
        "mesh_count": len(meshes),
        "mesh_names": [m.name for m in meshes][:12],
        "has_character_mesh": any(
            any(t in m.name.lower() for t in ("body", "mesh", "character", "head", "hair"))
            for m in meshes),
        "action_names": [a.name for a in actions[:8]],
        "frame_start": f_start,
        "frame_end": f_end,
        "frame_count": f_end - f_start + 1,
        "duration_frames": f_end - f_start,
        "scene_fps": scene.render.fps,
        "samples": samples,
        "root_motion": {
            "hips_displacement_m": disp,
            "hips_displacement_magnitude_m": disp_mag,
            "hips_path_length_m": round(path, 4),
            "dominant_axis": axis_names[axis_idx],
            "has_root_translation": disp_mag > 0.02,
        },
        "start_pose": start_pose,
        "end_pose": end_pose,
        "pose_delta_m": pose_delta,
        "foot_contact": {
            "left_contact_ratio": round(contact_l / len(samples), 3),
            "right_contact_ratio": round(contact_r / len(samples), 3),
            "baseline_foot_height_m": round(baseline, 4),
        },
        "meters_per_unit_assumption": M_PER_UNIT,
        "armature_object_scale": vec(arm.scale),
    }
    return rec


def main():
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(args) < 2:
        print("PROBE_USAGE: input.json output.jsonl", file=sys.stderr)
        sys.exit(2)
    with open(args[0], "r", encoding="utf-8") as fh:
        items = json.load(fh)
    with open(args[1], "a", encoding="utf-8") as out:
        for item in items:
            try:
                rec = probe(item["verified_path"], item["asset_id"])
                rec["status"] = "ok" if rec["measured"] else "partial"
            except Exception as exc:
                rec = {"asset_id": item["asset_id"], "schema_version": "1.0",
                       "measured": {}, "status": "error",
                       "error": str(exc)[:600],
                       "evidence": {"traceback": traceback.format_exc()[-1200:]}}
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            out.flush()


if __name__ == "__main__":
    main()

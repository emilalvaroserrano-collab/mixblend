"""Deterministic inspection of the produced .blend: sampled world-space pose evidence for QC.

Usage: blender -b --factory-startup --python engine/inspect_blend.py -- <job_dir>
"""
import bpy
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))
from blender_common import find_armature, bone_by_suffix  # noqa: E402


def main():
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    job_dir = os.path.abspath(args[0]) if args else os.path.join(ROOT, "jobs", "job_003_motion_validation")
    production = os.path.join(job_dir, "production.blend")
    if os.path.isfile(production):
        sys.path.insert(0, ROOT)
        from engine.narration_qc import inspect

        inspect(job_dir, production)
        return
    blend = os.path.join(ROOT, "output", "motion_validation.blend")
    bpy.ops.wm.open_mainfile(filepath=blend)
    scene = bpy.context.scene
    rig = find_armature()
    if rig is None:
        raise RuntimeError("no armature in blend")
    ground = bpy.data.objects.get("Stage_Ground")
    ground_z = ground.location.z if ground else 0.0

    def world(short):
        b = bone_by_suffix(rig, short)
        if not b:
            return None
        return [round(float(x), 4) for x in (rig.matrix_world @ rig.pose.bones[b.name].matrix.translation)]

    samples = []
    for f in range(scene.frame_start, scene.frame_end + 1, 15):
        scene.frame_set(f)
        samples.append({
            "frame": f, "t_seconds": round((f - 1) / scene.render.fps, 3),
            "rig_location": [round(float(x), 4) for x in rig.location],
            "rig_yaw_deg": round(math.degrees(rig.rotation_euler.z), 2),
            "hips": world("Hips"), "head": world("Head"),
            "left_foot": world("LeftFoot"), "right_foot": world("RightFoot"),
        })
    hips_z = [s["hips"][2] for s in samples if s["hips"]]
    feet_z = [z for s in samples for k in ("left_foot", "right_foot")
              if s[k] for z in [s[k][2]]]
    path = sum(math.dist(a["rig_location"], b["rig_location"]) for a, b in zip(samples, samples[1:]))
    yaw = [s["rig_yaw_deg"] for s in samples]
    effective = scene.render.fps / scene.render.fps_base
    info = {
        "schema_version": "1.0", "job_id": os.path.basename(job_dir), "agent_id": "quality-control",
        "effective_fps": effective, "fps": scene.render.fps, "fps_base": scene.render.fps_base,
        "scene_frame_start": scene.frame_start, "scene_frame_end": scene.frame_end,
        "duration_seconds": (scene.frame_end - scene.frame_start + 1) / effective,
        "sound_strips": [strip.name for strip in scene.sequence_editor.strips if strip.type == "SOUND"]
        if scene.sequence_editor else [],
        "nla_strip_timing": [
            {"name": strip.name, "start": strip.frame_start, "end": strip.frame_end,
             "source_frames": [strip.action_frame_start, strip.action_frame_end], "scale": strip.scale}
            for track in rig.animation_data.nla_tracks for strip in track.strips
        ] if rig.animation_data else [],
        "blend_path": blend, "frames_checked": len(samples), "ground_height_m": ground_z,
        "nla_tracks": len(rig.animation_data.nla_tracks) if rig.animation_data else 0,
        "mesh_objects": [o.name for o in bpy.data.objects if o.type == "MESH"],
        "camera": scene.camera.name if scene.camera else None,
        "measured": {
            "hips_height_min_m": round(min(hips_z), 4) if hips_z else None,
            "hips_height_max_m": round(max(hips_z), 4) if hips_z else None,
            "foot_height_min_m": round(min(feet_z), 4) if feet_z else None,
            "foot_height_max_m": round(max(feet_z), 4) if feet_z else None,
            "root_path_length_m": round(path, 4),
            "yaw_min_deg": round(min(yaw), 2), "yaw_max_deg": round(max(yaw), 2),
            "yaw_monotonic_segments": len(set(yaw)),
        },
        "samples": samples,
    }
    out = os.path.join(job_dir, "blend_pose_samples.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(info, fh, indent=1)
    print("POSE_SAMPLES=" + out)
    print("MEASURED=" + json.dumps(info["measured"]))


if __name__ == "__main__":
    main()

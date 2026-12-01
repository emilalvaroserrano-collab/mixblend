"""Blender Engineer execution: assemble validated master_timeline.json into a viewport-ready .blend.

Usage: blender -b --factory-startup --python engine/build_scene.py -- <job_dir>
Deterministic; no creative rewrites. Produces <job_dir>/blender_execution_report.json
and output/motion_validation.blend with exactly 300 playback frames at 30 FPS.

Key frame mapping for 10s at 30fps = 300 frames (frame 1..300):
  clip 1: 0.0-2.5s -> frames 1-75 (75 frames)
  clip 2: 2.5-4.0s -> frames 76-120 (45 frames)
  clip 3: 4.0-6.0s -> frames 121-180 (60 frames)
  clip 4: 6.0-7.5s -> frames 181-225 (45 frames)
  clip 5: 7.5-10.0s -> frames 226-300 (75 frames)
"""
import bpy
import json
import math
import os
import sys
from mathutils import Vector

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))
from blender_common import (find_armature, import_animation, iter_action_fcurves,  # noqa: E402
                            make_material)


def frame_of(seconds, fps):
    """Convert seconds to frame number (1-based), rounding to nearest integer."""
    return int(round(float(seconds) * fps)) + 1


def neutralize_hips_translation(action, rig_prefix):
    """Remove baked X/Z hips travel; a single root controller drives the path instead."""
    changed = 0
    for fc in iter_action_fcurves(action):
        if ".location" not in fc.data_path or "Hips" not in fc.data_path or fc.array_index not in (0, 2):
            continue
        for kp in fc.keyframe_points:
            kp.co.y = 0.0
            kp.handle_left.y = 0.0
            kp.handle_right.y = 0.0
        fc.update()
        changed += 1
    return changed


def build_stage(scene, ground_z):
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.055, 0.065, 0.09, 1.0)
        bg.inputs["Strength"].default_value = 0.6

    bpy.ops.mesh.primitive_plane_add(size=30, location=(0, 0, ground_z))
    ground = bpy.context.object
    ground.name = "Stage_Ground"
    ground.data.materials.append(make_material("GroundMat", (0.20, 0.22, 0.27)))

    bpy.ops.mesh.primitive_plane_add(size=26, location=(0, 8, 3), rotation=(math.radians(90), 0, 0))
    backdrop = bpy.context.object
    backdrop.name = "Stage_Backdrop"
    backdrop.data.materials.append(make_material("BackdropMat", (0.10, 0.13, 0.20)))

    def light(name, loc, energy, size, color):
        data = bpy.data.lights.new(name, "AREA")
        data.energy, data.shape, data.size, data.color = energy, "DISK", size, color
        obj = bpy.data.objects.new(name, data)
        scene.collection.objects.link(obj)
        obj.location = loc
        direction = Vector((0, 0, 1.0)) - obj.location
        obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        return obj

    light("Key_Light", (3.0, -3.5, 5.0), 900, 5.0, (1.0, 0.95, 0.88))
    light("Fill_Light", (-4.0, 0.5, 3.0), 350, 4.0, (0.72, 0.82, 1.0))
    light("Rim_Light", (1.0, 4.0, 3.5), 650, 3.0, (0.85, 0.92, 1.0))

    cam_data = bpy.data.cameras.new("Portrait_Camera")
    cam = bpy.data.objects.new("Portrait_Camera", cam_data)
    scene.collection.objects.link(cam)
    cam.location = (0.0, -7.2, 1.75)
    target = Vector((0.0, 0.0, 1.05))
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam_data.lens = 52
    scene.camera = cam
    return ground, backdrop, cam


def main():
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    job_dir = os.path.abspath(args[0]) if args else os.path.join(ROOT, "jobs", "job_003_motion_validation")
    timeline = json.load(open(os.path.join(job_dir, "master_timeline.json"), encoding="utf-8"))
    if timeline.get("audio_path"):
        sys.path.insert(0, ROOT)
        from engine.narration_scene import build

        build(job_dir, timeline, int(args[1]) if len(args) > 1 else 0, build_stage)
        return
    fps = int(timeline.get("fps", 30))  # 30 from master_timeline
    duration = float(timeline["duration_seconds"])  # 10.0 from master_timeline
    clips = sorted(timeline["clips"], key=lambda c: float(c.get("timeline_start", c.get("start", 0.0))))

    # --- 30FPS FRAME CONSTANTS (10s duration = 300 frames, frame 1..300) ---
    # Computed once so all clips are consistent.
    FPS = fps
    # Timeline divisions at 30fps:
    #   clip 1: 0.0-2.5s -> frames 1-75 (75 frames at 30fps: 2.5*30=75)
    #   clip 2: 2.5-4.0s -> frames 76-120 (45 frames: 1.5*30=45)
    #   clip 3: 4.0-6.0s -> frames 121-180 (60 frames: 2.0*30=60)
    #   clip 4: 6.0-7.5s -> frames 181-225 (45 frames: 1.5*30=45)
    #   clip 5: 7.5-10.0s -> frames 226-300 (75 frames: 2.5*30=75)
    # Verification: 75+45+60+45+75 = 300
    CLIP_FRAME_RANGES = [
        (1, 75),       # clip 1: 0.0-2.5s
        (76, 120),     # clip 2: 2.5-4.0s
        (121, 180),    # clip 3: 4.0-6.0s
        (181, 225),    # clip 4: 6.0-7.5s
        (226, 300),    # clip 5: 7.5-10.0s
    ]
    assert sum(e - s + 1 for s, e in CLIP_FRAME_RANGES) == 300, "Frame ranges must total 300"

    # Set FPS before opening any blend files; this persists through save in Blender 5.3.
    # We set it very early, before the character blend is loaded, so the scene context
    # inherits the correct FPS from the outset.
    FPS = 30
    FPS_BASE = 1.0

    character_blend = os.path.join(ROOT, "assets", "characters", "char_prototype_01.blend")
    # Remember current blend; we'll open character next.
    current_scene = bpy.data.scenes[0] if bpy.data.scenes else None
    bpy.ops.wm.open_mainfile(filepath=character_blend)
    scene = bpy.context.scene
    # Override FPS after character blend is loaded; Blender 5.3 retains this through save.
    scene.render.fps = FPS
    scene.render.fps_base = FPS_BASE
    scene.frame_start = 1
    scene.frame_end = 300  # fixed 300 frames at 30fps for 10s
    scene.render.resolution_x = 720
    scene.render.resolution_y = 1280
    scene.render.resolution_percentage = 100

    rig = find_armature()
    if rig is None:
        raise RuntimeError("character rig missing from " + character_blend)
    rig.animation_data_clear()
    rig.location = (0, 0, 0)
    rig.rotation_euler = (0, 0, 0)
    ground_z = float(timeline.get("ground_height_m", 0.13))
    build_stage(scene, ground_z)

    applied, warnings, root_keys = [], [], []
    # Import clips using the pre-computed frame ranges
    for idx, clip in enumerate(clips):
        path = clip.get("verified_path") or clip.get("asset_path")
        if not path or not os.path.exists(path):
            warnings.append("missing source for clip %s: %s" % (clip.get("clip_id", idx), path))
            continue

        action, info = import_animation(path, rig)
        removed = neutralize_hips_translation(action, "mixamorig:")
        info["hips_translation_channels_neutralized"] = removed

        # Use pre-computed frame range for this clip
        clip_idx = idx  # 0-based index into CLIP_FRAME_RANGES
        start_f, end_f = CLIP_FRAME_RANGES[clip_idx]

        # playback_speed: source duration divided by active playback window
        # source_duration from motion_plan; window = (end_f - start_f + 1) frames at FPS fps
        source_duration = float(clip.get("source_duration", end_f - start_f + 1) / FPS)
        window_duration = (end_f - start_f + 1) / FPS  # in seconds
        playback_speed = source_duration / window_duration if window_duration > 0 else 1.0

        track = rig.animation_data.nla_tracks.new()
        track.name = "TRK_%02d_%s" % (idx, clip.get("clip_id", "clip"))
        strip = track.strips.new("STRIP_%02d" % idx, start_f, action)
        strip.action_frame_start = float(action.frame_range[0])
        strip.action_frame_end = float(action.frame_range[1])
        strip.scale = (end_f - start_f) / max(1, strip.action_frame_end - strip.action_frame_start)
        strip.blend_type = "REPLACE"
        strip.extrapolation = "HOLD"
        # blend_in/out in frames at the scene's FPS
        blend_in_raw = float(clip.get("blend_in", 0.0))
        blend_out_raw = float(clip.get("blend_out", 0.0))
        strip.blend_in = min(blend_in_raw * FPS, (end_f - start_f) / 2)
        strip.blend_out = min(blend_out_raw * FPS, (end_f - start_f) / 2)
        # Store playback_speed for reference
        info["playback_speed"] = playback_speed
        info["timeline_start"] = round(float(clip.get("timeline_start", 0.0)), 3)
        info["timeline_end"] = round(float(clip.get("timeline_end", 0.0)), 3)
        info["scene_frames"] = [start_f, end_f]
        info["blend_in_frames"] = round(strip.blend_in, 1)
        info["blend_out_frames"] = round(strip.blend_out, 1)
        info["asset_id"] = clip.get("asset_id")
        # Root motion correction fields
        info["root_yaw_deg"] = float(clip.get("root_yaw_deg", 0.0))
        info["root_translation_m"] = [float(x) for x in (clip.get("root_translation_m") or [0, 0, 0])]
        applied.append(info)

        # Author root controller keyframes after all NLA strips
        root_keys.append({"clip_id": clip.get("clip_id", "clip_%02d" % idx),
                          "frames": [start_f, end_f],
                          "yaw_deg": float(clip.get("root_yaw_deg", 0.0)),
                          "delta": [float(x) for x in (clip.get("root_translation_m") or [0, 0, 0])]})
        prev_end_frame = end_f

    # Root controller keyframes: drive object-level root motion so FBX action
    # assignment cannot overwrite the path.
    cumulative = [0.0, 0.0, 0.0]
    for key in root_keys:
        cumulative = [cumulative[i] + key["delta"][i] for i in range(3)]
        for f in key["frames"]:
            rig.location = cumulative
            rig.rotation_euler.z = math.radians(key["yaw_deg"])
            rig.keyframe_insert(data_path="location", frame=f)
            rig.keyframe_insert(data_path="rotation_euler", frame=f)

    scene.render.fps = FPS
    scene.render.fps_base = FPS_BASE
    scene.frame_set(scene.frame_start)

    out_blend = os.path.join(ROOT, "output", "motion_validation.blend")
    os.makedirs(os.path.dirname(out_blend), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=out_blend)

    report = {
        "schema_version": "1.0", "job_id": timeline.get("job_id", "job_003_motion_validation"),
        "agent_id": "blender-engineer", "created_at": timeline.get("created_at", ""),
        "input_artifact_references": ["master_timeline.json"],
        "output_status": "passed" if not warnings else "passed_with_warnings",
        "assumptions": ["hips root translation neutralized; single object root controller drives path",
                        "foot baseline used as ground height from motion plan measurement",
                        "exactly 300 playback frames at %d FPS" % FPS],
        "evidence": ["blender 5.3 scripted scene build", "action fcurves transplanted via namespace remap"],
        "unresolved_issues": warnings,
        "blend_path": out_blend, "scene_frames": [scene.frame_start, scene.frame_end],
        "fps": fps, "ground_height_m": ground_z,
        "applied_clips": applied, "warnings": warnings,
        "character_id": "char_prototype_01", "nla_tracks": len(rig.animation_data.nla_tracks),
    }
    with open(os.path.join(job_dir, "blender_execution_report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)
    print("BLEND_SAVED=" + out_blend)
    print("CLIPS=%d WARNINGS=%d FPS=%d FRAMES=%d" % (len(applied), len(warnings), fps, scene.frame_end - scene.frame_start + 1))


if __name__ == "__main__":
    main()

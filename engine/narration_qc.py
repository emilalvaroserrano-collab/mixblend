"""Inspect saved Blender data and evaluate motion independently of the assembler."""
from hashlib import file_digest, sha256
import math
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view

from blender_common import iter_action_fcurves, pose_world
from engine.production_plan import artifact, read_json


def inspect(job_dir, blend):
    job = Path(job_dir)
    timeline = read_json(job / "master_timeline.json")
    execution = read_json(job / "blender_execution_report.json")
    fps, duration = timeline["fps"], timeline["duration_seconds"]
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    scene = bpy.context.scene
    rig = bpy.data.objects.get("Character_Rig")
    body = bpy.data.objects.get("Character_Body")
    checks, defects = {}, []

    def check(name, passed, details, repair, asset_id=None):
        checks[name] = {"status": bool(passed), "details": details}
        if not passed:
            defect = {"check": name, "evidence": details, "suggested_fix": repair}
            if asset_id:
                defect["asset_id"] = asset_id
            defects.append(defect)

    effective = scene.render.fps / scene.render.fps_base
    frame_count = scene.frame_end - scene.frame_start + 1
    actual_duration = frame_count / effective
    timeline_duration_error = actual_duration - duration
    check("effective_fps", math.isclose(fps, effective, abs_tol=0.0001),
          {"target": fps, "fps": scene.render.fps, "fps_base": scene.render.fps_base,
           "effective_fps": effective}, "Reapply the playback FPS after all FBX imports.")
    check("timeline_duration", scene.frame_start == 1 and -1e-7 <= timeline_duration_error < 1 / fps + 1e-7,
          {"start": scene.frame_start, "end": scene.frame_end, "frames": frame_count,
           "blender_seconds": actual_duration, "measured_narration_seconds": duration,
           "frame_rounding_seconds": timeline_duration_error},
          "Build frames 1 through ceil(decoded audio duration × FPS).")
    audio = [strip for strip in scene.sequence_editor.strips if strip.type == "SOUND"] if scene.sequence_editor else []
    strip = audio[0] if len(audio) == 1 else None
    audio_info = {"sound_strip_count": len(audio), "sync_mode": scene.sync_mode}
    audio_covered = False
    if strip is not None:
        path = Path(bpy.path.abspath(strip.sound.filepath))
        packed = strip.sound.packed_file
        audio_sha = sha256(packed.data if packed else path.read_bytes()).hexdigest() if packed or path.is_file() else None
        strip_duration = (strip.frame_final_end - strip.frame_final_start) / effective
        audio_info.update(start_frame=strip.frame_final_start, end_frame_exclusive=strip.frame_final_end,
                          strip_seconds=strip_duration, muted=strip.mute, packed=bool(packed),
                          original_bytes_match=audio_sha == timeline["audio_sha256"])
        audio_covered = (strip.frame_final_start == scene.frame_start and not strip.mute and strip.volume > 0
                         and abs(strip_duration - duration) <= 1 / fps + 0.001
                         and strip.frame_final_end <= scene.frame_end + 2
                         and audio_info["original_bytes_match"])
    check("audio_coverage", audio_covered and scene.sync_mode == "AUDIO_SYNC", audio_info,
          "Reattach the job copy of the original narration at frame 1 with audio sync.")

    character_ok = bool(rig and body and any(m.type == "ARMATURE" and m.object == rig for m in body.modifiers))
    check("character_consistency", character_ok,
          {"rig": rig.name if rig else None, "mesh": body.name if body else None,
           "character_id": timeline["character"]["character_id"]},
          "Restore the verified character and its armature modifier.")
    nla = {}
    if rig and rig.animation_data:
        for track in rig.animation_data.nla_tracks:
            for action_strip in track.strips:
                name = track.name.split()[0]
                curves = list(iter_action_fcurves(action_strip.action)) if action_strip.action else []
                nla[name] = {"track": track.name, "action": action_strip.action.name if action_strip.action else None,
                             "start": action_strip.frame_start, "end": action_strip.frame_end,
                             "action_slot": action_strip.action_slot.identifier if action_strip.action_slot else None,
                             "mapped_bone_curves": sum("pose.bones[" in curve.data_path for curve in curves),
                             "activated": not track.mute and not action_strip.mute,
                             "animated_time": action_strip.use_animated_time,
                             "time_curve_count": len(action_strip.fcurves)}
    for clip in timeline["clips"]:
        clip_id = clip["clip_id"]
        details = nla.get(clip_id, {})
        error = next((warning for warning in execution["warnings"] if warning["clip_id"] == clip_id), None)
        valid = (details and details["action_slot"] and details["mapped_bone_curves"] >= 20
                 and details["activated"] and details["animated_time"] and details["time_curve_count"]
                 and abs(details["start"] - (1 + round(clip["timeline_start"] * fps))) < 0.1
                 and details["end"] + 0.01 >= 1 + round(clip["timeline_end"] * fps))
        check("skeletal_assignment_" + clip_id, valid, error or details,
              "Select another compatible registry asset for this performance.", clip["asset_id"])

    samples = []
    bones = ("Hips", "Head", "LeftHand", "RightHand", "LeftToeBase", "RightToeBase")
    maximum_pose_step = maximum_root_step = maximum_foot_speed = 0.0
    sliding_frames = floating_frames = penetrating_frames = invisible_frames = moving_frames = 0
    worst_pose_frame, worst_foot_frame = None, None
    if rig:
        prior = None
        for frame in range(scene.frame_start, scene.frame_end + 1):
            scene.frame_set(frame)
            depsgraph = bpy.context.evaluated_depsgraph_get()
            evaluated = rig.evaluated_get(depsgraph)
            root = evaluated.matrix_world.translation.copy()
            points = [pose_world(evaluated, bone) for bone in bones]
            local = [point - root for point in points]
            toe = min(points[4].z, points[5].z)
            floating_frames += toe > 0.095
            penetrating_frames += toe < -0.015
            camera = scene.camera.evaluated_get(depsgraph) if scene.camera else None
            if camera:
                coordinates = [world_to_camera_view(scene, camera, point) for point in points]
                visible = all(p.z > 0 and 0.015 <= p.x <= 0.985 and 0.025 <= p.y <= 0.975 for p in coordinates)
            else:
                visible = False
            invisible_frames += not visible
            if prior:
                last_root, last_points, last_local = prior
                root_step = (root - last_root).length
                pose_step = max((a - b).length for a, b in zip(local, last_local))
                moving_frames += pose_step > 0.00045
                maximum_root_step = max(maximum_root_step, root_step)
                if pose_step > maximum_pose_step:
                    maximum_pose_step, worst_pose_frame = pose_step, frame
                supports = []
                for a, b in zip(last_points[4:], points[4:]):
                    if max(a.z, b.z) <= 0.052 and abs(a.z - b.z) <= 0.015:
                        supports.append(math.hypot(a.x - b.x, a.y - b.y) * effective)
                if supports:
                    slip = min(supports)
                    sliding_frames += slip > 0.36
                    if slip > maximum_foot_speed:
                        maximum_foot_speed, worst_foot_frame = slip, frame
            prior = root, points, local
            if (frame - 1) % max(1, fps // 2) == 0 or frame == scene.frame_end:
                mesh_floor = None
                if body:
                    evaluated_body = body.evaluated_get(depsgraph)
                    mesh_floor = min((evaluated_body.matrix_world @ vertex.co).z
                                     for vertex in evaluated_body.data.vertices)
                samples.append({"frame": frame, "time": (frame - 1) / effective,
                                "joints_world": {bone: [round(float(v), 4) for v in point]
                                                 for bone, point in zip(bones, points)},
                                "lowest_mesh_z": mesh_floor, "camera_visible": visible})
    check("evaluated_motion", moving_frames >= max(1, frame_count * 0.12),
          {"moving_frames": moving_frames, "total_frames": frame_count, "movement_threshold_m": 0.00045},
          "Replace static or unassigned actions with evaluated skeletal performance.")
    check("root_continuity", maximum_root_step <= 0.12,
          {"max_step_m": maximum_root_step, "limit_m_per_frame": 0.12},
          "Rebuild the continuous root motion path.")
    check("transition_continuity", maximum_pose_step <= 0.23,
          {"max_joint_step_m": maximum_pose_step, "worst_frame": worst_pose_frame,
           "limit_m_per_frame": 0.23}, "Blend overlapping actions or replace discontinuous motion.")
    mesh_min = min((s["lowest_mesh_z"] for s in samples if s["lowest_mesh_z"] is not None), default=None)
    check("floor_contact", penetrating_frames == 0 and floating_frames == 0 and mesh_min is not None and mesh_min >= -0.09,
          {"penetrating_frames": penetrating_frames, "floating_frames": floating_frames,
           "sampled_mesh_min_z": mesh_min, "mesh_tolerance_m": 0.09},
          "Recalibrate world Z from evaluated toes and the deforming mesh.")
    check("foot_sliding", sliding_frames <= max(2, frame_count * 0.13),
          {"suspect_frames": sliding_frames, "max_support_toe_speed_mps": maximum_foot_speed,
           "worst_frame": worst_foot_frame, "support_speed_threshold_mps": 0.36, "max_fraction": 0.13},
          "Replace walking motion or adjust planted-foot compensation.")
    check("camera_visibility", invisible_frames == 0,
          {"invisible_frames": invisible_frames, "camera_count": len({m.camera for m in scene.timeline_markers if m.camera})},
          "Widen the camera and verify its tracking path.")
    check("environment_assembled", bool(bpy.data.objects.get("Stage_Ground")) and bool(scene.world),
          {"background_type": timeline["environment"]["background_type"],
           "symbols": [obj.name for obj in scene.objects if obj.name.startswith("Narrative Symbol")]},
          "Rebuild the chosen procedural stage or backdrop.")
    status = "failed" if defects else "passed"
    artifact(job, "blend_pose_samples.json", "quality-control",
             {"blend_path": str(blend), "samples": samples}, evidence=["Evaluated poses from a fresh Blender process."])
    subjective = {
        "status": "pending_visual_review",
        "criteria": ["Narrative-to-motion accuracy", "visual staging", "emotional naturalness",
                     "perceptible foot slip", "intended metaphor representation"],
    }
    visual_review = job / "visual_review.json"
    if visual_review.is_file():
        visual = read_json(visual_review)
        with Path(blend).open("rb") as stream:
            current = file_digest(stream, "sha256").hexdigest()
        if visual.get("blend_sha256") == current:
            subjective.update(status=visual["status"], artifact=visual_review.name,
                              full_motion_visual_review=visual["full_motion_visual_review"])
    artifact(job, "quality_report.json", "quality-control", {
        "status": status, "defects": defects, "checks": checks, "subjective_review": subjective,
    }, ["master_timeline.json", "blender_execution_report.json", "blend_pose_samples.json"],
       ["Blender reopened the saved project in an independent process."], defects, status)
    print(f"QUALITY {status} checks={len(checks)} defects={len(defects)}")

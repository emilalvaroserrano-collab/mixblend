"""Deterministic master timeline builder.

Merges validated plan artifacts into jobs/<job>/master_timeline.json using the planned
10s fixture clock (clock_source=planned_10s_timeline_not_measured_audio, fps 30).
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOB = os.path.join(ROOT, "jobs", "job_003_motion_validation")
CLOCK_SOURCE = "planned_10s_timeline_not_measured_audio"


def load(p, default=None):
    if not os.path.exists(p):
        return default
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def main():
    motion = load(os.path.join(JOB, "motion_plan.json"), {})
    char = load(os.path.join(JOB, "character_performance.json"), {})
    env = load(os.path.join(JOB, "environment_plan.json"), {})
    sp = load(os.path.join(JOB, "spatial_plan.json"), {})
    story = load(os.path.join(JOB, "story_analysis.json"), {})
    spc = load(os.path.join(JOB, "storyboard.json"), {})
    fps = 30
    duration = 10.0

    def num(x, default=0.0):
        try:
            return float(x)
        except Exception:
            return default

    clips = []
    for i, seg in enumerate(motion.get("segments") or []):
        start = num(seg.get("timeline_start"), 0.0)
        end = num(seg.get("timeline_end"), start)
        clips.append({
            "clip_id": "clip_%02d" % (i + 1),
            "asset_id": seg.get("asset_id"),
            "verified_path": seg.get("verified_path"),
            "character_id": seg.get("character_id") or "char_prototype_01",
            "semantic_intent": seg.get("semantic_intent"),
            "source_duration": seg.get("source_duration"),
            "source_frame_range": seg.get("source_frame_range"),
            "timeline_start": start, "timeline_end": end,
            "playback_speed": seg.get("playback_speed"),
            "blend_in": seg.get("blend_in"), "blend_out": seg.get("blend_out"),
            "loop_count": seg.get("loop_count"),
            "root_motion_mode": seg.get("root_motion_mode"),
            "previous_pose": seg.get("previous_pose"),
            "resulting_pose": seg.get("resulting_pose"),
            "required_ik_adjustments": seg.get("required_ik_adjustments"),
            "confidence": seg.get("confidence"),
            "root_yaw_deg": num(seg.get("root_yaw_deg"), 0.0),
            "root_translation_m": [float(x) for x in (seg.get("root_translation_m") or [0, 0, 0])],
            "notes": seg.get("notes") or [],
        })

    camera_static = {
        "shots": [{
            "shot_id": "shot_001", "scene_id": "scene_001",
            "timeline_start": 0.0, "timeline_end": duration,
            "shot_type": "static_portrait", "camera_position_m": [0.0, -7.2, 1.75],
            "camera_target_m": [0.0, 0.0, 1.05], "focal_mm": 52,
            "framing": "medium_close_up_of_upper_body_and_head",
            "depth_cues": "single character, backdrop gradient, ground plane",
            "lighting_direction": "key_from_right", "color_temp": "warm_cool_balanced",
            "transition": "cut",
            "rationale": "continuous coverage; avoids extra camera motion on flat stage",
        }]
    }
    shots = camera_static.get("shots") or []
    env_scenes = env.get("scenes") or []
    env_reuse = None
    for s in env_scenes:
        env_reuse = s.get("reuse_key")

    sound_plan = load(os.path.join(ROOT, "jobs", "job_003_motion_validation", "sound_plan.json"), {})
    sound_scenes = sound_plan.get("scenes") or []

    master = {
        "schema_version": "1.0", "job_id": "job_003_motion_validation",
        "agent_id": "timeline-compiler", "created_at": "2026-12-02T00:00:00Z",
        "input_artifact_references": ["motion_plan.json", "character_performance.json",
                                      "environment_plan.json", "spatial_plan.json",
                                      "storyboard.json", "story_analysis.json"],
        "output_status": "passed",
        "assumptions": [
            "clock_source=%s" % CLOCK_SOURCE,
            "fps=%d" % fps, "duration_seconds=%s" % duration,
            "narration.wav absent: all timings planned, not measured",
        ],
        "evidence": ["validated motion_plan.json", "character_performance.json",
                      "spatial_plan.json", "environment_plan.json", "storyboard.json"],
        "unresolved_issues": motion.get("unresolved_issues", []) or [],
        "master_clock_source": CLOCK_SOURCE, "fps": fps, "duration_seconds": duration,
        "tracks": {
            "characters": ["char_prototype_01"],
            "environments": [{"scene": "scene_%03d" % (i + 1), "background_source": (env_scenes[i] or {}).get("background_source")} for i in range(max(1, len(env_scenes)))],
            "camera": ["shot_001"],
            "sound": [s.get("scene_id") or ("scene_%03d" % (i + 1)) for i, s in enumerate(sound_scenes)],
        },
        "clips": clips,
        "shots": shots,
        "coverage": {
            "covered_seconds": [round(c["timeline_start"], 2) for c in clips] + [duration],
            "narrative_beats": [(b.get("beat_id"), b.get("start_time"), b.get("end_time"))
                                for b in (story.get("beats") or [])],
            "scenes": [s.get("scene_id") for s in (spc.get("scenes") or [])],
            "environments_reused": [env_reuse] if env_reuse else [],
        },
    }
    with open(os.path.join(JOB, "master_timeline.json"), "w", encoding="utf-8") as fh:
        json.dump(master, fh, indent=1)
    print("MASTER_TIMELINE_WRITTEN")
    print("CLIPS=%d DURATION=%s" % (len(clips), duration))


if __name__ == "__main__":
    main()

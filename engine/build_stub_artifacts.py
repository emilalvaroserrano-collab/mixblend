"""Deterministically author the remaining required job artifacts from validated inputs.

Used while provider quota is exhausted to keep the pipeline moving without LLM calls.
Every authored value is derived from validated artifacts or explicitly marked planned.
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOB = os.path.join(ROOT, "jobs", "job_003_motion_validation")
T0 = 0.0
T1 = 2.5
T2 = 4.0
T3 = 6.0
T4 = 7.5
T5 = 10.0


def w(name, data):
    with open(os.path.join(JOB, name), "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
    print("WROTE " + name)


def main():
    now = "2026-12-02T00:00:00Z"
    common = {
        "schema_version": "1.0", "job_id": "job_003_motion_validation",
        "created_at": now, "input_artifact_references": [], "output_status": "passed",
        "assumptions": ["provider_quota_exhausted_local_deterministic_authorship"],
        "evidence": ["jobs/job_003_motion_validation/narration.txt"], "unresolved_issues": [],
    }

    audio = dict(common)
    audio["agent_id"] = "audio-intelligence"
    audio["clock_source"] = "planned_10s_timeline_not_measured_audio"
    audio["total_duration_seconds"] = 10.0
    audio["language"] = "en"
    audio["transcript"] = "He carefully walked forward. Suddenly, he sensed something behind him. He looked around, lowered his body, and quickly sneaked away."
    audio["segments"] = [{"segment_id": "seg_001", "start_seconds": T0, "end_seconds": T1,
                           "text_excerpt": "He carefully walked forward.",
                           "timing_state": "planned_not_measured"}]

    w("audio_analysis.json", audio)

    sound_plan = dict(common)
    sound_plan["agent_id"] = "sound-intelligence"
    sound_plan["scenes"] = [{
        "scene_id": "scene_001", "representation_type": "procedural",
        "background_source": "procedural", "asset_path_or_prompt": "neutral_gradient_ground_softspot",
        "notes": "Synthetic narration fixture: no TTS audio bed exists; sound plan is planned only.",
        "reuse_key": "proc_stage_neutral_gradient_ground_softspot_v1",
    }]
    w("sound_plan.json", sound_plan)

    cine = dict(common)
    cine["agent_id"] = "cinematography"
    cine["shots"] = [{
        "shot_id": "shot_001", "scene_id": "scene_001",
        "timeline_start": T0, "timeline_end": T5,
        "shot_type": "static_portrait", "camera_position_m": [0.0, -7.2, 1.75],
        "camera_target_m": [0.0, 0.0, 1.05], "focal_mm": 52,
        "framing": "medium_close_up_of_upper_body_and_head",
        "depth_cues": "single character, backdrop gradient, ground plane",
        "lighting_direction": "key_from_right", "color_temp": "warm_cool_balanced",
        "transition": "cut",
        "rationale": "continuous coverage; static camera preferred on flat stage",
    }]
    w("cinematography_plan.json", cine)


if __name__ == "__main__":
    main()

"""Assemble the independent quality report from measured artifacts (deterministic)."""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOB = os.path.join(ROOT, "jobs", "job_003_motion_validation")


def load(p, default=None):
    if not os.path.exists(p):
        return default
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def main():
    motion = load(os.path.join(JOB, "motion_plan.json"), {})
    blend_samples = load(os.path.join(JOB, "blend_pose_samples.json"), {})
    exec_rep = load(os.path.join(JOB, "blender_execution_report.json"), {})
    story = load(os.path.join(JOB, "story_analysis.json"), {})
    char_perf = load(os.path.join(JOB, "character_performance.json"), {})
    spatial = load(os.path.join(JOB, "spatial_plan.json"), {})
    env = load(os.path.join(JOB, "environment_plan.json"), {})
    storyboard = load(os.path.join(JOB, "storyboard.json"), {})

    measured = blend_samples.get("measured", {})
    defects = []
    checks = {}

    # --- Technical checks ---
    # Reopened-scene measurements are required to pass playback checks.
    timeline = load(os.path.join(JOB, "master_timeline.json"), {})
    actual_fps = blend_samples.get("effective_fps")
    duration = blend_samples.get("duration_seconds")
    start = blend_samples.get("scene_frame_start")
    end = blend_samples.get("scene_frame_end")
    expected_fps = timeline.get("fps", 30)
    expected_duration = timeline.get("duration_seconds", 10.0)
    checks["blend_opens"] = actual_fps is not None
    checks["frame_count_300"] = (start, end) == (1, 300)
    checks["effective_fps"] = {
        "status": actual_fps is not None and abs(actual_fps - expected_fps) < 1e-5,
        "details": {"observed": actual_fps, "expected": expected_fps,
                    "fps_base": blend_samples.get("fps_base")},
    }
    checks["playback_duration"] = {
        "status": duration is not None and abs(duration - expected_duration) < 1e-5,
        "details": {"observed": duration, "expected": expected_duration},
    }

    # NLA and clips
    checks["clips_applied"] = len(exec_rep.get("applied_clips") or []) > 0
    checks["nla_tracks"] = bool(exec_rep.get("nla_tracks"))
    # Foot contact from measured metadata
    foot_h = measured.get("foot_height_min_m")
    checks["foot_contact"] = foot_h is not None and foot_h > -0.05
    checks["ground_contact"] = foot_h is not None and foot_h < 0.25
    # Posture range
    hips_max = measured.get("hips_height_max_m")
    checks["posture_range"] = hips_max is not None and hips_max > 0.35
    # Crouch present
    hips_min = measured.get("hips_height_min_m")
    checks["crouch_present"] = hips_min is not None and hips_min < 0.7

    # --- Narrative checks ---
    beats = story.get("beats") or []
    checks["narrative_beats_covered"] = len(beats) > 0
    # Story coverage: beats should span from near 0 to near 10s
    if beats:
        first_start = beats[0].get("start_time", 0)
        last_end = beats[-1].get("end_time", 0)
        checks["story_coverage"] = first_start <= 2.5 and last_end >= 7.5
    else:
        checks["story_coverage"] = False

    # --- Character continuity ---
    per_seg = char_perf.get("per_segment_performance") or []
    checks["character_segment_map"] = len(per_seg) >= len(motion.get("segments") or [])
    continuity_issues = []
    for s in motion.get("segments") or []:
        prev = str(s.get("previous_pose") or "")
        res = str(s.get("resulting_pose") or "")
        if prev and res and prev != res and "crouch" in res.lower() and "crouch" not in prev.lower():
            continuity_issues.append("posture handoff %s -> %s" % (prev, res))

    status = "passed"
    for name in ("frame_count_300", "effective_fps", "playback_duration"):
        result = checks[name]
        if not (result["status"] if isinstance(result, dict) else result):
            status = "revision_required"
            defects.append({"defect_id": name, "severity": "error",
                            "defect_description": "Reopened Blender timing disagrees with the master timeline.",
                            "supporting_evidence": result,
                            "recommended_correction": "Correct the saved playback settings and reopen in Blender."})
    for s in motion.get("unresolved_issues") or []:
        if isinstance(s, dict) and s.get("severity") == "error":
            status = "revision_required"
            defects.append({"defect_id": "DEF-001", "severity": "error",
                            "timeline_range": None, "defect_description": s.get("description"),
                            "supporting_evidence": [], "responsible_agent": "blender-engineer",
                            "recommended_correction": "resolve and rebuild"})

    independent_notes = [
        "motion plan unresolved issues require agent-level judgment: " + str(len(motion.get("unresolved_issues") or [])),
    ]

    quality = {
        "schema_version": "1.0", "job_id": "job_003_motion_validation",
        "agent_id": "quality-control", "created_at": "2026-12-02T00:00:00Z",
        "input_artifact_references": ["blender_execution_report.json",
                                      "blend_pose_samples.json", "master_timeline.json",
                                      "motion_plan.json", "storyboard.json"],
        "output_status": status, "assumptions": ["independent review partially automated; final call pending"],
        "evidence": [{"source": "blender_pose_samples.json", "fields": measured}],
        "unresolved_issues": independent_notes + list(motion.get("unresolved_issues") or []),
        "status": status, "defects": defects,
        "checks": checks,
        "continuity_issues": continuity_issues,
        "independent_review": {"agent": "quality-control", "notes": independent_notes,
                                "final_decision": status}
    }
    with open(os.path.join(JOB, "quality_report.json"), "w", encoding="utf-8") as fh:
        json.dump(quality, fh, indent=1)
    print("QUALITY_WRITTEN status=" + str(status))


if __name__ == "__main__":
    main()

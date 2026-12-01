"""Deterministic artifact validation: schema shape, timing, and asset-reference checks.

Usage: python3 engine/validate_artifacts.py <job_dir> [--report out.json]
"""
import argparse
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
COMMON = ["schema_version", "job_id", "agent_id", "output_status"]
REQUIRED = {
    "audio_analysis.json": ["clock_source", "total_duration_seconds", "segments"],
    "story_analysis.json": ["beats", "global_interpretation"],
    "storyboard.json": ["scenes"],
    "character_performance.json": ["characters", "per_segment_performance"],
    "motion_plan.json": ["segments", "motion_gaps"],
    "environment_plan.json": ["scenes"],
    "spatial_plan.json": ["characters", "anchors"],
    "cinematography_plan.json": ["shots"],
    "master_timeline.json": ["duration_seconds", "fps", "tracks", "clips"],
    "blender_execution_report.json": ["blend_path", "applied_clips", "warnings"],
    "quality_report.json": ["status", "defects", "checks"],
}
ASSET_KEYS = ("verified_path", "asset_id")


def load_registry():
    path = os.path.join(ROOT, "registry", "animation_registry.json")
    if not os.path.exists(path):
        return {}, set(), set()
    data = json.load(open(path, encoding="utf-8"))
    by_id = {a["asset_id"]: a for a in data.get("assets", [])}
    paths = {os.path.realpath(a["verified_path"]) for a in data.get("assets", [])}
    return by_id, paths, set(by_id)


def walk_objects(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk_objects(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk_objects(v)


def validate(job_dir):
    by_id, valid_paths, ids = load_registry()
    issues = []
    checked = []
    for filename, keys in REQUIRED.items():
        path = os.path.join(job_dir, filename)
        if not os.path.exists(path):
            issues.append({"severity": "error", "artifact": filename, "message": "missing file"})
            continue
        try:
            data = json.load(open(path, encoding="utf-8"))
        except Exception as exc:
            issues.append({"severity": "error", "artifact": filename, "message": "invalid JSON: %s" % exc})
            continue
        checked.append(filename)
        for key in COMMON:
            if key not in data:
                issues.append({"severity": "error", "artifact": filename, "message": "missing common field: " + key})
        for key in keys:
            if key not in data:
                issues.append({"severity": "error", "artifact": filename, "message": "missing field: " + key})
        for obj in walk_objects(data):
            for k in ASSET_KEYS:
                if k not in obj or not isinstance(obj[k], str):
                    continue
                val = obj[k]
                if k == "verified_path":
                    if not os.path.exists(val):
                        issues.append({"severity": "error", "artifact": filename,
                                       "message": "verified_path does not exist: " + val})
                elif val.startswith("anim_") and val not in ids:
                    issues.append({"severity": "error", "artifact": filename,
                                   "message": "unknown asset_id: " + val})
        if filename == "audio_analysis.json" and data.get("clock_source") == "decoded_original_narration":
            from engine.audio_analyzer import validate_analysis

            try:
                validate_analysis(data)
            except (TypeError, ValueError, KeyError) as exc:
                issues.append({"severity": "error", "artifact": filename, "message": str(exc)})
        if filename == "master_timeline.json" and data.get("audio_path"):
            duration = data.get("duration_seconds")
            fps = data.get("fps")
            audio = os.path.join(job_dir, data["audio_path"])
            if not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0:
                issues.append({"severity": "error", "artifact": filename, "message": "invalid audio duration"})
            if not isinstance(fps, int) or fps <= 0 or not os.path.isfile(audio):
                issues.append({"severity": "error", "artifact": filename, "message": "invalid FPS or narration path"})
            if isinstance(duration, (int, float)) and duration > 0:
                for key, start_key, end_key in (("clips", "timeline_start", "timeline_end"),
                                                 ("shots", "start_time", "end_time")):
                    cursor = 0.0
                    for item in data.get(key, []):
                        start, end = item.get(start_key), item.get(end_key)
                        valid = (isinstance(start, (int, float)) and isinstance(end, (int, float))
                                 and 0 <= start < end <= duration + 1e-6
                                 and abs(start - cursor) < 1e-6)
                        if not valid:
                            issues.append({"severity": "error", "artifact": filename,
                                           "message": f"Non-contiguous or out-of-range {key} timing."})
                            break
                        cursor = end
                    if abs(cursor - duration) > 1e-6:
                        issues.append({"severity": "error", "artifact": filename,
                                       "message": f"{key} does not cover the complete audio duration."})
        if filename == "master_timeline.json":
            dur = data.get("duration_seconds")
            for clip in data.get("clips", []):
                for k in ("start", "end"):
                    if k in clip and not (0 <= clip[k] <= float(dur or 0) + 0.01):
                        issues.append({"severity": "error", "artifact": filename,
                                       "message": "clip time out of range: %s=%s" % (k, clip[k])})
                if isinstance(clip.get("start"), (int, float)) and isinstance(clip.get("end"), (int, float)):
                    if clip["end"] <= clip["start"]:
                        issues.append({"severity": "error", "artifact": filename,
                                       "message": "non-positive clip duration"})
            clips = sorted([c for c in data.get("clips", []) if "start" in c], key=lambda c: c["start"])
            for a, b in zip(clips, clips[1:]):
                if b["start"] < a["end"] - 0.35:
                    issues.append({"severity": "warning", "artifact": filename,
                                   "message": "large unsupported clip overlap %.2fs" % (a["end"] - b["start"])})
    return {"schema_version": "1.0", "job_dir": job_dir, "checked_artifacts": checked,
            "registry_assets": len(ids), "issue_count": len(issues), "issues": issues,
            "status": "passed" if not any(i["severity"] == "error" for i in issues) else "failed"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job_dir")
    ap.add_argument("--report")
    args = ap.parse_args()
    result = validate(os.path.abspath(args.job_dir))
    out = args.report or os.path.join(args.job_dir, "validation_report.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=1)
    print(json.dumps({"status": result["status"], "issues": result["issue_count"], "report": out}))
    sys.exit(0 if result["status"] == "passed" else 1)


if __name__ == "__main__":
    main()

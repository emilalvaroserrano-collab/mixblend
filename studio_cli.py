"""Studio CLI entry points.

Implements the required commands:
- /studio-status      — overall system status
- /studio-index       — asset registry status
- /studio-search-motion — query animation registry by criteria
- /studio-test-motion — test a specific animation segment
- /studio-audio <path> — narration-driven Blender production
- /studio-review <job> — quality review for a job
- /studio-resume <job> — resume a job from checkpoint
"""
import json
import os
import sys

# ── ROOT resolution ──────────────────────────────────────────────────────────

ROOT = os.path.dirname(os.path.abspath(__file__))

sys.path.insert(0, os.path.join(ROOT, "engine"))

import argparse


# ── /studio-status ───────────────────────────────────────────────────────────

def cmd_status():
    """Show overall system status: agents, registries, outputs, blockers."""
    import json

    # Registry stats: load from the JSON (SQLite-backed but exported as JSON)
    stats_path = os.path.join(ROOT, "registry", "registry_stats.json")
    if os.path.exists(stats_path):
        with open(stats_path, encoding="utf-8") as f:
            rstats = json.load(f)
    else:
        rstats = {"total": 0, "status_counts": {}, "tag_counts_top": {}, "posture_counts_top": {}}

    # Agent count from logs
    delegation_path = os.path.join(ROOT, "logs", "delegation_report.json")
    if os.path.exists(delegation_path):
        with open(delegation_path, encoding="utf-8") as f:
            dep = json.load(f)
        agent_count = dep.get("agents", dep.get("agent_count", "unknown"))
    else:
        agent_count = "unknown"

    # Key outputs check (all in jobs/job_003_motion_validation/)
    job_dir = os.path.join(ROOT, "jobs", "job_003_motion_validation")
    outputs = {
        "master_timeline": os.path.exists(os.path.join(job_dir, "master_timeline.json")),
        "motion_plan": os.path.exists(os.path.join(job_dir, "motion_plan.json")),
        "blend_file": os.path.exists(os.path.join(ROOT, "output", "motion_validation.blend")),
        "quality_report": os.path.exists(os.path.join(job_dir, "quality_report.json")),
        "blender_report": os.path.exists(os.path.join(job_dir, "blender_execution_report.json")),
    }

    # QC status
    qc_path = os.path.join(job_dir, "quality_report.json")
    qc_status = "not_generated"
    if os.path.exists(qc_path):
        with open(qc_path, encoding="utf-8") as f:
            qc = json.load(f)
        qc_status = qc.get("status", "unknown")

    # Unresolved blockers from metrics
    metrics_path = os.path.join(ROOT, "logs", "metrics.json")
    blockers = []
    if os.path.exists(metrics_path):
        with open(metrics_path, encoding="utf-8") as f:
            m = json.load(f)
        blockers = m.get("unresolved_blockers", [])

    # Summary
    print("=== STUDIO STATUS ===")
    print("Agents discovered: %s" % agent_count)
    print("FBX assets indexed: %d / %d" % (rstats.get("status_counts", {}).get("ok", 0), rstats.get("total", 0)))
    print("QC status: %s" % qc_status)
    print()
    print("Required outputs:")
    for name, present in outputs.items():
        status = "PRESENT" if present else "MISSING"
        print("  %s: %s" % (name, status))
    print()
    print("Legacy fixture notes (from its metrics):")
    if blockers:
        for b in blockers[:5]:  # show first 5
            print("  - %s: %s" % (b.get("artifact", "unknown"), b.get("issue", "")[:80]))
    else:
        print("  None")
    print()
    from pathlib import Path
    from providers import status_report

    for kind, provider in status_report()["providers"].items():
        print(f"{kind}: {provider['provider']} (configured={provider['configured']})")
    production_jobs = sorted(Path(ROOT, "jobs").glob("job_*/quality_report.json"),
                             key=lambda path: path.stat().st_mtime, reverse=True)
    for report in production_jobs[:5]:
        with report.open(encoding="utf-8") as stream:
            quality = json.load(stream)
        print(f"{report.parent.name}: {quality['status']}")


# ── /studio-index ────────────────────────────────────────────────────────────

def cmd_index():
    """Show asset registry indexing status and statistics."""
    import json

    from engine.index_assets import STATS_PATH, DETAIL_PATH

    # Load stats from the SQLite-indexed JSON
    if os.path.exists(STATS_PATH):
        with open(STATS_PATH, encoding="utf-8") as f:
            rstats = json.load(f)
    else:
        rstats = {"total": 0, "status_counts": {}, "tag_counts_top": {}, "posture_counts_top": {}}

    print("=== ASSET REGISTRY STATS ===")
    print("Total assets: %d" % rstats.get("total", 0))
    print("Status counts: %s" % rstats.get("status_counts", {}))
    print()
    print("Top tags:")
    tag_counts = rstats.get("tag_counts_top", {})
    for tag, count in sorted(tag_counts.items(), key=lambda x: x[1], reverse=True)[:15]:
        print("  %s: %d" % (tag, count))
    print()
    print("Top postures:")
    # Quick count from detail registry
    if os.path.exists(DETAIL_PATH):
        with open(DETAIL_PATH, encoding="utf-8") as f:
            d = json.load(f)
        from collections import Counter
        posture_counts = Counter(a.get("semantic", {}).get("posture", "unknown") for a in d["assets"])
        for posture, count in sorted(posture_counts.items(), key=lambda x: x[1], reverse=True)[:10]:
            print("  %s: %d" % (posture, count))
    print()
    print("Registry detail stats:")
    if os.path.exists(DETAIL_PATH):
        with open(DETAIL_PATH, encoding="utf-8") as f:
            d = json.load(f)
        with_hip_data = sum(1 for a in d["assets"] if a.get("measured", {}).get("hips_height_min_m"))
        with_foot_data = sum(1 for a in d["assets"] if a.get("measured", {}).get("foot_contact"))
        print("  Assets with hips height data: %d/%d" % (with_hip_data, len(d["assets"])))
        print("  Assets with foot contact data: %d/%d" % (with_foot_data, len(d["assets"])))
        # Sample action names from first 20 assets
        all_actions = set()
        for a in d["assets"][:20]:
            for an in a.get("measured", {}).get("action_names", []) or []:
                all_actions.add(an)
        print("  Sample action names: %s" % ", ".join(sorted(all_actions))[:100])


# ── /studio-search-motion ────────────────────────────────────────────────────

def cmd_search_motion():
    """Search the animation registry by criteria (posture, direction, energy, duration)."""
    import json
    from collections import Counter

    from engine.index_assets import DETAIL_PATH

    parser = argparse.ArgumentParser(description="Search animation registry by criteria")
    parser.add_argument("--posture", default=None,
                        help="Posture label (e.g. crouched, standing)")
    parser.add_argument("--direction", default=None,
                        help="Locomotion direction (e.g. forward, backward, in_place)")
    parser.add_argument("--energy", default=None,
                        help="Energy level (e.g. low, medium, high)")
    parser.add_argument("--min-duration", type=float, default=None,
                        help="Minimum duration in seconds")
    parser.add_argument("--max-duration", type=float, default=None,
                        help="Maximum duration in seconds")
    parser.add_argument("--limit", type=int, default=20,
                        help="Maximum results to show")
    parser.add_argument("--sort-by", choices=["duration", "energy", "posture"],
                        default="duration",
                        help="Sort results by")
    args = parser.parse_args()

    if not os.path.exists(DETAIL_PATH):
        print("ERROR: registry detail not found at %s" % DETAIL_PATH)
        return

    d = json.load(open(DETAIL_PATH, encoding="utf-8"))
    assets = d["assets"]

    # Filter by criteria
    results = []
    for asset in assets:
        m = asset.get("measured", {})
        s = asset.get("semantic", {})

        match = True

        # Posture filter
        # Posture filter (accept both --posture and --poster arg names)
        poster_val = getattr(args, "posture", None)
        if poster_val is None:
            match = False
        else:
            poster = s.get("posture", "").lower() if s else ""
            if poster_val.lower() not in poster:
                match = False

        # Direction filter
        if args.direction is not None:
            direction = s.get("locomotion_direction", "").lower() if s else ""
            if args.direction.lower() not in direction:
                match = False

        # Energy filter
        if args.energy is not None:
            energy = s.get("energy", "").lower() if s else ""
            if args.energy.lower() not in energy:
                match = False

        # Duration filter (using frame_count / scene_fps)
        if args.min_duration is not None and m:
            dur = m.get("duration_frames", 0) / m.get("scene_fps", 30)
            if dur < args.min_duration:
                match = False

        if args.max_duration is not None and m:
            dur = m.get("duration_frames", 0) / m.get("scene_fps", 30)
            if dur > args.max_duration:
                match = False

        if match:
            results.append({
                "asset_id": asset["asset_id"],
                "duration_s": round((m.get("duration_frames", 0) / m.get("scene_fps", 30)), 2) if m else 0,
                "posture": s.get("posture", ""),
                "direction": s.get("locomotion_direction", ""),
                "energy": s.get("energy", ""),
                "loopable": s.get("loopable_candidate", False),
            })

    # Sort
    if args.sort_by == "duration":
        results.sort(key=lambda x: x["duration_s"])
    elif args.sort_by == "energy":
        results.sort(key=lambda x: x["energy"] or "", reverse=True)
    elif args.sort_by == "posture":
        results.sort(key=lambda x: x["posture"] or "")

    # Show results
    print("=== MOTION SEARCH RESULTS (limit %d) ===" % args.limit)
    print("Filters: posture=%s, direction=%s, energy=%s, duration=[%s, %s] seconds" %
            (args.posture, args.direction, args.energy,
             args.min_duration or "0", args.max_duration or "inf"))
    print()
    for r in results[:args.limit]:
        print("  %s  |  %.1fs  |  post=%s  |  dir=%s  |  energy=%s  |  loopable=%s"
              % (r["asset_id"], r["duration_s"], r["posture"], r["direction"], r["energy"], r["loopable"]))


# ── /studio-test-motion ─────────────────────────────────────────────────────

def cmd_test_motion():
    """Test a specific animation segment against the master timeline."""
    import json

    parser = argparse.ArgumentParser(description="Test motion segment")
    parser.add_argument("--beat", type=int, default=1,
                        help="Beat index (1-5)")
    parser.add_argument("--job-dir", default=None,
                        help="Job directory (default: jobs/job_003_motion_validation)")
    args = parser.parse_args()

    job_dir = args.job_dir or os.path.join(ROOT, "jobs", "job_003_motion_validation")

    # Load master timeline
    timeline_path = os.path.join(job_dir, "master_timeline.json")
    if not os.path.exists(timeline_path):
        print("ERROR: master_timeline.json not found at %s" % timeline_path)
        return

    timeline = json.load(open(timeline_path, encoding="utf-8"))
    fps = int(timeline.get("fps", 30))
    duration = float(timeline.get("duration_seconds", 10.0))

    # Load motion plan
    motion_path = os.path.join(job_dir, "motion_plan.json")
    if not os.path.exists(motion_path):
        print("ERROR: motion_plan.json not found at %s" % motion_path)
        return

    motion = json.load(open(motion_path, encoding="utf-8"))

    # Find the segment for the requested beat
    target_beat = None
    for seg in motion.get("segments", []):
        bid = seg.get("beat_id", "")
        try:
            beat_num = int(bid.split("_")[1])
            if beat_num == args.beat:
                target_beat = seg
                break
        except (IndexError, ValueError):
            pass

    if not target_beat:
        print("ERROR: No segment found for beat %d" % args.beat)
        # Show available segments
        for seg in motion.get("segments", []):
            print("  %s: action=%s asset=%s frames=[%d,%d]" % (
                seg.get("beat_id", "?"),
                seg.get("action", "NONE"),
                seg.get("asset_id", "NONE"),
                seg.get("timeline_start", "?"),
                seg.get("timeline_end", "?")))
        return

    # Display segment details
    print("=== MOTION TEST: Beat %d ===" % args.beat)
    print("Timeline range: %.1fs - %.1fs (frames %d - %d at %dfps)"
          % (target_beat["timeline_start"], target_beat["timeline_end"],
             int(target_beat["timeline_start"] * fps),
             int(target_beat["timeline_end"] * fps), fps))
    print("Action: %s" % target_beat.get("action", "NONE"))
    print("Asset ID: %s" % target_beat.get("asset_id", "NONE"))
    print("Root yaw correction: %.1f°" % target_beat.get("root_yaw_deg", 0))
    print("Root translation: [%s, %s, %s]" % tuple(target_beat.get("root_translation_m", [0, 0, 0])))
    print("Blend in/out: %.1f / %.1f frames" % (target_beat.get("blend_in", 0), target_beat.get("blend_out", 4.5)))
    print("Playback speed: %.2fx" % target_beat.get("playback_speed", 1.0))
    print("Head gaze: %s" % target_beat.get("head_gaze", "forward"))
    print("Layered gestures: %s" % ", ".join(target_beat.get("layered_gestures", []) or ["none"]))
    print("Foot lock: %s" % target_beat.get("foot_lock", True))

    # Check for unresolved issues
    unresolved = motion.get("unresolved_issues", [])
    beat_unresolved = [u for u in unresolved if u.get("beat_id", "").endswith(str(args.beat) or "")]
    if beat_unresolved:
        print()
        print("Unresolved issues for this beat:")
        for u in beat_unresolved:
            print("  - %s: %s" % (u.get("beat_id", "?"), u.get("description", "")[:100]))
    else:
        print()
        print("No unresolved issues for this beat.")


# ── /studio-audio ────────────────────────────────────────────────────────────

def cmd_studio_audio():
    from engine.audio_production import audio_command

    audio_command()


# ── /studio-review ───────────────────────────────────────────────────────────

def cmd_studio_review():
    """Check the saved project in a fresh Blender process."""
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Review the reopened scene")
    parser.add_argument("job_id", help="Job directory name")
    parser.add_argument("--type", choices=["full", "quick"], default="quick")
    parser.add_argument("--auto-fix", action="store_true")
    args = parser.parse_args()
    job = Path(ROOT, "jobs", args.job_id).resolve()
    if job.parent != Path(ROOT, "jobs") or not job.is_dir():
        parser.error("Job not found.")
    review_job(job, args.type == "full", args.auto_fix)


def review_job(job, full=False, auto_fix=False):
    from engine.audio_production import blender_run, resume_job
    from engine.build_quality_report import main as fixture_qc
    from engine.production_plan import read_json

    try:
        blender_run(job, "inspect_blend")
        if job.name == "job_003_motion_validation":
            fixture_qc()
        report = read_json(job / "quality_report.json")
        if report["status"] != "passed" and auto_fix and (job / "production.blend").is_file():
            resume_job(job, "all")
            report = read_json(job / "quality_report.json")
        if full:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(f"{job.name}: {report['status']}, {len(report['defects'])} defects")
            print(job / "quality_report.json")
        if report["status"] != "passed":
            raise SystemExit(1)
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None


def cmd_studio_resume():
    """Resume a previously staged production job."""
    from pathlib import Path
    from engine.audio_production import blender_run, resume_job
    from engine.animation_intelligence import build_motion_plan

    parser = argparse.ArgumentParser(description="Resume a production job")
    parser.add_argument("job_id", help="Job directory name")
    parser.add_argument("--stage", choices=["all", "animation", "blend", "quality", "audio"], default="all")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    job = Path(ROOT, "jobs", args.job_id).resolve()
    if job.parent != Path(ROOT, "jobs") or not job.is_dir():
        parser.error("Job not found.")
    try:
        if job.name == "job_003_motion_validation":
            if args.stage in ("all", "animation"):
                build_motion_plan(job_dir=str(job))
            if args.stage in ("all", "blend"):
                blender_run(job, "build_scene")
            if args.stage in ("all", "quality") or args.verify:
                review_job(job)
        else:
            resume_job(job, args.stage)
            if args.verify and args.stage in ("audio", "blend"):
                review_job(job)
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None


# ── CLI dispatcher ────────────────────────────────────────────────────────────

def main():
    """Dispatch to the appropriate studio command."""
    if len(sys.argv) < 2:
        print("""Mixamo Studio CLI.

Commands:
  studio-status       — overall system status
  studio-index        — asset registry status and stats
  studio-search-motion — search animation registry by criteria
  studio-test-motion  — test a specific animation segment
  studio-audio <path> — narration-driven Blender production
  studio-auto         — research, review, synthesize, and animate narration
  studio-review <job> — quality review for a job
  studio-resume <job> — resume a job from checkpoint

Run each command with --help for details.
""")
        return

    command = sys.argv[1]

    # Replace argv so that sub-command parsers (which call parse_args()
    # defaulting to sys.argv[1:]) only see their own arguments, not the
    # top-level "studio-*" command name.
    sys.argv = [command] + sys.argv[2:]

    if command == "studio-status":
        cmd_status()
    elif command == "studio-index":
        cmd_index()
    elif command == "studio-search-motion":
        cmd_search_motion()
    elif command == "studio-test-motion":
        cmd_test_motion()
    elif command == "studio-audio":
        cmd_studio_audio()
    elif command == "studio-auto":
        from engine.auto_production import auto_command

        auto_command()
    elif command == "studio-review":
        cmd_studio_review()
    elif command == "studio-resume":
        cmd_studio_resume()
    else:
        print("Unknown command: %s" % command)
        print("Run 'studio-status' for overview or 'studio <command> --help' for command details.")


if __name__ == "__main__":
    main()

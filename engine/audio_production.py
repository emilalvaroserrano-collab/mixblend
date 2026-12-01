"""Run the narration-driven production stages as a recoverable isolated job."""
from argparse import ArgumentParser
from datetime import datetime, timezone
from hashlib import file_digest
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
from time import perf_counter
from uuid import uuid4

from engine.audio_analyzer import FORMATS, measure_duration, transcribe
from engine.production_plan import (
    CHARACTER, ROOT, SKINNED_CHARACTER, artifact, direct, interpret, plan_motion, read_json,
)
from engine.validate_artifacts import validate as validate_artifacts
from providers import get_provider


def new_job(mode, source):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    directory = ROOT / "jobs" / f"job_{mode}_{stamp}_{uuid4().hex[:8]}"
    directory.mkdir(parents=True)
    artifact(directory, "job_context.json", "main-director", {"mode": mode, "source": source},
             status="started")
    return directory


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def import_narration(job, path):
    source = Path(path).expanduser().resolve(strict=True)
    if not source.is_file() or source.suffix.lower() not in FORMATS:
        raise ValueError("A WAV, MP3 or M4A file is required.")
    measure_duration(source)
    dest = job / ("narration" + source.suffix.lower())
    with source.open("rb") as original, dest.open("xb") as copy:
        shutil.copyfileobj(original, copy)
    return dest


def align_symbol_events(audio, story, direction):
    """Resolve a supported prop action against an actual lexical or phrase cue."""
    moves = direction["performances"]
    figure = story["global_interpretation"]["figurative_language"].lower()
    if "stone" not in figure or not any(beat["symbol"] == "stones" for beat in moves):
        return []
    for segment in audio["segments"]:
        if not re.search(r"\b(drop(?:ped|s)?|release[ds]?|let go of)\b.{0,35}\bstones?\b",
                         segment["text"].lower()):
            continue
        word = next((item for item in segment["words"] if item["start"] is not None and
                     item["text"].lower().strip(".,") in
                     {"drop", "dropped", "drops", "released", "releases", "release", "let"}), None)
        return [{"symbol": "release_stones", "time": word["start"] if word else segment["start"],
                 "source": "Whisper word offset" if word else "Whisper phrase offset",
                 "transcript_excerpt": segment["text"],
                 "intent": "Externalize letting go of the burdens represented by the stones.",
                 "recovery_time": next((phrase["start"] for phrase in audio["segments"]
                                        if phrase["start"] >= segment["start"] and
                                        re.search(r"\bfelt free\b", phrase["text"].lower())), None)}]
    return []


def select_character():
    characters = ROOT / "assets" / "characters"
    for character_id in (SKINNED_CHARACTER, CHARACTER):
        rig = characters / (character_id + ".blend")
        if rig.is_file():
            return {"character_id": character_id, "rig_path": str(rig),
                    "skin_type": "textured_weighted_humanoid" if character_id == SKINNED_CHARACTER
                    else "procedural_fallback"}
    raise ValueError("No Blender character rig is installed.")


def plan_stage(job, story, direction, metrics, duration, events):
    representation = direction["representation"]
    background = {
        "plain_white": "plain_white", "plain_black": "plain_black", "spotlight_stage": "spotlight",
        "abstract_background": "abstract_illustration", "procedural_3d": "procedural_3d",
    }.get(representation, direction["environment"])
    scene = {"scene_id": "scene_01", "background_type": background,
             "start_time": 0, "end_time": duration, "image_path": None}
    scene_issues = []
    if representation in ("generated_background", "hybrid_2_5d"):
        image = get_provider("image").generate_image(direction["image_prompt"], job / "background.png")
        scene["image_provider_status"] = image.status
        if image.status == "ok":
            scene["image_path"] = image.output_path
            scene["image_metadata"] = image.metadata
        else:
            scene_issues.append("Generated image unavailable. Used planned procedural backdrop: " + str(image.reason))
    artifact(job, "environment_plan.json", "environment-intelligence", {"scenes": [scene]},
             ["storyboard.json"], issues=scene_issues)

    lead = {**select_character(), "narrative_role": direction["lead_character"]}
    performances = []
    for planned, beat in zip(direction["performances"], story["beats"]):
        if planned["mode"] == "neutral" and re.search(
            r"\b(walk(?:ing|ed|s)?|stroll(?:ing|ed|s)?) (?:together )?(?:through|in|along|down|across)\b",
            beat["event"].lower(),
        ):
            planned = {**planned, "mode": "walk"}
        offset = {"lead": -0.20, "onset": 0.0, "reaction": 0.17}[planned["cue"]]
        performances.append({**planned, "start_time": beat["start_time"], "end_time": beat["end_time"],
                             "cue_time": min(duration, max(0.0, beat["start_time"] + offset)),
                             "character_id": lead["character_id"], "physical_state": beat["physical_state"],
                             "character_intention": beat["character_intention"]})
    for event in events:
        recovery = event.get("recovery_time")
        if recovery is None:
            continue
        opening = next((item for item in reversed(performances) if item["cue_time"] <= recovery), None)
        if opening and recovery > opening["cue_time"] + 0.6 and duration - recovery > 0.7:
            performances.append({**opening, "beat_id": "payoff_relief", "start_time": recovery,
                                 "end_time": duration, "cue_time": recovery, "cue": "onset",
                                 "mode": "relieved", "gaze": "forward", "symbol": "none",
                                 "emotion": "relief", "posture": "upright, shoulders and hands relaxed",
                                 "audience_view": "The lead relaxes after letting go of both burdens."})
            performances.sort(key=lambda item: item["cue_time"])
        for performance in performances:
            if performance["cue_time"] >= recovery:
                performance.update(mode="relieved", gaze="forward", symbol="none",
                                   posture="upright, shoulders and hands relaxed", emotion="relief")
    storyboard = [{**performance, "scene_id": f"scene_{index + 1:02d}",
                   "representation_type": representation}
                  for index, performance in enumerate(performances)]
    artifact(job, "storyboard.json", "creative-director", {
        "scenes": storyboard, "representation": representation,
        "visual_rationale": direction["visual_rationale"], "reasoning": metrics, "symbol_events": events,
    }, ["story_analysis.json"])
    artifact(job, "character_performance.json", "character-intelligence", {
        "characters": [lead], "per_segment_performance": performances,
        "rig_validation": "Performed in Blender using source bone data and evaluated motion.",
    }, ["storyboard.json", "story_analysis.json"])
    artifact(job, "spatial_plan.json", "spatial-intelligence", {
        "characters": [lead], "anchors": [{"id": "actor_origin", "position_m": [0, 0, 0]}],
        "planned_symbols": [{key: item[key] for key in ("beat_id", "symbol", "cue_time", "end_time")}
                            for item in performances if item["symbol"] != "none"],
        "offscreen_interaction": "Lead reaction and gaze; one character rig in the current package.",
    }, ["character_performance.json", "environment_plan.json"])
    shots = []
    for index, performance in enumerate(performances):
        start = 0.0 if not shots else performance["cue_time"]
        if shots and (performance["framing"] == shots[-1]["framing"]
                      or start - shots[-1]["start_time"] < 1.2 or duration - start < 0.7):
            continue
        if shots:
            shots[-1]["end_time"] = start
        shots.append({"shot_id": f"shot_{index + 1:02d}", "framing": performance["framing"],
                      "start_time": start, "end_time": duration, "transition": "cut",
                      "beat_id": performance["beat_id"]})
    artifact(job, "cinematography_plan.json", "cinematography", {"shots": shots}, ["storyboard.json"])
    return lead, performances, scene, shots


def blender_run(job, stage, *args):
    blender = os.environ.get("BLENDER_EXECUTABLE") or shutil.which("blender")
    if not blender:
        raise ValueError("Blender executable is required.")
    log = job / (stage + ".log")
    with log.open("a", encoding="utf-8") as stream:
        result = subprocess.run(
            [blender, "-b", "--factory-startup", "--python-exit-code", "1",
             "--python", str(ROOT / "engine" / (stage + ".py")), "--", str(job), *args],
            stdout=stream, stderr=subprocess.STDOUT, timeout=900)
    if result.returncode:
        print(log.read_text(encoding="utf-8", errors="replace")[-2200:], file=sys.stderr)
        raise ValueError(f"Blender stage {stage} failed; see {log}.")


def assemble(job, narration, audio, timings, no_open=False):
    fps = int(read_json(ROOT / "config/studio.json")["render"]["fps"])
    duration = audio["total_duration_seconds"]
    now = perf_counter()
    story, story_metrics = interpret(job, audio)
    direction, direction_metrics = direct(job, story, get_provider("image").readiness()["configured"])
    timings["reasoning"] = perf_counter() - now

    now = perf_counter()
    events = align_symbol_events(audio, story, direction)
    lead, performances, scene, shots = plan_stage(job, story, direction, direction_metrics, duration, events)
    timings["sequencing"] = perf_counter() - now

    exclusions = set()
    corrections = []
    for attempt in range(3):
        now = perf_counter()
        motion = plan_motion(job, performances, duration, fps, exclusions, lead["character_id"])
        timings["retrieval"] = timings.get("retrieval", 0) + perf_counter() - now
        now = perf_counter()
        artifact(job, "master_timeline.json", "timeline-compiler", {
            "master_clock_source": audio["clock_source"], "duration_seconds": duration, "fps": fps,
            "audio_path": narration.name, "audio_sha256": digest(narration),
            "clips": motion["segments"], "representations": direction["representation"],
            "performances": performances, "shots": shots, "environment": scene, "character": lead,
            "symbol_events": events,
            "tracks": {"characters": [lead["character_id"]], "environments": [scene["scene_id"]],
                       "camera": [shot["shot_id"] for shot in shots], "sound": [narration.name]},
            "corrections": corrections.copy(),
        }, ["audio_analysis.json", "motion_plan.json", "environment_plan.json", "cinematography_plan.json"])
        timings["sequencing"] += perf_counter() - now

        now = perf_counter()
        blender_run(job, "build_scene", str(attempt))
        timings["blender_assembly"] = timings.get("blender_assembly", 0) + perf_counter() - now
        now = perf_counter()
        blender_run(job, "inspect_blend")
        timings["qc"] = timings.get("qc", 0) + perf_counter() - now
        qc = read_json(job / "quality_report.json")
        artifact(job, f"quality_attempt_{attempt + 1}.json", "quality-control",
                 {"report": qc}, ["quality_report.json"], status=qc["status"])
        if qc["status"] == "passed":
            break
        for defect in qc["defects"]:
            if defect.get("asset_id"):
                exclusions.add(defect["asset_id"])
        corrections.append({"attempt": attempt + 2, "trigger": qc["defects"],
                            "excluded_assets": sorted(exclusions),
                            "changes": "Rebuild with verified replacement motions when indicated, "
                                       "stronger contact correction and wider camera framing."})
    report = validate_artifacts(str(job))
    artifact(job, "validation_report.json", "timeline-compiler", report, status=report["status"])
    if qc["status"] == "passed" and report["status"] == "passed":
        now = perf_counter()
        try:
            blender_run(job, "build_previews")
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            artifact(job, "preview_frames.json", "quality-control", {"previews": []},
                     issues=[str(exc)], status="failed")
        timings["qc_previews"] = perf_counter() - now
    artifact(job, "performance_benchmark.json", "main-director", {
        "wall_seconds_by_stage": {key: round(value, 3) for key, value in timings.items()},
        "total_timed_seconds": round(sum(timings.values()), 3),
        "measured_audio_duration_seconds": duration, "attempts": attempt + 1,
        "reasoning_sessions": [story_metrics, direction_metrics],
        "audio_realtime_factor": round(timings["transcription"] / duration, 3),
    })
    if qc["status"] != "passed" or report["status"] != "passed":
        raise ValueError(f"Independent QC or artifact validation failed. See {job / 'quality_report.json'}.")
    if not no_open:
        subprocess.run(["open", "-a", "Blender", str(job / "production.blend")], check=True)
    artifact(job, "production_manifest.json", "main-director", {
        "blend_path": str(job / "production.blend"), "narration_path": str(narration),
        "duration_seconds": duration, "fps": fps, "character": lead,
        "technical_quality_status": qc["status"],
        "viewport_launch_requested": not no_open,
    }, ["master_timeline.json", "quality_report.json", "performance_benchmark.json"])
    print(f"PRODUCTION_READY {job / 'production.blend'}", flush=True)
    print(f"MEASURED_AUDIO {duration:.5f}s  TECHNICAL_QC passed", flush=True)


def transcribe_job(job, narration, language=None, beam_size=5, vad_filter=False):
    now = perf_counter()
    result = transcribe(narration, language, beam_size, vad_filter)
    if result.status != "ok":
        raise ValueError(result.error)
    audio = artifact(job, "audio_analysis.json", "audio-intelligence",
                     {**result.to_dict(), "source_sha256": digest(narration)},
                     ["job_context.json"], ["Original narration decoded to PCM for analysis only."])
    elapsed = perf_counter() - now
    print(f"TRANSCRIPTION_READY {audio['total_duration_seconds']:.5f}s", flush=True)
    return audio, elapsed


def run_job(job, narration, language, beam_size, vad_filter, no_open, timings=None):
    timings = {} if timings is None else timings
    audio, timings["transcription"] = transcribe_job(job, narration, language, beam_size, vad_filter)
    assemble(job, narration, audio, timings, no_open)
    (job / "failure.json").unlink(missing_ok=True)


def resume_job(job, stage):
    if stage == "quality":
        blender_run(job, "inspect_blend")
        qc = read_json(job / "quality_report.json")
        print(f"{job.name}: {qc['status']}")
        if qc["status"] != "passed":
            raise ValueError("Reopened scene failed technical QC.")
        return
    if stage == "blend":
        blender_run(job, "build_scene", "0")
        return
    files = [p for p in job.iterdir() if p.stem == "narration" and p.suffix in FORMATS]
    if len(files) != 1:
        raise ValueError("The job must contain exactly one original narration file.")
    narration = files[0]
    if stage == "audio":
        transcribe_job(job, narration)
    else:
        current = job / "audio_analysis.json"
        analysis = read_json(current) if current.is_file() else {}
        if analysis.get("source_sha256") != digest(narration):
            analysis, elapsed = transcribe_job(job, narration)
        else:
            elapsed = 0.0
        previous = job / "performance_benchmark.json"
        timings = read_json(previous).get("wall_seconds_by_stage", {}) if previous.is_file() else {}
        upstream = {key: timings[key] for key in ("topic_research", "script_and_review", "tts") if key in timings}
        assemble(job, narration, analysis, {**upstream, "transcription": elapsed}, no_open=True)
        (job / "failure.json").unlink(missing_ok=True)


def audio_command():
    parser = ArgumentParser(description="Produce a synchronized Blender animation from narration.")
    parser.add_argument("audio_path", help="WAV, MP3, or M4A narration")
    parser.add_argument("--language", help="Whisper language code, defaults to auto-detect")
    parser.add_argument("--beam-size", type=int, choices=range(1, 17), default=5)
    parser.add_argument("--vad-filter", action="store_true", help="Use STUDIO_WHISPER_VAD_MODEL when configured")
    parser.add_argument("--no-open", action="store_true", help="Leave Blender closed for batch runs")
    args = parser.parse_args()
    source = Path(args.audio_path).expanduser().resolve()
    if not source.is_file() or source.suffix.lower() not in FORMATS:
        parser.error("A readable WAV, MP3 or M4A narration file is required.")
    job = new_job("audio", str(source))
    print(f"JOB {job}", flush=True)
    try:
        narration = import_narration(job, source)
        run_job(job, narration, args.language, args.beam_size, args.vad_filter, args.no_open)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        artifact(job, "failure.json", "main-director", {"error": str(exc)}, status="failed")
        print(f"PRODUCTION_FAILED {exc}", file=sys.stderr)
        raise SystemExit(1) from None

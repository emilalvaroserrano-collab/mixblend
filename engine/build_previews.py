"""Render a few low-resolution stills for visual assessment of a production job."""
from pathlib import Path
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine.production_plan import artifact, read_json


def main():
    job = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    timeline = read_json(job / "master_timeline.json")
    fps, duration = timeline["fps"], timeline["duration_seconds"]
    bpy.ops.wm.open_mainfile(filepath=str(job / "production.blend"))
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 4
    scene.cycles.use_denoising = True
    scene.render.resolution_percentage = 40
    scene.render.image_settings.file_format = "PNG"
    scene.render.use_sequencer = False
    directory = job / "previews"
    directory.mkdir(exist_ok=True)
    events = timeline.get("symbol_events", [])
    if events:
        cue = events[0]["time"]
        times = [max(0, cue - 0.4), cue + 0.45, duration * 0.92]
    else:
        times = [duration * 0.15, duration * 0.55, duration * 0.90]
    results = []
    for time in times:
        frame = max(1, min(scene.frame_end, 1 + round(time * fps)))
        scene.frame_set(frame)
        output = directory / f"frame_{frame:05d}.png"
        scene.render.filepath = str(output)
        bpy.ops.render.render(write_still=True)
        results.append({"path": str(output), "frame": frame, "time_seconds": (frame - 1) / fps})
    artifact(job, "preview_frames.json", "quality-control", {"previews": results},
             ["quality_report.json", "master_timeline.json"])


if __name__ == "__main__":
    main()

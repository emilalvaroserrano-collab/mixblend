# Artifact contract (enforced by `engine/validate_artifacts.py`)

All job artifacts are versioned JSON under `jobs/<job_id>/`. Every artifact must contain:

`schema_version`, `job_id`, `agent_id`, `created_at`, `input_artifact_references`,
`output_status`, `assumptions`, `evidence`, `unresolved_issues`.

| Artifact | Required agent-specific fields |
|---|---|
| `audio_analysis.json` | `clock_source`, `total_duration_seconds`, `segments` |
| `story_analysis.json` | `global_interpretation`, `beats[]` |
| `storyboard.json` | `scenes[]` |
| `character_performance.json` | `characters[]`, `per_segment_performance[]` |
| `motion_plan.json` | `segments[]`, `motion_gaps[]` |
| `environment_plan.json` | `scenes[]` |
| `spatial_plan.json` | `characters[]`, `anchors[]` |
| `cinematography_plan.json` | `shots[]` |
| `master_timeline.json` | `duration_seconds`, `fps`, `tracks`, `clips[]` |
| `blender_execution_report.json` | `blend_path`, `applied_clips[]`, `warnings[]` |
| `quality_report.json` | `status`, `defects[]`, `checks[]` |

Reference rules: every `verified_path` must exist on disk; every `asset_id` beginning
with `anim_` must resolve against `registry/animation_registry.json`. Clip times must be
within `[0, duration_seconds]` with positive length; overlaps above 0.35 s are warnings.

Narration production uses `clock_source = decoded_original_narration`. Duration comes
from decoded sample count, speech timings come from whisper.cpp, and acting cues reference
those timings. The scene starts at frame 1 and runs through `ceil(duration × fps)`.
The synthetic legacy fixture keeps its planned ten-second clock.

From the project root:

```bash
./studio-audio "/absolute/path/to/narration.wav"
./studio-auto --no-open
python3 studio_cli.py studio-review <job_id>
python3 engine/validate_artifacts.py jobs/<job_id>
```

The production job contains the original narration, planning artifacts, `production.blend`,
a reopened-scene quality report, preview stills, and stage timings. `./studio-audio` opens
Blender after QC. OpenCode v2 exposes the same entry point as `/studio-audio <local path>`.
Use `--no-open` for batch jobs. Use `STUDIO_WHISPER_MODEL` to select a
local ggml Whisper model and `STUDIO_REASONING_MODEL` to select a local Ollama model.
`.env.example` lists the optional exported credentials for image and speech providers.

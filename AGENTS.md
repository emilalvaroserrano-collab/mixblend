# AGENTS.md — mixamo-studio (Autonomous 3D AI Content Studio root)

## Scope
- This is the project root for the studio orchestration system. Subfolders include:
  - `assets/` — Mixamo FBX assets + asset-local notes (see `assets/AGENTS.md`). Do **not** modify/delete/rename original FBX without explicit instruction.
  - `mixamo-bulk-downloader/`, `mixamo-downloader/`, `mixamo-downloads/` — existing download tooling/data (reference only unless asked).
- New/expected dirs (create as needed): `.opencode/agents/`, `.opencode/commands/`, `engine/`, `providers/`, `config/`, `schemas/`, `registry/`, `jobs/`, `output/`, `logs/`, `tests/`, `input/`, `assets/{characters,environments,backgrounds,props,audio}/`.

## Key facts (verified)
- OS: macOS (arm64), `sw_vers` shows macOS 27.3 (Build 26C5056a) in this environment at time of discovery.
- Tools present: `opencode` v2.4.3 (`/opt/homebrew/bin/opencode`), Blender 5.3.0 (`/opt/homebrew/bin/blender`), Python 3.14.8, Node v22.23.1, npm 12.0.2, ffmpeg/ffprobe 9.0.2.
- Agent prompts: project agents live under `.opencode/agents/*.md` (main-director + 01–19 specialists). Verify OpenCode’s current agent config schema/loader behavior for this version if behavior differs.

## Rules for agents
- Animate meaning, not words. Use verified assets/registry; never invent files, timestamps, durations, or API success.
- Original narration audio is master clock when present (MODE A). Preserve original assets.
- Do not run expensive final renders before QC approval unless explicitly instructed.
- Secrets only via env vars; never commit credentials. Use `.env.example` as the template.

## Commands / entrypoints (to be implemented/verified)
- Reusable commands planned: `/studio-init`, `/studio-index`, `/studio-status`, `/studio-test-motion`, `/studio-audio <audio_path>`, `/studio-auto`, `/studio-resume <job_id>`, `/studio-review <job_id>`, `/studio-render <job_id>`, `/studio-schedule`. Confirm syntax against installed OpenCode CLI/version before relying on them.

## Working conventions
- All inter-agent artifacts are versioned JSON under `jobs/<job_id>/` (and shared `registry/`, `schemas/`). Include required metadata fields per bootstrap.
- Prefer deterministic validation (schemas, file existence, ffprobe/blender checks) over model-only claims.

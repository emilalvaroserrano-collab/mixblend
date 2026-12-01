# AGENTS.md — mixamo-studio/assets

## What this is
- Asset/data workspace (not a software build repo): Mixamo animation FBX files plus local automation state/logs.
- Working dir: `/Users/masterdee/mixamo-studio/assets` (env reports not a git repo).

## Layout (verified)
- `animations/<category>/*.fbx` (observed: `animations/idle/`, `animations/walk/`; each contains many `.fbx` files).
- `animations/_batch.log` (batch run log; currently records a batch step like `[1/26] === idle === ...`).
- `.mixamo-state-characters.json` (automation/state JSON; current `completed: {}`, `failures: []`/tracking object with `updatedAt`).
- `.mixamo-failures-characters.json` (automation failure records: entries with `itemId`, `name`, `page`, `index`, `type`, `attempts`, `error`, `failedAt`; reflects prior Playwright-driven runs).
- Dotfiles like `.DS_Store` may be present (ignore).

## Commands (important)
- No build/test/lint/typecheck/package scripts detected (no `package.json`, `pyproject.toml`, `Makefile`, `Justfile`, CI/workflow files, or other task runner configs found). Do **not** invent commands.
- If you need to validate assets, do it manually (e.g. open FBX in a DCC/toolchain you have locally); there are no repo-defined verification commands.

## Editing rules / gotchas
- Treat `*.fbx` as binary assets: avoid unnecessary rewrites/moves/renames. Renaming changes references in any downstream tooling that assumes these filenames/paths.
- `animations/<category>/` is the grouping convention currently used (`idle`, `walk`). Add new categories only if matching that pattern and update any external automation that enumerates categories.
- Do **not** hand-edit `.mixamo-state-characters.json` / `.mixamo-failures-characters.json` unless you are intentionally fixing automation state; they are operational logs/state from prior runs.
- `_batch.log` is append/output from a batch process; prefer not to edit by hand.
- No git repo here (per environment). Avoid assuming version control unless initialized elsewhere.

## Notes for future agents
- If you are asked to “run/build/test” this directory, state clearly there are no repo-defined commands and ask what toolchain (if any) is expected.
- If architecture/tooling is added later (scripts, CI, manifests), update this file to list the **exact** commands and any required order.
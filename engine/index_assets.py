"""Deterministic asset indexer (driver). Fingerprints FBX files, invokes Blender probe
in chunks for changed files, persists SQLite cache and compact/full JSON exports.

Usage: python3 engine/index_assets.py [--limit N] [--refresh] [--stats]
"""
import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = json.load(open(os.path.join(ROOT, "config", "studio.json"), encoding="utf-8"))
IDX = CONFIG["indexing"]
ANIM_DIR = os.path.join(ROOT, IDX.get("animations", CONFIG["paths"]["animations"]))
DB_PATH = os.path.join(ROOT, IDX["sqlite_path"])
EXPORT_PATH = os.path.join(ROOT, IDX["json_export"])
DETAIL_PATH = os.path.join(ROOT, "registry", "animation_registry_detail.json")
STATS_PATH = os.path.join(ROOT, "registry", "registry_stats.json")

VOCAB = {
    "walk": ("walk", "walking", "stroll", "pace"),
    "run": ("run", "running", "sprint", "jog"),
    "idle": ("idle", "breathing", "stand", "standing", "waiting"),
    "sneak": ("sneak", "sneaking", "creep", "creeping", "stealth", "careful", "cautious"),
    "crouch": ("crouch", "crouched", "crouching", "kneel", "kneeling", "duck"),
    "look": ("look", "looking", "glance", "scan", "survey", "search", "sensed", "aware"),
    "turn": ("turn", "turning", "rotate", "pivot"),
    "backward": ("backward", "backwards", "retreat", "recede"),
    "jump": ("jump", "jumping", "leap", "hop"),
    "sit": ("sit", "sitting", "seat"),
    "standup": ("stand", "standing", "get", "rise"),
    "attack": ("attack", "punch", "kick", "strike", "slash", "shoot", "aim"),
    "defend": ("block", "defend", "guard", "cover", "dodge"),
    "gesture": ("gesture", "wave", "point", "ask", "talk", "clap", "shrug"),
    "down": ("fall", "down", "collapse", "lie", "lying", "prone", "trip"),
    "carry": ("carry", "holding", "lift", "push", "pull", "drag"),
    "happy": ("happy", "cheer", "celebrate", "laugh", "joy"),
    "sad": ("sad", "disappointed", "cry", "grief", "depressed", "mourn"),
    "angry": ("angry", "angry", "mad", "rage", "threat", "aggressive"),
    "afraid": ("afraid", "fear", "scared", "terrified", "nervous", "panic"),
    "relaxed": ("relaxed", "calm", "casual", "lazy"),
}


def split_tokens(name):
    name = re.sub(r"\.fbx$", "", name, flags=re.I)
    name = re.sub(r"[_\-]+", " ", name)
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    return [t.lower() for t in re.findall(r"[A-Za-z0-9]+", name) if t]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def make_record(item, measured):
    """Separate deterministic semantic description from measured technical metadata."""
    m = measured.get("measured", {})
    tokens = item["tokens"]
    tagset = sorted({tag for tag, keys in VOCAB.items() if any(k in tokens or k in " ".join(tokens) for k in keys)})
    hips = [s["hips"][1] for s in m.get("samples", []) if s.get("hips")]
    hip_height = round(sum(hips) / len(hips), 3) if hips else None
    if hip_height is not None:
        posture = "crouched" if hip_height < 0.62 else ("low" if hip_height < 0.76 else "standing")
    else:
        posture = "unknown"
    rm = m.get("root_motion", {})
    disp = rm.get("hips_displacement_magnitude_m", 0.0)
    direction = "in_place"
    if disp >= 0.08:
        axis = rm.get("dominant_axis", "Z")
        comp = (rm.get("hips_displacement_m") or [0, 0, 0])[{"X": 0, "Y": 1, "Z": 2}.get(axis, 2)]
        if axis == "Z":
            direction = "forward" if comp < 0 else "backward"
        elif axis == "X":
            direction = "strafe_right" if comp > 0 else "strafe_left"
        else:
            direction = "vertical"
    dur = m.get("duration_frames", 0) / float(IDX["timeline_fps_assumption"]) if m else 0.0
    speed = rm.get("hips_path_length_m", 0.0) / dur if dur > 0 else 0.0
    energy = "low" if speed < 0.18 else ("medium" if speed < 0.7 else "high")
    loopable = bool(m and m.get("pose_delta_m", 9) < 0.30 and disp < 0.18)
    name_words = " ".join(tokens)
    description = (
        f"{name_words or 'unnamed'} — {posture} posture, {direction} root travel, "
        f"{energy} energy, ~{round(dur, 2)}s at {IDX['timeline_fps_assumption']}fps assumption."
    )
    semantic = {
        "source": "filename_tokens_plus_measured_motion",
        "name_words": name_words,
        "tags": tagset,
        "description": description,
        "posture": posture,
        "locomotion_direction": direction,
        "energy": energy,
        "loopable_candidate": loopable,
        "intent_summary": ", ".join(tagset) if tagset else "unclassified",
    }
    compat = {
        "skeleton_variant": ("mixamo_65bone" if m.get("mixamo_bone_count", 0) >= 60 and m.get("has_mixamo_prefix")
                             else "unknown_or_nonstandard"),
        "required_bone_count": 65,
        "compatible_character_ids": ["char_prototype_01"] if m.get("mixamo_bone_count", 0) >= 60 else [],
        "has_character_mesh": bool(m.get("has_character_mesh")),
        "notes": (["animation_only_cube_mesh"] if not m.get("has_character_mesh") and m.get("mesh_count", 0) else []),
    }
    rec = {
        "asset_id": item["asset_id"],
        "schema_version": "1.0",
        "category": item["category"],
        "relative_path": item["relative_path"],
        "verified_path": item["verified_path"],
        "filename": item["filename"],
        "sha256": item["sha256"],
        "size_bytes": item["size_bytes"],
        "mtime_ns": item["mtime_ns"],
        "status": measured.get("status", "unknown"),
        "semantic": semantic,
        "measured": m,
        "compatibility": compat,
        "evidence": measured.get("evidence", {}),
        "indexed_at": datetime.now(timezone.utc).isoformat(),
    }
    return rec


def connect_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("""CREATE TABLE IF NOT EXISTS assets (
        asset_id TEXT PRIMARY KEY, relative_path TEXT UNIQUE, category TEXT,
        sha256 TEXT, size_bytes INTEGER, mtime_ns INTEGER, indexed_at TEXT,
        status TEXT, payload TEXT)""")
    db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    db.commit()
    try:
        db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS assets_fts USING fts5(asset_id UNINDEXED, search_text)")
        db.commit()
    except sqlite3.OperationalError:
        pass
    return db


def cached_state(db):
    return {r[0]: (r[1], r[2]) for r in db.execute("SELECT relative_path, sha256, size_bytes FROM assets")}


def run_blender(items, work_dir):
    """Invoke Blender on chunks; returns asset_id -> probe record."""
    out = {}
    blender = IDX["blender_executable"]
    chunk = int(IDX["chunk_size"])
    script = os.path.join(ROOT, "engine", "fbx_probe.py")
    for start in range(0, len(items), chunk):
        part = items[start:start + chunk]
        in_path = os.path.join(work_dir, "probe_in_%04d.json" % start)
        out_path = os.path.join(work_dir, "probe_out_%04d.jsonl" % start)
        with open(in_path, "w", encoding="utf-8") as fh:
            json.dump(part, fh, ensure_ascii=False)
        if os.path.exists(out_path):
            os.remove(out_path)
        t0 = time.time()
        proc = subprocess.run(
            [blender, "-b", "--factory-startup", "--python", script, "--", in_path, out_path],
            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=1800,
        )
        if os.path.exists(out_path):
            with open(out_path, encoding="utf-8") as fh:
                for line in fh:
                    try:
                        rec = json.loads(line)
                        out[rec["asset_id"]] = rec
                    except Exception:
                        pass
        print("[index] blender chunk %d-%d: %d records in %.1fs (rc=%d)"
              % (start, start + len(part), len(out), time.time() - t0, proc.returncode), flush=True)
        if proc.returncode != 0 and not os.path.exists(out_path):
            print("[index] blender stderr tail: " + proc.stderr.decode("utf-8", "replace")[-500:], file=sys.stderr)
    return out


def compact(rec):
    m = rec.get("measured", {})
    return {
        "asset_id": rec["asset_id"], "category": rec["category"],
        "relative_path": rec["relative_path"], "verified_path": rec["verified_path"],
        "status": rec["status"], "semantic": rec["semantic"],
        "compatibility": rec["compatibility"],
        "technical": {
            "frame_start": m.get("frame_start"), "frame_end": m.get("frame_end"),
            "duration_frames": m.get("duration_frames"),
            "duration_seconds_estimated": round(m.get("duration_frames", 0) / float(IDX["timeline_fps_assumption"]), 3),
            "bone_count": m.get("bone_count"), "mesh_count": m.get("mesh_count"),
            "root_motion": m.get("root_motion", {}),
            "foot_contact": m.get("foot_contact", {}),
            "pose_delta_m": m.get("pose_delta_m"),
        },
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--stats", action="store_true")
    args = ap.parse_args()
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    work_dir = os.path.join(ROOT, "registry", "_probe_tmp")
    os.makedirs(work_dir, exist_ok=True)
    db = connect_db()
    if args.stats:
        rows = list(db.execute("SELECT status, count(*) FROM assets GROUP BY status"))
        print(json.dumps({"counts": {r[0]: r[1] for r in rows}, "db": DB_PATH}))
        return

    all_files = []
    for dirpath, _dirs, files in os.walk(ANIM_DIR):
        for fn in files:
            if fn.lower().endswith(".fbx"):
                p = os.path.join(dirpath, fn)
                all_files.append(p)
    all_files.sort()
    if args.limit:
        all_files = all_files[:args.limit]
    print("[index] discovered %d FBX files" % len(all_files), flush=True)

    cached = cached_state(db)
    pending = []
    for path in all_files:
        rel = os.path.relpath(path, ROOT)
        cat = os.path.relpath(os.path.dirname(path), ANIM_DIR).split(os.sep)[0]
        st = os.stat(path)
        digest = sha256_file(path)
        asset_id = "anim_%s_%s" % (cat, digest[:12])
        if not args.refresh and cached.get(rel) == (digest, st.st_size):
            continue
        pending.append({
            "asset_id": asset_id, "category": cat, "relative_path": rel,
            "verified_path": path, "filename": os.path.basename(path),
            "sha256": digest, "size_bytes": st.st_size, "mtime_ns": st.st_mtime_ns,
            "tokens": split_tokens(os.path.basename(path)),
        })
    print("[index] %d changed/new files need probing" % len(pending), flush=True)

    if pending:
        probed = run_blender(pending, work_dir)
        records = [make_record(it, probed.get(it["asset_id"], {"measured": {}, "status": "error"}))
                   for it in pending]
        db.executemany(
            "INSERT OR REPLACE INTO assets VALUES (?,?,?,?,?,?,?,?,?)",
            [(r["asset_id"], r["relative_path"], r["category"], r["sha256"],
              r["size_bytes"], r["mtime_ns"], r["indexed_at"], r["status"],
              json.dumps(r, ensure_ascii=False)) for r in records])
        db.execute("DELETE FROM assets_fts WHERE asset_id IN (%s)" % ",".join("?" * len(records)),
                   [r["asset_id"] for r in records])
        db.executemany("INSERT INTO assets_fts VALUES (?,?)",
                       [(r["asset_id"], " ".join(r["semantic"]["tags"]) + " " + r["semantic"]["name_words"])
                        for r in records])
        db.commit()

    rows = [json.loads(r[0]) for r in db.execute("SELECT payload FROM assets ORDER BY relative_path")]
    rows.sort(key=lambda r: r["relative_path"])
    export = {"schema_version": "1.0", "generated_at": datetime.now(timezone.utc).isoformat(),
              "source": ANIM_DIR, "count": len(rows), "assets": [compact(r) for r in rows]}
    with open(EXPORT_PATH, "w", encoding="utf-8") as fh:
        json.dump(export, fh, ensure_ascii=False, indent=1)
    with open(DETAIL_PATH, "w", encoding="utf-8") as fh:
        json.dump({"schema_version": "1.0", "generated_at": export["generated_at"],
                   "count": len(rows), "assets": rows}, fh, ensure_ascii=False)
    stats = {
        "generated_at": export["generated_at"], "total": len(rows),
        "status_counts": dict(db.execute("SELECT status, count(*) FROM assets GROUP BY status").fetchall()),
        "category_counts": dict(db.execute("SELECT category, count(*) FROM assets GROUP BY category").fetchall()),
        "tag_counts": {},
        "indexing": {"fps_assumption": IDX["timeline_fps_assumption"],
                     "meters_per_unit": IDX["fbx_meters_per_unit"]},
    }
    for r in rows:
        for t in r["semantic"]["tags"]:
            stats["tag_counts"][t] = stats["tag_counts"].get(t, 0) + 1
    with open(STATS_PATH, "w", encoding="utf-8") as fh:
        json.dump(stats, fh, indent=1)
    print("[index] done: %d assets -> %s" % (len(rows), EXPORT_PATH), flush=True)


if __name__ == "__main__":
    main()

"""Selective asset retrieval. Returns only compact candidate records — never the whole registry.

Usage: python3 engine/registry_query.py --intent "careful forward walk" --top 8
       python3 engine/registry_query.py --tags sneak,crouch --posture crouched --max-duration 4 --top 5
"""
import argparse
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "registry", "animation_registry.json")
VOCAB = {
    "walk": ("walk", "walking", "stroll"), "run": ("run", "running", "sprint"),
    "idle": ("idle", "breathing", "stand"), "sneak": ("sneak", "creep", "careful", "cautious", "stealth"),
    "crouch": ("crouch", "crouched", "kneel", "lower"), "look": ("look", "glance", "scan", "sense", "aware"),
    "turn": ("turn", "rotate", "pivot"), "backward": ("backward", "retreat"),
    "jump": ("jump", "leap"), "sit": ("sit", "sitting"), "attack": ("attack", "punch", "shoot"),
    "defend": ("block", "guard", "cover"), "gesture": ("gesture", "wave", "point"),
    "afraid": ("afraid", "fear", "scared", "nervous"), "happy": ("happy", "cheer"),
    "sad": ("sad", "disappointed"), "angry": ("angry", "rage"), "down": ("fall", "prone"),
    "carry": ("carry", "hold", "lift"),
}


def tags_from_intent(text):
    low = text.lower()
    return sorted({tag for tag, words in VOCAB.items() if any(re.search(r"\b" + re.escape(w), low) for w in words)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--intent", default="")
    ap.add_argument("--tags", default="")
    ap.add_argument("--posture", default="")
    ap.add_argument("--direction", default="")
    ap.add_argument("--min-duration", type=float, default=0.0)
    ap.add_argument("--max-duration", type=float, default=999.0)
    ap.add_argument("--min-frames", type=int, default=8,
                    help="exclude degenerate/near-static clips (registry QC ISSUE-001)")
    ap.add_argument("--require-root-motion", action="store_true")
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    data = json.load(open(REG, encoding="utf-8"))
    tags = set(t.strip() for t in args.tags.split(",") if t.strip()) | set(tags_from_intent(args.intent))
    results = []
    for a in data["assets"]:
        sem, tech = a["semantic"], a["technical"]
        dur = tech.get("duration_seconds_estimated") or 0.0
        if tags and not tags.intersection(sem["tags"]):
            continue
        if args.posture and sem["posture"] != args.posture:
            continue
        if args.direction and sem["locomotion_direction"] != args.direction:
            continue
        if not (args.min_duration <= dur <= args.max_duration):
            continue
        if (tech.get("frame_end", 0) - tech.get("frame_start", 0) + 1) < args.min_frames:
            continue
        if a["compatibility"]["skeleton_variant"] != "mixamo_65bone":
            continue
        rm = tech.get("root_motion", {})
        if args.require_root_motion and not rm.get("has_root_translation"):
            continue
        overlap = len(tags.intersection(sem["tags"]))
        name_words = set(re.findall(r"[a-z]+", sem["name_words"]))
        intent_words = set(re.findall(r"[a-z]+", args.intent.lower())) - {"a", "the", "then", "and", "to"}
        name_match = len(name_words & intent_words)
        dir_bonus = 2 if (args.direction and sem["locomotion_direction"] == args.direction) else 0
        score = (overlap * 6 + name_match * 4 + dir_bonus
                 + (2 if sem["loopable_candidate"] else 0) - abs(dur - 2.0) * 0.2)
        results.append({
            "asset_id": a["asset_id"], "verified_path": a["verified_path"],
            "name": sem["name_words"], "description": sem["description"],
            "tags": sem["tags"], "posture": sem["posture"], "direction": sem["locomotion_direction"],
            "energy": sem["energy"], "duration_seconds_estimated": dur,
            "frame_range": [tech["frame_start"], tech["frame_end"]],
            "root_motion_m": rm.get("hips_displacement_magnitude_m"),
            "foot_contact": tech.get("foot_contact", {}), "score": round(score, 2),
        })
    results.sort(key=lambda r: (-r["score"], r["name"]))
    payload = {"schema_version": "1.0", "query": vars(args), "registry_count": data["count"],
               "returned": min(args.top, len(results)), "candidates": results[:args.top]}
    if args.json:
        print(json.dumps(payload, indent=1))
    else:
        print("registry=%d returned=%d query_tags=%s" % (data["count"], payload["returned"], sorted(tags)))
        for r in payload["candidates"]:
            print("- %s | %s | %s | %.2fs | %s | %s" % (r["asset_id"], r["name"], r["tags"],
                  r["duration_seconds_estimated"], r["direction"], r["verified_path"]))


if __name__ == "__main__":
    main()

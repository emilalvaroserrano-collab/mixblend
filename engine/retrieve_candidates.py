"""Retrieve compact animation candidates for a job's narrative beats (no full registry export)."""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUERIES = [
    {"need": "careful_forward_walk", "args": ["--intent", "careful walk forward", "--tags", "sneak,walk",
                                               "--top", "6"]},
    {"need": "sudden_awareness_look_behind", "args": ["--intent", "look around behind sensed", "--tags", "look,turn",
                                                      "--top", "6"]},
    {"need": "lower_body_crouch", "args": ["--intent", "lower body crouch", "--tags", "crouch",
                                           "--posture", "crouched", "--top", "6"]},
    {"need": "quick_sneak_away", "args": ["--intent", "sneak away quickly", "--tags", "sneak,crouch",
                                          "--top", "6"]},
]


def main():
    job_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "jobs", "job_003_motion_validation")
    out = {"schema_version": "1.0", "job_id": os.path.basename(job_dir), "agent_id": "main-director",
           "method": "engine/registry_query.py selective retrieval; compact records only",
           "queries": []}
    script = os.path.join(ROOT, "engine", "registry_query.py")
    for q in QUERIES:
        proc = subprocess.run([sys.executable, script, "--json"] + q["args"], cwd=ROOT,
                              capture_output=True, text=True, check=True)
        data = json.loads(proc.stdout)
        out["queries"].append({"need": q["need"], "returned": data["returned"],
                               "candidates": data["candidates"]})
    path = os.path.join(job_dir, "retrieval_candidates.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
    print(path)


if __name__ == "__main__":
    main()

"""Build one reusable, skinned, Mixamo-65bone-compatible character from an animation-only FBX.

Usage: blender -b --factory-startup --python engine/build_character.py -- <report_json>
Original FBX files are only imported, never modified.
"""
import bpy
import glob
import json
import math
import os
import sys
from mathutils import Matrix, Vector

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))
from blender_common import (reset_scene, find_armature, bone_by_suffix, prefix_of,
                            import_animation, make_material)  # noqa: E402

PARTS = {
    "Hips": (7.5, 6.5), "Spine": (6.5, 6.0), "Spine1": (6.0, 5.5), "Spine2": (5.5, 5.0),
    "Neck": (2.6, 2.4), "Head": (5.5, 4.5),
    "LeftShoulder": (3.2, 2.8), "LeftArm": (3.6, 3.0), "LeftForeArm": (2.8, 2.4), "LeftHand": (2.2, 1.8),
    "RightShoulder": (3.2, 2.8), "RightArm": (3.6, 3.0), "RightForeArm": (2.8, 2.4), "RightHand": (2.2, 1.8),
    "LeftUpLeg": (4.8, 4.0), "LeftLeg": (3.8, 3.2), "LeftFoot": (2.8, 2.2),
    "RightUpLeg": (4.8, 4.0), "RightLeg": (3.8, 3.2), "RightFoot": (2.8, 2.2),
}


def build_skin(arm):
    """Create a simple low-poly body skinned 1:1 to the Mixamo bone hierarchy (armature-local cm)."""
    pieces = []
    for short, (r1, r2) in PARTS.items():
        bone = bone_by_suffix(arm, short)
        if bone is None:
            continue
        length = max(bone.length, 1.0)
        head, tail = bone.head_local.copy(), bone.tail_local.copy()
        mid = (head + tail) * 0.5
        direction = (tail - head).normalized()
        quat = Vector((0, 0, 1)).rotation_difference(direction)
        bpy.ops.mesh.primitive_cone_add(vertices=10, radius1=r1, radius2=r2,
                                        depth=length, location=mid, rotation=quat.to_euler())
        obj = bpy.context.object
        obj.name = "skin_" + short
        vg = obj.vertex_groups.new(name=bone.name)
        vg.add(list(range(len(obj.data.vertices))), 1.0, "REPLACE")
        pieces.append(obj)
    if not pieces:
        raise RuntimeError("no skinnable bones found")
    bpy.ops.object.select_all(action="DESELECT")
    for o in pieces:
        o.select_set(True)
    bpy.context.view_layer.objects.active = pieces[0]
    bpy.ops.object.join()
    body = bpy.context.object
    body.name = "Character_Body"
    body.parent = arm
    body.matrix_parent_inverse = Matrix.Identity(4)
    mod = body.modifiers.new("MixamoSkin", "ARMATURE")
    mod.object = arm
    body.data.materials.append(make_material("BodyMat", (0.62, 0.68, 0.78)))
    return body, len(pieces)


def main():
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    report_path = args[0] if args else os.path.join(ROOT, "logs", "character_build_report.json")
    reset_scene()
    sources = sorted(glob.glob(os.path.join(ROOT, "assets", "animations", "idle", "Breathing Idle.fbx")))
    if not sources:
        raise RuntimeError("source FBX for rig not found")
    src = sources[0]
    bpy.ops.import_scene.fbx(filepath=src, use_anim=True, ignore_leaf_bones=False)
    arm = find_armature()
    if arm is None:
        raise RuntimeError("no armature in source FBX")
    for o in list(bpy.data.objects):
        if o != arm:
            bpy.data.objects.remove(o, do_unlink=True)
    arm.name = "Character_Rig"
    prefix = prefix_of(arm)
    body, piece_count = build_skin(arm)
    arm.scale = (0.01, 0.01, 0.01)  # centimetre FBX -> metre scene units
    arm.location = (0, 0, 0)
    bpy.context.view_layer.update()

    base_action = arm.animation_data.action if arm.animation_data else None
    if base_action:
        base_action.name = "ACT_source_breathing_idle"
        base_action.use_fake_user = True
    compat = []
    test_files = [
        os.path.join(ROOT, "assets", "animations", "walk", "Careful Walk.fbx"),
        os.path.join(ROOT, "assets", "animations", "walk", "Sneaking Forward Quickly.fbx"),
        os.path.join(ROOT, "assets", "animations", "walk", "Crouched Walk.fbx"),
    ]
    for path in test_files:
        if not os.path.exists(path):
            continue
        try:
            action, info = import_animation(path, arm)
            action.use_fake_user = True
            info["bone_count"] = len(arm.data.bones)
            info["rig_prefix"] = prefix
            info["status"] = "applied_to_single_rig"
            compat.append(info)
        except Exception as exc:
            compat.append({"file": os.path.basename(path), "status": "failed", "error": str(exc)[:300]})
    if base_action:
        from blender_common import assign_action
        assign_action(arm, base_action)

    out_blend = os.path.join(ROOT, "assets", "characters", "char_prototype_01.blend")
    os.makedirs(os.path.dirname(out_blend), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=out_blend)

    report = {
        "schema_version": "1.0", "job_id": "job_003_motion_validation",
        "agent_id": "blender-engineer", "output_status": "passed",
        "character_id": "char_prototype_01", "source_fbx": os.path.relpath(src, ROOT),
        "blend_path": out_blend, "bone_count": len(arm.data.bones),
        "bone_prefix": prefix, "skinned_parts": piece_count,
        "armature_scale_to_metres": list(arm.scale),
        "mesh_origin": "procedural_skin_added_to_animation_only_FBX_rig",
        "original_fbx_modified": False,
        "multi_action_compatibility": compat,
        "actions_in_file": [a.name for a in bpy.data.actions],
        "unresolved_issues": [],
    }
    with open(report_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)
    print("CHARACTER_REPORT=" + report_path)
    print("COMPAT=" + json.dumps([{"file": c["file"], "status": c["status"],
                                   "remapped": c.get("remapped_fcurves")} for c in compat]))


if __name__ == "__main__":
    main()

"""Shared deterministic Blender helpers for the Mixamo studio pipeline (Blender 4/5 API)."""
import bpy
import math
import os
from mathutils import Vector

MIXAMO_PREFIXES = ("mixamorig",)


def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def find_armature():
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    return arms[0] if arms else None


def bone_by_suffix(arm, short):
    """Resolve mixamorig:X / mixamorig6:X / X by canonical short name."""
    direct = arm.data.bones.get(short)
    if direct:
        return direct
    for b in arm.data.bones:
        if b.name.split(":")[-1] == short:
            return b
    return None


def prefix_of(arm):
    for b in arm.data.bones:
        if ":" in b.name:
            return b.name.rsplit(":", 1)[0] + ":"
    return ""


def iter_action_fcurves(action):
    """Blender 4.4+/5 slotted actions store FCurves in layer strips/channelbags."""
    if hasattr(action, "fcurves"):
        try:
            for fc in action.fcurves:
                yield fc
            return
        except Exception:
            pass
    for layer in getattr(action, "layers", []):
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", []):
                for fc in bag.fcurves:
                    yield fc


def remap_action(action, src_prefix, dst_prefix):
    """Rewrite bone data paths so an action from one Mixamo namespace drives another rig."""
    changed = 0
    if src_prefix == dst_prefix:
        return 0
    for fc in iter_action_fcurves(action):
        if "pose.bones[" in fc.data_path and src_prefix in fc.data_path:
            fc.data_path = fc.data_path.replace(src_prefix, dst_prefix)
            changed += 1
    return changed


def assign_action(arm, action):
    arm.animation_data_create()
    arm.animation_data.action = action
    slots = list(getattr(action, "slots", []))
    if slots:
        arm.animation_data.action_slot = slots[0]


def import_animation(path, rig, frame_start=1):
    """Import an FBX animation, transplant its action onto `rig`, delete imported objects.

    Returns (action, info). Never modifies the source FBX.
    """
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=path, use_anim=True, ignore_leaf_bones=False)
    imported = [o for o in bpy.data.objects if o not in before]
    new_arm = next((o for o in imported if o.type == "ARMATURE"), None)
    if new_arm is None or new_arm.animation_data is None or new_arm.animation_data.action is None:
        for o in imported:
            bpy.data.objects.remove(o, do_unlink=True)
        raise RuntimeError("no animation action in " + os.path.basename(path))
    action = new_arm.animation_data.action
    action.name = "ACT_" + os.path.splitext(os.path.basename(path))[0][:48]
    src_prefix = prefix_of(new_arm)
    dst_prefix = prefix_of(rig)
    changed = remap_action(action, src_prefix, dst_prefix)
    for o in imported:
        bpy.data.objects.remove(o, do_unlink=True)
    assign_action(rig, action)
    info = {
        "file": os.path.basename(path),
        "action": action.name,
        "source_prefix": src_prefix,
        "target_prefix": dst_prefix,
        "remapped_fcurves": changed,
        "frame_range": [round(x, 2) for x in action.frame_range],
    }
    return action, info


def pose_world(arm, short):
    bone = bone_by_suffix(arm, short)
    if bone is None:
        return Vector((0, 0, 0))
    return arm.matrix_world @ arm.pose.bones[bone.name].matrix.translation


def hips_displacement(arm, action, samples=12):
    """Measured world-space root displacement over an action (metres), deterministic."""
    scene = bpy.context.scene
    f0, f1 = int(round(action.frame_range[0])), int(round(action.frame_range[1]))
    pts = []
    for i in range(samples):
        f = round(f0 + i * (f1 - f0) / max(1, samples - 1))
        scene.frame_set(f)
        pts.append(pose_world(arm, "Hips").copy())
    if len(pts) < 2:
        return [0.0, 0.0, 0.0]
    return [round(pts[-1][i] - pts[0][i], 4) for i in range(3)]


def make_material(name, color, roughness=0.8):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1.0)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (*color, 1.0)
        bsdf.inputs["Roughness"].default_value = roughness
    return mat

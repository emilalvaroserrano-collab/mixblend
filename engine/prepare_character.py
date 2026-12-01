"""Package a verified character mesh and Mixamo armature for local production."""
from pathlib import Path
import sys

import bpy
from mathutils import Matrix

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine.production_plan import REQUIRED_BONES


def main():
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(args) not in (2, 3):
        raise ValueError("Pass the source cast .blend and the output character .blend.")
    source, destination = (Path(arg).expanduser().resolve() for arg in args[:2])
    name = args[2] if len(args) == 3 else "Ch09"
    if source == destination or destination.exists():
        raise ValueError("Use a new output path for a reusable character package.")
    bpy.ops.wm.open_mainfile(filepath=str(source))
    rig = bpy.context.scene.objects[name + " | Rig"]
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH" and
              any(mod.type == "ARMATURE" and mod.object == rig for mod in obj.modifiers)]
    body = max(meshes, key=lambda obj: len(obj.data.vertices))
    joints = {bone.name.rsplit(":", 1)[-1] for bone in rig.data.bones}
    if not REQUIRED_BONES <= joints or not any(mod.type == "ARMATURE" and mod.object == rig for mod in body.modifiers):
        raise ValueError("The character does not have the required weighted Mixamo skeleton.")
    if len(body.vertex_groups) < len(REQUIRED_BONES) or len(body.data.vertices) < 1000:
        raise ValueError("The character has no usable weighted skin.")
    rig.parent = None
    rig.matrix_parent_inverse = Matrix.Identity(4)
    rig.location = (0, 0, 0)
    rig.animation_data_clear()
    for mesh in meshes:
        mesh.animation_data_clear()
        if mesh.data.shape_keys:
            mesh.data.shape_keys.animation_data_clear()
    for bone in rig.pose.bones:
        bone.matrix_basis = Matrix.Identity(4)
    for obj in list(bpy.data.objects):
        if obj != rig and obj not in meshes:
            bpy.data.objects.remove(obj, do_unlink=True)
    rig.name, body.name = "Character_Rig", "Character_Body"
    rig["studio_character_id"] = destination.stem
    for scene in bpy.data.scenes:
        scene.timeline_markers.clear()
        if scene.sequence_editor:
            scene.sequence_editor_clear()
    for action in bpy.data.actions:
        action.use_fake_user = False
    bpy.data.orphans_purge(do_recursive=True)
    bpy.ops.file.pack_all()
    destination.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(destination))
    print(f"VERIFIED_CHARACTER {destination} joints={len(joints)} weights={len(body.vertex_groups)}")


if __name__ == "__main__":
    main()

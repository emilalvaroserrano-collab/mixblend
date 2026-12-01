"""Assemble a narration-clocked Mixamo performance in Blender 5."""
from bisect import bisect_right
from hashlib import sha256
import math
from pathlib import Path
import re

import bpy
from mathutils import Matrix, Quaternion, Vector

from blender_common import iter_action_fcurves, make_material, pose_world
from engine.production_plan import REQUIRED_BONES, artifact
from providers.environment import select_environment


def canonical(name):
    return name.rsplit(":", 1)[-1]


def frame_of(seconds, fps):
    return 1 + round(seconds * fps)


def retarget_rotations(channels, source_bones, target_bones):
    converted = 0
    for name, source in source_bones.items():
        target = target_bones.get(name)
        if target is None:
            continue
        basis = target.matrix_local.to_quaternion().inverted() @ source.matrix_local.to_quaternion()
        angle = min(basis.angle, 2 * math.pi - basis.angle)
        if angle < 0.02:
            continue
        rotations = channels.get(name, {})
        if len(rotations) != 4:
            if name in REQUIRED_BONES and angle > 0.65:
                raise ValueError("Rest-axis retargeting requires quaternion channels for " + name)
            continue
        times = sorted({float(key.co.x) for curve in rotations.values() for key in curve.keyframe_points})
        inverse = basis.inverted()
        output = [[], [], [], []]
        previous = None
        for frame in times:
            original = Quaternion([rotations[index].evaluate(frame) for index in range(4)]).normalized()
            rotation = (basis @ original @ inverse).normalized()
            if previous is not None:
                rotation.make_compatible(previous)
            previous = rotation
            for index, value in enumerate(rotation):
                output[index].extend((frame, value))
        for index, curve in rotations.items():
            curve.keyframe_points.clear()
            curve.keyframe_points.add(len(times))
            curve.keyframe_points.foreach_set("co", output[index])
            for key in curve.keyframe_points:
                key.interpolation = "LINEAR"
            curve.update()
        converted += 1
    return converted


def tracked_action(rig, filename):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=filename, use_anim=True, ignore_leaf_bones=False)
    imports = [obj for obj in bpy.data.objects if obj not in before]
    source = next((obj for obj in imports if obj.type == "ARMATURE" and obj.animation_data), None)
    try:
        if source is None or source.animation_data.action is None:
            raise ValueError("FBX has no skeletal action.")
        action = source.animation_data.action
        slot = source.animation_data.action_slot
        source_bones = {canonical(b.name): b for b in source.data.bones}
        target_bones = {canonical(b.name): b for b in rig.data.bones}
        if not REQUIRED_BONES <= (source_bones.keys() & target_bones.keys()):
            raise ValueError("Source or target is missing a required Mixamo joint.")
        mismatched = []
        max_axis_angle = 0.0
        for name in REQUIRED_BONES:
            a, b = source_bones[name], target_bones[name]
            pa = canonical(a.parent.name) if a.parent else None
            pb = canonical(b.parent.name) if b.parent else None
            angle = a.matrix_local.to_quaternion().rotation_difference(b.matrix_local.to_quaternion()).angle
            angle = min(angle, 2 * math.pi - angle)
            max_axis_angle = max(max_axis_angle, angle)
            if pa != pb:
                mismatched.append(name)
        if mismatched:
            raise ValueError("Incompatible joint parents: " + ", ".join(sorted(mismatched)))
        count = 0
        hips_curves, quaternion_channels = {}, {}
        source_fps = bpy.context.scene.render.fps / bpy.context.scene.render.fps_base
        for curve in list(iter_action_fcurves(action)):
            match = re.match(r'pose\.bones\["([^"]+)"\](\..+)$', curve.data_path)
            if not match:
                continue
            old, suffix = match.groups()
            name = canonical(old)
            if name not in target_bones:
                continue
            curve.data_path = f'pose.bones["{target_bones[name].name}"]{suffix}'
            count += 1
            if suffix == ".rotation_quaternion":
                quaternion_channels.setdefault(name, {})[curve.array_index] = curve
            if name == "Hips" and suffix == ".location":
                hips_curves[curve.array_index] = curve
        joints_retargeted = retarget_rotations(quaternion_channels, source_bones, target_bones)
        first, last = tuple(action.frame_range)
        if count < len(REQUIRED_BONES) or last - first < 2 or slot is None or len(hips_curves) != 3:
            raise ValueError("Action has insufficient usable bone channels.")
        hips_basis = source.matrix_world.to_3x3() @ source_bones["Hips"].matrix_local.to_3x3()
        local_start = Vector([hips_curves[index].evaluate(first) for index in range(3)])
        local_end = Vector([hips_curves[index].evaluate(last) for index in range(3)])
        source_travel = hips_basis @ (local_end - local_start)
        rig_basis = rig.matrix_world.to_3x3() @ target_bones["Hips"].matrix_local.to_3x3()
        local_travel = rig_basis.inverted() @ Vector((source_travel.x, source_travel.y, 0.0))
        # Remove the progressive ramp from horizontal bone motion. The object path
        # restores that ramp across repeats while vertical and small sway stay in the action.
        for index, curve in hips_curves.items():
            for key in curve.keyframe_points:
                for point in (key.co, key.handle_left, key.handle_right):
                    point.y -= local_travel[index] * ((point.x - first) / (last - first))
            curve.update()
        action.name = "Motion " + Path(filename).stem
        action.use_fake_user = True
        return action, slot, {
            "channels_mapped": count, "required_joints_verified": len(REQUIRED_BONES),
            "max_rest_axis_delta_degrees": round(math.degrees(max_axis_angle), 2),
            "rotation_basis_adjusted_joints": joints_retargeted,
            "import_fps": source_fps, "action_frames": [first, last],
            "root_travel_xy_m": [float(source_travel.x), float(source_travel.y)],
        }
    finally:
        for obj in imports:
            bpy.data.objects.remove(obj, do_unlink=True)


def add_strip(rig, clip, action, slot, evidence, first, last, fps, index):
    start, end = evidence["action_frames"]
    source_fps = evidence["import_fps"]
    length = last - first
    action_duration = (end - start) / source_fps
    ad = rig.animation_data
    track = ad.nla_tracks.new(prev=ad.nla_tracks[-1] if ad.nla_tracks else None)
    track.name = clip["clip_id"] + " " + clip["asset_id"]
    strip = track.strips.new(action.name, first, action)
    strip.action_slot = slot
    strip.action_frame_start, strip.action_frame_end = start, end
    strip.blend_type = "REPLACE"
    strip.extrapolation = "HOLD_FORWARD" if index == 0 else "NOTHING"
    strip.use_animated_time = True
    strip.frame_end = last + 0.001
    blend = min(round(fps * clip["blend_in"]), max(0, length // 3))
    strip.blend_in = blend
    forward_only = clip["root_motion_mode"] == "walk"
    elapsed_key = 0.0
    while elapsed_key < length:
        cycle = round(elapsed_key / (action_duration * fps))
        backwards = not forward_only and cycle % 2 == 1
        elapsed_end = min(length, elapsed_key + action_duration * fps)
        start_action = end if backwards else start
        end_action = start_action + (elapsed_end - elapsed_key) * source_fps / fps * (-1 if backwards else 1)
        for elapsed, position in [(elapsed_key, start_action), (elapsed_end, end_action)]:
            # Keep the outgoing endpoint immediately before a forward loop wraps.
            elapsed -= 0.01 if forward_only and elapsed == elapsed_end and elapsed < length else 0
            strip.strip_time = position
            strip.keyframe_insert(data_path="strip_time", frame=first + elapsed)
        elapsed_key += action_duration * fps
    for curve in strip.fcurves:
        for key in curve.keyframe_points:
            key.interpolation = "LINEAR"
    return action_duration


def empty(scene, name):
    obj = bpy.data.objects.new(name, None)
    scene.collection.objects.link(obj)
    return obj


def add_gaze(scene, rig, performances, fps):
    head = next(bone for bone in rig.pose.bones if canonical(bone.name) == "Head")
    target = empty(scene, "Gaze Direction")
    aim = head.constraints.new("COPY_ROTATION")
    aim.name = "Narrative gaze"
    aim.target = target
    aim.owner_space = aim.target_space = "LOCAL"
    aim.mix_mode = "AFTER"
    directions = {"forward": (0, 0), "down": (14, 0), "up": (-11, 0), "side": (0, -24)}
    current = Vector((0, 0, 0))
    keyed = 1
    for performance in performances:
        pitch, yaw = directions[performance["gaze"]]
        requested = Vector((math.radians(pitch), math.radians(yaw), 0))
        if requested == current:
            continue
        cue = frame_of(performance["cue_time"], fps)
        target.rotation_euler = current
        target.keyframe_insert(data_path="rotation_euler", frame=max(keyed, cue - round(0.20 * fps)))
        target.rotation_euler = requested
        keyed = min(scene.frame_end, max(keyed + 1, cue + round(0.28 * fps)))
        target.keyframe_insert(data_path="rotation_euler", frame=keyed)
        current = requested


def configure_cameras(scene, base_camera, anchor, shots, fps, correction):
    distances = {"wide": (4.6, 43), "full": (4.0, 45), "medium": (3.6, 50)}
    for index, shot in enumerate(shots):
        camera = base_camera if index == 0 else base_camera.copy()
        if index:
            camera.data = base_camera.data.copy()
            camera.constraints.clear()
            scene.collection.objects.link(camera)
        camera.name = shot["shot_id"] + " " + shot["framing"].title()
        distance, lens = distances[shot["framing"]]
        camera.location = (0.45 if index % 2 else 0.0, -distance - correction * 0.7, 1.27)
        camera.rotation_euler = (Vector((0, 0, 0.73)) - camera.location).to_track_quat("-Z", "Y").to_euler()
        camera.data.lens = lens
        follow = camera.constraints.new("COPY_LOCATION")
        follow.target = anchor
        follow.use_z = False
        follow.use_offset = True
        marker = scene.timeline_markers.new(camera.name, frame=frame_of(shot["start_time"], fps))
        marker.camera = camera
        if index == 0:
            scene.camera = camera


def configure_environment(scene, environment, build_stage):
    ground, backdrop, camera = build_stage(scene, 0)
    color = None
    stage = environment["background_type"]
    if stage in {"plain_white", "plain_black"}:
        color = (0.88, 0.88, 0.88) if stage == "plain_white" else (0.012, 0.014, 0.019)
    elif stage == "abstract_illustration":
        color = (0.06, 0.16, 0.20)
    elif stage == "spotlight":
        color = (0.025, 0.036, 0.057)
    elif stage == "procedural_3d":
        color = (0.14, 0.23, 0.26)
    if color:
        ground.data.materials.clear()
        ground.data.materials.append(make_material("Environment Floor", color))
        backdrop.data.materials.clear()
        backdrop.data.materials.append(make_material("Environment Backdrop", color))
    existing = set(scene.objects)
    select_environment(stage)(scene, ground_z=-0.055)
    for obj in set(scene.objects) - existing:
        if obj.type == "LIGHT":
            obj.rotation_euler = (Vector((0, 0, 0.8)) - obj.location).to_track_quat("-Z", "Y").to_euler()
    if environment.get("image_path"):
        image = bpy.data.images.load(environment["image_path"], check_existing=True)
        image.pack()
        mat = backdrop.data.materials[0]
        node = mat.node_tree.nodes.new("ShaderNodeTexImage")
        node.image = image
        main = mat.node_tree.nodes.get("Principled BSDF")
        mat.node_tree.links.new(node.outputs["Color"], main.inputs["Base Color"])
        mat.node_tree.links.new(node.outputs["Color"], main.inputs["Emission Color"])
        main.inputs["Emission Strength"].default_value = 0.55
    return camera


def refine_fallback_body(body, rig):
    """Keep the existing weighted parts and shorten the oversized FBX head bone visually."""
    head = next(bone for bone in rig.data.bones if canonical(bone.name) == "Head")
    part_names = {group.index: canonical(group.name) for group in body.vertex_groups}
    object_to_rig = body.matrix_basis
    head_to_rig = head.matrix_local
    object_to_head = head_to_rig.inverted() @ object_to_rig
    head_to_object = object_to_head.inverted()
    colors = [
        make_material("Warm Ceramic", (0.52, 0.34, 0.22)),
        make_material("Deep Teal Clothing", (0.065, 0.26, 0.29)),
        make_material("Slate Trousers", (0.09, 0.12, 0.18)),
    ]
    body.data.materials.clear()
    for color in colors:
        body.data.materials.append(color)
    for vertex in body.data.vertices:
        if vertex.groups and part_names.get(vertex.groups[0].group) == "Head":
            coordinate = object_to_head @ vertex.co
            coordinate.x *= 1.92
            coordinate.z *= 1.71
            coordinate.y = coordinate.y * 0.34 + 0.4
            vertex.co = head_to_object @ coordinate
    for polygon in body.data.polygons:
        vertex = body.data.vertices[polygon.vertices[0]]
        part = part_names.get(vertex.groups[0].group, "") if vertex.groups else ""
        polygon.material_index = (
            0 if part in ("Head", "Neck", "LeftHand", "RightHand")
            else 2 if part.endswith(("Leg", "Foot")) or part == "Hips"
            else 1
        )
    body.data.update()


def add_symbols(scene, anchor, rig, performances, events, fps):
    materials = {
        "stone": make_material("Basalt", (0.23, 0.30, 0.34)),
        "light": make_material("Warm Accent", (0.95, 0.43, 0.12)),
        "cloud": make_material("Cloud Blue", (0.28, 0.53, 0.78)),
        "metal": make_material("Umbrella Shaft", (0.10, 0.07, 0.055)),
        "moon": make_material("Moon Surface", (0.52, 0.54, 0.60)),
    }
    previous, starts = "none", []
    for performance in performances:
        symbol = performance["symbol"]
        if symbol != previous:
            starts.append((symbol, frame_of(performance["cue_time"], fps)))
            previous = symbol
    for event in events:
        first = frame_of(event["time"], fps)
        # A release ends the continuous carried-prop state.
        starts = [(symbol, frame) for symbol, frame in starts
                  if symbol not in ("stones", "release_stones") or frame < first]
        starts = [(symbol, frame) for symbol, frame in starts if symbol != "release_stones"]
        starts += [("release_stones", first), ("none", min(scene.frame_end + 1, first + round(0.85 * fps)))]
    starts.sort(key=lambda item: item[1])
    starts.append(("none", scene.frame_end + 1))
    for (symbol, first), (_, end) in zip(starts, starts[1:]):
        if symbol == "none" or end <= first:
            continue
        if symbol in ("stones", "release_stones"):
            parts = [((-0.35, -0.22, 0.49), (0.12, 0.08, 0.095), "stone"),
                     ((0.33, -0.18, 0.52), (0.11, 0.095, 0.08), "stone")]
        elif symbol == "cloud":
            parts = [((0.28 + i * 0.13, 0.14, 1.66 - abs(i - 1) * 0.08),
                      (0.17, 0.10, 0.12), "cloud") for i in range(3)]
        elif symbol == "umbrella":
            parts = [((0, -0.02, 1.80), (1.0, 0.84, 1.0), "light"),
                     ((0.18, -0.22, 1.40), (1.0, 1.0, 1.0), "metal")]
        elif symbol == "moon":
            parts = [((0.48, 0.22, 1.85), (0.27, 0.27, 0.27), "moon")]
        elif symbol == "path":
            parts = [((0.56, 0.20 + i * 0.16, 0.035), (0.08, 0.08, 0.018), "light") for i in range(3)]
        else:
            parts = [((0.37, 0.15, 1.55), (0.13, 0.13, 0.13), "light")]
        for index, (location, scale, material) in enumerate(parts):
            if symbol == "umbrella" and index == 0:
                bpy.ops.mesh.primitive_cone_add(vertices=24, radius1=0.61, radius2=0.065, depth=0.19)
            elif symbol == "umbrella":
                bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=0.021, depth=0.73)
            else:
                bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3 if symbol == "moon" else 2)
            obj = bpy.context.object
            obj.name = "Narrative Symbol " + symbol
            obj.data.materials.append(materials[material])
            obj.parent = anchor
            obj.location = location
            obj.scale = (0, 0, 0)
            obj.keyframe_insert(data_path="scale", frame=max(0, first - 1))
            obj.scale = scale
            obj.keyframe_insert(data_path="scale", frame=first)
            obj.keyframe_insert(data_path="scale", frame=end - 1)
            obj.scale = (0, 0, 0)
            obj.keyframe_insert(data_path="scale", frame=end)
            if symbol in ("stones", "release_stones"):
                hand = "LeftHand" if index == 0 else "RightHand"
                frames = range(first, end, 2) if symbol == "stones" else [first]
                for frame in frames:
                    scene.frame_set(frame)
                    point = pose_world(rig, hand) - anchor.matrix_world.translation
                    point.y -= 0.09
                    obj.location = point
                    obj.keyframe_insert(data_path="location", frame=frame)
                if symbol == "release_stones":
                    obj.location += Vector((0.17 if index == 0 else -0.17, -0.16, 0))
                    obj.location.z = 0.10
                    obj.keyframe_insert(data_path="location", frame=min(end - 1, first + round(fps * 0.55)))


def add_audio(scene, source, expected_frames):
    editor = scene.sequence_editor_create()
    # Blender resolves project-relative paths relative to the loaded character blend until save.
    sound = editor.strips.new_sound("Original Narration", str(source), 1, 1)
    audible_frames = sound.frame_final_end - sound.frame_final_start
    if audible_frames < expected_frames - 1:
        raise ValueError(f"Blender audio is truncated: {audible_frames} of {expected_frames} frames.")
    # PackedFile does not always support every compressed codec. Retain job-relative path.
    sound.sound.filepath = str(source)
    sound.show_waveform = True
    scene.sync_mode = "AUDIO_SYNC"
    return sound


def build(job_dir, timeline, correction, build_stage):
    job = Path(job_dir)
    source = job / timeline["audio_path"]
    output = job / "production.blend"
    fps, duration = timeline["fps"], timeline["duration_seconds"]
    frame_count = math.ceil(duration * fps - 1e-8)
    bpy.ops.wm.open_mainfile(filepath=timeline["character"]["rig_path"])
    scene = bpy.context.scene
    rig = bpy.data.objects.get("Character_Rig")
    if rig is None or rig.type != "ARMATURE":
        raise ValueError("The selected character has no verified armature.")
    rig.animation_data_clear()
    rig.animation_data_create()
    rig.location = (0, 0, 0)
    # The template rig's X rotation converts the FBX Y-up axis to Blender Z-up.
    # Its mesh vertices are authored in armature-local centimetres.
    body = bpy.data.objects.get("Character_Body")
    if body is None:
        raise ValueError("The selected character has no skinned body.")
    if rig.get("studio_character_id") != "char_mixamo_ch09":
        body.matrix_parent_inverse = Matrix.Identity(4)
        refine_fallback_body(body, rig)
    foot_groups = {group.index for group in body.vertex_groups
                   if canonical(group.name).endswith(("Foot", "ToeBase", "Toe_End"))}
    foot_vertices = [vertex.index for vertex in body.data.vertices
                     if any(group.group in foot_groups and group.weight > 0.2 for group in vertex.groups)]
    if not foot_vertices:
        foot_vertices = [vertex.index for vertex in body.data.vertices]
    bpy.context.view_layer.update()
    scene.frame_start, scene.frame_end = 1, frame_count
    scene.render.resolution_x, scene.render.resolution_y = 720, 1280
    scene.render.resolution_percentage = 100
    scene.render.fps, scene.render.fps_base = fps, 1.0
    camera = configure_environment(scene, timeline["environment"], build_stage)

    cache, applied, warnings, path = {}, [], [], []
    offset = Vector((0, 0, 0))
    clips = timeline["clips"]
    for index, clip in enumerate(clips):
        asset = clip["asset_id"]
        if asset not in cache:
            try:
                cache[asset] = tracked_action(rig, clip["verified_path"])
            except (ValueError, RuntimeError) as exc:
                warnings.append({"asset_id": asset, "clip_id": clip["clip_id"], "reason": str(exc)})
                continue
        action, slot, evidence = cache[asset]
        first = frame_of(clip["timeline_start"], fps)
        next_frame = frame_of(clips[index + 1]["timeline_start"], fps) if index + 1 < len(clips) else frame_count + 1
        extension = round(clips[index + 1]["blend_in"] * fps) if index + 1 < len(clips) else 0
        last = min(frame_count + 1, max(first + 1, next_frame + extension))
        source_seconds = add_strip(rig, clip, action, slot, evidence, first, last, fps, index)
        travel = Vector((*evidence["root_travel_xy_m"], 0))
        velocity = travel / (source_seconds * fps) if clip["root_motion_mode"] == "walk" else Vector((0, 0, 0))
        path.append((first, offset.copy(), velocity))
        offset += velocity * (next_frame - first)
        applied.append({"asset_id": asset, "clip_id": clip["clip_id"], "action": action.name,
                        "scene_frames": [first, last], **evidence})
    # FBX imports can reset FPS to their source settings, so author playback/audio afterwards.
    scene.render.fps, scene.render.fps_base = fps, 1.0
    anchor = empty(scene, "Performance Path")
    starts = [entry[0] for entry in path]
    for frame in range(1, frame_count + 1):
        if not path:
            break
        first, start, velocity = path[max(0, bisect_right(starts, frame) - 1)]
        anchor.location = start + velocity * max(0, frame - first)
        anchor.keyframe_insert(data_path="location", frame=frame)
    rig.parent = anchor
    add_gaze(scene, rig, timeline["performances"], fps)
    configure_cameras(scene, camera, anchor, timeline["shots"], fps, correction)
    if applied:
        for frame in range(1, frame_count + 1):
            scene.frame_set(frame)
            toes = min(pose_world(rig, foot).z for foot in ("LeftToeBase", "RightToeBase"))
            evaluated = body.evaluated_get(bpy.context.evaluated_depsgraph_get())
            mesh_floor = min((evaluated.matrix_world @ evaluated.data.vertices[index].co).z
                             for index in foot_vertices)
            target_offset = max(0.021 - toes, 0.004 - mesh_floor)
            rig.delta_location.z = max(-0.30, min(0.30, rig.delta_location.z + target_offset))
            rig.keyframe_insert(data_path="delta_location", index=2, frame=frame)
    add_symbols(scene, anchor, rig, timeline["performances"], timeline.get("symbol_events", []), fps)
    sound = add_audio(scene, source, frame_count)
    # Prefer exact original bytes, with a relative external path as a recovery.
    try:
        sound.sound.pack()
        packed = sound.sound.packed_file
        if not packed or sha256(packed.data).hexdigest() != timeline["audio_sha256"]:
            sound.sound.unpack(method="REMOVE")
    except RuntimeError:
        pass
    scene.frame_set(1)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.region_3d.view_perspective = "CAMERA"
                area.spaces.active.overlay.show_overlays = False
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(output))
    sound.sound.filepath = "//" + source.name
    bpy.ops.wm.save_as_mainfile(filepath=str(output), relative_remap=False)
    artifact(job, "blender_execution_report.json", "blender-engineer", {
        "blend_path": str(output), "applied_clips": applied, "warnings": warnings,
        "scene_frames": [scene.frame_start, scene.frame_end], "fps": scene.render.fps,
        "fps_base": scene.render.fps_base, "narration_packed": sound.sound.packed_file is not None,
    }, ["master_timeline.json"], ["Imported local FBX files and checked bones against the existing rig."],
       warnings, "failed" if warnings else "passed")

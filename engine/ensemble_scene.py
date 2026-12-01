"""Assemble multiple independent, skinned performers and their physical story sets."""
import math

import bpy
from mathutils import Matrix, Vector

from blender_common import iter_action_fcurves, make_material, pose_world
from engine.narration_scene import add_gaze, add_strip, canonical, empty, frame_of, tracked_action
from engine.story_sets import STRIDE, beam, box, build_sets, pebble, surface


def load_actors(cast, scene):
    loaded = {}
    for index, actor in enumerate(cast):
        if index == 0:
            objects = list(scene.objects)
        else:
            with bpy.data.libraries.load(actor["rig_path"], link=False) as (source, destination):
                destination.objects = source.objects
            objects = [obj for obj in destination.objects if obj]
            collection = bpy.data.collections.new("Cast | " + actor["name"])
            scene.collection.children.link(collection)
            for obj in objects:
                collection.objects.link(obj)
        rig = next(obj for obj in objects if obj.type == "ARMATURE")
        meshes = [obj for obj in objects if obj.type == "MESH" and
                  any(mod.type == "ARMATURE" and mod.object == rig for mod in obj.modifiers)]
        body = max(meshes, key=lambda obj: len(obj.data.vertices))
        rig.name, body.name = actor["rig_object"], actor["body_object"]
        rig["story_actor_id"] = actor["actor_id"]
        rig["story_character"] = actor["name"]
        rig.animation_data_clear()
        rig.animation_data_create()
        rig.location = (0, 0, 0)
        root = empty(scene, actor["name"] + " blocking")
        rig.parent = root
        rig.matrix_parent_inverse = Matrix.Identity(4)
        loaded[actor["actor_id"]] = {"rig": rig, "body": body, "meshes": meshes, "root": root,
                                    "character": actor}
    return loaded


def attach_actions(rig, clips, fps, last_frame, attempt):
    cache, applied, warnings = {}, [], []
    for index, clip in enumerate(clips):
        asset = clip["asset_id"]
        if asset not in cache:
            try:
                cache[asset] = tracked_action(rig, clip["verified_path"])
            except (ValueError, RuntimeError) as exc:
                warnings.append({"actor_id": clip["actor_id"], "asset_id": asset,
                                 "clip_id": clip["clip_id"], "reason": str(exc)})
                continue
        action, slot, evidence = cache[asset]
        first = frame_of(clip["timeline_start"], fps)
        following = clips[index + 1] if index + 1 < len(clips) else None
        end = frame_of(following["timeline_start"], fps) if following else last_frame + 1
        extension = round(fps * following["blend_in"]) if following else 0
        last = min(last_frame + 1, max(first + 1, end + extension))
        add_strip(rig, clip, action, slot, evidence, first, last, fps, index)
        applied.append({"actor_id": clip["actor_id"], "asset_id": asset, "clip_id": clip["clip_id"],
                        "action": action.name, "scene_frames": [first, last], **evidence})
    return applied, warnings


def key_blocking(actors, ensemble, fps, frame_end):
    slots = tuple(actors)
    count = len(slots)
    last_location = None
    position = {}
    for index, shot in enumerate(ensemble["shots"]):
        place = shot["location"]
        dx = ensemble["sets"].index(place) * STRIDE
        first = frame_of(shot["start_time"], fps)
        last = min(frame_end, frame_of(shot["end_time"], fps) - 1)
        cut = last_location is not None and place != last_location
        gaze_target = {}
        for i, actor_id in enumerate(slots):
            perf = ensemble["performances"][actor_id][index]
            spacing = 0.82 if place == "park" and shot["framing"] == "group" else 1.10 if count == 3 else 1.27
            x = dx + (i - (count - 1) / 2) * spacing
            y = 0.15 + (0.24 if count == 3 and i == 1 else 0.0)
            start = position[actor_id].copy() if actor_id in position and not cut else Vector((x, y, 0))
            end = Vector((x, start.y, 0))
            if perf["mode"] == "walk":
                end.y -= min(1.15, (last - first) / fps * 0.32)
            root = actors[actor_id]["root"]
            if cut:
                root.location = position[actor_id]
                root.keyframe_insert(data_path="location", frame=first - 1)
            root.location = start
            root.keyframe_insert(data_path="location", frame=first)
            root.location = end
            root.keyframe_insert(data_path="location", frame=max(first, last))
            position[actor_id] = end
            gaze_target[actor_id] = perf["look_at"]
        for i, actor_id in enumerate(slots):
            root = actors[actor_id]["root"]
            target = gaze_target[actor_id]
            sign = (1 if slots.index(target) > i else -1) if target in slots else 0
            yaw = math.radians(37 * sign if sign else (3 - i * 5))
            root.rotation_euler.z = yaw
            root.keyframe_insert(data_path="rotation_euler", index=2,
                                 frame=min(last, first + 8) if index else first)
            root.keyframe_insert(data_path="rotation_euler", index=2, frame=max(first, last - 6))
        last_location = place

    for actor_id, actor in actors.items():
        entrance = frame_of(actor["character"]["entrance"], fps)
        if entrance <= 1:
            continue
        for mesh in actor["meshes"]:
            for key in ("hide_render", "hide_viewport"):
                setattr(mesh, key, True)
                mesh.keyframe_insert(data_path=key, frame=1)
                mesh.keyframe_insert(data_path=key, frame=entrance - 1)
                setattr(mesh, key, False)
                mesh.keyframe_insert(data_path=key, frame=entrance)


def key_head_turn(rig, actor_id, performances, slots, fps):
    side = slots.index(actor_id)
    source = []
    for performance in performances:
        target = performance["look_at"]
        gaze = performance["gaze"]
        if target in slots:
            gaze = "side_right" if slots.index(target) > side else "side"
        source.append({**performance, "gaze": gaze})
    add_gaze(bpy.context.scene, rig, source, fps)


def build_cameras(scene, ensemble, fps, attempt):
    for index, shot in enumerate(ensemble["shots"]):
        location = shot["location"]
        x = ensemble["sets"].index(location) * STRIDE
        count = len(shot["actors"])
        framing = shot["framing"]
        width = (7.85 if framing == "wide" else 6.95) if count >= 3 else (
            6.65 if framing == "wide" else 5.85)
        x_offset = (0.55 if index % 2 else -0.31) if count > 1 else -0.45
        data = bpy.data.cameras.new(shot["shot_id"])
        camera = bpy.data.objects.new(shot["shot_id"] + " " + location + " " + framing, data)
        scene.collection.objects.link(camera)
        target_x = x - 0.24 if count == 1 and len(ensemble["cast"]) > 1 else x
        camera.location = (x + x_offset, -width - attempt * 0.57, 2.35 if framing == "wide" else 1.85)
        target = Vector((target_x, 0.15, 0.94))
        camera.rotation_euler = (target - camera.location).to_track_quat("-Z", "Y").to_euler()
        data.lens = 34 if framing == "wide" else 36
        data.clip_end = 160
        first = frame_of(shot["start_time"], fps)
        marker = scene.timeline_markers.new(shot["shot_id"] + " | " + location, frame=first)
        marker.camera = camera
        if index == 0:
            scene.camera = camera


def ground_cast(scene, actors):
    """Keep each actor's weighted footwear above the walkable surface."""
    for actor in actors.values():
        body = actor["body"]
        groups = {group.index for group in body.vertex_groups
                  if canonical(group.name).endswith(("Foot", "ToeBase", "Toe_End"))}
        actor["feet"] = [v.index for v in body.data.vertices
                         if any(g.group in groups and g.weight > 0.30 for g in v.groups)]
    for frame in range(scene.frame_start, scene.frame_end + 1, 2):
        scene.frame_set(frame)
        depsgraph = bpy.context.evaluated_depsgraph_get()
        for actor in actors.values():
            rig, body = actor["rig"], actor["body"]
            toe = min(pose_world(rig, name).z for name in ("LeftToeBase", "RightToeBase"))
            evaluated = body.evaluated_get(depsgraph)
            floor = min(((evaluated.matrix_world @ evaluated.data.vertices[id].co).z
                         for id in actor["feet"]), default=toe - 0.024)
            adjust = max(0.019 - toe, 0.003 - floor)
            rig.delta_location.z = max(-0.33, min(0.33, rig.delta_location.z + adjust))
            rig.keyframe_insert(data_path="delta_location", index=2, frame=frame)


def visibility(obj, first, last):
    if first > 1:
        obj.hide_render = obj.hide_viewport = True
        obj.keyframe_insert(data_path="hide_render", frame=1)
        obj.keyframe_insert(data_path="hide_viewport", frame=1)
        obj.keyframe_insert(data_path="hide_render", frame=first - 1)
        obj.keyframe_insert(data_path="hide_viewport", frame=first - 1)
    obj.hide_render = obj.hide_viewport = False
    obj.keyframe_insert(data_path="hide_render", frame=first)
    obj.keyframe_insert(data_path="hide_viewport", frame=first)
    if last >= first:
        obj.keyframe_insert(data_path="hide_render", frame=last)
        obj.keyframe_insert(data_path="hide_viewport", frame=last)
        obj.hide_render = obj.hide_viewport = True
        obj.keyframe_insert(data_path="hide_render", frame=last + 1)
        obj.keyframe_insert(data_path="hide_viewport", frame=last + 1)


def curve_tube(name, points, thickness, material, bezier=False):
    curve = bpy.data.curves.new(name, "CURVE")
    curve.dimensions = "3D"
    curve.resolution_u = 12
    curve.bevel_depth, curve.bevel_resolution = thickness, 3
    spline = curve.splines.new("BEZIER" if bezier else "POLY")
    if bezier:
        spline.bezier_points.add(len(points)-1)
        for point, xyz in zip(spline.bezier_points, points):
            point.co, point.handle_left_type, point.handle_right_type = xyz, "AUTO", "AUTO"
    else:
        spline.points.add(len(points)-1)
        for point, xyz in zip(spline.points, points):
            point.co = (*xyz, 1.0)
    obj = bpy.data.objects.new(name, curve)
    bpy.context.scene.collection.objects.link(obj)
    obj.data.materials.append(material)
    return obj


def build_bucket(actor, prop, mats, fps, end):
    root = empty(bpy.context.scene, "Handled bucket | " + actor["character"]["name"])
    verts = []
    count = 18
    for radius, z in ((.104,-.29),(.132,-.09),(.114,-.093),(.086,-.267)):
        verts += [(radius*math.cos(i*math.tau/count), radius*math.sin(i*math.tau/count), z)
                  for i in range(count)]
    faces = [(level*count+i, level*count+(i+1)%count, (level+1)*count+(i+1)%count, (level+1)*count+i)
             for level in range(3) for i in range(count)]
    faces += [tuple(reversed(range(count))), tuple(3*count+i for i in range(count))]
    wooden = surface("Bucket staves", verts, faces, mats["wood"])
    wire = curve_tube("Bucket iron handle", [(0,.124,-.112),(0,.08,-.037),(0,0,0),
                                             (0,-.08,-.037),(0,-.124,-.112)], .012, mats["metal"], True)
    water = surface("Bucket contents", [(0.11*math.cos(i*math.tau/count),0.11*math.sin(i*math.tau/count),-.115)
                                        for i in range(count)], [tuple(range(count))], mats["water"])
    first, last = frame_of(prop["start"],fps), min(end, frame_of(prop["end"],fps)-1)
    for part in (wooden, wire, water):
        part.parent = root
        part["story_prop"] = "bucket"
        visibility(part, first, last)
    scene = bpy.context.scene
    for frame in range(first, last+1, 2):
        scene.frame_set(frame)
        wrist = pose_world(actor["rig"], prop["hand"])
        root.location = wrist + Vector((0,-0.035,0.015))
        root.keyframe_insert(data_path="location", frame=frame)


def umbrella_grip(scene, actor, first, last):
    rig = actor["rig"]
    aim = empty(scene, "Umbrella grip")
    aim.parent = actor["root"]
    aim.location = (-0.30, -0.22, 1.23)
    forearm = next(bone for bone in rig.pose.bones if canonical(bone.name) == "RightForeArm")
    ik = forearm.constraints.new("IK")
    ik.name, ik.target, ik.chain_count = "Reach for umbrella", aim, 2
    ik.use_stretch = False
    ik.influence = 0.0
    ik.keyframe_insert(data_path="influence", frame=max(0, first-7))
    ik.influence = 0.86
    ik.keyframe_insert(data_path="influence", frame=min(last, first+8))
    ik.keyframe_insert(data_path="influence", frame=last)


def build_umbrella(scene, actor, prop, mats, fps, end):
    first, last = frame_of(prop["start"],fps), min(end, frame_of(prop["end"],fps))
    umbrella_grip(scene, actor, first, last)
    canopy = empty(scene, "Opening umbrella canopy")
    reds = [make_material("Umbrella papaya", (0.80,0.095,0.036)),
            make_material("Umbrella apricot", (0.91,0.32,0.055))]
    green = mats["metal"]
    for i in range(8):
        a,b = i*math.tau/8,(i+1)*math.tau/8
        verts = [(0,0,.31),(.57*math.cos(a),.48*math.sin(a),.19),(.57*math.cos(b),.48*math.sin(b),.19),
                 (1.28*math.cos(a),1.10*math.sin(a),0),(1.28*math.cos(b),1.10*math.sin(b),0)]
        panel = surface("Umbrella canvas panel", verts, [(0,1,2),(1,3,4,2)], reds[i%2])
        panel.parent = canopy
        panel["story_prop"] = "umbrella"
        visibility(panel, first, last)
    bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=0.023, depth=1)
    shaft = bpy.context.object
    shaft.name = "Umbrella telescopic shaft"
    shaft.data.materials.append(green)
    shaft["story_prop"] = "umbrella"
    visibility(shaft, first, last)
    for frame in range(first,last+1,2):
        scene.frame_set(frame)
        grip = pose_world(actor["rig"], "RightHand")
        center = actor["root"].matrix_world.translation.copy()
        center.x -= .62
        center.y -= .17
        center.z = max(1.87, grip.z + .26)
        openness = min(1.0, .16 + (frame-first) / (0.40*fps))
        canopy.location, canopy.scale = center, (openness, openness, 1)
        canopy.keyframe_insert(data_path="location",frame=frame)
        canopy.keyframe_insert(data_path="scale",frame=frame)
        vector = center-grip
        shaft.location = grip.lerp(center,.50)
        shaft.rotation_euler = vector.to_track_quat("Z","Y").to_euler()
        shaft.scale.z = vector.length
        for key in ("location","rotation_euler","scale"):
            shaft.keyframe_insert(data_path=key,frame=frame)


def build_cloud(scene, actor, prop, mats, fps, last_frame):
    root = empty(scene, "Drifting rain cloud")
    root.parent = actor["root"]
    cloudy = make_material("Cloud slate", (0.26,0.32,0.42))
    first,last = frame_of(prop["start"],fps), min(last_frame,frame_of(prop["end"],fps)-1)
    for index, (x,y,z) in enumerate(((-.35,0,1.98),(-.11,0,2.10),(.14,0,2.04),(.38,0,1.98))):
        obj = pebble("Rain cloud puff",(x,y,z),(.26,.27,.18),cloudy,3)
        obj.parent = root
        obj["story_prop"] = "rain_cloud"
        visibility(obj,first,last)
    for i in range(11):
        drop = pebble("Blue falling raindrop",((i%5-2)*.15, (i//5-1)*.10,1.83),
                      (.019,.019,.043),mats["water"],1)
        drop.parent = root
        visibility(drop,first,last)
        for frame in range(first,last+1,2):
            drop.location.z = 1.89 - ((frame-first+i*4) % 18)/18*.40
            drop.keyframe_insert(data_path="location",index=2,frame=frame)
    root.location.z = 0.04
    root.keyframe_insert(data_path="location",frame=first)
    root.location.z = -.03
    root.keyframe_insert(data_path="location",frame=last)


def build_pipeline(scene, ensemble, prop, mats, fps):
    base = ensemble["sets"].index("village") * STRIDE
    begin = frame_of(prop["start"],fps)
    completed = frame_of(prop["completion"],fps)
    coords = ((-3.6,3.9,.51),(-2.6,2.50,.45),(-1.48,1.30,.44),(.12,1.10,.48),
              (1.74,.70,.55),(2.34,.42,.60),(2.34,-.10,.59))
    for i,(a,b) in enumerate(zip(coords,coords[1:])):
        start = (base+a[0],a[1],a[2])
        end = (base+b[0],b[1],b[2])
        frame = round(begin + (completed-begin-8)*i/(len(coords)-1))
        pipe = beam("Working village pipe section",start,end,.095,mats["metal"],vertices=14)
        pipe["story_prop"] = "pipeline"
        pipe.scale.z=0.015
        pipe.keyframe_insert(data_path="scale",frame=frame)
        pipe.scale.z=1
        pipe.keyframe_insert(data_path="scale",frame=min(completed,frame+12))
        joint = pebble("Copper elbow coupling",end,(.117,.117,.117),mats["metal"],2)
        trestle = box("Pipeline timber support",(end[0],end[1],end[2]*.45),
                      (.15,.26,end[2]*.9),mats["wood"],.025)
        for piece in (pipe,joint,trestle):
            visibility(piece, max(begin,frame), scene.frame_end)
    trough = box("Village stone water trough", (base+2.34,-.32,.13),(.86,.62,.25),mats["rock"],.06)
    trough["story_prop"] = "pipeline"
    pool = box("Trough now filled", (base+2.34,-.32,.263),(.67,.45,.008),mats["water"],.02)
    visibility(pool,completed,scene.frame_end)
    stream = curve_tube("Visible water from pipeline",[
        (base+2.34,-.10,.59), (base+2.34,-.23,.51), (base+2.34,-.31,.38),
        (base+2.34,-.33,.269)],.046,mats["water"], True)
    visibility(stream,completed,scene.frame_end)
    for i in range(8):
        drop=pebble("Trough water splash",(base+2.34,-.33,.28),(.032,.032,.023),mats["foam"],2)
        visibility(drop,completed,scene.frame_end)
        for frame in range(completed,scene.frame_end+1,4):
            phase=((frame-completed + i*3) % 22)/22
            angle=i*math.tau/8
            drop.location=(base+2.34+phase*.23*math.cos(angle), -.33+phase*.19*math.sin(angle),
                           .27+math.sin(phase*math.pi)*.12)
            drop.keyframe_insert(data_path="location",frame=frame)


def assemble_cast(scene, timeline, attempt):
    ensemble = timeline["ensemble"]
    fps = timeline["fps"]
    actors = load_actors(ensemble["cast"], scene)
    mats = build_sets(scene, ensemble["sets"])
    applied, warnings = [], []
    for actor_id, actor in actors.items():
        clips = [clip for clip in timeline["clips"] if clip["actor_id"] == actor_id]
        verified, problems = attach_actions(actor["rig"], clips, fps, scene.frame_end, attempt)
        applied += verified
        warnings += problems
    scene.render.fps, scene.render.fps_base = fps, 1.0
    key_blocking(actors, ensemble, fps, scene.frame_end)
    for actor_id, actor in actors.items():
        key_head_turn(actor["rig"], actor_id, ensemble["performances"][actor_id], tuple(actors), fps)
    build_cameras(scene, ensemble, fps, attempt)
    ground_cast(scene, actors)
    for prop in ensemble["props"]:
        kind = prop["kind"]
        if kind == "pipeline":
            build_pipeline(scene,ensemble,prop,mats,fps)
        else:
            actor=actors[prop["actor_id"]]
            if kind == "bucket":
                build_bucket(actor,prop,mats,fps,scene.frame_end)
            elif kind == "umbrella":
                build_umbrella(scene,actor,prop,mats,fps,scene.frame_end)
            elif kind == "rain_cloud":
                build_cloud(scene,actor,prop,mats,fps,scene.frame_end)
    # Reuse the prior hand-tracked stone sequence on the traveler.
    lead_id = ensemble["cast"][0]["actor_id"]
    if timeline.get("symbol_events"):
        from engine.narration_scene import add_symbols

        lead=actors[lead_id]
        add_symbols(scene,lead["root"],lead["rig"],ensemble["performances"][lead_id],
                    timeline["symbol_events"],fps)
    return applied, warnings

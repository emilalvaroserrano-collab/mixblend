"""Build lit, camera-ready physical sets for grounded narrative locations."""
import math
import random

import bpy
from mathutils import Vector

from blender_common import make_material


STRIDE = 42


def material(name, color, light=None, grain=3.0, roughness=0.88):
    mat = make_material(name, color, roughness)
    if light is None:
        return mat
    nodes = mat.node_tree.nodes
    shader = nodes.get("Principled BSDF")
    noise = nodes.new("ShaderNodeTexNoise")
    coords = nodes.new("ShaderNodeTexCoord")
    noise.inputs["Scale"].default_value = grain
    noise.inputs["Detail"].default_value = 2.3
    mat.node_tree.links.new(coords.outputs["Object"], noise.inputs["Vector"])
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.17
    ramp.color_ramp.elements[0].color = (*color, 1)
    ramp.color_ramp.elements[1].position = 0.85
    ramp.color_ramp.elements[1].color = (*light, 1)
    mat.node_tree.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    mat.node_tree.links.new(ramp.outputs["Color"], shader.inputs["Base Color"])
    return mat


def assign(obj, name, mat):
    obj.name = name
    if mat:
        obj.data.materials.append(mat)
    return obj


def box(name, point, size, mat, bevel=0.0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=point)
    obj = assign(bpy.context.object, name, mat)
    if bevel:
        obj.dimensions = size
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        modifier = obj.modifiers.new("Soft edges", "BEVEL")
        modifier.width, modifier.segments = bevel, 2
        obj.modifiers.new("Weighted face normals", "WEIGHTED_NORMAL")
    else:
        obj.scale = size
    return obj


def pebble(name, point, size, mat, subdivisions=2, angle=0.0):
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=subdivisions, location=point)
    obj = assign(bpy.context.object, name, mat)
    obj.scale = size
    obj.rotation_euler.z = angle
    return obj


def beam(name, start, end, radius, mat, top=None, vertices=10):
    a, b = Vector(start), Vector(end)
    path = b - a
    bpy.ops.mesh.primitive_cone_add(vertices=vertices, radius1=radius,
                                   radius2=radius if top is None else top,
                                   depth=max(0.002, path.length), location=(a + b) / 2)
    obj = assign(bpy.context.object, name, mat)
    obj.rotation_euler = path.to_track_quat("Z", "Y").to_euler()
    return obj


def surface(name, vertices, faces, mat):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return assign(obj, name, mat)


def path_strip(name, x, mat, width, turn=0.8):
    rows = []
    for i in range(46):
        y = -8 + 0.5 * i
        offset = turn * math.sin(y * 0.37) + 0.035 * math.cos(y * 2)
        rows += [(x + offset - width, y, -0.008), (x + offset + width, y, -0.008)]
    return surface(name, rows, [(i, i+1, i+3, i+2) for i in range(0, len(rows)-2, 2)], mat)


def make_tree(rng, title, x, y, height, bark, leaves, conifer=False):
    beam(title + " trunk", (x, y, -0.15), (x + 0.09 * height, y, height * 0.81),
         height * 0.048, bark, height * 0.021)
    if conifer:
        for i, fraction in enumerate((0.53, 0.71, 0.88)):
            middle = height * fraction
            beam(title + " needles", (x, y, middle - height * 0.21),
                 (x + 0.09 * height, y, middle + height * 0.24),
                 height * (0.19 - i*0.033), leaves[i % len(leaves)], 0.06)
    else:
        for i in range(4):
            offset_x, offset_y = rng.uniform(-0.32, 0.32), rng.uniform(-0.25, 0.25)
            offset_z = rng.uniform(-0.14, 0.16)
            point = (x + height * offset_x, y + height * offset_y, height * (0.79 + offset_z))
            if i < 3:
                beam(title + " branch", (x + height * 0.05, y, height * 0.57), point,
                     height * 0.022, bark, height * 0.008, vertices=7)
            pebble(title + " crown", point, (height * 0.31, height * 0.28, height * 0.27),
                   leaves[i % len(leaves)], angle=rng.uniform(0, 6.28))


def fence(x, y, length, mat, label):
    for i in range(length + 1):
        box(label + " post", (x + i, y, 0.33), (0.105, 0.105, 0.75), mat, 0.02)
    for z in (0.25, 0.56):
        box(label + " rail", (x + length / 2, y, z), (length + 0.10, 0.085, 0.085), mat, 0.014)


def home(x, y, width, depth, height, walls, roof, boards, glass):
    box("Village house plaster", (x, y, height/2), (width, depth, height), walls, 0.045)
    ridge = height + width * 0.31
    y0, y1 = y - depth/2 - 0.16, y + depth/2 + 0.15
    eaves = width/2 + 0.18
    verts = [(x-eaves,y0,height), (x+eaves,y0,height), (x,y0,ridge),
             (x-eaves,y1,height), (x+eaves,y1,height), (x,y1,ridge)]
    surface("Village terracotta roof", verts, [(0,1,2),(3,5,4),(0,2,5,3),(1,4,5,2)], roof)
    box("Village wooden door", (x, y0+0.14, 0.46), (0.42, 0.10, 0.94), boards, 0.026)
    for direction in (-1, 1):
        window_x = x + direction * width * 0.30
        box("Window oak frame", (window_x, y0+0.13, height * 0.63), (0.43,0.13,0.50), boards, 0.035)
        box("Window warm panes", (window_x, y0+0.052, height * 0.63), (0.33,0.041,0.40), glass, 0.012)
        box("Window sash", (window_x, y0+0.015, height * 0.63), (0.045,0.048,0.39), boards)
    box("Village chimney", (x + width*0.29, y + depth*0.19, ridge-0.02),
        (0.27, 0.28, 0.86), walls, 0.018)


def build_sets(scene, locations):
    world = scene.world or bpy.data.worlds.new("Story sky")
    scene.world = world
    world.use_nodes = True
    nodes = world.node_tree.nodes
    background = nodes.get("Background")
    sky = nodes.new("ShaderNodeTexSky")
    sky.sky_type = "MULTIPLE_SCATTERING"
    sky.sun_elevation = math.radians(31)
    sky.sun_rotation = math.radians(225)
    sky.sun_disc = False
    world.node_tree.links.new(sky.outputs[0], background.inputs["Color"])
    background.inputs["Strength"].default_value = 0.35
    lamp = bpy.data.lights.new("Afternoon sun", "SUN")
    lamp.energy = 2.0
    lamp.color = (1.0, 0.78, 0.55)
    lamp.angle = math.radians(9.0)
    sun = bpy.data.objects.new(lamp.name, lamp)
    scene.collection.objects.link(sun)
    sun.rotation_euler = (0.65, -0.57, -0.55)
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    mats = {
        "ground": material("Moss and meadow", (0.115,0.22,0.071),(0.33,0.46,0.14), 1.4),
        "path": material("Pale ochre footpath", (0.31,0.20,0.09),(0.66,0.47,0.24), 5.6),
        "bark": material("Warm bark", (0.14,0.065,0.035),(0.30,0.16,0.078), 3.6),
        "foliage": [material("Canopy " + c, rgb) for c,rgb in (
            ("fern",(0.095,0.30,0.117)), ("lime",(0.29,0.46,0.083)),
            ("jade",(0.075,0.30,0.20)), ("gold",(0.48,0.53,0.12)))],
        "fern": material("Reed green", (0.25,0.41,0.09)),
        "rock": material("Weathered shale", (0.23,0.27,0.25),(0.48,0.52,0.47), 2.1),
        "wood": material("Oiled timber", (0.27,0.119,0.045),(0.50,0.28,0.10), 3.7),
        "sand": material("River silt", (0.32,0.25,0.11),(0.55,0.41,0.21), 5.0),
        "water": material("River turquoise", (0.018,0.27,0.34),(0.058,0.62,0.63), 1.5, 0.23),
        "foam": material("River glints", (0.36,0.81,0.78), roughness=0.29),
        "roof": material("Baked terracotta", (0.35,0.079,0.048),(0.66,0.25,0.11), 6.0),
        "walls": material("Cream plaster", (0.64,0.43,0.23),(0.91,0.72,0.46), 2.1),
        "teal": material("Sage plaster", (0.18,0.34,0.25),(0.36,0.53,0.39), 2.1),
        "glass": material("Amber glass", (0.73,0.48,0.19), roughness=0.45),
        "petals": material("Meadow flowers", (0.94,0.73,0.22)),
        "metal": material("Copper oxide pipe", (0.19,0.35,0.33), roughness=0.42),
    }
    for i, location in enumerate(locations):
        x = i * STRIDE
        rng = random.Random(189 + i)
        collection = bpy.data.collections.new("Story set | " + location)
        scene.collection.children.link(collection)
        existing = set(scene.objects)
        land = box("Story terrain " + location, (x, 4, -0.18), (38, 38, 0.30), mats["ground"])
        land["story_setting"] = location
        if location == "interior":
            box("Workshop hardwood floor", (x, 1.0, -0.11), (11, 13, 0.22), mats["wood"])
            box("Workshop clay wall", (x, 4, 2.1), (12, 0.3, 4.2), mats["walls"])
            for side in (-1, 1):
                box("Workshop timber frame", (x + side*4, 3.78, 2.1), (0.22, 0.20, 4.2), mats["wood"])
                box("Workshop long table", (x + side*3, 1.42, 0.45), (1.9, 0.72, 0.9), mats["wood"], 0.04)
        else:
            path_strip("Curved dirt walkway", x, mats["path"], 1.95, 0.85)
            for j in range(10):
                hill_y = rng.uniform(16, 21)
                hill_x = x + rng.uniform(-15, 15)
                pebble("Distant hills", (hill_x, hill_y, -1.8),
                       (rng.uniform(3.8, 7.5), rng.uniform(2.8, 4.8), rng.uniform(3.5, 6)),
                       mats["foliage"][j % len(mats["foliage"])], subdivisions=2)
            if location in ("park", "woodland", "trail"):
                fence(x-6.2, 4.3, 4, mats["wood"], "Park fence")
                fence(x+2.35, 4.3, 4, mats["wood"], "Park fence")
                for dx, y in [(-4.5, 2.5), (4.6, 2.9), (-2.6, 7.9), (3.4, 8.4), (0.1, 12.5)]:
                    make_tree(rng, "Park tree", x + dx, y, rng.uniform(3.7, 5.3),
                              mats["bark"], mats["foliage"], location != "park")
                box("Park bench seat", (x-2.9, 2.5, 0.40), (1.65,0.51,0.11), mats["wood"], .035)
                box("Park bench back", (x-2.9, 2.69, 0.66), (1.65,0.12,.34), mats["wood"], .028)
                for dx in (-3.51, -2.29):
                    box("Park bench leg", (x+dx, 2.5, 0.22), (0.14,0.42,0.44), mats["metal"], 0.014)
            elif location == "riverbank":
                build_river(x, rng, mats)
            elif location == "village":
                home(x-4.2, 5.6, 2.65, 2.4, 1.9, mats["walls"],mats["roof"],mats["wood"],mats["glass"])
                home(x+3.7, 5.2, 2.85, 2.25, 1.9,mats["teal"],mats["roof"],mats["wood"],mats["glass"])
                home(x+0.55, 8.6, 2.6, 2.55, 2.05,mats["walls"],mats["roof"],mats["wood"],mats["glass"])
                fence(x-7.25, 3.65, 4, mats["wood"], "Village fence")
                fence(x+3.4, 3.85, 4, mats["wood"], "Village fence")
            for j in range(10):
                dx = rng.choice((-1, 1)) * rng.uniform(3.6, 12.5)
                y = rng.uniform(6.5, 16.0)
                make_tree(rng, "Background grove", x+dx, y, rng.uniform(2.2, 5.1),
                          mats["bark"], mats["foliage"], j%3 == 0)
            for j in range(25):
                dx = rng.choice((-1, 1)) * rng.uniform(2.05, 5.7)
                y = rng.uniform(-1.7, 4.15)
                pebble("Path verge", (x+dx,y,0.035),
                       (rng.uniform(.12,.33),rng.uniform(.11,.22),rng.uniform(.06,.16)),
                       mats["foliage"][j % 4] if j % 4 else mats["petals"], subdivisions=1)
        objects = set(scene.objects) - existing
        for obj in objects:
            collection.objects.link(obj)
            for old in list(obj.users_collection):
                if old != collection:
                    old.objects.unlink(obj)
    return mats


def build_river(x, rng, mats):
    # The far bank, water and the walkable near bank share one world coordinate system.
    for i in range(20):
        xx = x - 14 + i * 1.4
        shore = 2.1 + 0.42 * math.sin(i * 0.45)
        box("Sand bank", (xx, shore - 0.25, -0.065), (1.48,1.05,0.12), mats["sand"], .03)
        box("River running water", (xx, shore + 2.05, -0.022), (1.48,4.1,0.032), mats["water"])
        if i%2:
            pebble("Riverbank boulders", (xx,shore-0.35,0.08),
                   (.25,.25,.15),mats["rock"],angle=rng.uniform(0,6.28))
        for _ in range(3):
            y = shore + rng.uniform(0.3,3.7)
            box("River reflective streak", (xx + rng.uniform(-0.5,0.5), y, 0.002),
                (rng.uniform(0.1,0.55),0.023,0.005), mats["foam"])
        if i%3 == 0:
            for j in range(4):
                dx=(j-1.5)*.08
                a=(xx+dx,shore-0.19,0.0)
                b=(xx+dx+0.04,shore-0.13,rng.uniform(.15,.46))
                beam("Shore reeds", a, b, .018, mats["fern"], top=.002, vertices=5)
    for i in range(13):
        y = 3.47 + i * 0.22
        box("Footbridge plank", (x-3.9,y,0.20), (1.36,0.20,0.09), mats["wood"],0.018)
    for dx in (-4.52,-3.28):
        for y in (3.58,4.95,6.09):
            box("Footbridge post", (x+dx,y,0.47),(.12,.12,0.8),mats["wood"],0.018)
        box("Footbridge rail", (x+dx,4.85,0.80),(.11,2.76,.11),mats["wood"],0.018)

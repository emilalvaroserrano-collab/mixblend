"""Environment Intelligence Agent — procedural background generation.

Provides deterministic background generation without requiring API credentials.
When image-generation credentials are available, adapters can be swapped in;
otherwise, procedural alternatives are used.

Supported background types:
- plain_white: Solid white tint
- plain_black: Solid black tint
- gradient: Linear gradient from top/left color to bottom/right
- spotlight: Key-light-focused dark falloff with highlight
- abstract_illustration: Geometric shapes + limited palette
- procedural_3d: Simple 3D scene (plane + cubes + lighting)
- minimalist: Single gradient plane (default fallback)
"""
import json
import os
import math

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ── Background type definitions ─────────────────────────────────────────────

# Each background type maps to a Blender scene configuration that can be
# applied via the build_scene.py pipeline or directly via scripting.

BACKGROUND_TYPES = {
    "plain_white": {
        "description": "Solid white tint; minimal, works with any character",
        "setup_func": "setup_plain_white",
        "params": [],
    },
    "plain_black": {
        "description": "Solid black/tint; dramatic, focuses attention",
        "setup_func": "setup_plain_black",
        "params": [],
    },
    "gradient": {
        "description": "Linear gradient from top-left to bottom-right",
        "setup_func": "setup_gradient",
        "params": ["start_color", "end_color", "direction"],
    },
    "spotlight": {
        "description": "Key-light-focused with dark falloff",
        "setup_func": "setup_spotlight",
        "params": ["key_energy", "fill_energy", "rim_energy"],
    },
    "abstract_illustration": {
        "description": "Geometric shapes, limited palette, modern aesthetic",
        "setup_func": "setup_abstract_illustration",
        "params": ["palette", "shape_count"],
    },
    "procedural_3d": {
        "description": "Simple 3D environment (planes, cubes, lighting)",
        "setup_func": "setup_procedural_3d",
        "params": ["complexity", "ground_plane"],
    },
    "minimalist": {
        "description": "Single gradient plane; default fallback",
        "setup_func": "setup_minimalist",
        "params": [],
    },
}


# Blender is optional for the planning process.
try:
    import bpy
    import sys

    sys.path.insert(0, os.path.join(ROOT, "engine"))
    from blender_common import make_material
except ModuleNotFoundError as exc:
    if exc.name != "bpy":
        raise


# ── Background setup functions ─────────────────────────────────────────────

def setup_plain_white(scene, ground_z):
    """Solid white background."""
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
        bg.inputs["Strength"].default_value = 1.0
    return world


def setup_plain_black(scene, ground_z):
    """Solid black background."""
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
        bg.inputs["Strength"].default_value = 1.0
    return world


def setup_gradient(scene, start_color=None, end_color=None, direction=None, ground_z=0.13):
    """Linear gradient background."""
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True

    # Default colors: dark top/left → lighter bottom/right
    if start_color is None:
        start_color = (0.055, 0.065, 0.09, 1.0)  # dark bluish-gray
    if end_color is None:
        end_color = (0.15, 0.18, 0.25, 1.0)  # lighter gray

    bg = world.node_tree.nodes.get("Background")
    if bg:
        # Use a mix node for gradient; simpler: just set two-color ramp
        bg.inputs["Color"].default_value = (*start_color[:3], 1.0)
        bg.inputs["Strength"].default_value = 0.6

    # Also add a gradient plane as visual supplement
    bpy.ops.mesh.primitive_plane_add(size=30, location=(0, 0, ground_z + 0.01))
    plane = bpy.context.object
    plane.name = "Gradient_Plane"
    mat = make_material("GradMat", tuple((a + b) / 2 for a, b in zip(start_color[:3], end_color[:3])))
    plane.data.materials.append(mat)

    return world


def setup_spotlight(scene, key_energy=900, fill_energy=350, rim_energy=650, ground_z=0.13):
    """Spotlight stage background — emphasizes character with dramatic lighting."""
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True

    # Dark background with key light dominance
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.02, 0.02, 0.03, 1.0)
        bg.inputs["Strength"].default_value = 0.4

    # Add a strong key light to simulate spotlight effect
    bpy.ops.object.select_all(action='DESELECT')
    key_loc = (3.0, -3.5, 5.0)
    bpy.ops.object.light_add(type="AREA", location=key_loc)
    key_light = bpy.context.object
    key_light.data.energy = key_energy
    key_light.data.shape = "DISK"
    key_light.data.size = 5.0
    key_light.data.color = (1.0, 0.95, 0.88)

    # Follow-up: rim and fill
    bpy.ops.object.light_add(type="AREA", location=(-4.0, 0.5, 3.0))
    fill_light = bpy.context.object
    fill_light.data.energy = fill_energy
    fill_light.data.shape = "DISK"
    fill_light.data.size = 4.0
    fill_light.data.color = (0.72, 0.82, 1.0)

    bpy.ops.object.light_add(type="AREA", location=(1.0, 4.0, 3.5))
    rim_light = bpy.context.object
    rim_light.data.energy = rim_energy
    rim_light.data.shape = "DISK"
    rim_light.data.size = 3.0
    rim_light.data.color = (0.85, 0.92, 1.0)

    # Name the lights
    key_light.name = "Key_Light_Spot"
    fill_light.name = "Fill_Light_Spot"
    rim_light.name = "Rim_Light_Spot"

    # Also add a ground plane
    bpy.ops.mesh.primitive_plane_add(size=30, location=(0, 0, ground_z))
    ground = bpy.context.object
    ground.name = "Stage_Ground"
    ground.data.materials.append(make_material("StageMat", (0.15, 0.18, 0.25)))

    return world


def setup_abstract_illustration(scene, palette=None, shape_count=None, ground_z=0.13):
    """Abstract illustration background — geometric shapes, limited palette."""
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True

    # Set a limited palette background
    if palette is None:
        palette = [(0.15, 0.25, 0.40, 1.0), (0.40, 0.55, 0.70, 1.0)]  # two-color scheme

    bg = world.node_tree.nodes.get("Background")
    if bg:
        # Use first palette color as dominant, second as accent
        bg.inputs["Color"].default_value = (*palette[0][:3], 1.0)
        bg.inputs["Strength"].default_value = 0.5

    # Add geometric shape planes as visual interest
    for i in range(min(shape_count or 4, 6)):
        angle = (i / max(shape_count or 4, 1)) * 2 * math.pi
        radius = 3.0 + (i * 0.5)
        x = radius * math.cos(angle)
        y = radius * math.sin(angle)
        bpy.ops.mesh.primitive_plane_add(size=2, location=(x, y, ground_z + 0.5))
        plane = bpy.context.object
        plane.name = "Abstract_Shape_%02d" % i
        # Color by palette
        color_idx = i % len(palette)
        mat_name = "AbsMat_%02d" % i
        plane.data.materials.append(make_material(mat_name, palette[color_idx][:3]))

    return world


def setup_procedural_3d(scene, complexity="medium", ground_plane=True, ground_z=0.13):
    """Simple 3D environment — planes, optional cubes, lighting."""
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True

    # Medium complexity: ground plane + 2 small orbiting cubes
    if complexity in ("low", "medium"):
        # Ground plane
        if ground_plane:
            bpy.ops.mesh.primitive_plane_add(size=40, location=(0, 0, ground_z))
            ground = bpy.context.object
            ground.name = "Ground_3D"
            ground.data.materials.append(make_material("Ground3DMat", (0.25, 0.30, 0.38)))

        # Two small cubes in orbit
        for i, (ex, ey, ez) in enumerate([(8, 0, 6), (-8, 0, -6)]):
            bpy.ops.mesh.primitive_cube_add(size=2, location=(ex, ey, ez + 2))
            cube = bpy.context.object
            cube.name = "Orbit_Cube_%d" % i
            cube.data.materials.append(make_material("CubeMat_%d" % i, (0.8, 0.3, 0.3)))

    if complexity in ("medium", "high"):
        # Additional: a larger table or platform
        bpy.ops.mesh.primitive_plane_add(size=10, location=(0, 6, ground_z + 3))
        table = bpy.context.object
        table.name = "Platform"
        table.data.materials.append(make_material("TableMat", (0.4, 0.35, 0.3)))

    # Default lighting (reuse the standard 3-point from build_scene)
    # Key light
    bpy.ops.object.light_add(type="AREA", location=(3.0, -3.5, 5.0))
    key = bpy.context.object
    key.data.energy = 900
    key.data.shape = "DISK"
    key.data.size = 5.0
    key.data.color = (1.0, 0.95, 0.88)

    # Fill light
    bpy.ops.object.light_add(type="AREA", location=(-4.0, 0.5, 3.0))
    fill = bpy.context.object
    fill.data.energy = 350
    fill.data.shape = "DISK"
    fill.data.size = 4.0
    fill.data.color = (0.72, 0.82, 1.0)

    # Rim light
    bpy.ops.object.light_add(type="AREA", location=(1.0, 4.0, 3.5))
    rim = bpy.context.object
    rim.data.energy = 650
    rim.data.shape = "DISK"
    rim.data.size = 3.0
    rim.data.color = (0.85, 0.92, 1.0)

    return world


def setup_minimalist(scene, ground_z=0.13):
    """Minimalist fallback — single gradient plane, no world complexity."""
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True

    # Simple dark gradient background
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.05, 0.05, 0.08, 1.0)
        bg.inputs["Strength"].default_value = 0.3

    # Single center-gradient plane
    bpy.ops.mesh.primitive_plane_add(size=20, location=(0, 0, ground_z + 0.02))
    plane = bpy.context.object
    plane.name = "Minimalist_Plane"
    plane.data.materials.append(make_material("MinMat", (0.1, 0.1, 0.15)))

    return world


# ── Environment selection ───────────────────────────────────────────────────

def select_environment(background_type="minimalist", **kwargs):
    """Return a setup function for the given background type.

    Args:
        background_type: One of BACKGROUND_TYPES keys
        **kwargs: Parameters passed to the setup function

    Returns:
        A function(scene, ground_z) that configures the background.
    """
    setup_func_name = BACKGROUND_TYPES.get(background_type, {}).get("setup_func")
    if not setup_func_name:
        setup_func_name = "setup_minimalist"  # fallback

    # Import the setup function dynamically
    setup_func = globals().get(setup_func_name)
    if not setup_func:
        setup_func = setup_minimalist  # ultimate fallback

    return setup_func


# ── Story-driven environment selection ──────────────────────────────────────

# Map narrative meaning to background type. This is deterministic and
# data-driven: given the same narrative beat, it always selects the same
# background type.

# Narrative-to-background mapping:
# - "careful walking forward" → minimalist/gradient (subtle, doesn't distract)
# - "sudden awareness" → spotlight (dramatic shift, draws attention)
# - "look around, crouch" → abstract_illustration (thoughtful, contemplative)
# - "sneak away" → procedural_3d (space, depth, concealment feel)
# - (concluding) → minimalist (resolve, calm)

BEAT_BACKGROUND_MAP = {
    1: "minimalist",       # careful walk → subtle, forward-focused
    2: "spotlight",        # sudden awareness → dramatic shift
    3: "abstract_illustration",  # look around → contemplative
    4: "procedural_3d",    # sneak away → space/depth for concealment
    5: "minimalist",       # conclusion → calm resolution
}


def environment_for_beat(beat_index, extra_params=None):
    """Get the background type and parameters for a given beat index.

    Args:
        beat_index: 1-5 corresponding to the narrative beats
        extra_params: Optional dict of parameters to override defaults

    Returns:
        (background_type, params_dict) tuple
    """
    btype = BEAT_BACKGROUND_MAP.get(beat_index, "minimalist")
    params = dict(extra_params or {})

    # Add default params based on background type
    if btype == "gradient":
        params.setdefault("start_color", (0.055, 0.065, 0.09, 1.0))
        params.setdefault("end_color", (0.15, 0.18, 0.25, 1.0))
        params.setdefault("direction", "top-left to bottom-right")
    elif btype == "spotlight":
        params.setdefault("key_energy", 900)
        params.setdefault("fill_energy", 350)
        params.setdefault("rim_energy", 650)
    elif btype == "abstract_illustration":
        params.setdefault("palette", [(0.15, 0.25, 0.40, 1.0), (0.40, 0.55, 0.70, 1.0)])
        params.setdefault("shape_count", 4)
    elif btype == "procedural_3d":
        params.setdefault("complexity", "medium")
        params.setdefault("ground_plane", True)

    return btype, params


# ── CLI entry point ──────────────────────────────────────────────────────────

def main():
    """CLI for environment intelligence setup."""
    import argparse
    ap = argparse.ArgumentParser(description="Environment Intelligence Agent")
    ap.add_argument("--beat", type=int, default=1,
                    help="Narrative beat index (1-5)")
    ap.add_argument("--background", choices=BACKGROUND_TYPES.keys(),
                    default=None, help="Background type override")
    ap.add_argument("--params", type=str, default=None,
                    help="JSON string of extra parameters")
    ap.add_argument("--list-types", action="store_true",
                    help="List available background types")
    args = ap.parse_args()

    if args.list_types:
        print("Available background types:")
        for btype, info in BACKGROUND_TYPES.items():
            print("  %s: %s" % (btype, info["description"]))
        return

    # Determine background type
    btype = args.background or BEAT_BACKGROUND_MAP.get(args.beat, "minimalist")
    if btype not in BACKGROUND_TYPES:
        btype = "minimalist"

    # Parse extra params if given
    extra = {}
    if args.params:
        try:
            extra = json.loads(args.params)
        except json.JSONDecodeError:
            print("Warning: --params JSON parse error, using defaults")

    setup_func_name = BACKGROUND_TYPES[btype]["setup_func"]
    setup_func = globals().get(setup_func_name, setup_minimalist)

    print("Environment type: %s" % btype)
    print("Setup function: %s" % setup_func_name)
    print("Parameters: %s" % json.dumps(extra or BACKGROUND_TYPES[btype].get("params", []), indent=2))

    # Demonstrate: show what the setup would configure
    print()
    print("This setup function would configure a Blender world with:")
    print("  - Background node color/strength adjustment")
    print("  - Appropriate lighting rig")
    print("  - Optional geometry (planes, shapes, 3D objects)")
    print("  - All choices grounded in narrative beat meaning")


if __name__ == "__main__":
    main()

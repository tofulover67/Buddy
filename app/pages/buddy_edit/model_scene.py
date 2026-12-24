"""Build a bounded USD scene from reviewed catalog IDs and numeric placements."""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import math
import random
import tempfile
import os

from . import model_assets as assets


@dataclass(frozen=True)
class Scene:
    bundles: tuple
    layout: str
    placements: tuple
    seed: int
    start: int
    frames: int
    fps: float
    previews: tuple

    @property
    def sources(self):
        keys = [b.key for b in self.bundles]
        if self.layout in ("forest", "winter"):
            keys.append("#terrain")
        if self.layout == "winter":
            keys.append("#snow")
        return keys

    @property
    def size(self):
        return sum(b.size for b in self.bundles)

    def describe(self):
        return [f"Poly Haven · CC0 · {self.layout} · {len(self.placements)} model placements",
                *(f"{b.label} · {b.quality.upper()} · {len(b.files)-1} textures · "
                  f"{b.size / 1e6:.1f} MB · {b.polygons:,} polygons" for b in self.bundles),
                f"Download or verify {self.size / 1e6:.1f} MB. Keep the local model files for linked Fusion loaders."]

    def cards(self):
        return [dict(title=b.label, preview=pic, info=f"{b.quality.upper()} · {b.size / 1e6:.1f} MB · CC0")
                for b, pic in zip(self.bundles, self.previews)]


def _number(x, lo, hi):
    return type(x) in (float, int) and lo <= x <= hi


def _positions(params, keys, layout, seed):
    if layout == "custom":
        places = params.get("placements")
        if not isinstance(places, list) or not 1 <= len(places) <= 32:
            raise ValueError("Use 1 to 32 placements.")
        for entry in places:
            if (not isinstance(entry, list) or len(entry) != 6 or entry[0] not in keys
                    or not all(_number(n, -20, 20) for n in entry[1:4])
                    or not _number(entry[4], -360, 360) or not _number(entry[5], .02, 10)):
                raise ValueError("Each placement is [asset ID, x, y, z, yaw, scale].")
        if set(keys) != {p[0] for p in places}:
            raise ValueError("Place each listed asset at least once.")
        return tuple(map(tuple, places))
    if "placements" in params:
        raise ValueError("Use placements only for the custom layout.")
    if layout in ("studio", "import"):
        return tuple((k, (i-(len(keys)-1)/2)*1.25, 0, 0, 0, 1) for i, k in enumerate(keys))
    rng = random.Random(seed)
    places = []
    for i in range(params.get("count", 14)):
        row, side = divmod(i, 2)
        # Leave an opening in the foreground. Spread the back rows across the horizon.
        x = (1 if side else -1) * (1.45 + rng.uniform(-.22, .24) + (row % 3)*.63)
        if row > 3 and row % 3 == 1:
            x *= .36
        z = .3 - .68*row + rng.uniform(-.22, .22)
        angle = rng.uniform(-42, 42)
        if row == 0:
            x, z, angle = (-1.57, .34, -12) if not side else (1.53, .07, 22)
        if row >= 4:
            x = (1 if side else -1)*rng.uniform(.25, 2.65)
        places.append((keys[i % len(keys)], x, -.095, z, angle, rng.uniform(1.3, 2.12)))
    return tuple(places)


def plan(params, offered, graph):
    if not isinstance(params, dict) or set(params) - {
            "assets", "layout", "target", "quality", "seed", "count", "placements", "camera"}:
        raise ValueError("Check the models guide. Use catalog IDs only.")
    keys = params.get("assets")
    layout = params.get("layout", "studio")
    target = params.get("target", "empty")
    quality = params.get("quality", "1k")
    seed = params.get("seed", 17)
    count = params.get("count", 14)
    if (not isinstance(keys, list) or not 1 <= len(keys) <= 4
            or any(not isinstance(k, str) or k not in offered for k in keys)
            or len(set(keys)) != len(keys)):
        raise ValueError("Use 1 to 4 distinct IDs returned by search_models this turn.")
    if (layout not in ("studio", "import", "forest", "winter", "custom")
            or target not in ("branch", "empty", "overlay") or quality not in assets.SIZES
            or type(seed) is not int or not 0 <= seed <= 99999
            or type(count) is not int or not len(keys) <= count <= 32
            or ("count" in params and layout not in ("winter", "forest"))
            or (layout == "import" and (target != "branch" or "camera" in params))):
        raise ValueError("Check the layout, target, texture size and placement count in the models guide.")
    places = _positions(params, keys, layout, seed)
    forest = layout in ("winter", "forest")
    camera = params.get("camera", [0, .43 if forest else .5, 2.35 if forest else max(2.4, 1.55*len(keys)), 23])
    if (not isinstance(camera, list) or len(camera) != 4 or not _number(camera[0], -2, 2)
            or not _number(camera[1], -2, 2) or not _number(camera[2], .1, 10)
            or not _number(camera[3], 10, 85)):
        raise ValueError("Camera is [x, y, z, focal length]. Check the models guide for limits.")
    bundles = tuple(assets.manifest(key, quality) for key in keys)
    if sum(b.size for b in bundles) > assets.MAX_BYTES:
        raise ValueError("Keep the combined download under 2 GiB. Choose smaller models or textures.")
    if sum(b.polygons * sum(p[0] == b.key for p in places) for b in bundles) > 24000000:
        raise ValueError("This scene exceeds 24 million placed polygons. Choose lighter models or fewer copies.")
    scene = Scene(bundles, layout, places, seed, graph.start, graph.last, graph.fps,
                  tuple(assets.preview(k) for k in keys))
    steps = []

    def add(kind, **fields):
        steps.append(dict(type=kind, **fields))
        return len(steps)-1

    inputs = []
    for key in scene.sources:
        source = add("uLoader", asset=key)
        inputs.append(add("uTransform", inputs=[source]))
    if layout != "import":
        x, y, z, focal = camera
        inputs.append(add("uCamera", values={"USDXf.Translate.X": x, "USDXf.Translate.Y": y,
                                            "USDXf.Translate.Z": z, "FocalLength": focal}))
        inputs.append(add("uDomeLight", values={"Intensity": .85, "Exposure": 1.1,
                                               "Color.R": .78, "Color.G": .89, "Color.B": 1}))
        inputs.append(add("uDistantLight", values={"USDXf.Rotate.X": -38, "USDXf.Rotate.Y": -40,
                                                  "Exposure": 1.5, "Color.B": .86}))
    merge = add("uMerge", inputs=inputs) if len(inputs) > 1 else inputs[0]
    if layout != "import":
        render = add("uRenderer", inputs=[merge])
        if target == "empty":
            color = (.76, .84, .90) if layout == "winter" else (.51, .66, .79) if forest else (.095, .12, .155)
            sky = add("Background", values={"TopLeftRed": color[0], "TopLeftGreen": color[1],
                                            "TopLeftBlue": color[2], "TopLeftAlpha": 1})
            add("Merge", inputs=[sky, render])
    return dict(target=target, nodes=steps), scene


def _vec(values):
    return "(" + ", ".join(f"{x:.6g}" for x in values) + ")"


def _instances(scene, bundle, filename):
    # Catalog extents are millimetres. The USD exports are Z-up and use metres.
    width, depth, height = (d / 1000 for d in bundle.dimensions)
    unit = max(height, .001) if scene.layout in ("winter", "forest") else max(width, height, depth)
    result = []
    for i, (key, x, y, z, yaw, size) in enumerate(scene.placements):
        if key != bundle.key:
            continue
        scale = size / unit
        # The conifer packs start at the origin with variants spaced along X.
        center = -(width-depth)/2 if width > 2*depth and ("sapling" in key or key.startswith(("fir_tree", "pine_tree"))) else 0
        result.append(f"""
    def Xform "Model{i}" (
        prepend references = @./{filename}@
        instanceable = true
    ) {{
        double3 xformOp:translate:place = {_vec((x, y, z))}
        float xformOp:rotateY:heading = {yaw:.6g}
        float xformOp:rotateX:upright = -90
        float3 xformOp:scale:fit = {_vec([scale]*3)}
        double3 xformOp:translate:center = {_vec((center, 0, 0))}
        uniform token[] xformOpOrder = ["xformOp:translate:place", "xformOp:rotateY:heading",
            "xformOp:rotateX:upright", "xformOp:scale:fit", "xformOp:translate:center"]
    }}""")
    return "".join(result)


def _mesh(points, faces, color, motion="", glow=(0, 0, 0), root="BuddyTerrain", tints=None):
    emission = "color3f inputs:emissiveColor = " + _vec(glow)
    paint = "color3f[] primvars:displayColor = [" + _vec(color) + "]"
    reader = ""
    if tints:
        paint = ("color3f[] primvars:displayColor = [" + ", ".join(map(_vec, tints)) +
                 '] (interpolation = "vertex")')
        emission = f"color3f inputs:emissiveColor.connect = </{root}/Finish/Tint.outputs:result>"
        reader = """
        def Shader "Tint" {
            uniform token info:id = "UsdPrimvarReader_float3"
            string inputs:varname = "displayColor"
            float3 outputs:result
        }"""
    return f"""
    def Material "Finish" {{
        token outputs:surface.connect = </{root}/Finish/Shader.outputs:surface>
        def Shader "Shader" {{
            uniform token info:id = "UsdPreviewSurface"
            color3f inputs:diffuseColor = {_vec(color)}
            {emission}
            float inputs:roughness = 0.92
            token outputs:surface
        }}
        {reader}
    }}
    def Mesh "Surface" (
        prepend apiSchemas = ["MaterialBindingAPI"]
    ) {{
        rel material:binding = </{root}/Finish>
        int[] faceVertexCounts = {[len(f) for f in faces]}
        int[] faceVertexIndices = {[v for f in faces for v in f]}
        point3f[] points = [{', '.join(map(_vec, points))}]
        {paint}
        uniform token subdivisionScheme = "catmullClark"
        uniform bool doubleSided = true
        {motion}
    }}"""


def _ground(scene):
    winter = scene.layout == "winter"
    points, faces, tints = [], [], []
    # Soft contact shading under each stand. Keep the lane bright.
    shade = [(x, z, .8*size) for _, x, _, z, _, size in scene.placements]
    for j in range(91):
        z = 4-j*.2
        for i in range(101):
            x = (i-50)*.2
            y = .032*math.sin(2*x+z)*math.cos(1.7*z)+.012*math.sin(x*4-z*3)
            y += .055*math.sin(x*1.6 + z*.7) * min(1, abs(x)) + .018*math.cos(z*3+x*4)
            y += max(0, -z-4)*(.08+.038*math.cos(.7*x))
            points.append((x, y-.025, z))
            if winter:
                distance = min(((x-u)**2 + 1.7*(z-v)**2) / radius**2 for u, v, radius in shade)
                light = .98 - .65*math.exp(-distance) + .035*math.sin(4*x+2*z)
                tints.append((.48*light, .54*light, .51*light+.1))
            n = len(points)-1
            if i and j:
                faces.append((n-102, n-101, n, n-1))
    if winter:
        return _mesh(points, faces, (.96, .98, 1), tints=tints)
    return _mesh(points, faces, (.105, .13, .055))


def _snow(scene):
    rng = random.Random(scene.seed)
    points, faces = [], []
    # The flake volume moves in world space, independently of the camera.
    for _ in range(4200):
        x, y, z = rng.uniform(-4, 4), rng.uniform(-.2, 4.5), rng.uniform(-5, 2.18)
        r = min(rng.uniform(.0011, .0052), (2.35-z)*.005)
        i = len(points)
        points.extend([(x-r, y, z), (x, y+r, z), (x+r, y, z), (x, y-r, z)])
        faces.append((i, i+1, i+2, i+3))
    period = max(1, round(9 * scene.fps))
    samples = []
    for start in range(scene.start, scene.start+min(scene.frames, 100000)+1, period):
        samples.extend([f"{start}: (0, 0, 0)", f"{start+period-1}: (0.5, -2, 0)"])
        if len(samples) >= 2000:
            break
    motion = ('double3 xformOp:translate.timeSamples = {' + ', '.join(samples) +
              '}\n        uniform token[] xformOpOrder = ["xformOp:translate"]')
    return _mesh(points, faces, (1, 1, 1), motion, (1, 1, 1), "BuddyFlakes")


def _write(folder, key, scene, body):
    text = f"""#usda 1.0
(
    defaultPrim = "{key}"
    metersPerUnit = 1
    upAxis = "Y"
    timeCodesPerSecond = {scene.fps:.9g}
    startTimeCode = {scene.start}
    endTimeCode = {scene.start + scene.frames}
)
def Xform "{key}" {{{body}
}}
"""
    data = text.encode("ascii")
    dest = folder / ("scene-" + hashlib.sha256(data).hexdigest()[:24] + ".usda")
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
        tmp = Path(f.name)
        f.write(data)
    try:
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dest


def prepare(scene, progress, cancelled):
    paths = {}
    done = 0
    for bundle in scene.bundles:
        source = assets.fetch(bundle, lambda n: progress(done+n), cancelled)
        body = _instances(scene, bundle, source.name)
        paths[bundle.key] = _write(source.parent, "Buddy_" + bundle.key.replace("-", "_"), scene, body)
        done += bundle.size
    if "#terrain" in scene.sources:
        paths["#terrain"] = _write(assets.library(), "BuddyTerrain", scene, _ground(scene))
    if "#snow" in scene.sources:
        paths["#snow"] = _write(assets.library(), "BuddyFlakes", scene, _snow(scene))
    if cancelled():
        raise InterruptedError("Model download cancelled.")
    return paths

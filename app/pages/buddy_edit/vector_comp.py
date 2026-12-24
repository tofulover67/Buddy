"""Compile validated layer trees into native Fusion masks, fills, merges and curves."""
import math
import re
import tempfile
from pathlib import Path

from core import fusion_comp as fc
from pages.svg_importer.engine import make_converter, parse_path_d, subpath_to_polyline_lua
from . import vector_flow, vectors
from .macro import AnimationMacro


def _geometry(layer):
    if "path" in layer:
        return layer["path"]
    x, y, w, h = layer.get("rect", layer.get("ellipse"))
    cols, rows, dx, dy = layer.get("repeat", (1, 1, 0, 0))

    def outline(cx, cy):
        if "rect" in layer:
            return f"M{cx} {cy} h{w} v{h} h{-w} Z"
        return f"M{cx-w} {cy} a{w} {h} 0 1 0 {2*w} 0 a{w} {h} 0 1 0 {-2*w} 0Z"

    return " ".join(outline(x+c*dx, y+r*dy) for r in range(rows) for c in range(cols))


def _spline(name, points, linear):
    if linear:
        return fc.spline(name, points)
    rows = []
    for i, (frame, value) in enumerate(points):
        params = [f"{value:.9g}"]
        for side, j in (("LH", i-1), ("RH", i+1)):
            if 0 <= j < len(points):
                handle = frame+(points[j][0]-frame)/3
                params.append(f"{side} = {{ {handle:.8f}, {value:.9g} }}")
        rows.append(f"[{frame}] = {{ " + ", ".join(params) + " },")
    return f"{name} = BezierSpline {{ NameSet = true, KeyFrames = {{ " + " ".join(rows) + " } },"


def _pose(key, pivot, frame, factor):
    """Map clockwise, y-down canvas poses to a Merge rotating around frame centre."""
    _, dx, dy, degrees, size, opacity = key
    px, py = pivot[0]-960, pivot[1]-540
    angle = math.radians(degrees)
    x = dx + px - size*(math.cos(angle)*px - math.sin(angle)*py)
    y = dy + py - size*(math.sin(angle)*px + math.cos(angle)*py)
    return .5+x*factor/frame[0], .5-y*factor/frame[1], -degrees, size, opacity


def _centers(keys, pivot, frame, factor, linear):
    """Interpolate the design first, then rotate about its pivot.

    A Merge rotates about the image centre. For an off-centre pivot the
    compensating XY path follows an arc even when both endpoint centres
    coincide. A chord between the two poses lets the pivot drift.
    """
    yield keys[0][0], _pose(keys[0], pivot, frame, factor)[:2]
    for start, end in zip(keys, keys[1:]):
        for tick in range(start[0] + 1, end[0]):
            t = (tick - start[0]) / (end[0] - start[0])
            if not linear:
                t = t*t*(3 - 2*t)
            key = [a + (b-a)*t for a, b in zip(start, end)]
            yield tick, _pose(key, pivot, frame, factor)[:2]
        yield end[0], _pose(end, pivot, frame, factor)[:2]


def _translate_masks(layer):
    """Move outlines before the frame-sized Background clips their fill.

    A group of static shapes can share a translation. Keep independently
    animated children in their own coordinate systems.
    """
    keys = layer.get("keys")
    if not keys or any(k[3] != 0 or k[4] != 1 for k in keys):
        return False
    return "layers" not in layer or all("keys" not in child for child in vectors.flatten(layer["layers"]))


def _graph(scene, frame, length, macro, prefix="", flow=None, live_names=False):
    step = vectors.step_for(scene)
    if step["end"] >= length:
        raise ValueError("The last key is outside this clip.")
    factor = min(frame[0]/1920, frame[1]/1080)
    point, vector = make_converter(0, 0, 1920, 1080, *frame, factor)
    flow = flow or vector_flow.Flow()
    artboard = prefix+"Artboard"
    tools = [fc.solid(artboard, scene["background"], frame, length, flow.at(artboard, 0))]
    serial = 0

    def draw(layers, base, x, inherited_motion=None):
        nonlocal serial
        left = x
        for index, layer in enumerate(layers):
            serial += 1
            tag = prefix + f"V{serial:02d}"
            label = vector_flow.title(layer["name"])
            name = label + "_" + tag if live_names else tag + re.sub("[^A-Za-z0-9]", "", layer["name"])[:30]
            root = x == 0 and not macro
            if root:
                all_layers = flow.layers or layers
                i = flow.index + index
                subject, start, last = vector_flow.bounds(all_layers, i)
            flow.row += 5 if root and start == i else 2
            first = flow.row

            def part(role):
                return f"{label}_{role}_{tag}" if live_names else name+role

            path = name+"Motion"
            mask_motion = path if _translate_masks(layer) else inherited_motion
            if "layers" in layer:
                clear = part("Canvas")
                tools.append(fc.clear(clear, frame, length, flow.at(clear, x-2)))
                paint, branch = draw(layer["layers"], clear, x-2, mask_motion)
                left = min(left, branch)
            else:
                mask = None
                paths = parse_path_d(_geometry(layer))
                if not paths or any(len(sp.anchors) < 2 for sp in paths):
                    raise ValueError(f"Cannot draw {name}.")
                branch = x - 2*(len(paths)+1)
                left = min(left, branch)
                for contour, sp in enumerate(paths):
                    poly = subpath_to_polyline_lua(sp, point, vector, force_closed=True)
                    attrs = [fc.input_("Polyline", fc.Lua(poly))]
                    if mask_motion:
                        attrs.append(fc.wired("Center", mask_motion))
                    if mask:
                        attrs.append(fc.mask(mask))
                    mask = part(f"Mask{contour+1}")
                    # Each new mask receives the preceding one on its left.
                    column = branch + 2*contour
                    tools.append(fc.block(mask, "PolylineMask", attrs, flow.at(mask, column)))
                paint = part("Paint")
                tools.append(fc.solid(paint, layer["fill"], frame, length, flow.at(paint, x-2), [fc.mask(mask)]))

            attrs = []
            if "keys" in layer:
                flow.controls.append(name)
                keys = layer["keys"]
                poses = [_pose(k, layer["pivot"], frame, factor) for k in keys]
                linear = layer.get("ease") == "linear"
                centers = None
                if layer["pivot"] != [960, 540] and any(k[3] != keys[0][3] for k in keys):
                    centers = list(_centers(keys, layer["pivot"], frame, factor, linear))
                if macro:
                    drive = macro.track(layer["name"])

                def channel(field, index):
                    sampled = centers is not None and index < 2
                    if sampled:
                        points = [(tick, xy[index]) for tick, xy in centers]
                    else:
                        points = [(key[0], pose[index]) for key, pose in zip(keys, poses)]
                    initial = points[0][1]
                    if all(value == initial for _, value in points):
                        return fc.input_(field, initial)
                    tools.append(_spline(name+field, points, linear or sampled))
                    if macro:
                        return drive(field, name+field, initial)
                    return fc.wired(field, name+field)

                tools.append(fc.block(path, "XYPath", [channel("X", 0), channel("Y", 1)], flow.at(path, x, flow.row-1)))
                if not mask_motion:
                    attrs = [fc.wired("Center", path), channel("Angle", 2), channel("Size", 3)]
                attrs.append(channel("Blend", 4))
            tools.append(fc.merge(name, base, paint, flow.at(name, x), attrs))
            base = name
            if root and last:
                flow.section(all_layers, i, subject+"_Group_"+tag, start, first, branch)
                flow.row += 2
        return base, left

    output, _ = draw(scene["layers"], artboard, 0)
    # Keep the artboard first and the output Merge last for live appends.
    tools[1:1] = flow.labels
    return tools, output


def _macro(scene, frame, length):
    macro = AnimationMacro()
    return macro.wrap(*_graph(scene, frame, length, macro))


def setting(scene, frame, length):
    return "{ Tools = ordered() {\n" + _macro(scene, frame, length) + '\n}, ActiveTool = "BuddyAnimation", }\n'


def editable_setting(scene, frame, length):
    """Drag into an existing graph without bringing in a second MediaOut."""
    tools, output = _graph(scene, frame, length, None)
    return ('{ Tools = ordered() {\n' + '\n'.join(tools)
            + '\n}, ActiveTool = "' + output + '", }\n')


def composition(scene, frame, length, single_node=False):
    if single_node:
        # Resolve serializes macro links against the internal output operator.
        out = fc.media_out("BuddyPlacement", (190, 0))
        return fc.composition([_macro(scene, frame, length), out], length, {"BuddyVectors": "1"})
    flow = vector_flow.Flow()
    tools, output = _graph(scene, frame, length, None, flow=flow)
    tools.append(fc.media_out(output, flow.at("MediaOut1", 0, flow.row+2)))
    return fc.composition(tools, length, {"BuddyVectors": "1"})


def apply(controller, comp, step, single_node=False):
    timeline = controller.current_project().GetCurrentTimeline()
    item = timeline.GetCurrentVideoItem()
    if item is None or item.GetFusionCompCount() != 1:
        raise ValueError("Choose a clip with one blank Fusion composition.")
    attrs = comp.GetAttrs()
    target = item.GetFusionCompByIndex(1)
    for graph in (comp, target):
        nodes = list((graph.GetToolList(False) or {}).values()) if graph else []
        if len(nodes) != 1 or nodes[0].GetAttrs("TOOLS_RegID") != "MediaOut":
            raise ValueError("The vector designer needs a blank comp with only MediaOut.")
    if attrs["COMPN_RenderStart"] != 0:
        raise ValueError("Choose a composition starting at frame zero.")
    frame = tuple(int(comp.GetPrefs("Comp.FrameFormat."+k)) for k in ("Width", "Height"))
    text = composition(step["scene"], frame, int(attrs["COMPN_RenderEnd"])+1, single_node)
    with tempfile.TemporaryDirectory(prefix="buddy-vectors-") as folder:
        path = Path(folder)/"Vectors.comp"
        path.write_text(text, encoding="utf-8")
        if not item.ImportFusionComp(str(path)):
            raise RuntimeError("Resolve declined the vector composition.")
    names = item.GetFusionCompNameList() or []
    if len(names) > 1:
        item.LoadFusionCompByName(names[-1])
    loaded = item.GetFusionCompByIndex(len(names))
    out = loaded.FindTool("MediaOut1") if loaded else None
    root = "BuddyAnimation" if single_node else "Artboard"
    if not out or not out.Input.GetConnectedOutput() or not loaded.FindTool(root):
        raise RuntimeError("Check the imported composition. Resolve could not verify the output.")
    if single_node:
        placement = loaded.FindTool("BuddyPlacement")
        if placement.GetInput("Size", 0) == 0:
            loaded.FindTool(root).SetInput("Input2", 1.0)
        if placement.GetInput("Size", 0) != 1:
            raise RuntimeError("Check the BuddyAnimation Scale in the Inspector. It should be 1.")

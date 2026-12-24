"""Model-authored drawing and motion. No project data, scripts or template assets."""
import json
import re

from core.safe_http import request_stopped

# Budget the drawing inside one editable branch or macro. Each layer needs
# a Background and Merge. Animation adds an XYPath and up to five splines.
MAX_DRAW_NODES = 2048
TRACK_NODES = 6
MAX_SCENE_CHARS = 100_000  # Same as Ask Buddy's draft_edit envelope.

DEFAULT_TIMING = "Frames 0 through 149 at 30 fps unless user specifies another duration."

PROMPT = """You are the illustrator and animator. Invent an original vector scene from
a blank canvas for the user's request. You make every artistic decision. Produce
the actual geometry, stacking order, palette, group hierarchy, pivots, poses,
timing and easing. No assets are supplied. Return ONE JSON object only.
Canvas 1920 x 1080, origin top left, positive Y down. All geometry and pivots
are absolute canvas coordinates, even in nested groups. """ + DEFAULT_TIMING + """ Format:
{"background":"#RRGGBB","layers":[...]}
Each layer has a short descriptive "name" and is either:
- A shape: "fill":"#RRGGBB" or "#RRGGBBAA", and exactly one geometry:
  "path":"M x y C ... Z" (SVG filled, closed paths; use uppercase M L Q C Z
  and plain decimal numbers only, no strokes), "ellipse":[cx,cy,rx,ry],
  or "rect":[left,top,width,height].
  For a regular grid of identical, separate rects or ellipses with shared
  motion, add "repeat":[columns,rows,xStep,yStep]. Counts include the first
  shape. Steps in pixels leave gaps. Example: "rect":[40,60,8,12],
  "repeat":[20,8,15,22] draws 160 windows with one fill and one motion track.
- A group: "layers":[...] rendered together, children inherit parent motion.
""" + f"""Draw back to front, first layer behind the next. Budget {MAX_DRAW_NODES}
drawing nodes: 2 per layer (including groups), 1 per filled contour (each
closed subpath or repeated shape), plus {TRACK_NODES} per animated layer or group.
For dense scenes combine separate same-color details that move together
into one path with multiple closed subpaths or use repeat. Keep independent
motion and overlapping paint order intact. Animate a parent for shared motion.
Use at most 4096 characters per path and {MAX_SCENE_CHARS} for the whole scene.
Reserve space for every requested subject and action before adding decorative
details. Check that each requested moving part has its own motion or inherits
it from a group. Keep a rotating assembly together with its pivot at the axle
and no translation unless the axle moves. Use linear easing for steady rotation.
Organize the Fusion graph for the animator. Use short, searchable names,
subject first. Make each complete object or related set a top-level group
even if static. Nest moving assemblies together, with the common control on
their parent. Name moving assemblies for what an editor would search for.
Keep all parts of a repeated object together and distinguish copies by position.
Group background details by depth. Keep paint order
intact when objects overlap. Do not add empty or redundant wrapper groups.
Give every loose top-level shape a short "section" name. Use the same
section for adjacent parts edited together. Section labels only organize
the graph. Do not add them to groups or nested shapes.
Limit depth to 6. Use graceful curved silhouettes, deliberate
overlaps, expressive details and a legible composition. Check proportions,
alignment and visible framing at all poses before answering.
Any layer or group can have a "pivot":[x,y] and a "keys" array. Each key
is [frame,dx,dy,angle,scale,opacity] with integer frame, translation in
pixels relative to the drawn pose, degrees clockwise around pivot, uniform
scale multiplier (1 unchanged), opacity from 0 to 1. Include all six numbers
in each key. Use increasing frames, max 32 per track. Each animated layer
requires at least two keys and a pivot. Optional "ease":"smooth" or "linear"
per track. Values hold outside the keys. Keep static elements unkeyed.
Design convincing motion with independent articulated elements, timing,
anticipation and follow-through as appropriate. Do not just translate the
entire drawing. Supply a complete new scene even when revising a draft.
Do not use code, files, links, expressions, text labels or other fields."""


FIRST_PASS = """
Before finishing, check the actual layers against the request for missing
objects and animation. If additional foreground layers are needed that will
not fit in this response, close the layers array after a complete layer and
add "more":true at the end of the root object. You get one continuation.
"""


def ask(client, request, previous=None, feedback=""):
    message = request
    if previous:
        message = json.dumps(dict(request=request, previous=previous, feedback=feedback))
    return client.chat(PROMPT + FIRST_PASS, [{"role": "user", "content": message}]).content.strip()


def decode(raw):
    if len(raw) > MAX_SCENE_CHARS:
        raise ValueError(f"Keep the scene within {MAX_SCENE_CHARS} characters.")
    return json.loads(raw.removeprefix("```json").removeprefix("```").removesuffix("```"))


def _numbers(values, count, label):
    if not isinstance(values, list) or len(values) != count or not all(
            type(v) in (int, float) and -10000 <= v <= 10000 for v in values):
        raise ValueError(f"{label} needs {count} finite, bounded numbers.")


def _path(text):
    if not isinstance(text, str) or len(text) > 4096:
        raise ValueError("Limit each path to 4096 characters.")
    tokens = re.findall(r"[MLQCZ]|-?(?:\d+\.?\d*|\.\d+)|[^,\s]", text)
    if not tokens or tokens[0] != "M" or tokens[-1] != "Z":
        raise ValueError("Use a closed SVG path starting with M and ending with Z.")
    index = contours = segments = 0
    while index < len(tokens):
        command = tokens[index]
        index += 1
        if command == "M":
            if segments:
                raise ValueError("Close each contour with Z.")
            contours += 1
        elif command == "Z":
            if segments < 2:
                raise ValueError("Empty path contour.")
            segments = 0
            continue
        elif command not in ("L", "Q", "C") or not segments:
            raise ValueError("Only M, L, Q, C and Z are supported.")
        size = {"M": 2, "L": 2, "Q": 4, "C": 6}[command]
        while True:
            values = [float(v) for v in tokens[index:index+size]]
            _numbers(values, size, "Path coordinates")
            index += size
            segments += 1
            if index >= len(tokens) or tokens[index] in ("M", "L", "Q", "C", "Z"):
                break
    return contours


def flatten(layers, depth=1):
    if not isinstance(layers, list) or not layers or depth > 6:
        raise ValueError("Use non-empty layer arrays up to six levels deep.")
    for layer in layers:
        if not isinstance(layer, dict):
            raise ValueError("Each layer must be an object.")
        yield layer
        if "layers" in layer:
            yield from flatten(layer["layers"], depth+1)


def contour_count(layer):
    """Number of masks for a validated shape, including its first instance."""
    if "repeat" in layer:
        cols, rows, _, _ = layer["repeat"]
        return cols * rows
    return layer.get("path", "M").count("M")


def _check_repeat(layer, coords):
    _numbers(layer["repeat"], 4, "Repeat")
    cols, rows, dx, dy = layer["repeat"]
    if any(type(n) is not int or n < 1 for n in (cols, rows)):
        raise ValueError("Repeat needs positive integer column and row counts.")
    x, y, w, h = coords
    span = 2 if "ellipse" in layer else 1
    if (cols > 1 and dx < span*w) or (rows > 1 and dy < span*h):
        raise ValueError("Space repeated shapes at least their width and height apart.")
    _numbers([x+(cols-1)*dx, y+(rows-1)*dy], 2, "Last repeat position")


def validate(scene):
    _drawing_cost(scene)
    return scene


def _drawing_cost(scene):
    if not isinstance(scene, dict) or set(scene) != {"background", "layers"}:
        raise ValueError("Supply a background and layers.")
    if not isinstance(scene["background"], str) or not re.fullmatch(r"#?[0-9a-fA-F]{6}", scene["background"]):
        raise ValueError("Use a six-digit hex background.")
    cost = 0
    top = {id(layer) for layer in scene["layers"]} if isinstance(scene["layers"], list) else set()
    for layer in flatten(scene["layers"]):
        cost += 2
        name = layer.get("name")
        if not isinstance(name, str) or not 1 <= len(name) <= 64 or not name.isprintable():
            raise ValueError("Each layer needs a short printable name.")
        fields = set(layer) - {"name", "keys", "ease", "pivot"}
        if "section" in fields:
            label = layer["section"]
            if ("layers" in layer or id(layer) not in top
                    or not isinstance(label, str) or not label.strip() or len(label) > 48
                    or not label.isprintable()):
                raise ValueError("Use short section names on top-level shapes.")
            fields.remove("section")
        if fields != {"layers"}:
            fill = layer.get("fill")
            if not isinstance(fill, str) or not re.fullmatch(r"#?[a-fA-F0-9]{6}(?:[a-fA-F0-9]{2})?", fill):
                raise ValueError(f"Invalid fill on {name}.")
            if fields == {"path", "fill"}:
                cost += _path(layer["path"])
            elif fields - {"repeat"} in ({"rect", "fill"}, {"ellipse", "fill"}):
                coords = layer.get("rect", layer.get("ellipse"))
                _numbers(coords, 4, name)
                if min(coords[2:]) <= 0:
                    raise ValueError(f"Invalid size on {name}.")
                if "repeat" in layer:
                    _check_repeat(layer, coords)
                cost += contour_count(layer)
            else:
                raise ValueError(f"Use one geometry or one child array on {name}.")
        if "keys" in layer:
            cost += TRACK_NODES
        if cost > MAX_DRAW_NODES:
            raise ValueError(f"Drawing budget exceeded (at least {cost} nodes, limit {MAX_DRAW_NODES}). "
                             "Combine same-color details into one path, animate their group, "
                             "or reduce repeated contours.")
        if layer.get("ease", "smooth") not in ("linear", "smooth"):
            raise ValueError("Use linear or smooth easing.")
        if "pivot" in layer or "keys" in layer:
            _numbers(layer.get("pivot"), 2, "Pivot")
        if "keys" in layer:
            keys = layer["keys"]
            if not isinstance(keys, list) or not 2 <= len(keys) <= 32:
                raise ValueError(f"Use 2 to 32 keys on {name}.")
            last = -1
            for key in keys:
                _numbers(key, 6, name)
                t, _, _, angle, scale, opacity = key
                if not (type(t) is int and last < t <= 10000 and abs(angle) <= 720
                        and .01 <= scale <= 8 and 0 <= opacity <= 1):
                    raise ValueError(f"Invalid key or frame order on {name}.")
                last = t
    return cost


def step_for(scene):
    validate(scene)
    end = max((layer["keys"][-1][0] for layer in flatten(scene["layers"]) if "keys" in layer), default=0)
    return dict(kind="vectors", scene=scene, start=0, end=end)


def first_pass(raw):
    scene = decode(raw)
    more = scene.pop("more", False) if isinstance(scene, dict) else False
    if type(more) is not bool:
        raise ValueError("Invalid continuation flag.")
    return step_for(scene), more


def finish(client, request, scene, length=None):
    """Append one validated batch. Never replace already published layers."""
    if request_stopped():
        raise InterruptedError("Stopped.")
    remaining = MAX_DRAW_NODES - _drawing_cost(scene)
    if remaining < 3:
        raise ValueError("Drawing unfinished. Simplify the scene to leave room for more layers.")
    prompt = PROMPT + f"""
This is the final continuation. The existing scene is locked. Compare the
request to its actual layers and motion. Return ONLY the missing foreground
layers inside {{"layers":[...]}} without a background. Never repeat existing
layers. You have {remaining} drawing nodes left for missing subjects and motion.
All limits apply to the combined drawing."""
    if length is not None:
        prompt += f" Stay within frames 0 through {length-1}."
    message = json.dumps(dict(request=request, existing=scene), separators=(",", ":"))
    result = client.chat(prompt, [{"role": "user", "content": message}])
    extra = decode(result.content.strip())
    if (not isinstance(extra, dict) or set(extra) != {"layers"} or not isinstance(extra["layers"], list)
            or not extra["layers"] or any(layer in scene["layers"] for layer in extra["layers"])):
        raise ValueError("Drawing unfinished. The continuation must contain only new layers.")
    combined = dict(scene, layers=scene["layers"] + extra["layers"])
    if len(json.dumps(combined, separators=(",", ":"), ensure_ascii=False)) > MAX_SCENE_CHARS:
        raise ValueError(f"Keep the scene within {MAX_SCENE_CHARS} characters.")
    step = step_for(combined)
    if length is not None and step["end"] >= length:
        raise ValueError(f"Request keys through frame {length-1} or extend the clip.")
    return step


def plan(client, request, draft, clarification=""):
    previous = draft[0]["scene"] if draft and draft[0]["kind"] == "vectors" else None
    for attempt in range(2):
        raw = ask(client, request, previous, clarification)
        try:
            step, more = first_pass(raw)
        except (ValueError, RecursionError) as exc:
            if attempt or len(raw) > MAX_SCENE_CHARS:
                raise ValueError(f"Could not validate the vector drawing. {exc}") from exc
            previous, clarification = raw, f"Repair this format error and return the full drawing: {exc}"
        else:
            return [finish(client, request, step["scene"]) if more else step], ""


def describe(scene):
    layers = list(flatten(scene["layers"]))
    shapes = [layer for layer in layers if "fill" in layer]
    tracks = [layer for layer in layers if "keys" in layer]
    groups = len(layers) - len(shapes)
    masks = sum(contour_count(layer) for layer in shapes)
    return [f"Original vector artwork · Shape layers {len(shapes)} · Groups {groups} · Masks {masks}",
            *[f"{layer['name']} · {len(layer['keys'])} keys · Frames {layer['keys'][0][0]}–{layer['keys'][-1][0]}"
              for layer in tracks]]


def review(client, request, draft, clarification, image):
    """Only the generated drawing is pictured. Never capture a Resolve viewer."""
    previous = draft[0]["scene"]
    message = json.dumps(dict(request=request, previous=previous, clarification=clarification,
                              feedback="Compare these six previews with the request. Add missing subjects "
                                       "and missing motion. Correct visual mistakes, "
                                       "clipping, alignment and motion while keeping the design. "
                                       "Return the complete scene unchanged if it needs no corrections."))
    reply = client.chat(PROMPT, [{"role": "user", "content": message,
                                  "images": [{"mime": "image/png", "data": image}]}])
    return [step_for(decode(reply.content.strip()))], ""

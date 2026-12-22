"""The planner and the local validator share the same Fusion vocabulary."""
import json
import re
from . import vectors

# Numeric bounds also describe the units accepted by the graph builder.
FIELDS = {
    "portrait": {"first": "left or right", "turn": (.25, 1), "shirt": "#RRGGBB", "backdrop": "#RRGGBB"},
    "move": {"x_from": (-1, 2), "x_to": (-1, 2), "y_from": (-1, 2), "y_to": (-1, 2)},
    "transform": {"size_from": (.05, 5), "size_to": (.05, 5),
                  "angle_from": (-720, 720), "angle_to": (-720, 720)},
    "title": {"text": "plain text, 1–160 characters", "size": (.01, .4)},
    "panel": {"color": "#RRGGBB", "width": (.01, 1), "height": (.01, 1)},
}
for kind in ("title", "panel"):
    FIELDS[kind].update(x=(0, 1), y=(0, 1), opacity_from=(0, 1), opacity_to=(0, 1))

SKILL = """You are Buddy Edit, a Fusion compositor. Return only a JSON object
{"steps":[...]} with 1–8 steps, or {"question":"..."} for clarification or an
unsupported request. Never claim execution. Revise the entire draft when supplied.
Each step requires "kind", "start" and "end" (integer frame offsets 0–100000
from the comp render start, end > start), plus ALL fields for its kind below.
Pairs give inclusive numeric bounds. No other keys, code or expressions.
Work in order from the existing image feeding MediaOut, or transparency.
For an original illustration, vector drawing, character or animated artwork
respond only with {"design":true} to use the vector designer.
transform animates the entire result so far, size multiplier 1 is unchanged,
angle in degrees, positive counterclockwise. Put it before overlays for a push-in
on footage only. move pans the whole result using Transform Center, neutral
(.5,.5). For a slide-in on just a title or panel, add BOTH optional fields
slide_x and slide_y to that layer, offsets between -1 and 1 from its final
position. For example slide_x=-.6, slide_y=0 enters from the left. The
layer settles at (x,y) at end. title adds a white Text+ with centered alignment. panel adds
a rectangular solid. Both merge over the previous result. Positions are centers
in normalized Fusion coordinates from bottom left, width and height fractions
of frame, text size typically .06. Animate opacity on the Merge. Use equal
endpoints for static values. Curves ease in and out and hold outside their range.
For a lower third, layer a wide shallow panel then a smaller title at the same
center near y=.18. Stagger fades by a few frames for a reveal. For example:
{"steps":[{"kind":"transform","start":0,"end":48,"size_from":1,"size_to":1.12,
"angle_from":0,"angle_to":0}]}
Do not invent clip facts, frame rates or capabilities. Ask for missing text or
timing if needed. Reply in the user's language when asking a question.
""" + json.dumps({k: v for k, v in FIELDS.items() if k != "portrait"})


def validate(steps):
    if not isinstance(steps, list) or not 1 <= len(steps) <= 8:
        raise ValueError("A plan needs one to eight steps.")
    if isinstance(steps[0], dict) and steps[0].get("kind") == "vectors":
        if len(steps) != 1 or steps[0] != vectors.step_for(steps[0].get("scene")):
            raise ValueError("Use a standalone vector scene with its own key range.")
        return steps
    for step in steps:
        kind = step.get("kind") if isinstance(step, dict) else None
        if not isinstance(kind, str) or kind not in FIELDS:
            raise ValueError("Unsupported Fusion step.")
        fields = FIELDS[kind]
        if kind in ("title", "panel") and ("slide_x" in step or "slide_y" in step):
            fields = dict(fields, slide_x=(-1, 1), slide_y=(-1, 1))
        if set(step) != {"kind", "start", "end", *fields}:
            raise ValueError(f"Incorrect fields for {kind}.")
        a, b = step["start"], step["end"]
        if type(a) is not int or type(b) is not int or not 0 <= a < b <= 100000:
            raise ValueError("Use increasing whole frame offsets.")
        if kind == "portrait" and (len(steps) != 1 or b - a < 48):
            raise ValueError("Use a single portrait step spanning at least 48 frames.")
        for name, bounds in fields.items():
            v = step[name]
            if name == "text":
                valid = isinstance(v, str) and 1 <= len(v) <= 160 and v.strip() and v.isprintable()
            elif name == "first":
                valid = v in ("left", "right")
            elif name in ("color", "shirt", "backdrop"):
                valid = isinstance(v, str) and re.fullmatch("#[0-9a-fA-F]{6}", v)
            else:
                valid = type(v) in (float, int) and bounds[0] <= v <= bounds[1]
            if not valid:
                raise ValueError(f"Invalid {kind} value for {name}.")
    return steps


def plan(client, request, draft, clarification):
    if draft and draft[0]["kind"] == "vectors":
        return vectors.plan(client, request, draft, clarification)
    message = json.dumps(dict(request=request, draft=draft, clarification=clarification))
    reply = client.chat(SKILL, [{"role": "user", "content": message}]).content.strip()
    try:
        result = json.loads(reply.removeprefix("```json").removeprefix("```").removesuffix("```"))
    except ValueError:
        raise ValueError("The model returned an unreadable plan. Try a more specific request.") from None
    if isinstance(result, dict):
        if result == {"design": True}:
            return vectors.plan(client, request, draft, clarification)
        if set(result) == {"question"} and isinstance(result["question"], str) and result["question"].strip():
            return None, result["question"][:600]
        if set(result) == {"steps"}:
            if isinstance(result["steps"], list) and any(
                    isinstance(s, dict) and s.get("kind") == "portrait" for s in result["steps"]):
                return vectors.plan(client, request, draft, clarification)
            return validate(result["steps"]), ""
    raise ValueError("Expected a Fusion plan or a clarification.")


def describe(step):
    s = step
    timing = f"+{s['start']} → +{s['end']}   "
    if s["kind"] == "portrait":
        return (timing + f"Vector portrait · Look {s['first']} first, then the other way and back · "
                f"Turn {s['turn']:.0%} · Shirt {s['shirt']} · Backdrop {s['backdrop']}")
    if s["kind"] == "move":
        return (timing + f"Transform · Center ({s['x_from']}, {s['y_from']}) → "
                f"({s['x_to']}, {s['y_to']})")
    if s["kind"] == "transform":
        return (timing + f"Transform · Size {s['size_from']} → {s['size_to']} · "
                f"Angle {s['angle_from']}° → {s['angle_to']}°")
    layer = (f"Text+ “{s['text']}” · Size {s['size']}" if s["kind"] == "title" else
             f"Rectangle · {s['color']} · {s['width']} × {s['height']}")
    if "slide_x" in s:
        layer += f" · Slide from offset ({s['slide_x']}, {s['slide_y']})"
    return (timing + layer + f" · Center ({s['x']}, {s['y']}) · "
            f"Merge opacity {s['opacity_from']} → {s['opacity_to']}")

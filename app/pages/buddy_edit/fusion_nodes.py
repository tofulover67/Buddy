"""Local snapshots and reviewed changes to existing Fusion controls.

Only fixed control IDs on known tool types cross the write boundary. The
provider refers to nodes by scan index and supplies bounded numeric data.
"""
import re

from . import fusion, motion


UNIT = (0, 1)
SIZE = (.001, 10)
ANGLE = (-7200, 7200)
POINT = (-2, 3)
POINTS = {"Center", "Pivot"}
MASK = dict(Center=POINT, Width=SIZE, Height=SIZE, Angle=ANGLE, SoftEdge=UNIT,
            BorderWidth=(-1, 1), Level=UNIT)
TRANSFORM = dict(Center=POINT, Pivot=POINT, Angle=ANGLE, Size=SIZE, Aspect=SIZE, Blend=UNIT)
COLOR = {key: UNIT for key in ("TopLeftRed", "TopLeftGreen", "TopLeftBlue", "TopLeftAlpha")}
FIELDS = {
    "Transform": dict(TRANSFORM, XSize=SIZE, YSize=SIZE),
    "Merge": TRANSFORM,
    "Background": COLOR,
    "EllipseMask": MASK,
    "RectangleMask": dict(MASK, CornerRadius=UNIT),
    "PolylineMask": dict(SoftEdge=UNIT, BorderWidth=(-1, 1), Level=UNIT),
    "TextPlus": dict(Center=POINT, Size=(.001, 2), Tracking=(0, 10), LineSpacing=(.1, 10),
                     Red1=UNIT, Green1=UNIT, Blue1=UNIT, Alpha1=UNIT),
    "Blur": dict(XBlurSize=(0, 100), YBlurSize=(0, 100), Blend=UNIT),
    "DirectionalBlur": dict(Length=(0, 2), Angle=ANGLE, Blend=UNIT),
    "BrightnessContrast": dict(Gain=(0, 10), Lift=(-1, 1), Gamma=(.01, 10),
                               Contrast=(0, 5), Brightness=(-1, 1), Saturation=(0, 5), Blend=UNIT),
    "FastNoise": dict(XScale=(.01, 100), YScale=(.01, 100), Detail=(0, 10), Contrast=(0, 10),
                      Brightness=(-1, 1), Seethe=(-1000, 1000), SeetheRate=(-10, 10)),
    "Dissolve": dict(Mix=UNIT),
}
# Do not send arbitrary plug-in IDs, input names, expressions or text values.
TYPES = set(FIELDS) | {"MediaIn", "MediaOut", "Loader", "Saver", "Renderer3D", "Merge3D",
                       "Shape3D", "Camera3D", "GroupOperator", "MacroOperator", "PipeRouter",
                       "TimeSpeed", "TimeStretcher", "Tracker", "PlanarTracker", "BSplineMask"}
PORTS = {"Input", "Foreground", "Background", "EffectMask", "Mask", "Source", "Image"}


def _number(v):
    return type(v) in (int, float) and abs(v) < 1e12


def _free(pin):
    if pin is None or pin.GetExpression() or pin.GetConnectedOutput() is not None:
        return False
    keys = getattr(pin, "GetKeyFrames", None)
    return not (callable(keys) and keys())


def _limits(tool, kind):
    fields = dict(FIELDS.get(kind, {}))
    if kind == "Transform":
        # Never change the scaling mode on an existing transform. Switching
        # modes can silently disable a user's curves on the other pair.
        mode = tool.GetInput("UseSizeAndAspect") if _free(tool.UseSizeAndAspect) else None
        if mode != 0:
            fields.pop("XSize")
            fields.pop("YSize")
        if mode == 0 or mode is None:
            fields.pop("Size")
            fields.pop("Aspect")
    if kind in ("FastNoise", "Blur") and (not _free(tool.LockXY) or tool.GetInput("LockXY") != 0):
        fields.pop("YScale" if kind == "FastNoise" else "YBlurSize")
    return fields


def _value(tool, field):
    v = tool.GetInput(field)
    if field in POINTS:
        if isinstance(v, dict) and all(_number(v.get(k)) for k in (1, 2)):
            return [v[1], v[2]]
        return None
    return v if _number(v) else None


def _timing(pin, start):
    """Read only numeric keys of recognized modifiers, never evaluate expressions."""
    if pin is None or pin.GetExpression():
        return None
    output = pin.GetConnectedOutput()
    if output is None:
        return None
    driver = output.GetTool()
    if driver.GetAttrs("TOOLS_RegID") != "BezierSpline":
        return None
    keys = driver.GetKeyFrames() or {}
    points = [[t-start, row[1]] for t, row in keys.items()
              if _number(t) and isinstance(row, dict) and _number(row.get(1))]
    return sorted(points)[:128] or None


def _driven(pin, start):
    if not pin.GetExpression():
        output = pin.GetConnectedOutput()
        if output is not None:
            driver = output.GetTool()
            if driver.GetAttrs("TOOLS_RegID") == "XYPath":
                return {axis: _timing(getattr(driver, axis), start) for axis in ("X", "Y")}
    return _timing(pin, start) or "protected"


def controls(tool, kind, start):
    editable, protected = {}, {}
    for field, bounds in _limits(tool, kind).items():
        pin = getattr(tool, field, None)
        if pin is None:
            continue
        if not _free(pin):
            protected[field] = _driven(pin, start)
            continue
        value = _value(tool, field)
        if value is not None:
            editable[field] = dict(value=value, limits=list(bounds))
    return dict(editable=editable, protected=protected)


class Inventory:
    def __init__(self, graph):
        self.graph = graph
        self.tools = {}
        self.details = {}
        self.masks = {}
        for tool in (graph.comp.GetToolList(False) or {}).values():
            a = tool.GetAttrs()
            if not a.get("TOOLB_Visible", True) or a.get("TOOLH_GroupParent"):
                continue
            if a["TOOLS_RegID"] in ("XYPath", "BezierSpline", "PolyPath"):
                continue
            key = motion._id(tool)
            self.tools[key] = tool
            pin = getattr(tool, "EffectMask", None)
            source = pin.GetConnectedOutput() if pin is not None else None
            if source is not None:
                self.masks[key] = motion._id(source.GetTool())
        self.ids = sorted(self.tools, key=lambda k: k[0])
        self.index = {key: i for i, key in enumerate(self.ids)}

    def key(self, i):
        if type(i) is not int or not 0 <= i < len(self.ids):
            raise ValueError("Use a node index from inspect_fusion.")
        return self.ids[i]

    def summary(self, i, names, question):
        key = self.key(i)
        name, kind = key[:2]
        tool = self.tools[key]
        row = dict(node=i, type=kind if kind in TYPES else "Other")
        if names:
            row["name"] = name[:120]
        elif name and re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", question, re.I):
            row["mentioned"] = True
        if key in self.masks:
            row["mask"] = self.index.get(self.masks[key])
        if kind == "Background":
            row["rgba"] = [_value(tool, k) if _free(getattr(tool, k, None)) else None for k in COLOR]
        if kind in ("EllipseMask", "RectangleMask"):
            for field in ("Center", "Width", "Height"):
                if _free(getattr(tool, field, None)):
                    row[field] = _value(tool, field)
        if kind == "Transform":
            row["driven"] = [f for f in ("Center", "Size", "XSize", "YSize", "Angle", "Aspect")
                             if getattr(tool, f, None) is not None and not _free(getattr(tool, f))]
        return row

    def inspect(self, i):
        key = self.key(i)
        if i not in self.details:
            self.details[i] = controls(self.tools[key], key[1], self.graph.start)
        return self.details[i]

    def wiring(self):
        return ([edge.key for edge in self.graph.edges], self.ids, self.masks)


def validate(scene, changes):
    if not scene or not isinstance(changes, list) or not 1 <= len(changes) <= 32:
        raise ValueError("Inspect the comp and specify one to 32 changes.")
    seen = set()
    for change in changes:
        if not isinstance(change, dict) or set(change) not in (
                {"node", "control", "value"}, {"node", "control", "keys", "ease"}):
            raise ValueError("Use a static value or a list of keys and easing.")
        i, field = change["node"], change["control"]
        kind = scene.key(i)[1]
        if not isinstance(field, str) or field not in FIELDS.get(kind, {}) or (i, field) in seen:
            raise ValueError("Unsupported or repeated node control.")
        seen.add((i, field))
        info = scene.details.get(i, {}).get("editable", {}).get(field)
        if not info:
            raise ValueError("Inspect this node first. Use only editable controls, never protected ones.")
        low, high = info["limits"]

        def check(v):
            values = v if field in POINTS else [v]
            if (not isinstance(values, list) or len(values) != (2 if field in POINTS else 1)
                    or any(not _number(n) or not low <= n <= high for n in values)):
                raise ValueError(f"Check {field} values against the inspected limits.")

        if "value" in change:
            check(change["value"])
            continue
        keys = change["keys"]
        if (change["ease"] not in ("smooth", "linear") or not isinstance(keys, list)
                or not 2 <= len(keys) <= 128):
            raise ValueError("Use smooth or linear and two to 128 keys.")
        previous = -1
        for pair in keys:
            if (not isinstance(pair, list) or len(pair) != 2 or type(pair[0]) is not int
                    or not previous < pair[0] <= scene.graph.last):
                raise ValueError("Use increasing integer frame offsets inside this comp.")
            check(pair[1])
            previous = pair[0]
    return changes


def describe(scene, changes):
    rows = []
    for change in changes:
        i, field = change["node"], change["control"]
        before = scene.details[i]["editable"][field]["value"]
        after = str(change["value"]) if "value" in change else (
            change["ease"] + " · " + ", ".join(f"+{t} = {v}" for t, v in change["keys"]))
        rows.append(f"{scene.key(i)[0]} · {field}   {before} → {after}")
    return rows


def review(controller, scene, changes):
    validate(scene, changes)
    current = Inventory(motion.scan(controller, allow_empty=True))
    if current.graph.identity != scene.graph.identity or current.wiring() != scene.wiring():
        raise ValueError("The comp or wiring changed. Inspect again.")
    for i in {change["node"] for change in changes}:
        if current.inspect(i) != scene.details[i]:
            raise ValueError("A node or its animation changed. Inspect again.")
    return current


def _set(tool, field, value):
    fusion._set(tool, field, dict(enumerate(value, 1)) if field in POINTS else value)


def _write(comp, tool, field, change, start, made):
    if "value" in change:
        _set(tool, field, change["value"])
        return
    points = [(start+t, value) for t, value in change["keys"]]
    pin = getattr(tool, field)
    if field not in POINTS:
        motion.attach_curve(comp, pin, points, change["ease"], made)
        return
    tool.AddModifier(field, "XYPath")
    output = pin.GetConnectedOutput()
    if not output or output.GetTool().GetAttrs("TOOLS_RegID") != "XYPath":
        raise RuntimeError("Could not create a point path.")
    path = output.GetTool()
    made.append(path)
    for axis, name in enumerate(("X", "Y")):
        motion.attach_curve(comp, getattr(path, name), [(t, v[axis]) for t, v in points],
                            change["ease"], made)


def apply(controller, scene, changes, allowed):
    if not allowed():
        raise ValueError("Project changes are off.")
    current = review(controller, scene, changes)
    motion.backup_comp(current.graph)
    comp = current.graph.comp
    if comp.Lock() is False:
        raise RuntimeError("Could not lock this composition.")
    try:
        current = review(controller, scene, changes)
        if not allowed() or comp.StartUndo("Buddy · Edit Fusion controls") is False:
            raise RuntimeError("Could not start a permitted edit.")
        made, touched = [], []
        try:
            for change in changes:
                i, field = change["node"], change["control"]
                tool = current.tools[current.key(i)]
                old = scene.details[i]["editable"][field]["value"]
                if (not allowed() or not _free(getattr(tool, field)) or _value(tool, field) != old):
                    raise ValueError("The control changed or permission was revoked.")
                touched.append((tool, field, old))
                _write(comp, tool, field, change, scene.graph.start, made)
        except Exception as exc:
            for tool in reversed(made):
                try:
                    tool.Delete()
                except Exception:
                    pass
            restored = True
            for tool, field, old in reversed(touched):
                try:
                    if not _free(getattr(tool, field)):
                        restored = False
                    elif _value(tool, field) != old:
                        _set(tool, field, old)
                except Exception:
                    restored = False
            if not restored:
                raise RuntimeError("Check the comp and use Undo or the local backup.") from exc
            raise
        finally:
            comp.EndUndo(True)
    finally:
        comp.Unlock()

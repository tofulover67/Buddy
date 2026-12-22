"""Local execution only. No model-provided API names, scripts or expressions."""
from math import isclose

from .skills import validate


def _name(tool):
    return tool.GetAttrs("TOOLS_Name") if tool is not None else None


def _source(pin):
    output = pin.GetConnectedOutput()
    return _name(output.GetTool()) if output is not None else None


def inspect_target(controller, steps):
    validate(steps)
    resolve = controller.resolve
    project = controller.current_project()
    if project is None or resolve.GetCurrentPage() != "fusion":
        raise ValueError("Open the target composition on the Fusion page first.")
    fusion = resolve.Fusion()
    comp = fusion.GetCurrentComp() if fusion else None
    if comp is None:
        raise ValueError("Open a Fusion composition first.")
    outputs = list((comp.GetToolList(False, "MediaOut") or {}).values())
    if len(outputs) != 1:
        raise ValueError("Choose a composition with exactly one MediaOut.")
    out = outputs[0]
    attrs = comp.GetAttrs()
    start, end = int(attrs["COMPN_RenderStart"]), int(attrs["COMPN_RenderEnd"])
    if max(s["end"] for s in steps) > end - start:
        raise ValueError(f"The last available frame is +{end - start}. Shorten the plan.")
    source = _source(out.Input)
    if not source and steps[0]["kind"] in ("transform", "move"):
        raise ValueError("Connect an image to MediaOut or start with a title or panel.")
    timeline = project.GetCurrentTimeline()
    if timeline is None:
        raise ValueError("Open a timeline first.")
    # Studio 21.1 can return no timeline timecode on the Fusion page.
    # Two clips can have identical comp names, ranges and MediaOut wiring.
    item = timeline.GetCurrentVideoItem()
    clip_id = item.GetUniqueId() if item is not None else None
    if not clip_id:
        raise ValueError("Resolve could not identify the current Fusion clip.")
    label = (f"{project.GetName()} / {timeline.GetName()} / {item.GetName()} · {attrs.get('COMPS_Name') or 'Fusion'}"
             f"\n{source or 'Transparent canvas'} → {_name(out)} · Frames {start}–{end}")
    identity = (project.GetUniqueId(), timeline.GetUniqueId(), clip_id, timeline.GetCurrentTimecode(), label)
    return comp, out, start, identity


def _set(node, key, value):
    if node.SetInput(key, value) is False:
        raise RuntimeError(f"Fusion refused {key}.")
    actual = node.GetInput(key)
    if isinstance(value, dict):
        matches = isinstance(actual, dict) and all(
            k in actual and isclose(actual[k], v, abs_tol=1e-6) for k, v in value.items())
    elif isinstance(value, str):
        matches = actual == value
    else:
        matches = actual is not None and isclose(actual, value, abs_tol=1e-6)
    if not matches:
        raise RuntimeError(f"Fusion could not verify {key}.")


def _connect(pin, output):
    if not pin.ConnectTo(output) or _source(pin) != _name(output.GetTool()):
        raise RuntimeError("Fusion could not verify a connection.")


def build(comp, out, base, steps, publish):
    """Build upstream first, keeping the original output connected until the last call."""
    validate(steps)
    if steps[0]["kind"] in ("portrait", "vectors"):
        raise ValueError("Use the composition importer on a blank Fusion composition.")
    made = []

    def add(kind, row=0):
        node = (comp.AddTool(kind) if kind == "BezierSpline" else
                comp.AddTool(kind, column, row_base + row))
        if node is None:
            raise RuntimeError(f"Fusion could not create {kind}.")
        made.append(node)
        return node

    def animate(node, key, field, step):
        a, b = step[field + "_from"], step[field + "_to"]
        if a == b:
            _set(node, key, a)
            return
        start, end = base + step["start"], base + step["end"]
        handle = (end - start) / 3
        spline = add("BezierSpline")
        spline.SetKeyFrames({start: {1: a, "RH": {1: handle, 2: 0}},
                             end: {1: b, "LH": {1: -handle, 2: 0}}}, True)
        _connect(getattr(node, key), spline.Value)
        keys = spline.GetKeyFrames() or {}
        if set(keys) != {start, end} or not all(
                isclose(keys[f][1], v, abs_tol=1e-6) for f, v in ((start, a), (end, b))):
            raise RuntimeError("Fusion could not verify the keyframes.")

    def move(node, step):
        node.AddModifier("Center", "XYPath")
        output = node.Center.GetConnectedOutput()
        path = output.GetTool() if output is not None else None
        if path is None or path.GetAttrs("TOOLS_RegID") != "XYPath":
            raise RuntimeError("Fusion could not create the motion path.")
        made.append(path)
        animate(path, "X", "x", step)
        animate(path, "Y", "y", step)

    if comp.Lock() is False:
        raise RuntimeError("Fusion could not lock this composition.")
    try:
        original = out.Input.GetConnectedOutput()
        original_name = _source(out.Input)
        # Reserve a row below the visible graph, including space for masks.
        flow = comp.CurrentFrame.FlowView if getattr(comp, "CurrentFrame", None) else None
        positions = (flow.GetPosTable(t) for t in comp.GetToolList(False).values()) if flow else ()
        row_base = 6 + max((p[2] for p in positions if p and 2 in p), default=0)
        column = 0
        if comp.StartUndo("Buddy Edit") is False:
            raise RuntimeError("Fusion could not start an undo group.")
        try:
            image = original
            if image is None:
                canvas = add("Background")
                _set(canvas, "TopLeftAlpha", 0)
                image = canvas.Output
            for i, step in enumerate(steps):
                column = 2 * (i + 1)
                if step["kind"] in ("transform", "move"):
                    node = add("Transform")
                    _connect(node.Input, image)
                    if step["kind"] == "move":
                        move(node, step)
                    else:
                        animate(node, "Size", "size", step)
                        animate(node, "Angle", "angle", step)
                else:
                    center = {1: step["x"], 2: step["y"]}
                    if step["kind"] == "title":
                        layer = add("TextPlus", -2)
                        _set(layer, "StyledText", step["text"])
                        _set(layer, "Size", step["size"])
                        _set(layer, "Center", center)
                    else:
                        mask = add("RectangleMask", -4)
                        _set(mask, "Center", center)
                        _set(mask, "Width", step["width"])
                        _set(mask, "Height", step["height"])
                        layer = add("Background", -2)
                        for offset, channel in zip((1, 3, 5), ("Red", "Green", "Blue")):
                            _set(layer, "TopLeft" + channel, int(step["color"][offset:offset+2], 16) / 255)
                        _connect(layer.EffectMask, mask.Mask)
                    node = add("Merge")
                    _connect(node.Background, image)
                    _connect(node.Foreground, layer.Output)
                    animate(node, "Blend", "opacity", step)
                    if "slide_x" in step:
                        move(node, dict(step, x_from=.5 + step["slide_x"], x_to=.5,
                                        y_from=.5 + step["slide_y"], y_to=.5))
                image = node.Output
            if _source(out.Input) != original_name:
                raise RuntimeError("MediaOut changed during the build.")
            if publish:
                _connect(out.Input, image)
            return _name(node)
        except Exception:
            # Never delete existing tools. Restore the output before removing new nodes.
            if _source(out.Input) != original_name:
                out.Input.ConnectTo(original)
                if _source(out.Input) != original_name:
                    raise RuntimeError("Check MediaOut and undo Buddy Edit in Fusion.")
            for node in reversed(made):
                try:
                    node.Delete()
                except Exception:
                    pass  # Fusion can already have removed dependent modifiers.
            raise
        finally:
            comp.EndUndo(True)
    finally:
        comp.Unlock()

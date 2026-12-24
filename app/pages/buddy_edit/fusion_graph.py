"""Build reviewed, acyclic Fusion graphs from typed data. No model-supplied code or ports."""
from collections import Counter

from . import fusion, fusion_layout, fusion_effects as effects, fusion_nodes as nodes, fusion_wiring as wiring, motion


# (output domain, ordered inputs). Only Buddy chooses real port IDs.
IMAGE, SPACE, PATH, STREAM, MASK = "Image", "DataType3D", "ShapeTree", "Particles", "Mask"
TYPES = {
    k: (next(iter(spec["outputs"].values())), tuple((f, spec["inputs"][f]) for f in spec["order"]))
    for k, spec in nodes.CONTRACTS.items()
}
SHAPES = {"Plane": ("Width", "Height"), "Cube": ("Width", "Height", "Depth"),
          "Sphere": ("Radius",), "Cone": ("Radius", "TopRadius", "Height"),
          "Cylinder": ("Radius", "Height"), "Torus": ("Radius", "Section")}
EXTRA = {
    "pRender": {"PreGenerateFrames": (0, 120)},
    "Renderer3D": {"RendererSoftware.LightingEnabled": (0, 1)},
}
TARGETS = {
    "empty": "Connect the final image to the unused MediaOut input.",
    "branch": "Leave the new branch separate. The current output stays unchanged.",
    "layer": "Add artwork on one existing layer. Leave the main composite in place.",
    "overlay": "Add a Merge over the current MediaOut image. Keep the original as Background.",
}


def fields(kind, shape="Plane"):
    base = effects.fields(kind) if kind in effects.DOMAINS else nodes.FIELDS.get(kind, {})
    limits = dict(base, **EXTRA.get(kind, {}))
    if kind == "Shape3D":
        limits = {k: v for k, v in limits.items()
                  if not k.startswith("Surface") or k.startswith("Surface" + shape + "Inputs.")}
        for field in SHAPES[shape]:
            key = "Surface" + shape + "Inputs." + field
            limits[key] = (.001, 20)
    if kind == "FastNoise":
        limits.pop("YScale", None)
    return limits


def contract(kind):
    domain, ports = TYPES[kind]
    info = dict(output=domain, input_order=[name for name, _ in ports], values=fields(kind))
    spec = nodes.CONTRACTS[kind]
    info.update(outputs=spec["outputs"], input_types=[d for _, d in ports],
                secondary_inputs={f: d for f, d in spec["inputs"].items() if f not in spec["order"]},
                points=spec.get("points", []), integers=list(nodes.integers(kind)),
                literal_text=bool(spec.get("text")))
    if kind in ("Merge3D", "uMerge"):
        info["input_order"] = "2-16 scenes"
    if kind == "pEmitter":
        info["defaults"] = "Cube region and Blob style"
    if kind == "Shape3D":
        info["dimensions_by_shape"] = SHAPES
    if kind == "pRender":
        info["defaults"] = "3D output"
    return info


def layer_edge(edge):
    """A layer enters a Merge through Foreground. Its output includes the stack below."""
    return edge.key[1][1] == "Merge" and edge.key[2] == "Foreground" and not edge.final


def _target(scene, target, connection=None):
    if target == "layer":
        edge, = motion.targets(scene.graph, [connection])
        if not layer_edge(edge):
            raise ValueError("Choose an inspected Merge foreground, not the composite or MediaOut.")
        effects._check(edge, IMAGE)
        attrs = edge.pin.GetAttrs()
        if attrs.get("INPS_ExecuteOnChange") or attrs.get("INPB_Disabled"):
            raise ValueError("The layer input is protected.")
        return edge.pin, edge.output
    if target == "branch":
        return None, None
    outs = [k for k in scene.ids if k[1] == "MediaOut"]
    if len(outs) != 1:
        raise ValueError("Use a separate branch or a comp with one MediaOut.")
    key, = outs
    pin = scene.tools[key].Input
    if (not motion._image(pin) or motion._id(pin.GetTool()) != key
            or pin.GetAttrs("INPS_ID") != "Input"):
        raise ValueError("MediaOut is protected.")
    if target == "empty" and nodes._free(pin):
        return pin, None
    if target == "overlay":
        for edge in scene.graph.edges:
            if edge.final and edge.key[1] == key and edge.key[2] == "Input" and motion._same(pin, edge.output):
                return pin, edge.output
    raise ValueError("MediaOut does not match the target. Inspect again or create a separate branch.")


def targets(scene):
    result = ["branch"]
    if any(layer_edge(edge) for edge in scene.graph.edges):
        result.append("layer")
    for target in ("empty", "overlay"):
        try:
            _target(scene, target)
        except ValueError:
            continue
        result.append(target)
    return result


def _ports(step, detached=False):
    kind = step["type"]
    spec = nodes.CONTRACTS[kind]
    ports = TYPES[kind][1]
    inputs = step.get("inputs", [])
    if detached and "inputs" not in step:
        ports = ()
    if kind in ("Merge3D", "uMerge") and isinstance(inputs, list) and 2 <= len(inputs) <= 16:
        ports = tuple(("SceneInput" + str(i+1), TYPES[kind][0]) for i in range(len(inputs)))
    if not isinstance(inputs, list) or len(inputs) != len(ports):
        raise ValueError(f"Check {kind} input_order in fusion_reference.")
    for (name, domain), ref in zip(ports, inputs):
        yield name, domain, ref
    aux = step.get("aux", {})
    if not isinstance(aux, dict) or len(aux) > 12:
        raise ValueError("Use up to twelve secondary inputs.")
    if "mask" in step:
        if "EffectMask" in aux:
            raise ValueError("Use only one mask.")
        aux = dict(aux, EffectMask=step["mask"])
    for name, ref in aux.items():
        if name not in spec["inputs"] or name in spec["order"]:
            raise ValueError(f"Check {kind} secondary_inputs in fusion_reference.")
        yield name, spec["inputs"][name], ref


def _controls(step, last):
    kind = step["type"]
    limits = fields(kind, step.get("shape", "Plane"))
    values, animation = step.get("values", {}), step.get("animate", {})
    if (not isinstance(values, dict) or not isinstance(animation, dict) or values.keys() & animation.keys()
            or len(values) + len(animation) > 32):
        raise ValueError("Use at most 32 distinct controls in values and animate.")
    for field, value in values.items():
        if field not in limits:
            raise ValueError(f"Unsupported control for {kind}. Check fusion_reference.")
        nodes.validate_control(field, {"value": value}, limits[field], last, kind)
        if field in ("PreGenerateFrames", "RendererSoftware.LightingEnabled") and type(value) is not int:
            raise ValueError("Use whole frames and 0 or 1 for lighting.")
    for field, change in animation.items():
        if (field not in limits or field not in nodes.FIELDS.get(kind, {})
                or not isinstance(change, dict) or set(change) != {"keys", "ease"}):
            raise ValueError("Use a supported animated input with keys and ease.")
        nodes.validate_control(field, change, limits[field], last, kind)
    if "text" in step:
        value = step["text"]
        if not nodes.CONTRACTS[kind].get("text") or not nodes.plain_title(value):
            raise ValueError("Use plain title text up to 500 characters.")


def validate(scene, plan, seen=None, connections=None, *, models=None):
    if not scene or not isinstance(plan, dict):
        raise ValueError("Inspect Fusion first. Supply target and nodes.")
    layer = plan.get("target") == "layer"
    if layer:
        if (set(plan) != {"target", "connection", "position", "nodes"}
                or plan["position"] not in ("behind", "above")
                or type(plan["connection"]) is not int
                or (connections is not None and plan["connection"] not in connections)):
            raise ValueError("Use one inspected layer connection, position behind or above, and new nodes.")
    elif set(plan) not in ({"target", "nodes"}, {"target", "nodes", "links"}):
        raise ValueError("Supply target and nodes, with optional branch links.")
    steps, target = plan["nodes"], plan["target"]
    if (not isinstance(target, str) or target not in TARGETS or not isinstance(steps, list)
            or len(steps) > 40 or not (steps or plan.get("links"))):
        raise ValueError("Choose empty, layer, branch or overlay and up to 40 new nodes.")
    if models is not None and [s.get("asset") for s in steps if isinstance(s, dict)
                               and s.get("type") == "uLoader"] != models.sources:
        raise ValueError("The model selection changed. Prepare the scene again.")
    _target(scene, target, plan.get("connection"))
    consumers, counts, additions = Counter(), Counter(), []

    def accept(ref, domain, dest, before):
        if type(ref) is int and 0 <= ref < before:
            row = steps[ref]
            ports = wiring.outputs(row["type"])
            if ports[wiring.port_id(row["type"], row.get("output"))] != domain:
                raise ValueError(f"Check the connection from node {ref}. Expected {domain}.")
            key = ref
        elif isinstance(ref, dict) and set(ref) in ({"existing"}, {"existing", "output"}):
            if layer:
                raise ValueError("Build just the new detail. Buddy connects the existing layer automatically.")
            index = ref["existing"]
            key = scene.key(index)
            if seen is not None and index not in seen:
                raise ValueError("Inspect the source first.")
            wiring.source(scene, steps, [], ref, domain)
        else:
            raise ValueError("Use an earlier new index or an inspected existing source.")
        additions.append((key, dest))
        consumers[key] += 1
        if domain == STREAM and consumers[key] > 1:
            raise ValueError("Particle outputs cannot branch. Use separate emitters.")

    for i, step in enumerate(steps):
        if (not isinstance(step, dict) or not isinstance(step.get("type"), str)
                or step["type"] not in TYPES):
            raise ValueError(f"Unsupported graph node at index {i}. Check fusion_reference.")
        kind = step["type"]
        counts[kind] += 1
        allowed = {"type", "inputs", "mask", "values", "animate", "aux", "output", "text"}
        if kind == "uLoader":
            if models is None or set(step) != {"type", "asset"}:
                raise ValueError("Use search_models and the models guide to load a reviewed asset.")
            allowed.add("asset")
        if kind == "Shape3D":
            allowed.add("shape")
        shape = step.get("shape", "Plane")
        if not set(step) <= allowed or not isinstance(shape, str) or shape not in SHAPES:
            raise ValueError(f"Unexpected graph fields or shape at index {i}.")
        output = wiring.port_id(kind, step.get("output"))
        for _, domain, ref in _ports(step, target == "branch" and len(steps) == 1):
            accept(ref, domain, i, i)
        _controls(step, scene.graph.last)
    wiring.check_links(scene, plan, seen, accept, additions)
    if counts["pEmitter"] > 3 or counts["Renderer3D"] + counts["uRenderer"] > 3:
        raise ValueError("Use at most three particle systems and three renderers.")
    if sum(counts[k] for k in ("Duplicate3D", "uDuplicate", "sDuplicate", "sGrid")) > 1:
        raise ValueError("Use one duplication or grid operation at a time.")
    if sum(len(step.get("animate", {})) for step in steps) > 32:
        raise ValueError("Use at most 32 animated controls.")
    if any(i not in consumers for i in range(len(steps)-1)):
        raise ValueError("Connect every new node into a branch.")
    if target != "branch" and wiring.outputs(steps[-1]["type"])[output] != IMAGE:
        raise ValueError("Render the final node to an image before MediaOut.")
    return plan


def describe(scene, plan):
    rows = [TARGETS[plan["target"]] if not plan.get("links") else "Connect the listed free inputs."]
    if plan["target"] == "layer":
        edge = scene.graph.edges[plan["connection"]]
        rows.append(f"Merge new artwork {plan['position']} the original on {edge.label}")
    for i, step in enumerate(plan["nodes"]):
        links = [name + " from " + wiring.label(scene, ref)
                 for name, _, ref in _ports(step, plan["target"] == "branch" and len(plan["nodes"]) == 1)]
        values = [f"{k} = {v}" for k, v in step.get("values", {}).items()]
        for field, change in step.get("animate", {}).items():
            values.append(f"{field} {change['ease']} {change['keys']}")
        label = step["type"]
        if label == "uLoader":
            label += " · " + step["asset"]
        if label == "Shape3D":
            label += " " + step.get("shape", "Plane")
        if label == "pEmitter":
            label += " (Cube, Blob)"
        if step.get("output"):
            label += "." + step["output"]
        if "text" in step:
            values.append("Text " + repr(step["text"]))
        rows.append(f"{i} · {label}  " + ", ".join(links + values))
    for link in plan.get("links", []):
        rows.append(wiring.label(scene, link["source"]) + " → " + scene.key(link["node"])[0] + "." + link["input"])
    return rows


def review(controller, scene, plan, changes=None, *, models=None):
    current = nodes.Inventory(motion.scan(controller, allow_empty=True))
    if current.graph.identity != scene.graph.identity or current.wiring() != scene.wiring():
        raise ValueError("The composition or wiring changed. Inspect again.")
    validate(current, plan, models=models)
    if changes is not None:
        nodes.validate(scene, changes)
        nodes.check_controls(scene, current, changes)
    if plan["target"] == "layer":
        # Placement can depend on a mask or transform several nodes upstream.
        for i, bounds in scene.measurements.items():
            if bounds and current.measure(i) != bounds:
                raise ValueError("An inspected layer outline changed. Inspect again.")
        for i, detail in scene.details.items():
            if current.inspect(i) != detail or current.titles.get(i) != scene.titles.get(i):
                raise ValueError("An inspected layer or its animation changed. Inspect again.")
    return current


def _positions(layout, current, plan, pin, original):
    steps = plan["nodes"]
    overlay = original is not None
    if not steps:
        return []
    # Each input subtree gets a lane. Align the main input with its consumer.
    depth = dict.fromkeys(range(len(steps)), int(overlay))
    lanes = {}
    for i in reversed(range(len(steps))):
        for _, _, ref in _ports(steps[i], len(steps) == 1):
            if type(ref) is int:
                depth[ref] = max(depth.get(ref, 0), depth[i]+1)
    for i, step in enumerate(steps):
        parents = [ref for _, _, ref in _ports(step, len(steps) == 1) if type(ref) is int]
        lane = lanes[parents[0]] if parents else max(lanes.values(), default=-1)+1
        while any(depth[j] == depth[i] and lanes[j] == lane for j in lanes):
            lane += 1
        lanes[i] = lane
    if overlay:
        depth[len(steps)] = 0
        lanes[len(steps)] = lanes[len(steps)-1]
    offsets = [(-2*(depth[i]+1), 2*(lane-lanes[len(lanes)-1])) for i, lane in lanes.items()]
    if plan["target"] == "layer":
        above = max(b for a, b in offsets)+2
        offsets[:-1] = [(a, b-above) for a, b in offsets[:-1]]
        dest = motion._id(pin.GetTool())[0]
        return layout.place(offsets, dest, motion._id(original.GetTool())[0], "Foreground")
    if plan["target"] == "branch":
        dests = {current.key(link["node"])[0] for link in plan.get("links", [])
                 if type(link["source"]) is int}
        sources = {current.key(ref["existing"])[0] for step in steps
                   for _, _, ref in _ports(step, len(steps) == 1) if isinstance(ref, dict)}
        if len(dests) == 1:
            return layout.place(offsets, next(iter(dests)))
        if not dests and len(sources) == 1:
            return layout.place(offsets, src=next(iter(sources)))
    return layout.place(offsets, motion._id(pin.GetTool())[0] if pin is not None else None)


def _configure(tool, step, allowed):
    kind = step["type"]
    setup = {}
    if kind == "pEmitter":
        setup = {"Region": "CubeRgn", "Style": "ParticleStyleBlob"}
    elif kind == "pRender":
        setup = {"OutputMode": "ThreeD"}
    elif kind == "Renderer3D":
        setup = {"RendererType": "RendererSoftware"}
    elif kind == "Shape3D":
        shape = step.get("shape", "Plane")
        setup = {"Shape": "Surface" + shape + "Inputs"}
        if shape in ("Plane", "Cube"):
            setup[setup["Shape"] + ".SizeLock"] = 0
    if "text" in step:
        text_id = nodes.CONTRACTS[kind]["text"]
        pin = getattr(tool, text_id, None)
        if not allowed() or not nodes._available(tool, kind, text_id) or not nodes._free(pin):
            raise ValueError("The native title input is unavailable.")
        fusion._set(tool, text_id, step["text"])
    for field, value in {**setup, **step.get("values", {})}.items():
        pin = getattr(tool, field, None)
        if not allowed() or not nodes._free(pin):
            raise ValueError(f"{kind}.{field} is unavailable or protected.")
        attrs = pin.GetAttrs()
        data = "FuID" if isinstance(value, str) else "Point" if field in nodes.POINTS else "Number"
        if (not nodes._available(tool, kind, field)
                or attrs.get("INPS_ID") != field or attrs.get("INPS_DataType") != data
                or attrs.get("INPS_ExecuteOnChange") or attrs.get("INPB_Disabled")
                or attrs.get("INPID_InputControl") in ("ButtonControl", "FileControl", "ScrewButtonControl")
                or (data == "Number" and not attrs.get("INPN_MinAllowed", -1e9) <= value <= attrs.get("INPN_MaxAllowed", 1e9))):
            raise ValueError(f"Unexpected Fusion control {kind}.{field}.")
        nodes._set(tool, field, value)


def _stage(current, plan, made, modifiers, linked, pin, original, allowed, layout, paths=None):
    comp = current.graph.comp
    steps = plan["nodes"]
    positions = _positions(layout, current, plan, pin, original)
    comp.CurrentFrame.FlowView.Select()

    def add(kind):
        if not allowed() or kind not in TYPES:
            raise ValueError("Project changes are off or the tool is unsupported.")
        tool = comp.AddTool(kind, *positions[len(made)])
        if tool is None or motion._id(tool) in current.tools:
            raise RuntimeError(f"Could not create {kind}.")
        made.append(tool)
        attrs = tool.GetAttrs()
        if attrs["TOOLS_RegID"] != kind or attrs.get("TOOLB_PassThrough"):
            raise RuntimeError(f"{kind} is unavailable.")
        return tool

    def wire(dest, field, domain, output):
        socket = wiring.socket(dest, field, domain)
        if not allowed() or socket is None:
            raise ValueError(f"Cannot connect {field}. Check the Fusion tool version and permissions.")
        effects._connect(socket, output)

    result = None
    for step in steps:
        tool = add(step["type"])
        if step["type"] == "uLoader":
            from .model_assets import library
            path = paths[step["asset"]]
            field = tool.Filename
            if (not allowed() or path.suffix != ".usda" or not path.is_file()
                    or not path.resolve().is_relative_to(library().resolve())
                    or not nodes._free(field) or field.GetAttrs("INPS_ID") != "Filename"
                    or field.GetAttrs("INPS_DataType") != "Text"):
                raise ValueError("The reviewed local USD source is unavailable.")
            fusion._set(tool, "Filename", str(path))
        _configure(tool, step, allowed)
        for name, domain, ref in _ports(step, plan["target"] == "branch" and len(steps) == 1):
            wire(tool, name, domain, wiring.source(current, steps, made, ref, domain))
        kind = step["type"]
        for field, change in step.get("animate", {}).items():
            if (not allowed() or not nodes._available(tool, kind, field)
                    or not nodes._free(getattr(tool, field)) or field not in nodes._limits(tool, kind)):
                raise ValueError(f"Cannot animate {kind}.{field}.")
            nodes._write(comp, tool, field, change, current.graph.start, modifiers)
        name = wiring.port_id(kind, step.get("output"))
        result = wiring.output(tool, kind, wiring.outputs(kind)[name], name)
    if paths:
        camera = next((t for t in made if motion._id(t)[1] == "uCamera"), None)
        for tool in made:
            if motion._id(tool)[1] == "uRenderer" and camera is not None:
                if not allowed():
                    raise ValueError("Project changes are off.")
                fusion._set(tool, "CameraSelector", motion._id(camera)[0])
    for link in plan.get("links", []):
        if not allowed():
            raise ValueError("Project changes were disabled.")
        socket, domain = wiring.destination(current, link)
        source = wiring.source(current, steps, made, link["source"], domain)
        linked.append((socket, source))
        effects._connect(socket, source)
    if original is not None:
        merge = add("Merge")
        behind = plan.get("position") == "behind"
        wire(merge, "Background", IMAGE, result if behind else original)
        wire(merge, "Foreground", IMAGE, original if behind else result)
        result = wiring.output(merge, "Merge", IMAGE)
    return result


def apply(controller, scene, plan, allowed, changes=None, *, models=None, paths=None):
    if models is not None and (not paths or set(paths) != set(models.sources)):
        raise ValueError("Download the reviewed models before applying this scene.")
    if not allowed():
        raise ValueError("Project changes are off.")
    current = review(controller, scene, plan, changes, models=models)
    motion.backup_comp(current.graph)
    comp = current.graph.comp
    if not allowed() or comp.Lock() is False:
        raise RuntimeError("Could not lock the reviewed composition.")
    try:
        current = review(controller, scene, plan, changes, models=models)
        pin, original = _target(current, plan["target"], plan.get("connection"))
        if not allowed() or comp.StartUndo("Buddy · Build Fusion graph") is False:
            raise RuntimeError("Could not start a permitted edit.")
        made, modifiers, linked, touched, result = [], [], [], [], None
        try:
            layout = fusion_layout.Layout(comp, current.branches)
            if changes:
                layout.repair(current.key(c["node"])[0] for c in changes)
            result = _stage(current, plan, made, modifiers, linked, pin, original, allowed, layout, paths)
            if not allowed() or str(controller.resolve.Fusion().GetCurrentComp()) != str(comp):
                raise ValueError("Target or permission changed.")
            if changes is not None:
                nodes.stage_changes(scene, current, changes, allowed, modifiers, touched)
                if not allowed() or str(controller.resolve.Fusion().GetCurrentComp()) != str(comp):
                    raise ValueError("Target or permission changed.")
            if pin is not None:
                _target(current, plan["target"], plan.get("connection"))
                effects._connect(pin, result)
            if not allowed():
                raise ValueError("Permission was revoked.")
            result_ids = [motion._id(t) for t in made]
            layout.finish(allowed)
            return result_ids
        except Exception as exc:
            # A failed reconnect must not prevent cleanup of the other half.
            if pin is not None and result is not None:
                try:
                    if not pin.GetConnectedOutput() or motion._same(pin, result):
                        pin.ConnectTo(original)
                except Exception:
                    pass  # Verify the actual wiring after cleanup below.
            for socket, source in reversed(linked):
                try:
                    if motion._same(socket, source):
                        socket.ConnectTo(None)
                except Exception:
                    pass
            for tool in reversed(made + modifiers):
                try:
                    tool.Delete()
                except Exception:
                    pass
            restored = nodes.restore_changes(touched)
            if (not restored or any(not nodes._free(socket) for socket, _ in linked)
                    or nodes.Inventory(motion.scan(controller, allow_empty=True)).wiring() != current.wiring()
                    or (pin is not None and original is None and not nodes._free(pin))):
                raise RuntimeError("Check the graph. Use Undo or the local backup.") from exc
            raise
        finally:
            comp.EndUndo(True)
    finally:
        comp.Unlock()

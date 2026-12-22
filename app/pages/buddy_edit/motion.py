"""Animate existing image connections. Graph discovery and routing stay local."""
import json
import math
import uuid
from dataclasses import dataclass

from . import fusion, live


@dataclass
class Edge:
    key: tuple
    label: str
    output: object
    pin: object
    selected: bool
    final: bool
    bypass: object


@dataclass
class Graph:
    identity: tuple
    label: str
    comp: object
    item: object
    index: int
    start: int
    last: int
    fps: float
    edges: list


def _id(tool):
    attrs = tool.GetAttrs()
    return attrs["TOOLS_Name"], attrs["TOOLS_RegID"], attrs.get("TOOLI_ID"), str(tool)


def _port(output):
    return _id(output.GetTool()), output.GetAttrs("OUTS_ID")


def _image(pin):
    return (pin is not None and pin.GetAttrs("INPS_DataType") == "Image"
            and not pin.GetExpression())


def _edges(comp):
    selected = {fusion._name(t) for t in (comp.GetToolList(True) or {}).values()}
    found = []
    for tool in (comp.GetToolList(False) or {}).values():
        a = tool.GetAttrs()
        if not a.get("TOOLB_Visible", True) or a.get("TOOLH_GroupParent"):
            continue
        name, kind = a["TOOLS_Name"], a["TOOLS_RegID"]
        for output in (tool.GetOutputList() or {}).values():
            info = output.GetAttrs()
            if info.get("OUTS_DataType") != "Image":
                continue
            for pin in (output.GetConnectedInputs() or {}).values():
                if not _image(pin):
                    continue
                field = pin.GetAttrs("INPS_ID")
                dest = pin.GetTool()
                if not field or dest.GetAttrs("TOOLH_GroupParent"):
                    continue
                dest_id = _id(dest)
                target, reg = dest_id[:2]
                # Selecting a Merge means its foreground, not the composite
                # of every layer below it. Both routes remain available.
                pick = ((name in selected and kind != "Merge") or
                        (target in selected and (reg == "MediaOut" or
                                                 (reg == "Merge" and field == "Foreground"))))
                final = reg == "MediaOut" and field == "Input"
                port = info["OUTS_ID"]
                label = f"{name} ({kind})" + ("" if port == "Output" else "."+port)
                label += f" → {target}.{field}"
                owners = [tool] if kind in ("Merge", "Transform") else []
                if reg == "Merge" and field == "Foreground":
                    owners.append(dest)
                for owner in owners:
                    driven = []
                    for key in ("Center", "Size", "XSize", "YSize", "Aspect", "Angle", "Blend"):
                        control = getattr(owner, key, None)
                        if control is not None and (control.GetConnectedOutput() or control.GetExpression()):
                            driven.append(key)
                    if driven:
                        label += f"   ·   {fusion._name(owner)} driven " + ", ".join(driven)
                key = (_port(output), dest_id, field)
                upstream = tool.Input.GetConnectedOutput() if kind == "Transform" and _image(tool.Input) else None
                found.append(Edge(key, label, output, pin, pick, final, _port(upstream) if upstream else None))
    return sorted(found, key=lambda e: (not e.final, e.label.casefold()))



def scene_layers(edges):
    """Walk back from each delivery output along the main composite.

    Stop at ambiguous branches. A Merge foreground is one layer, even
    when that layer was built from many other tools.
    """
    incoming = {}
    for i, edge in enumerate(edges):
        incoming.setdefault(edge.key[1], {})[edge.key[2]] = i
    result = []
    for out in edges:
        if not out.final:
            continue
        source = out.key[0][0]
        seen = set()
        while source not in seen:
            seen.add(source)
            pins = incoming.get(source, {})
            if source[1] == "Merge":
                if "Foreground" in pins and pins["Foreground"] not in result:
                    result.append(pins["Foreground"])
                upstream = pins.get("Background")
            elif len(pins) == 1:
                upstream = next(iter(pins.values()))
            else:
                break
            if upstream is None:
                break
            source = edges[upstream].key[0][0]
    return result


def scan(controller, *, allow_empty=False):
    r = controller.resolve
    if r.GetCurrentPage() != "fusion":
        raise ValueError("Open a composition on the Fusion page and scan again.")
    comp = r.Fusion().GetCurrentComp()
    project = controller.current_project()
    timeline = project.GetCurrentTimeline() if project else None
    item = timeline.GetCurrentVideoItem() if timeline else None
    if not comp or not item:
        raise ValueError("Open a Fusion clip at the playhead.")
    # Resolve returns new Python proxies even for the same native object.
    # Match the actual visible comp, never assume the first comp or clip name.
    matches = [i for i in range(1, item.GetFusionCompCount()+1)
               if str(item.GetFusionCompByIndex(i)) == str(comp)]
    ids = (project.GetUniqueId(), timeline.GetUniqueId(), item.GetUniqueId())
    if len(matches) != 1 or not all(ids):
        raise ValueError("The open comp must belong to the clip at the playhead.")
    attrs = comp.GetAttrs()
    start, end = int(attrs["COMPN_RenderStart"]), int(attrs["COMPN_RenderEnd"])
    if end < start or (end == start and not allow_empty):
        raise ValueError("Animation needs at least two frames.")
    fps = float(comp.GetPrefs("Comp.FrameFormat.Rate") or timeline.GetSetting("timelineFrameRate"))
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError("Could not determine this composition's frame rate.")
    edges = _edges(comp)
    if not edges and not allow_empty:
        raise ValueError("No connected 2D images found. Connect an image or a Renderer3D output first.")
    label = f"{project.GetName()} / {timeline.GetName()} / {item.GetName()} · Comp {matches[0]} · {start}–{end}"
    return Graph((*ids, str(comp), matches[0], start, end, fps), label, comp, item,
                 matches[0], start, end-start, fps, edges)


def targets(graph, indices):
    if (not graph or not isinstance(indices, list) or not 1 <= len(indices) <= 16 or
            any(type(i) is not int or not 0 <= i < len(graph.edges) for i in indices)
            or len(set(indices)) != len(indices)):
        raise ValueError("Choose one to sixteen different image connections.")
    return [graph.edges[i] for i in indices]


PROMPT = """Plan additive motion on existing Fusion image branches in selection order.
Follow the target order provided for this motion plan. Keep the existing
controls intact. You cannot see footage. Return only {"tracks":[...]} with exactly
one track per chosen target, in order, or {"question":"..."} for clarification.
A track is {"ease":"smooth","pivot":[0.5,0.5],"keys":[[0,0,0,0,1],[24,0,0,15,1]]}.
Each pose is [integer frame offset, dx, dy, rotation degrees, scale factor].
For independent width and height use SIX values throughout that track:
[frame, dx, dy, rotation, scaleX, scaleY]. For squash and stretch use e.g.
[0,0,0,0,1,1], [3,0,0,0,1.25,0.8], [6,0,0,0,0.8,1.25], [10,0,0,0,1,1].
Match the contact and takeoff times of existing motion. Never duplicate an
existing translation when adding deformation. For a loop match end poses.
Use 2 to 64 keys with strictly increasing times from 0 through last inclusive.
Positive x is right, y is up. Translation is a fraction of the image, -2 to 2.
Rotation is counterclockwise, -7200 to 7200. Scale .01 to 10. Pivot is a fixed
normalized point from bottom left, 0 to 1. Use the image centre unless given
an anchor. Ask for the pivot if a specific off-centre axle is unknown. Use
linear easing for constant speed or smooth for eased stops. Add intermediate
poses for anticipation, overshoot and settling. Values hold outside the keys.
No scripts, expressions or replacement instructions. Revise the entire plan.
If an absolute change to existing keys is required, explain the additive
limitation in a question. Do not claim the motion has been applied."""


def validate(tracks, count, last):
    if not isinstance(tracks, list) or len(tracks) != count or not 1 <= count <= 16:
        raise ValueError("The plan must cover exactly the chosen connections.")

    def number(n, low, high):
        return type(n) in (float, int) and low <= n <= high

    for track in tracks:
        if (not isinstance(track, dict) or set(track) != {"ease", "pivot", "keys"}
                or track["ease"] not in ("linear", "smooth")):
            raise ValueError("Invalid motion track.")
        pivot, keys = track["pivot"], track["keys"]
        if (not isinstance(pivot, list) or len(pivot) != 2 or not all(number(v, 0, 1) for v in pivot)
                or not isinstance(keys, list) or not 2 <= len(keys) <= 64):
            raise ValueError("Use a normalized pivot and two to 64 poses.")
        previous = -1
        width = len(keys[0]) if isinstance(keys[0], list) else 0
        if width not in (5, 6):
            raise ValueError("Use five values per pose, or six for separate X and Y scale.")
        for k in keys:
            if (not isinstance(k, list) or len(k) != width or type(k[0]) is not int or
                    not previous < k[0] <= last or not number(k[1], -2, 2) or
                    not number(k[2], -2, 2) or not number(k[3], -7200, 7200) or not all(number(v, .01, 10) for v in k[4:])):
                raise ValueError(f"Check poses and increasing frame offsets from 0 to {last}.")
            previous = k[0]
    return tracks


def plan(client, request, draft, clarification, count, last, fps):
    # No project identifiers, node names, settings or imagery go to the model.
    data = dict(request=request, draft=draft, clarification=clarification,
                targets=count, last=last, fps=fps)
    raw = client.chat(PROMPT, [{"role": "user", "content": json.dumps(data)}]).content.strip()
    reply = json.loads(raw.removeprefix("```json").removeprefix("```").removesuffix("```"))
    if isinstance(reply, dict) and set(reply) == {"question"} and isinstance(reply["question"], str):
        return None, reply["question"][:800]
    if not isinstance(reply, dict) or set(reply) != {"tracks"}:
        raise ValueError("Expected a motion plan.")
    return validate(reply["tracks"], count, last), ""


def describe(edge, track):
    def pose(key):
        t, x, y, a, *scale = key
        size = " × ".join(f"{v*100:g}%" for v in scale)
        return f"+{t}   ({x:+.3g}, {y:+.3g})   {a:g}°   {size}"

    poses = "   ·   ".join(map(pose, track["keys"]))
    return f"{edge.label}\n{track['ease'].capitalize()} · Pivot {track['pivot']}\n{poses}"


def _same(pin, output):
    actual = pin.GetConnectedOutput()
    return actual is not None and _port(actual) == _port(output)


def _check(edge):
    if (not _image(edge.pin) or _id(edge.pin.GetTool()) != edge.key[1]
            or edge.pin.GetAttrs("INPS_ID") != edge.key[2]
            or _port(edge.output) != edge.key[0] or not _same(edge.pin, edge.output)):
        raise ValueError("A selected connection changed. Scan the comp again.")


def _upstream(edge, replace):
    if not replace:
        return edge.output
    if not edge.bypass:
        raise ValueError("Only a standard 2D Transform can be bypassed.")
    pin = edge.output.GetTool().Input
    source = pin.GetConnectedOutput() if _image(pin) else None
    if source is None or source.GetAttrs("OUTS_DataType") != "Image":
        raise ValueError("Cannot verify the existing Transform input.")
    if _port(source) != edge.bypass:
        raise ValueError("The Transform input changed. Scan again.")
    return source


def review(controller, snapshot, indices, tracks, replace):
    chosen = targets(snapshot, indices)
    validate(tracks, len(chosen), snapshot.last)
    if type(replace) is not bool or (replace and len(chosen) != 1):
        raise ValueError("Review one Transform at a time to replace motion.")
    graph = scan(controller)
    if (snapshot.identity != graph.identity or
            [e.key for e in graph.edges] != [e.key for e in snapshot.edges]):
        raise ValueError("The comp or its connections changed. Scan again before applying.")
    edges = targets(graph, indices)
    for edge, original in zip(edges, chosen):
        _check(edge)
        if replace and _port(_upstream(edge, True)) != original.bypass:
            raise ValueError("The Transform input changed. Scan again.")
    return graph, edges


def attach_curve(comp, pin, points, ease, made):
    table = {}
    for i, (frame, value) in enumerate(points):
        row = {1: value}
        for side, j in (("LH", i-1), ("RH", i+1)):
            if 0 <= j < len(points):
                t, v = points[j]
                row[side] = {1: (t-frame)/3, 2: (v-value)/3 if ease == "linear" else 0}
        table[frame] = row
    spline = comp.AddTool("BezierSpline")
    if not spline:
        raise RuntimeError("Could not create an animation curve.")
    made.append(spline)
    # Replace keys only on a newly allocated, still unattached spline.
    spline.SetKeyFrames(table, True)
    fusion._connect(pin, spline.Value)
    actual = spline.GetKeyFrames() or {}
    if set(actual) != set(table) or any(not math.isclose(actual[t][1], v, abs_tol=1e-6)
                                       for t, v in points):
        raise RuntimeError("Could not verify the new motion curve.")


def _animate(comp, node, track, start, made):
    def channel(owner, field, col, offset=0):
        points = [(start+k[0], k[col]+offset) for k in track["keys"]]
        if all(v == points[0][1] for _, v in points):
            fusion._set(owner, field, points[0][1])
            return
        attach_curve(comp, getattr(owner, field), points, track["ease"], made)

    fusion._set(node, "Pivot", dict(enumerate(track["pivot"], 1)))
    if any(k[1] or k[2] for k in track["keys"]):
        node.AddModifier("Center", "XYPath")
        output = node.Center.GetConnectedOutput()
        if not output or output.GetTool().GetAttrs("TOOLS_RegID") != "XYPath":
            raise RuntimeError("Could not create a motion path.")
        path = output.GetTool()
        made.append(path)
        channel(path, "X", 1, .5)
        channel(path, "Y", 2, .5)
    channel(node, "Angle", 3)
    if len(track["keys"][0]) == 6:
        fusion._set(node, "UseSizeAndAspect", 0)
        channel(node, "XSize", 4)
        channel(node, "YSize", 5)
    else:
        channel(node, "Size", 4)


def _positions(comp, edges):
    flow = comp.CurrentFrame.FlowView
    used = set()
    for tool in comp.GetToolList(False).values():
        p = flow.GetPosTable(tool)
        if p and 1 in p and 2 in p:
            used.add((round(p[1]), round(p[2])))
    for edge in edges:
        p = flow.GetPosTable(edge.pin.GetTool()) or {1: 0, 2: 0}
        x, y = round(p[1])-2, round(p[2])
        while (x, y) in used:
            y -= 2
        used.add((x, y))
        yield x, y


def _build(graph, edges, tracks, replace):
    comp = graph.comp
    made, staged, changed = [], [], []
    if comp.Lock() is False:
        raise RuntimeError("Could not lock the composition.")
    try:
        if comp.StartUndo("Buddy · Animate existing") is False:
            raise RuntimeError("Could not start an undo group.")
        try:
            comp.CurrentFrame.FlowView.Select()
            for edge, track, pos in zip(edges, tracks, _positions(comp, edges)):
                _check(edge)
                source = _upstream(edge, replace)
                node = comp.AddTool("Transform", *pos)
                if not node:
                    raise RuntimeError("Could not add a Transform.")
                made.append(node)
                node.SetAttrs({"TOOLS_Name": "Motion_"+edge.key[0][0][0][:32], "TOOLB_NameSet": True})
                fusion._connect(node.Input, source)
                if not _same(node.Input, source):
                    raise RuntimeError("Could not verify the source image.")
                _animate(comp, node, track, graph.start, made)
                staged.append((edge, node))
            # Do not switch a single original wire until every curve is ready.
            for edge, node in staged:
                _check(edge)
                changed.append((edge, node))
                fusion._connect(edge.pin, node.Output)
                if not _same(edge.pin, node.Output):
                    raise RuntimeError("Could not verify the animated connection.")
            return [node.GetAttrs("TOOLS_Name") for _, node in staged]
        except Exception as exc:
            restored = True
            for edge, node in reversed(changed):
                try:
                    if _same(edge.pin, node.Output) or not edge.pin.GetConnectedOutput():
                        edge.pin.ConnectTo(edge.output)
                    restored &= _same(edge.pin, edge.output)
                except Exception:
                    restored = False
            if not restored:
                raise RuntimeError("Check the graph and use Undo or the local backup. A wire could not be verified.") from exc
            for tool in reversed(made):
                try:
                    tool.Delete()
                except Exception:
                    pass  # Fusion may already have removed a dependent modifier.
            raise
        finally:
            comp.EndUndo(True)
    finally:
        comp.Unlock()


def apply(controller, snapshot, indices, tracks, replace, allowed):
    if not allowed():
        raise ValueError("Project changes are off.")
    graph, edges = review(controller, snapshot, indices, tracks, replace)
    backup_comp(graph)
    if not allowed() or str(controller.resolve.Fusion().GetCurrentComp()) != str(graph.comp):
        raise ValueError("Target or permission changed. Review the comp again.")
    return _build(graph, edges, tracks, replace)


def backup_comp(graph):
    folder = live.folder()
    folder.mkdir(parents=True, exist_ok=True)
    backup = folder / ("Motion-"+uuid.uuid4().hex+".comp")
    if not graph.item.ExportFusionComp(str(backup), graph.index) or not backup.stat().st_size:
        raise RuntimeError("Could not back up the active composition. No changes applied.")

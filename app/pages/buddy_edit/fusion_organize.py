"""Plan and apply a layout-only cleanup of an existing Fusion flow."""
from collections import defaultdict
from dataclasses import dataclass, field
import math
from graphlib import CycleError, TopologicalSorter
import re
import uuid

from . import fusion_layout as layout, motion


# Native underlay swatches, in display order.
_COLORS = ((121, 168, 208), (68, 143, 101), (153, 115, 160), (255, 168, 51),
           (185, 176, 151), (149, 75, 205), (140, 90, 63))
_MIXERS = {"Merge", "Dissolve", "ChannelBooleans", "MatteControl", "KeyMix"}
_MULTI = {"Merge3D", "MultiMerge", "sMerge", "pMerge", "uMerge", "MergeStereo"}


@dataclass
class Snapshot:
    ids: dict
    positions: dict
    locked: set
    frames: dict
    wires: set
    notes: dict = field(default_factory=dict)


@dataclass
class Plan:
    before: Snapshot
    groups: list
    positions: dict


def _read(comp):
    """Include unfamiliar native and plug-in ports, without reading controls."""
    flow = comp.CurrentFrame.FlowView
    state = Snapshot({}, {}, set(), {}, set())
    tools = {}
    for tool in (comp.GetToolList(False) or {}).values():
        a = tool.GetAttrs()
        name, kind = a["TOOLS_Name"], a["TOOLS_RegID"]
        if (not a.get("TOOLB_Visible", True) or a.get("TOOLH_GroupParent")
                or kind in ("XYPath", "PolyPath", "BezierSpline")):
            continue
        if name in state.ids:
            raise ValueError("The flow contains duplicate names. Check the composition.")
        tools[name] = tool
        state.ids[name] = motion._id(tool)
        if kind == "Underlay":
            try:
                state.frames[name] = layout._frame(tool)
            except Exception as exc:
                raise ValueError("Could not verify an existing Fusion frame. Cleanup stopped.") from exc
            continue
        if a.get("TOOLB_Locked"):
            state.locked.add(name)
        pos = flow.GetPosTable(tool)
        if not pos or not all(i in pos and abs(pos[i]) < 30000 for i in (1, 2)):
            raise ValueError("Could not verify all top-level Fusion positions.")
        state.positions[name] = (pos[1], pos[2])
        if kind in ("Note", "StickyNote"):
            # Notes are variable-size annotations. Leave them exactly where
            # they are and reserve space below the full height of the note.
            try:
                view = layout._saved_tools(tool)[name]["ViewInfo"]
                height = view["Size"][2] / 33
                if not 0 < height < 4096:
                    raise ValueError
                state.notes[name] = math.ceil(max(pos[2], view["Pos"][2]/33) + height)
            except Exception as exc:
                raise ValueError("Could not verify a sticky note's size. Cleanup stopped.") from exc
            continue
        for output in (tool.GetOutputList() or {}).values():
            for pin in (output.GetConnectedInputs() or {}).values():
                dest = pin.GetTool()
                if dest is not None:  # A viewer endpoint has no tool.
                    state.wires.add((name, output.GetAttrs("OUTS_ID"), dest.GetAttrs("TOOLS_Name"),
                                     pin.GetAttrs("INPS_ID")))
    return state, tools


def _grid(point):
    return tuple(round(v) for v in point)


def _trees(state, free):
    """Walk back from outputs. A shared source owns its private inputs once."""
    kinds = {n: key[1] for n, key in state.ids.items()}
    consumers, incoming = defaultdict(set), defaultdict(set)
    ports = defaultdict(set)
    for a, _, b, field in state.wires:
        if a in state.positions and b in state.positions:
            consumers[a].add(b)
            incoming[b].add(a)
            ports[a, b].add(field)
    loose = sorted(n for n in free if not incoming[n] and not consumers[n])
    nodes = free.difference(loose)
    parents = {n: sorted(incoming[n] & nodes) for n in sorted(nodes)}
    try:
        order = list(TopologicalSorter(parents).static_order())
    except CycleError as exc:
        raise ValueError("The flow contains a feedback loop. Leave this layout in place.") from exc

    # Split only on the main background chain. A MultiMerge, its layers and
    # nested masks remain together, even if they contain many smaller Merges.
    owner, private, depth = {}, {}, {}
    for n in reversed(order):
        targets = consumers[n] & nodes
        owner[n] = owner[next(iter(targets))] if len(targets) == 1 else n
    trees, dependencies = defaultdict(list), defaultdict(set)
    for n in order:
        root = owner[n]
        trees[root].append(n)
        private[n] = [p for p in parents[n] if owner[p] == root]
        dependencies[root].update(owner[p] for p in parents[n] if owner[p] != root)
        depth[n] = 1 + max((depth[p] for p in private[n]), default=0)

        def priority(p):
            fields = ports[p, n]
            primary = bool(fields & {"Input", "Image", "Source", "Background"})
            return (not primary, "EffectMask" in fields, -depth[p],
                    state.positions[p][1], state.positions[p][0], p)

        private[n].sort(key=priority)

    rows = {}
    for root, members in trees.items():
        cuts = {}
        n = root
        while private[n] and kinds[n] not in _MULTI:
            main = private[n][0]
            if kinds[n] in _MIXERS and len(private[n]) > 1 and "Background" in ports[main, n]:
                cuts[n] = main
            n = main
        # The chain's sections follow actual signal order, never tool names.
        sections = defaultdict(list)
        section = {root: root}
        for n in reversed(members):
            sections[section[n]].append(n)
            for p in private[n]:
                section[p] = p if cuts.get(n) == p else section[n]
        row = []
        for branch in reversed(list(sections.values())):
            cells = _lanes(branch, private, cuts)
            row.append((_label(branch, kinds, consumers, incoming), cells))
        rows[root] = row
    return rows, dependencies, [n for n in loose if kinds[n] not in ("MediaOut", "Saver")]


def _label(members, kinds, consumers, incoming):
    if any(len(consumers[n]) > 1 for n in members):
        return "SharedSources"
    # Only simple identifiers become titles. Tool names are never script text.
    for n in sorted(members, key=lambda n: (bool(incoming[n]), n)):
        if (re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{1,63}", n)
                and not re.fullmatch(re.escape(kinds[n].removesuffix("Mask")) + r"[0-9_]*", n, re.I)
                and not re.fullmatch(r"(Text|MultiText|Polygon|Rectangle|Ellipse|BSpline|Bitmap)\d+", n)
                and not n.startswith(("MediaIn", "MediaOut", "Merge", "Loader"))):
            return n.split("_")[0][:28]
    types = {kinds[n] for n in members}
    for label, matches in (
        ("Titles", {"TextPlus", "Text3D", "sText", "MultiText"}),
        ("Particles", {"pEmitter", "pRender", "pMerge"}),
        ("Scene3D", {"Shape3D", "Merge3D", "Renderer3D", "Camera3D", "uRenderer"}),
        ("Keying", {"DeltaKeyer", "UltraKeyer", "ChromaKeyer", "LumaKeyer", "MatteControl"}),
        ("Tracking", {"Tracker", "PlanarTracker", "CameraTracker", "PlanarTransform"}),
        ("Graphics", {"Background", "sRender", "Paint"}),
        ("Masks", {"EllipseMask", "PolylineMask", "RectangleMask", "BSplineMask"}),
        ("Footage", {"MediaIn", "Loader"}),
        ("Finishing", {"ColorCorrector", "BrightnessContrast", "ColorCurves", "Gamut", "ColorGain"}),
        ("Output", {"MediaOut", "Saver"}),
        ("Composite", _MIXERS | _MULTI),
    ):
        if types & matches:
            return label
    return "Processing"


def _lanes(branch, parents, cuts):
    """Reserve a contiguous vertical span per input before placing its siblings."""
    spans, offsets = {}, {}
    for n in reversed(branch):
        above = below = 0
        inputs = [p for p in parents[n] if p != cuts.get(n)]
        for i, p in enumerate(inputs):
            up, down = spans[p]
            # At a section boundary the main row is already occupied by
            # the wire from the previous section. Feed the Merge from above.
            if i == 0 and n not in cuts:
                dy = 0
            elif above <= below:
                dy = -(above + 2 + down)
            else:
                dy = below + 2 + up
            dx = 0 if n in cuts and i < 2 else -max(2, min(8, len(inputs)//2))
            offsets[p] = dx, dy
            above, below = max(above, up-dy), max(below, down+dy)
        spans[n] = above, below
    cells = {branch[0]: (0, 0)}
    for n in branch:
        x, y = cells[n]
        for p in parents[n]:
            if p != cuts.get(n):
                dx, dy = offsets[p]
                cells[p] = x+dx, y+dy
    return cells


def _bands(rows, dependencies):
    """One horizontal flow per connected component, with fan-out in parallel."""
    adjacent = defaultdict(set)
    for root, sources in dependencies.items():
        for source in sources:
            adjacent[root].add(source)
            adjacent[source].add(root)
    ranks = {}
    for root in TopologicalSorter({n: sorted(dependencies[n]) for n in rows}).static_order():
        ranks[root] = 1 + max((ranks[p] for p in dependencies[root]), default=-1)
    seen = set()
    for seed in sorted(rows, key=lambda n: -sum(len(c) for _, c in rows[n])):
        if seed in seen:
            continue
        stack, columns = [seed], defaultdict(list)
        while stack:
            root = stack.pop()
            if root not in seen:
                seen.add(root)
                columns[ranks[root]].append(rows[root])
                stack.extend(sorted(adjacent[root] - seen))
        yield [columns[i] for i in sorted(columns)]


def _pack(rows, dependencies, loose, left, top):
    # Keep each independent flow intact. Pack smaller ones side by side
    # under the widest flow, rather than making a column of tiny groups.
    blocks = []
    for band in _bands(rows, dependencies):
        columns = []
        for column in band:
            stack, height = [], 0
            for row in column:
                levels = [y for _, cells in row for _, y in cells.values()]
                stack.append((row, height+2-min(levels)))
                height += max(levels)-min(levels)+6
            columns.append((stack, height))
        tallest = max(h for _, h in columns)
        block = []
        x = 0
        for stack, height in columns:
            right = x
            for row, base in stack:
                y = base + (tallest-height)//2
                cursor = x
                for label, cells in row:
                    origin = cursor+1-min(px for px, py in cells.values())
                    block.append((label, {n: (origin+px, y+py) for n, (px, py) in cells.items()}))
                    cursor = origin+4
                right = max(right, cursor)
            x = right
        blocks.append((x, tallest, block))
    if loose:
        cells = {n: (1+2*(i % 8), 2+2*(i // 8)) for i, n in enumerate(loose)}
        blocks.append((2*min(8, len(loose))+3, max(y for x, y in cells.values())+4,
                       [("Unconnected", cells)]))
    area = sum(w*h for w, h, _ in blocks)
    width = max(max(w for w, _, _ in blocks), math.ceil(math.sqrt(area*.6)))
    x, height = 0, 0
    for w, h, block in sorted(blocks, key=lambda b: -b[0]):
        if x+w > width:
            top += height
            x, height = 0, 0
        for label, cells in block:
            yield label, {n: (left+x+px, top+py) for n, (px, py) in cells.items()}
        x += w
        height = max(height, h)


def _conflicts(positions, wires):
    """Count crossing lines and wires passing straight through another endpoint."""
    def side(a, b, c):
        return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])

    def cuts(a, b, c, d):
        ac, ad = side(a, b, c), side(a, b, d)
        bc, bd = side(c, d, a), side(c, d, b)
        if ac*ad < 0 and bc*bd < 0:
            return True
        return any(not distance and x < p < y for x, y, p, distance in (
            (a, b, c, ac), (a, b, d, ad), (c, d, a, bc), (c, d, b, bd)))

    segments = {tuple(sorted((positions[a], positions[b]))) for a, b in wires}
    active, count = [], 0
    for a, b in sorted(segments):
        active = [line for line in active if line[1][0] >= a[0]]
        low, high = sorted((a[1], b[1]))
        for c, d in active:
            if low <= max(c[1], d[1]) and high >= min(c[1], d[1]) and cuts(a, b, c, d):
                count += 1
        active.append((a, b))
    return count


def _wires(state, moved):
    return sorted({(a, b) for a, _, b, _ in state.wires
                   if a in state.positions and b in state.positions and (a in moved or b in moved)})


def preview(plan):
    """Send only local grid geometry to the card, including fixed endpoints."""
    wires = _wires(plan.before, plan.positions)
    points = plan.before.positions | plan.positions
    return dict(nodes=list(plan.positions.values()),
                lines=[(*points[a], *points[b]) for a, b in wires],
                frames=[(b.left-.5, b.top-.5, b.right-b.left, b.bottom-b.top) for b, _ in plan.groups])


def _plan(state):
    frozen = state.locked | {n for n, p in state.positions.items()
                             if any(box.contains(_grid(p)) for box in state.frames.values())}
    free = state.positions.keys() - frozen - state.notes.keys()
    if not free or all(state.ids[n][1] in ("MediaOut", "Saver") for n in free):
        raise ValueError("No ungrouped, unlocked nodes need organizing.")
    rows, dependencies, loose = _trees(state, free)
    fixed_x = [box.right for box in state.frames.values()] + [round(state.positions[n][0])+1 for n in frozen]
    left = max(fixed_x)+2 if fixed_x else min(round(state.positions[n][0]) for n in free)
    top = min(round(state.positions[n][1]) for n in free)-2
    if state.notes:
        top = max(top, max(state.notes.values())+2)
    names, groups, positions = set(state.ids), [], {}
    for i, (label, cells) in enumerate(_pack(rows, dependencies, loose, left, top)):
        name = label + "_Group"
        number = 1
        while name in names:
            number += 1
            name = f"{label}{number}_Group"
        names.add(name)
        positions.update(cells)
        color = tuple(c/255 for c in _COLORS[i % len(_COLORS)])
        xs, ys = zip(*cells.values())
        box = layout.Frame(name, min(xs)-1, min(ys)-2, max(xs)+2, max(ys)+2, color, True)
        if (max(abs(box.left), abs(box.right), abs(box.top), abs(box.bottom)) >= 30000
                or max(box.right-box.left, box.bottom-box.top) > 4096):
            raise ValueError("The proposed layout exceeds the usable Fusion grid.")
        groups.append((box, tuple(sorted(cells, key=lambda n: (cells[n][1], cells[n][0])))))
    if len(set(positions.values())) != len(positions):
        raise ValueError("Could not separate the proposed Fusion nodes.")
    wires = _wires(state, positions)
    if wires:
        after = _conflicts(state.positions | positions, wires)
        if after > max(3, len(wires)//10) and after > _conflicts(state.positions, wires):
            raise ValueError("This layout would add wire crossings. The current flow is unchanged.")
    return Plan(state, groups, positions)


def draft(scene, obj):
    if not scene or obj != {}:
        raise ValueError("Inspect Fusion first, then request layout with an empty JSON object.")
    state, _ = _read(scene.graph.comp)
    if set(state.ids.values()) != set(scene.ids):
        raise ValueError("The composition changed. Inspect Fusion again.")
    return _plan(state)


def describe(plan):
    count = len(plan.positions)
    nodes = "1 node" if count == 1 else f"{count} nodes"
    groups = "1 colored group" if len(plan.groups) == 1 else f"{len(plan.groups)} colored groups"
    rows = [f"Organize {nodes} into {groups}. Leave existing groups, notes and locked nodes in place."]
    for box, members in plan.groups:
        rows.append(box.name + " · " + ", ".join(members))
    return rows


def review(controller, scene, plan):
    graph = motion.scan(controller, allow_empty=True)
    if graph.identity != scene.graph.identity:
        raise ValueError("The active Fusion comp changed. Request a new layout.")
    state, tools = _read(graph.comp)
    if state != plan.before or _plan(state) != plan:
        raise ValueError("The wiring, groups or positions changed. Request a new layout.")
    return graph, tools


def _place_frame(comp, flow, box, added):
    temp = "BuddyLayout" + uuid.uuid4().hex
    if comp.FindTool(temp) or comp.FindTool(box.name):
        raise ValueError("A Fusion group name is already in use.")
    flow.Select()
    try:
        comp.Paste(box.settings(temp))
    finally:
        frame = comp.FindTool(temp)
        if frame and frame.GetAttrs("TOOLS_RegID") == "Underlay":
            added.append(frame)
    if not frame or frame.GetAttrs("TOOLS_RegID") != "Underlay":
        raise RuntimeError("Could not create a Fusion group frame.")
    flow.Select()
    flow.SetPos(frame, box.left, box.top)
    frame.SetAttrs({"TOOLS_Name": box.name})
    if layout._frame(frame) != box:
        raise RuntimeError("Could not verify the new Fusion frame.")


def _verify(comp, plan):
    state, _ = _read(comp)
    before = plan.before
    expected = before.frames | {box.name: box for box, _ in plan.groups}
    if (state.frames != expected or state.wires != before.wires or state.locked != before.locked
            or set(state.ids) != before.ids.keys() | expected.keys()
            or any(state.ids.get(n) != key for n, key in before.ids.items())
            or any(_grid(state.positions[n]) != plan.positions.get(n, _grid(p))
                   for n, p in before.positions.items())):
        raise RuntimeError("Could not verify the organized Fusion flow.")


def apply(controller, scene, plan, allowed):
    if not allowed():
        raise ValueError("Project changes are off.")
    graph, _ = review(controller, scene, plan)
    motion.backup_comp(graph)
    comp = graph.comp
    if not allowed() or comp.Lock() is False:
        raise RuntimeError("Could not lock the reviewed Fusion comp.")
    try:
        _, tools = review(controller, scene, plan)
        flow = comp.CurrentFrame.FlowView
        selected = list((comp.GetToolList(True) or {}).values())
        if not allowed() or comp.StartUndo("Buddy · Organize Fusion flow") is False:
            raise RuntimeError("Could not start a permitted layout edit.")
        added, moved = [], []
        try:
            for box, _ in plan.groups:
                if not allowed():
                    raise ValueError("Project changes are off.")
                _place_frame(comp, flow, box, added)
            for n, point in plan.positions.items():
                if not allowed():
                    raise ValueError("Project changes are off.")
                moved.append(n)
                flow.SetPos(tools[n], *point)
            _verify(comp, plan)
            if not allowed() or str(controller.resolve.Fusion().GetCurrentComp()) != str(comp):
                raise ValueError("The active comp or permission changed.")
        except Exception as exc:
            failed = False
            for frame in reversed(added):
                try:
                    frame.Delete()
                except Exception:
                    failed = True
            for n in reversed(moved):
                try:
                    flow.SetPos(tools[n], *plan.before.positions[n])
                except Exception:
                    failed = True
            if failed or _read(comp)[0] != plan.before:
                raise RuntimeError("Check the Fusion layout. Use Undo or the local backup.") from exc
            raise
        finally:
            try:
                flow.Select()
                for tool in selected:
                    flow.Select(tool, True)
            finally:
                comp.EndUndo(True)
    finally:
        comp.Unlock()

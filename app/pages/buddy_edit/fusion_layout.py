"""Local flow layout for reviewed edits. Never interpret or replay comp settings."""
from collections import defaultdict, OrderedDict
from dataclasses import dataclass, replace
import re
import sys
import uuid


@dataclass(frozen=True)
class Frame:
    name: str
    left: int
    top: int
    right: int  # exclusive
    bottom: int
    color: tuple
    plain: bool

    def contains(self, point):
        x, y = point
        return self.left <= x < self.right and self.top <= y < self.bottom

    def intersects(self, other):
        return (self.left < other.right and other.left < self.right
                and self.top < other.bottom and other.top < self.bottom)

    def enclosing(self, points):
        return replace(self, left=min(self.left, min(x for x, y in points)-1),
                       top=min(self.top, min(y for x, y in points)-2),
                       right=max(self.right, max(x for x, y in points)+2),
                       bottom=max(self.bottom, max(y for x, y in points)+2))

    def settings(self, temporary):
        # The only payload we paste is one native, disconnected backdrop.
        view = {"__ctor": "UnderlayInfo",
                "Pos": {1: (self.left+self.right)*55, 2: (self.top+.5)*33},
                "Size": {1: (self.right-self.left)*110, 2: (self.bottom-self.top)*33}}
        body = {"__ctor": "Underlay", "NameSet": True, "ViewInfo": view}
        if self.color:
            body["Colors"] = {"TileColor": dict(zip("RGB", self.color))}
        return {"Tools": {temporary: body}}


def _saved_tools(tool):
    # Resolve's bridge resolves the ordered Tools table in the entry module.
    vars(sys.modules["__main__"]).setdefault("OrderedDict", OrderedDict)
    return tool.SaveSettings()["Tools"]


def _frame(tool):
    attrs = tool.GetAttrs()
    name = attrs["TOOLS_Name"]
    tools = _saved_tools(tool)
    body = tools[name]
    view = body["ViewInfo"]
    if body["__ctor"] != "Underlay" or view["__ctor"] != "UnderlayInfo":
        raise ValueError("Unexpected frame type.")
    size, pos = view["Size"], view["Pos"]
    w, h = size[1]/110, size[2]/33
    x, y = pos[1]/110 - w/2, pos[2]/33 - .5
    if not (0 < w <= 4096 and 0 < h <= 4096 and abs(x) < 30000 and abs(y) < 30000):
        raise ValueError("Unexpected frame dimensions.")
    colors = body.get("Colors", {})
    tile = colors.get("TileColor", {})
    rgb = tuple(tile[k] for k in "RGB") if tile else ()
    plain = (len(tools) == 1 and not attrs.get("TOOLB_Locked") and body.get("NameSet")
             and not body.get("CtrlWZoom") and not tool.GetData()
             and not body.keys() - {"__ctor", "NameSet", "CtrlWZoom", "ViewInfo", "Colors"}
             and not view.keys() - {"__ctor", "Size", "Pos", "__flags"}
             and not colors.keys() - {"TileColor", "__flags"}
             and not tile.keys() - {"R", "G", "B", "__flags"}
             and all(type(v) in (float, int) and 0 <= v <= 1 for v in rgb)
             and all(abs(v-round(v)) < .02 for v in (w, h, x, y)))
    return Frame(name, round(x), round(y), round(x+w), round(y+h), rgb, bool(plain))


def _position(flow, tool):
    pos = flow.GetPosTable(tool)
    if pos and 1 in pos and 2 in pos:
        return round(pos[1]), round(pos[2])
    return None


def _clear(points, taken):
    return all((x, y) != (-1, -1) and max(abs(x), abs(y)) < 32000
               and all((x+i, y+j) not in taken for i in (-1, 0, 1) for j in (-1, 0, 1))
               for x, y in points)


class Layout:
    def __init__(self, comp, edges):
        self.comp = comp
        self.flow = comp.CurrentFrame.FlowView
        self.tools, self.frames, self.pos = {}, {}, {}
        self.fixed = set()
        self.outputs = set()
        for tool in comp.GetToolList(False).values():
            a = tool.GetAttrs()
            name, kind = a["TOOLS_Name"], a["TOOLS_RegID"]
            if (not a.get("TOOLB_Visible", True) or a.get("TOOLH_GroupParent")
                    or kind in ("BezierSpline", "XYPath", "PolyPath")):
                continue
            point = _position(self.flow, tool)
            if point is None:
                continue
            self.tools[name] = tool
            if kind == "Underlay":
                try:
                    self.frames[name] = _frame(tool)
                    continue
                except Exception:
                    pass  # Unknown versions can still use ordinary grid placement.
            if a.get("TOOLB_Locked") or kind in ("MediaIn", "MediaOut", "Loader", "Saver", "Underlay"):
                self.fixed.add(name)
            if kind == "MediaOut":
                self.outputs.add(name)
            self.pos[name] = point
        self.original = self.pos.copy()
        self.before = self.frames.copy()
        self.parents, self.children = defaultdict(list), defaultdict(set)
        for edge in edges:
            (key, port), dest, field = edge.key
            src, dst = key[0], dest[0]
            self.parents[dst].append((field, src))
            self.children[src].add(dst)
        self.owner = {}
        for name, p in self.pos.items():
            boxes = [b for b in self.frames.values() if b.contains(p)]
            if boxes:
                self.owner[name] = min(boxes, key=lambda b: (b.right-b.left)*(b.bottom-b.top)).name
        self.inside = set(self.owner)
        # Follow only private inputs of a Buddy section. Never absorb the
        # background stack, a shared source, media, or another section.
        pending = [n for n in self.owner if re.fullmatch(r".+_Group(?:_\w+)?", self.owner[n])]
        while pending:
            dst = pending.pop()
            for field, src in self.parents[dst]:
                box = self.frames[self.owner[dst]]
                if (src in self.owner or src in self.fixed or src not in self.pos
                        or self.children[src] != {dst}
                        or (field == "Background" and dst in self.inside)
                        or not box.left-80 <= self.pos[src][0] < box.right
                        or not box.top-80 <= self.pos[src][1] < box.bottom):
                    continue
                self.owner[src] = box.name
                pending.append(src)
        self.reserved = set()
        self.repaired = set()

    def _fits(self, box, points):
        larger = box.enclosing(points)
        if box == larger:
            return box
        if (not box.plain or larger.right-larger.left > 4096 or larger.bottom-larger.top > 4096
                or min(larger.left, larger.top) <= -30000):
            return None
        if any(larger.intersects(b) for b in self.frames.values() if b.name != box.name):
            return None
        if any(larger.contains(p) and not box.contains(p) and self.owner.get(n) != box.name
               for n, p in self.pos.items()):
            return None
        if any(larger.contains(p) and not box.contains(p) for p in self.reserved):
            return None
        return larger

    def _slot(self, group, offsets, x, y, taken):
        box = self.frames[group]
        # Keep a whole connected chain together. Look for a nearby parallel
        # lane before extending a wire across another branch on the same row.
        rows = [0] + [d for i in range(2, min(64, box.bottom-box.top+4), 2) for d in (-i, i)]
        for dx in range(0, 162, 2):
            candidate = None
            for dy in rows:
                points = [(x+a-dx, y+b+dy) for a, b in offsets]
                if _clear(points, taken):
                    enlarged = self._fits(box, points)
                    if enlarged == box:
                        return points
                    if enlarged and candidate is None:
                        candidate = enlarged, points
                        if dy == 0:
                            break
            if candidate:
                self.frames[group], points = candidate
                return points
            if min(x+a-dx for a, b in offsets) <= box.left and not box.plain:
                break
        return None

    def _route(self, group, src, dest, x, y, offsets=()):
        """Keep private inputs upstream, with a separate lane per side branch."""
        old = self.frames[group]
        parents = {}
        depths = {}

        def collect(node, child):
            if (self.owner.get(node) != group or node in parents or node in self.fixed
                    or self.children[node] != {child} or len(parents) >= 128):
                return
            if (node in self.inside and child in self.inside
                    and self.pos[node][1] != self.pos[child][1]):
                return
            parents[node] = []
            for field, parent in self.parents[node]:
                if field == "Background" and node in self.inside and self.pos.get(parent, (0,))[0] == self.pos[node][0]:
                    continue  # Keep the vertical compositing spine in place.
                collect(parent, node)
                if parent in depths and parent not in parents[node]:
                    parents[node].append(parent)
            parents[node].sort(key=lambda p: (-depths[p], self.pos[p][1], self.pos[p][0]))
            depths[node] = 1 + max((depths[p] for p in parents[node]), default=0)

        if old.plain:
            collect(src, dest)
        taken = self.reserved | {p for n, p in self.pos.items() if n not in parents}
        routed, spots = {}, []
        # Keep the original image and new Merge on the old wire. Find a
        # separate free lane for the artwork, independent of that main row.
        layer = src is not None and len(offsets) > 1 and all(b < 0 for a, b in offsets[:-1])
        todo = [(src, x, y, list(offsets[-1:] if layer else offsets))]
        while todo:
            node, px, py, lane = todo.pop()
            start = len(lane)
            left = min((a for a, b in lane if b == 0), default=0)
            chain = []
            while node in parents:
                chain.append(node)
                lane.append((left-2*len(chain), 0))
                if not parents[node]:
                    break
                node = parents[node][0]
            if not lane:
                continue
            points = self._slot(group, lane, px, py, taken)
            if not points:
                self.frames[group] = old
                return None
            taken.update(points)
            if start:
                spots = points[:start]
                if layer:
                    mx, my = spots[0]
                    detail = self._slot(group, offsets[:-1], mx+2, my, taken)
                    if not detail:
                        self.frames[group] = old
                        return None
                    taken.update(detail)
                    spots = detail + spots
            for n, point in zip(chain, points[start:]):
                routed[n] = point
                for i, parent in enumerate(parents[n][1:], 1):
                    todo.append((parent, point[0], point[1]-2*i, []))
        self.pos.update(routed)
        self.inside.update(routed)
        self.reserved.update(spots)
        return spots

    def repair(self, names):
        for group in sorted({self.owner.get(n) for n in names} - self.repaired - {None}):
            self.repaired.add(group)
            for dest in sorted(self.inside, key=self.pos.get):
                if self.owner.get(dest) != group:
                    continue
                for _, src in self.parents[dest]:
                    if self.owner.get(src) == group and src not in self.inside:
                        x, y = self.pos[dest]
                        self._route(group, src, dest, x, y)

    def place(self, offsets, dest=None, src=None, field=None):
        if not offsets:
            return []
        x, y = self.pos.get(dest, (0, 0))
        group = self.owner.get(dest)
        if field == "Background" and self.owner.get(src) != group:
            group = None
        if group:
            self.repair([dest])
            x, y = self.pos[dest]
            spots = self._route(group, src, dest, x, y, offsets)
            if not spots and src:
                spots = self._route(group, None, dest, x, y, offsets)
            if spots:
                return spots
        elif src in self.owner and dest not in self.outputs and field != "Background":
            group = self.owner[src]
            self.repair([src])
            x, y = self.pos[src]
            spots = self._slot(group, offsets, x+2-min(a for a, b in offsets), y+2,
                               self.reserved | set(self.pos.values()))
            if spots:
                self.reserved.update(spots)
                return spots
        # Unrelated branches and overflow stay outside every known frame.
        taken = self.reserved | set(self.pos.values())
        if group:
            x = self.frames[group].left
        # Each occupied point can block up to two rows per input lane.
        for _ in range(2*len(taken)*len(offsets)+len(self.frames)+2):
            points = [(x+a, y+b) for a, b in offsets]
            hits = [box for box in self.frames.values() if any(box.contains(p) for p in points)]
            if hits:
                y = min(box.top for box in hits)-2-max(b for a, b in offsets)
            elif _clear(points, taken):
                self.reserved.update(points)
                return points
            else:
                y -= 2
        raise ValueError("No clear area for these tools in the Fusion flow.")

    def chain(self, edge, count):
        src, dst, field = edge.key
        return self.place([(-2*i, 0) for i in range(count, 0, -1)], dst[0], src[0][0], field)

    def _move(self, tool, point):
        self.flow.SetPos(tool, *point)
        if _position(self.flow, tool) != point:
            raise RuntimeError("Could not verify the Fusion flow position.")

    def finish(self, allowed):
        """Last step of the same locked edit. Keep originals until verified."""
        resized = [b for b in self.frames.values() if b != self.before[b.name]]
        moved = [n for n, point in self.pos.items() if self.original[n] != point]
        if not (resized or moved):
            return
        replacements, changed = [], []
        try:
            self.flow.Select()
            for box in resized:
                old = self.tools[box.name]
                if not allowed() or _frame(old) != self.before[box.name]:
                    raise ValueError("The Fusion group or permission changed.")
                temp = "BuddyFrame" + uuid.uuid4().hex
                if self.comp.FindTool(temp):
                    raise ValueError("Could not isolate the new frame.")
                try:
                    self.comp.Paste(box.settings(temp))
                finally:
                    new = self.comp.FindTool(temp)
                    if new and new.GetAttrs("TOOLS_RegID") == "Underlay":
                        replacements.append((old, new, box))
                if not new or new.GetAttrs("TOOLS_RegID") != "Underlay":
                    raise RuntimeError("Could not create the Fusion group frame.")
                self.flow.Select()
                self.flow.SetPos(new, box.left, box.top)
                if _frame(new) != replace(box, name=temp):
                    raise RuntimeError("Could not verify the expanded Fusion group.")
            for name in moved:
                if not allowed():
                    raise ValueError("Project changes are off.")
                changed.append(name)
                self._move(self.tools[name], self.pos[name])
            for old, new, box in replacements:
                if not allowed():
                    raise ValueError("Project changes are off.")
                old.SetAttrs({"TOOLS_Name": "BuddyOld" + uuid.uuid4().hex})
                new.SetAttrs({"TOOLS_Name": box.name})
                if new.GetAttrs("TOOLS_Name") != box.name:
                    raise RuntimeError("Could not preserve the Fusion group title.")
            if not allowed():
                raise ValueError("Project changes are off.")
        except Exception:
            for old, new, box in reversed(replacements):
                new.Delete()
                if old.GetAttrs("TOOLS_Name") != box.name:
                    old.SetAttrs({"TOOLS_Name": box.name})
            for name in reversed(changed):
                self._move(self.tools[name], self.original[name])
            raise
        for old, new, box in replacements:
            old.Delete()

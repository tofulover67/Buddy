"""Progressive vector builds. Only validated, locally compiled tools enter Fusion."""
import json
import re
import time
import uuid
from pathlib import Path

from core import atomic_io, fusion_comp as fc, tool_dirs
from . import fusion, vector_comp, vector_flow, vectors


def folder():
    return Path(tool_dirs.path("buddy_edit")) / "recovery"


def checkpoint(scene):
    vectors.validate(scene)
    atomic_io.write_json(str(folder() / "drawing.json"), scene)


def recover():
    return vectors.step_for(json.loads((folder() / "drawing.json").read_text(encoding="utf-8")))


class Stream:
    """Only emit whole top-level layers, never partial shapes or raw model syntax."""
    def __init__(self, emit):
        self.emit = emit
        self.text = ""
        self.sent = 0
        self.last = None

    def __call__(self, piece):
        if piece is None:
            self.text = ""
            return
        self.text += piece
        if len(self.text) > vectors.MAX_SCENE_CHARS or "}" not in piece:
            return
        head = re.match(r'\s*(?:```(?:json)?\s*)?\{\s*"background"\s*:\s*"(#?[a-fA-F0-9]{6})"\s*,\s*"layers"\s*:\s*\[', self.text)
        if not head:
            return  # Other field orders still work through the final validated result.
        pos = head.end()
        layers = []
        decoder = json.JSONDecoder()
        while pos < len(self.text):
            try:
                pos += len(self.text[pos:]) - len(self.text[pos:].lstrip())
                layer, pos = decoder.raw_decode(self.text, pos)
                layers.append(layer)
                if len(layers) > self.sent:
                    scene = dict(background=head[1], layers=layers.copy())
                    vectors.validate(scene)
                    if self.last and not _extends(scene, self.last):
                        return
                    self.last = scene
                    self.emit(scene)
                    self.sent = len(layers)
                comma = re.match(r"\s*,", self.text[pos:])
                if not comma:
                    return
                pos += comma.end()
            except (ValueError, RecursionError):
                return


def _extends(scene, previous):
    return (scene["background"] == previous["background"]
            and scene["layers"][:len(previous["layers"])] == previous["layers"])


def design(client, request, draft, clarification, emit, length):
    previous = draft[0]["scene"] if draft and draft[0]["kind"] == "vectors" else None
    message = json.dumps(dict(request=request, previous=previous, feedback=clarification)) if previous else request
    prompt = vectors.PROMPT + vectors.FIRST_PASS + f"""
Write background first, then layers in drawing order. Each completed top-level
layer is built immediately. Start with a small visible layer when appropriate.
Stream whole named objects, keeping related parts together even when static.
Write each name before its geometry. Stay within frames 0 through {length-1}."""
    stream = Stream(emit)
    result = client.chat(prompt, [{"role": "user", "content": message}], on_text=stream)
    try:
        step, more = vectors.first_pass(result.content.strip())
    except json.JSONDecodeError:
        # A truncated response can still contain a usable, validated prefix.
        if not stream.text:
            stream(result.content)
        if not stream.last or stream.text.strip() != result.content.strip():
            raise
        step, more = vectors.step_for(stream.last), True
    if stream.last and not _extends(step["scene"], stream.last):
        raise ValueError("The model revised an earlier layer. Review the draft before continuing.")
    if more:
        step = vectors.finish(client, request, step["scene"], length)
    return [step], ""


def target(controller):
    r = controller.resolve
    p = controller.current_project()
    if not p or r.GetCurrentPage() != "fusion":
        raise ValueError("Open the target on the Fusion page.")
    tl = p.GetCurrentTimeline()
    item = tl.GetCurrentVideoItem() if tl else None
    comp = r.Fusion().GetCurrentComp()
    if not item or not comp or item.GetFusionCompCount() != 1:
        raise ValueError("Open a clip with one Fusion composition.")
    outputs = list((comp.GetToolList(False, "MediaOut") or {}).values())
    attrs = comp.GetAttrs()
    if len(outputs) != 1 or attrs["COMPN_RenderStart"] != 0:
        raise ValueError("Use one MediaOut and a composition starting at frame zero.")
    out = outputs[0]
    key = (p.GetUniqueId(), tl.GetUniqueId(), item.GetUniqueId())
    if not all(key):
        raise ValueError("Resolve cannot identify this clip.")
    length = int(attrs["COMPN_RenderEnd"]) + 1
    frame = tuple(int(comp.GetPrefs("Comp.FrameFormat."+k)) for k in ("Width", "Height"))
    label = f"{p.GetName()} / {tl.GetName()} / {item.GetName()} · Frames 0–{length-1}"
    return (key, length, frame, out.Name), comp, item, out, label


def layer_tools(scene, index, prefix, frame, length, flow=None):
    part = dict(background=scene["background"], layers=[scene["layers"][index]])
    tools, name = vector_comp._graph(part, frame, length, None, prefix, flow, live_names=flow is not None)
    if index:
        tools.pop(0)
        if flow is not None:
            flow.nodes.pop(prefix+"Artboard")
        tools[-1] = tools[-1].replace(fc.feed("Background", prefix+"Artboard"), "")
    return "{ Tools = ordered() {\n" + "\n".join(tools) + "\n} }", name


class Build:
    def __init__(self, controller, packed=False):
        self.controller = controller
        self.identity, _, _, out, self.label = target(controller)
        self.length, self.frame = self.identity[1:3]
        self.original = fusion._source(out.Input)
        self.prefix = "B" + uuid.uuid4().hex[:8]
        self.packed = packed
        self.done = 0
        self.previous = ""
        self.waiting = None
        self.macro_done = False
        self.scene = None
        self.column = 0

    def accept(self, scene):
        if vectors.step_for(scene)["end"] >= self.length:
            raise ValueError(f"Request keys through frame {self.length-1} or extend the clip.")
        if self.scene and not _extends(scene, self.scene):
            raise ValueError("The model revised an earlier layer. Review the draft before continuing.")
        self.scene = scene

    def tick(self, final):
        identity, comp, item, out, _ = target(self.controller)
        if identity != self.identity:
            raise ValueError("The active Fusion target changed.")
        switch = self.prefix+"Original"
        expected = (switch if self.original else self.previous) if self.done else self.original
        if self.waiting:
            name, packed, started = self.waiting
            status = comp.GetData("BuddyLiveStatus")
            if status == self.prefix+"error":
                raise RuntimeError("Fusion could not complete the current layer.")
            if status != name:
                if time.monotonic()-started > 12:
                    raise RuntimeError("Timed out waiting for Fusion.")
                return False
            if packed:
                version = comp.FindTool(name)
                if (fusion._source(version.Background) != self.previous or
                        not version.Foreground.GetConnectedOutput() or
                        comp.FindTool(self.prefix+"Macro").GetInput("Input2", 0) != 1):
                    raise RuntimeError("Check the macro Scale and Version inputs.")
            else:
                layer = comp.FindTool(name)
                if (not layer.Foreground.GetConnectedOutput() or not layer.Background.GetConnectedOutput()
                        or (self.previous and fusion._source(layer.Background) != self.previous)):
                    raise RuntimeError("Check the last layer’s connections.")
            self.waiting = None
            self.previous = name
            self.macro_done = packed
            self.done += int(not packed)
            expected = switch if self.original else name
        if fusion._source(out.Input) != expected:
            raise ValueError("MediaOut changed during Live Edit.")
        if self.done:
            if comp.GetData("BuddyLive") != self.prefix:
                raise ValueError("The active composition changed.")
            if self.original:
                route = comp.FindTool(switch)
                if (fusion._source(route.Foreground) != self.previous or
                        fusion._source(route.Background) != self.original):
                    raise ValueError("The live connections changed.")
        packed = self.done == len(self.scene["layers"])
        if packed and (not final or not self.packed or self.macro_done):
            return final
        # A loose shape needs one neighbour to know if it closes a section.
        # Whole objects can stream immediately, including the very first one.
        if (not final and self.done+1 == len(self.scene["layers"])
                and "layers" not in self.scene["layers"][self.done]):
            return False
        if not self.done:
            folder().mkdir(parents=True, exist_ok=True)
            path = folder() / (self.prefix + ".comp")
            comp.SetData("BuddyLive", self.prefix)
            if item.GetFusionCompByIndex(1).GetData("BuddyLive") != self.prefix:
                raise ValueError("The visible comp and current clip differ.")
            if not item.ExportFusionComp(str(path), 1) or not path.stat().st_size:
                raise RuntimeError("Could not back up the current composition.")
            flow = comp.CurrentFrame.FlowView
            positions = (flow.GetPosTable(t) for t in comp.GetToolList(False).values())
            self.row = 7 + int(max((p[2] for p in positions if p and 2 in p), default=0))
            self.blank = len(comp.GetToolList(False)) == 1
            if self.blank:
                self.column = round((flow.GetPosTable(out) or {}).get(1, 0))
        layout = []
        if packed:
            data = vector_comp.setting(self.scene, self.frame, self.length)
            data = data.replace("BuddyAnimation", self.prefix+"Macro").replace("BuddyControls", self.prefix+"Controls")
            output = self.prefix+"Macro"
            name = self.prefix+"Version"
            self.row += 3
            layout.extend([(output, self.column-2, self.row), (name, self.column, self.row)])
        else:
            plan = vector_flow.Flow(self.scene["layers"], self.done)
            # A fresh comp only needs the layer index for uniqueness.
            prefix = ("" if self.blank else self.prefix) + f"L{self.done}X"
            data, name = layer_tools(self.scene, self.done, prefix, self.frame, self.length, plan)
            output = name
            layout.extend(plan.placements(self.column, self.row))
            self.row += plan.row
        if self.original and not self.done:
            layout.append((switch, self.column+3, self.row))
        # Only locally generated identifiers and numeric coordinates can
        # enter the fixed callback. Treat all display labels as untrusted.
        identifiers = [self.prefix, output, name, switch, *(tool for tool, _, _ in layout)]
        if self.previous:
            identifiers.append(self.previous)
        if not packed:
            identifiers.extend(plan.controls)
        if (any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", tool) for tool in identifiers)
                or any(type(v) not in (int, float) or not -1e9 < v < 1e9
                       for _, x, y in layout for v in (x, y))):
            raise ValueError("Invalid Fusion layout.")
        place = "\n".join(f'flow:SetPos(c:FindTool("{tool}"), {x}, {y})' for tool, x, y in layout)
        if not packed:
            # Only temporary paste IDs need the per-build suffix. An underlay
            # has no wires, so give it a clean title once it is in position.
            for frame_name in plan.frames:
                title = frame_name.rsplit("_Group_", 1)[0] + "_Group"
                place += (f'\nif not c:FindTool("{title}") then '
                          f'c:FindTool("{frame_name}"):SetAttrs({{TOOLS_Name="{title}"}}) end')
            for control in plan.controls:
                place += f'\nc:FindTool("{control}").TileColor = {{ R=.8, G=.36, B=.06 }}'
        if self.blank:
            # Use the verified output handle, never a user-supplied node name.
            place += f"\nflow:SetPos(out, {self.column}, {self.row+3})"
        # A user may add a tool between streamed layers. Check every ID
        # inside the same callback, before pasting or moving anything.
        ids = ", ".join(f'"{tool}"' for tool, _, _ in layout)
        if "]==]" in data or comp.FindTool(name):
            raise ValueError("Could not isolate the new Fusion nodes.")
        comp.SetData("BuddyLiveStatus", self.prefix+"pending")
        comp.SetData("BuddyLiveSource", expected or "")
        # Execute is asynchronous in Resolve. Keep the undo group within one
        # Fusion callback. Never interpolate a clip name or user-supplied code.
        script = f"""
local c = comp
if not c or c:GetData("BuddyLive") ~= "{self.prefix}" then return end
local _, out = next(c:GetToolList(false, "MediaOut"))
local old = out.Input:GetConnectedOutput()
if (old and old:GetTool().Name or "") ~= c:GetData("BuddyLiveSource") then
    c:SetData("BuddyLiveStatus", "{self.prefix}error")
    return
end
for _, id in ipairs({{{ids}}}) do
    if c:FindTool(id) then
        c:SetData("BuddyLiveStatus", "{self.prefix}error")
        return
    end
end
local function selectVersion(label, before, after)
    local d = assert(c:AddTool("Dissolve", -32768, -32768))
    d:SetAttrs({{TOOLS_Name = label}})
    d.Background:ConnectTo(before)
    d.Foreground:ConnectTo(after)
    d.Mix = 1
    return d
end
c:StartUndo("Buddy Live Edit")
c:Lock()
local ok = pcall(function()
    local flow = c.CurrentFrame.FlowView
    flow:Select()
    c:Paste(bmd.readstring([==[{data}]==]))
    local node = assert(c:FindTool("{output}"))
    local before = {f'assert(c:FindTool("{self.previous}"))' if self.previous else 'nil'}
    if {str(packed).lower()} then
        node.Input2 = 1
        node = selectVersion("{name}", before.Output, node:FindMainOutput(1))
    elseif before then
        node.Background:ConnectTo(before.Output)
    end
    if {str(bool(self.original)).lower()} then
        if before then
            c:FindTool("{switch}").Foreground:ConnectTo(node.Output)
        else
            local route = selectVersion("{switch}", old, node.Output)
            out.Input:ConnectTo(route.Output)
        end
    else
        out.Input:ConnectTo(node.Output)
    end
    {place}
end)
c:Unlock()
c:EndUndo(true)
c:SetData("BuddyLiveStatus", ok and "{name}" or "{self.prefix}error")
"""
        self.waiting = name, packed, time.monotonic()
        comp.Execute(script)
        return False

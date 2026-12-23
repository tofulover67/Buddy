"""Insert a reviewed chain on one inspected wire, using native tools only."""
from . import fusion, fusion_layout, fusion_nodes as nodes, motion


# Fixed single-stream contracts. No generators, loaders, Fuses, OFX or
# arbitrary ports. The operation cannot delete or bypass an upstream node.
INSERT = {
    "Image": frozenset("""
        AlphaDivide AlphaMultiply AutoGain Blur BrightnessContrast CameraShake ChromaKeyer
        ChromaticAberrationRemoval ChromaticAdaptation CineonLog CleanPLate ColorCorrector
        ColorGain ColorSpace ColorSpaceTransform CoordSpace CornerPositioner CreateBumpMap
        CreateReliefMap DVE Defocus DeltaKeyer Dent DepthBlur DirectionalBlur Drip ErodeDilate
        FilmGrain FilmLookCreator Filter Fog GamutConvert GamutLimiter GamutMapping Glow Grain
        Highlight HotSpot LensDistort LightTrim LumaKeyer PanoMap PseudoColor RankFilter
        RemoveNoise SetCanvasColor Shadow Sharpen SoftGlow TV Trails Transform UltraKeyer
        UnsharpMask VectorMotionBlur Vortex WhiteBalance
        AcesTransform AutoDomain ColorCurves Crop Dimension.CopyAux Dimension.OpticalFlow
        Dimension.PlanarTransform Dimension.RepairFrame Dimension.SmoothMotion GridWarp HueCurves
        ImmersivePatcher LatLongPatcher Letterbox Paint PerspectivePositioner Relight SSAO Scale
        SetDomain Shader SphericalStabilizer TimeSpeed TimeStretcher Tracker VectorDenoise VectorTransform
    """.split()),
    "ShapeTree": frozenset("""
        sChangeStyle sDuplicate sExpand sGrid sOutline sTransform sJitter
    """.split()),
    "Particles": frozenset("""
        pAvoid pBounce pChangeStyle pDirectionalForce pFlock pFollow pFriction pPointForce
        pTangentForce pTurbulence pVortex pKill
    """.split()),
    "DataType3D": frozenset("""
        Bender3D Fog3D LightAmbient LightDirectional LightPoint LightSpot Transform3D UVMap
        ReplaceNormals3D SoftClip Override3D Weld3D
    """.split()),
}
DOMAINS = {name: domain for domain, kinds in INSERT.items() for name in kinds}
INPUTS = {"Image": "Input", "DataType3D": "SceneInput", "Particles": "Input", "ShapeTree": "Input"}


def fields(kind):
    if kind not in DOMAINS:
        return {}
    # The default Transform uses Size and Aspect. The default Blur locks XY.
    fields = dict(nodes.FIELDS[kind])
    if kind == "Transform":
        fields.pop("XSize", None)
        fields.pop("YSize", None)
    if kind == "Blur":
        fields.pop("YBlurSize", None)
    return fields


def validate(scene, plan):
    if not scene or not isinstance(plan, dict) or set(plan) != {"connection", "effects"}:
        raise ValueError("Use an inspected connection and a list of effects.")
    index, effects = plan["connection"], plan["effects"]
    if type(index) is not int or not 0 <= index < len(scene.branches):
        raise ValueError("Choose a scanned connection.")
    if not isinstance(effects, list) or not 1 <= len(effects) <= 8:
        raise ValueError("Use one to eight effects.")
    for effect in effects:
        if not isinstance(effect, dict) or set(effect) != {"type", "controls"}:
            raise ValueError("Each effect needs a type and controls.")
        kind, controls = effect["type"], effect["controls"]
        if not isinstance(kind, str) or DOMAINS.get(kind) != scene.domains[index]:
            raise ValueError("Use a supported effect matching the connection type.")
        if not isinstance(controls, list) or len(controls) > 12:
            raise ValueError("Use up to twelve controls per effect.")
        available = fields(kind)
        for change in controls:
            if not isinstance(change, dict) or set(change) not in (
                    {"control", "value"}, {"control", "keys", "ease"}):
                raise ValueError("Use a value or keys with easing.")
            field = change["control"]
            if not isinstance(field, str) or field not in available:
                raise ValueError("Unsupported or repeated effect control.")
            nodes.validate_control(field, change, available.pop(field), scene.graph.last, kind)
    return plan


def describe(scene, plan):
    rows = [scene.branches[plan["connection"]].label]
    for effect in plan["effects"]:
        values = []
        for c in effect["controls"]:
            value = str(c["value"]) if "value" in c else c["ease"] + " " + str(c["keys"])
            values.append(c["control"] + " = " + value)
        rows.append(effect["type"] + " · " + (", ".join(values) or "Fusion defaults"))
    return rows


def _check(edge, domain):
    if (edge.output.GetAttrs("OUTS_DataType") != domain or edge.pin.GetAttrs("INPS_DataType") != domain
            or edge.pin.GetExpression() or motion._id(edge.pin.GetTool()) != edge.key[1]
            or edge.pin.GetAttrs("INPS_ID") != edge.key[2] or motion._port(edge.output) != edge.key[0]
            or not motion._same(edge.pin, edge.output)):
        raise ValueError("The target connection changed. Scan again.")


def review(controller, scene, plan):
    validate(scene, plan)
    current = nodes.Inventory(motion.scan(controller))
    if current.graph.identity != scene.graph.identity or current.wiring() != scene.wiring():
        raise ValueError("The comp or wiring changed. Inspect again.")
    index = plan["connection"]
    _check(current.branches[index], current.domains[index])
    return current


def _connect(pin, source):
    fusion._connect(pin, source)
    if not motion._same(pin, source):
        raise RuntimeError("Could not verify the new connection.")


def _stage(current, plan, made, allowed, layout):
    comp = current.graph.comp
    index = plan["connection"]
    edge, domain = current.branches[index], current.domains[index]
    positions = layout.chain(edge, len(plan["effects"]))
    comp.CurrentFrame.FlowView.Select()
    source = edge.output
    added = []
    deferred = None
    for step, effect in enumerate(plan["effects"]):
        kind = effect["type"]
        if not allowed() or kind not in INSERT[domain]:
            raise ValueError("Effect or permission changed.")
        node = comp.AddTool(kind, *positions[step])
        if node is None or motion._id(node) in current.tools:
            raise RuntimeError("Could not create a new Fusion tool.")
        made.append(node)
        attrs = node.GetAttrs()
        if attrs["TOOLS_RegID"] != kind or attrs.get("TOOLB_PassThrough"):
            raise RuntimeError("This effect is unavailable.")
        pin = getattr(node, INPUTS[domain], None)
        output = getattr(node, "Output", None)
        if (not pin or not output or pin.GetAttrs("INPS_DataType") != domain
                or output.GetAttrs("OUTS_DataType") != domain or pin.GetConnectedOutput() or pin.GetExpression()):
            raise RuntimeError("Unexpected Fusion effect ports.")
        # A particle output can have only one consumer. Build downstream
        # first and defer the first input until the old wire is free.
        if domain == "Particles" and not step:
            deferred = pin
        else:
            _connect(pin, source)
        for change in effect["controls"]:
            field = change["control"]
            info = nodes.controls(node, kind, current.graph.start)["editable"].get(field)
            if not info or not allowed():
                raise ValueError("The requested control is unavailable or protected.")
            nodes.validate_control(field, change, info["limits"], current.graph.last, kind)
            nodes._write(comp, node, field, change, current.graph.start, made)
        source = output
        added.append(motion._id(node))
    return source, added, deferred


def apply(controller, scene, plan, allowed):
    if not allowed():
        raise ValueError("Project changes are off.")
    current = review(controller, scene, plan)
    motion.backup_comp(current.graph)
    comp = current.graph.comp
    if not allowed() or comp.Lock() is False:
        raise RuntimeError("Could not lock the reviewed composition.")
    try:
        current = review(controller, scene, plan)
        index = plan["connection"]
        edge = current.branches[index]
        if not allowed() or comp.StartUndo("Buddy · Insert Fusion effects") is False:
            raise RuntimeError("Could not start a permitted edit.")
        made, switching = [], False
        try:
            layout = fusion_layout.Layout(comp, current.branches)
            output, added, deferred = _stage(current, plan, made, allowed, layout)
            _check(edge, current.domains[index])
            if not allowed() or str(controller.resolve.Fusion().GetCurrentComp()) != str(comp):
                raise ValueError("Target or permission changed.")
            switching = True
            _connect(edge.pin, output)
            if deferred is not None:
                _connect(deferred, edge.output)
            if not allowed():
                raise ValueError("Permission changed during the edit.")
            layout.finish(allowed)
            return added
        except Exception as exc:
            if switching:
                try:
                    if deferred is not None and motion._same(deferred, edge.output):
                        deferred.ConnectTo(None)
                    if not edge.pin.GetConnectedOutput() or motion._same(edge.pin, output):
                        edge.pin.ConnectTo(edge.output)
                    _check(edge, current.domains[index])
                except Exception:
                    raise RuntimeError("Check this connection. Use Undo or the local backup.") from exc
            for node in reversed(made):
                try:
                    node.Delete()
                except Exception:
                    pass  # Dependent modifiers may already have been removed.
            if set(current.tools) != set(nodes.Inventory(current.graph).tools):
                raise RuntimeError("Check the graph. Use Undo or the local backup.") from exc
            raise
        finally:
            comp.EndUndo(True)
    finally:
        comp.Unlock()

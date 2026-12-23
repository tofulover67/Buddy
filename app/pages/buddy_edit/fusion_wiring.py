"""Typed references to new nodes and inspected, unoccupied native inputs."""
from . import fusion_nodes as nodes, motion


def outputs(kind):
    if kind == "MediaIn":
        return {"Output": "Image"}
    return nodes.CONTRACTS.get(kind, {}).get("outputs", {})


def port_id(kind, name=None):
    ports = outputs(kind)
    if name is None and ports:
        return next(iter(ports))
    if not isinstance(name, str) or name not in ports:
        raise ValueError("Use a supported native output.")
    return name


def output(tool, kind, domain, name=None):
    field = port_id(kind, name)
    # ZtoWorldPos has both an input and an output named Image.
    if field in nodes.CONTRACTS.get(kind, {}).get("inputs", {}):
        matches = [port for port in tool.GetOutputList().values() if port.GetAttrs("OUTS_ID") == field]
        pin = matches[0] if len(matches) == 1 else None
    else:
        pin = getattr(tool, field, None)
    if (not pin or outputs(kind)[field] != domain or pin.GetAttrs("OUTS_DataType") != domain
            or pin.GetAttrs("OUTS_ID") != field or motion._id(pin.GetTool()) != motion._id(tool)):
        raise ValueError(f"Expected a {domain} output on {kind}.")
    if domain == "Particles" and pin.GetConnectedInputs():
        raise ValueError("Particle outputs cannot branch. Use a serial insert.")
    return pin


def socket(tool, name, domain):
    pin = getattr(tool, name, None)
    if pin is None or not nodes._free(pin):
        return None
    a = pin.GetAttrs()
    if (a.get("INPS_ID") != name or a.get("INPS_DataType") != domain or a.get("INPS_ExecuteOnChange")
            or a.get("INPB_Disabled") or motion._id(pin.GetTool()) != motion._id(tool)):
        return None
    return pin


def _inputs(kind):
    # A pre-existing output may be wired once. It cannot be created or replaced.
    if kind == "MediaOut":
        return {"Input": "Image"}
    return nodes.CONTRACTS.get(kind, {}).get("inputs", {})


def open_inputs(scene, index):
    key = scene.key(index)
    tool = scene.tools[key]
    return {name: domain for name, domain in _inputs(key[1]).items()
            if socket(tool, name, domain) is not None}


def destination(scene, link):
    key = scene.key(link["node"])
    field = link["input"]
    inputs = _inputs(key[1])
    if isinstance(field, str) and field in inputs:
        domain = inputs[field]
        pin = socket(scene.tools[key], field, domain)
        if pin is not None:
            return pin, domain
    raise ValueError("Inspect the destination and choose an available open_inputs port.")


def label(scene, ref):
    if type(ref) is int:
        return str(ref)
    return scene.key(ref["existing"])[0] + ("." + ref["output"] if "output" in ref else "")


def source(scene, steps, made, ref, domain):
    if type(ref) is int:
        row = steps[ref]
        return output(made[ref], row["type"], domain, row.get("output"))
    key = scene.key(ref["existing"])
    return output(scene.tools[key], key[1], domain, ref.get("output"))


def check_cycles(scene, additions):
    # Traverse actual downstream edges, including modifiers and ports outside
    # the write policy. Existing nodes have identity tuples, new ones indices.
    edges = {}
    for src, dst in additions:
        edges.setdefault(src, set()).add(dst)
    checked = set()
    for _, start in additions:
        if type(start) is int:
            continue
        todo = [scene.tools[start]]
        while todo:
            tool = todo.pop()
            key = motion._id(tool)
            if key in checked:
                continue
            checked.add(key)
            if len(checked) > 2000:
                raise ValueError("Too many downstream nodes to verify this connection.")
            for out in (tool.GetOutputList() or {}).values():
                for pin in (out.GetConnectedInputs() or {}).values():
                    child = pin.GetTool()
                    edges.setdefault(key, set()).add(motion._id(child))
                    todo.append(child)
    for src, dst in additions:
        if type(dst) is int:
            continue
        pending, seen = [dst], set()
        while pending:
            key = pending.pop()
            if key == src:
                raise ValueError("Connecting these nodes would create a cycle.")
            if key not in seen:
                seen.add(key)
                pending.extend(edges.get(key, ()))


def check_links(scene, plan, seen, accept, additions):
    links = plan.get("links", [])
    if not isinstance(links, list) or len(links) > 16 or (links and plan["target"] != "branch"):
        raise ValueError("Use up to 16 links on a branch.")
    used = set()
    for link in links:
        if not isinstance(link, dict) or set(link) != {"source", "node", "input"}:
            raise ValueError("Each link needs source, node and input.")
        index = link["node"]
        key = scene.key(index)
        if seen is not None and (index not in seen or index not in scene.details):
            raise ValueError("Inspect the destination node first.")
        _, domain = destination(scene, link)
        pair = (index, link["input"])
        if pair in used:
            raise ValueError("Only one source can feed an input.")
        used.add(pair)
        accept(link["source"], domain, key, len(plan["nodes"]))
    if links:
        check_cycles(scene, additions)

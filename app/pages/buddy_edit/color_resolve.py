"""Apply four numbered corrections to a fresh local grade version only."""
import os
import tempfile
from pathlib import Path

from . import grade, looks


def builtin(count):
    """Only the shipped, neutral serial trees. No project or model input paths."""
    if type(count) is not int or not 4 <= count <= 8:
        raise ValueError("Choose four to eight Color nodes.")
    path = Path(__file__).with_name("templates") / f"Serial{count}.drx"
    if not path.is_file() or not path.stat().st_size:
        raise ValueError("The built-in Color template is missing. Choose a DRX or use prepared nodes.")
    return str(path)


def _version(item):
    version = item.GetCurrentVersion() or {}
    if version.get("versionType") != 0 or not version.get("versionName"):
        raise ValueError("Select a named local color version first.")
    return version["versionName"]


def _layout(item, roles=()):
    graph = item.GetNodeGraph()
    if graph is None:
        raise ValueError("Resolve could not read the clip node graph.")
    count = int(graph.GetNumNodes() or 0)
    if not 1 <= count <= 4 + len(looks.CONTROLS):
        raise ValueError("Start with a clean local grade with one to eight nodes.")
    labels = []
    for i in range(1, count + 1):
        tools = graph.GetToolsInNode(i)
        lut = graph.GetLUT(i)
        label = graph.GetNodeLabel(i)
        # Resolve can return None for an empty tools list on a valid node.
        if not isinstance(lut, str) or not isinstance(label, str):
            raise ValueError(f"Resolve could not read node {i}.")
        if tools or lut:
            raise ValueError("Use a clean local grade with no corrections or node LUTs.")
        if i <= len(roles) and label and label.strip().casefold() != roles[i-1].casefold():
            raise ValueError(f"Leave node {i} unlabeled or label it {roles[i-1]}.")
        labels.append(label)
    return tuple(labels)


def target(controller, template=None, review=False, roles=grade.NODES):
    project = controller.current_project()
    if project is None or controller.resolve.GetCurrentPage() != "color":
        raise ValueError("Open the Color page and park on the target clip.")
    timeline = project.GetCurrentTimeline()
    item = timeline.GetCurrentVideoItem() if timeline else None
    if item is None:
        raise ValueError("Park on a video clip first.")
    if int(project.GetSetting("nodeStackLayers") or 1) != 1:
        raise ValueError("Use a single node stack layer.")
    layout = _layout(item, roles if review and not template else ())
    if review and not template and len(layout) < len(roles):
        raise ValueError(f"Prepare {len(roles)} clean serial nodes or choose a DRX template.")
    ids = (project.GetUniqueId(), timeline.GetUniqueId(), item.GetUniqueId())
    if not all(ids):
        raise ValueError("Resolve could not identify the target clip.")
    identity = (*ids, timeline.GetCurrentTimecode(), _version(item), layout)
    label = f"{project.GetName()} / {timeline.GetName()} / {item.GetName()}\n{identity[3]} · {identity[4]}"
    return item, identity, label


def frame(controller):
    _, identity, label = target(controller)
    with tempfile.TemporaryDirectory(prefix="buddy-grade-") as directory:
        path = os.path.join(directory, "frame.png")
        if not controller.current_project().ExportCurrentFrameAsStill(path):
            raise ValueError("Resolve could not export this frame.")
        image = grade.read_image(path)
    if target(controller)[1] != identity:
        raise ValueError("The frame changed. Stop playback and try again.")
    return image, identity, label


def apply(item, expected, values, template, paths=(), *, automatic=False):
    roles = grade.NODES + tuple(values.get("looks", {}))
    if automatic and template != builtin(len(roles)):
        raise ValueError("The Color template no longer matches the plan.")
    if len(paths) != len(roles) - 4:
        raise ValueError("Missing creative LUTs.")
    payloads = list(grade.cdls(values))
    old = _version(item)
    if old != expected[4] or item.GetUniqueId() != expected[2] or _layout(item) != expected[5]:
        raise ValueError("The clip or grade changed. Review the target again.")
    names = item.GetVersionNameList(0)
    if not names or old not in names:
        raise ValueError("Unable to check local versions.")
    name = next(f"Buddy Edit {i}" for i in range(1, len(names)+2) if f"Buddy Edit {i}" not in names)
    if not item.AddVersion(name, 0):
        raise ValueError("Resolve could not create a local grade version.")
    try:
        if _version(item) != name and not item.LoadVersionByName(name, 0):
            raise ValueError("Cannot activate the new version.")
        if _version(item) != name:
            raise ValueError("Resolve did not select the new local grade.")
        if template and not item.GetNodeGraph().ApplyGradeFromDRX(template, 0):
            raise ValueError("Resolve declined the DRX. Choose another template or use prepared nodes.")
        if _version(item) != name:
            raise ValueError("The active version changed while loading the template.")
        layout = _layout(item, roles)
        count = len(layout)
        if automatic:
            if count != len(roles) or layout[:4] != grade.NODES:
                raise ValueError("Resolve did not load the expected Buddy node tree.")
            graph = item.GetNodeGraph()
            for index, role in enumerate(roles[4:], 5):
                if (_version(item) != name or not graph.SetNodeLabel(index, role)
                        or graph.GetNodeLabel(index) != role):
                    raise ValueError(f"Could not verify the label on node {index}.")
        if count < len(roles):
            raise ValueError(f"Choose a clean DRX template with at least {len(roles)} serial nodes.")
        for payload, role in zip(payloads, grade.NODES):
            if _version(item) != name or not item.SetCDL(payload):
                raise ValueError(f"Resolve refused the {role} correction.")
        graph = item.GetNodeGraph()
        for index, path in enumerate(paths, 5):
            if _version(item) != name or not graph.SetLUT(index, path):
                raise ValueError(f"Resolve refused node {index}. Check the registered LUT folder.")
            if os.path.basename(graph.GetLUT(index) or "") != os.path.basename(path):
                raise ValueError(f"Could not verify the LUT on node {index}.")
        if _version(item) != name or item.GetNodeGraph().GetNumNodes() != count:
            raise ValueError("Cannot verify the resulting version and node count.")
    except Exception as exc:
        restored = False
        try:
            restored = item.LoadVersionByName(old, 0) and _version(item) == old
        except Exception:
            pass
        status = "Original version restored." if restored else "Check the active version in Resolve."
        raise RuntimeError(f"{exc} {status} Inspect the incomplete version “{name}”.") from exc
    return name

"""Native Fusion flow geometry for editable vector drawings.

The rightmost column is the compositing order, top to bottom. Each branch
ends on the same row as its parent Merge. Positions are grid cells in the
live view and pixel centres in saved settings.
"""
import re

from .vectors import contour_count


def title(label):
    words = re.findall("[A-Za-z0-9]+", label)
    text = "".join(w[:1].upper() + w[1:] for w in words)[:32] or "Layer"
    return "Layer"+text if text[0].isdigit() else text


def underlay(name, left, top, width, height, color):
    # UnderlayInfo uses the centre of the title bar, unlike flow:SetPos.
    x, y = (left + width / 2) * 110, (top + .5) * 33
    r, g, b = color
    return (f"{name} = Underlay {{ NameSet = true, "
            f"Colors = {{ TileColor = {{ R = {r}, G = {g}, B = {b} }} }}, "
            f"ViewInfo = UnderlayInfo {{ Pos = {{ {x}, {y} }}, "
            f"Size = {{ {width * 110}, {height * 33} }} }} }},")


_COLORS = ((.10, .27, .45), (.10, .32, .24), (.39, .18, .32),
           (.42, .22, .10), (.21, .28, .12))


def bounds(layers, i):
    """Use the scene's own subjects, never an object or vocabulary list.

    A subtree is indivisible. Flat shapes may share an explicit heading.
    For older drawings with neither, use a repeated leading subject word.
    Never reorder layers or bridge an intervening subject.
    """
    layer = layers[i]
    if "layers" in layer:
        return title(layer["name"]), i, True

    def key(shape):
        if "layers" in shape:
            return None
        if "section" in shape:
            return "section", shape["section"].strip().casefold()
        words = re.sub(r"([a-z])([A-Z])", r"\1 \2", shape["name"]).split()
        return "prefix", words[0].casefold() if words else ""

    subject = key(layer)
    start = i
    while start and key(layers[start - 1]) == subject:
        start -= 1
    last = i+1 == len(layers) or key(layers[i+1]) != subject
    label = layer.get("section") or layer["name"]
    if "section" not in layer and (start < i or not last):
        label = subject[1]
    return title(label), start, last


class Flow:
    def __init__(self, layers=None, index=0):
        self.layers = layers
        self.index = index
        self.row = 0
        self.nodes = {}
        self.controls = []
        self.frames = {}
        self.labels = []

    def at(self, name, x, y=None):
        if y is None:
            y = self.row
        self.nodes[name] = x, y
        return x * 110 + 55, y * 33 + 16.5

    def section(self, layers, i, name, start, first, left):
        # A streamed layer is compiled on its own. Account for earlier rows
        # of the same section using only the validated contour counts.
        for previous in layers[start:i]:
            contours = contour_count(previous)
            left = min(left, -2*(contours+1))
            first -= 2
        color = _COLORS[start % len(_COLORS)]
        if "layers" in layers[i] and "keys" in layers[i]:
            color = (.58, .3, .08)
        # Allow a header above the canvas and clearance below the last Merge.
        top = first - 3
        self.frames[name] = left - 1, top
        self.labels.append(underlay(name, left - 1, top, 3 - left, self.row + 2 - top, color))

    def placements(self, x, y):
        # Moving an underlay can also move the tools it covers. Set it first.
        for group in (self.frames, self.nodes):
            for name, (dx, dy) in group.items():
                yield name, x + dx, y + dy

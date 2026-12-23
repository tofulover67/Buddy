"""Read static mask extents locally when the Resolve bridge drops Polyline values.

An export is data only. Never evaluate settings, follow references or send
paths, tool settings, text or individual points to the chat provider.
"""
import math
from pathlib import Path
import re
import tempfile


_MAX_BYTES = 32 * 1024 * 1024
_MAX_POINTS = 4096
_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
_COORD = re.compile(r"([XY])\s*=\s*(" + _NUMBER + r")")
_TOKEN = re.compile(r"""--|\[=*\[|["'{}]""")
_FIELD = re.compile(r"(\w+)\s*=\s*(\w*)(?:\(\))?")
_PATH = ("Inputs", "Polyline:Input", "Value:Polyline", "Points")


def extents(points):
    if isinstance(points, dict):
        points = list(points.values())
    if not isinstance(points, (list, tuple)) or not 2 <= len(points) <= _MAX_POINTS:
        return None
    result = {}
    for axis in ("X", "Y"):
        values = [p.get(axis) for p in points if isinstance(p, dict)]
        if len(values) != len(points) or any(type(v) not in (int, float) or not abs(v) <= 10 for v in values):
            return None
        result[axis] = [min(values), max(values)]
    return result


def _point(text):
    point = {}
    for field in text.split(","):
        key = field.partition("=")[0].strip()
        if key not in ("X", "Y"):
            continue
        match = _COORD.fullmatch(field.strip())
        if not match or key in point or len(match[2]) > 40:
            return {}
        value = float(match[2])
        if not math.isfinite(value):
            return {}
        point[key] = value
    return point


def _braces(data):
    """Skip quoted strings and comments, including long bracket literals."""
    pos = 0
    while match := _TOKEN.search(data, pos):
        token, pos = match[0], match.end()
        if token in ("{", "}"):
            yield match.start(), token
        elif token in ("'", '"'):
            while pos < len(data) and data[pos] != token:
                pos += 2 if data[pos] == "\\" else 1
            pos += 1
        elif token == "--" and not re.match(r"\[=*\[", data[pos:pos+64]):
            pos = data.find("\n", pos)
            if pos < 0:
                return
        elif token != "--":
            pos = data.find("]" + token[1:-1] + "]", pos)
            if pos < 0:
                return
            pos += len(token)


def read_masks(data):
    """Accept only top-level PolylineMask.Inputs.Polyline.Value.Points."""
    stack, results, seen = [], {}, set()
    start = 0
    points = None
    for offset, token in _braces(data):
        if token == "{":
            if len(stack) >= 128:
                return {}
            field = data[max(start, offset-256):offset].rsplit(",", 1)[-1].strip()
            match = _FIELD.fullmatch(field)
            tag = ":".join(filter(None, match.groups())) if match else ""
            stack.append(tag)
            if (len(stack) == 7 and stack[1] in ("Tools", "Tools:ordered")
                    and stack[2].endswith(":PolylineMask") and tuple(stack[3:]) == _PATH):
                points = []
            elif len(stack) > 8 or (points is not None and len(stack) == 8 and field):
                points = None
        else:
            if not stack:
                return {}
            if points is not None and len(stack) == 8:
                if len(points) >= _MAX_POINTS or offset - start > 1024:
                    points = None
                else:
                    points.append(_point(data[start:offset]))
            elif points is not None and len(stack) == 7:
                name = stack[2].split(":")[0]
                bounds = extents(points)
                if bounds and name not in seen:
                    results[name] = bounds
                else:
                    results.pop(name, None)
                seen.add(name)
                points = None
            stack.pop()
        start = offset + 1
    return {} if stack else results


def snapshot(graph):
    """One private, temporary export of the exact inspected comp per scan."""
    try:
        if str(graph.item.GetFusionCompByIndex(graph.index)) != str(graph.comp):
            return {}
        with tempfile.TemporaryDirectory(prefix="buddy-outline-") as folder:
            path = Path(folder) / "active.comp"
            if not graph.item.ExportFusionComp(str(path), graph.index):
                return {}
            if not path.is_file() or path.is_symlink() or path.stat().st_size > _MAX_BYTES:
                return {}
            with path.open("rb") as f:
                raw = f.read(_MAX_BYTES + 1)
            if len(raw) > _MAX_BYTES or str(graph.item.GetFusionCompByIndex(graph.index)) != str(graph.comp):
                return {}
        return read_masks(raw.decode("utf-8-sig"))
    except (OSError, UnicodeError, ValueError, RuntimeError, AttributeError, TypeError):
        return {}

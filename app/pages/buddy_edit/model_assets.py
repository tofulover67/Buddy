"""Find CC0 models in Poly Haven's catalog. Only reviewed bundles reach disk."""
import hashlib
import io
import json
import os
import re
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from core import safe_http, tool_dirs

API = "https://api.polyhaven.com/"
AGENT = "Buddy/1.27 (Fusion scene builder)"
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,89}")
MAX_BYTES = 2 * 1024**3
SIZES = ("1k", "2k", "4k")


def _open(url):
    return safe_http.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=35)


def _read(url, limit):
    with _open(url) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Oversized catalog response.")
    return data


def _get(path):
    try:
        doc = json.loads(_read(API + path, 8 * 1024**2))
        if isinstance(doc, dict):
            return doc
    except (OSError, ValueError, RecursionError):
        pass
    raise ValueError("Could not read the Poly Haven catalog. Check the connection and try again.")


@lru_cache(maxsize=1)
def _catalog(hour):
    return _get("assets?t=models")


def _words(text):
    return {w if w.endswith(("ss", "us")) else w.removesuffix("s")
            for w in re.findall("[a-z0-9]+", text.lower())}


def search(query):
    """Search locally. No user text or project data goes to the catalog."""
    terms = _words(query) - {"free", "cc0", "3d", "model", "asset", "realistic", "high", "quality"}
    if not terms:
        return []
    relatives = ({"fir", "pine", "conifer", "coniferous", "evergreen", "spruce", "sapling"},
                 {"forest", "woodland", "tree"}, {"stone", "rock", "boulder"})
    related = set().union(*(group for group in relatives if terms & group))
    if terms & {"tree", "forest", "woodland"}:
        related.update(relatives[0])
    ranked = []
    for key, row in _catalog(int(time.time() // 3600)).items():
        if not ID.fullmatch(key) or not isinstance(row, dict) or row.get("type") != 2:
            continue
        title = _words(key)
        tags = _words(" ".join(row.get("tags", []) + row.get("categories", [])))
        score = (15 * len(terms & title) + 5 * len(terms & tags) +
                 4 * len(related & title) + len(related & tags))
        if not score:
            continue
        polys = row.get("polycount") or 0
        if terms & relatives[0] and not (title | tags) & relatives[0]:
            score *= .25
        if terms & {"tree", "forest"} and title & {"fir", "pine", "sapling"}:
            score += 12
        if title & {"root", "stump", "trunk", "log"} and not terms & {"root", "stump", "trunk", "log"}:
            score *= .25
        if key.lower() == query.strip().lower():
            score += 1000
        if polys > 3000000:
            score *= .68
        ranked.append((-score, key, polys))
    return [dict(id=key, polygons=polys, source="https://polyhaven.com/a/" + key)
            for _, key, polys in sorted(ranked)[:10]]


@dataclass(frozen=True)
class File:
    name: str
    url: str
    size: int
    checksum: str


@dataclass(frozen=True)
class Bundle:
    key: str
    quality: str
    files: tuple
    dimensions: tuple
    polygons: int

    @property
    def size(self):
        return sum(f.size for f in self.files)

    @property
    def label(self):
        return self.key.replace("_", " ").title()


def _file(name, data, key, quality):
    url = data["url"]
    parts = urlsplit(url)
    # Only the selected model and its flat PNG/JPEG texture directory.
    path = parts.path.split("/")
    if (parts.scheme != "https" or parts.netloc != "dl.polyhaven.org" or parts.query or parts.fragment
            or len(path) != 8 or path[:4] != ["", "file", "ph-assets", "Models"]
            or path[4] not in ("usd", "png", "jpg") or path[5:7] != [quality, key]
            or path[7] != name.split("/")[-1]
            or type(data["size"]) is not int or not 0 < data["size"] <= MAX_BYTES
            or not re.fullmatch("[0-9a-f]{32}", data["md5"])):
        raise ValueError("Unexpected Poly Haven file metadata.")
    return File(name, url, data["size"], data["md5"])


def manifest(key, quality):
    if not isinstance(key, str) or not ID.fullmatch(key) or quality not in SIZES:
        raise ValueError("Choose an asset ID and 1k, 2k or 4k textures.")
    row = _catalog(int(time.time() // 3600)).get(key)
    if not row or row.get("type") != 2:
        raise ValueError("Choose a model from search_models.")
    files = _get("files/" + key)
    try:
        usd = files["usd"][quality]["usd"]
        root = key + "_" + quality + ".usdc"
        inputs = usd.get("include", {})
        dims = tuple(row.get("dimensions") or ())
        if (len(inputs) > 128 or len(dims) != 3
                or not all(type(d) in (int, float) and 0 <= d < 1e8 for d in dims) or max(dims) < .1):
            raise ValueError
        items = [_file(root, usd, key, quality)]
        names = set()
        for name, info in inputs.items():
            if (not re.fullmatch(r"textures/[a-zA-Z0-9_-]{1,180}\.(png|jpg)", name)
                    or name.lower() in names):
                raise ValueError
            names.add(name.lower())
            items.append(_file(name, info, key, quality))
        bundle = Bundle(key, quality, tuple(items), dims, row.get("polycount") or 0)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError(f"No compatible {quality} USD package for {key}. Try another search result.") from None
    if bundle.size > MAX_BYTES:
        raise ValueError("Choose a smaller model or texture size. The download limit is 2 GiB.")
    return bundle


@lru_cache(maxsize=24)
def preview(key):
    if not ID.fullmatch(key):
        return ""
    try:
        from PIL import Image
        import base64
        data = _read("https://cdn.polyhaven.com/asset_img/thumbs/" + key + ".png?width=256", 512000)
        with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
            if max(image.size) > 1024:
                return ""
            image.thumbnail((256, 256))
            out = io.BytesIO()
            image.convert("RGBA").save(out, format="PNG")
        return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")
    except (OSError, ValueError, Image.DecompressionBombError):
        return ""


def library():
    return Path(tool_dirs.path("buddy_edit")) / "models"


def _verify(source, file, advance, dest=None):
    # Compare with the publisher's transfer checksum. HTTPS authenticates the host.
    digest = hashlib.md5(usedforsecurity=False)
    remaining = file.size
    while remaining:
        chunk = source.read(min(remaining, 512 * 1024))
        if not chunk:
            return False
        if dest is not None:
            dest.write(chunk)
        digest.update(chunk)
        remaining -= len(chunk)
        advance(len(chunk))
    return not source.read(1) and digest.hexdigest() == file.checksum


def fetch(bundle, progress, cancelled):
    """Use versioned paths. New releases never silently change old compositions."""
    root = library()
    version = hashlib.sha256(repr(bundle.files).encode()).hexdigest()[:16]
    folder = root / (bundle.key + "-" + bundle.quality + "-" + version)
    done = 0
    for file in bundle.files:
        dest = folder / file.name
        if dest.is_symlink() or not dest.resolve().is_relative_to(root.resolve()):
            raise ValueError("The model cache path is unsafe.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        pos = done

        def advance(size):
            nonlocal pos
            if cancelled():
                raise InterruptedError("Model download cancelled.")
            pos += size
            progress(pos)

        advance(0)
        if dest.is_file() and dest.stat().st_size == file.size:
            with dest.open("rb") as source:
                if _verify(source, file, advance):
                    done = pos
                    continue
        pos = done
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as out:
            tmp = Path(out.name)
        try:
            with _open(file.url) as response, tmp.open("wb") as out:
                if not _verify(response, file, advance, out):
                    raise ValueError("Incomplete or damaged model file. Retry the download.")
            if cancelled():
                raise InterruptedError("Model download cancelled.")
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)
        done = pos
    return folder / bundle.files[0].name

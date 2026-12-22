"""Four serial ASC CDL adjustments. Images and matching stay on this machine."""
import base64
import colorsys
import io
import json
import math
from statistics import mean

from . import looks

LIMITS = {"exposure": (-1.5, 1.5), "warmth": (-.25, .25), "tint": (-.2, .2),
          "contrast": (.6, 1.6), "saturation": (0, 2)}
NEUTRAL = dict(exposure=0, warmth=0, tint=0, contrast=1, saturation=1)
NODES = ("Exposure", "Balance", "Contrast", "Saturation")
SKILL = """You are Buddy Edit's Color assistant. Translate the request into global
ASC CDL adjustments. Return only a JSON object containing all five finite numbers.
Neutral example: {"exposure":0,"warmth":0,"tint":0,"contrast":1,"saturation":1}.
Exposure is log2 signal gain, positive brightens. Warmth boosts red and cuts
blue, negative cools. Positive tint cuts green (magenta). Contrast scales
around .45. Saturation 0 is monochrome. Prefer subtle changes, e.g. warmth
.05, saturation 1.1. Revise the entire previous adjustment. Adjustments are
relative to the starting image or a local reference match which you cannot
see. No windows, tracking, keys, external LUTs or log transforms.
For unsupported requests return only {"question":"..."} in the user's language.
Bounds: """ + json.dumps(LIMITS) + looks.PROMPT


def validate(values):
    if not isinstance(values, dict) or set(values) - {"looks"} != set(LIMITS):
        raise ValueError("Expected exposure, warmth, tint, contrast and saturation.")
    for key, (low, high) in LIMITS.items():
        if type(values[key]) not in (int, float) or not low <= values[key] <= high:
            raise ValueError(f"Invalid {key} adjustment.")
    if "looks" in values:
        return dict(values, looks=looks.normalize(values["looks"]))
    return values


def plan(client, request, previous, clarification):
    message = json.dumps(dict(request=request, previous=previous, clarification=clarification))
    raw = client.chat(SKILL, [{"role": "user", "content": message}]).content.strip()
    try:
        result = json.loads(raw.removeprefix("```json").removeprefix("```").removesuffix("```"))
    except ValueError:
        raise ValueError("The model returned an unreadable grade. Try a more specific request.") from None
    if isinstance(result, dict) and set(result) == {"question"} and isinstance(result["question"], str):
        return None, result["question"][:600]
    return validate(result), ""


def bounded(values):
    return {k: round(max(lo, min(hi, values[k])), 4) for k, (lo, hi) in LIMITS.items()}


def combine(base, adjustment, strength):
    base = validate(base)
    adjustment = validate(adjustment)
    if type(strength) is not int or not 0 <= strength <= 100:
        raise ValueError("Invalid grade strength.")
    result = {}
    for key, neutral in NEUTRAL.items():
        value = base[key] * adjustment[key] if neutral else base[key] + adjustment[key]
        result[key] = neutral + (value - neutral) * strength / 100
    result = bounded(result)
    effects = looks.normalize({**base.get("looks", {}), **adjustment.get("looks", {})})
    if effects:
        result["looks"] = {k: dict(p, amount=round(p["amount"] * strength / 100, 4))
                           for k, p in effects.items()}
    return result


def describe(g):
    return [f"Exposure · {g['exposure']:+.3f} stops of signal gain",
            f"Balance · Warmth {g['warmth']:+.3f} · Tint {g['tint']:+.3f}",
            f"Contrast · {g['contrast']:.3f}× around 0.45",
            f"Saturation · {g['saturation']:.3f}×"] + [
                f"{name} · {params['amount']:.0%} · 3D LUT" for name, params in g.get("looks", {}).items()]


def corrections(g):
    validate(g)
    w, t, c = g["warmth"], g["tint"], g["contrast"]
    return [((2 ** g["exposure"],) * 3, 0, 1),
            ((1 + w, 1 - t, 1 - w), 0, 1),
            ((c,) * 3, .45 * (1 - c), 1),
            ((1,) * 3, 0, g["saturation"])]


def cdls(g):
    for i, (slope, offset, saturation) in enumerate(corrections(g), 1):
        yield dict(NodeIndex=i, Slope=" ".join(f"{v:.8f}" for v in slope),
                   Offset=" ".join([f"{offset:.8f}"] * 3), Power="1 1 1", Saturation=float(saturation))


def read_image(path):
    from PIL import Image, ImageOps
    with Image.open(path) as image:
        if image.width * image.height > 80000000:
            raise ValueError("Choose an image under 80 megapixels.")
        image.thumbnail((480, 320))
        return ImageOps.exif_transpose(image).convert("RGB")


def _render(image, grade):
    from PIL import Image
    if grade:
        gain, balance, contrast, sat = corrections(grade)
        channels = []
        for band, scale in zip(image.split(), balance[0]):
            def convert(v):
                x = min(1, v / 255 * gain[0][0])
                x = min(1, x * scale) * contrast[0][0] + contrast[1]
                return round(max(0, min(1, x)) * 255)
            channels.append(band.point([convert(v) for v in range(256)]))
        image = Image.merge("RGB", channels)
        grey = image.convert("L", (.2126, .7152, .0722, 0)).convert("RGB")
        image = Image.blend(grey, image, sat[2])
        if grade.get("looks"):
            from PIL import ImageFilter
            for name, params in grade["looks"].items():
                image = image.filter(ImageFilter.Color3DLUT.generate(17, looks.transform(name, params)))
    return image


def preview(image, grade=None):
    image = _render(image, grade)
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=92)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _samples(image):
    small = image.copy()
    small.thumbnail((128, 96))
    data = small.get_flattened_data() if hasattr(small, "get_flattened_data") else small.getdata()
    samples = sorted((.2126*r + .7152*g + .0722*b, r, g, b) for r, g, b in data)
    # Ignore clipped pixels and letterboxing, then trim luminance tails.
    samples = [s for s in samples if 5 < s[0] < 250]
    n = len(samples)
    if n < 32:
        raise ValueError("Too few usable midtones. Choose a different frame or reference.")
    return samples


def _stats(image):
    samples = _samples(image)
    n = len(samples)
    pixels = samples[n//10:n-n//10]
    mid = mean(p[0] for p in pixels)
    spread = (pixels[-1][0] - pixels[0][0]) / mid
    chroma = mean(max(p[1:]) - min(p[1:]) for p in pixels) / mid
    r, g, b = (mean(p[i] for p in pixels) / mid for i in (1, 2, 3))
    return mid, spread, chroma, (r-b)/2, (r+b)/2-g


def _residual_tones(source, reference):
    """Compare chroma in luminance-ranked bands after the primary match."""
    def bands(image):
        pixels = _samples(image)
        n = len(pixels)
        for lo, hi in ((.05, .3), (.38, .62), (.7, .95)):
            group = pixels[int(n*lo):int(n*hi)]
            yield [mean(p[i]-p[0] for p in group)/255 for i in (1, 2, 3)]

    settings = {"amount": .8, "blend": .15}
    for key, a, b in zip(("shadow", "mid", "high"), bands(source), bands(reference)):
        delta = [y-x for x, y in zip(a, b)]
        hue = colorsys.rgb_to_hsv(*(v-min(delta) for v in delta))[0]
        settings[key+" hue"] = round(hue*360)
        settings[key+" chroma"] = round(min(.24, (max(delta)-min(delta))*1.6), 3)
    return settings


def match(source, reference, tonal=False):
    """A conservative display-space starting look, not scene or camera calibration."""
    y, spread, chroma, w, t = _stats(source)
    ry, rs, rc, rw, rt = _stats(reference)
    contrast = max(.75, min(1.3, rs / spread)) if spread > .08 else 1
    target = (ry - .45 * 255 * (1 - contrast)) / contrast
    values = bounded(dict(exposure=math.log2(max(1, target) / y), warmth=(rw-w)*.65,
                          tint=(rt-t)*.55, contrast=contrast,
                          saturation=min(1.4, rc/chroma) if chroma > .04 else 1))
    if tonal:
        tones = _residual_tones(_render(source, values), reference)
        values["looks"] = looks.normalize({"Split tone": tones})
    return values

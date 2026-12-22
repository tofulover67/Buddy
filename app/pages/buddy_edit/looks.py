"""Bounded display-referred looks shared by previews and Resolve .cube files."""
import colorsys
import hashlib
import json
from pathlib import Path

# Default, min and max for each control. One independent serial node per module.
CONTROLS = {
    "Tone curve": {"amount": (.7, 0, 1), "blacks": (.035, -.12, .15),
                   "shadows": (.04, -.25, .25), "midtones": (0, -.2, .2),
                   "highlights": (-.04, -.25, .25), "whites": (-.03, -.15, .12)},
    "Bleach bypass": {"amount": (.65, 0, 1), "silver": (.75, 0, 1)},
    "Hue selection": {"amount": (1, 0, 1), "hue": (120, 0, 360), "width": (55, 10, 180),
                      "rotate": (-15, -90, 90), "saturation": (.75, 0, 2), "lightness": (0, -.25, .25)},
    "Split tone": {"amount": (.65, 0, 1), "shadow hue": (195, 0, 360), "shadow chroma": (.14, 0, .5),
                   "mid hue": (30, 0, 360), "mid chroma": (0, 0, .5),
                   "high hue": (38, 0, 360), "high chroma": (.12, 0, .5),
                   "pivot": (.5, .25, .75), "blend": (.5, 0, 1)},
}
DEFAULTS = {name: {key: bound[0] for key, bound in controls.items()} for name, controls in CONTROLS.items()}
PROMPT = """
Optional additional field "looks" is an object. Include only requested looks
by exact name. Each entry contains numeric parameters. Missing parameters use
defaults. Each [default,min,max] below is inclusive. All work on SDR RGB.
Tone curve offsets move black, shadow, midtone, highlight and white regions.
Bleach bypass adds a high-contrast monochrome overlay, silver controls
desaturation. Do not double up by boosting global contrast unless requested.
Hue selection rotates and adjusts a single feathered hue range. Hue in
degrees: red 0, orange 30, yellow 60, green 120, cyan 180, blue 240, purple
280. Split tone is three-way toning. Higher blend increases overlap.
Example extra field: "looks":{"Bleach bypass":{"amount":0.4},"Split tone":
{"shadow hue":210,"high hue":35,"amount":0.5}}. Keep prior looks unless
asked to remove them. No automatic skin detection, spatial or temporal effects.
""" + json.dumps(CONTROLS)


def normalize(spec):
    if not isinstance(spec, dict) or not spec.keys() <= CONTROLS.keys():
        raise ValueError("Unsupported look.")
    result = {}
    for name, controls in CONTROLS.items():
        if name not in spec:
            continue
        overrides = spec[name]
        if not isinstance(overrides, dict) or not overrides.keys() <= controls.keys():
            raise ValueError(f"Unknown {name} control.")
        result[name] = {**DEFAULTS[name], **overrides}
        for key, value in result[name].items():
            _, low, high = controls[key]
            if type(value) not in (float, int) or not low <= value <= high:
                raise ValueError(f"Invalid {name} {key}.")
    return result


def _clip(v):
    return min(1., max(0., v))


def _luma(r, g, b):
    return .2126*r + .7152*g + .0722*b


def _tint(hue, chroma):
    rgb = colorsys.hsv_to_rgb(hue / 360, 1, 1)
    y = _luma(*rgb)
    return tuple((v-y)*chroma for v in rgb)


def transform(name, settings):
    """Compile one effect to a pixel function. Split tone preserves luma before gamut clipping."""
    p = normalize({name: settings})[name]
    if name == "Split tone":
        tints = [_tint(p[k+" hue"], p[k+" chroma"]) for k in ("shadow", "mid", "high")]

    def pixel(r, g, b):
        rgb = (r, g, b)
        y = _luma(r, g, b)
        if name == "Bleach bypass":
            # Overlay a monochrome silver image, then attenuate residual chroma.
            lum = 2*y*y if y < .5 else 1-2*(1-y)**2
            changed = [lum + (v-y)*(1-p["silver"]) for v in rgb]
        elif name == "Split tone":
            x = (y-p["pivot"]) / (p["pivot"] if y < p["pivot"] else 1-p["pivot"])
            mid = (1-abs(x)) * (1-p["blend"])
            weights = ((1-mid)*(1-x)/2, mid, (1-mid)*(1+x)/2)
            changed = [v + 4*y*(1-y)*sum(w*t[i] for w, t in zip(weights, tints))
                       for i, v in enumerate(rgb)]
        elif name == "Tone curve":
            # Quartic Bernstein weights give a smooth continuous curve.
            z = 1-y
            delta = (p["blacks"]*z**4 + 4*p["shadows"]*y*z**3 + 6*p["midtones"]*y*y*z*z
                     + 4*p["highlights"]*z*y**3 + p["whites"]*y**4)
            changed = [v+delta for v in rgb]
        else:
            h, light, sat = colorsys.rgb_to_hls(r, g, b)
            distance = abs((h*360 - p["hue"] + 180) % 360 - 180)
            u = _clip(1-distance/p["width"])
            weight = u*u*(3-2*u) * min(1, (max(rgb)-min(rgb))*12)
            changed = colorsys.hls_to_rgb((h+weight*p["rotate"]/360) % 1,
                                          _clip(light+weight*p["lightness"]),
                                          _clip(sat*(1+weight*(p["saturation"]-1))))
        return tuple(_clip(v+p["amount"]*(new-v)) for v, new in zip(rgb, changed))
    return pixel


def cube(name, settings, size=33):
    pixel = transform(name, settings)
    axis = [i/(size-1) for i in range(size)]
    lines = [f"LUT_3D_SIZE {size}"]
    for b in axis:
        for g in axis:
            for r in axis:
                lines.append("%.7f %.7f %.7f" % pixel(r, g, b))
    return ("\n".join(lines)+"\n").encode("ascii")


def save(folder, spec):
    """Stable, content-specific names. Older grades keep their own files."""
    paths = []
    for name, settings in normalize(spec).items():
        data = cube(name, settings)
        suffix = hashlib.sha256(data).hexdigest()[:16]
        path = Path(folder) / f"Buddy_{name.replace(' ', '_')}_{suffix}.cube"
        try:
            with path.open("xb") as out:
                out.write(data)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ValueError("An existing LUT differs. Choose another folder.")
        paths.append(str(path))
    return paths

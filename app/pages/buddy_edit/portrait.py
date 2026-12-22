"""A native Fusion vector bust. The planner selects timing, palette and motion.
All geometry and Fusion connections are authored here, never by the model.
"""
import tempfile
from pathlib import Path

from core import fusion_comp as fc
from pages.svg_importer.engine import make_converter, parse_path_d, subpath_to_polyline_lua
from .skills import validate


def oval(x, y, w, h):
    return f"M{x-w} {y} a{w} {h} 0 1 0 {2*w} 0 a{w} {h} 0 1 0 {-2*w} 0Z"


def composition(step, frame, length):
    validate([step])
    if step["kind"] != "portrait" or not 0 <= step["start"] < step["end"] < length:
        raise ValueError("The portrait must fit within the composition.")
    fw, fh = frame
    scale = min(fw, fh)/1080
    point, vector = make_converter(0, 0, 1080, 1080, fw, fh, scale)
    tools = []
    ink, hair, skin, shadow, gold = "#222039", "#383050", "#DE804E", "#AE4E39", "#FFC559"
    paper = "#FFF6DF"

    def layer(base, name, color, shapes, col, row):
        # Link same-colour contours as masks, with the paint above its Merge.
        x, y = col*175, row*78
        mask = None
        for i, sp in enumerate(parse_path_d(shapes)):
            line = subpath_to_polyline_lua(sp, point, vector, force_closed=True)
            attrs = [fc.input_("Polyline", fc.Lua(line))]
            if mask:
                attrs.append(fc.mask(mask))
            mask = f"{name}Shape{i+1}"
            tools.append(fc.block(mask, "PolylineMask", attrs, (x, y-156-i*78)))
        if not mask:
            raise ValueError(f"Missing contour for {name}.")
        paint = name+"Fill"
        tools.append(fc.solid(paint, color, frame, length, (x, y-78), [fc.mask(mask)]))
        if not base:
            return paint
        tools.append(fc.merge(name, base, paint, (x, y)))
        return name

    def key(t):
        return step["start"] + round(t*(step["end"]-step["start"])/120)

    def curve(name, points):
        # Horizontal Bezier tangents at the poses, in absolute comp coordinates.
        pts = sorted({key(t): v for t, v in points}.items())
        lines = []
        for i, (t, v) in enumerate(pts):
            handles = []
            if i:
                handles.append(f"LH = {{ {t-(t-pts[i-1][0])/3:.7f}, {v:.8f} }}")
            if i+1 < len(pts):
                handles.append(f"RH = {{ {t+(pts[i+1][0]-t)/3:.7f}, {v:.8f} }}")
            lines.append(f"[{t}] = {{ {v:.8f}, " + ", ".join(handles) + " },")
        tools.append(f"{name} = BezierSpline {{ NameSet = true, KeyFrames = {{ " +
                     " ".join(lines) + " } },")
        return name

    def motion(name, poses):
        path = name+"Path"
        xs = curve(path+"X", [(t, .5+x*scale/fw) for t, x, y in poses])
        ys = curve(path+"Y", [(t, .5-y*scale/fh) for t, x, y in poses])
        tools.append(fc.block(path, "XYPath", [fc.wired("X", xs), fc.wired("Y", ys)], (0, -99)))
        return fc.wired("Center", path)

    # Jacket, contrasting lapels and a ribbed crew neck.
    tools.append(fc.solid("Backdrop", step["backdrop"], frame, length, (0, 0)))
    body = layer("Backdrop", "Sun", "#F5C066", oval(540, 525, 437, 437), 1, 0)
    body = layer(body, "Jacket", step["shirt"],
                 "M95 1180 C132 858 197 807 363 759 L469 713 H611 L717 759 C883 807 948 858 985 1180Z", 2, 0)
    body = layer(body, "Seams", "#19294470",
                 "M168 1110 Q234 937 297 903 L243 1110Z M912 1110 Q846 937 783 903 L837 1110Z "
                 "M341 791 L480 1090 H600 L739 791 L618 718 H462Z", 3, 0)
    body = layer(body, "Tee", paper, "M395 756 Q540 677 685 756 L613 1140 H467Z", 4, 0)
    body = layer(body, "Collar", "#FFFFFF44",
                 "M430 694 L339 742 L305 859 L375 845 L329 897 L477 1100Z "
                 "M650 694 L741 742 L775 859 L705 845 L751 897 L603 1100Z", 5, 0)
    body = layer(body, "Neck", skin, "M463 549 H617 L633 751 C627 844 453 844 447 751Z", 6, 0)
    body = layer(body, "ChinShadow", shadow, "M463 558 H617 L627 679 Q531 772 456 697Z", 7, 0)
    body = layer(body, "Neckline", "#E56541", "M435 745 C444 851 636 851 645 745 L651 765 C639 872 441 872 429 765Z", 8, 0)

    # A compact silhouette behind the independently moving features.
    head = layer(None, "Bun", ink, "M533 193 C447 149 498 45 568 59 C607 9 717 52 707 111 "
                 "C779 169 697 243 622 227Z", 0, -10)
    head = layer(head, "BunLight", hair, "M566 91 Q655 33 680 133 Q633 77 566 91Z", 1, -10)
    head = layer(head, "Ribbon", "#E95B3F", "M513 169 Q612 124 700 205 L672 255 L494 205Z", 2, -10)
    head = layer(head, "Hair", ink, "M346 493 C241 362 293 156 504 154 C709 114 822 278 733 489 "
                 "L691 555 H390Z", 3, -10)
    head = layer(head, "Ears", skin, oval(353, 472, 48, 60)+oval(727, 472, 48, 60), 4, -10)
    head = layer(head, "EarDetail", shadow, oval(348, 473, 21, 29)+oval(732, 473, 21, 29), 5, -10)
    head = layer(head, "Earrings", gold, oval(340, 527, 17, 22)+oval(740, 527, 17, 22), 6, -10)
    head = layer(head, "Face", skin, "M357 391 C362 175 718 175 723 391 L709 509 "
                 "C700 604 601 674 540 674 C479 674 380 604 371 509Z", 7, -10)
    head = layer(head, "Hairline", ink, "M350 435 Q296 257 455 202 Q684 101 728 331 L721 436 "
                 "Q707 332 615 282 C585 363 406 363 379 319Z", 8, -10)
    head = layer(head, "Curl", hair, "M334 295 Q386 165 554 206 Q426 204 334 295Z "
                 "M403 306 Q521 297 571 232 Q550 307 403 306Z", 9, -10)

    face = layer(None, "Cheeks", "#D75644", oval(437, 511, 36, 16)+oval(643, 511, 36, 16), 0, -20)
    face = layer(face, "Brows", ink, "M406 408 Q431 370 491 393 Q504 398 493 410 Q445 400 410 418Z "
                 "M674 408 Q649 370 589 393 Q576 398 587 410 Q635 400 670 418Z", 1, -20)
    face = layer(face, "Nose", shadow, "M540 449 L514 521 Q527 539 557 525 L540 516Z", 2, -20)
    face = layer(face, "Smile", "#782F37", "M484 561 Q541 593 596 557 C583 614 500 612 484 561Z", 3, -20)
    face = layer(face, "LowerLip", "#F89872", "M511 609 Q535 614 565 606 Q544 629 511 609Z", 4, -20)
    face = layer(face, "Lids", ink, "M419 449 Q456 476 491 449 Q461 495 419 449Z "
                 "M589 449 Q626 476 661 449 Q631 495 589 449Z", 5, -20)

    # The eyes lead each turn. The head follows with a small tilt and settles.
    whites = layer(None, "Whites", paper, oval(455, 454, 40, 32)+oval(625, 454, 40, 32), 0, -29)
    eyes = layer(None, "Pupils", ink, oval(455, 454, 17, 23)+oval(625, 454, 17, 23), 1, -36)
    eyes = layer(eyes, "Catchlights", "#FFFFFF", oval(461, 446, 5, 5)+oval(631, 446, 5, 5), 2, -36)
    direction = -1 if step["first"] == "left" else 1
    amplitude = step["turn"]*direction
    gaze = [(0, 0, 0), (9, 0, 0), (14, 19, -2), (41, 19, -2), (48, -19, 2),
            (82, -19, 2), (89, 0, 0), (120, 0, 0)]
    tools.append(fc.merge("Gaze", whites, eyes, (875, -2262),
                          [motion("Gaze", [(t, x*direction, y) for t, x, y in gaze])]))
    blink = curve("Blink", [(0, 1), (41, 1), (44, 0), (46, 0), (49, 1),
                            (85, 1), (88, 0), (90, 0), (94, 1), (120, 1)])
    tools.append(fc.merge("Eyes", face, "Gaze", (1050, -1560), [fc.wired("Blend", blink)]))
    poses = [(0, 0, 0), (12, 0, 0), (28, 1, -6), (38, .94, -3), (43, .94, -3),
             (52, 0, 7), (64, -1, -5), (78, -.95, 0), (87, -.95, 0),
             (104, .05, 2), (114, 0, 0), (120, 0, 0)]
    tools.append(fc.merge("FaceTurn", head, "Eyes", (1750, -780),
                          [motion("Features", [(t, v*amplitude*52, y*.4) for t, v, y in poses])]))
    tilt = curve("HeadTilt", [(t, -v*amplitude*6) for t, v, _ in poses])
    tools.append(fc.merge("HeadTurn", body, "FaceTurn", (1925, 0),
                          [motion("Head", [(t, v*amplitude*39, y) for t, v, y in poses]),
                           fc.wired("Angle", tilt)]))
    tools.append(fc.media_out("HeadTurn", (2100, 0)))
    return fc.composition(tools, length, {"BuddyPortrait": "1"})


def apply(controller, comp, step):
    """Import only on a blank timeline comp. Never delete an existing comp."""
    item = controller.current_project().GetCurrentTimeline().GetCurrentVideoItem()
    if item is None or int(item.GetFusionCompCount() or 0) != 1:
        raise ValueError("Use a clip with a single blank Fusion composition.")
    attrs = comp.GetAttrs()
    if attrs["COMPN_RenderStart"] != 0 or len(comp.GetToolList(False) or {}) != 1:
        raise ValueError("Start with an empty Fusion composition containing only MediaOut at frame zero.")
    frame = tuple(int(comp.GetPrefs("Comp.FrameFormat."+dim)) for dim in ("Width", "Height"))
    text = composition(step, frame, int(attrs["COMPN_RenderEnd"])+1)
    with tempfile.TemporaryDirectory(prefix="buddy-portrait-") as folder:
        path = Path(folder)/"Portrait.comp"
        path.write_text(text, encoding="utf-8")
        if not item.ImportFusionComp(str(path)):
            raise RuntimeError("Resolve declined the portrait composition.")
    names = item.GetFusionCompNameList() or []
    if len(names) > 1:
        item.LoadFusionCompByName(names[-1])
    loaded = item.GetFusionCompByIndex(len(names))
    if loaded is None or loaded.FindTool("HeadTurn") is None or loaded.FindTool("Gaze") is None:
        raise RuntimeError("Check the imported composition in Fusion. The head rig could not be verified.")

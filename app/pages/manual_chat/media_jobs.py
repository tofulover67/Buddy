"""Reviewed media jobs. Only the review card holds file and clip identities."""
import os

from . import actions


def _file(path):
    stat = os.stat(path)
    return path, stat.st_size, stat.st_mtime_ns


def relink_plan(controller, folder, cancelled):
    from pages.media_relink import relink_engine as engine, relink_rows as rows, resolve_ext as media
    entries = media.scan_current_bin(controller)
    scanned, _ = rows.make_rows(entries, media.get_clip_file_path, media.clip_name, get_id=media.clip_id)
    missing = [r for r in scanned if r["uid"] and r["status"] == rows.MatchStatus.NOT_FOUND]
    if not missing:
        raise ValueError("No offline files in the current bin.")
    wanted = engine.wanted_names(r["old_path"] for r in missing)
    index = engine.build_file_index(folder, should_stop=cancelled, wanted=wanted)
    _, ambiguous = rows.apply_search(missing, index, rows.MODE_FIX)
    # Bracketed image sequences need the dedicated reviewer's sequence checks.
    matches = [r for r in rows.matched_rows(missing) if os.path.isfile(r["resolved"])]
    if not matches:
        raise ValueError("No unique file matches. Choose another folder or review matches in Media Relink.")
    if len(matches) > 100:
        raise ValueError("Review at most 100 files at a time. Choose a smaller bin.")
    for row in matches:
        row.pop("clip", None)
    labels = [f"{r['old_path']} → {r['resolved']}" for r in matches]
    return dict(name=f"{len(matches)} matched · {ambiguous} ambiguous skipped\n" + "\n".join(labels),
                rows=matches, files=[_file(r["resolved"]) for r in matches])


def relink(controller, snapshot):
    from pages.media_relink import relink_engine as engine, relink_rows as rows, resolve_ext as media
    plan = snapshot["Files"]
    clips = {media.clip_id(c): c for c, _ in media.scan_current_bin(controller)}
    todo = [dict(row) for row in plan["rows"]]
    for row, expected in zip(todo, plan["files"]):
        clip = clips.get(row["uid"])
        if (clip is None or media.get_clip_file_path(clip) != row["old_path"]
                or engine.media_exists(row["old_path"]) or _file(row["resolved"]) != expected):
            raise ValueError("Media changed since review. Scan again.")
        row["clip"] = clip
    done, _, failed = rows.relink(todo, media.replace_clip)
    actual = media.current_paths(controller, [r["uid"] for r in todo])
    unchanged = rows.confirm(todo, actual)
    return f"Relinked {done - unchanged} · Failed {failed + unchanged}"


def selected(timeline, kind):
    from pages.text_animator.motion_resolve import selected_items
    items = [item for item, track in selected_items(timeline) if track == kind]
    if len(items) != 1:
        raise ValueError(f"Select one {kind} clip on the timeline first.")
    item = items[0]
    track, index = item.GetTrackTypeAndIndex()
    if track != kind or timeline.GetIsTrackLocked(kind, index):
        raise ValueError("Check the selection and track lock.")
    identity = actions._identity(item)
    if not identity["id"]:
        raise ValueError("Cannot identify the selected clip.")
    identity.update(track=index, start=item.GetStart(), end=item.GetEnd())
    return item, identity


def animation_clip(timeline):
    from pages.text_animator import motion_resolve as motion
    item, identity = selected(timeline, "video")
    if motion.classify(item, "video") not in (motion.VIDEO, motion.IMAGE) or item.GetFusionCompCount() != 0:
        raise ValueError("Choose footage or a still with no Fusion composition. Existing work was left alone.")
    return item, identity


def animate(controller, options, snapshot):
    from pages.text_animator import motion, motion_resolve as engine
    timeline = actions._require_timeline(controller)
    item, identity = animation_clip(timeline)
    if identity != snapshot["Clip"]:
        raise ValueError("The selected clip changed.")
    preset = next(p for p in motion.load() if p["id"] == options["preset"])
    fps = float(timeline.GetSetting("timelineFrameRate"))
    way = options["way"]

    def plan(frames, ratio, at):
        return motion.plan(preset, frames, fps * ratio, way=way, at=at)

    engine.apply(item, preset["id"], plan, int(item.GetDuration()), options=dict(way=way), fresh_only=True)
    return f"Added {preset['label']} to {identity['name']}."


def beat_plan(controller, timeline, options, cancelled):
    from pages.audio_assistant import beats, resolve_ext
    from pages.audio_assistant.peaks import decode_range
    item, identity = selected(timeline, "audio")
    fps = float(timeline.GetSetting("timelineFrameRate"))
    clip = resolve_ext._clip(item, fps, {})
    path = ((clip or {}).get("media") or {}).get("path")
    if not path:
        raise ValueError("Select an audio clip with a local source file.")
    duration = (clip["end"] - clip["start"]) / fps
    if not 0 < duration <= 600:
        raise ValueError("Choose up to ten minutes of audio.")
    start = clip["offset"]
    samples, error = decode_range(path, start, start + duration, cancelled=cancelled, channels=clip.get("channels"))
    if error or cancelled():
        raise ValueError(error or "Stopped.")
    found = beats.find(*samples)
    if not found:
        raise ValueError("No steady beat found.")
    positions = [clip["start"] - timeline.GetStartFrame() + round(sec * fps)
                 for i, sec in enumerate(found["beats"]) if 0 <= sec < duration
                 and (options["every"] == "beat" or i in found["bars"])]
    return dict(name=f"{found['bpm']:g} BPM", frames=positions, file=_file(path), identity=identity)


def markers(timeline, frames):
    used = {int(f) for f in (timeline.GetMarkers() or {})}
    free = sorted(set(frames) - used)
    if not 1 <= len(free) <= 2000:
        raise ValueError("Choose a range with 1 to 2,000 free marker positions.")
    return dict(name=f"{len(free)} · Frames {free[0]}–{free[-1]}", frames=free)


def targets(controller, timeline, card, snapshot):
    key, o = card.request.key, card.options
    if key == "animate":
        snapshot["Clip"] = animation_clip(timeline)[1]
    if key == "beats":
        plan = card.target.get("Tempo") or beat_plan(controller, timeline, o, card.cancel.is_set)
        _, identity = selected(timeline, "audio")
        if identity != plan["identity"] or _file(plan["file"][0]) != plan["file"]:
            raise ValueError("The audio source changed.")
        snapshot["Clip"] = identity
        snapshot["Tempo"] = plan
        snapshot["Markers"] = markers(timeline, plan["frames"])
    if key == "grid":
        fps = float(timeline.GetSetting("timelineFrameRate"))
        start = int(timeline.GetStartFrame())
        end = int(timeline.GetEndFrame()) - start
        positions = (round(i * fps * 60 / o["bpm"]) for i in range(o["count"]))
        snapshot["Markers"] = markers(timeline, (f for f in positions if f < end))


def add_markers(controller, options, snapshot):
    from pages.audio_assistant.resolve_ext import add_beat_markers
    marks = [dict(frame=f, color=options["color"], name="Bar" if options.get("every") == "bar" else "Beat")
             for f in snapshot["Markers"]["frames"]]
    added = add_beat_markers(controller, marks)
    return f"Added {len(added)} of {len(marks)} markers."

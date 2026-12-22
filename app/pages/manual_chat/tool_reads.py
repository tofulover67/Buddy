"""Bounded, read-only views for the agent. Never send raw scans or file locations."""


def run(key, o, controller):
    if key in ("harmony", "contrast"):
        from pages.color_palette import color_engine as ce
        if key == "harmony":
            return ce.generate_color_harmony(o["base"], o["rule"], count=o["count"])
        return dict(wcag=round(ce.wcag_contrast_ratio(o["text"], o["background"]), 2),
                    apca=round(ce.apca_contrast(o["text"], o["background"]), 2))
    if key == "audit":
        from pages.audit import checks, resolve_ext
        report = checks.run(resolve_ext.scan(controller))
        return dict(counts=report["counts"], skipped=report["skipped"], issues=[
            dict(title=g["title"], count=g["count"], severity=g["severity"],
                 examples=[{k: r[k] for k in ("tc", "where", "severity")} for r in g["rows"][:6]])
            for g in report["groups"]])
    if key == "chapters":
        from pages.youtube_chapters import chapters, resolve_ext
        markers, fps, length, _ = resolve_ext.read_current(controller)
        book = chapters.build(markers, fps, o.get("color") or chapters.ALL, length)
        return dict(text=book["text"], warnings=book["warnings"], skipped=len(book["skipped"]))
    if key == "offline":
        from pages.media_relink import resolve_ext as media, relink_rows
        entries = media.SCANS[o["scope_name"]](controller)
        rows, skipped = relink_rows.make_rows(entries, media.get_clip_file_path, media.clip_name, get_id=media.clip_id)
        missing = [r["name"] for r in rows if r["status"] == relink_rows.MatchStatus.NOT_FOUND]
        return dict(counts=relink_rows.counts(rows), skipped=skipped, offline=missing[:100])
    if key == "animation_selection":
        from pages.text_animator import motion_resolve
        return motion_resolve.summary(controller)
    if key in ("audio_tracks", "music_cues"):
        from pages.audio_assistant import resolve_ext
        data, _ = resolve_ext.read_timeline(controller, {})
        if key == "music_cues":
            return dict(fps=data["fps"], start=data["start"], end=data["video_end"], cuts=data["cuts"][:500],
                        beats=[m["frame"] for m in data["markers"] if m["beat"]][:500])
        return dict(fps=data["fps"], tracks=[
            dict(index=t["index"], kind=t["kind"], locked=t["locked"], enabled=t["enabled"],
                 count=len(t["clips"]), clips=[(c["start"], c["end"]) for c in t["clips"][:40]])
            for t in data["tracks"][:60]])
    if key == "dailies":
        from pages.dailies import resolve_ext
        data = resolve_ext.scan_rows(controller)
        rows = [data["clips"][uid] for uid in data["current_ids"][:80]]
        return dict(count=len(data["current_ids"]), shots=[
            dict(name=r["name"], duration=r["duration"], type=r["type"],
                 slate=[r["metadata"].get(k) for k in ("Scene", "Shot", "Take")]) for r in rows])
    if key == "podcast_sources":
        from pages.podcast.sync.resolve_ext import media_clips, _wrapped
        # read_here would create a temporary timeline. Only enumerate sources.
        clips, _, _ = media_clips(_wrapped(controller), o["source"])
        return dict(count=len(clips), types=[c.GetClipProperty("Type") for c in clips[:100]])
    raise ValueError("No reader for this operation.")

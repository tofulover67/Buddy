"""Explicit adapters for operations outside Buddy's Automation catalog."""


def run_resolve(controller, key, o, draft, target):
    """Called on a ResolveWorker after the live target is verified."""
    from . import media_jobs
    if key == "animate":
        return media_jobs.animate(controller, o, target)
    if key == "relink":
        return media_jobs.relink(controller, target)
    if key in ("beats", "grid"):
        return media_jobs.add_markers(controller, o, target)
    if key == "import_asset":
        from pages.asset_manager.resolve_ext import import_selection
        return f"Imported {import_selection(controller, o['files'], [])} asset(s)."
    if key == "shorts":
        from pages.podcast.shorts.resolve_ext import build
        result = build(controller, target["Selection"]["clips"], target["Timeline"]["id"],
                       o.get("name", ""), o["format"], o["separate"], open_new=False)
        return "\n".join([t["name"] for t in result["made"]] + result["warnings"])
    if key == "images":
        from pages.image_importer.resolve_ext import import_here
        result = import_here(controller, o["files"], o["bin_name"])
        if result["error"]:
            raise ValueError(result["error"])
        return f"Imported {result['count']} image(s)."
    if key == "stills":
        from pages.stills_exporter.resolve_ext import grab_stills_for_color
        grabs = grab_stills_for_color(controller, o["color"])
        return f"Grabbed {len(grabs)} still(s) in the Gallery."
    if key == "counter":
        from pages.data_graphics import place
        spec = dict(o)
        spec["from"], spec["to"] = spec.pop("start"), spec.pop("end")
        result = place.counter(controller, spec, replace=False)
    elif key == "graph":
        from pages.data_graphics import place
        result = place.bars(controller, o, replace=False)
    elif key == "design":
        from pages.design import place
        layers = []
        for spec in o["layers"]:
            row = dict(spec)
            color = row.pop("color")
            row.update(colour=color, fill={"type": "solid", "colour": color})
            layers.append(row)
        result = place.add(controller, dict(layers=layers, seconds=o["seconds"]), replace=False)
    elif key == "place_design":
        from pages.design import place as design
        from pages.interactions import place as interactions
        from pages.panels import place as panels
        place = {"design": design, "interactions": interactions, "panels": panels}[o["tab"]]
        result = place.add(controller, draft, replace=False)
    else:
        raise ValueError("Unavailable operation.")
    return f"Added a new clip on V{result['track']} at frame {result['start']}."


def run_local(page, key, o):
    if key == "pet":
        page.show(o["visible"])
        return "Shown." if o["visible"] else "Hidden."
    if key == "progress":
        s = page.ach.summary()
        return f"{s['unlocked']} / {s['total']} · {s['points']} points"
    if key == "save_workflow":
        return save_workflow(page, o)
    if key == "palette":
        from pages.color_palette import view
        name = o["name"].strip()
        error = view.check_new_name(page.data_mgr.palettes, name)
        if error:
            raise ValueError(error)
        page.on_new_palette({"name": name})
        for code in o["colors"]:
            page.on_add_color({"name": name, "hex": code})
        return f"Saved {name} · " + "  ".join(page.data_mgr.palettes[name])
    if key == "assets":
        from pages.asset_manager.library_view import matching
        hits = matching(page.library.assets.values(), search=o["query"])
        return f"Matches · {len(hits)}\n" + "\n".join(a["name"] for a in hits[:100])
    if key == "add_assets":
        if page._needs_project():
            raise ValueError("Choose an asset project first.")
        before = len(page.library.assets)
        page.on_add_files(None)
        return f"New assets · {len(page.library.assets) - before}"
    if key == "tracking":
        action = o["action"]
        if action == "start":
            if not page.engine.manual_mode:
                raise ValueError("Automatic tracking is enabled.")
            page.on_start(None)
        elif action == "stop":
            page.on_stop(None)
        else:
            page.on_pause(dict(paused=action == "pause"))
        return f"Time Tracker · {page.engine.current_state}"
    if key in ("countdown", "timer"):
        if key == "countdown":
            if page.ends_at is not None or page.left_ms:
                raise ValueError("A countdown already exists. Reset it first.")
            page.on_countdown(dict(action="start", ms=o["seconds"] * 1000))
        else:
            if o["action"] == "resume" and not page.left_ms:
                raise ValueError("There is no paused countdown.")
            page.on_countdown(dict(action="start" if o["action"] == "resume" else o["action"]))
        return "Counting down." if page.ends_at else ("Paused." if page.left_ms else "Reset.")
    raise ValueError("Unavailable operation.")


def run_interactive(host, page, key, o):
    """Actions with a visual result keep their real controls beside the chat."""
    if key == "podcast_analysis":
        page.show_tab("switch")
    host.show_with_chat(page.tool_id)
    if key == "show_web":
        return "Web is open. Enter a destination in the address bar."
    if key == "footage":
        page.search_from_chat(o["query"])
    elif key == "source_art":
        if page._busy or page.files[o["kind"]]:
            raise ValueError("Finish the existing import queue first.")
        page.on_kind(o)
        page.on_add_files(None)
        if not page.files[o["kind"]]:
            return "Cancelled."
        page.on_convert(None)
    elif key == "cutout":
        if page.doc or page.busy or page.run is not None:
            raise ValueError("Finish the current image first.")
        page.on_tab({"id": "cutout"})
        page.on_open_file()
    elif key == "podcast_analysis":
        page.pages["switch"].on_analyse()
    elif key == "search_room":
        if not page.rooms.get(page.room_id):
            raise ValueError("Select a room first.")
        page.on_open_search()
        page.on_search(o)
    elif key == "game":
        page.on_tab({"tab": o["game"]})
        page.web_ready()
    else:
        raise ValueError("Unavailable operation.")
    return "See the live tool for progress and results."


def save_workflow(page, options):
    from pages.automation import steps
    from . import operations as ops
    catalog = page.catalog()
    live = ops.catalog_for(page.host)
    name = steps.unique_name(options["name"].strip()[:75], [a["name"] for a in page.automations()])
    plan = dict(id=steps.new_id(), name=name, steps=[], last=None)
    for row in options["steps"]:
        key = row["operation"]
        req = ops.validate(live, key, row["options"])
        op = live[key]
        if op.mode != "automation":
            raise ValueError("Choose only automation operations.")
        spec = catalog[(op.tool, key)]
        step = steps.new_step(op.tool, spec)
        values = {**req.options, **ops.LOCKED.get(key, {})}
        step["options"] = steps.clean_options(spec, values)
        if any(step["options"].get(k) != v for k, v in values.items()):
            raise ValueError("Check the step options.")
        step["ask"] = [o["key"] for o in spec["options"] if o["kind"] == "folder"]
        plan["steps"].append(step)
    problems = steps.problems(plan, catalog)
    if problems:
        raise ValueError(problems[0])
    page.automations().append(plan)
    page._save()
    page._push()
    return f"Saved {name}."

"""Local jobs requested by Ask Buddy. No worker can invoke page callbacks."""
from copy import deepcopy
from dataclasses import dataclass, field
import json
from pathlib import Path
from threading import Event

from PySide6.QtWidgets import QFileDialog

from core.i18n import tr
from core.resolve_worker import ResolveWorker
from pages.automation import steps
from pages.automation.runner import AutomationRun
from . import actions, media_jobs, operations as ops


@dataclass
class Card:
    serial: int
    request: ops.Request
    op: ops.Operation
    stage: str = "preview"
    details: list = field(default_factory=list)
    note: str = ""
    target: dict = field(default_factory=dict)
    options: dict = field(default_factory=dict)
    draft: dict = field(default_factory=dict)
    cancel: Event = field(default_factory=Event)


def target(controller, card):
    """Capture and compare the scope actually used, including playhead/bin."""
    project = actions._require_project(controller)
    snapshot = {"Project": actions._identity(project)}
    if card.op.scope == "bin":
        folder = actions._require_pool(controller).GetCurrentFolder()
        snapshot["Bin"] = actions._identity(folder)
    if card.request.key == "relink":
        snapshot["Files"] = media_jobs.relink_plan(controller, card.options["folder"], card.cancel.is_set)
    if card.request.key in ("images", "import_asset"):
        files = [media_jobs._file(p) for p in card.options["files"]]
        snapshot["Files"] = dict(name=str(len(files)), files=files)
    if card.op.scope in ("timeline", "playhead"):
        timeline = actions._require_timeline(controller)
        snapshot["Timeline"] = actions._identity(timeline)
        media_jobs.targets(controller, timeline, card, snapshot)
        if card.op.scope == "playhead":
            snapshot["Playhead"] = dict(name=timeline.GetCurrentTimecode())
        if card.request.key == "shorts":
            from pages.podcast.shorts.resolve_ext import read
            clips = read(controller)["selection"]
            if not clips:
                raise ValueError("Select clips for a short first.")
            snapshot["Selection"] = dict(name=", ".join(c["name"] for c in clips), clips=clips)
        if card.request.key == "stills":
            frames = sorted(str(frame) for frame, m in (timeline.GetMarkers() or {}).items()
                            if m.get("color") == card.options["color"])
            if not frames:
                raise ValueError("No matching markers.")
            snapshot["Markers"] = dict(name=str(len(frames)), frames=frames)
    if any(not item["name"] for item in snapshot.values()):
        raise ValueError("Cannot verify the current target.")
    return snapshot


def describe(options):
    def show(value):
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    lines = []
    for key, value in options.items():
        if key == "way":
            lines.append({"in": "Entrance", "out": "Exit", "both": "Entrance and exit"}[value])
        elif key == "rows":
            lines.extend(f"{row['label']} · {row['value']}" for row in value)
        elif key in ("steps", "files", "layers"):
            for i, item in enumerate(value, 1):
                if key == "steps":
                    item = item["operation"] + " · " + ", ".join(describe(item["options"]))
                lines.append(f"{i}. {show(item)}")
        elif value != "":
            label = key.replace("_", " ").capitalize()
            lines.append(f"{label} · {show(value)}")
    return lines


def prepare(card, page, parent):
    """Choose files locally and expand defaults before displaying Run."""
    key, options = card.request.key, dict(card.request.options)
    if card.op.mode == "automation":
        spec = next(s for s in page.automation_steps() if s["id"] == key)
        if key == "import":
            folder = QFileDialog.getExistingDirectory(parent, tr("Choose a folder"))
            if not folder:
                return False
            options["folder"] = folder
        options.update(ops.LOCKED.get(key, {}))
        clean = steps.clean_options(spec, options)
        if any(clean.get(k) != v for k, v in options.items()):
            raise ValueError("An option is no longer available.")
        options = clean
    elif key == "relink":
        folder = QFileDialog.getExistingDirectory(parent, tr("Choose a folder"))
        if not folder:
            return False
        options["folder"] = folder
    elif key == "import_asset":
        matches = [a["path"] for a in page.library.assets.values() if a["name"].casefold() == options["name"].casefold()]
        if len(matches) != 1:
            raise ValueError("Choose an exact, unique asset name.")
        options["files"] = matches
    elif key == "images":
        paths, _ = QFileDialog.getOpenFileNames(parent, tr("Choose images"), "", "Images (*.png *.jpg *.jpeg *.tif *.tiff *.webp *.bmp)")
        if not paths:
            return False
        options["files"] = [p for p in paths if Path(p).is_file() and Path(p).suffix.lower() in
                            (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp")]
        if len(options["files"]) != len(paths):
            raise ValueError("Select only supported images.")
    elif key == "place_design":
        card.draft = deepcopy(page.by_tab[options["tab"]].spec)
    card.options = options
    card.details = describe(options)
    return True


class ChatJobsMixin:
    def _init_jobs(self):
        self._jobs = []
        self._job_id = 0
        self._running_job = None
        self._automation_run = None
        self._job_worker = None

    def _job_catalog(self):
        return ops.catalog_for(self.host)

    def _job_help(self, enabled):
        from core.tools_kb import load_tools
        catalog = self._job_catalog()
        lines = []
        for tool in load_tools(getattr(self.host, "registry", None)):
            names = [op.label for k, op in catalog.items() if tool.tool_id == op.tool
                     and (enabled or not ops.writes(k, op))]
            if names and tool.is_available:
                lines.append(f"- **{tool.name}** · " + " · ".join(names))
        if not lines:
            return ""
        return "\n\n**Available from chat**\n" + "\n".join(lines)

    def _clear_jobs(self):
        if self._running_job:
            self._running_job.cancel.set()
        self._jobs = []
        if self._automation_run:
            self._automation_run.stop()
        self._push_jobs()

    def _show_jobs(self, requests):
        if not requests:
            return
        catalog = self._job_catalog()
        self._jobs = []
        for req in requests:
            op = catalog.get(req.key)
            if op is None or (ops.writes(req.key, op) and not self.settings.get("allow_project_writes")):
                self._toast("This operation is no longer available.")
                continue
            self._job_id += 1
            card = Card(self._job_id, req, op, details=describe(req.options))
            if not op.scope:
                card.stage = "ready"
                card.options = dict(req.options)
            self._jobs.append(card)
        self._push_jobs()

    def _push_jobs(self):
        rows = []
        for c in self._jobs:
            checking = c.request.key in ("relink", "beats") and c.stage == "checking"
            rows.append(dict(id=c.serial, title=c.op.label, about=c.op.about, stage=c.stage,
                             details=c.details, note=c.note,
                             canStop=self._running_job is c and (bool(self._automation_run) or checking)))
        self.emit("jobs", rows)

    def _allowed_job(self, card):
        return (not card.cancel.is_set() and any(c is card for c in self._jobs) and
                (not ops.writes(card.request.key, card.op) or self.settings.get("allow_project_writes") is True))

    def _job_end(self, card, note, failed=False):
        if self._running_job is not card:
            return
        card.stage = "failed" if failed else "done"
        card.note = str(note)[:12000]
        self._running_job = None
        self._editing = False
        self._set_sending(False)
        self._push_jobs()

    def _background(self, job, done):
        if self._job_worker is None:
            self._job_worker = ResolveWorker(self)
        if not self._job_worker.start(job, done):
            raise RuntimeError("Another Resolve job is still running.")

    def on_chat_job(self, data):
        if not isinstance(data, dict) or type(data.get("id")) is not int:
            return
        card = next((c for c in self._jobs if c.serial == data["id"]), None)
        if not card:
            return
        action = data.get("action")
        if action == "stop" and self._running_job is card:
            if self._automation_run:
                self._automation_run.stop()
            elif card.stage == "checking":
                card.cancel.set()
            return
        closing = action == "close" and card.stage in ("done", "failed") and card is not self._running_job
        if not closing and (self._sending or self._editing or self._running_job or self._revert_busy
                            or self._proposal_state == "busy"):
            return
        if closing or action == "discard":
            self._jobs.remove(card)
            self._push_jobs()
            return
        if not self._allowed_job(card) or (card.stage, action) not in (("preview", "review"), ("ready", "run")):
            return
        # Claim this id before opening even a file picker (a nested event loop).
        self._job_id += 1
        card.serial = self._job_id
        self._editing = True
        self._running_job = card
        card.stage = "checking" if card.op.scope else "busy"
        self._set_sending(True)
        self._wait_timer.stop()
        self._thinking = "Checking the target…" if action == "review" else "Running…"
        self.emit("thinking", {"on": True, "message": self._thinking})
        self._push_jobs()
        try:
            if self._job_catalog().get(card.request.key) != card.op:
                raise ValueError("The tool options changed. Request a new preview.")
            ops.validate({card.request.key: card.op}, card.request.key, card.request.options)
            page = ops.pages_for(self.host)[card.op.tool]
            if action == "review":
                if not prepare(card, page, self):
                    self._job_end(card, "Cancelled.")
                    return
                controller = self.host.ensure_connected()

                def reviewed(snapshot, error):
                    if error or not self._allowed_job(card):
                        return self._job_end(card, error or "Cancelled.", True)
                    card.target = snapshot
                    card.details[:0] = [f"{k} · {v['name']}" for k, v in snapshot.items()]
                    card.stage = "ready"
                    self._running_job = None
                    self._editing = False
                    self._set_sending(False)
                    self._push_jobs()

                self._background(lambda: target(controller, card), reviewed)
            elif card.op.scope:
                controller = self.host.ensure_connected()
                self._background(lambda: target(controller, card),
                                 lambda snapshot, error: self._checked(card, page, controller, snapshot, error))
            else:
                self._start_job(card, page, None)
        except Exception as exc:
            self._job_end(card, exc, True)

    def _checked(self, card, page, controller, snapshot, error):
        try:
            if error:
                raise error
            if not card.target or card.target != snapshot:
                raise ValueError("The target changed. Request a new preview.")
            self._start_job(card, page, controller)
        except Exception as exc:
            self._job_end(card, exc, True)

    def _start_job(self, card, page, controller):
        if not self._allowed_job(card) or self._running_job is not card:
            return self._job_end(card, "Cancelled.", True)
        card.stage = "busy"
        self._push_jobs()
        key, o = card.request.key, card.options
        if controller is not None and getattr(self.host, "controller", controller) is not controller:
            raise ValueError("The target changed. Request a new preview.")
        if ops.writes(key, card.op):
            self._forget_applied()
        if card.op.mode == "automation":
            return self._start_step(card, page)
        if card.op.mode == "resolve":
            if key == "place_design" and page.by_tab[o["tab"]].spec != card.draft:
                raise ValueError("The design changed. Request a new preview.")
            from .tool_jobs import run_resolve
            return self._background(lambda: run_resolve(controller, key, o, card.draft, card.target),
                                    lambda result, error: self._job_end(card, error or result, bool(error)))
        from .tool_jobs import run_local, run_interactive
        if card.op.mode == "local":
            result = run_local(page, key, o)
        else:
            result = run_interactive(self.host, page, key, o)
        self._job_end(card, result)

    def _start_step(self, card, page):
        tool, key = card.op.tool, card.request.key
        spec = next(s for s in page.automation_steps() if s["id"] == key)
        if steps.clean_options(spec, card.options) != card.options:
            raise ValueError("The tool options changed. Request a new preview.")
        step = steps.new_step(tool, spec)
        step["options"] = dict(card.options)
        plan = dict(name=spec["label"], id=step["id"], steps=[step])
        catalog = {(tool, key): spec}
        errors = steps.problems(plan, catalog)
        if errors:
            raise ValueError(errors[0])
        run = AutomationRun(plan, catalog, {tool: page}, parent=self)
        self._automation_run = run

        def update():
            state = run.state[0]
            pct = state.get("pct")
            card.note = state["text"] + (f" ({pct}%)" if pct is not None else "")
            self._push_jobs()

        def ended(ok, text):
            self._automation_run = None
            self._job_end(card, run.state[0]["text"] if ok and run.state[0]["text"] else text, not ok)
            run.deleteLater()

        run.changed.connect(update)
        run.ended.connect(ended)
        self._push_jobs()
        run.start()

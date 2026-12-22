"""Buddy Edit keeps the pending draft in Python, separate from Ask Buddy's chats."""
import json
import os
import threading
from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile, QTimer, Signal
from PySide6.QtWidgets import QFileDialog

from core.message_dialog import confirm
from core.web_page import WebToolPage
from core.write_consent import WriteConsentDialog
from pages.manual_chat.config import DEFAULTS, llm_client_from_settings

from . import fusion, grade, live, skills, vectors
from .activity import ModelRequest
from .live_page import LiveMixin
from .motion_page import MotionMixin
from .color_page import ColorMixin


class BuddyEditPage(MotionMixin, LiveMixin, ColorMixin, WebToolPage):
    tool_id = "buddy_edit"
    display_name = "Buddy Edit"
    category = "Ask"
    web_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
    progressed = Signal(object, object, bool, str)
    planned = Signal(object, object, str, str)

    def build_state(self):
        self.settings = self.host.tool_settings("manual_chat", dict(DEFAULTS))
        self.draft = []
        self.clarification = ""
        self.request = ""
        self.note = ""
        self.busy = ""
        self._pending = None
        self._activity_timer = QTimer(self)
        self._activity_timer.setInterval(300)
        self._activity_timer.timeout.connect(self._update_activity)
        self._init_live()
        self._init_motion()
        self.color = False
        self._drafts = {}
        self._fusion_task = "create"
        self._clear_color()
        self.planned.connect(self._receive)

    def working_on(self):
        return self.busy or None

    def _activity(self):
        if isinstance(self._pending, ModelRequest) and not (self.build and self.final_scene):
            return self._pending.snapshot()
        return None

    def _update_activity(self):
        # A timer tick must not rebuild the preview or interrupt playback.
        activity = self._activity()
        if activity:
            self.emit("editActivity", activity)

    def web_ready(self):
        activity = self._activity()
        if activity and not self._activity_timer.isActive():
            self._activity_timer.start()
        elif not activity:
            self._activity_timer.stop()
        design = bool(not self.color and not self.animating and self.draft and self.draft[0]["kind"] == "vectors")
        if self.animating:
            details = self._motion_state()
        elif self.color:
            details = self._color_state()
        elif design:
            details = dict(rows=vectors.describe(self.draft[0]["scene"]), scene=self.draft[0]["scene"],
                           last=self.draft[0]["end"])
        else:
            details = dict(rows=[skills.describe(s) for s in self.draft])
        portrait = bool(not self.color and not self.animating and self.draft and self.draft[0]["kind"] == "portrait")
        self.emit("edit", dict(**details, activity=activity, color=self.color, portrait=portrait, design=design,
                               request=self.request, note=self.note, busy=self.busy, canStop=self._pending is not None,
                               recovery=(live.folder() / "drawing.json").is_file(), backups=live.folder().is_dir(),
                               allowed=self._allowed()))

    def on_shown(self):
        self.web_ready()

    def on_theme_changed(self):
        super().on_theme_changed()
        # The shell reapplies the theme after Settings, including changes
        # to the chat provider or the shared permission to edit projects.
        self.web_ready()

    def _allowed(self):
        return bool(self.settings.get("allow_project_writes", False))

    def _switch_task(self, task):
        current = "color" if self.color else self._fusion_task
        if self.busy or task == current:
            return
        self._drafts[current] = self.draft, self.request, self.clarification, self.note
        self.draft, self.request, self.clarification, self.note = self._drafts.pop(task, ([], "", "", ""))
        self.color = task == "color"
        self.animating = task == "motion"
        if not self.color:
            self._fusion_task = task
        # Keep the reviewed target and draft together. Apply always rescans
        # and compares the active graph before it can change any connection.
        if self.animating and self.motion_graph is None:
            self.on_scan_motion()
        else:
            self.web_ready()

    def on_mode(self, color):
        if type(color) is bool:
            self._switch_task("color" if color else self._fusion_task)

    def on_create(self, _payload=None):
        if not self.color:
            self._switch_task("create")

    def on_animate_existing(self, _payload=None):
        if not self.color:
            self._switch_task("motion")

    def on_clear(self, _payload):
        if not self.busy:
            if self.color:
                self._clear_color()
            self.draft = []
            self.clarification = self.request = self.note = ""
            self.web_ready()

    def on_plan(self, payload):
        if self.animating:
            return self._plan_motion(payload)
        self._plan(payload, grade.plan if self.color else skills.plan)

    def on_design(self, payload):
        if not self.color and not self.animating:
            self._plan(payload, vectors.plan)

    def on_review_vectors(self, payload):
        if (not self.animating and not self.color and self.draft and self.draft[0]["kind"] == "vectors"
                and isinstance(payload, str) and 0 < len(payload) <= 3000000):
            self._plan(self.request, vectors.review, payload)

    def _plan(self, payload, planner, *extra):
        if self.busy or not isinstance(payload, str) or not payload.strip():
            return
        client = llm_client_from_settings(self.settings, max_tokens=1800 if self.color else 8192)
        if not self.color and client.local:
            client.timeout = max(client.timeout, 480)
        self.request = payload.strip()[:3000]
        if problem := client.validate():
            self.note = problem + " Check Settings → AI → Chat assistant."
            if self.draft:
                self.note += " Previous plan unchanged."
            self.web_ready()
            return
        pending = self._pending = ModelRequest(client)
        args = pending, self.request, self.draft, self.clarification, *extra
        self.busy = "Planning color grade…" if self.color else "Planning Fusion edits…"
        if self.animating:
            self.busy = "Planning motion for the chosen connections…"
        elif planner is vectors.plan:
            self.busy = "Designing vector layers and animation…"
        elif planner is vectors.review:
            self.busy = "Reviewing the vector preview…"
        self.note = ""
        self.web_ready()

        def run():
            try:
                with pending.watching():
                    draft, question = planner(*args)
                error = ""
            except Exception as exc:
                draft, question, error = None, "", str(exc)
            try:
                self.planned.emit(pending, draft, question, error)
            except RuntimeError:
                pass  # The window closed while the provider was answering.

        threading.Thread(target=run, daemon=True).start()

    def on_stop(self, _payload=None):
        if self._pending is None:
            return
        if isinstance(self.build, live.Build):
            return self._finish_live("Stopped.")
        pending, self._pending = self._pending, None
        pending.cancel()
        self.busy = ""
        self.note = "Stopped. Previous draft kept." if self.draft else "Stopped. No edits applied."
        self.web_ready()

    def _receive(self, pending, draft, question, error):
        if pending is not self._pending:
            return  # Stopped, possibly followed by another request.
        self._pending = None
        self.busy = ""
        if draft:
            self.draft = draft
            self.clarification = self.note = ""
            if not self.color and isinstance(draft[0], dict) and draft[0].get("kind") == "vectors":
                try:
                    live.checkpoint(draft[0]["scene"])
                except OSError as exc:
                    self.note = f"Could not save a recovery copy. {exc}"
        else:
            if question:
                self.clarification = (self.clarification + "\n" + self.request + "\n" + question)[-4000:]
            self.note = (question or error) + (" Previous plan unchanged." if self.draft else "")
        self.web_ready()

    def on_enable_changes(self, _payload=None):
        # This action only opens the same opt-in as Ask Buddy. The user
        # separately chooses Apply and confirms the actual target.
        if self.busy:
            return
        if not self._allowed() and WriteConsentDialog.obtain(self):
            self.settings["allow_project_writes"] = True
            try:
                self.settings.save()
            except OSError as exc:
                self.settings["allow_project_writes"] = False
                self.note = str(exc)
        self.web_ready()

    def on_open_drawing(self, _payload=None):
        if self.busy or self.color or self.animating or self.draft:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open drawing", "", "Buddy drawing (*.json)")
        if not path:
            return
        try:
            source = Path(path)
            if source.stat().st_size > 2_000_000:
                raise ValueError("This drawing is too large.")
            step = vectors.step_for(json.loads(source.read_text(encoding="utf-8")))
            self.draft = [step]
            self.note = self.request = self.clarification = ""
        except (OSError, ValueError, RecursionError) as exc:
            self.note = str(exc)
        self.web_ready()

    def on_save_node(self, kind=None):
        if self.busy or self.color or self.animating is True or not self.draft or self.draft[0]["kind"] != "vectors":
            return
        from . import vector_comp
        formats = {
            "macro": ("BuddyAnimation.setting", "Fusion macro (*.setting)", vector_comp.setting),
            "nodes": ("EditableNodes.setting", "Editable Fusion nodes (*.setting)", vector_comp.editable_setting),
            "comp": ("BuddyAnimation.comp", "Fusion composition (*.comp)", vector_comp.composition),
            "drawing": ("drawing.json", "Buddy drawing (*.json)", None),
        }
        if kind is None:
            kind = "macro"
        if not isinstance(kind, str) or kind not in formats:
            return
        name, file_filter, render = formats[kind]
        step = self.draft[0]
        path, _ = QFileDialog.getSaveFileName(self, "Save animation", name, file_filter)
        if not path:
            return
        try:
            suffix = Path(name).suffix
            if Path(path).suffix.lower() != suffix:
                raise ValueError(f"Choose a file ending in {suffix}.")
            if render:
                text = render(step["scene"], (1920, 1080), max(150, step["end"] + 1))
            else:
                text = json.dumps(step["scene"], ensure_ascii=False, indent=2)
            # Finish compiling before opening the destination. A failed
            # write must leave a previously exported animation intact.
            data = text.encode("utf-8")
            output = QSaveFile(path)
            if not output.open(QIODevice.OpenModeFlag.WriteOnly):
                raise OSError(output.errorString())
            if output.write(data) != len(data):
                output.cancelWriting()
                raise OSError(output.errorString())
            if not output.commit():
                raise OSError(output.errorString())
            self.note = f"Saved {Path(path).name}"
        except Exception as exc:
            self.note = str(exc)
        self.web_ready()

    def on_apply(self, publish):
        if self.animating is True:
            return
        single_node = publish == "macro"
        if single_node and (self.color or not self.draft or self.draft[0]["kind"] != "vectors"):
            return
        if self.color is True:
            return self._apply_color()
        if self.busy or not self.draft or (not single_node and type(publish) is not bool):
            return
        if self.draft[0]["kind"] == "vectors":
            return self._start_live(single_node)
        self.busy = "Checking Fusion…"
        self.web_ready()
        try:
            if not self._allowed():
                raise ValueError("Enable project changes in Ask Buddy’s settings first.")
            controller = self.host.ensure_connected()
            comp, out, base, identity = fusion.inspect_target(controller, self.draft)
            action = ("Route the result into MediaOut, keeping the original image upstream."
                      if publish else "Create a separate branch and leave MediaOut unchanged.")
            is_portrait = self.draft[0]["kind"] == "portrait"
            if is_portrait:
                action = "Import a full vector portrait and connect it to MediaOut on this blank Fusion clip."
            if not confirm(self, "Apply Buddy Edit?", identity[-1] + "\n\n" + action +
                           "\nSave a copy first. Keep this composition open.", ok="Apply"):
                return
            if not self._allowed() or fusion.inspect_target(controller, self.draft)[-1] != identity:
                raise ValueError("The target or permission changed. Review the plan again.")
            self.busy = "Building Fusion nodes…"
            if is_portrait:
                from . import portrait
                portrait.apply(controller, comp, self.draft[0])
                self.note = "Built the portrait. Adjust HeadTurn, FaceTurn and Gaze in Fusion."
            else:
                name = fusion.build(comp, out, base, self.draft, publish)
                self.note = (f"Connected {name} to MediaOut." if publish else
                             f"Built a separate branch. View {name} in Fusion. MediaOut is unchanged.")
            self.draft = []
            self.clarification = ""
        except Exception as exc:
            self.note = str(exc)
            if self.busy == "Building Fusion nodes…":
                self.note += " Check the graph before retrying. You may need to undo Buddy Edit."
        finally:
            self.busy = ""
            self.web_ready()

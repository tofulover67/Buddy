"""Keep Resolve calls on Buddy's UI thread. The provider worker only emits data."""
import threading

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices

from core.message_dialog import confirm
from core.safe_http import RequestStop
from pages.manual_chat.config import llm_client_from_settings
from . import live, vectors
from .activity import ModelRequest


class LiveMixin:
    def _init_live(self):
        self.build = None
        self.live_timer = QTimer(self)
        self.live_timer.setInterval(120)
        self.live_timer.timeout.connect(self._advance)
        self.progressed.connect(self._progress)

    def on_recovery(self, _payload=None):
        if not self.busy and live.folder().is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(live.folder())))

    def on_restore(self, _payload=None):
        if self.busy or self.color or self.animating:
            return
        try:
            step = live.recover()
            self.draft = [step]
            self.request = self.clarification = ""
            self.note = "Recovered the latest saved drawing. Review it before applying."
        except Exception as exc:
            self.note = str(exc)
        self.web_ready()

    def on_live(self, payload):
        if (isinstance(payload, dict) and isinstance(payload.get("prompt"), str)
                and payload["prompt"].strip() and type(payload.get("macro")) is bool):
            self._start_live(payload["macro"], payload["prompt"].strip()[:3000])

    def _start_live(self, packed, prompt=None):
        if self.busy or self.color or self.animating:
            return
        try:
            if not self._allowed():
                raise ValueError("Enable project changes in Ask Buddy’s settings first.")
            build = live.Build(self.host.ensure_connected(), packed)
            if prompt:
                client = llm_client_from_settings(self.settings, max_tokens=8192)
                if problem := client.validate():
                    raise ValueError(problem)
                if client.local:
                    client.timeout = max(480, client.timeout)
            else:
                build.accept(self.draft[0]["scene"])
            message = (build.label + "\n\nBuild editable vector layers directly in Fusion as they arrive. "
                       "Buddy saves a local backup first. Stop keeps completed layers.")
            if build.original:
                message += "\nA Dissolve will show the new drawing. Set its Mix to 0 for the original."
            if packed:
                message += "\nAdd a standalone macro copy alongside the editable layers."
            if not confirm(self, "Build in Fusion?", message, ok="Start live edit" if prompt else "Apply"):
                return
            if not self._allowed():
                raise ValueError("Project changes were turned off.")
            self.build = build
            self.final_scene = not prompt
            self.note = ""
            self.busy = "Waiting for the first vector layer…" if prompt else "Building Fusion layers…"
            pending = self._pending = ModelRequest(client) if prompt else RequestStop()
            if prompt:
                self.request = prompt
                args = pending, prompt, self.draft, self.clarification

                def run():
                    try:
                        with pending.watching():
                            result, _ = live.design(*args, lambda scene: self.progressed.emit(
                                pending, scene, False, ""), build.length)
                        self.progressed.emit(pending, result[0]["scene"], True, "")
                    except Exception as exc:
                        try:
                            self.progressed.emit(pending, None, True, str(exc) or "Generation failed.")
                        except RuntimeError:
                            pass

                threading.Thread(target=run, daemon=True).start()
            else:
                live.checkpoint(build.scene)
                self.live_timer.start()
        except Exception as exc:
            self._finish_live(str(exc))
            return
        self.web_ready()

    def _progress(self, pending, scene, final, error):
        if self._pending is not pending or not self.build:
            return
        if error:
            self._finish_live(error)
            return
        try:
            self.build.accept(scene)
            self.draft = [vectors.step_for(scene)]
            self.clarification = ""
            live.checkpoint(scene)
            self.final_scene = final
            if final and not self.build.done:
                self.busy = "Building Fusion layers…"
            if not self.live_timer.isActive():
                self.live_timer.start()
            self.web_ready()
        except Exception as exc:
            self._finish_live(str(exc))

    def _advance(self):
        build = self.build
        if not build:
            return
        try:
            if not self._allowed():
                raise ValueError("Project changes were turned off.")
            before = build.done
            if build.tick(self.final_scene):
                note = f"Built {build.done} layers in Fusion. Draft kept."
                if build.macro_done:
                    note += " Version Mix 1 shows the macro, 0 shows editable nodes."
                if build.original:
                    note += " Original Mix 0 restores the previous image."
                self._finish_live(note, success=True)
            elif build.done != before:
                self.busy = f"Live in Fusion · Layers built {build.done}"
                self.web_ready()
            if not self.final_scene and not build.waiting and build.done == len(build.scene["layers"]):
                self.live_timer.stop()
        except Exception as exc:
            self._finish_live(str(exc))

    def _finish_live(self, note, success=False):
        self.live_timer.stop()
        if self._pending:
            self._pending.cancel()
        if self.build and not success:
            note += " Completed layers stay in Fusion. Check the graph before retrying."
        self.build = self._pending = None
        self.note, self.busy = note, ""
        self.web_ready()

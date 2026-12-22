"""Color mode's local references, previews and guarded Resolve writes."""
import os

from PySide6.QtWidgets import QFileDialog

from core.message_dialog import confirm

from . import color_resolve, grade, looks


class ColorMixin:
    def _clear_color(self):
        self.source = self.reference = self.frame_identity = None
        self.frame_label = ""
        self.template = None  # None selects Buddy's tree, "" uses prepared nodes.
        self.match = None
        self.strength = 100

    def _values(self):
        return grade.combine(self.match or grade.NEUTRAL, self.draft or grade.NEUTRAL, self.strength)

    def _color_state(self):
        values = self._values() if self.draft or self.match else None
        return dict(rows=grade.describe(values) if values else [],
                    controls=looks.CONTROLS, effects=(self.draft or {}).get("looks", {}),
                    primary={k: (v, *grade.LIMITS[k]) for k, v in grade.NEUTRAL.items()},
                    trims=self.draft or grade.NEUTRAL, tonal=bool(self.match and self.match.get("looks")),
                    folder=getattr(self, "lut_folder", ""),
                    original=grade.preview(self.source) if self.source else "",
                    result=grade.preview(self.source, values) if self.source and values else "",
                    reference=grade.preview(self.reference) if self.reference else "",
                    strength=self.strength, template=os.path.basename(self.template or ""),
                    automatic=self.template is None, frame=self.frame_label,
                    roles=grade.NODES + tuple((values or {}).get("looks", {})))

    def on_effect(self, payload):
        if not self.color or self.busy or not isinstance(payload, dict):
            return
        name = payload.get("name")
        if name == "Primary trims" and payload.get("key") in tuple(grade.NEUTRAL):
            try:
                self.draft = grade.validate({**(self.draft or grade.NEUTRAL),
                                             payload["key"]: payload.get("value")})
                self.note = ""
            except ValueError as exc:
                self.note = str(exc)
            self.web_ready()
            return
        if not isinstance(name, str) or name not in looks.CONTROLS:
            return
        draft = self.draft or grade.NEUTRAL
        effects = dict(draft.get("looks", {}))
        key = payload.get("key")
        if key is None:
            if name in effects:
                del effects[name]
            else:
                effects[name] = looks.DEFAULTS[name]
        elif name in effects and isinstance(key, str) and key in looks.CONTROLS[name]:
            effects[name] = {**effects[name], key: payload.get("value")}
        try:
            self.draft = dict(draft, looks=looks.normalize(effects))
            self.note = ""
        except ValueError as exc:
            self.note = str(exc)
        self.web_ready()

    def on_tonal(self, value):
        if self.color and not self.busy and self.reference and type(value) is bool:
            try:
                self.match = grade.match(self.source, self.reference, tonal=value)
                self.note = ""
            except ValueError as exc:
                self.note = str(exc)
            self.web_ready()

    def on_lut_folder(self, _payload):
        if self.color and not self.busy:
            folder = QFileDialog.getExistingDirectory(self, "Choose a writable LUT folder registered in Resolve")
            if folder:
                self.lut_folder = folder
                self.web_ready()

    def on_strength(self, value):
        if self.color and not self.busy and type(value) is int and 1 <= value <= 100:
            self.strength = value
            self.web_ready()

    def on_template(self, remove):
        if not self.color or self.busy:
            return
        if remove == "auto":
            self.template = None
        elif remove is True:
            self.template = ""
        elif remove is False:
            path, _ = QFileDialog.getOpenFileName(self, "Choose a clean serial grade", "", "Resolve grade (*.drx)")
            if path:
                self.template = path
        self.web_ready()

    def on_frame(self, action):
        if not self.color or self.busy or action not in ("capture", "match", "remove"):
            return
        self.busy = "Reading the Color frame…"
        self.note = ""
        try:
            if action == "remove":
                self.match = self.reference = None
                return
            reference = self.reference
            if action == "match":
                path, _ = QFileDialog.getOpenFileName(self, "Match a reference", "",
                                                       "Pictures (*.jpg *.jpeg *.png *.webp *.tif *.tiff)")
                if not path:
                    return
                reference = grade.read_image(path)
            image, identity, label = color_resolve.frame(self.host.ensure_connected())
            tonal = bool(self.match and self.match.get("looks"))
            match = grade.match(image, reference, tonal=tonal) if reference else None
            self.match, self.reference = match, reference
            self.source, self.frame_identity, self.frame_label = image, identity, label
        except Exception as exc:
            self.note = str(exc) + (" Previous frame unchanged." if self.source else "")
        finally:
            self.busy = ""
            self.web_ready()

    def _apply_color(self):
        if self.busy or not (self.draft or self.match):
            return
        self.busy = "Reviewing color grade…"
        self.web_ready()
        try:
            if not self._allowed():
                raise ValueError("Enable project changes in Ask Buddy’s settings first.")
            values = self._values()
            effects = values.get("looks", {})
            roles = grade.NODES + tuple(effects)
            if effects and not getattr(self, "lut_folder", ""):
                raise ValueError("Choose a writable LUT folder registered in Resolve first.")
            controller = self.host.ensure_connected()
            automatic = self.template is None
            template = color_resolve.builtin(len(roles)) if automatic else self.template
            item, identity, label = color_resolve.target(controller, template, review=True, roles=roles)
            if self.frame_identity and identity != self.frame_identity:
                raise ValueError("The preview target changed. Capture the frame again.")
            if automatic:
                layout = (f"Load Buddy’s {len(roles)}-node template in a new local version. "
                          "The original version stays available. The new tree starts clean.\n"
                          + " → ".join(roles))
            else:
                layout = (f"Load {os.path.basename(template)} into a new local version."
                          if template else "Use the prepared nodes in a new local version.")
                layout += "\nConfirm these are clean, unshared serial correctors in order. Buddy cannot verify their wiring."
            if effects:
                layout += f"\nSave {len(effects)} persistent LUT(s) in {self.lut_folder}."
            message = (label + "\n\n" + layout + "\n\n" +
                       "\n".join(grade.describe(values)) + "\n\nSave a copy first.")
            if not confirm(self, "Apply color grade?", message, ok="Apply", size=(560, 480)):
                return
            if not self._allowed() or color_resolve.target(controller, template, review=True, roles=roles)[1] != identity:
                raise ValueError("Target or permission changed. Review the grade again.")
            paths = []
            if effects:
                paths = looks.save(self.lut_folder, effects)
                if not controller.current_project().RefreshLUTList():
                    raise ValueError("The LUT files were saved but Resolve could not refresh its list.")
                if not self._allowed() or color_resolve.target(controller, template, review=True, roles=roles)[1] != identity:
                    raise ValueError("The target changed while loading LUTs. Review the grade again.")
            name = color_resolve.apply(item, identity, values, template, paths, automatic=automatic)
            self.note = (f"Resolve accepted {len(roles)} corrections in {name}. Check them in Color. "
                         f"Select {identity[4]} to return to the original grade.")
            self.draft = []
            self.clarification = ""
            self._clear_color()
        except Exception as exc:
            self.note = str(exc)
        finally:
            self.busy = ""
            self.web_ready()

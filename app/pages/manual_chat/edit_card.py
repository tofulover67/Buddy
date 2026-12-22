"""Reuse Buddy Edit's native target checks and confirmation dialogs inside chat."""
from core.message_dialog import confirm
from pages.buddy_edit import fusion_nodes
from pages.buddy_edit.page import BuddyEditPage


class EditCard(BuddyEditPage):
    def __init__(self, owner, draft, serial):
        super().__init__(owner.host)
        self.setParent(owner)
        self.hide()
        self.owner = owner
        self.settings = owner.settings
        self.serial = serial
        self.kind = draft.kind
        self.source_draft = draft
        self.color = self.kind == "color"
        self.animating = self.kind == "motion"
        self.draft = draft.plan
        self.motion_graph = draft.graph
        self.motion_ids = list(draft.indices)

    def build_ui(self):
        # No second browser or composer. Reuse the page's state and signals.
        self.build_state()

    def _allowed(self):
        return self.owner._edit_cards.get(self.kind) is self and super()._allowed()

    def emit(self, event, payload=None):
        if event != "edit" or self.owner._edit_cards.get(self.kind) is not self:
            return
        self.owner.emit("edit_card", dict(payload, id=self.serial, kind=self.kind, building=bool(self.build)))

    def web_ready(self):
        if self.kind != "nodes":
            return super().web_ready()
        self.emit("edit", dict(rows=fusion_nodes.describe(self.motion_graph, self.draft),
                               note=self.note, busy=self.busy, allowed=self._allowed()))

    def review_nodes(self):
        scene = self.motion_graph
        controller = self.host.ensure_connected()
        current = fusion_nodes.review(controller, scene, self.draft)
        rows = fusion_nodes.describe(scene, self.draft)
        message = ("These changes affect every use of the listed nodes. "
                   "Buddy saves a local backup and creates one Undo group.")
        if not confirm(self, "Edit Fusion nodes?", current.graph.label + "\n\n" +
                       "\n".join(rows) + "\n\n" + message, ok="Apply"):
            return
        fusion_nodes.apply(controller, scene, self.draft, self._allowed)
        self.owner._fusion_focus = (scene.graph.identity, [scene.key(c["node"]) for c in self.draft])
        self.draft = []
        self.note = "Updated the reviewed Fusion controls."
        self.web_ready()

    def _finish_live(self, note, success=False):
        super()._finish_live(note, success)
        if self.owner._editing:
            self.owner._editing = False
            self.owner._set_sending(False)

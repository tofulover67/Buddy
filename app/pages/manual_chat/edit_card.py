"""Reuse Buddy Edit's native target checks and confirmation dialogs inside chat."""
from core.message_dialog import confirm
from pages.buddy_edit import fusion_effects, fusion_graph, fusion_nodes, fusion_organize
from pages.buddy_edit.page import BuddyEditPage


class EditCard(BuddyEditPage):
    def __init__(self, owner, draft, serial, node_draft=None):
        super().__init__(owner.host)
        self.setParent(owner)
        self.hide()
        self.owner = owner
        self.settings = owner.settings
        self.serial = serial
        self.kind = draft.kind
        self.source_draft = draft
        self.node_draft = node_draft
        self._partial_build = False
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
        if self.kind == "vectors" and payload.get("scene") and self.source_draft.timing:
            last, fps = self.source_draft.timing
            payload = dict(payload, last=last, fps=fps)
        self.owner.emit("edit_card", dict(payload, id=self.serial, kind=self.kind, building=bool(self.build)))

    def web_ready(self):
        # A successful Apply consumes the draft. Retire only this exact card,
        # leaving unfinished edits, partial builds and warnings available.
        if (not self.draft and not self.build and not self.busy and not self._partial_build
                and self.owner._edit_cards.get(self.kind) is self):
            self.owner._remove_edit(self.kind)
            return
        if self.kind in ("graph", "effects", "layout"):
            rows = self._review_rows(self.motion_graph) if self.draft else []
            groups = []
            if self.kind == "layout" and self.draft:
                groups = [dict(name=box.name, rgb=[round(c*255) for c in box.color], nodes=members)
                          for box, members in self.draft.groups]
                rows = rows[:1]
            self.emit("edit", dict(rows=rows, note=self.note, busy=self.busy, allowed=self._allowed(),
                                   groups=groups, flowMap=fusion_organize.preview(self.draft) if groups else None,
                                   combined=self.node_draft is not None))
            return
        if self.kind != "nodes":
            return super().web_ready()
        self.emit("edit", dict(rows=fusion_nodes.describe(self.motion_graph, self.draft),
                               note=self.note, busy=self.busy, allowed=self._allowed()))

    def _review_rows(self, scene):
        if self.kind == "layout":
            return fusion_organize.describe(self.draft)
        if self.kind == "effects":
            return fusion_effects.describe(scene, self.draft)
        rows = fusion_graph.describe(scene, self.draft)
        if self.node_draft is not None:
            rows = fusion_nodes.describe(scene, self.node_draft.plan) + rows
        return rows

    def review_graph(self):
        scene = self.motion_graph
        controller = self.host.ensure_connected()
        changes = self.node_draft.plan if self.node_draft is not None else None
        current = fusion_graph.review(controller, scene, self.draft, changes)
        rows = self._review_rows(current)
        title = "Build Fusion graph?" if changes is None else "Edit Fusion nodes?"
        message = ("Buddy saves a local backup and creates one Undo group. "
                   "Existing nodes and animation stay in place.")
        if changes is not None:
            message = "These changes affect every use of the listed nodes. " + message
        if not confirm(self, title, current.graph.label + "\n\n" +
                       "\n".join(rows) + "\n\n" + message, ok="Apply", size=(660, 560)):
            return
        added = fusion_graph.apply(controller, scene, self.draft, self._allowed, changes)
        updated = [scene.key(c["node"]) for c in changes or ()]
        self.owner._fusion_focus = (scene.graph.identity, added + updated)
        self.draft = []
        if not added:
            self.note = "Connected the reviewed inputs."
        elif len(added) == 1:
            self.note = "Created one Fusion node."
        else:
            self.note = f"Created {len(added)} Fusion nodes."
        self.web_ready()

    def review_layout(self):
        controller = self.host.ensure_connected()
        graph, _ = fusion_organize.review(controller, self.motion_graph, self.draft)
        rows = fusion_organize.describe(self.draft)
        message = ("Only node positions and colored underlays will change. All connections, "
                   "controls and animation stay in place. Buddy saves a backup and creates one Undo group.")
        if not confirm(self, "Organize Fusion nodes?", graph.label + "\n\n" +
                       "\n".join(rows) + "\n\n" + message, ok="Apply", size=(660, 560)):
            return
        fusion_organize.apply(controller, self.motion_graph, self.draft, self._allowed)
        self.draft = []
        self.web_ready()

    def review_effects(self):
        scene = self.motion_graph
        controller = self.host.ensure_connected()
        current = fusion_effects.review(controller, scene, self.draft)
        rows = fusion_effects.describe(scene, self.draft)
        message = ("Buddy inserts these nodes in order on the listed connection, "
                   "saves a local backup and creates one Undo group.")
        if not confirm(self, "Insert Fusion effects?", current.graph.label + "\n\n" +
                       "\n".join(rows) + "\n\n" + message, ok="Apply"):
            return
        added = fusion_effects.apply(controller, scene, self.draft, self._allowed)
        self.owner._fusion_focus = (scene.graph.identity, added)
        self.draft = []
        self.note = "Added " + ", ".join(key[0] for key in added) + "."
        self.web_ready()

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
        # The chat's previous_edits list must contain only unapplied work.
        # Replaying a completed drawing would create a second copy in Fusion.
        if self.kind == "vectors" and (success or (self.build and (self.build.done or self.build.waiting))):
            self.owner._built_artwork = True
            self.draft = []
            self._partial_build = not success
        super()._finish_live(note, success)
        if self.owner._editing:
            self.owner._editing = False
            self.owner._set_sending(False)

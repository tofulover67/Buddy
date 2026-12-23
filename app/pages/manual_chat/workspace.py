"""Local chat workspace. The provider can propose edits, never dispatch UI actions."""
from .chat_jobs import ChatJobsMixin


class WorkspaceMixin(ChatJobsMixin):
    def _init_workspace(self):
        self._init_jobs()
        self._edit_cards = {}
        self._fusion_focus = None
        self._built_artwork = False
        self._card_sequence = 0
        self._editing = False

    def _workspace_ready(self):
        self.emit("workspace", dict(inspector=self.settings.get("chat_inspector") is True,
                                    show_thinking=self.settings.get("show_thinking") is True))
        self._push_jobs()
        for card in self._edit_cards.values():
            card.web_ready()

    def on_workspace_option(self, data):
        if not isinstance(data, dict) or type(data.get("value")) is not bool:
            return
        key = data.get("key")
        if key not in ("chat_inspector", "show_thinking"):
            return
        self.settings[key] = data["value"]
        if key == "show_thinking" and not data["value"]:
            self._clear_preview()
        try:
            self.settings.save()
        except (AttributeError, OSError):
            self._toast("This preference will last until Buddy closes.")

    def _clear_edits(self):
        self._built_artwork = False
        self._fusion_focus = None
        self._clear_jobs()
        for key in list(self._edit_cards):
            self._remove_edit(key)

    def _remove_edit(self, kind):
        card = self._edit_cards.pop(kind)
        if card.build:
            card.on_stop()
        card.deleteLater()
        self.emit("edit_card", dict(kind=kind, remove=True))

    def _pending_edits(self):
        drafts = {}
        for card in self._edit_cards.values():
            if card.draft:
                if card.node_draft is not None:
                    drafts["nodes"] = card.node_draft
                drafts[card.kind] = card.source_draft
        return drafts

    def _show_edits(self, edits):
        if not edits:
            return
        from .edit_card import EditCard
        # Only pair drafts from this reply and this exact inspected inventory.
        # Their indices are valid together only before the first write.
        nodes, graph = edits.get("nodes"), edits.get("graph")
        together = nodes and graph and nodes.graph is not None and nodes.graph is graph.graph
        for kind, draft in edits.items():
            if kind in self._edit_cards:
                self._remove_edit(kind)
            if together and kind == "nodes":
                continue
            self._card_sequence += 1
            companion = nodes if together and kind == "graph" else None
            card = EditCard(self, draft, self._card_sequence, companion)
            self._edit_cards[kind] = card
            card.web_ready()

    def on_chat_edit(self, data):
        # Card ids change whenever a new plan replaces the old one.
        if not isinstance(data, dict) or not isinstance(data.get("kind"), str):
            return
        card = self._edit_cards.get(data["kind"])
        if not card or type(data.get("id")) is not int or card.serial != data["id"]:
            return
        op = data.get("op")
        if op == "stop" and card.build:
            card.on_stop()
            return
        if card.busy or card.build:
            return
        # Closing a finished notice can't affect a draft or the current reply.
        if op == "dismiss" and not card.draft:
            self._remove_edit(card.kind)
            return
        if self._sending or self._editing:
            return
        if op == "discard":
            self._remove_edit(card.kind)
        elif op == "enable":
            card.on_enable_changes()
        elif op == "review" and card.draft:
            if not card._allowed():
                self._toast("Enable project changes to review this edit.")
                return
            self._editing = True
            self._set_sending(True)
            try:
                card.note = ""
                if card.kind == "graph":
                    card.review_graph()
                elif card.kind == "layout":
                    card.review_layout()
                elif card.kind == "effects":
                    card.review_effects()
                elif card.kind == "nodes":
                    card.review_nodes()
                elif card.animating:
                    scene = card.motion_graph
                    sources = [scene.edges[i].key[0][0] for i in card.motion_ids]
                    card.on_apply_motion(False)
                    if not card.draft:
                        self._fusion_focus = (scene.identity, sources)
                else:
                    card.on_apply(False)
            except Exception as exc:
                card.note = str(exc) or "Could not review this target."
                card.busy = ""
                card.web_ready()
            finally:
                if not card.build and self._editing:
                    self._editing = False
                    self._set_sending(False)
        elif card.color and card.draft:
            if op == "folder":
                card.on_lut_folder(None)
            elif op == "strength":
                card.on_strength(data.get("value"))
            elif op in ("capture", "match", "remove"):
                card.on_frame(op)

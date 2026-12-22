"""Local target selection and consent for animating an existing graph."""
from core.message_dialog import confirm
from . import motion


class MotionMixin:
    def _init_motion(self):
        self.animating = False
        self.motion_graph = None
        self.motion_ids = []
        self.motion_serial = 0

    def on_scan_motion(self, _payload=None):
        if self.busy or not self.animating:
            return
        self.motion_serial += 1
        self.draft, self.motion_ids, self.motion_graph = [], [], None
        self.request = self.clarification = self.note = ""
        self.busy = "Reading image connections…"
        self.web_ready()
        try:
            graph = self.motion_graph = motion.scan(self.host.ensure_connected())
            selected = [i for i, e in enumerate(graph.edges) if e.selected]
            if len(selected) <= 16:
                self.motion_ids = selected
            else:
                self.note = "Choose up to sixteen connections from the selection."
        except Exception as exc:
            self.note = str(exc)
        self.busy = ""
        self.web_ready()

    def _motion_state(self):
        graph = self.motion_graph
        edges = graph.edges if graph else []
        rows = [motion.describe(edges[i], t) for i, t in zip(self.motion_ids, self.draft)]
        return dict(rows=rows, motion=dict(
            serial=self.motion_serial, label=graph.label if graph else "",
            layers=motion.scene_layers(edges),
            choices=[dict(label=e.label, selected=e.selected, final=e.final, bypass=bool(e.bypass))
                     for e in edges], ids=self.motion_ids))

    def on_motion_pick(self, payload):
        if (self.busy or not self.animating or not self.motion_graph or not isinstance(payload, dict)
                or payload.get("serial") != self.motion_serial):
            return
        ids = payload.get("ids")
        try:
            if ids != []:
                motion.targets(self.motion_graph, ids)
            if ids != self.motion_ids:
                self.motion_ids, self.draft = ids, []
                self.request = self.clarification = self.note = ""
        except ValueError as exc:
            self.note = str(exc)
        self.web_ready()

    def _plan_motion(self, payload):
        if self.busy:
            return
        graph = self.motion_graph
        try:
            edges = motion.targets(graph, self.motion_ids)
        except ValueError as exc:
            self.note = str(exc)
            return self.web_ready()
        self._plan(payload, motion.plan, len(edges), graph.last, graph.fps)

    def on_apply_motion(self, replace):
        if self.busy or not self.animating or not self.draft or type(replace) is not bool:
            return
        self.busy = "Checking image connections…"
        self.web_ready()
        try:
            if not self._allowed():
                raise ValueError("Enable project changes before applying motion.")
            controller = self.host.ensure_connected()
            args = controller, self.motion_graph, self.motion_ids, self.draft, replace
            graph, edges = motion.review(*args)
            message = "Add a new Transform on each listed connection. Existing animation stays active."
            if replace:
                message = ("Bypass the entire existing Transform on this connection, including its static "
                           "settings and animation. The old node and its keys remain in the graph.")
            if not confirm(self, "Replace this Transform?" if replace else "Add motion?",
                           graph.label + "\n\n" + "\n".join(e.label for e in edges) + "\n\n" + message +
                           "\nBuddy saves a local backup and groups the changes into one Undo.",
                           ok="Bypass and replace" if replace else "Add motion"):
                return
            names = motion.apply(*args, self._allowed)
            self.motion_graph, self.motion_ids, self.draft = None, [], []
            self.motion_serial += 1
            self.request = self.clarification = ""
            self.note = "Added " + ", ".join(names) + ". Scan again to plan more motion."
        except Exception as exc:
            self.note = str(exc)
        finally:
            self.busy = ""
            self.web_ready()

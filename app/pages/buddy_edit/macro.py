"""Single-node Fusion generator. Only compiler-generated IDs enter expressions."""
import re

from core import fusion_comp as fc


class AnimationMacro:
    def __init__(self):
        self.inputs = []
        self.publish("BuddyPlacement", "Center", "Position")
        self.publish("BuddyPlacement", "Size", "Scale", 1)
        self.publish("BuddyPlacement", "Angle", "Rotation")
        self.controls = []
        self.values = []
        self.slider("PlaybackRate", "Speed", 1, 0, 3)
        self.slider("FrameDelay", "Delay (frames)", 0, -150, 150)
        self.tracks = 0

    def publish(self, node, field, label, default=None):
        value = "" if default is None else f"Default = {default}, "
        self.inputs.append(
            f'Input{len(self.inputs)+1} = InstanceInput {{ SourceOp = "{node}", '
            f'Source = "{field}", Name = "{label}", {value}}},')

    def slider(self, pin, label, default, low, high, spline=None):
        self.controls.append(
            f'{pin} = {{ LINKS_Name = "{label}", LINKID_DataType = "Number", '
            f'INPID_InputControl = "SliderControl", ICS_ControlPage = "Controls", '
            f'INP_Default = {default}, INP_MinScale = {low}, INP_MaxScale = {high}, }},')
        if spline:
            self.values.append(fc.wired(pin, spline))
        else:
            self.values.append(fc.input_(pin, default))
            self.publish("BuddyControls", pin, label, default)

    def track(self, label):
        self.tracks += 1
        gain = f"Motion{self.tracks}"
        title = re.sub(r"[^a-zA-Z0-9 _-]", "", label).strip()[:36] or "Layer"
        self.slider(gain, f"{self.tracks}. {title} motion", 1, 0, 2)

        def channel(field, spline, initial):
            pin = gain + field
            self.slider(pin, pin, 0, -1, 1, spline)
            t = "(time-BuddyControls.FrameDelay)*BuddyControls.PlaybackRate"
            sample = f"BuddyControls:GetValue('{pin}',{t})"
            v = f"({initial:.9g})"
            expr = f"{v}+({sample}-{v})*BuddyControls.{gain}"
            if field == "Blend":
                expr = f"min(1,max(0,{expr}))"
            if field == "Size":
                expr = f"max(0.001,{expr})"
            return f'{field} = Input {{ Expression = "{expr}", }},'

        return channel

    def wrap(self, tools, output):
        extra = "NameSet = true,\nUserControls = ordered() {\n" + "\n".join(self.controls) + "\n},\n"
        tools.append(fc.block("BuddyControls", "Custom", self.values, (0, -300), extra))
        tools.append(fc.block("BuddyPlacement", "Transform", [fc.feed("Input", output),
                                                               fc.input_("Size", 1)], (0, 300)))
        return "\n".join([
            "BuddyAnimation = MacroOperator {", "Inputs = ordered() {", *self.inputs, "},",
            'Outputs = { Output = InstanceOutput { SourceOp = "BuddyPlacement", Source = "Output", }, },',
            "ViewInfo = GroupInfo { Pos = { 0, 0 } },", "Tools = ordered() {", *tools, "},", "},"])

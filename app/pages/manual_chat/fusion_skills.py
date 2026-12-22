"""Small local Fusion guides fetched by topic. No external skill loading."""

GUIDES = {
    "targeting": """Find a target without changing the user's selection.
Inspect all relevant pages. Follow source → destination via input ports.
For a shape, match the mask node, its dimensions and Center, and the rgba of
the Background it masks. A mentioned node matches a name in the user request
locally. Selection is a hint. Follow the foreground back through Transforms.
For one layer use a single connection on that branch. A Merge output contains
the layers underneath too. The final input moves the whole composite.
Direct edits affect every consumer. If two branches fit equally, describe the
difference and ask which one, without requiring a manual selection.""",

    "timing": """Inspect individual Transforms on the branch. Protected Center.X
and Center.Y lists contain [offset,value] keys from an XYPath. A scalar curve
has one list. Offsets are relative to the comp start. Use the supplied frame
rate and last offset, never the timeline timecode. Trace stacked motion before
adding a new track. Preserve the existing path. Match contact frames from Y
minima and takeoff frames from the departure. For a loop distribute cycles
across last+1 frames, avoid duplicate offsets, match the seam and its velocity.
Use smooth easing at held poses and linear for constant speed. Do not infer
unreported key values or claim to have seen pixels.""",

    "squash": """Squash and stretch is supported directly. For a moving subject
place a new six-value motion track upstream of its position Transform on the
subject's own branch. Keep dx, dy and angle zero if the hop already exists.
Inspect the existing Center keys for timing. Use [frame,0,0,0,sx,sy] and
a fixed pivot at the subject's rest center or its contact point. On a vertical
hop compress to about 1.20 by 0.83 at impact, stretch to 0.88 by 1.14 on
takeoff or fast falls, relax to 1 by 1 at the apex and settle gently. Keep
sx*sy near 1 unless the user wants volume changes. Match all existing cycles.
If the request explicitly targets a mask, key its free Width and Height in
absolute units using their individual rest values times the factors. Preserve
the ratio of a noncircular rest shape. Never add a second hop by accident.""",

    "compositing": """Read the whole route to MediaOut. A Merge's Background
is its base, Foreground the added layer, EffectMask limits its effect.
Blend changes visibility of the added layer, whereas a Background's alpha
affects every use of that image. Prefer the nearest unshared control. Use
a branch Transform when a connected control must stay active. A mask can
be shared too. Check consumers before editing. Use the local manual for
inspector behavior outside the returned controls.""",

    "masks": """A Background often supplies solid color and an EllipseMask
or RectangleMask defines its shape. For an existing mask use absolute Width,
Height and [x,y] Center. Preserve unrequested coordinates. For a reveal,
animate just one dimension or Level. Check SoftEdge, BorderWidth and corner
controls against reported limits. Preserve polygon paths. Never replace
a mask input or edit an existing path to create secondary motion.""",

    "type": """For existing TextPlus use inspected size, tracking, line spacing,
center or shading channels when exposed. Keep text, follower and styling
connections intact. Move the rendered title on its image connection if its
layout is driven. For a new title consult edit_guide fusion. Use the local
manual for follower or layout controls outside this interface.""",

    "effects": """For an existing effect inspect its editable inputs first.
Adjust a Blur's available size channels, a DirectionalBlur's angle or length,
or the mix on a Dissolve. For a pulse keep the original value on either end.
A locked axis may not have a separate control. Use existing RGB and alpha
channels for a solid, and keep gain, gamma and saturation separate. Fusion
node controls are distinct from a Color page grade. Never change a media
source or file path. Inspect FastNoise before changing its spatial or time
controls.""",

    "routing": """Use edit_guide nodes for a supported existing input, motion
for additive 2D animation including after Renderer3D, vectors for original
layered scenes, fusion for new titles and effects. For tracking, 3D, particles,
keying, expressions, macros or other features with no writable control here,
look up the exact topic with search_manual and read_manual_page. Explain the
supported part precisely. Never substitute an unrelated edit or run code.""",
}

NODE_GUIDE = """Use inspect_fusion to find the node, then inspect_fusion(node=N)
for each target. Use the current node indices, never connection indices here.
Return {"changes":[{"node":2,"control":"Blend","value":0.8},
{"node":3,"control":"Width","ease":"smooth","keys":[[0,0.2],[12,0.25],[24,0.2]]}]}.
This edits existing controls in place on ALL uses of the node. Only controls
listed under editable may change, once each, up to 32 per draft. Use absolute
numeric values within limits or [x,y] for Center and Pivot. Use either value
or keys with ease smooth or linear. Two to 128 strictly increasing integer
offsets from 0 to last. For protected channels use motion on a connection.
Never replace existing curves, paths, expressions or modifiers. New keys
animate a previously static input. Keep its original value at boundaries
when appropriate. Do not supply names, code, expressions or arbitrary fields."""

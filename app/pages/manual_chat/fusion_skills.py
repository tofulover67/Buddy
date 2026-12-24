"""Small local Fusion guides fetched by topic. No external skill loading."""

MODEL_ASSETS = """For free external 3D models or realistic scenes with assets, use search_models
for Poly Haven CC0 assets, inspect_fusion, edit_guide(kind="models") and
draft_edit(kind="models"). Prefer this over a generic graph for model scenes.
The user reviews the files and target before Buddy can download assets and
build native USD loaders in Fusion. Credit Poly Haven. No URLs, local paths,
Asset Manager, manual lookup or individual node research needed. Never substitute primitives
for requested assets. If unavailable, say so. For existing geometry inspect the
actual outputs and use compatible graph connections instead."""

MODEL_GUIDE = """Call search_models for short English nouns first. Use only returned IDs.
Inspect Fusion and choose a graph_targets option. Pass a JSON object as the
plan string for draft_edit kind models. Example format for a snowy forest
{"target":"empty","assets":["fir_sapling","pine_sapling_small"],"layout":"winter","count":14,"quality":"1k","seed":17}
Check those IDs with search_models before using them. List 1 to 4 distinct assets.
Choose empty for unused MediaOut, overlay for a transparent render over an
existing output, or branch for unconnected output. Never replace existing wiring.
Layouts:
studio displays one of each model side by side with camera and lights.
import creates a USD branch only, with an editable transform per model. Target branch only.
forest distributes trees over uneven ground. winter adds snow on the ground
and animated falling flakes. These do not coat the model's original branches.
Use count only for forest or winter (number of packs, defaults to 14, up to 32).
Prefer fir_sapling and pine_sapling_small for forests. Many tree packs contain
several trees. Avoid dense multi-million polygon packs for repetition.
custom uses placements such as [["fir_sapling",0,0,0,30,1]] with one to 32
[asset ID,x,y,z,yaw degrees,scale] entries. Place every listed ID. Y up, camera
faces negative Z. Coordinates -20 to 20, yaw -360 to 360, scale .02 to 10.
Optional camera [x,y,z,focalLength] defaults to automatic framing. X and Y -2 to 2,
Z .1 to 10, focal length 10 to 85. Optional integer seed 0 to 99999.
Quality sets texture size 1k (default), 2k or 4k. Mesh detail is independent.
Limit 2 GiB and 24 million placed polygons. If rejected, simplify or search again.
The review includes previews, sizes and a full node list. Stop once validated.
Never claim download, import or render has already happened."""

GUIDES = {
    "targeting": """Find a target without changing the user's selection.
Inspect all relevant pages. Follow source → destination via input ports.
For a shape, match the mask node, its dimensions and Center, and the rgba of
the Background it masks. A mentioned node matches a name in the user request
locally. subject_match is a whole-word match inside a layer name, including
compound labels. It is a hint, not proof. Selection is optional. Use the
connections marked layer to identify the Merge foreground of that subject.
subject_branch marks a locally matching foreground or its upstream artwork.
Use subject_layers on page zero first. The connection index is ready for a
layer draft. local_center and local_size describe the static mask's anchor
box in local frame fractions with Y up. A centered new shape can be positioned
with Transform.Center at local_center, before shared downstream animation.
Follow the foreground back through Transforms. For a PolylineMask inspect
the mask node for optional anchor_bounds in normalized local coordinates
(X and Y ranges, origin bottom left). These describe anchors before effects,
not exact rendered pixels. Inspect nested groups and protected controls.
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

    "particles": """For new systems use edit_guide graph, including on empty comps.
Follow a Particles connection from pEmitter through forces to pRender.
Check the renderer mode. For falling dust use low emitter velocity, gentle
directional acceleration, low turbulence and friction to settle. Balance
lifespan against emission rate. The count can grow quickly. Prefer changing
one force at a time. Particle outputs are single consumer. Never branch
them. Use effects for a serial insert, then replay from the simulation start.
Use 2D motion only on an Image after the renderer.""",

    "shapes": """ShapeTree connections carry vector paths. sEllipse and sRectangle
can be styled and transformed upstream of sRender. Use sOutline with
WriteLength for drawing a contour. Put sTransform before sMerge for one
object or after it for the whole group. Render before compositing with
a 2D image. Image masks and shape paths use different ports.""",

    "scene3d": MODEL_ASSETS + """
Use edit_guide graph for new cameras, lights, primitives and renderers.
Follow DataType3D connections into Merge3D and Renderer3D.
Place Transform3D upstream of the merge to animate one object. Check
Transform3DOp.Pivot and rotation axes before keying a hinge. Moving a
whole scene can move the camera too. Lighting depends on the renderer.
Inspect the camera and object transforms separately. USD is a separate
domain. Use uShape, uCamera, uMerge and uRenderer for a new USD scene.
For classic 3D use MaterialInput via aux on Shape3D, or a Texture2DOperator
to convert an Image to MtlGraph3D for ImagePlane3D.""",

    "keying": """For a green screen, inspect the foreground branch before
the Merge. DeltaKeyer takes the foreground image, with optional Clean,
Solid and Garbage mattes. Ask for a screen sample if it is unknown.
View alpha to judge holes, hair and edge softness, then inspect spill
over the intended background. Never infer a successful key from a tool
response. Only insert on the subject branch.""",

    "tracking": """Choose Tracker for points, Planar Tracker for a flat
surface or Camera Tracker for a camera solve. Identify moving occluders
and choose a reference frame before analysis. Buddy cannot press Track
or synthesize missing tracking data. For a solved graphic preserve the
driver and insert a correction on the appropriate branch. Verify drift
at the start, end and any occlusion.""",

    "finishing": """For a glow isolate highlights first, choose the spread
and reduce Blend to integrate the result. Use color correction before
grain. Check clipping, alpha and working space. Do not assume the viewer
transform is baked in. Preserve a premultiplied edge by pairing AlphaDivide
with AlphaMultiply around color operations that require straight RGB.
For multiple effects on one wire draft a single chain in flow order.""",

    "routing": """For original 2D scenes with layered motion use edit_guide vectors.
Use use_comp_timing when requested and available. Draft all layers in one vectors call.
For native node requests use fusion_reference to check exact capabilities.
Use edit_guide graph for direct links, new branches and complete scenes.
Use edit_guide effects to insert supported nodes on an inspected wire.
Use nodes for existing controls, motion for additive animation on an
Image, vectors for layered artwork and fusion for titles and panels.
For unsupported operations explain the manual steps without executing
scripts, setting expressions, loading files or substituting unrelated edits.""",
}

GRAPH_GUIDE = MODEL_ASSETS + """
Inspect Fusion first. Draft one new node or a connected graph, even with
zero connections. Use only graph_creation types and values from fusion_reference.
Give a JSON object with target and nodes. Use an inspected graph_targets option.
For a detail added to an existing object, use target layer and ONLY the new
detail. Example for a pointed shape behind an existing circular layer:
{"target":"layer","connection":4,"position":"behind","nodes":[{"type":"sStar","values":{"Points":12,"Red":1,"Green":0.7,"Blue":0.1}},{"type":"sRender","inputs":[0]}]}
Replace 4 with the inspected layer connection index entering Merge.Foreground.
Set position to behind or above. Inspect the original mask for center and size
before placing new artwork. Adapt the shape's dimensions, position, style and
color to the actual layer. Use a Transform after sRender to position a centered
shape. If placement is unknown ask for clarification. The local Merge preserves
the original and its downstream motion. Do not recreate the subject, background
or other layers. No links, existing references or MediaOut changes in layer mode.
empty connects to unused MediaOut. overlay adds a Merge over existing MediaOut
(keep background transparent). branch leaves the result separate. Never use a
branch when the user wants a visible result and empty is available.
Nodes are in flow order from zero. Use exact type IDs. Read graph_creation in
fusion_reference for each unfamiliar node. inputs follows input_order, matching
input_types exactly. Each reference is an earlier new index or {"existing":3}
for an inspected source node. For multiple outputs use optional output on a
new node or existing reference. Use aux for optional secondary_inputs, for
example {"type":"Shape3D","aux":{"MaterialInput":0}} after MtlBlinn.
mask is shorthand for aux.EffectMask. Keep particles single consumer.
For a standalone node use branch and omit inputs.
To fill a free input on an EXISTING node inspect_fusion(node=N) first.
Use only its open_inputs with target branch and up to 16 links. Example
{"target":"branch","nodes":[{"type":"EllipseMask"}],"links":[{"source":0,"node":3,"input":"EffectMask"}]}
For existing-to-existing links, including an unused MediaOut.Input, set
"nodes":[] and use "source":{"existing":2}. Never overwrite a wire or create cycles. Use effects for an occupied serial wire.
Use values for static numbers, pairs [x,y] for points and whole numbers for
integers. animate maps other controls to keys and ease as in edit_guide nodes.
Up to 32 distinct controls per node and 32 animated controls in total.
For literal_text types pass plain text (max 500 characters) under text.
Example {"type":"TextPlus","text":"Sample","animate":{"Size":{"keys":[[0,0.02],[12,0.1]],"ease":"smooth"}}}
No scripts, settings, expressions, filenames, custom types or arbitrary ports.
Up to 40 new nodes, 3 particle streams, 3 renderers and one grid or duplicate.
Only an Image can feed MediaOut. Connect all nodes into the result or links.

Background, FastNoise, RectangleMask, EllipseMask, sEllipse, sRectangle,
pEmitter, Camera3D, Shape3D and lights start branches with no inputs.
Merge takes [background,foreground]. sMerge takes two shapes, sRender one.
Single-stream effects take one matching input. Use pMerge for two independent
streams. pRender makes 3D. Merge3D and uMerge take 2-16 scene inputs. Renderer3D
takes one scene. Include a Camera3D facing -Z. For lighting add lights and
set RendererSoftware.LightingEnabled to 1. Shape3D accepts optional shape
Plane (default), Cube, Sphere, Cylinder, Cone or Torus. Use SurfaceSphereInputs.Radius
etc. Shape dimensions are .001 to 20. Use MtlStdInputs.Diffuse.Color.Red etc.
New emitters use CubeRgn and ParticleStyleBlob. PreGenerateFrames is 0-120.
Example falling particle field over a floor. Adapt scale, drift, angle, colors,
lighting, camera, shapes and composition to the request.
{"target":"empty","nodes":[{"type":"pEmitter","values":{"Number":14,"Lifespan":150,"Velocity":0.013,"VelocityVariance":0.003,"Angle":270,"AngleVariance":8,"CubeRgn.Width":4,"CubeRgn.Height":0.3,"CubeRgn.Depth":3.4,"CubeRgn.Translate.Y":1,"ParticleStyle.Size":0.025,"ParticleStyle.SizeVariance":0.01}},
{"type":"pTurbulence","inputs":[0],"values":{"XStrength":0.003,"YStrength":0.0003,"ZStrength":0.002}},
{"type":"pRender","inputs":[1],"values":{"PreGenerateFrames":110}},
{"type":"Shape3D","shape":"Plane","values":{"SurfacePlaneInputs.Width":12,"SurfacePlaneInputs.Height":12,"Transform3DOp.Rotate.X":-90,"Transform3DOp.Translate.Y":-0.55}},
{"type":"Camera3D","values":{"Transform3DOp.Translate.Z":3,"AoV":35}},
{"type":"Merge3D","inputs":[2,3,4]},
{"type":"Renderer3D","inputs":[5]},
{"type":"Background","values":{"TopLeftRed":0.025,"TopLeftGreen":0.07,"TopLeftBlue":0.15}},
{"type":"Merge","inputs":[7,6]}]}
For overlay omit the last Background and Merge. Use nodes for later control
changes and effects for serial inserts. Never ask the user to paste templates."""

EFFECT_GUIDE = """Inspect the comp first. Use fusion_reference to check insertable
types, exact controls and limits. Give a single JSON object such as
{"connection":0,"effects":[{"type":"SoftGlow","controls":[{"control":"Gain","value":1.2}]},
{"type":"Blur","controls":[{"control":"XBlurSize","ease":"smooth","keys":[[0,0],[12,4]]}]}]}.
Use the inspected connection index, never a node index. 1-8 effects, in flow
order, matching the connection's domain (Image, ShapeTree, Particles or
DataType3D). Each takes controls (empty list for defaults, at most 12).
Each control has an absolute value or 2-128 keys at increasing integer frame
offsets from 0 to last with smooth or linear ease. Preserve existing motion
by adding downstream. Nothing is inserted until local review and approval.
No file, script, expression, pin name or replacement options. Scan again
after applying to adjust newly created nodes. Do not guess omitted IDs."""

NODE_GUIDE = """Use inspect_fusion to find the node, then inspect_fusion(node=N)
for each target. Use the current node indices, never connection indices here.
Return {"changes":[{"node":2,"control":"Blend","value":0.8},
{"node":3,"control":"Width","ease":"smooth","keys":[[0,0.2],[12,0.25],[24,0.2]]}]}.
This edits existing controls in place on ALL uses of the node. Only controls
listed under editable may change, once each, up to 32 per draft. Use absolute
numbers within limits, [x,y] for points, static whole numbers for integer
controls and a plain string up to 500 characters for plain_text. Existing
title text stays local. Use the user's requested wording. Use either value
or keys with ease smooth or linear. Two to 128 strictly increasing integer
offsets from 0 to last. For protected channels use motion on a connection.
Never replace existing curves, paths, expressions or modifiers. New keys
animate a previously static input. Keep its original value at boundaries
when appropriate. Do not supply names, code, expressions or arbitrary fields."""

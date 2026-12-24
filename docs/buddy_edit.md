# Editing in Ask Buddy

Open Ask Buddy on Windows and describe a Fusion edit or a color grade. Pick your model under Settings > AI > Chat assistant. Drafts appear in chat or in its inspector. Stop cancels an in-progress request.

Review the target and proposed changes before applying. Enable project changes in the chat settings or from the review card. Keep a backup of important work. Attachments you send with a question go to the selected model. The separate grade card's frame capture and reference match run locally.

## Color

1. Open the Color page and pause on the intended clip with a clean local grade. Use a single node stack layer and normalized SDR material.
2. Describe a grade in chat. Buddy uses a bundled serial node template and creates a new local version when you apply.
3. Choose **Capture frame** for a preview, or **Match reference** to compare the current frame to a still. Buddy exports a temporary PNG and removes it after reading. Refine the result with Primary trims or a request such as “Cool the shadows, keep the midtones neutral and add a subtle bleach bypass.” Use Strength to blend the parameter changes toward neutral.
4. For creative nodes, choose a writable folder already registered in Resolve's LUT locations. **Apply** saves a 33-point RGB cube per look, refreshes the LUT list, creates a new local grade version and applies the corrections. Keep these files and transfer them with the grade. A failed apply can leave LUT files and an incomplete version. Buddy attempts to switch back to the original version.
5. Check the active version, image and scopes in Resolve. Toggle each node to judge its contribution. Return to the original local version to undo the grade. A successful API response does not verify rendered pixels.

### Node order

| Node | Control |
| --- | --- |
| 1 · Exposure | Equal RGB slope. One stop doubles encoded signal values. |
| 2 · Balance | Warmth changes red and blue in opposite directions. Tint adjusts green. |
| 3 · Contrast | Slope and offset around a 0.45 pivot. |
| 4 · Saturation | Global ASC CDL saturation. |
| Tone curve | Smooth offsets across five brightness regions, including lifted blacks and highlight compression. |
| Bleach bypass | A digital approximation using a contrast curve and reduced chroma. Silver controls desaturation. |
| Hue selection | Adjust a feathered hue range with rotation, saturation and lightness. Near-neutrals receive less change. |
| Split tone | Shadow, midtone and highlight hues and chroma with adjustable pivot and overlap. |

Creative nodes follow the primaries in the order shown, skipping disabled looks. The controls generate independent LUTs. To revise a look, adjust it in Buddy and reapply from a clean version. The model cannot run arbitrary commands.

### Matching and limits

Match reference compares trimmed luminance, spread, channel balance and chroma. Optional tonal matching estimates remaining colour differences in three brightness bands. A manual split tone replaces that estimate. Similar subjects, lighting and framing give a better starting point. The algorithm cannot recognise faces, distinguish a colour cast from a large coloured object or infer camera transforms.

The preview uses a small display-referred RGB image. The LUTs operate within 0–1 and can clip values outside that range. Check the actual working space at the node, especially in colour-managed projects. Log, HDR, tracked windows, spatial masks, noise reduction, grain and native effect controls are outside this preview.

## Fusion node support

Ask Buddy can look up a node without opening a project. Try “Which should I use
for a green screen?” or “How does Soft Glow's threshold work?” The reference
loads matching entries and focused passages from your local manual. A reference
entry can describe features your edition does not have.

With project reads enabled on Windows, ask for a specific edit, for example
“Add a soft glow to the title before it merges over the footage” or “Add gentle
turbulence to the particle stream.” Buddy can inspect the graph without a
selection. It shows the exact connection and proposed controls before applying.
Each chain contains up to eight effects on one image, vector shape, particle
or 3D connection. Particle effects stay in series. Edits to existing nodes
affect every use of that node. Review shared branches carefully.

For a new scene, open a Fusion composition and describe what to build.
An unused MediaOut is enough. Ask Buddy can create individual tools or
connect up to 40 new nodes, including masks, generators, 3D primitives,
materials, textures, lights, cameras, particle streams, USD and renderers.
Ask for animation as part of the same draft. For example, “Extrude a star,
give it a blue material and turn it 90 degrees over one second.”
You can also ask Buddy to connect existing nodes or add a new mask to a
free input. Buddy checks port types, rejects cycles and leaves occupied
inputs alone. Use a serial insert to add an effect to an occupied wire.
Particle outputs can feed only one consumer. **Build Fusion graph**
shows the connections and settings. Check whether the proposal uses an
empty output, leaves a separate branch, or adds a Merge over the existing
image. Choose **Review in Fusion** and confirm **Apply**. You can then ask
for changes to individual supported controls.

Buddy accepts bounded numbers, point coordinates, selected whole-number
settings and plain title text. Text+, Text3D, sText and the first MultiText
entry accept plain wording when the text input is free. The existing words
stay local for review. The Inspector can further restrict these edits. Existing curves, modifiers, expressions and connections
stay protected. Buddy checks the graph again, saves a local backup and groups
changes for Undo. Rescan after applying. Check the result in the viewer and
play particle simulations from the beginning. Analysis buttons, scripts, files,
external plug-ins and arbitrary graph routing are outside this workflow.

## Fusion

### Working on an open composition in Ask Buddy

With project reads enabled, ask for a change directly. For example, “Find the blue disk and give it squash and stretch on each landing. Keep the existing hop.” Buddy can inspect the wiring, mask dimensions, fill color, supported control values and numeric key timing. It uses numbered nodes and connections. Names stay local unless you choose **Share Fusion node names once**. If several targets fit, describe which one you mean.

**Fusion motion** adds a Transform on the chosen image connection. Independent X and Y scales allow squash and stretch before an existing animated position. **Fusion nodes** edits supported static controls in place or adds keyframes to them. This affects all uses of the node. Controls with expressions, existing keys or modifiers are protected. Internal group nodes and unsupported controls are excluded.

Check the proposed values and target, then use **Review in Fusion** and confirm. Buddy checks the active comp and wiring, saves a local backup and groups the changes for Undo. A changed target can require a new inspection. Project writes still need your approval.

### Vector drawings

Ask for original artwork or animation, then play or scrub the preview and review the target before applying. To revise the pending drawing, describe the adjustment in the same conversation.

Ask Buddy uses a budget of 2,048 drawing nodes per scene. Each layer or group uses two for its background and merge. Each closed contour uses one mask. Each animated layer or group reserves six more for its motion path and curves. The artboard, layout labels and optional macro copy sit outside that estimate. Large scenes can take time to build and render.

For example, ask for a grid of 20 by 16 windows with one shared fill and motion. Buddy can describe all 320 windows in one rectangle layer using `"repeat":[20,16,24,32]`. The first two values count columns and rows including the original. The last two set the horizontal and vertical spacing in pixels between origins. Use non-overlapping rectangles or ellipses. Keep details that need their own motion or color on separate layers.

The designer supports six levels of nesting and 32 keyframes per animated layer. Shapes can be rectangles, ellipses or closed paths with straight, quadratic and cubic segments. A group can move, rotate, scale and fade with its children. For a moving shape or a group of static shapes that slides without rotating or scaling, Buddy moves the masks before filling them. This keeps the parts that start outside the frame visible as they enter. Buddy samples the centre of an off-axis rotation at each frame so the pivot follows the preview. Check the render in Resolve. To update a graph built with an older version, reopen the drawing and apply or export it again.

The drawing format accepts data only. Buddy generates the Fusion instructions locally.

### Edit an existing composition

Combine up to eight transforms, pans, Text+ titles and rectangular panels. Timing is in frames from the composition render start. Open the Fusion composition with one MediaOut and choose **Review target**. The default builds a separate branch. **Connect result to MediaOut** inserts the new nodes into the output. Check the result in the Fusion viewer and on the timeline before rendering.

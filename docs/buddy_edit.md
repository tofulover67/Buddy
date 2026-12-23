# Buddy Edit

Buddy Edit is a Windows preview. Find it in the sidebar or under More tools. Choose Fusion or Color. Each mode keeps its own draft until you clear it or close Buddy.

For natural language requests, pick a chat model in Settings → AI → Chat assistant. To use your ChatGPT subscription, choose **Codex (ChatGPT)** and select **Sign in with ChatGPT** if needed. Leave Model blank for the Codex default. Buddy sends the request, recent clarification and proposed adjustments to that model. It keeps frame captures, reference images and measured reference corrections local. Color controls and image matching work without a model.

Expand **Thinking** above the prompt to follow the edit. Codex can send short public updates before the draft arrives. Buddy also identifies layers, animation timing and grade adjustments in the incoming draft. These are provisional. In Live vectors, the separate count of layers built advances only after Fusion confirms their connections. The animated dots and elapsed time remain visible when collapsed. Some providers return the whole response at once. The timer measures the entire request, including any correction pass. With Codex, the panel shows when the request is accepted and when updates pause for 15 seconds. Each sign of generation progress resets the ten-minute inactivity timeout. Use **Stop** to cancel.

When project changes are off, a banner appears at the top of Buddy Edit. You can still preview grades and save animations. To use Live vectors or apply an edit, save a copy and select **Enable project changes** in the banner or in Ask Buddy’s settings. This shared permission requires typed confirmation. Enabling it leaves your draft untouched. Review the target before pressing Apply. Test on a disposable project first.

## Color

1. Open the Color page, pause on the clip and start with a clean local grade. Use a single node stack layer and normalised SDR material. Check that the current video item at the playhead is the intended clip.
2. Prepare four empty, unshared serial correctors plus one per creative look. Leave labels blank or use the exact names in the plan, in order. An eight-node blank graph works for every combination. Buddy checks the number, labels and reported tools, but cannot verify wiring, shared status or every grade parameter.
3. To reuse the graph, grab a still of the empty setup and export it from the Gallery. Choose its DRX file in Buddy Edit. With this template the target can start with a single clean node. Use a trusted template without shared nodes, LUTs, windows, sizing changes or effects.
4. Choose **Capture frame** for a preview, or **Match reference** to compare the current frame to a still. Buddy exports a temporary PNG and removes it after reading. Refine the result with Primary trims or a request such as “Cool the shadows, keep the midtones neutral and add a subtle bleach bypass.” Use Strength to blend the parameter changes toward neutral.
5. For creative nodes, choose a writable folder already registered in Resolve's LUT locations. **Apply** saves a 33-point RGB cube per look, refreshes the LUT list, creates a new local grade version and applies the corrections. Keep these files and transfer them with the grade. A failed apply can leave LUT files and an incomplete version. Buddy attempts to switch back to the original version.
6. Check the active version, image and scopes in Resolve. Toggle each node to judge its contribution. Return to the original local version to undo the grade. A successful API response does not verify rendered pixels.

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

### Live vectors

Open the clip in Fusion. It needs a single composition starting at frame zero and one MediaOut. Enable project changes in Buddy Edit or Ask Buddy. Type a drawing prompt, select **Live vectors** and confirm the target. Keep that clip open. Buddy validates each complete top-level layer or group and builds it in Fusion as the model responds. A group arrives as one layer, so a detailed first group can take time to appear. Providers that buffer replies may deliver all the layers together. Look below the existing nodes in the Fusion flow for the new branch. **Plan edit** and **Design vectors** wait for you to review and apply the draft.

**Stop** cancels the request and prevents further steps. A layer already being written can finish. Each step has its own undo group. The previous output stays connected through a Dissolve named with the suffix **Original**. Set Mix to 0 to return to the previous image and 1 to see the new drawing. Revisions create new branches from the drawing data. They do not read back hand edits from Fusion.

Buddy saves a local .comp backup before building and keeps the drawing after Apply. **Backups** opens the recovery folder. After **New edit** or a restart, **Restore drawing** brings the last saved drawing back into the preview. Generated drawings and composition backups can contain project information and stay on this computer.

### Design vectors

Choose **Also create a CustomTool macro** to add a standalone copy beside the editable graph. On the **Version** Dissolve, Mix 0 shows the editable layers and Mix 1 shows the macro. The copies are independent. This Fusion macro contains the drawing, curves and a CustomTool. Select it to adjust position, scale, rotation, playback speed and delay in frames. Each animated layer or group gets a motion slider. Set it to 0 to hold its first pose, 1 for the original motion or above 1 to exaggerate it. Child animations still run when you freeze a parent.

Click **Apply to open Fusion comp** above the prompt, check the clip name and confirm **Apply**. Leave the checkbox off for individual masks and curves. Apply uses the target clip’s size and duration.

**Save animation** works with project changes off. Choose **Buddy drawing (.json)** to keep the draft for later. Choose **Open drawing** in an empty Fusion draft to reopen it. Choose **Fusion macro (.setting)** for a single node, **Editable Fusion nodes (.setting)** for individual nodes, or **Fusion composition (.comp)** for the full composition with MediaOut. Drag a .setting file into the Fusion node editor and connect its output. The export uses a 1920 × 1080 canvas starting at frame zero and covers at least 150 frames or through the last key, whichever is longer.

For a preview before writing to Fusion, type a request, then select **Design vectors**. Try “Draw a sailboat rocking gently as its pennant flutters.” The model receives the request and a general drawing format. It chooses the shapes, palette, layer order, groups, pivots and keyframes. No existing character artwork is supplied.

Play or scrub the draft. Expand **Model drawing and keyframes** to inspect the exact drawing data. Use **Revise design** to send that draft and a follow-up instruction back to the model. If the drawing has a format error, Buddy asks for one corrected response. Review the result before applying. The preview uses a 1920 × 1080 artboard and 30 fps. Motion is specified in frames, so give a frame range for a shorter clip or a different rate.

With an image-capable chat provider, **Review with vision model** sends six frames from the generated preview for a visual correction pass. This uses only the draft canvas and does not capture Resolve. Check the revised draft before applying it.

For complex scenes the model can request one extra response to add missing foreground layers. Live vectors can also use this pass if the response cuts off after a complete layer. Buddy validates the additions together with the existing layers before building them. This can use more model tokens. If the result still misses a detail, describe it with **Revise design**.

The designer supports up to 128 layers including groups, six levels of nesting, 256 filled contours, and 32 keyframes per animated layer. Shapes can be rectangles, ellipses or closed paths with straight, quadratic and cubic segments. A group can move, rotate, scale and fade with its children. For a moving shape or a group of static shapes that slides without rotating or scaling, Buddy moves the masks before filling them. This keeps the parts that start outside the frame visible as they enter. Buddy samples the centre of an off-axis rotation at each frame so the pivot follows the preview. Check the render in Resolve. To update a graph built with an older version, reopen the drawing and apply or export it again.

**Apply** uses the same layer builder as Live vectors. The drawing format accepts data only. Buddy generates the Fusion instructions locally.

### Edit an existing composition

Combine up to eight transforms, pans, Text+ titles and rectangular panels. Timing is in frames from the composition render start. Open the Fusion composition with one MediaOut and choose **Review target**. The default builds a separate branch. **Connect result to MediaOut** inserts the new nodes into the output. Check the result in the Fusion viewer and on the timeline before rendering.

"""Tool walkthroughs in reading order. Each step is a CSS selector, a title
and a paragraph. Only steps with a visible target are offered (buddy.js),
so tools with several panels can keep their shared controls in one place.
Use the tool_id of the actual web page, including for nested tools.
"""

TOURS = {
    "manual_chat": [
        ("#input", "Ask Buddy",
         "Ask about DaVinci Resolve or describe an edit. You can review proposed changes before applying them."),
        ("#attach", "Attach a reference",
         "Add a screenshot or a clip to give your question context. For video, click the attachment to narrow "
         "the range and resample the frames. A cloud model receives the images you send."),
        (".agentOptions", "Show thinking summaries",
         "Turn this on to see public summaries when the model provides them and recent tool activity. "
         "You can change the setting before your next question."),
        ("#send", "Send a question",
         "Choose your model in Settings > AI. While Buddy answers, you can stop it or send a correction. "
         "Interrupting restarts the request and may repeat a tool call."),
        ("#stop", "Stop an answer",
         "Stop the current answer to change direction. Check recent tool activity before asking Buddy "
         "to repeat anything it already completed."),
        ("#checkup", "Check project",
         "Compare the open timeline with its footage. Ask about any differences in frame size or frame rate "
         "before changing project settings."),
        ("#explain", "Explain clip",
         "Select a clip in Resolve or park the playhead over one. Ask Buddy can use that clip as the starting "
         "point for an explanation."),
        ("#inspectorToggle", "Inspector",
         "Keep previews and proposed edits beside the chat. Check the affected clips and settings before "
         "pressing Apply. Read the warning on changes that Buddy cannot reverse."),
        ("#history", "Chats",
         "Search saved conversations, reopen one or rename it. Start a new chat to change topics and use the "
         "arrows to revisit recent conversations."),
        ("#export", "Save a conversation",
         "Export the current exchange as Markdown to keep formatting or plain text for notes. Check for "
         "project details before sharing the file."),
    ],
    "audit": [
        ("#choose", "Choose checks",
         "Expand this list to decide what matters for delivery. Look for offline media, missing fonts, gaps, "
         "flash frames, disabled tracks, leftover markers and subtitle problems."),
        ("#check", "Check timeline",
         "Open Resolve with a project and a timeline, then press Check timeline."),
        ("#summary", "Read the results",
         "Use the totals to decide what to inspect first. A warning can be intentional, such as a shot "
         "recorded at a different frame rate for slow motion."),
        ("#sound", "Loudness",
         "Choose a delivery target before measuring. Buddy renders the mix to check its loudness and peaks. A "
         "clean average can still hide a peak above the target."),
        ("#groups", "Inspect a finding",
         "Jump to the affected frame and review the proposed fix. Closing a gap can shift later clips on "
         "several tracks. Run the check again after editing."),
        ("#passed", "Passed",
         "Review which checks ran successfully. A check excluded under Choose checks tells you nothing about "
         "the timeline."),
    ],
    "project_setup": [
        ("#bin-text", "Nest your bins",
         "Type one bin per line. Each leading > represents one level of nesting.\n\n"
         "Footage\n>Camera A\n>>Day 1\n>>Day 2\n\n"
         "Press Tab to add a > at the start of the current line. Shift+Tab removes one."),
        ("#bin-tree", "Check the hierarchy",
         "In the example, >Camera A goes inside Footage. Both days start with >>, so they sit at the same "
         "level inside Camera A.\n\nCheck the indentation in your preview before creating the bins. Reset replaces "
         "your list with the starter layout."),
        ("#create-bins", "Create bins",
         "Check the open project first. This builds the previewed structure in the Media Pool. Use Import "
         "folder instead if a folder tree already exists on disk."),
        ("#choose-folder", "Import folder",
         "Bring a whole folder from disk into the Media Pool. Its subfolders become bins, and the media in "
         "each lands in the matching bin."),
        ("#rescan", "Refresh the count",
         "Scan again if you added or removed files after choosing the folder. Check the source path and totals "
         "before importing."),
        ("#dest", "Choose a parent bin",
         "Choose Master to start at the top of the Media Pool. To nest the import under an existing bin, open "
         "that bin in Resolve and choose the current bin here."),
        ("#import-go", "Import",
         "Buddy builds the bins and imports the media. Check Activity for files that could not be imported "
         "before running it again."),
        ("#pop-bin", "Populate timeline",
         "Put every clip in the bin you have open in Resolve onto a timeline, without selecting and dragging. "
         "This follows whichever bin you open."),
        ("#pop-recursive", "Include bins inside it",
         "Enable this to include clips in nested bins. Check the clip count, especially if you started at "
         "Master."),
        ("#pop-go", "Add to timeline",
         "Follow the arrow from the source bin to the destination timeline. Check both names before adding the "
         "entire batch."),
        ("#tl-refresh", "Refresh",
         "Read the open timeline again after changing clips in Resolve. Make sure the camera and recorder "
         "tracks you want to line up are present."),
        ("#method", "Sync by",
         "Use timecode for devices with matching clocks. Use waveform matching for recordings with overlapping "
         "sound. Reading the audio requires ffmpeg."),
        ("[data-action=assemble]", "Sync everything",
         "Buddy lines up the clips, packs them onto tracks and shifts them to the start of a new timeline. The "
         "original stays intact."),
        ("#steps-toggle", "Work in stages",
         "Expand puts clips on separate tracks. Align uses timecode. Sync audio matches loose recordings. "
         "Collapse packs tracks and Shift moves them left. Check the silent audio and gap options before "
         "running a step."),
        ("#remove-gaps", "Shift left",
         "Slide every set of footage left until it touches the one before – no gaps anywhere, sync within each "
         "set unchanged. Creates a new timeline."),
        ("#proxy-scope", "Which clips",
         "Choose the Media Pool selection, open bin, current timeline or entire project. With no timeline "
         "clips selected, Current timeline includes every clip on it. A bin can include its sub-bins."),
        ("#proxy-resolution", "Proxy resolution",
         "Lower resolution saves space. Pick a format below that your editing machine plays smoothly. The "
         "format hint explains the tradeoff between file size and decoding work."),
        ("#proxy-location", "Where proxies go",
         "Keep proxies next to the originals or choose one folder. A shared folder keeps the source folder "
         "structure so identically named files stay separate."),
        ("#proxy-go", "Make proxies",
         "Check the scope before starting a large batch. Buddy uses ffmpeg to render proxies and links them in "
         "Resolve. Compatible proxies already on disk can be reused."),
        ("#proxy-mode", "Playback",
         "Prefer proxies for editing, camera originals for a quality check, or proxies only when an original "
         "is missing. This choice affects playback across the project."),
        ("#proxy-check", "List clips",
         "Review linked, missing and absent proxies. Relink offline searches a folder for moved files. Select "
         "individual rows to change links or make only the proxies you need."),
        ("#metadata-load", "Load selected clips",
         "Select one or more clips in Resolve's Media Pool, then load the selection. No separate bin is "
         "needed."),
        ("#metadata-fields", "Choose fields",
         "Check the fields to apply to every loaded clip. Unchecked fields keep each clip's existing value. "
         "Mixed means the selected clips have different values."),
        ("#metadata-apply", "Apply metadata",
         "Check the number of changes. A checked empty field clears that value on every loaded clip. Name "
         "changes what Resolve displays and leaves the file on disk alone."),
    ],
    "automation": [
        ("#new", "New",
         "Make an automation with New – say, Import a folder › Make proxies › Put the bin on a timeline › "
         "Sync."),
        ("#list", "Automations",
         "Pick a saved sequence to edit it. Give each one a name that describes the result. Duplicate it "
         "before trying a variation."),
        (".au-editor", "Build the sequence",
         "Add a step from a tool, then set its options. Mark inputs that vary between runs to be asked each "
         "time. Order matters because a step may use the bin or timeline opened by the previous one."),
        (".au-step-tools", "Order the steps",
         "Move a step up or down, or remove it. Check that each step has its input ready before it runs. For "
         "example, populate the timeline before syncing it."),
        (".au-run-btn", "Run",
         "Review the project and any prompts before starting. Watch the log for progress. If a step fails, fix "
         "its input and resume there to avoid repeating completed work."),
        (".au-run-head", "Progress",
         "Stop to interrupt the sequence. Check the last completed step before resuming. Earlier steps may "
         "already have changed your project."),
    ],
    "asset_manager": [
        ("[data-action=add_files]", "Build your library",
         "Drag in the music, sound effects, logos and footage you reuse – or add them."),
        ("#categories", "Filter by type",
         "Narrow the library to a media type, then search by name. Clear the search and return to all types to "
         "see everything again."),
        ("#describe", "Search by description",
         "Describe what you see or hear, such as rain on a window. Only assets Buddy has already examined can "
         "appear in this search."),
        ("#toolbar-folders", "By folder",
         "Expand the folders to see where files live on disk. Collapse them to scan the folder names or add a "
         "new folder to the library."),
        ("#new-project", "Projects",
         "A project is a named set of assets from your library – one per client or job."),
        ("#add-existing", "Add from library",
         "Choose existing library items to collect here. You can also add files or folders directly. Use the "
         "project picker to switch sets, rename one or delete it."),
        ("#list", "Select assets",
         "Click an asset to preview it. Ctrl or Shift for several."),
        ("#stage", "Preview",
         "Check the picture and file information before importing. For audio or video, scrub to a useful "
         "moment, press Space to play or pause and adjust the preview volume."),
        ("#refresh", "Check files",
         "Refresh after moving files on disk. Removing an item from the library also removes it from its "
         "projects and leaves its file on disk."),
        ("#import", "Import",
         "Select the assets you want, then import them into the open Resolve project. Check Activity for the "
         "outcome of the batch."),
    ],
    "footage_search": [
        ("#status", "Index the Media Pool",
         "Check the project, refresh after adding media and index the clips. Reading footage needs ffmpeg. The "
         "progress line shows how much of the project is searchable."),
        ("#query", "Describe the shot",
         "“A drone shot over water”, “two people shaking hands”, “a close-up of hands typing”. Only indexed "
         "clips can be found."),
        ("#results", "Choose a match",
         "Compare thumbnails, bins and times. Find in Media Pool reveals the source. Place adds a short "
         "section at the playhead on a track above V1."),
        ("#reload", "B-roll",
         "Transcribe the timeline in Subtitles first. Buddy then suggests footage for what's said, line by "
         "line."),
        ("#lines", "Match a line",
         "Compare each suggestion against the words and time beside it. Reveal the source to inspect a longer "
         "take or use Place to cover that line."),
    ],
    "image_importer": [
        ("#bin-name", "Import into bin",
         "Name the destination in the Media Pool. Check the open Resolve project before sending a batch."),
        ("[data-action=choose_folder]", "Save folder",
         "Choose a persistent folder. Pasted and dropped images are saved here and Resolve needs those files "
         "to stay available after import."),
        ("[data-action=paste]", "Paste",
         "Copy an image, image files or an image link and paste here. You can also drag files onto the gallery "
         "or browse with Add files."),
        ("#gallery-head", "Review the gallery",
         "Select unwanted images to remove them, or clear the queue to start over. Removing items from the "
         "list leaves their saved files on disk."),
        ("#to-assets", "Also save to Asset Manager",
         "Add the selection to your reusable library. With nothing selected this includes every image, so "
         "check the count first."),
        ("#import", "Import",
         "Send the images to the chosen bin. Review Activity for skipped files or connection problems before "
         "importing again."),
    ],
    "svg_importer": [
        ("#comp", "Fusion composition",
         "Open the destination clip on the Fusion page. Refresh to check its dimensions and frame rate. Buddy "
         "reads both again during conversion."),
        ("#kinds", "Choose artwork",
         "Choose SVG for vector artwork or Lottie for animation. Lottie shape layers and transforms become "
         "Fusion nodes and keyframes. Check the details for skipped features such as trim paths."),
        ("#files-card", "Queue files",
         "Drop artwork here or add files or a folder. Several files come in side by side in one paste. Clear "
         "empties the queue."),
        ("[data-option=scale]", "Size",
         "Native maps each SVG pixel to one composition pixel. Fit scales the artwork to the composition. "
         "Choose a horizontal or vertical node layout below."),
        ("#consolidate-box", "Master Controller",
         "Collect solid colours on one controller to recolour the artwork from a single set of swatches."),
        ("#convert", "Convert & copy for Fusion",
         "Convert the queue, then paste into the Fusion node editor. Read the result and details before "
         "connecting the new nodes to your composition."),
    ],
    "batch_clip_renamer": [
        ("#scope", "Choose clips",
         "Work on the open bin or just the selected Media Pool clips. Refresh the preview after changing the "
         "selection in Resolve."),
        ("#fields-sequential", "Sequential numbering",
         "Enter a shared base name and the first number. Check the first and last rows to see how the sequence "
         "will read in the bin."),
        ("#fields-replace", "Find & replace",
         "Find the repeated part of a name. Leave the replacement blank to remove it. Match case limits the "
         "change to the exact capitalisation you typed."),
        ("#preview", "Preview",
         "Compare old and new names. Show only changes to isolate affected clips and check for duplicates "
         "before renaming."),
        ("#rename", "Rename",
         "Only the clip names change – your media files on disk are never touched."),
        ("#undo", "Undo",
         "Use Undo to reverse the last rename. Check Activity to see which clips Resolve could update."),
    ],
    "media_relink": [
        ("#mode", "Choose the operation",
         "Fix offline media leaves working links alone. Move to a new location also considers online clips, so "
         "use it when switching to another copy of your media."),
        ("#scope", "Choose clips",
         "Limit the scan to the open bin, current timeline or selection, or search the entire project. The "
         "current bin excludes sub-bins."),
        ("#scan", "Scan project",
         "Read the file paths Resolve uses. Review the missing files before searching. If the project or "
         "selection changes, scan again."),
        ("#search", "Search a folder or drive",
         "Start with the narrowest folder likely to contain the files. Expand to the whole drive if necessary. "
         "Cancel stops the search before relinking."),
        ("#results", "Compare paths",
         "Check the previous and proposed locations. When filenames repeat, choose the right copy. Pick for "
         "all applies a choice to clips with the same candidate folders."),
        ("#relink-selected", "Relink selected",
         "Try a small selection and verify it in Resolve before using Relink all. Review Activity for "
         "unmatched files or failed links."),
    ],
    "dailies": [
        ("#refresh", "Refresh Media Pool",
         "Read the open project's bins and clips again after importing footage. Use the source menu below to "
         "narrow the review."),
        ("#source", "Source",
         "Review the whole pool, a bin or a named source. Include sub-bins when needed and use the media "
         "filter to restrict what plays."),
        ("#new-source", "New source",
         "Collect a custom review reel. Add clips, rename the source or remove clips from it to refine the "
         "set."),
        ("#play", "Play source",
         "Space starts or pauses continuous playback. Tap L to speed up or J to reverse. K stops, and K with J "
         "or L steps a frame. Previous and Next skip whole clips."),
        ("#strip", "Playback position",
         "Use Clip viewer for one shot or Source viewer for the whole sequence. Drag to scrub, scroll to pan, "
         "use Alt+scroll to zoom and Fit to see it all."),
        ("#transcript-language", "Transcript",
         "Choose the spoken language when automatic detection misses it. For multilingual clips, choose the "
         "languages you expect. Add to log copies the transcript into the review notes."),
        (".tag-buttons", "Tag in Resolve",
         "Outside a text field, G marks a good take, R rejects it and U removes the tag. Use these marks to "
         "find selects in Resolve."),
        ("#log", "Review notes",
         "Write your notes for the current clip and choose a colour. Enter in the log moves to the next clip."),
        ("#apply", "Apply notes to Resolve",
         "Review the pending count before sending notes to the Media Pool. Check the save status before moving "
         "on."),
    ],
    "text_animator": [
        ("[data-tab=favorites][aria-selected=true]", "Favorites",
         "Use the heart on any preview to keep it here. Click it again to remove that shortcut. Search and "
         "filters still apply to your saved set."),
        ("#q", "Find a preset",
         "Search by name or narrow the gallery by pack and kind. Select a preview to see it larger. The heart "
         "adds a shortcut to Favorites."),
        ("#way", "Put on",
         "Choose which part of the clip gets the motion. Preview the speed and, when offered, override the "
         "original direction with an arrow."),
        ("#unit", "Animate by",
         "Animate the whole clip or split Text+ into lines, words or letters. Stagger controls the delay "
         "between units. Order decides which starts first."),
        ("#apply", "Apply to selected",
         "Check the Resolve selection above the button. Apply adds the motion. Use Update framing after a "
         "framing change or Remove to clear the motion."),
        ("#ed-base", "Editor",
         "Start from a preset. Give the variation a name and set its duration. Use Revert to discard edits to "
         "the current version."),
        ("#ed-stage", "Preview",
         "Play the motion and watch the time display. Compare the first and last frames before changing the "
         "curve."),
        ("#ed-channels", "Channels",
         "Choose the property to edit. Use the graph to adjust keyframes, then Fit to bring the curve back "
         "into view. Undo and Redo let you compare edits."),
        ("#ed-graph", "Edit keyframes",
         "Double-click the curve to add a key. Drag a box to select several. Hold Shift to move them only "
         "in time or Alt to move a handle independently. Delete removes the selected keys."),
        ("#ed-saveas", "Save a variation",
         "Save a copy to keep the starting preset. Update changes the saved version. You can also apply the "
         "current unsaved motion with the options chosen in Previews."),
        ("#hl-stage", "Highlight",
         "Preview how the emphasis moves through a Text+ clip. Play it against the spoken rhythm to decide "
         "whether the box or the word should stand out."),
        ("#hl-look", "Look",
         "Choose the highlight style, then adjust box and word colours, shape and motion. Use Pop to add "
         "emphasis to the active word."),
        ("#hl-apply", "Apply",
         "Check which Text+ clips are selected. Apply the look to those clips or remove it to return to plain "
         "text."),
        ("#hl-strip", "Timing",
         "Select a word and set its start at the Resolve playhead to advance to the next word. Scrub to check "
         "the sequence. Reset restores automatic timing."),
        ("#ti-looks", "Titles",
         "Choose a look as a starting point, then type the title. Select individual words to refine their "
         "appearance in the inspector."),
        ("#ti-stage", "Preview",
         "Check the title over a background and use the guides for placement. Loop playback while comparing "
         "the entrance, hold and exit."),
        ("#ti-insp", "Inspector",
         "Adjust the selected text and its appearance. Check the whole title again after changing a single "
         "word to catch spacing and alignment issues."),
        ("#ti-lanes", "Timeline",
         "Set the total length and stagger the entrances. Move individual words in the lanes. Even out returns "
         "them to the stagger and lines their exits up."),
        ("#ti-curves", "Curves",
         "Switch between In and Out, pick a channel and shape its motion. Fit brings the curve into view. "
         "Reset restores the built-in curve."),
        ("#ti-place", "Place",
         "Save a reusable look before placing the title. Check the destination beside the button and refresh "
         "after switching timelines."),
        ("#zm-empty", "Zoom",
         "Select a single video clip in Resolve to design a zoom. With zooms copied, select several clips to "
         "reuse the same timing or stretch it to each clip."),
        ("#zm-paste-many", "Paste zooms",
         "Keep the same times to match identical cues, or stretch the zooms across each destination clip to "
         "account for different lengths."),
        ("#zm-stage", "Framing",
         "Scrub to a frame. Switch to Framing to drag the crop over the full picture, then Result to see the "
         "output. Graded previews the colour from Resolve."),
        ("#zm-kinds", "Choose a zoom",
         "Choose a motion and add framing points at important moments. Adjust scale, tilt and shake, then "
         "fine-tune bounce or pulse timing when available."),
        ("#zm-track", "Timing",
         "Scrub the ruler and check each zoom's start and end. Step one frame at a time to check the landing "
         "and remove any unwanted zoom."),
        ("#zm-copy", "Copy zooms",
         "Reuse this set on other clips. Pasting replaces their zooms. Remove zooms clears the current clip's "
         "entire set."),
        ("#zm-apply", "Apply",
         "Check the selected clip and play the result through once before sending the zooms to Resolve."),
        ("#tr-grid", "Transitions",
         "Pick a transition and play its preview. Check the cuts listed above before applying the same "
         "transition to several edits."),
        ("#tr-feel", "Feel",
         "Ease smooths both ends. Hit emphasises the cut, Swing pulls back before overshooting and Bounce adds "
         "movement after landing."),
        ("#tr-length", "Length",
         "Set the duration, adjust the strength and compare with and without blur. Colour choices appear for "
         "transitions that use a tint."),
        ("#tr-apply", "Apply",
         "Apply to the indicated cuts and play them back in Resolve. Use Remove to take transitions off those "
         "cuts."),
    ],
    "design": [
        ("#edit-designs", "Designs",
         "Start a new design or open a saved one. Name this version and save a copy before trying a different "
         "layout. Undo and Redo step through edits."),
        ("#tools", "Draw on the canvas",
         "Choose a shape, text or an image and place it on the stage. Select an object to reveal its position, "
         "size and appearance controls."),
        ("#layers", "Layers",
         "Select overlapping objects by their layer. Move a layer up or down to change what covers it. Group "
         "related pieces to move them together."),
        ("#rulers-toggle", "Rulers",
         "Toggle rulers for alignment. Zoom in for precise adjustments, then fit the canvas to judge the full "
         "design."),
        ("#canvas-group", "Canvas",
         "Set dimensions and duration or match the current timeline. Check the output size before positioning "
         "text or importing pictures."),
        ("#place-group", "Position and size",
         "Use the box fields for precise placement. Link dimensions to keep proportions, adjust corners and "
         "use alignment controls for a consistent edge."),
        ("#layout-group", "Auto layout",
         "Choose a flow direction for the group, then tune padding and alignment to keep spacing consistent as "
         "content changes."),
        ("#fill-group", "Fill",
         "Pick a solid colour or edit gradient stops. Use Stroke for the edge and Effects for depth. Inspect "
         "text at output size before placing it."),
        ("#edit-components", "Components",
         "Make a component from a selection to reuse it in this design. Edit the main component to update "
         "linked instances or detach one for a local change."),
        ("#add", "Add to timeline",
         "Position the playhead in Resolve. Add builds the design as Fusion nodes. Use Replace only when you "
         "intend to update the design Buddy placed there before."),
    ],
    "interactions": [
        ("#kinds", "Add a shape",
         "Choose a button or card and place it on the stage. Select an existing shape to edit its label, "
         "corner radius, colour and stacking order."),
        ("#g-picked", "Choose what reacts",
         "Enable reactions on interactive elements and leave decorative shapes still. Bring a covered shape "
         "forward or remove it here."),
        ("#g-answer", "Design the response",
         "Choose a look, then compare rest, hover and press. Adjust the scale, outline, labels and transition "
         "times. Override the shared states for individual elements as needed."),
        ("#g-cursor", "Cursor",
         "Choose how the pointer looks before recording. Check that it remains visible over the lightest and "
         "darkest parts of the design."),
        ("#record", "Record",
         "Switch from arranging the shapes to recording a pointer pass. Hover and click where the response "
         "should happen. Stop when the sequence is complete."),
        ("#scrub", "Review",
         "Play back the pass, then scrub slowly through each click. Change the response timing if a press is "
         "hard to see."),
        ("#add", "Add to timeline",
         "Set the playhead in Resolve and add the recorded interaction as Fusion nodes. Replace updates the "
         "earlier result at that position."),
    ],
    "panels": [
        ("#add-open", "Build a panel",
         "Choose a layout or search for a piece to add to the current page. Select it on the stage to edit "
         "text, pictures, charts and spacing."),
        ("#layers-open", "Layers",
         "Find nested pieces in the layer list. Use the selection controls to move out to a parent, reorder "
         "siblings, copy a piece or remove it."),
        ("#look-open", "Look",
         "Set the window size, accent and light or dark appearance. Tune the page build, cursor and response "
         "states together so successive pages feel consistent."),
        ("#page-add", "Pages",
         "Add one page for each state of the window. Give it a short name and use the page strip to navigate "
         "the sequence."),
        ("#pick-card", "Selection",
         "Choose how the piece arrives, types or counts. Set a destination page on clickable pieces and decide "
         "how the view should change when clicked."),
        ("#more-open", "Try it",
         "Test the page with your mouse, then record a cursor pass for the clip. Try each page link "
         "before recording to catch missing destinations."),
        ("#mode", "Preview the flow",
         "Switch modes to try the links you set up. Use Fit to see the full window, then check that each "
         "interaction lands on the intended page."),
        ("#record", "Record",
         "Capture a pass through the pages. Pause on important changes and scrub the recording to check that "
         "the cursor, clicks and transitions line up."),
        ("#dock-toggle", "Timing",
         "Expand the dock to inspect the animation lanes. Compare the timing of page changes with the pointer "
         "pass before adding the result."),
        ("#add", "Add to timeline",
         "Check the timeline and playhead before adding the panel animation. The new clip draws the window "
         "and pointer over the picture below."),
    ],
    "transcribe": [
        ("#refresh", "Read the timeline",
         "Check the open timeline before working with subtitles. Refresh after switching timelines or changing "
         "tracks in Resolve."),
        ("#not-ready", "Setup",
         "Open Setup to install the local engine and a speech model. Check the hardware recommendation before "
         "downloading a large model."),
        ("#model", "Transcribe",
         "Choose a speech model and the spoken language. Set the language explicitly for short clips where "
         "automatic detection can miss it."),
        ("#max-chars", "Line breaks",
         "Try 42 characters per line for a starting point. Choose one or two lines. Set the limit to 1 "
         "to give each word its own subtitle for word-by-word animation."),
        ("#hotwords", "Names and terms",
         "Supply unusual spellings and technical terms before transcription. Review these words in the result "
         "even when you supplied them here."),
        ("#speakers-row", "Speakers",
         "Enable speaker names to distinguish turns. Check the labels wherever voices overlap."),
        ("#place-on-timeline", "Placement",
         "Make ST1 the destination track in Resolve. Buddy asks before replacing existing subtitles on it. "
         "Leave this off to save only an SRT file."),
        ("#run", "Transcribe timeline",
         "Buddy renders the timeline audio and transcribes it locally. The result offers placement, SRT "
         "export, conversion to Text+ and translation."),
        ("#engine", "Translate",
         "Choose the translation engine and check its status. If using an online model, consider whether the "
         "subtitle text can be sent to that provider."),
        ("#choose-targets", "Languages",
         "Choose one or more target languages and a destination folder. Each translation keeps the original "
         "timings and gets its own SRT file."),
        ("#tr-timeline", "New timeline",
         "Create a timeline copy with one subtitle track per language. Turn on automatic translation below to "
         "reuse these choices after each transcription."),
        ("#tr-srt", "Choose the source",
         "Translate the current timeline or choose a separate SRT. Open the output folder to check the files "
         "and review long lines against their screen time."),
        ("#sub-track", "Subtitle conversion",
         "Pick the subtitle track whose cues you want to style. Check the language first if you have several "
         "translations."),
        ("#target-track", "Video track",
         "Choose the video track for the Text+ titles. Check it for existing material over the cue range "
         "before conversion."),
        ("#convert", "Convert subtitles to Text+",
         "Conversion makes timed titles you can style and animate. Follow any prompt for a Text+ template in "
         "the Media Pool, then check timing in Resolve."),
        ("#looks", "Font styling",
         "Start from a look, then adjust the font family and style. Save a variation to reuse it or revert the "
         "current changes."),
        ("#style-stage", "Check readability",
         "Preview sample text against a backdrop. Show safe areas and test longer lines before settling on "
         "size, outline, shadow and box."),
        ("#shadow-pad", "Shadow",
         "Move the shadow relative to the text. Check thin letters against both bright and dark parts of the "
         "frame."),
        ("[data-tp=apply_style]", "Apply style",
         "Check the selected scope before applying. Turning off an outline, shadow or box here can remove one "
         "previously added by Font styling."),
        ("#canvas-layout", "Timeline layout",
         "Drag Text+ clips to move them and resize from a corner. Arrow keys nudge. Hold Alt while dragging to "
         "bypass snapping. Releasing sends the change to Resolve."),
        ("#apply-position", "Apply position",
         "Position the example under the playhead first. Copy that position across the chosen scope, checking "
         "which video tracks will change."),
        ("#apply-bounding", "Apply bounding",
         "Enable the boundary guides and drag them to your safe edges. Apply the bounds to keep long lines "
         "within the intended width."),
        ("#canvas-wordbyword", "Word-by-word",
         "Use titles with one word per Text+ clip. Drag across empty space to select several words. "
         "Shift-click adds one to the selection."),
        ("#stack-words", "Stack selected clips",
         "Select the word clips on the Resolve timeline. Stacking makes a timeline copy so words can occupy "
         "separate tracks and appear together."),
        ("#wbw-lines", "Lines",
         "Choose the line arrangement. Start with word spacing at 1 for normal spacing and reduce it for a "
         "tighter group."),
        ("#space-words", "Space words",
         "Check the scope and preview before spacing the words. Look for unusually wide words that may need a "
         "second line."),
        ("#anim-presets", "Timeline animation",
         "Choose a preset for the Text+ clips. Compare its preview with the pace of the dialogue and choose "
         "the slide direction when offered."),
        ("#anim-speed", "Speed",
         "Set how quickly the effect plays. Check it against the shortest cue so the motion leaves enough time "
         "to read."),
        ("[data-tp=apply_animation]", "Apply animation",
         "Check the clip or video track scope. Apply the animation, then review the cuts in Resolve. Use "
         "Remove to clear the effect."),
        ("#canvas-words", "Custom animation",
         "Start with one Text+ clip per word. Select a group by dragging across empty space, then Shift-click "
         "to add individual words."),
        ("#presets", "Presets",
         "Choose a starting arrangement for the selected words. Check the preset note and refine the placement "
         "in the preview."),
        ("#apply-layout", "Apply layout",
         "Check the order and spacing of the selected words before applying. Use Undo or Redo to compare "
         "arrangements."),
        ("#hardware", "Setup",
         "Review the hardware Buddy detected. Check again after a system change to refresh the recommendation."),
        ("#env-button", "Install engine",
         "Install the local transcription environment first. Follow progress in Activity, then check the "
         "engine status before choosing a model."),
        ("#models", "Speech models",
         "Choose a speech model for the language and hardware you use. A smaller model is a practical first "
         "test on a short timeline."),
        ("#tmodels", "Translation models",
         "Download the models needed for local translation. Return to Translate to choose the engine, target "
         "languages and output folder."),
    ],
    "audio_assistant": [
        ("#refresh", "Refresh",
         "Read the open timeline after changing tracks or clips. Open a timeline with audio to see its "
         "waveforms and clip tools."),
        ("#no-timeline", "Timeline",
         "With a timeline open, select a waveform to adjust volume and fades, clean up dialogue or fit music "
         "to a cut. Automix follows speakers and Mix checks the overall target."),
        ("#tl", "Read a waveform",
         "Compare the file waveform with the version heard after volume and fades. Select an audio clip to "
         "open its controls. Zoom in for short fades and Fit to see the full cut."),
        ("#inspector .head", "Adjust a clip",
         "Check the selected clips. Drag the yellow line for volume or the squares for fades. Hold Shift "
         "for finer steps. The inspector also lets you set pan and enter exact fade lengths in frames."),
        ("#inspector .tiles", "Loudness",
         "Compare loudness with the highest peak before matching a target. For a group, choose whether "
         "each clip should reach the target independently or keep its level relative to the others."),
        ("#inspector .flags", "Clean-up",
         "Use voice isolation to separate speech from noise. The dialogue leveler can bring up quiet "
         "phrases, reduce loud ones or suppress background. Check the output gain after changing it."),
        ("#inspector .duck-tracks", "Ducking",
         "Select the music, then choose which dialogue tracks it should dip under. Set the depth and "
         "fade time. Check the volume curve through pauses before applying it."),
        ("#inspector .fx-row", "Effects",
         "Enable an effect and adjust its amount. Compare the processed sound with the original on the "
         "same passage before applying it. Use Remove to take the effects off."),
        ("#inspector .beat-swatch", "Beats",
         "Choose a marker colour and mark every beat or every four beats. Use a clear rhythmic section. "
         "Clear removes Buddy's beat markers and leaves your other markers alone."),
        ("#inspector .fit-len", "Fit to length",
         "Enter the desired duration. Buddy looks for whole bars it can remove or repeat while keeping the "
         "song's ending. Compare the suggested cuts by ear before applying one."),
        ("#automix-open", "Automix",
         "Choose the microphone tracks that belong together. Automix brings up a microphone when its speaker "
         "talks. Check overlapping speech before committing."),
        ("#mix-open", "Mix to a target",
         "Choose a delivery target and review loudness and peaks across the mix. Listen through the loudest "
         "section after applying changes."),
        (".sd-song-row", "Song",
         "Choose timeline music and ask Buddy to listen for key, tempo and useful moments. This gives your "
         "sound a reference for pitch and timing."),
        (".sd-presets", "Sounds",
         "Choose a sound type and preset. Change the variation number to try another version. Save a sound you "
         "want to reuse before resetting its settings."),
        (".sd-params", "Shape the sound",
         "Expand parameter groups and change one control at a time. Loop the preview to compare changes. Reset "
         "inside a group restores only those controls."),
        (".sd-transport", "Place at the playhead",
         "Scrub the preview, listen from the start and position the Resolve playhead. Place adds the sound "
         "there. Use Moments below to find cues in the song."),
        ("#tidy", "Tidy up",
         "Scan for generated audio that is no longer in use. Review the files before removing them."),
    ],
    "daw": [
        (".song-pick", "Choose a song",
         "Select a timeline song as a reference for key and tempo. Switch between Arrange, Console and Perform "
         "with Ctrl+1, Ctrl+2 and Ctrl+3."),
        (".lcd", "Key and tempo",
         "Check the bar, beat, tempo and key. Open the display to correct the detected tempo or align the "
         "downbeat with the song."),
        (".daw-browser", "Arrange",
         "Search for a sound and choose an instrument or drums. Build the arrangement in the track lanes and "
         "use the mixer to balance the parts."),
        (".lane.ruler", "Loop",
         "Drag across the loop strip above the bars, then press L to repeat that range. Align the grid before "
         "editing against the picture."),
        (".con-tracks", "Console",
         "Pick a track and a clip. Use the instrument controls to shape the track and the piano roll to edit "
         "notes."),
        (".con-keys", "Keyboard",
         "Set the octave and velocity. The chord controls change the notes played together. Use the keyboard "
         "to test changes before recording."),
        (".pads", "Perform",
         "Choose a track and use the pads to try chords in the current key. Check the active track before "
         "recording a take."),
        (".xy", "Macros",
         "Drag horizontally for brightness and vertically for motion. Use the individual controls above for "
         "finer adjustments."),
        (".seq", "Drums",
         "Use the step grid to turn hits on or off. Loop a short range to check the pattern alongside the rest "
         "of the arrangement."),
        (".transport .rec", "Record",
         "Space plays or pauses. R records. Turn on Click for a pulse, Count in for a bar before recording and "
         "Pre-roll to hear the lead-in."),
        (".snap", "Snap",
         "Set the grid interval for notes and clips. Use a finer interval for short notes and Undo or Redo to "
         "compare edits."),
        (".transport .accent", "Place",
         "Choose the whole mix, a selected track, separate stems or the loop. Check the range first. For a "
         "long arrangement, place it in shorter sections."),
    ],
    "color_palette": [
        ("#vision", "Vision",
         "Simulate different forms of colour blindness. Check that important swatches are still "
         "distinguishable and return to normal vision before choosing final colours."),
        ("#new-palette", "Create new palette",
         "Name a set of colours you want to reuse. Open it to add swatches, edit values and copy colours for "
         "your project."),
        ("#new-folder", "Organise palettes",
         "Group related palettes in folders. Use the search box to narrow a long library and clear it to see "
         "all sets again."),
        ("#gen-grid .gen:nth-child(1)", "Colour harmony generator",
         "Start from a single colour and choose a rule. Analogous colours sit close together on the wheel. "
         "Complementary colours sit opposite each other and give a stronger contrast."),
        ("#gen-grid .gen:nth-child(2)", "Light / dark theme generator",
         "Bring in a palette to make matching light and dark versions. Compare foreground and background "
         "pairs in the contrast checker on the Tools tab."),
        ("#gen-grid .gen:nth-child(3)", "Gradient ramp generator",
         "Place your colours in order, then choose a linear or radial ramp. Adjust the transition and "
         "export a 16-bit PNG for use as an image."),
        ("#gen-grid .gen:nth-child(4)", "Grayscale / neutral generator",
         "Choose a base colour to tint a sequence of neutrals. Compare the steps from light to dark "
         "before saving them as a palette."),
        ("#gen-grid .gen:nth-child(5)", "Neon / pastel generator",
         "Start with colours you already like. Make a vivid neon variation or a softer pastel version "
         "and compare the result with the originals."),
        ("#gen-grid .gen:nth-child(6)", "Glass generator",
         "Create a set of primary, highlight and shadow colours for a frosted surface. Check the "
         "preview before copying swatches into your design."),
        ("#gen-host .gen-view-head", "Refine the result",
         "Adjust the starting colours and controls, then save a new palette or add the result to the open one. "
         "Switching generators keeps your settings while Buddy is open."),
        (".gen-amount", "Regenerate",
         "Set how far colours can change each time you regenerate. Use a low amount to fine-tune the "
         "current set. Undo and Redo let you compare variations."),
        (".gen-dials", "Gradient controls",
         "Change the angle to direct a linear ramp. Adjust the curve to control how quickly the colours "
         "blend, then check the preview at the intended aspect ratio."),
        ("#stage", "Extract",
         "Drop a picture, browse for one or paste with Ctrl+V. Choose the number of colours and adjust the "
         "weighting to spread picks across the brightness range."),
        ("#weighing", "Compare samples",
         "Compare Average and Balanced. Use False Color to examine brightness and export that view or the "
         "picture with its palette strip."),
        ("#create-from-image", "Save the colours",
         "Click a swatch to copy it, right-click to add it to a palette or create a new palette from the whole "
         "extraction."),
        ("#vis-palette", "Visualize",
         "Choose a palette. Show HEX values for exact colours or percentages to see how much of the image each "
         "colour occupies."),
        ("#treemap", "Try a different balance",
         "Drag a swatch onto a block to try it in that position. The saved palette stays untouched. Reset to "
         "original restores the starting layout."),
        ("#export-vis", "Export visualizer image",
         "Review the mockups and labels before exporting an image of the current visualisation."),
        ("#ct-text", "Contrast checker",
         "Pick the text and background colours or drag them in from a saved palette. Swap them to test the "
         "reverse combination."),
        ("#ct-sample", "Inspect the sample",
         "Compare the sample with the contrast ratio and checks. Adjust one colour at a time and retest the "
         "pair."),
        ("#ex-format", "Export palette",
         "Choose the palette and the receiving app's format. Preview the output, then copy the code or export "
         "a palette file."),
        ("[data-action=import_file]", "Import palette",
         "Bring in a saved palette or a text file containing hex values. Check the supported formats above the "
         "button before choosing a file."),
    ],
    "data_counters": [
        ("#presets", "Start from",
         "Pick a preset close to the number you need. Use Undo and Redo to compare changes or Reset to start "
         "again."),
        ("#g-count", "Count",
         "Enter the start and end values, duration and hold. Choose the timing curve and how the counter "
         "arrives. Leave enough hold time to read the final number."),
        ("#g-written", "How it's written",
         "Set the number format, thousands separator and decimals. Add a prefix or suffix for a currency, "
         "percentage or unit."),
        ("#g-look", "Look",
         "Choose the font, size and colour. Add an outline or shadow when the number will appear over detailed "
         "footage."),
        ("#g-place", "Where it sits",
         "Position the number across and down. Anchor the left or right edge to keep it still when the number "
         "gains a digit."),
        ("#scrub", "Preview",
         "Scrub to the widest number and check it fits. Black is the preview background. The counter appears "
         "over the picture on your timeline."),
        ("#dock-fold", "Timing of each part",
         "Expand the timing lanes. Drag a bar to move it or its right edge to stretch it. Inspect the curve or "
         "return a part to automatic timing."),
        ("#add", "Add to timeline",
         "Set the playhead in Resolve. Add creates a clip there. Tick Replace only to update the counter Buddy "
         "previously put at that position."),
    ],
    "data_graphs": [
        ("[data-key=shape]", "Graphs",
         "Use bars to compare categories, a line for a sequence or a pie for parts of a whole. The controls "
         "below adapt to the shape."),
        ("#rows", "The numbers",
         "Edit a label and value for each row. Add rows individually or paste a range from a spreadsheet. "
         "Confirm the order and totals in the preview."),
        ("#edit-axes", "Axes and titles",
         "Name the graph and label the axes. Include units so viewers can read the scale without guessing."),
        ("#g-grow", "How it draws on",
         "Set how long the drawing takes and how long it holds. Choose a curve and, for bars, decide whether "
         "they arrive together or one by one."),
        ("#g-values", "Labels and values",
         "Show names, numbers or both. Set decimals and units. For a pie you can show each slice as a "
         "percentage of the whole."),
        ("#g-look", "Look",
         "Set colours, type and contrast. Try rounded bars, line points and fill, or a hole in the pie. Scrub "
         "to the finished frame to check label spacing."),
        ("#dock-fold", "Timing of each part",
         "Expand the lanes and drag a bar or its end to change start or duration. Select a part to adjust "
         "easing or restore automatic timing."),
        ("#add", "Add to timeline",
         "Place the graph at the Resolve playhead. Check Replace only to update the graph Buddy previously "
         "placed there."),
    ],
    "generative": [
        (".gen-taskcard:nth-child(1)", "Remove an object",
         "Pick this to paint over a distraction. Cover its edges, erase any excess mask and run Remove to fill "
         "the marked area from its surroundings."),
        (".gen-taskcard:nth-child(2)", "Cut out the subject",
         "Buddy finds a subject as the image opens. Keep adds missed details and Take away removes background. "
         "Outline the intended subject if the first choice was wrong."),
        (".gen-taskcard:nth-child(3)", "Split into layers",
         "Isolate the subject, then make a clean background. Export both layers to reposition the subject "
         "independently in Resolve."),
        ("#center", "Bring in media",
         "Choose a task before dropping a still or video. If prompted, download its local engine and model "
         "first. Open the tour again with media loaded for masking and export controls."),
        ("#open", "Open",
         "Load media from disk or use the Resolve source option when available. Check the file shown in the "
         "header before working on a mask."),
        ("#tools", "Refine the mask",
         "Paint or use a shape to mark an area. Zoom in for edges. Adjust softness, move or resize a shape and "
         "undo stray strokes before processing."),
        ("#views", "Compare",
         "Switch preview views to inspect the result against the original. Look for missed edges, shadows or "
         "background detail before exporting."),
        ("#scrub", "Track footage",
         "Scrub to a clear frame and mark the target. Track through the shot, inspect difficult frames and add "
         "corrections where the subject moves or changes shape."),
        ("#panel", "Process and export",
         "Follow the task controls to process the mask and review the result. Save a separate file to preserve "
         "the source. Check the destination carefully before replacing media in Resolve."),
    ],
    "podcast_sync": [
        ("#source", "Choose recordings",
         "Use selected Media Pool clips, everything in the open bin or clips on the open timeline. Include all "
         "the camera and microphone recordings for this session."),
        ("#scan", "Find cameras and mics",
         "Scan the source. Review how the clips have been grouped into devices, since each camera and "
         "microphone gets its own track."),
        ("#how summary", "Sync by",
         "Choose Change to use timecode for devices on one clock or shared sound for independent recordings. "
         "Sound matching needs ffmpeg. Fine-tuning can check for drift."),
        ("#camera-audio", "Camera sound",
         "Keep scratch audio below the microphones, mute it for reference or leave it out. Keep a muted copy "
         "if you may need to check sync by ear."),
        ("#target", "Choose the destination",
         "Choose a new timeline to keep the original intact. Check the target carefully before choosing to "
         "work on the current timeline."),
        ("#sync", "Build synced timeline",
         "After the build, check drift warnings and unplaced clips. Listen at both ends of long recordings "
         "before moving on to Auto Switch."),
    ],
    "podcast_switch": [
        ("#analyse", "Auto Switch",
         "Open a synced timeline and read it here. Refresh if you change tracks or switch episodes in Resolve."),
        ("#cams-title", "Angles",
         "Assign a video track to each angle and the corresponding audio to each speaker. Set rules for other "
         "views. Separating people on a shared mic needs the speech engine and voice model."),
        ("#cut-settings", "Pacing",
         "Set how long shots should last and how early to cut before someone speaks. Longer holds can reduce "
         "rapid switching during interruptions."),
        ("#strip", "Preview the cuts",
         "Compare the coloured sections with the angle legend. Click a section to move the Resolve playhead "
         "there and inspect the proposed switch."),
        ("#setup", "Setup",
         "Keep the angles and rules for the next episode. Use the menu beside the setup to copy, rename or "
         "delete it."),
        ("#build", "Build switched timeline",
         "Build a new timeline with the proposed cuts. Review speaker changes and reactions before using Text "
         "Edit to trim the conversation."),
    ],
    "podcast_text": [
        ("#te-options-btn", "Text Edit",
         "In Options choose the dialogue tracks and the cameras that should be cut with them. Leave unrelated "
         "B-roll out. Use existing subtitles or transcribe the dialogue."),
        ("#te-find", "Find a passage",
         "Search for a word or phrase and check the matches. Turn on Follow in Options to scroll with playback "
         "or Set In/Out to mark a selection in Resolve."),
        ("#te-doc", "Edit the transcript",
         "Select words and play to check the cut. Double-click a misheard word to fix its spelling. Deleting "
         "words immediately cuts the same time from the chosen tracks."),
        ("#te-clean", "Clean up",
         "Review filler words and pauses before cutting them in bulk. Adjust the minimum pause in Options to "
         "keep natural breaths."),
        ("#te-undo", "Undo",
         "Ctrl+Z puts a cut back. Redo reapplies it. Check the Resolve shortcuts in Options if cuts or undo "
         "behave unexpectedly."),
    ],
    "podcast_shorts": [
        ("#refresh", "Shorts",
         "Select the clips for your short on every picture and audio track you want to include. Refresh to "
         "read the selection again."),
        ("#picked-title", "Selected in Resolve",
         "Check the sections and combined length. Buddy closes up gaps between sections. Trim the selection in "
         "Resolve if the result is too long."),
        ("#name", "Name",
         "Give the short a distinct timeline name. With several sections selected you can make one short per "
         "section."),
        ("#format", "Shape",
         "Choose a frame shape for the destination. Check the framing of faces and titles in the result, "
         "especially when switching from horizontal to vertical."),
        ("#build", "Make short",
         "Buddy copies the selection into a new timeline. Enable Open the short to review it immediately. The "
         "original edit stays in place."),
    ],
    "stills_exporter": [
        ("#colours", "Marker colour",
         "Choose one colour for the batch. Buddy uses that colour both when adding new markers and when "
         "finding frames to grab."),
        ("#add-marker", "Mark the frames",
         "Park the playhead on a frame you want, optionally name it and add a marker. Repeat for each frame. "
         "Refresh to include markers added in Resolve."),
        ("#grab", "Grab stills",
         "Buddy switches to the Color page and grabs each matching frame in order. Check the list. Clear list "
         "leaves the stills in the Resolve gallery."),
        ("#format", "Export settings",
         "Choose an image format, filename prefix and output folder. Use a distinct prefix to tell batches "
         "apart."),
        ("#delete-after", "Gallery cleanup",
         "Enable this only if you want to delete the grabbed gallery stills after export. Leave it off to keep "
         "them in Resolve."),
        ("#export", "Export",
         "Export the current list and check Activity for any failures. Open the folder to inspect the saved "
         "images."),
    ],
    "youtube_chapters": [
        ("#refresh", "Read markers",
         "Read the markers from the open timeline. Marker names become chapter titles, so name important "
         "markers first."),
        ("#filters", "Filter markers",
         "Include the colours used for chapters and leave out review notes. Check the count and chronological "
         "order below."),
        ("#text", "Description text",
         "Edit titles and timestamps here and review any warnings. Reset discards your edits. If the markers "
         "change, check your edits before taking the new list."),
        ("#copy", "Copy",
         "Copy the current text into the video description. Check the first timestamp and chapter spacing "
         "before publishing."),
        ("#save", "Save as .txt",
         "Choose a folder and filename for a copy of the description. Open the folder after saving to verify "
         "the file."),
    ],
    "time_tracker": [
        ("#project", "Tracker",
         "Check that Buddy has detected the right Resolve project. The status above it tells you whether time "
         "is being counted. Automatic tracking options live in Settings."),
        ("#hero .controls", "Session controls",
         "Start a session when needed. Pause for a break, resume to continue the same entry and stop to finish "
         "it. Tracking continues while you use other tools."),
        ("#today", "Totals",
         "Compare today with the week so far. The project total includes the current session. Set goals in "
         "Settings to see progress as you work."),
        ("#this_project-title", "This project",
         "Check the current project name. This view groups its sessions and shows how the time adds up across "
         "weeks."),
        ("#history-scope", "History",
         "Show all projects or narrow the list to one. Use the summary to check the scope before exporting."),
        ("[data-add]", "Add entry",
         "Record missed work with the correct project, date and time. Check existing entries first to avoid "
         "counting the same time twice."),
        ("#this_project-list, #history-list", "Review sessions",
         "Inspect the entries and select rows for group actions. Hide entries to leave them out of reports. "
         "Check the dates and durations before billing."),
        ("[data-export]", "Export",
         "Choose a format next to Export and check which project and entries are included before saving."),
        ("#tiles", "Reports",
         "Review time and earnings for completed sessions. Hidden entries are excluded. Finish the active "
         "session first if you want it included."),
        ("#chart", "Compare projects",
         "Use the last seven days to check the recent pace and the all-time project breakdown to compare jobs "
         "over a longer period."),
        ("#custom-go", "Custom range",
         "Enter the start and end dates, then calculate the total time and earnings. The calculated range is "
         "included in the report export."),
        ("#invoice", "Generate invoice",
         "Choose the project and billing period. Review the rate, included sessions and total before saving "
         "the invoice."),
        ("#report-export", "Export",
         "Select a report format and export the totals. For individual sessions, use the export in This "
         "project or History."),
    ],
    "web": [
        ("#new", "Tabs",
         "Open a tab with Ctrl+T or right-click here for a private tab. Switch among open tabs above the "
         "address bar."),
        ("#address", "Search or navigate",
         "Type a search or address and press Enter. Use the navigation arrows to revisit pages and Reload to "
         "fetch the current page again."),
        ("#profile", "Profiles",
         "Use a separate profile to keep its sign-ins, tabs and history together. Check the active profile "
         "before opening a saved site."),
        ("#downloads", "Downloads",
         "Check progress and find finished files here. Drag a completed media download into Resolve to use it "
         "in a project."),
        ("#more", "Browser options",
         "Open the menu for browser actions and history. Use Ctrl+F to find text on a page and Ctrl+0 to reset "
         "its zoom."),
    ],
    "command_center": [
        (".cc-head", "Command Center",
         "Find an action by category. Read its description to see whether it uses the playhead, selected clips "
         "or another Buddy tool."),
        (".cc-add", "Add a variation",
         "Make another version of an action for a different marker colour, folder or animation preset. Each "
         "row keeps its own options."),
        (".cc-opts", "Options",
         "Choose the values the command will use. Check the current project and selection in Resolve before "
         "running a command that makes changes."),
        (".cc-keys", "Set hot key",
         "Click the key box and press a combination. Escape cancels recording and Backspace clears the "
         "binding. Check for conflicts with shortcuts you already use."),
        (".cc-run", "Run",
         "Run the configured action directly. Check the result in Resolve before repeating it. Remove an "
         "unwanted binding with the bin button."),
        ("#enabled:enabled", "Hot keys on",
         "Switch global hot keys off while using another application that needs the same combinations. Your "
         "configured actions remain available here."),
        (".cc-recent", "Recent",
         "Check the time, command and outcome of recent actions. Use the error message to correct a missing "
         "selection or connection before trying again."),
    ],
    "essentials": [
        ("#calc-mode", "Calculator",
         "Choose Standard for arithmetic or Timecode to calculate edit durations. Set the frame rate to match "
         "your timeline before working with frames."),
        ("#calc-keys", "Enter an expression",
         "Type or click the keys. Enter calculates the result and Escape clears it. In Timecode, digits fill "
         "from the right. Type 48f for frames or 2.5s for seconds."),
        ("#calc-history-clear", "History",
         "Review earlier calculations here before clearing the list. In Timecode, dividing one duration by "
         "another gives the number of times it fits."),
        ("#dr-codec", "Data Rate",
         "Pick a recording codec and enter its resolution and frame rate. If you already know the bitrate, use "
         "the custom option. Include audio channels for a fuller estimate."),
        ("#dr-dh", "Duration",
         "Enter the shoot length in hours, minutes and seconds. Enter the available drive capacity below and "
         "choose GB or TB to match the label."),
        ("#dr-copy", "Copy summary",
         "Review the data rate, estimated file size and recording time that fits on the drive. Leave room for "
         "variation in footage before copying the estimate."),
        ("#ar-w", "Aspect Ratio",
         "Enter the original width and height to find the ratio. Enter either new dimension and Buddy "
         "calculates the other to preserve that shape."),
        ("#ar-even", "Round to even numbers",
         "Keep this on when preparing video dimensions for codecs that require even pixel counts. Check the "
         "rounded result before creating a timeline."),
        ("#fit-frame", "Fit a shape in a frame",
         "Choose the output frame and a target ratio. The preview shows the picture size and the bars needed "
         "to fit the two together."),
        ("#sw-start", "Stopwatch",
         "Start timing, capture laps for individual passes and stop to compare them. Reset clears the "
         "stopwatch for a new task."),
        ("#cd-set", "Countdown",
         "Enter hours, minutes and seconds or choose a preset. Check the displayed duration before starting."),
        ("#cd-start", "Start",
         "The countdown continues while you work in other tools. Buddy shows a notification when it ends. "
         "Reset prepares another countdown."),
        ("#clock-add", "World Clock",
         "Add the cities you work with and choose a 12-hour or 24-hour display. Each clock shows the same "
         "moment in local time."),
        ("#plan-date", "Plan a time",
         "Choose a date, time and source city. Check how that moment falls across the other cities and compare "
         "their local working hours."),
        ("#clock-copy", "Copy times",
         "Copy the displayed times to share a proposed meeting. Back to now returns the clocks to the current "
         "time."),
        ("#notes-scope", "Notes",
         "Choose the project these notes belong to or start a new set. Check the name before writing, "
         "especially when switching projects."),
        ("#notes-follow", "Follow the open project",
         "Enable this to switch notes with Resolve. Turn it off to keep a reference open while working on "
         "another project."),
        ("#notes", "Write and reuse notes",
         "Check the save indicator and character count below the editor. Copy all puts the text on the "
         "clipboard. Clear removes the current note."),
    ],
    "games": [
        ("#pong-mode", "Players",
         "Choose the computer or a second player. Set a target score and difficulty. In solo mode you can also "
         "enable mouse control."),
        ("#pong-court", "Pong",
         "Return the ball with your paddle. Use W and S on the left and the arrows on the right in a "
         "two-player match. Space pauses."),
        ("#snake-speed", "Speed",
         "Begin slowly to practise turns. The walls option changes whether you can cross the edge of the "
         "board."),
        ("#snake-court", "Snake",
         "Steer with the arrows or W, A, S and D. Collect food to grow and keep a route past your own tail. "
         "Space pauses."),
        ("#mines-level", "Difficulty",
         "Choose the board size and mine count. Watch the remaining mine counter as you place flags and the "
         "timer as you clear the board."),
        ("#mines-court", "Minesweeper",
         "Click to dig. A number counts nearby mines. Right-click or Shift-click to flag one. Click a number "
         "with all flags placed to uncover its remaining neighbours."),
        ("#sol-draw", "Deal",
         "Choose how many cards to draw at once. Use Hint or press H when stuck. Ctrl+Z reverses a move."),
        ("#sol-court", "Solitaire",
         "Click the deck to draw. Drag cards or click one to send it where it fits. Build descending "
         "alternating colours on the table and ascending suits from aces above."),
        ("#blocks-level", "Starting level",
         "Choose a starting speed and enable the ghost to see the predicted landing. Watch the lines and level "
         "as you clear rows."),
        ("#blocks-court", "Falling blocks",
         "Move left or right. Up or X rotates and Z turns back. Down speeds up the fall, Space drops "
         "immediately, C or Shift holds a piece and Escape pauses."),
        ("#g2048-court", "2048",
         "Slide the board with the arrow keys, W, A, S and D or a drag. Equal numbers combine. Keep space "
         "available for the next tile."),
        ("#g2048-undo", "Undo",
         "Undo one slide with Ctrl+Z. Compare the score with your best before starting another board."),
        ("#breakout-mouse-wrap", "Mouse control",
         "Enable mouse control to follow the pointer or use the arrows or A and D. Watch the lives remaining "
         "before each serve."),
        ("#breakout-court", "Breakout",
         "Space launches the ball and pauses the game. Keep the paddle under the ball and aim rebounds at the "
         "remaining bricks."),
        ("#words-mode", "Choose a puzzle",
         "Play the daily word or choose unlimited rounds. Use Hard mode to keep revealed clues in play and "
         "adjust contrast if the tile colours are hard to distinguish."),
        ("#words-court", "Read the clues",
         "Type a word and press Enter. Green letters are correctly placed. Yellow letters belong elsewhere. "
         "Grey letters have no remaining match."),
        ("#words-stats", "Statistics",
         "Review your results and guess distribution after a round. Use the share option on the result to copy "
         "it."),
        ("#sudoku-level", "Difficulty",
         "Choose a puzzle level and decide whether to show mistakes as you go. Use Notes for candidates you "
         "have yet to confirm."),
        ("#sudoku-court", "Sudoku",
         "Fill each row, column and box with the digits 1 to 9. Click a square and type. Shift with a number "
         "adds a note, Backspace clears and Ctrl+Z undoes."),
        ("#checkers-mode", "Players",
         "Play against the computer or another person. Choose your side and difficulty when playing solo. Show "
         "moves highlights legal destinations."),
        ("#checkers-court", "Checkers",
         "Click a piece and its destination or drag it. Captures are compulsory. For a multiple jump, choose "
         "the final square or each landing in turn. Ctrl+Z takes back a move."),
        ("#chess-mode", "Players",
         "Choose a local opponent or the computer. Set the computer difficulty and your colour. Enable Show "
         "moves to see legal choices for a piece."),
        ("#chess-court", "Chess",
         "Click a piece and its destination or drag between squares. Protect your king while trying to "
         "checkmate the other one. Use Ctrl+Z to take back a move."),
        (".game-panel:not([hidden], [data-panel=words]) .game-bar", "New game",
         "Use Sound to control effects for this game. New game starts a fresh round, so finish the current one "
         "first if you want to keep playing it."),
    ],
    "buddy_network": [
        ("#off .hero-title", "Buddy Network",
         "Rooms are for group conversation. Add a buddy for direct messages. Keep personal details and private "
         "project material out of shared spaces."),
        ("#turn-on", "Turn on Buddy Network",
         "The network stays off until you choose to join. Choose a display name, then open Global or Help. "
         "Reopen the tour after joining for room and messaging controls."),
        ("#import-transfer", "Transfer an account",
         "If you already have a transfer file from another installation, use it to bring over your account and "
         "saved messages. Keep the file private."),
        ("#browse", "Chats",
         "Browse community rooms or create one with the adjacent button. Select a room in the list and check "
         "the topic and audience before posting."),
        ("#people-btn", "People",
         "See who is present in a room. People appearing offline are omitted, so the list may be smaller than "
         "the audience."),
        ("#buddies-btn", "Buddies",
         "Manage connections and open direct conversations. For a private chat, compare the safety code with "
         "the other person through a trusted channel."),
        ("#composer", "Write a message",
         "Check the conversation title before sending. You can add an image or search for a GIF. Review "
         "attachments for private details first."),
        ("#chat-menu", "Conversation options",
         "Open the conversation menu for available actions and search. Read the room rules before posting and "
         "use the available safety controls for unwanted contact."),
        ("#me", "Your profile",
         "Open your profile to update your name or image. Appear offline hides you from the list of people "
         "currently present."),
        ("#account-btn", "Account",
         "Manage your account and transfer options here. Use Turn off to disconnect Buddy Network."),
    ],
}

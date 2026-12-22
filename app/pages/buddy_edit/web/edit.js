"use strict";
const $ = id => document.getElementById(id);
const promptBox = $("prompt");
let busy = false;
let allowed = false;
let color = false;
let portrait = false;
let drawing = null;
let playback;
function preview(frame) {
    const ctx = $("canvas").getContext("2d");
    ctx.setTransform(.5,0,0,.5,0,0);
    ctx.fillStyle = paint(drawing.background);
    ctx.fillRect(0,0,1920,1080);
    for (const layer of drawing.layers) drawLayer(ctx, layer, frame);
    $("scrub").value = frame;
    $("frameIndex").textContent = frame + " / " + $("scrub").max;
}

function pause() {
    clearInterval(playback);
    playback = null;
    $("play").textContent = "Play";
}
$("play").onclick = () => {
    if (playback) return pause();
    $("play").textContent = "Pause";
    playback = setInterval(() => preview((Number($("scrub").value)+1) % (Number($("scrub").max)+1)), 1000/30);
};
$("scrub").oninput = () => { pause(); preview(Number($("scrub").value)); };
document.addEventListener("visibilitychange", () => { if (document.hidden) pause(); });
$("reviewVectors").onclick = () => {
    if (!drawing || busy) return;
    pause();
    const current = Number($("scrub").value);
    const sheet = document.createElement("canvas");
    sheet.width = 1440;
    sheet.height = 540;
    const ctx = sheet.getContext("2d");
    for (let i = 0; i < 6; i++) {
        preview(Math.round(Number($("scrub").max) * i / 5));
        ctx.drawImage($("canvas"), (i%3)*480, Math.floor(i/3)*270, 480, 270);
    }
    preview(current);
    Buddy.send("review_vectors", sheet.toDataURL("image/png").split(",")[1]);
};
// Typed requests belong to their task even before a plan has been sent.
const prompts = {create: "", motion: "", color: ""};
let task = "create";

function drawEffects(state) {
    const opened = new Set(Array.from(document.querySelectorAll("#knobs details[open]"), d => d.dataset.name));
    $("effects").replaceChildren();
    $("knobs").replaceChildren();
    $("bands").hidden = !state.reference;
    $("tonal").checked = state.tonal;
    $("tonal").disabled = busy;
    $("override").hidden = !state.tonal || !state.effects["Split tone"];
    $("luts").hidden = !state.tonal && !Object.keys(state.effects).length;
    $("location").textContent = state.folder;
    for (const [name, bounds] of Object.entries({"Primary trims": state.primary, ...state.controls})) {
        const primary = name === "Primary trims";
        const values = primary ? state.trims : state.effects[name];
        const button = document.createElement("button");
        button.textContent = (values ? "− " : "+ ") + name;
        button.className = values ? "btn accent" : "btn";
        button.disabled = busy;
        button.onclick = () => Buddy.send("effect", {name});
        if (!primary) $("effects").append(button);
        if (!values) continue;
        const details = document.createElement("details");
        details.dataset.name = name;
        details.open = opened.has(name);
        const summary = document.createElement("summary");
        summary.textContent = primary ? name : name + " · " + Math.round(values.amount * 100) + "%";
        details.append(summary);
        for (const [key, [, min, max]] of Object.entries(bounds)) {
            const label = document.createElement("label");
            label.textContent = key;
            const input = document.createElement("input");
            const output = document.createElement("output");
            input.type = "range";
            input.min = min;
            input.max = max;
            input.step = max > 2 ? 1 : .005;
            input.disabled = busy;
            input.value = values[key];
            output.textContent = values[key];
            input.oninput = () => output.textContent = input.value;
            input.onchange = () => Buddy.send("effect", {name, key, value: Number(input.value)});
            label.append(input, output);
            details.append(label);
        }
        $("knobs").append(details);
    }
}

let motion = null;
let reviewingMotion = false;
let layersOnly = false;

function chooseMotion(ids) {
    if (!motion || busy) return;
    if (ids.length > 16) {
        $("note").textContent = "Choose up to sixteen connections at a time.";
        renderMotion();
        return;
    }
    Buddy.send("motion_pick", {serial: motion.serial, ids});
}

function renderMotion() {
    if (!motion) return;
    const {choices, ids} = motion;
    const needle = $("motionFilter").value.trim().toLowerCase();
    const items = [];
    choices.forEach((entry, index) => {
        if ((layersOnly && !motion.layers.includes(index)) || !entry.label.toLowerCase().includes(needle)) return;
        const row = document.createElement("label");
        const check = document.createElement("input");
        check.type = "checkbox";
        check.checked = ids.includes(index);
        check.disabled = busy;
        check.onchange = () => chooseMotion(check.checked ? [...ids, index] : ids.filter(n => n !== index));
        const text = document.createElement("span");
        const [connection, ...drivers] = entry.label.split("   ·   ");
        text.textContent = connection;
        if (drivers.length) {
            const detail = document.createElement("span");
            detail.className = "driver";
            detail.textContent = drivers.join(" · ");
            text.append(detail);
        }
        row.append(check, text);
        items.push(row);
    });
    const visible = items.length;
    if (!visible) {
        const empty = document.createElement("p");
        empty.className = "muted";
        empty.textContent = choices.length ? "No matches. Try another node or input." :
            busy ? "Reading image connections…" : "Open a comp on the Fusion page, then scan again.";
        items.push(empty);
    }
    $("motionChoices").replaceChildren(...items);
    $("motionCount").textContent = ids.length + " selected · " + visible + (needle || layersOnly ? " matches" : " available");
    $("pickHelp").hidden = !choices.length;
    $("pickHelp").textContent = layersOnly ? "Showing scene layers. Type in search to see all connections." :
        "Choose a Merge’s Foreground to move only that layer. Changing targets clears the plan.";
    $("motionTip").hidden = !ids.length;
    $("motionIdeas").hidden = reviewingMotion || !choices.length;
    $("motionOrder").hidden = !ids.length;
    $("motionOrder").replaceChildren(...ids.map(i => {
        const li = document.createElement("li");
        li.textContent = choices[i].label.split("   ·   ")[0];
        return li;
    }));
    $("motionClip").textContent = motion.label || "Current Fusion comp";
    $("motionSelection").disabled = busy || !choices.some(e => e.selected);
    $("motionLayers").disabled = busy || !motion.layers.length;
    $("motionOutput").disabled = busy || !choices.some(e => e.final);
    $("motionNone").disabled = busy || !ids.length;
    $("scanMotion").disabled = $("motionFilter").disabled = busy;
}

$("create").onclick = () => Buddy.send("create");
$("animateExisting").onclick = () => Buddy.send("animate_existing");
$("scanMotion").onclick = () => Buddy.send("scan_motion");
$("motionFilter").oninput = () => { layersOnly = false; renderMotion(); };
$("motionNone").onclick = () => chooseMotion([]);
$("motionLayers").onclick = () => {
    if (motion.layers.length <= 16) return chooseMotion(motion.layers);
    $("motionFilter").value = "";
    layersOnly = !layersOnly;
    renderMotion();
    $("note").textContent = motion.layers.length + " scene layers. Choose up to sixteen to animate together.";
};
for (const [button, key] of [["motionSelection", "selected"], ["motionOutput", "final"]]) {
    $(button).onclick = () => {
        layersOnly = false;
        $("motionFilter").value = "";
        chooseMotion(motion.choices.flatMap((e, i) => e[key] ? [i] : []));
    };
}
$("replaceMotion").onchange = update;

function update() {
    $("send").disabled = busy || !promptBox.value.trim() || Boolean(motion && !motion.ids.length);
    $("design").disabled = $("send").disabled;
    $("live").disabled = busy || !allowed || !promptBox.value.trim();
    if (motion) {
        $("route").textContent = $("replaceMotion").checked
            ? "This bypasses all settings and motion on the existing Transform for this connection. Its original node stays available."
            : "Adds editable Transforms. Current animation stays active. Buddy saves a backup first.";
        return;
    }
    $("route").textContent = drawing
        ? $("singleNode").checked
            ? "Keep editable layers and add a macro copy. Switch between them with Version Mix."
            : "Build editable layers in Fusion. Existing nodes stay connected through a Dissolve."
        : portrait
        ? "Import a full portrait into a blank Fusion clip with only MediaOut. The finished portrait feeds MediaOut."
        : color
        ? "Apply to a new local version of the clip at the playhead. The original version stays available."
        : $("publish").checked
        ? "Insert the new nodes before MediaOut in the active composition."
        : "Build a separate branch in the active composition. MediaOut stays unchanged.";
}

// Keep the native disclosure and its open state intact across layer updates.
function showActivity(activity) {
    const {seconds, count, model, request, stage, quiet} = activity;
    const stamp = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
    if ($("elapsed").textContent !== stamp) $("elapsed").textContent = stamp;
    if ($("model").textContent !== model) $("model").textContent = model;
    const phase = count ? "Receiving response…" : "Thinking…";
    if ($("phase").dataset.phase !== phase) {
        $("phase").dataset.phase = phase;
        $("phase").textContent = phase;
    }
    // Keep public progress separate from the edit data and Fusion's write count.
    for (const [id, value] of [["workUpdate", activity.update], ["workDetail", activity.detail]]) {
        const line = $(id);
        line.hidden = !value;
        if (line.dataset.source !== (value || "")) {
            line.dataset.source = value || "";
            line.textContent = value || "";
        }
    }
    const silence = quiet >= 15 ? quiet : 0;
    const progress = [request, count, stage, silence, Boolean(activity.update)].join("/");
    if ($("progressLine").dataset.progress === progress) return;
    $("progressLine").dataset.progress = progress;
    $("attempt").hidden = request < 2;
    if (request > 1) $("attempt").textContent = "Request " + request;
    const stages = {
        connecting: "Connecting to Codex…",
        accepted: "Codex received the request.",
        working: "Codex is working on the edit…",
        retrying: "Codex is reconnecting…"
    };
    $("response").textContent = count && stage !== "retrying"
        ? "Characters received · " + count.toLocaleString()
        : stages[stage] || "Waiting for the model to respond…";
    $("response").hidden = Boolean(activity.update && !count && stage === "working");
    $("progressLine").hidden = $("response").hidden && !silence && request < 2;
    $("quiet").hidden = !silence;
    if (silence) $("quiet").textContent = "No update for " + silence + "s";
}

Buddy.on("editActivity", activity => {
    if (!$("thinking").hidden) showActivity(activity);
});

Buddy.on("edit", state => {
    busy = Boolean(state.busy);
    allowed = state.allowed;
    const next = state.color ? "color" : state.motion ? "motion" : "create";
    const switched = task !== next;
    if (switched) {
        prompts[task] = promptBox.value;
        task = next;
        promptBox.value = prompts[task];
        document.querySelector("section").scrollTop = 0;
    }
    const reviewing = Boolean(state.motion && state.rows.length);
    const showPlan = reviewing && !reviewingMotion;
    if (switched || reviewing !== reviewingMotion) $("picker").open = !reviewing;
    reviewingMotion = reviewing;
    if (state.motion && state.motion.serial !== motion?.serial) {
        layersOnly = false;
        $("motionFilter").value = "";
    }
    motion = state.motion || null;
    $("motionPanel").hidden = !motion;
    $("fusionTasks").hidden = state.color;
    $("create").setAttribute("aria-pressed", String(task === "create"));
    $("animateExisting").setAttribute("aria-pressed", String(task === "motion"));
    $("clear").textContent = motion ? "Clear plan" : "New edit";
    $("replaceMotion").checked = false;
    $("replaceChoice").hidden = !allowed || !motion || motion.ids.length !== 1 ||
        !motion.choices[motion.ids[0]].bypass || busy;
    renderMotion();
    color = state.color;
    portrait = state.portrait;
    pause();
    drawing = state.scene || null;
    $("drawing").hidden = !drawing;
    $("actions").hidden = !state.rows.length || Boolean(state.canStop) || (!allowed && !drawing);
    $("saveNode").hidden = !drawing;
    $("liveControls").hidden = !allowed || color || busy || (state.rows.length > 0 && !drawing);
    $("openDrawing").hidden = color || Boolean(state.rows.length);
    $("restore").hidden = color || !state.recovery || Boolean(state.rows.length);
    $("recovery").hidden = color || !state.backups;
    $("apply").hidden = !allowed;
    $("apply").textContent = drawing ? "Apply to open Fusion comp" : "Review target";
    $("saveNode").classList.toggle("accent", !allowed);
    $("reviewVectors").disabled = busy;
    $("saveNode").disabled = $("singleNode").disabled = busy;
    $("design").hidden = state.canStop || color || Boolean(drawing);
    $("send").hidden = Boolean(state.canStop);
    $("stop").hidden = !state.canStop;
    $("scene").textContent = drawing ? JSON.stringify(drawing, null, 2) : "";
    if (drawing) {
        $("scrub").max = state.last;
        $("play").disabled = !state.last;
        preview(0);
    }
    $("color").setAttribute("aria-pressed", String(color));
    $("fusion").setAttribute("aria-pressed", String(!color));
    $("grading").hidden = $("amount").hidden = !color;
    $("route").hidden = !allowed;
    $("timing").textContent = motion ? "Each pose shows frame offset, XY shift, rotation and scale. Offsets start at the render start." : "Frames count from the render start. Animated values ease between keys and hold outside them.";
    $("routing").hidden = !allowed || color || portrait || Boolean(drawing);
    $("timing").hidden = color || Boolean(drawing);
    $("heading").textContent = motion ? "Motion plan" : color ? "Color nodes" : drawing ? "Vector design" : "Fusion plan";
    promptBox.placeholder = motion ? "Describe motion for the selected targets…" : color ? "Describe a grade or refine the look…" : "Describe an edit or refine the plan…";
    $("send").textContent = motion ? "Plan motion" : color ? "Plan grade" : drawing ? "Revise design" : "Plan edit";
    for (const control of document.querySelectorAll("header button, #fusionTasks button, [data-prompt], #grading button, #strength")) control.disabled = busy;
    if (color) {
        drawEffects(state);
        for (const key of ["original", "reference", "result"]) {
            $(key).parentElement.hidden = !state[key];
            if (state[key]) $(key).src = state[key];
            else $(key).removeAttribute("src");
        }
        $("frame").textContent = state.frame;
        $("strength").value = state.strength;
        $("percent").textContent = state.strength + "%";
        const prepared = !state.automatic && !state.template;
        $("filename").textContent = state.automatic ? `Buddy template · ${state.roles.length} nodes` :
            state.template || "Prepared nodes";
        $("nodeOrder").textContent = state.roles.join(" → ");
        $("treeNote").textContent = prepared ?
            "Buddy uses your prepared nodes in a new local version. Your original grade stays available." :
            "Buddy loads a serial tree in a new local version. Your original tree stays intact. Its nodes won’t carry over.";
        $("autoTemplate").hidden = state.automatic;
        $("unload").hidden = prepared;
        $("remove").hidden = !state.reference;
        $("looks").hidden = Boolean(state.rows.length);
    }
    $("request").textContent = state.request;
    $("reuse").hidden = busy || !state.request;
    $("intro").hidden = color || Boolean(motion) || Boolean(state.request) || Boolean(state.rows.length);
    if (motion) {
        for (const id of ["liveControls", "design", "restore", "openDrawing", "routing"]) $(id).hidden = true;
        $("apply").textContent = "Review motion";
    }
    $("thinking").hidden = !state.activity;
    if (state.activity) {
        $("task").textContent = state.busy;
        showActivity(state.activity);
    }
    $("note").textContent = state.activity ? "" : state.busy || state.note;
    $("permission").hidden = allowed;
    $("enableChanges").disabled = busy;
    $("permissionText").textContent = motion
        ? "You can scan the comp and plan motion. Enable changes to apply it in Fusion."
        : color ? "You can preview grades. Enable changes to apply them in Resolve."
        : "You can preview and save animations. Enable changes to use Live vectors or apply edits in Fusion.";
    $("plan").hidden = !state.rows.length;
    $("steps").replaceChildren(...state.rows.map(text => {
        const li = document.createElement("li");
        li.textContent = text;
        return li;
    }));
    $("apply").disabled = busy;
    if (showPlan && !busy) document.querySelector("section").scrollTop = 0;
    $("clear").disabled = $("publish").disabled = promptBox.disabled = busy;
    if (color || !state.rows.length) $("publish").checked = false;
    update();
});
$("fusion").onclick = () => Buddy.send("mode", false);
$("color").onclick = () => Buddy.send("mode", true);
for (const action of ["capture", "match", "remove"]) {
    $(action).onclick = () => Buddy.send("frame", action);
}
$("template").onclick = () => Buddy.send("template", false);
$("folder").onclick = () => Buddy.send("lut_folder");
$("tonal").onchange = () => Buddy.send("tonal", $("tonal").checked);
$("autoTemplate").onclick = () => Buddy.send("template", "auto");
$("unload").onclick = () => Buddy.send("template", true);
$("strength").oninput = () => $("percent").textContent = $("strength").value + "%";
$("strength").onchange = () => Buddy.send("strength", Number($("strength").value));
$("publish").onchange = update;
$("stop").onclick = () => Buddy.send("stop");
$("restore").onclick = () => Buddy.send("restore");
$("recovery").onclick = () => Buddy.send("recovery");
$("live").onclick = () => {
    Buddy.send("live", {prompt: promptBox.value, macro: $("singleNode").checked});
};
$("singleNode").onchange = update;
$("openDrawing").onclick = () => Buddy.send("open_drawing");
$("enableChanges").onclick = () => Buddy.send("enable_changes");
$("saveNode").onclick = () => {
    const box = $("saveNode").getBoundingClientRect();
    Buddy.menu({x: box.left, y: box.bottom + 4, items: [
        {label: "Fusion macro (.setting)", onClick: () => Buddy.send("save_node", "macro")},
        {label: "Editable Fusion nodes (.setting)", onClick: () => Buddy.send("save_node", "nodes")},
        {label: "Fusion composition (.comp)", onClick: () => Buddy.send("save_node", "comp")},
        {label: "Buddy drawing (.json)", onClick: () => Buddy.send("save_node", "drawing")}
    ]});
};
$("reuse").onclick = () => {
    promptBox.value = $("request").textContent;
    promptBox.focus();
    update();
};
$("clear").onclick = () => {
    promptBox.value = "";
    Buddy.send("clear");
};
$("apply").onclick = () => {
    if (!allowed) return Buddy.send("enable_changes");
    if (motion) return Buddy.send("apply_motion", !$("replaceChoice").hidden && $("replaceMotion").checked);
    Buddy.send("apply", drawing && $("singleNode").checked ? "macro" : $("publish").checked);
};
$("design").onclick = () => {
    Buddy.send("design", promptBox.value);
    promptBox.value = "";
    update();
};
$("send").onclick = () => {
    Buddy.send("plan", promptBox.value);
    promptBox.value = "";
    update();
};
promptBox.oninput = update;
promptBox.onkeydown = event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        $("send").click();
    }
};
for (const example of document.querySelectorAll("[data-prompt]")) {
    example.onclick = () => {
        promptBox.value = example.dataset.prompt;
        promptBox.focus();
        update();
    };
}
update();

"use strict";

// The inspector moves the actual controls. No re-render, plan copy or network
// request is needed, even while scrubbing, streaming, or awaiting approval.
(() => {
    const pane = $("inspector"), toggle = $("inspectorToggle"), work = $("work");
    const cards = new Map();

    function layout(docked) {
        const destination = docked ? pane : transcript;
        const atEnd = following;
        const wasDocked = !pane.hidden;
        pane.hidden = !docked;
        toggle.setAttribute("aria-pressed", String(docked));
        toggle.title = docked ? "Show previews inline" : "Dock previews and project changes";
        if (work.parentElement !== destination) destination.append(work);
        if (atEnd) scrollToBottom(false);
        if (docked && !wasDocked) pane.scrollTop = 0;
        autosize();
    }
    toggle.onclick = () => {
        layout(pane.hidden);
        send("workspace_option", {key: "chat_inspector", value: !pane.hidden});
    };
    $("inlineChat").onclick = () => toggle.click();

    $("showThinking").onchange = () => {
        const value = $("showThinking").checked;
        if (!value) showPreview("");
        send("workspace_option", {key: "show_thinking", value});
    };
    Buddy.on("workspace", state => {
        layout(state.inspector);
        $("showThinking").checked = state.show_thinking === true;
    });
    Buddy.on("controls", c => {
        for (const b of $("jobs").querySelectorAll("[data-lock]")) b.disabled = c.sending;
        for (const card of cards.values()) card.lock(c.sending);
    });

    Buddy.on("jobs", items => {
        const panel = $("jobs");
        panel.hidden = !items.length;
        panel.replaceChildren();
        for (const job of items) {
            const box = el("section.chatJob", {});
            const buttons = el("div.editBtns", {});
            const button = (title, action, accent = false) => {
                const b = el(accent ? "button.btn.accent" : "button.btn", {
                    text: title, onclick: () => send("chat_job", {id: job.id, action})
                });
                if (action !== "stop" && action !== "close") {
                    b.disabled = sending;
                    b.dataset.lock = "yes";
                }
                buttons.append(b);
            };
            box.append(el("strong", {text: job.title}));
            if (job.about) box.append(el("div.small.muted", {text: job.about}));
            if (job.details.length) {
                box.append(el("div.jobDetails", {}, job.details.map(line =>
                    el("div", {text: line, translate: "no", dir: "auto"}))));
            }
            if (job.note) box.append(el("div.feedback", {text: job.note, translate: "no"}));
            if (job.stage === "preview") button("Review target", "review", true);
            if (job.stage === "ready") button("Run", "run", true);
            if (["done", "failed"].includes(job.stage)) button("Close", "close");
            else if (!["busy", "checking"].includes(job.stage)) button("Discard", "discard");
            if (job.canStop) button("Stop", "stop");
            box.append(buttons);
            panel.append(box);
        }
        if (following && pane.hidden) scrollToBottom(false);
    });

    function animation(state, box) {
        const canvas = el("canvas", {width: 960, height: 540, "aria-label": "Vector preview"});
        const range = el("input", {type: "range", min: 0, max: state.last, value: 0, "aria-label": "Frame"});
        const at = el("output");
        const play = el("button.btn", {text: "Play"});
        let timer;
        function render() {
            const ctx = canvas.getContext("2d");
            ctx.setTransform(.5, 0, 0, .5, 0, 0);
            ctx.fillStyle = paint(state.scene.background);
            ctx.fillRect(0, 0, 1920, 1080);
            for (const layer of state.scene.layers) drawLayer(ctx, layer, Number(range.value));
            at.textContent = range.value + " / " + state.last;
        }
        function stop() {
            clearInterval(timer);
            timer = null;
            play.textContent = "Play";
        }
        play.onclick = () => {
            if (timer) return stop();
            play.textContent = "Pause";
            timer = setInterval(() => {
                if (document.hidden || !canvas.isConnected) return stop();
                range.value = (Number(range.value) + 1) % (state.last + 1);
                render();
            }, 1000 / (state.fps || 30));
        };
        range.oninput = () => { stop(); render(); };
        box.append(canvas);
        if (state.last) box.append(el("div.playbar", {}, [play, range, at]));
        render();
        return stop;
    }

    const titles = {color: "Color grade", fusion: "Fusion edit", vectors: "Vector design", motion: "Fusion motion", nodes: "Fusion nodes", graph: "Build Fusion graph", layout: "Organize Fusion nodes", effects: "Insert Fusion effects"};
    const safety = {
        color: "New local version. Your original grade stays available.",
        fusion: "Separate branch. MediaOut stays connected to the original.",
        vectors: "Build editable layers in Fusion after confirmation.",
        layout: "Layout only. Node connections, controls and animation stay unchanged.",
        graph: "Review the new nodes and connections before applying. Existing animation stays protected.",
        effects: "Insert on the reviewed connection. Existing nodes and animation stay in place.",
        nodes: "Changes affect every use of these nodes. Existing animation stays protected.",
        motion: "Add new Transforms and keep existing animation."
    };
    // Diagram of the actual draft. Expand a section to inspect it at a larger scale.
    function flowMap(state, list) {
        const {frames, nodes, lines} = state.flowMap;
        const canvas = el("canvas.flowMap", {width: 1400, "aria-label": "Proposed Fusion node layout"});
        const ctx = canvas.getContext("2d");
        const aspect = 110 / 33;
        function draw(index) {
            const area = index < 0 ? frames : [frames[index]];
            let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
            for (const [x, y, w, h] of area) {
                left = Math.min(left, x);
                top = Math.min(top, y);
                right = Math.max(right, x+w);
                bottom = Math.max(bottom, y+h);
            }
            const width = (right-left)*aspect, height = bottom-top;
            canvas.height = Math.round(Math.max(240, Math.min(520, canvas.width*height/width+32)));
            const scale = Math.min((canvas.width-40)/width, (canvas.height-40)/height);
            const sx = scale*aspect;
            const X = x => (canvas.width-width*scale)/2 + (x-left)*sx;
            const Y = y => (canvas.height-height*scale)/2 + (y-top)*scale;
            ctx.save();
            ctx.beginPath();
            ctx.rect(X(left)-3, Y(top)-3, width*scale+6, height*scale+6);
            ctx.clip();
            frames.forEach(([x, y, w, h], i) => {
                const rgb = state.groups[i].rgb.join(",");
                ctx.fillStyle = "rgba(" + rgb + ",0.23)";
                ctx.strokeStyle = "rgb(" + rgb + ")";
                ctx.lineWidth = 2;
                ctx.fillRect(X(x), Y(y), sx*w, scale*h);
                ctx.strokeRect(X(x), Y(y), sx*w, scale*h);
            });
            ctx.lineWidth = Math.max(1.2, Math.min(4, scale*.11));
            ctx.strokeStyle = "#a8bbcf";
            ctx.beginPath();
            for (const [x, y, u, v] of lines) {
                ctx.moveTo(X(x), Y(y));
                ctx.lineTo(X(u), Y(v));
            }
            ctx.stroke();
            const w = Math.max(4, sx*.8), h = Math.max(3, scale*.72);
            ctx.fillStyle = "#f5f6fa";
            for (const [x, y] of nodes) ctx.fillRect(X(x)-w/2, Y(y)-h/2, w, h);
            ctx.restore();
        }
        const details = [...list.querySelectorAll("details")];
        details.forEach((item, i) => item.addEventListener("toggle", () => {
            if (item.open) {
                for (const other of details) if (other !== item) other.open = false;
                draw(i);
            } else if (!details.some(d => d.open)) draw(-1);
        }));
        draw(-1);
        return canvas;
    }

    function display(s) {
        const box = el("article.card.editCard", {dataset: {kind: s.kind}});
        const issue = (op, value) => send("chat_edit", {kind: s.kind, id: s.id, op, value});
        const button = (text, op, accent = false) => el("button.btn" + (accent ? ".accent" : ""),
            {text, dataset: {op}, onclick: () => issue(op)});
        box.append(el("div.shelfHead", {}, [icon("spark"), el("strong", {text: s.combined ? titles.fusion : titles[s.kind]}),
            el("div.spacer"), s.rows.length ? button("Discard", "discard") : button("Dismiss", "dismiss")]));
        if (s.models?.length) {
            box.append(el("div.small.muted", {text: "Poly Haven · 3D models"}));
            const gallery = el("div.modelGallery");
            for (const asset of s.models) {
                const row = el("div.modelRow");
                if (asset.preview) row.append(el("img", {src: asset.preview, alt: asset.title}));
                row.append(el("div", {}, [el("strong", {text: asset.title, translate: "no"}),
                    el("div.small.muted", {text: asset.info, translate: "no"})]));
                gallery.append(row);
            }
            box.append(gallery);
        }
        const stop = s.scene ? animation(s, box) : () => {};
        if (s.rows.length) {
            if (s.color) {
                box.append(el("div.small", {text: "Buddy template · " + s.roles.join(" → ")}));
                if (s.result) {
                    box.append(el("div.playbar", {}, [["Original", s.original], ["Approximation", s.result]].map(
                        ([label, src]) => el("figure.small", {}, [el("img", {src, alt: label}), el("figcaption", {text: label})]))));
                }
                const strength = el("input", {type: "range", min: 1, max: 100, value: s.strength});
                const value = el("output", {text: s.strength + "%"});
                strength.oninput = () => value.textContent = strength.value + "%";
                strength.onchange = () => issue("strength", Number(strength.value));
                box.append(el("label.playbar", {}, ["Strength", strength, value]));
                const actions = el("div.editBtns", {}, [
                    button("Capture frame", "capture"),
                    s.reference ? button("Remove reference", "remove") : button("Match reference…", "match")
                ]);
                if (s.roles.length > 4) {
                    actions.append(button("Choose LUT folder…", "folder"),
                        el("span.small.muted", {text: s.folder || "Choose a writable folder registered in Resolve."}));
                }
                box.append(actions);
            }
            if (s.kind === "layout") {
                const list = el("div.flowGroups", {});
                for (const group of s.groups) {
                    const dot = el("span.flowColor", {});
                    dot.style.backgroundColor = "rgb(" + group.rgb.join(",") + ")";
                    const count = group.nodes.length;
                    list.append(el("details", {}, [
                        el("summary", {}, [dot, el("strong", {text: group.name, translate: "no"}),
                            el("span.small.muted", {text: count === 1 ? "1 node" : count + " nodes"})]),
                        el("div.small", {text: group.nodes.join(" · "), translate: "no"})
                    ]));
                }
                box.append(el("div", {text: s.rows[0]}), flowMap(s, list),
                    el("div.small.muted", {text: "Expand a group to zoom in. Collapse it to see the full layout."}), list);
            } else {
                box.append(el("ol", {}, s.rows.map(row => el("li", {text: row, translate: "no"}))));
            }
            box.append(el("div.small.muted", {text: s.combined ? safety.nodes : safety[s.kind]}));
        }
        box.append(el("div.feedback", {role: "status", text: s.busy || s.note || "", translate: "no"}));
        if (s.building) box.append(button("Stop", "stop"));
        else if (s.rows.length) box.append(el("div.editBtns", {}, [
            s.allowed ? button(s.color ? "Review grade" : "Review in Fusion", "review", true) :
                button("Enable project changes…", "enable", true)
        ]));
        const lock = active => {
            for (const control of box.querySelectorAll("[data-op], input")) {
                const op = control.dataset.op;
                control.disabled = op !== "stop" && (s.busy || s.building || (active && op !== "dismiss"));
            }
        };
        lock(sending);
        return {box, stop, lock};
    }

    Buddy.on("edit_card", state => {
        const old = cards.get(state.kind);
        if (old) { old.stop(); old.box.remove(); cards.delete(state.kind); }
        if (state.remove) return;
        const card = display(state);
        cards.set(state.kind, card);
        $("editCards").append(card.box);
        if (!pane.hidden) {
            if (card.box.offsetHeight < pane.clientHeight) pane.scrollTop = pane.scrollHeight;
            else pane.scrollTop += card.box.getBoundingClientRect().top - pane.getBoundingClientRect().top - 8;
        } else if (following) scrollToBottom(false);
    });
    for (const name of ["proposal", "offer", "revert"]) {
        Buddy.on(name, data => {
            if (data && pane.hidden && following) scrollToBottom(false);
        });
    }
})();

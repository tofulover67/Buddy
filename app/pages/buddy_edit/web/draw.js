"use strict";
const paint = value => value.startsWith("#") ? value : "#" + value;

function drawLayer(ctx, layer, frame) {
    ctx.save();
    if (layer.keys) {
        const keys = layer.keys;
        const index = keys.findIndex(key => key[0] >= frame);
        const end = index < 0 ? keys.at(-1) : keys[index];
        const start = index <= 0 ? end : keys[index - 1];
        let t = start === end ? 0 : (frame - start[0]) / (end[0] - start[0]);
        if (layer.ease !== "linear") t = t*t*(3-2*t);
        const [, dx, dy, angle, scale, opacity] = start.map((v,i) => v+(end[i]-v)*t);
        const [x,y] = layer.pivot;
        ctx.translate(x+dx, y+dy);
        ctx.rotate(angle*Math.PI/180);
        ctx.scale(scale,scale);
        ctx.translate(-x,-y);
        ctx.globalAlpha *= opacity;
    }
    if (layer.layers) {
        for (const child of layer.layers) drawLayer(ctx, child, frame);
    } else {
        const path = new Path2D(layer.path || "");
        if (layer.rect) path.rect(...layer.rect);
        if (layer.ellipse) path.ellipse(...layer.ellipse, 0, 0, 2*Math.PI);
        ctx.fillStyle = paint(layer.fill);
        ctx.fill(path);
    }
    ctx.restore();
}

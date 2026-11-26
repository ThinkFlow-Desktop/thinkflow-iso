/* SPDX-License-Identifier: GPL-3.0-or-later */
/* FlowMint Rounded Window Corners — GPU SDF 4-corner rounding for ALL unmaximized windows in Cinnamon 6.4 */

const Cinnamon = imports.gi.Cinnamon;
const GObject = imports.gi.GObject;
const Meta = imports.gi.Meta;

const EFFECT_NAME = "flowmint-rounded-corners";
const CORNER_RADIUS = 12.0;

const GLSL_DECLARATIONS = `
uniform sampler2D tex;
uniform float u_buf_w;
uniform float u_buf_h;
uniform float u_fx;
uniform float u_fy;
uniform float u_fw;
uniform float u_fh;
uniform float u_radius;

void fm_round_main() {
    vec4 color = texture2D(tex, cogl_tex_coord0_in.st);
    vec2 px = cogl_tex_coord0_in.st * vec2(u_buf_w, u_buf_h);

    // Only clip inside the actual window frame rect (preserve outer drop shadows)
    bool insideFrame = (px.x >= u_fx - 0.5 && px.x <= u_fx + u_fw + 0.5 &&
                        px.y >= u_fy - 0.5 && px.y <= u_fy + u_fh + 0.5);

    float mask = 1.0;
    if (insideFrame) {
        vec2 center = vec2(u_fx + u_fw * 0.5, u_fy + u_fh * 0.5);
        vec2 halfSize = vec2(u_fw * 0.5, u_fh * 0.5);
        float r = min(u_radius, min(halfSize.x, halfSize.y));
        vec2 q = abs(px - center) - (halfSize - vec2(r));
        float dist = length(max(q, vec2(0.0))) + min(max(q.x, q.y), 0.0) - r;
        mask = 1.0 - smoothstep(-0.75, 0.75, dist);
    }

    // Un-premultiply for Cinnamon.GLSLEffect blending and apply smooth corner mask
    color.rgb /= max(color.a, 0.0001);
    color.a *= mask;
    cogl_color_out = color;
}
`;

const GLSL_CODE = "fm_round_main();\n";

const RoundedCornersEffect = GObject.registerClass({
    GTypeName: `FlowMintRoundedCornersEffect_${Math.floor(Math.random() * 1000000)}`,
}, class RoundedCornersEffect extends Cinnamon.GLSLEffect {
    vfunc_build_pipeline() {
        this.add_glsl_snippet(Cinnamon.SnippetHook.FRAGMENT, GLSL_DECLARATIONS, GLSL_CODE, true);
    }

    setBounds(bufW, bufH, fx, fy, fw, fh, radius) {
        this._vals = [bufW, bufH, fx, fy, fw, fh, radius];
        this._dirty = true;
        this.queue_repaint();
    }

    vfunc_paint_target(...params) {
        if (this._dirty && this._vals) {
            const names = ["u_buf_w", "u_buf_h", "u_fx", "u_fy", "u_fw", "u_fh", "u_radius"];
            for (let i = 0; i < names.length; i++) {
                const loc = this.get_uniform_location(names[i]);
                if (loc >= 0) this.set_uniform_float(loc, 1, [this._vals[i]]);
            }
            this._dirty = false;
        }
        super.vfunc_paint_target(...params);
    }
});

let _wmSignals = [];
let _tracked = new Map(); // actor -> { metaWin, effect, winSignals, actorSignals }

function _shouldRound(metaWin) {
    if (!metaWin) return false;
    const t = metaWin.get_window_type();
    if (
        t !== Meta.WindowType.NORMAL &&
        t !== Meta.WindowType.DIALOG &&
        t !== Meta.WindowType.MODAL_DIALOG &&
        t !== Meta.WindowType.UTILITY
    ) {
        return false;
    }
    if (metaWin.is_fullscreen()) return false;
    if (metaWin.get_maximized() !== 0) return false;
    if (metaWin.is_override_redirect && metaWin.is_override_redirect()) return false;
    return true;
}

function _updateActor(actor) {
    const rec = _tracked.get(actor);
    if (!rec) return;
    const { metaWin, effect } = rec;
    if (!_shouldRound(metaWin)) {
        effect.set_enabled(false);
        return;
    }
    const frame = metaWin.get_frame_rect();
    const buf = metaWin.get_buffer_rect();
    if (!frame || !buf || buf.width < 20 || buf.height < 20 || frame.width < 20 || frame.height < 20) {
        effect.set_enabled(false);
        return;
    }
    const fx = Math.max(0, frame.x - buf.x);
    const fy = Math.max(0, frame.y - buf.y);
    effect.setBounds(buf.width, buf.height, fx, fy, frame.width, frame.height, CORNER_RADIUS);
    effect.set_enabled(true);
}

function _untrackActor(actor, isDestroying = false) {
    const rec = _tracked.get(actor);
    if (!rec) return;
    _tracked.delete(actor);
    for (const id of rec.winSignals) {
        try { rec.metaWin.disconnect(id); } catch (_e) {}
    }
    if (!isDestroying) {
        for (const id of rec.actorSignals) {
            try { actor.disconnect(id); } catch (_e) {}
        }
        try {
            if (rec.effect && rec.effect.get_actor && rec.effect.get_actor() === actor) {
                actor.remove_effect(rec.effect);
            }
        } catch (_e) {}
    }
}

function _trackActor(actor) {
    if (!actor || _tracked.has(actor)) return;
    const metaWin = actor.get_meta_window ? actor.get_meta_window() : null;
    if (!metaWin) return;
    const t = metaWin.get_window_type();
    if (
        t !== Meta.WindowType.NORMAL &&
        t !== Meta.WindowType.DIALOG &&
        t !== Meta.WindowType.MODAL_DIALOG &&
        t !== Meta.WindowType.UTILITY
    ) {
        return;
    }

    const effect = new RoundedCornersEffect();
    actor.add_effect_with_name(EFFECT_NAME, effect);

    const winSignals = [
        metaWin.connect("size-changed", () => _updateActor(actor)),
        metaWin.connect("position-changed", () => _updateActor(actor)),
        metaWin.connect("notify::maximized-horizontally", () => _updateActor(actor)),
        metaWin.connect("notify::maximized-vertically", () => _updateActor(actor)),
        metaWin.connect("notify::fullscreen", () => _updateActor(actor)),
    ];
    const actorSignals = [
        actor.connect("destroy", () => _untrackActor(actor, true)),
    ];
    _tracked.set(actor, { metaWin, effect, winSignals, actorSignals });
    _updateActor(actor);
}

function init(_metadata) {}

function enable() {
    for (const actor of global.get_window_actors()) {
        _trackActor(actor);
    }
    _wmSignals = [
        global.window_manager.connect("map", (_wm, actor) => _trackActor(actor)),
        global.window_manager.connect("size-change", (_wm, actor) => _updateActor(actor)),
    ];
}

function disable() {
    for (const id of _wmSignals) {
        try { global.window_manager.disconnect(id); } catch (_e) {}
    }
    _wmSignals = [];
    for (const actor of Array.from(_tracked.keys())) {
        _untrackActor(actor);
    }
}

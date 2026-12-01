// SPDX-License-Identifier: GPL-3.0-or-later
const Clutter = imports.gi.Clutter;
const Gio = imports.gi.Gio;
const GLib = imports.gi.GLib;
const Pango = imports.gi.Pango;
const St = imports.gi.St;
const Main = imports.ui.main;
const Tooltips = imports.ui.tooltips;

let _box = null;
let _noteIcon = null;
let _dot = null;
let _label = null;
let _tooltip = null;
let _monitor = null;
let _monitorId = 0;
let _metroId = 0;
let _metroOffId = 0;
let _metroPeriodMs = 0;
let _panelSignals = [];
let _lastLine = null;
let _lastStatus = null;
let _lastKind = null;
let _lastSide = "right";
let _bodySizePt = 9;

function _cacheNowPath() {
    let cacheHome = GLib.getenv("XDG_CACHE_HOME") || (GLib.get_home_dir() + "/.cache");
    return cacheHome + "/flowmint/now.json";
}

function _loadFontSize() {
    try {
        let cfgHome = GLib.getenv("XDG_CONFIG_HOME") || (GLib.get_home_dir() + "/.config");
        let path = cfgHome + "/flowmint/desktop/theme_vars.json";
        let file = Gio.File.new_for_path(path);
        if (file.query_exists(null)) {
            let [ok, bytes] = file.load_contents(null);
            if (ok) {
                let data = JSON.parse(imports.byteArray.toString(bytes));
                if (data && data.body_size_pt) {
                    _bodySizePt = Number(data.body_size_pt) || 9;
                }
            }
        }
    } catch (e) {
        // Fallback 9pt
    }
}

function _findBottomPanel() {
    if (!Main.panelManager || !Main.panelManager.panels) return null;
    for (let p of Main.panelManager.panels) {
        if (p && p.panelPosition === 1) return p;
    }
    return null;
}

function _reposition() {
    if (!_box || !_box.visible) return;
    let mon = Main.layoutManager.primaryMonitor;
    if (!mon) return;
    let panel = _findBottomPanel();
    if (panel && panel.actor && !panel.actor.visible) {
        _box.hide();
        return;
    }

    let [, natW] = _box.get_preferred_width(-1);
    let [, natH] = _box.get_preferred_height(-1);
    let maxW = 560;
    if (panel && panel._centerBox) {
        let [cx] = panel._centerBox.get_transformed_position();
        let [cw] = panel._centerBox.get_transformed_size();
        if (cw > 0) {
            let space = (_lastSide === "left")
                ? (cx - mon.x - 24)
                : (mon.x + mon.width - (cx + cw) - 24);
            maxW = Math.max(320, Math.min(560, Math.floor(space)));
        }
    }
    let boxW = Math.min(maxW, Math.max(24, Math.ceil(natW)));
    let boxH = Math.ceil(natH) || 26;

    let edgeMargin = 12;
    let bottomMargin = 3;
    let y = mon.y + mon.height - boxH - bottomMargin;

    if (panel && panel.actor) {
        let [, py] = panel.actor.get_transformed_position();
        let [, ph] = panel.actor.get_transformed_size();
        if (ph > 0) {
            y = Math.round(py + Math.max(0, (ph - boxH) / 2) - 1);
        }
    }

    let x = (_lastSide === "left")
        ? Math.round(mon.x + edgeMargin)
        : Math.round(mon.x + mon.width - edgeMargin - boxW);

    x = Math.max(mon.x + 8, Math.min(mon.x + mon.width - boxW - 8, x));
    _box.set_position(x, y);
}

function _applySideLayout(side) {
    if (!_box || !_noteIcon || !_dot || !_label) return;
    if (side === "left") {
        _box.set_child_at_index(_dot, 0);
        _box.set_child_at_index(_noteIcon, 1);
        _box.set_child_at_index(_label, 2);
        _dot.add_style_class_name("flowmint-lyrics-dot-left");
        _label.clutter_text.set_line_alignment(Pango.Alignment.LEFT);
    } else {
        _box.set_child_at_index(_noteIcon, 0);
        _box.set_child_at_index(_label, 1);
        _box.set_child_at_index(_dot, 2);
        _dot.remove_style_class_name("flowmint-lyrics-dot-left");
        _label.clutter_text.set_line_alignment(Pango.Alignment.RIGHT);
    }
}

function _detectScript(text) {
    if (!text) return "latin";
    if (/[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]/.test(text)) return "arabic";
    if (/[\u3040-\u30FF\u4E00-\u9FFF\u3400-\u4DBF\uAC00-\uD7AF]/.test(text)) return "cjk";
    return "latin";
}

function _animateLineChange(newText, kind) {
    if (!_label) return;
    let wasNull = (_lastLine === null);
    _label.remove_all_transitions();
    _label.set_text(newText || "");
    if (kind === "lyric") {
        let scr = _detectScript(newText);
        if (scr === "arabic") {
            _label.set_style_class_name("flowmint-lyrics-text flowmint-lyrics-ar");
            _label.set_style("font-size: 11.5pt;");
        } else if (scr === "cjk") {
            _label.set_style_class_name("flowmint-lyrics-text flowmint-lyrics-cjk");
            _label.set_style("font-size: 10pt;");
        } else {
            _label.set_style_class_name("flowmint-lyrics-text");
            _label.set_style("font-size: 10pt;");
        }
    } else {
        _label.set_style_class_name("flowmint-lyrics-note");
        _label.set_style("font-size: 10pt;");
    }
    _reposition();

    if (wasNull || !newText) {
        _label.set_opacity(255);
        _label.set_translation(0, 0, 0);
        return;
    }

    // Fast 1-step snap transition (75ms) so lyrics stay locked to song rhythm
    _label.set_opacity(110);
    _label.set_translation(0, 3, 0);
    _label.ease({
        opacity: 255,
        translation_y: 0,
        duration: 75,
        mode: Clutter.AnimationMode.EASE_OUT_QUAD,
    });
}

function _stopMetronome() {
    if (_metroId) {
        GLib.source_remove(_metroId);
        _metroId = 0;
    }
    if (_metroOffId) {
        GLib.source_remove(_metroOffId);
        _metroOffId = 0;
    }
    _metroPeriodMs = 0;
    if (_dot) _dot.set_style("background-color: #5C120E; box-shadow: none;");
}

function _pulseMetronome(periodMs) {
    if (!_dot || _lastStatus !== "playing") return;
    _dot.set_style("background-color: #FF2A1F; box-shadow: 0 0 8px rgba(226, 35, 26, 0.95);");
    if (_metroOffId) {
        GLib.source_remove(_metroOffId);
        _metroOffId = 0;
    }
    let offDelay = Math.min(110, Math.max(60, Math.round(periodMs * 0.25)));
    _metroOffId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, offDelay, () => {
        _metroOffId = 0;
        if (_dot) _dot.set_style("background-color: #5C120E; box-shadow: none;");
        return GLib.SOURCE_REMOVE;
    });
}

function _startMetronome(periodMs) {
    let clamped = Math.max(333, Math.min(1000, Number(periodMs) || 500));
    if (_metroId && Math.abs(_metroPeriodMs - clamped) < 20) return;
    _stopMetronome();
    _metroPeriodMs = clamped;
    _pulseMetronome(clamped);
    _metroId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, clamped, () => {
        if (_lastStatus !== "playing" || _lastKind !== "lyric") {
            _metroId = 0;
            return GLib.SOURCE_REMOVE;
        }
        _pulseMetronome(_metroPeriodMs);
        return GLib.SOURCE_CONTINUE;
    });
}

function _applyPayload(data) {
    if (!_box || !_label || !_dot || !_noteIcon) return;
    let status = (data && data.status) || "none";
    let kind = (data && data.kind) || "none";
    let line = (data && data.line) || "";
    let side = (data && data.side === "left") ? "left" : "right";
    let title = (data && data.title) || "";
    let artist = (data && data.artist) || "";
    let beatMs = Number((data && data.beat_ms) || 0);

    if (kind === "none") {
        _stopMetronome();
        _box.hide();
        _lastStatus = status;
        _lastLine = null;
        return;
    }

    let panel = _findBottomPanel();
    if (panel && panel.actor && !panel.actor.visible) {
        _stopMetronome();
        _box.hide();
        return;
    }

    _lastStatus = status;
    _lastKind = kind;

    if (kind === "lyric") {
        _noteIcon.hide();
        _label.show();
        _dot.show();
        if (line !== _lastLine) {
            _animateLineChange(line, kind);
            _lastLine = line;
        }
        if (status === "playing") {
            _startMetronome(beatMs > 0 ? beatMs : 500);
        } else {
            _stopMetronome();
        }
    } else {
        _stopMetronome();
        _dot.hide();
        _noteIcon.show();
        _noteIcon.set_style("color: #8A8A8E;");
        if (kind === "instrumental") {
            _label.show();
            if ("instrumental" !== _lastLine) {
                _animateLineChange("instrumental", kind);
                _lastLine = "instrumental";
            }
        } else {
            _label.hide();
            _lastLine = null;
        }
    }

    if (status === "paused") {
        _box.add_style_class_name("flowmint-lyrics-capsule-paused");
    } else {
        _box.remove_style_class_name("flowmint-lyrics-capsule-paused");
    }

    let tip = artist ? (title + " — " + artist) : title;
    if (_tooltip) _tooltip.set_text(tip || "ThinkFlow Lirik");

    _lastStatus = status;
    _lastSide = side;
    _applySideLayout(side);
    _box.show();
    GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
        _reposition();
        return GLib.SOURCE_REMOVE;
    });
}

function _readNowFile() {
    try {
        let file = Gio.File.new_for_path(_cacheNowPath());
        if (!file.query_exists(null)) {
            _applyPayload({ status: "none", kind: "none" });
            return;
        }
        let [ok, bytes] = file.load_contents(null);
        if (!ok) return;
        let text = imports.byteArray.toString(bytes).trim();
        if (!text) return;
        _applyPayload(JSON.parse(text));
    } catch (e) {
        // Abaikan pembacaan parsial
    }
}

function init() {
    _loadFontSize();
}

function enable() {
    _loadFontSize();
    _box = new St.BoxLayout({
        style_class: "flowmint-lyrics-capsule",
        style: "background-color: transparent; border: none; box-shadow: none; padding: 2px 4px;",
        reactive: true,
        vertical: false,
        y_align: Clutter.ActorAlign.CENTER,
    });

    _noteIcon = new St.Icon({
        icon_name: "audio-x-generic-symbolic",
        icon_size: 14,
        style_class: "flowmint-lyrics-note-icon",
        y_align: Clutter.ActorAlign.CENTER,
    });
    _dot = new St.Widget({
        style_class: "flowmint-lyrics-dot",
        y_align: Clutter.ActorAlign.CENTER,
    });
    _label = new St.Label({
        style_class: "flowmint-lyrics-note",
        text: "",
        y_align: Clutter.ActorAlign.CENTER,
    });
    _label.clutter_text.set_ellipsize(Pango.EllipsizeMode.END);
    _label.clutter_text.set_single_line_mode(true);
    _label.set_style("font-size: " + _bodySizePt + "pt;");

    _box.add_child(_noteIcon);
    _box.add_child(_label);
    _box.add_child(_dot);
    _tooltip = new Tooltips.Tooltip(_box, "ThinkFlow Lirik");

    Main.layoutManager.addChrome(_box, { visibleInFullscreen: false, affectsStruts: false });
    _box.hide();

    let panel = _findBottomPanel();
    if (panel && panel.actor) {
        _panelSignals.push([panel.actor, panel.actor.connect("notify::visible", () => _readNowFile())]);
        _panelSignals.push([panel.actor, panel.actor.connect("notify::allocation", () => _reposition())]);
    }

    let nowFile = Gio.File.new_for_path(_cacheNowPath());
    let parent = nowFile.get_parent();
    if (parent && !parent.query_exists(null)) {
        parent.make_directory_with_parents(null);
    }
    _monitor = nowFile.monitor_file(Gio.FileMonitorFlags.NONE, null);
    _monitorId = _monitor.connect("changed", (_m, _f, _o, eventType) => {
        if (
            eventType === Gio.FileMonitorEvent.CHANGED ||
            eventType === Gio.FileMonitorEvent.CREATED ||
            eventType === Gio.FileMonitorEvent.CHANGES_DONE_HINT ||
            eventType === Gio.FileMonitorEvent.MOVED_IN
        ) {
            _readNowFile();
        }
    });

    _readNowFile();
}

function disable() {
    _stopMetronome();
    if (_monitor && _monitorId) {
        _monitor.disconnect(_monitorId);
        _monitorId = 0;
    }
    if (_monitor) {
        _monitor.cancel();
        _monitor = null;
    }
    for (let [obj, sigId] of _panelSignals) {
        try { obj.disconnect(sigId); } catch (e) {}
    }
    _panelSignals = [];
    if (_box) {
        Main.layoutManager.removeChrome(_box);
        _box.destroy();
        _box = null;
    }
    _noteIcon = null;
    _dot = null;
    _label = null;
    _tooltip = null;
    _lastLine = null;
    _lastStatus = null;
}

/* SPDX-License-Identifier: GPL-3.0-or-later */
/* FlowMint F3 Control Center — Ubuntu Quick Settings layout, inline drawers, real-time sliders, 0-lag sysfs reads */

const Applet = imports.ui.applet;
const Clutter = imports.gi.Clutter;
const Gio = imports.gi.Gio;
const GLib = imports.gi.GLib;
const Gtk = imports.gi.Gtk;
const Main = imports.ui.main;
const Pango = imports.gi.Pango;
const PopupMenu = imports.ui.popupMenu;
const Slider = imports.ui.slider;
const St = imports.gi.St;
const Tweener = imports.ui.tweener;
const Util = imports.misc.util;

function _loadMenuTransition() {
    const dirs = [
        `${GLib.get_home_dir()}/.local/share/cinnamon/applets/flowmint-menu@flowmint`,
        "/usr/share/thinkflow/shell/start-menu/flowmint-menu@flowmint",
    ];
    for (const dir of dirs) {
        if (GLib.file_test(`${dir}/menuTransition.js`, GLib.FileTest.EXISTS)) {
            if (imports.searchPath.indexOf(dir) === -1) imports.searchPath.unshift(dir);
            return imports.menuTransition;
        }
    }
    return null;
}

function stabilizePopupMenu(menu, shouldAnimate) {
    if (!menu || menu._fmStabilized) return;
    menu._fmStabilized = true;
    const MT = _loadMenuTransition();
    if (MT) {
        MT.attachPopupTransition(menu, {
            openMs: 110,
            closeMs: 85,
            offsetY: -8,
            shouldAnimate: shouldAnimate || (() => true),
        });
        return;
    }
    const origOpen = menu.open.bind(menu);
    const origClose = menu.close.bind(menu);
    menu.open = () => {
        Tweener.removeTweens(menu.actor);
        menu.animating = false;
        menu.actor.opacity = 255;
        menu.actor.set_size(-1, -1);
        origOpen(false);
    };
    menu.close = () => {
        Tweener.removeTweens(menu.actor);
        menu.animating = false;
        menu.actor.opacity = 255;
        menu.actor.set_size(-1, -1);
        origClose(false);
    };
}

const BLUR_UUID = "BlurCinnamon@klangman";
const POWER_DBUS_BASE = [
    "/usr/bin/gdbus", "call", "--session",
    "--dest", "org.cinnamon.SettingsDaemon.Power",
    "--object-path", "/org/cinnamon/SettingsDaemon/Power",
    "--method",
];

function readTextFile(path) {
    try {
        const [ok, bytes] = GLib.file_get_contents(path);
        if (!ok) return "";
        return imports.byteArray.toString(bytes).trim();
    } catch (_e) {
        return "";
    }
}

function findFirstSysDir(base, prefix) {
    try {
        const dir = Gio.File.new_for_path(base);
        const en = dir.enumerate_children("standard::name", Gio.FileQueryInfoFlags.NONE, null);
        let info;
        while ((info = en.next_file(null)) !== null) {
            const name = info.get_name();
            if (!prefix || name.startsWith(prefix)) {
                return `${base}/${name}`;
            }
        }
    } catch (_e) {}
    return null;
}

function runAsync(argv, callback) {
    try {
        const proc = Gio.Subprocess.new(
            argv,
            Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE
        );
        proc.communicate_utf8_async(null, null, (p, res) => {
            try {
                const [, stdout] = p.communicate_utf8_finish(res);
                if (callback) callback((stdout || "").trim());
            } catch (_e) {
                if (callback) callback("");
            }
        });
    } catch (_e) {
        if (callback) callback("");
    }
}

function safeSettings(schemaId) {
    try {
        const src = Gio.SettingsSchemaSource.get_default();
        if (src && src.lookup(schemaId, true)) {
            return new Gio.Settings({ schema_id: schemaId });
        }
    } catch (_e) {}
    return null;
}

class FlowMintControlCenter extends Applet.IconApplet {
    constructor(metadata, orientation, panelHeight, instanceId) {
        super(orientation, panelHeight, instanceId);
        this.metadata = metadata;
        this._ensureAppletStylesheet();
        const themeCtx = St.ThemeContext.get_for_stage(global.stage);
        this._themeCtxChangedId = themeCtx ? themeCtx.connect("changed", () => this._ensureAppletStylesheet()) : 0;
        this._themeSetId = Main.themeManager ? Main.themeManager.connect("theme-set", () => this._ensureAppletStylesheet()) : 0;
        this._iconDark = `${metadata.path}/icon.svg`;
        this._iconLight = `${metadata.path}/icon-light.svg`;
        this._themeSettings = safeSettings("org.cinnamon.theme");
        this._applyPanelIcon();
        this.set_applet_tooltip("ThinkFlow Control Center");

        this._cinnamonSettings = safeSettings("org.cinnamon");
        this._ifaceSettings = safeSettings("org.cinnamon.desktop.interface");
        const ecoStatePath = `${GLib.get_user_config_dir()}/flowmint/eco-state.json`;
        const shouldAnimate = () =>
            (!this._cinnamonSettings || this._cinnamonSettings.get_boolean("desktop-effects")) &&
            (!this._ifaceSettings || this._ifaceSettings.get_boolean("enable-animations")) &&
            !GLib.file_test(ecoStatePath, GLib.FileTest.EXISTS);

        this.menuManager = new PopupMenu.PopupMenuManager(this);
        this.menu = new Applet.AppletPopupMenu(this, orientation);
        stabilizePopupMenu(this.menu, shouldAnimate);
        this.menu.setCustomStyleClass("fm-cc-shell");
        this.menu.box.set_style_class_name("fm-cc-box");
        this.menuManager.addMenu(this.menu);
        this._wsButtons = [];
        this._lastRefreshMs = 0;

        const home = GLib.get_home_dir();
        this._modeBin = `${home}/.local/bin/flowmint-mode`;
        this._settingsBin = `${home}/.local/bin/flowmint-settings`;
        if (this._themeSettings) {
            this._themeSettings.connect("changed::name", () => {
                this._applyPanelIcon();
                this._refreshThemeAndSaver();
            });
        }
        this._colorSettings = safeSettings("org.cinnamon.settings-daemon.plugins.color");
        this._notifSettings = safeSettings("org.cinnamon.desktop.notifications");

        this._batDir = findFirstSysDir("/sys/class/power_supply", "BAT");
        this._briDir = findFirstSysDir("/sys/class/backlight", "");

        this._wifiOn = false;
        this._btOn = false;
        this._muted = false;
        this._syncingSliders = false;
        this._activeDrawer = null; // "wifi" | "bt" | null
        this._drawerGen = 0;

        // Leading-edge throttle state for real-time slider dragging
        this._volLastMs = 0;
        this._volTrailId = 0;
        this._volPendingPct = null;
        this._briLastMs = 0;
        this._briTrailId = 0;
        this._briPendingPct = null;

        this._buildUi();

        this.menu.connect("open-state-changed", (_m, isOpen) => {
            if (isOpen) {
                this._closeDrawer();
                this._refreshState();
            }
        });
    }

    _applyPanelIcon() {
        const isLight = this._themeSettings && this._themeSettings.get_string("name") === "FlowMint-Light";
        const iconPath = (isLight && GLib.file_test(this._iconLight, GLib.FileTest.EXISTS)) ? this._iconLight : this._iconDark;
        if (GLib.file_test(iconPath, GLib.FileTest.EXISTS)) {
            this.set_applet_icon_path(iconPath);
            this._applet_icon.set_style("icon-size: 16px;");
        } else {
            this.set_applet_icon_symbolic_name("preferences-system-symbolic");
        }
    }

    on_applet_clicked() {
        this.menu.toggle();
    }

    _buildUi() {
        const section = new PopupMenu.PopupMenuSection();
        this.menu.addMenuItem(section);

        const root = new St.BoxLayout({ style_class: "fm-cc-root", vertical: true });
        this._root = root;
        root.set_width(360);
        section.actor.add_actor(root);

        const INNER_W = 332; // 360 - 14*2 padding (exact fixed layout width)
        const PILL_W = 162;  // (332 - 8 spacing) / 2
        const PILL_H = 50;

        // 1. Top Utility Header: Battery pill (left) + circular buttons (right)
        const topBar = new St.BoxLayout({ style_class: "fm-cc-topbar", vertical: false });
        topBar.set_width(INNER_W);

        this._batBtn = new St.Button({
            style_class: "fm-cc-bat-pill",
            reactive: true,
            can_focus: true,
            track_hover: true,
        });
        this._batBtn.set_width(80);
        this._batBtn.set_height(32);
        const batRow = new St.BoxLayout({ vertical: false, style: "spacing: 6px;" });
        this._batIcon = new St.Icon({ icon_name: "battery-good-symbolic", icon_size: 16 });
        this._batLbl = new St.Label({ text: "100%", style_class: "fm-cc-bat-label", y_align: Clutter.ActorAlign.CENTER });
        this._batLbl.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
        batRow.add(this._batIcon, { y_align: St.Align.MIDDLE });
        batRow.add(this._batLbl, { y_align: St.Align.MIDDLE });
        this._batBtn.set_child(batRow);
        this._batBtn.connect("clicked", () => {
            this.menu.close();
            Util.spawn([this._settingsBin, "system"]);
        });
        topBar.add(this._batBtn);
        topBar.add(new St.Bin(), { expand: true });

        const topBtns = new St.BoxLayout({ style_class: "fm-cc-top-actions", vertical: false });
        topBtns.add(this._makeCircleBtn("camera-photo-symbolic", () => {
            this.menu.close();
            Util.spawn(["gnome-screenshot", "-i"]);
        }));
        topBtns.add(this._makeCircleBtn("emblem-system-symbolic", () => {
            this.menu.close();
            Util.spawn([this._settingsBin]);
        }));
        topBtns.add(this._makeCircleBtn("system-lock-screen-symbolic", () => {
            this.menu.close();
            Util.spawnCommandLine("cinnamon-screensaver-command -l");
        }));
        topBtns.add(this._makeCircleBtn("system-shutdown-symbolic", () => {
            this.menu.close();
            Util.spawnCommandLine("cinnamon-session-quit --power-off");
        }, "fm-cc-circle-power"));
        topBar.add(topBtns);
        root.add(topBar);

        // 2. Real-time Sliders: Volume + Brightness (fixed inner width)
        const slidersBox = new St.BoxLayout({ style_class: "fm-cc-sliders", vertical: true });
        slidersBox.set_width(INNER_W);

        const volRow = new St.BoxLayout({ style_class: "fm-cc-slider-row", vertical: false });
        this._volIcon = new St.Icon({ icon_name: "audio-volume-high-symbolic", icon_size: 16 });
        const volMuteBtn = new St.Button({
            style_class: "fm-cc-slider-icon-btn",
            reactive: true,
            can_focus: true,
            track_hover: true,
            child: this._volIcon,
        });
        volMuteBtn.connect("clicked", () => {
            runAsync(["/usr/bin/pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"], () => this._refreshVolume());
        });
        this._volSlider = new Slider.Slider(0.5);
        this._volSlider.actor.add_style_class_name("fm-cc-slider");
        this._volSlider.actor.set_width(226);
        this._volSlider.connect("value-changed", (_s, val) => this._onVolSliderChanged(val));
        this._volPctLbl = new St.Label({ text: "--%", style_class: "fm-cc-slider-pct", y_align: Clutter.ActorAlign.CENTER });
        this._volPctLbl.set_width(38);
        volRow.add(volMuteBtn, { y_align: St.Align.MIDDLE });
        volRow.add(this._volSlider.actor, { expand: true, x_fill: true, y_align: St.Align.MIDDLE });
        volRow.add(this._volPctLbl, { y_align: St.Align.MIDDLE });
        slidersBox.add(volRow);

        const briRow = new St.BoxLayout({ style_class: "fm-cc-slider-row", vertical: false });
        const briIconWrap = new St.Bin({
            style_class: "fm-cc-slider-icon-btn",
            child: new St.Icon({ icon_name: "display-brightness-symbolic", icon_size: 16 }),
        });
        this._briSlider = new Slider.Slider(0.5);
        this._briSlider.actor.add_style_class_name("fm-cc-slider");
        this._briSlider.actor.set_width(226);
        this._briSlider.connect("value-changed", (_s, val) => this._onBriSliderChanged(val));
        this._briPctLbl = new St.Label({ text: "--%", style_class: "fm-cc-slider-pct", y_align: Clutter.ActorAlign.CENTER });
        this._briPctLbl.set_width(38);
        briRow.add(briIconWrap, { y_align: St.Align.MIDDLE });
        briRow.add(this._briSlider.actor, { expand: true, x_fill: true, y_align: St.Align.MIDDLE });
        briRow.add(this._briPctLbl, { y_align: St.Align.MIDDLE });
        slidersBox.add(briRow);

        root.add(slidersBox);

        // 3. Fixed-size 2x3 Quick Toggle Pills + Inline Dropdown Drawer
        const row1 = new St.BoxLayout({ style_class: "fm-cc-grid-row", vertical: false });
        row1.set_width(INNER_W);
        this._wifiTile = this._makeSplitPill(
            "network-wireless-symbolic", "Wi-Fi", "...", PILL_W, PILL_H,
            () => {
                const target = this._wifiOn ? "off" : "on";
                this._wifiOn = !this._wifiOn;
                this._setPillActive(this._wifiTile, this._wifiOn, this._wifiOn ? "Aktif" : "Nonaktif");
                runAsync(["/usr/bin/nmcli", "radio", "wifi", target], () => {
                    this._refreshWifi();
                    if (this._activeDrawer === "wifi") this._populateWifiDrawer();
                });
            },
            () => this._toggleDrawer("wifi")
        );
        this._btTile = this._makeSplitPill(
            "bluetooth-active-symbolic", "Bluetooth", "...", PILL_W, PILL_H,
            () => {
                const action = this._btOn ? "block" : "unblock";
                this._btOn = !this._btOn;
                this._setPillActive(this._btTile, this._btOn, this._btOn ? "Aktif" : "Nonaktif");
                runAsync(["/usr/sbin/rfkill", action, "bluetooth"], () => {
                    this._refreshBluetooth();
                    if (this._activeDrawer === "bt") this._populateBtDrawer();
                });
            },
            () => this._toggleDrawer("bt")
        );
        row1.add(this._wifiTile.wrap);
        row1.add(this._btTile.wrap);
        root.add(row1);

        // Inline Drawer (fixed width = INNER_W)
        this._drawerBox = new St.BoxLayout({ style_class: "fm-cc-drawer", vertical: true });
        this._drawerBox.set_width(INNER_W);
        this._drawerBox.hide();
        root.add(this._drawerBox);

        const row2 = new St.BoxLayout({ style_class: "fm-cc-grid-row", vertical: false });
        row2.set_width(INNER_W);
        this._nightTile = this._makePill("weather-clear-night-symbolic", "Cahaya Malam", "Mati", PILL_W, PILL_H, () => {
            if (!this._colorSettings) return;
            const next = !this._colorSettings.get_boolean("night-light-enabled");
            this._colorSettings.set_boolean("night-light-enabled", next);
            this._refreshNightAndDnd();
        });
        this._themeTile = this._makePill("preferences-desktop-theme-symbolic", "Mode Gelap", "ThinkFlow Dark", PILL_W, PILL_H, () => {
            runAsync([this._modeBin, "toggle"], () => this._refreshThemeAndSaver());
        });
        row2.add(this._nightTile.wrap);
        row2.add(this._themeTile.wrap);
        root.add(row2);

        const row3 = new St.BoxLayout({ style_class: "fm-cc-grid-row", vertical: false });
        row3.set_width(INNER_W);
        this._saverTile = this._makePill("battery-low-symbolic", "Mode Hemat", "Normal", PILL_W, PILL_H, () => {
            runAsync([this._modeBin, "saver-toggle"], () => this._refreshThemeAndSaver());
        });
        this._dndTile = this._makePill("notifications-disabled-symbolic", "Jangan Ganggu", "Mati", PILL_W, PILL_H, () => {
            if (!this._notifSettings) return;
            const curDisp = this._notifSettings.get_boolean("display-notifications");
            this._notifSettings.set_boolean("display-notifications", !curDisp);
            this._refreshNightAndDnd();
        });
        row3.add(this._saverTile.wrap);
        row3.add(this._dndTile.wrap);
        root.add(row3);

        // 4. Fixed-width Workspace Strip
        const wsBar = new St.BoxLayout({ style_class: "fm-cc-ws-bar", vertical: false });
        wsBar.set_width(INNER_W);
        wsBar.add(new St.Icon({ icon_name: "view-grid-symbolic", icon_size: 14, style_class: "fm-cc-ws-label" }), { y_align: St.Align.MIDDLE });
        this._wsRow = new St.BoxLayout({ style_class: "fm-cc-ws-row", vertical: false });
        this._wsRow.set_width(INNER_W - 22);
        wsBar.add(this._wsRow);
        root.add(wsBar);
    }

    _makeCircleBtn(iconName, onClick, extraClass) {
        const btn = new St.Button({
            style_class: extraClass ? `fm-cc-circle-btn ${extraClass}` : "fm-cc-circle-btn",
            reactive: true,
            can_focus: true,
            track_hover: true,
            child: new St.Icon({ icon_name: iconName, icon_size: 15 }),
        });
        btn.connect("clicked", onClick);
        return btn;
    }

    _makeEllipsizedLabel(text, styleClass) {
        const lbl = new St.Label({ text, style_class: styleClass });
        lbl.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        return lbl;
    }

    _makePill(iconName, title, sub, width, height, onClick) {
        const btn = new St.Button({
            style_class: "fm-cc-pill",
            x_align: St.Align.START,
            x_fill: true,
            reactive: true,
            can_focus: true,
            track_hover: true,
        });
        btn.set_width(width);
        btn.set_height(height);
        const row = new St.BoxLayout({ vertical: false, style: "spacing: 8px;" });
        const icon = new St.Icon({ icon_name: iconName, icon_size: 16 });
        const col = new St.BoxLayout({ vertical: true, y_align: Clutter.ActorAlign.CENTER });
        col.set_width(width - 48);
        const titleLbl = this._makeEllipsizedLabel(title, "fm-cc-pill-title");
        const subLbl = this._makeEllipsizedLabel(sub, "fm-cc-pill-sub");
        col.add(titleLbl);
        col.add(subLbl);
        row.add(icon, { y_align: St.Align.MIDDLE });
        row.add(col, { expand: true });
        btn.set_child(row);
        btn.connect("clicked", onClick);
        return { wrap: btn, target: btn, titleLbl, subLbl };
    }

    _makeSplitPill(iconName, title, sub, width, height, onToggle, onOpenDrawer) {
        const wrap = new St.BoxLayout({ style_class: "fm-cc-pill fm-cc-split-pill", vertical: false });
        wrap.set_width(width);
        wrap.set_height(height);
        const arrowW = 28;
        const mainW = width - arrowW - 2;
        const mainBtn = new St.Button({
            style_class: "fm-cc-split-main",
            x_align: St.Align.START,
            x_fill: true,
            reactive: true,
            can_focus: true,
            track_hover: true,
        });
        mainBtn.set_width(mainW);
        mainBtn.set_height(height);
        const row = new St.BoxLayout({ vertical: false, style: "spacing: 7px;" });
        const icon = new St.Icon({ icon_name: iconName, icon_size: 16 });
        const col = new St.BoxLayout({ vertical: true, y_align: Clutter.ActorAlign.CENTER });
        col.set_width(mainW - 42);
        const titleLbl = this._makeEllipsizedLabel(title, "fm-cc-pill-title");
        const subLbl = this._makeEllipsizedLabel(sub, "fm-cc-pill-sub");
        col.add(titleLbl);
        col.add(subLbl);
        row.add(icon, { y_align: St.Align.MIDDLE });
        row.add(col, { expand: true });
        mainBtn.set_child(row);
        mainBtn.connect("clicked", onToggle);

        const arrowIcon = new St.Icon({ icon_name: "pan-end-symbolic", icon_size: 13 });
        const arrowBtn = new St.Button({
            style_class: "fm-cc-split-arrow",
            reactive: true,
            can_focus: true,
            track_hover: true,
            child: arrowIcon,
        });
        arrowBtn.set_width(arrowW);
        arrowBtn.set_height(height);
        arrowBtn.connect("clicked", onOpenDrawer);

        wrap.add(mainBtn);
        wrap.add(arrowBtn);
        return { wrap, target: wrap, titleLbl, subLbl, arrowIcon };
    }

    _setPillActive(pill, active, subText) {
        pill.subLbl.set_text(subText);
        if (active) {
            pill.target.add_style_class_name("fm-cc-pill-active");
        } else {
            pill.target.remove_style_class_name("fm-cc-pill-active");
        }
    }

    /* ---------- Inline Drawers (Wi-Fi & Bluetooth, race-safe + scrollable) ---------- */
    _closeDrawer() {
        this._drawerGen++;
        this._activeDrawer = null;
        this._drawerBox.hide();
        this._drawerBox.destroy_all_children();
        this._wifiTile.arrowIcon.set_icon_name("pan-end-symbolic");
        this._btTile.arrowIcon.set_icon_name("pan-end-symbolic");
    }

    _toggleDrawer(kind) {
        if (this._activeDrawer === kind) {
            this._closeDrawer();
            return;
        }
        this._closeDrawer();
        this._activeDrawer = kind;
        if (kind === "wifi") {
            this._wifiTile.arrowIcon.set_icon_name("pan-down-symbolic");
            this._populateWifiDrawer();
        } else {
            this._btTile.arrowIcon.set_icon_name("pan-down-symbolic");
            this._populateBtDrawer();
        }
        this._drawerBox.show();
    }

    _populateWifiDrawer() {
        const gen = ++this._drawerGen;
        this._drawerBox.destroy_all_children();
        const hdr = new St.BoxLayout({ style_class: "fm-cc-drawer-hdr", vertical: false });
        hdr.add(new St.Label({ text: "Jaringan Wi-Fi", style_class: "fm-cc-drawer-title" }), { expand: true });
        const refBtn = new St.Button({ style_class: "fm-cc-drawer-link", reactive: true, track_hover: true, label: "Pindai" });
        refBtn.connect("clicked", () => this._populateWifiDrawer());
        hdr.add(refBtn);
        this._drawerBox.add(hdr);

        if (!this._wifiOn) {
            this._drawerBox.add(new St.Label({ text: "Wi-Fi sedang nonaktif.", style_class: "fm-cc-drawer-empty" }));
            return;
        }

        const scroll = new St.ScrollView({
            style_class: "fm-cc-drawer-scroll",
            hscrollbar_policy: Gtk.PolicyType.NEVER,
            vscrollbar_policy: Gtk.PolicyType.AUTOMATIC,
        });
        const listBox = new St.BoxLayout({ style_class: "fm-cc-drawer-list", vertical: true });
        listBox.add(new St.Label({ text: "Memuat daftar jaringan...", style_class: "fm-cc-drawer-empty" }));
        scroll.add_actor(listBox);
        this._drawerBox.add(scroll);

        const footBtn = new St.Button({
            style_class: "fm-cc-drawer-footer",
            reactive: true,
            track_hover: true,
            label: "Semua Pengaturan Wi-Fi...",
        });
        footBtn.connect("clicked", () => {
            this.menu.close();
            Util.spawn([this._settingsBin, "network"]);
        });
        this._drawerBox.add(footBtn);

        runAsync(["/usr/bin/nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "dev", "wifi", "list"], (out) => {
            if (gen !== this._drawerGen || this._activeDrawer !== "wifi") return;
            listBox.destroy_all_children();
            const seen = new Set();
            const items = [];
            for (const line of out.split("\n")) {
                if (!line.trim()) continue;
                const parts = line.split(":");
                if (parts.length < 4) continue;
                const inUse = parts[0] === "*";
                const ssid = parts[1].trim();
                const sig = parseInt(parts[2], 10) || 0;
                const sec = parts[3] && parts[3] !== "--";
                if (!ssid || seen.has(ssid)) continue;
                seen.add(ssid);
                items.push({ inUse, ssid, sig, sec });
            }
            items.sort((a, b) => (b.inUse - a.inUse) || (b.sig - a.sig));

            if (items.length === 0) {
                listBox.add(new St.Label({ text: "Tidak ada jaringan ditemukan.", style_class: "fm-cc-drawer-empty" }));
                return;
            }
            for (const net of items.slice(0, 8)) {
                const rowBtn = new St.Button({
                    style_class: net.inUse ? "fm-cc-drawer-item fm-cc-drawer-item-active" : "fm-cc-drawer-item",
                    x_align: St.Align.START,
                    x_fill: true,
                    reactive: true,
                    track_hover: true,
                });
                const r = new St.BoxLayout({ vertical: false, style: "spacing: 8px;" });
                r.add(new St.Icon({ icon_name: "network-wireless-symbolic", icon_size: 14 }), { y_align: St.Align.MIDDLE });
                r.add(this._makeEllipsizedLabel(net.ssid, "fm-cc-drawer-item-name"), { expand: true, y_align: St.Align.MIDDLE });
                if (net.inUse) {
                    r.add(new St.Label({ text: "Terhubung", style_class: "fm-cc-drawer-item-meta" }), { y_align: St.Align.MIDDLE });
                } else {
                    r.add(new St.Label({ text: `${net.sig}%`, style_class: "fm-cc-drawer-item-meta" }), { y_align: St.Align.MIDDLE });
                    if (net.sec) {
                        r.add(new St.Icon({ icon_name: "network-wireless-encrypted-symbolic", icon_size: 12, style_class: "fm-cc-lock-icon" }), { y_align: St.Align.MIDDLE });
                    }
                }
                rowBtn.set_child(r);
                rowBtn.connect("clicked", () => {
                    if (net.inUse) {
                        runAsync(["/usr/bin/nmcli", "connection", "down", net.ssid], () => {
                            this._refreshWifi();
                            this._populateWifiDrawer();
                        });
                    } else {
                        this._setPillActive(this._wifiTile, true, "Menghubungkan...");
                        runAsync(["/usr/bin/nmcli", "dev", "wifi", "connect", net.ssid], () => {
                            this._refreshWifi();
                            this._populateWifiDrawer();
                        });
                    }
                });
                listBox.add(rowBtn);
            }
        });
    }

    _populateBtDrawer() {
        const gen = ++this._drawerGen;
        this._drawerBox.destroy_all_children();
        const hdr = new St.BoxLayout({ style_class: "fm-cc-drawer-hdr", vertical: false });
        hdr.add(new St.Label({ text: "Perangkat Bluetooth", style_class: "fm-cc-drawer-title" }), { expand: true });
        this._drawerBox.add(hdr);

        if (!this._btOn) {
            this._drawerBox.add(new St.Label({ text: "Bluetooth sedang nonaktif.", style_class: "fm-cc-drawer-empty" }));
            return;
        }

        const scroll = new St.ScrollView({
            style_class: "fm-cc-drawer-scroll",
            hscrollbar_policy: Gtk.PolicyType.NEVER,
            vscrollbar_policy: Gtk.PolicyType.AUTOMATIC,
        });
        const listBox = new St.BoxLayout({ style_class: "fm-cc-drawer-list", vertical: true });
        listBox.add(new St.Label({ text: "Memuat perangkat...", style_class: "fm-cc-drawer-empty" }));
        scroll.add_actor(listBox);
        this._drawerBox.add(scroll);

        const footBtn = new St.Button({
            style_class: "fm-cc-drawer-footer",
            reactive: true,
            track_hover: true,
            label: "Kelola Bluetooth...",
        });
        footBtn.connect("clicked", () => {
            this.menu.close();
            Util.spawn(["blueman-manager"]);
        });
        this._drawerBox.add(footBtn);

        runAsync(["/usr/bin/bluetoothctl", "devices"], (out) => {
            if (gen !== this._drawerGen || this._activeDrawer !== "bt") return;
            listBox.destroy_all_children();
            const lines = out.split("\n").filter((l) => l.startsWith("Device "));
            if (lines.length === 0) {
                listBox.add(new St.Label({ text: "Belum ada perangkat tersimpan.", style_class: "fm-cc-drawer-empty" }));
                return;
            }
            for (const ln of lines.slice(0, 6)) {
                const m = ln.match(/^Device\s+(\S+)\s+(.+)$/);
                if (!m) continue;
                const [, mac, name] = m;
                const rowBtn = new St.Button({
                    style_class: "fm-cc-drawer-item",
                    x_align: St.Align.START,
                    x_fill: true,
                    reactive: true,
                    track_hover: true,
                });
                const r = new St.BoxLayout({ vertical: false, style: "spacing: 8px;" });
                r.add(new St.Icon({ icon_name: "bluetooth-active-symbolic", icon_size: 14 }), { y_align: St.Align.MIDDLE });
                r.add(this._makeEllipsizedLabel(name, "fm-cc-drawer-item-name"), { expand: true, y_align: St.Align.MIDDLE });
                r.add(new St.Label({ text: "Hubungkan", style_class: "fm-cc-drawer-item-meta" }), { y_align: St.Align.MIDDLE });
                rowBtn.set_child(r);
                rowBtn.connect("clicked", () => {
                    runAsync(["/usr/bin/bluetoothctl", "connect", mac], () => this._refreshBluetooth());
                });
                listBox.add(rowBtn);
            }
        });
    }

    /* ---------- Real-Time Leading-Edge Throttled Sliders ---------- */
    _applyVolumeNow(pct) {
        this._volLastMs = GLib.get_monotonic_time() / 1000;
        runAsync(["/usr/bin/pactl", "set-sink-volume", "@DEFAULT_SINK@", `${pct}%`]);
    }

    _onVolSliderChanged(val) {
        if (this._syncingSliders) return;
        const pct = Math.round(Math.max(0, Math.min(1, val)) * 100);
        this._volPctLbl.set_text(`${pct}%`);
        this._volIcon.set_icon_name(
            pct === 0 ? "audio-volume-muted-symbolic" : pct < 40 ? "audio-volume-low-symbolic" : pct < 75 ? "audio-volume-medium-symbolic" : "audio-volume-high-symbolic"
        );
        this._volPendingPct = pct;

        const nowMs = GLib.get_monotonic_time() / 1000;
        if (nowMs - this._volLastMs >= 45) {
            this._applyVolumeNow(pct);
            this._volPendingPct = null;
        }
        if (!this._volTrailId) {
            this._volTrailId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 55, () => {
                this._volTrailId = 0;
                if (this._volPendingPct !== null) {
                    const p = this._volPendingPct;
                    this._volPendingPct = null;
                    this._applyVolumeNow(p);
                }
                return false;
            });
        }
    }

    _applyBrightnessNow(pct) {
        this._briLastMs = GLib.get_monotonic_time() / 1000;
        runAsync([...POWER_DBUS_BASE, "org.cinnamon.SettingsDaemon.Power.Screen.SetPercentage", `${pct}`]);
    }

    _onBriSliderChanged(val) {
        if (this._syncingSliders) return;
        const pct = Math.max(5, Math.round(Math.max(0, Math.min(1, val)) * 100));
        this._briPctLbl.set_text(`${pct}%`);
        this._briPendingPct = pct;

        const nowMs = GLib.get_monotonic_time() / 1000;
        if (nowMs - this._briLastMs >= 55) {
            this._applyBrightnessNow(pct);
            this._briPendingPct = null;
        }
        if (!this._briTrailId) {
            this._briTrailId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 65, () => {
                this._briTrailId = 0;
                if (this._briPendingPct !== null) {
                    const p = this._briPendingPct;
                    this._briPendingPct = null;
                    this._applyBrightnessNow(p);
                }
                return false;
            });
        }
    }

    /* ---------- Fast State Refresh (Sysfs + Gio.Settings + Async) ---------- */
    _refreshState() {
        this._refreshThemeAndSaver();
        this._refreshNightAndDnd();
        this._refreshWorkspaces();
        const nowMs = Date.now();
        if (nowMs - this._lastRefreshMs < 1500) {
            return;
        }
        this._lastRefreshMs = nowMs;
        this._refreshBatteryFast();
        this._refreshBrightnessFast();
        this._refreshWifi();
        this._refreshBluetooth();
        this._refreshVolume();
    }

    _refreshBatteryFast() {
        if (!this._batDir) {
            this._batLbl.set_text("AC");
            this._batIcon.set_icon_name("ac-adapter-symbolic");
            return;
        }
        const cap = parseInt(readTextFile(`${this._batDir}/capacity`), 10);
        const status = readTextFile(`${this._batDir}/status`).toLowerCase();
        if (isNaN(cap)) {
            this._batLbl.set_text("AC");
            return;
        }
        const charging = status.includes("charg");
        this._batLbl.set_text(`${cap}%`);
        let icon = "battery-full-symbolic";
        if (charging) icon = "battery-good-charging-symbolic";
        else if (cap <= 15) icon = "battery-caution-symbolic";
        else if (cap <= 35) icon = "battery-low-symbolic";
        else if (cap <= 75) icon = "battery-good-symbolic";
        this._batIcon.set_icon_name(icon);
    }

    _refreshBrightnessFast() {
        if (this._briDir) {
            const cur = parseInt(readTextFile(`${this._briDir}/brightness`), 10);
            const max = parseInt(readTextFile(`${this._briDir}/max_brightness`), 10);
            if (!isNaN(cur) && max > 0) {
                const num = Math.max(0, Math.min(100, Math.round((cur / max) * 100)));
                this._syncingSliders = true;
                this._briSlider.setValue(num / 100);
                this._syncingSliders = false;
                this._briPctLbl.set_text(`${num}%`);
                return;
            }
        }
        runAsync([...POWER_DBUS_BASE, "org.cinnamon.SettingsDaemon.Power.Screen.GetPercentage"], (out) => {
            const match = out.match(/(\d+)/);
            if (!match) return;
            const num = Math.max(0, Math.min(100, parseInt(match[1], 10)));
            this._syncingSliders = true;
            this._briSlider.setValue(num / 100);
            this._syncingSliders = false;
            this._briPctLbl.set_text(`${num}%`);
        });
    }

    _refreshThemeAndSaver() {
        if (this._themeSettings) {
            const themeName = this._themeSettings.get_string("name");
            const isDark = themeName !== "FlowMint-Light";
            this._themeTile.titleLbl.set_text(isDark ? "Mode Gelap" : "Mode Terang");
            this._setPillActive(this._themeTile, isDark, isDark ? "ThinkFlow Dark" : "ThinkFlow Light");
            if (this._root) {
                if (isDark) this._root.remove_style_class_name("fm-light");
                else this._root.add_style_class_name("fm-light");
            }
        }
        if (this._cinnamonSettings) {
            const exts = this._cinnamonSettings.get_strv("enabled-extensions");
            const effects = this._cinnamonSettings.get_boolean("desktop-effects");
            const isSaver = (!exts.includes(BLUR_UUID)) && !effects;
            this._setPillActive(this._saverTile, isSaver, isSaver ? "Blur mati" : "Normal");
        }
    }

    _refreshNightAndDnd() {
        if (this._colorSettings) {
            const nl = this._colorSettings.get_boolean("night-light-enabled");
            this._setPillActive(this._nightTile, nl, nl ? "Aktif" : "Mati");
        }
        if (this._notifSettings) {
            const dnd = !this._notifSettings.get_boolean("display-notifications");
            this._setPillActive(this._dndTile, dnd, dnd ? "Aktif" : "Mati");
        }
    }

    _refreshWifi() {
        runAsync(["/usr/bin/nmcli", "radio", "wifi"], (out) => {
            this._wifiOn = out === "enabled";
            if (!this._wifiOn) {
                this._setPillActive(this._wifiTile, false, "Nonaktif");
                return;
            }
            runAsync(["/usr/bin/nmcli", "-t", "-f", "ACTIVE,SSID", "dev", "wifi"], (listOut) => {
                const line = listOut.split("\n").find((l) => l.startsWith("yes:") || l.startsWith("ya:"));
                const ssid = line ? line.slice(line.indexOf(":") + 1).trim() : "";
                this._setPillActive(this._wifiTile, true, ssid || "Aktif");
            });
        });
    }

    _refreshBluetooth() {
        runAsync(["/usr/sbin/rfkill", "list", "bluetooth"], (out) => {
            if (!out) {
                this._btOn = false;
                this._setPillActive(this._btTile, false, "Tidak ada");
            } else {
                this._btOn = !out.includes("Soft blocked: yes");
                this._setPillActive(this._btTile, this._btOn, this._btOn ? "Aktif" : "Nonaktif");
            }
        });
    }

    _refreshVolume() {
        runAsync(["/usr/bin/pactl", "get-sink-volume", "@DEFAULT_SINK@"], (volRaw) => {
            const match = volRaw.match(/(\d+)%/);
            const num = match ? Math.min(100, parseInt(match[1], 10)) : 0;
            runAsync(["/usr/bin/pactl", "get-sink-mute", "@DEFAULT_SINK@"], (muteRaw) => {
                const low = muteRaw.toLowerCase();
                this._muted = low.includes("yes") || low.includes("ya");
                this._syncingSliders = true;
                this._volSlider.setValue(num / 100);
                this._syncingSliders = false;
                this._volPctLbl.set_text(this._muted ? "Bisu" : `${num}%`);
                this._volIcon.set_icon_name(
                    this._muted || num === 0
                        ? "audio-volume-muted-symbolic"
                        : num < 40
                            ? "audio-volume-low-symbolic"
                            : num < 75
                                ? "audio-volume-medium-symbolic"
                                : "audio-volume-high-symbolic"
                );
            });
        });
    }

    _refreshWorkspaces() {
        const count = Math.max(1, global.screen.n_workspaces);
        const activeIdx = global.screen.get_active_workspace_index();
        if (this._wsButtons.length === count) {
            for (let i = 0; i < count; i++) {
                if (i === activeIdx) {
                    this._wsButtons[i].add_style_class_name("fm-cc-ws-active");
                } else {
                    this._wsButtons[i].remove_style_class_name("fm-cc-ws-active");
                }
            }
            return;
        }

        this._wsRow.destroy_all_children();
        this._wsButtons = [];
        const expoW = 54;
        const gap = 5;
        const rowW = 310;
        const btnW = Math.max(24, Math.floor((rowW - expoW - gap * count) / count));

        for (let i = 0; i < count; i++) {
            const wsBtn = new St.Button({
                style_class: i === activeIdx ? "fm-cc-ws-btn fm-cc-ws-active" : "fm-cc-ws-btn",
                reactive: true,
                can_focus: true,
                track_hover: true,
                label: `${i + 1}`,
            });
            wsBtn.set_width(btnW);
            const targetIdx = i;
            wsBtn.connect("clicked", () => {
                const ws = global.screen.get_workspace_by_index(targetIdx);
                if (ws) ws.activate(global.get_current_time());
                this._refreshWorkspaces();
            });
            this._wsButtons.push(wsBtn);
            this._wsRow.add(wsBtn);
        }

        const expoBtn = new St.Button({
            style_class: "fm-cc-ws-btn",
            reactive: true,
            can_focus: true,
            track_hover: true,
            label: "Expo",
        });
        expoBtn.set_width(expoW);
        expoBtn.connect("clicked", () => {
            this.menu.close();
            Main.expo.toggle();
        });
        this._wsRow.add(expoBtn);
    }

    _ensureAppletStylesheet() {
        try {
            if (!this.metadata || !this.metadata.path) return;
            const cssPath = `${this.metadata.path}/stylesheet.css`;
            if (!GLib.file_test(cssPath, GLib.FileTest.EXISTS)) return;
            const theme = St.ThemeContext.get_for_stage(global.stage).get_theme();
            if (theme && this._loadedTheme !== theme) {
                this._loadedTheme = theme;
                theme.load_stylesheet(cssPath);
            }
        } catch (_e) {}
    }

    on_applet_removed_from_panel() {
        if (this._themeCtxChangedId) {
            try { St.ThemeContext.get_for_stage(global.stage).disconnect(this._themeCtxChangedId); } catch (_e) {}
            this._themeCtxChangedId = 0;
        }
        if (this._themeSetId && Main.themeManager) {
            try { Main.themeManager.disconnect(this._themeSetId); } catch (_e) {}
            this._themeSetId = 0;
        }
        if (this.settings) {
            try { this.settings.finalize(); } catch (_e) {}
        }
    }
}

function main(metadata, orientation, panelHeight, instanceId) {
    return new FlowMintControlCenter(metadata, orientation, panelHeight, instanceId);
}

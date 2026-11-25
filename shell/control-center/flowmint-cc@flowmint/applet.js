/* SPDX-License-Identifier: GPL-3.0-or-later */
/* FlowMint F3 Control Center — Ubuntu Quick Settings layout with FlowMint red-glass style (100% async) */

const Applet = imports.ui.applet;
const Clutter = imports.gi.Clutter;
const Gio = imports.gi.Gio;
const GLib = imports.gi.GLib;
const Main = imports.ui.main;
const PopupMenu = imports.ui.popupMenu;
const Slider = imports.ui.slider;
const St = imports.gi.St;
const Util = imports.misc.util;

const BLUR_UUID = "BlurCinnamon@klangman";
const POWER_DBUS_BASE = [
    "/usr/bin/gdbus", "call", "--session",
    "--dest", "org.cinnamon.SettingsDaemon.Power",
    "--object-path", "/org/cinnamon/SettingsDaemon/Power",
    "--method",
];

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
        const customIcon = `${metadata.path}/icon.svg`;
        if (GLib.file_test(customIcon, GLib.FileTest.EXISTS)) {
            this.set_applet_icon_path(customIcon);
            this._applet_icon.set_style("icon-size: 16px;");
        } else {
            this.set_applet_icon_symbolic_name("preferences-system-symbolic");
            this._applet_icon.set_style("color: #f4f4f7; icon-size: 15px;");
        }
        this.set_applet_tooltip("FlowMint Control Center");

        this.menuManager = new PopupMenu.PopupMenuManager(this);
        this.menu = new Applet.AppletPopupMenu(this, orientation);
        this.menu.setCustomStyleClass("fm-cc-shell");
        this.menu.box.set_style_class_name("fm-cc-box");
        this.menuManager.addMenu(this.menu);

        const home = GLib.get_home_dir();
        this._modeBin = `${home}/.local/bin/flowmint-mode`;
        this._settingsBin = `${home}/.local/bin/flowmint-settings`;
        this._themeSettings = safeSettings("org.cinnamon.theme");
        this._cinnamonSettings = safeSettings("org.cinnamon");
        this._colorSettings = safeSettings("org.cinnamon.settings-daemon.plugins.color");
        this._notifSettings = safeSettings("org.cinnamon.desktop.notifications");

        this._wifiOn = false;
        this._btOn = false;
        this._muted = false;
        this._syncingSliders = false;
        this._volDebounce = 0;
        this._briDebounce = 0;

        this._buildUi();

        this.menu.connect("open-state-changed", (_m, isOpen) => {
            if (isOpen) this._refreshState();
        });
    }

    on_applet_clicked() {
        this.menu.toggle();
    }

    _buildUi() {
        const section = new PopupMenu.PopupMenuSection();
        this.menu.addMenuItem(section);

        const root = new St.BoxLayout({ style_class: "fm-cc-root", vertical: true });
        section.actor.add_actor(root);

        // 1. Ubuntu-style Top Utility Header: Battery pill (left) + circular actions (right)
        const topBar = new St.BoxLayout({ style_class: "fm-cc-topbar", vertical: false });

        this._batBtn = new St.Button({
            style_class: "fm-cc-bat-pill",
            reactive: true,
            can_focus: true,
            track_hover: true,
        });
        const batRow = new St.BoxLayout({ vertical: false, style: "spacing: 6px;" });
        this._batIcon = new St.Icon({ icon_name: "battery-good-symbolic", icon_size: 15 });
        this._batLbl = new St.Label({ text: "--%", style_class: "fm-cc-bat-label", y_align: Clutter.ActorAlign.CENTER });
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
        topBtns.add(this._makeCircleBtn("camera-photo-symbolic", "Tangkapan Layar", () => {
            this.menu.close();
            Util.spawn(["gnome-screenshot", "-i"]);
        }));
        topBtns.add(this._makeCircleBtn("emblem-system-symbolic", "FlowMint Settings", () => {
            this.menu.close();
            Util.spawn([this._settingsBin]);
        }));
        topBtns.add(this._makeCircleBtn("system-lock-screen-symbolic", "Kunci Layar", () => {
            this.menu.close();
            Util.spawnCommandLine("cinnamon-screensaver-command -l");
        }));
        topBtns.add(this._makeCircleBtn("system-shutdown-symbolic", "Daya", () => {
            this.menu.close();
            Util.spawnCommandLine("cinnamon-session-quit --power-off");
        }, "fm-cc-circle-power"));
        topBar.add(topBtns);
        root.add(topBar);

        // 2. Ubuntu-style Sliders: Volume + Brightness
        const slidersBox = new St.BoxLayout({ style_class: "fm-cc-sliders", vertical: true });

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
        this._volSlider.connect("value-changed", (_s, val) => this._onVolSliderChanged(val));
        this._volPctLbl = new St.Label({ text: "--%", style_class: "fm-cc-slider-pct", y_align: Clutter.ActorAlign.CENTER });
        volRow.add(volMuteBtn, { y_align: St.Align.MIDDLE });
        volRow.add(this._volSlider.actor, { expand: true, y_align: St.Align.MIDDLE });
        volRow.add(this._volPctLbl, { y_align: St.Align.MIDDLE });
        slidersBox.add(volRow);

        const briRow = new St.BoxLayout({ style_class: "fm-cc-slider-row", vertical: false });
        const briIconWrap = new St.Bin({
            style_class: "fm-cc-slider-icon-btn",
            child: new St.Icon({ icon_name: "display-brightness-symbolic", icon_size: 16 }),
        });
        this._briSlider = new Slider.Slider(0.5);
        this._briSlider.actor.add_style_class_name("fm-cc-slider");
        this._briSlider.connect("value-changed", (_s, val) => this._onBriSliderChanged(val));
        this._briPctLbl = new St.Label({ text: "--%", style_class: "fm-cc-slider-pct", y_align: Clutter.ActorAlign.CENTER });
        briRow.add(briIconWrap, { y_align: St.Align.MIDDLE });
        briRow.add(this._briSlider.actor, { expand: true, y_align: St.Align.MIDDLE });
        briRow.add(this._briPctLbl, { y_align: St.Align.MIDDLE });
        slidersBox.add(briRow);

        root.add(slidersBox);

        // 3. Ubuntu-style 2x3 Quick Toggle Pills
        const row1 = new St.BoxLayout({ style_class: "fm-cc-grid-row", vertical: false });
        this._wifiTile = this._makeSplitPill(
            "network-wireless-symbolic", "Wi-Fi", "...",
            () => {
                const target = this._wifiOn ? "off" : "on";
                this._wifiOn = !this._wifiOn;
                this._setPillActive(this._wifiTile, this._wifiOn, this._wifiOn ? "Menghubungkan..." : "Nonaktif");
                runAsync(["/usr/bin/nmcli", "radio", "wifi", target], () => this._refreshWifi());
            },
            () => {
                this.menu.close();
                Util.spawn([this._settingsBin, "network"]);
            }
        );
        this._btTile = this._makePill("bluetooth-active-symbolic", "Bluetooth", "...", () => {
            const action = this._btOn ? "block" : "unblock";
            this._btOn = !this._btOn;
            this._setPillActive(this._btTile, this._btOn, this._btOn ? "Aktif" : "Nonaktif");
            runAsync(["/usr/sbin/rfkill", action, "bluetooth"], () => this._refreshBluetooth());
        });
        row1.add(this._wifiTile.wrap, { expand: true });
        row1.add(this._btTile.wrap, { expand: true });
        root.add(row1);

        const row2 = new St.BoxLayout({ style_class: "fm-cc-grid-row", vertical: false });
        this._nightTile = this._makePill("weather-clear-night-symbolic", "Cahaya Malam", "Mati", () => {
            if (!this._colorSettings) return;
            const next = !this._colorSettings.get_boolean("night-light-enabled");
            this._colorSettings.set_boolean("night-light-enabled", next);
            this._refreshNightAndDnd();
        });
        this._themeTile = this._makePill("preferences-desktop-theme-symbolic", "Mode Gelap", "FlowMint Dark", () => {
            runAsync([this._modeBin, "toggle"], () => this._refreshThemeAndSaver());
        });
        row2.add(this._nightTile.wrap, { expand: true });
        row2.add(this._themeTile.wrap, { expand: true });
        root.add(row2);

        const row3 = new St.BoxLayout({ style_class: "fm-cc-grid-row", vertical: false });
        this._saverTile = this._makePill("battery-low-symbolic", "Mode Hemat", "Normal", () => {
            runAsync([this._modeBin, "saver-toggle"], () => this._refreshThemeAndSaver());
        });
        this._dndTile = this._makePill("notifications-disabled-symbolic", "Jangan Ganggu", "Mati", () => {
            if (!this._notifSettings) return;
            const curDisp = this._notifSettings.get_boolean("display-notifications");
            this._notifSettings.set_boolean("display-notifications", !curDisp);
            this._refreshNightAndDnd();
        });
        row3.add(this._saverTile.wrap, { expand: true });
        row3.add(this._dndTile.wrap, { expand: true });
        root.add(row3);

        // 4. Compact Virtual Desktop strip
        const wsBar = new St.BoxLayout({ style_class: "fm-cc-ws-bar", vertical: false });
        wsBar.add(new St.Label({ text: "Ruang Kerja", style_class: "fm-cc-ws-label", y_align: Clutter.ActorAlign.CENTER }));
        this._wsRow = new St.BoxLayout({ style_class: "fm-cc-ws-row", vertical: false });
        wsBar.add(this._wsRow, { expand: true });
        root.add(wsBar);
    }

    _makeCircleBtn(iconName, _tooltip, onClick, extraClass) {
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

    _makePill(iconName, title, sub, onClick) {
        const btn = new St.Button({
            style_class: "fm-cc-pill",
            x_align: St.Align.START,
            x_fill: true,
            reactive: true,
            can_focus: true,
            track_hover: true,
        });
        const row = new St.BoxLayout({ vertical: false, style: "spacing: 9px;" });
        const icon = new St.Icon({ icon_name: iconName, icon_size: 17 });
        const col = new St.BoxLayout({ vertical: true, y_align: Clutter.ActorAlign.CENTER });
        const titleLbl = new St.Label({ text: title, style_class: "fm-cc-pill-title" });
        const subLbl = new St.Label({ text: sub, style_class: "fm-cc-pill-sub" });
        col.add(titleLbl);
        col.add(subLbl);
        row.add(icon, { y_align: St.Align.MIDDLE });
        row.add(col, { expand: true });
        btn.set_child(row);
        btn.connect("clicked", onClick);
        return { wrap: btn, target: btn, titleLbl, subLbl };
    }

    _makeSplitPill(iconName, title, sub, onToggle, onOpenDetails) {
        const wrap = new St.BoxLayout({ style_class: "fm-cc-pill fm-cc-split-pill", vertical: false });
        const mainBtn = new St.Button({
            style_class: "fm-cc-split-main",
            x_align: St.Align.START,
            x_fill: true,
            reactive: true,
            can_focus: true,
            track_hover: true,
        });
        const row = new St.BoxLayout({ vertical: false, style: "spacing: 8px;" });
        const icon = new St.Icon({ icon_name: iconName, icon_size: 17 });
        const col = new St.BoxLayout({ vertical: true, y_align: Clutter.ActorAlign.CENTER });
        const titleLbl = new St.Label({ text: title, style_class: "fm-cc-pill-title" });
        const subLbl = new St.Label({ text: sub, style_class: "fm-cc-pill-sub" });
        col.add(titleLbl);
        col.add(subLbl);
        row.add(icon, { y_align: St.Align.MIDDLE });
        row.add(col, { expand: true });
        mainBtn.set_child(row);
        mainBtn.connect("clicked", onToggle);

        const arrowBtn = new St.Button({
            style_class: "fm-cc-split-arrow",
            reactive: true,
            can_focus: true,
            track_hover: true,
            child: new St.Icon({ icon_name: "go-next-symbolic", icon_size: 13 }),
        });
        arrowBtn.connect("clicked", onOpenDetails);

        wrap.add(mainBtn, { expand: true });
        wrap.add(arrowBtn);
        return { wrap, target: wrap, titleLbl, subLbl };
    }

    _setPillActive(pill, active, subText) {
        pill.subLbl.set_text(subText);
        if (active) {
            pill.target.add_style_class_name("fm-cc-pill-active");
        } else {
            pill.target.remove_style_class_name("fm-cc-pill-active");
        }
    }

    _onVolSliderChanged(val) {
        if (this._syncingSliders) return;
        const pct = Math.round(Math.max(0, Math.min(1, val)) * 100);
        this._volPctLbl.set_text(`${pct}%`);
        if (this._volDebounce) GLib.source_remove(this._volDebounce);
        this._volDebounce = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 55, () => {
            this._volDebounce = 0;
            runAsync(["/usr/bin/pactl", "set-sink-volume", "@DEFAULT_SINK@", `${pct}%`]);
            return false;
        });
    }

    _onBriSliderChanged(val) {
        if (this._syncingSliders) return;
        const pct = Math.max(5, Math.round(Math.max(0, Math.min(1, val)) * 100));
        this._briPctLbl.set_text(`${pct}%`);
        if (this._briDebounce) GLib.source_remove(this._briDebounce);
        this._briDebounce = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 65, () => {
            this._briDebounce = 0;
            runAsync([...POWER_DBUS_BASE, "org.cinnamon.SettingsDaemon.Power.Screen.SetPercentage", `${pct}`]);
            return false;
        });
    }

    _refreshState() {
        this._refreshBattery();
        this._refreshThemeAndSaver();
        this._refreshNightAndDnd();
        this._refreshWorkspaces();
        this._refreshWifi();
        this._refreshBluetooth();
        this._refreshVolume();
        this._refreshBrightness();
    }

    _refreshBattery() {
        runAsync(["/bin/bash", "-c", "for b in /sys/class/power_supply/BAT*; do [ -r \"$b/capacity\" ] && echo \"$(cat \"$b/capacity\")|$(cat \"$b/status\" 2>/dev/null)\" && break; done"], (out) => {
            if (!out || !out.includes("|")) {
                this._batLbl.set_text("AC");
                this._batIcon.set_icon_name("ac-adapter-symbolic");
                return;
            }
            const [capRaw, status] = out.split("|");
            const cap = parseInt(capRaw, 10) || 0;
            const charging = (status || "").toLowerCase().includes("charg");
            this._batLbl.set_text(`${cap}%`);
            let icon = "battery-full-symbolic";
            if (charging) icon = "battery-good-charging-symbolic";
            else if (cap <= 15) icon = "battery-caution-symbolic";
            else if (cap <= 35) icon = "battery-low-symbolic";
            else if (cap <= 75) icon = "battery-good-symbolic";
            this._batIcon.set_icon_name(icon);
        });
    }

    _refreshThemeAndSaver() {
        if (this._themeSettings) {
            const themeName = this._themeSettings.get_string("name");
            const isDark = themeName !== "FlowMint-Light";
            this._themeTile.titleLbl.set_text(isDark ? "Mode Gelap" : "Mode Terang");
            this._setPillActive(this._themeTile, isDark, isDark ? "FlowMint Dark" : "FlowMint Light");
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
                this._setPillActive(this._wifiTile, true, ssid ? ssid.slice(0, 14) : "Aktif");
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

    _refreshBrightness() {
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

    _refreshWorkspaces() {
        this._wsRow.destroy_all_children();
        const count = global.screen.n_workspaces;
        const activeIdx = global.screen.get_active_workspace_index();

        for (let i = 0; i < count; i++) {
            const wsBtn = new St.Button({
                style_class: i === activeIdx ? "fm-cc-ws-btn fm-cc-ws-active" : "fm-cc-ws-btn",
                reactive: true,
                can_focus: true,
                track_hover: true,
                label: `${i + 1}`,
            });
            const targetIdx = i;
            wsBtn.connect("clicked", () => {
                const ws = global.screen.get_workspace_by_index(targetIdx);
                if (ws) ws.activate(global.get_current_time());
                this._refreshWorkspaces();
            });
            this._wsRow.add(wsBtn, { expand: true });
        }

        const expoBtn = new St.Button({
            style_class: "fm-cc-ws-btn",
            reactive: true,
            can_focus: true,
            track_hover: true,
            label: "Expo",
        });
        expoBtn.connect("clicked", () => {
            this.menu.close();
            Main.expo.toggle();
        });
        this._wsRow.add(expoBtn);
    }
}

function main(metadata, orientation, panelHeight, instanceId) {
    return new FlowMintControlCenter(metadata, orientation, panelHeight, instanceId);
}

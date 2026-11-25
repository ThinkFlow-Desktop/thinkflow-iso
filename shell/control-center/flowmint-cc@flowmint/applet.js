/* SPDX-License-Identifier: GPL-3.0-or-later */
/* FlowMint F3 Control Center applet for Cinnamon 6.4 (100% async, non-blocking) */

const Applet = imports.ui.applet;
const Clutter = imports.gi.Clutter;
const Gio = imports.gi.Gio;
const GLib = imports.gi.GLib;
const Main = imports.ui.main;
const PopupMenu = imports.ui.popupMenu;
const St = imports.gi.St;
const Util = imports.misc.util;

const BLUR_UUID = "BlurCinnamon@klangman";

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

class FlowMintControlCenter extends Applet.IconApplet {
    constructor(metadata, orientation, panelHeight, instanceId) {
        super(orientation, panelHeight, instanceId);
        this.set_applet_icon_symbolic_name("preferences-system-symbolic");
        this._applet_icon.set_style("color: #f4f4f7; icon-size: 15px;");
        this.set_applet_tooltip("FlowMint Control Center");

        this.menuManager = new PopupMenu.PopupMenuManager(this);
        this.menu = new Applet.AppletPopupMenu(this, orientation);
        this.menu.setCustomStyleClass("fm-cc-shell");
        this.menu.box.set_style_class_name("fm-cc-box");
        this.menuManager.addMenu(this.menu);

        this._modeBin = `${GLib.get_home_dir()}/.local/bin/flowmint-mode`;
        this._themeSettings = new Gio.Settings({ schema_id: "org.cinnamon.theme" });
        this._cinnamonSettings = new Gio.Settings({ schema_id: "org.cinnamon" });
        this._wifiOn = false;
        this._btOn = false;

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

        root.add(new St.Label({ text: "Control Center", style_class: "fm-cc-header" }));

        // Row 1: Wi-Fi & Bluetooth
        const row1 = new St.BoxLayout({ style_class: "fm-cc-grid-row", vertical: false });
        this._wifiTile = this._makeTile("network-wireless-symbolic", "Wi-Fi", "...", () => {
            const target = this._wifiOn ? "off" : "on";
            this._wifiOn = !this._wifiOn;
            this._setTileActive(this._wifiTile, this._wifiOn, this._wifiOn ? "Aktif" : "Nonaktif");
            runAsync(["/usr/bin/nmcli", "radio", "wifi", target], () => this._refreshWifi());
        });
        this._btTile = this._makeTile("bluetooth-active-symbolic", "Bluetooth", "...", () => {
            const action = this._btOn ? "block" : "unblock";
            this._btOn = !this._btOn;
            this._setTileActive(this._btTile, this._btOn, this._btOn ? "Aktif" : "Nonaktif");
            runAsync(["/usr/sbin/rfkill", action, "bluetooth"], () => this._refreshBluetooth());
        });
        row1.add(this._wifiTile.btn, { expand: true });
        row1.add(this._btTile.btn, { expand: true });
        root.add(row1);

        // Row 2: Dark/Light & Mode Hemat
        const row2 = new St.BoxLayout({ style_class: "fm-cc-grid-row", vertical: false });
        this._themeTile = this._makeTile("weather-clear-night-symbolic", "Mode Gelap", "FlowMint Dark", () => {
            runAsync([this._modeBin, "toggle"], () => this._refreshThemeAndSaver());
        });
        this._saverTile = this._makeTile("battery-good-symbolic", "Mode Hemat", "Normal", () => {
            runAsync([this._modeBin, "saver-toggle"], () => this._refreshThemeAndSaver());
        });
        row2.add(this._themeTile.btn, { expand: true });
        row2.add(this._saverTile.btn, { expand: true });
        root.add(row2);

        // Volume card
        const volCard = new St.BoxLayout({ style_class: "fm-cc-card", vertical: true });
        const volHeader = new St.BoxLayout({ vertical: false });
        volHeader.add(new St.Label({ text: "Suara", style_class: "fm-cc-section-label" }), { expand: true });
        this._volValueLabel = new St.Label({ text: "--%", style_class: "fm-cc-section-label" });
        volHeader.add(this._volValueLabel);
        volCard.add(volHeader);

        const volRow = new St.BoxLayout({ style_class: "fm-cc-vol-row", vertical: false });
        volRow.add(this._makeSmallBtn("Bisu", () => {
            runAsync(["/usr/bin/pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"], () => this._refreshVolume());
        }), { expand: true });
        volRow.add(this._makeSmallBtn("− 10%", () => {
            runAsync(["/usr/bin/pactl", "set-sink-volume", "@DEFAULT_SINK@", "-10%"], () => this._refreshVolume());
        }), { expand: true });
        volRow.add(this._makeSmallBtn("+ 10%", () => {
            runAsync(["/usr/bin/pactl", "set-sink-volume", "@DEFAULT_SINK@", "+10%"], () => this._refreshVolume());
        }), { expand: true });
        volCard.add(volRow);
        root.add(volCard);

        // Virtual Desktops (Workspaces) card
        const wsCard = new St.BoxLayout({ style_class: "fm-cc-card", vertical: true });
        wsCard.add(new St.Label({ text: "Desktop Virtual", style_class: "fm-cc-section-label" }));
        this._wsRow = new St.BoxLayout({ style_class: "fm-cc-ws-row", vertical: false });
        wsCard.add(this._wsRow);
        root.add(wsCard);

        // Footer shortcuts
        const settingsBin = GLib.get_home_dir() + "/.local/bin/flowmint-settings";
        const footerRow = new St.BoxLayout({ style_class: "fm-cc-grid-row", vertical: false });
        const netBtn = new St.Button({ style_class: "fm-cc-footer-btn", reactive: true, can_focus: true, track_hover: true, label: "Jaringan" });
        netBtn.connect("clicked", () => { this.menu.close(); Util.spawn([settingsBin, "network"]); });
        const setBtn = new St.Button({ style_class: "fm-cc-footer-btn", reactive: true, can_focus: true, track_hover: true, label: "Pengaturan" });
        setBtn.connect("clicked", () => { this.menu.close(); Util.spawn([settingsBin]); });
        footerRow.add(netBtn, { expand: true });
        footerRow.add(setBtn, { expand: true });
        root.add(footerRow);
    }

    _makeTile(iconName, title, sub, onClick) {
        const btn = new St.Button({
            style_class: "fm-cc-tile",
            x_align: St.Align.START,
            x_fill: true,
            reactive: true,
            can_focus: true,
            track_hover: true,
        });
        const row = new St.BoxLayout({ vertical: false, style: "spacing: 8px;" });
        const icon = new St.Icon({ icon_name: iconName, icon_size: 18 });
        const col = new St.BoxLayout({ vertical: true, y_align: Clutter.ActorAlign.CENTER });
        const titleLbl = new St.Label({ text: title, style_class: "fm-cc-tile-title" });
        const subLbl = new St.Label({ text: sub, style_class: "fm-cc-tile-sub" });
        col.add(titleLbl);
        col.add(subLbl);
        row.add(icon, { y_align: St.Align.MIDDLE });
        row.add(col, { expand: true });
        btn.set_child(row);
        btn.connect("clicked", onClick);
        return { btn, titleLbl, subLbl };
    }

    _makeSmallBtn(label, onClick) {
        const btn = new St.Button({
            style_class: "fm-cc-small-btn",
            reactive: true,
            can_focus: true,
            track_hover: true,
            label,
        });
        btn.connect("clicked", onClick);
        return btn;
    }

    _setTileActive(tile, active, subText) {
        tile.subLbl.set_text(subText);
        if (active) {
            tile.btn.add_style_class_name("fm-cc-tile-active");
        } else {
            tile.btn.remove_style_class_name("fm-cc-tile-active");
        }
    }

    _refreshState() {
        this._refreshThemeAndSaver();
        this._refreshWorkspaces();
        this._refreshWifi();
        this._refreshBluetooth();
        this._refreshVolume();
    }

    _refreshThemeAndSaver() {
        const themeName = this._themeSettings.get_string("name");
        const isDark = themeName !== "FlowMint-Light";
        this._themeTile.titleLbl.set_text(isDark ? "Mode Gelap" : "Mode Terang");
        this._setTileActive(this._themeTile, isDark, isDark ? "FlowMint Dark" : "FlowMint Light");

        const exts = this._cinnamonSettings.get_strv("enabled-extensions");
        const effects = this._cinnamonSettings.get_boolean("desktop-effects");
        const isSaver = (!exts.includes(BLUR_UUID)) && !effects;
        this._setTileActive(this._saverTile, isSaver, isSaver ? "Blur mati" : "Normal");
    }

    _refreshWifi() {
        runAsync(["/usr/bin/nmcli", "radio", "wifi"], (out) => {
            this._wifiOn = out === "enabled";
            this._setTileActive(this._wifiTile, this._wifiOn, this._wifiOn ? "Aktif" : "Nonaktif");
        });
    }

    _refreshBluetooth() {
        runAsync(["/usr/sbin/rfkill", "list", "bluetooth"], (out) => {
            if (!out) {
                this._btOn = false;
                this._setTileActive(this._btTile, false, "Tidak ada");
            } else {
                this._btOn = !out.includes("Soft blocked: yes");
                this._setTileActive(this._btTile, this._btOn, this._btOn ? "Aktif" : "Nonaktif");
            }
        });
    }

    _refreshVolume() {
        runAsync(["/usr/bin/pactl", "get-sink-volume", "@DEFAULT_SINK@"], (volRaw) => {
            const match = volRaw.match(/(\d+)%/);
            const pct = match ? `${match[1]}%` : "--%";
            runAsync(["/usr/bin/pactl", "get-sink-mute", "@DEFAULT_SINK@"], (muteRaw) => {
                this._volValueLabel.set_text(muteRaw.includes("yes") ? `${pct} (Bisu)` : pct);
            });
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

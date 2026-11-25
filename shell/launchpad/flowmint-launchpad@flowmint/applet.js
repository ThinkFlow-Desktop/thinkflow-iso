/* SPDX-License-Identifier: GPL-3.0-or-later */
/* FlowMint F4 Launchpad applet for Cinnamon 6.4 */

const Applet = imports.ui.applet;
const Cinnamon = imports.gi.Cinnamon;
const CMenu = imports.gi.CMenu;
const Clutter = imports.gi.Clutter;
const Gtk = imports.gi.Gtk;
const Main = imports.ui.main;
const Pango = imports.gi.Pango;
const Settings = imports.ui.settings;
const St = imports.gi.St;

const appsys = Cinnamon.AppSystem.get_default();
const COLUMNS = 6;

class FlowMintLaunchpad extends Applet.IconApplet {
    constructor(metadata, orientation, panelHeight, instanceId) {
        super(orientation, panelHeight, instanceId);
        this.set_applet_icon_symbolic_name("view-app-grid-symbolic");
        this._applet_icon.set_style("color: #f4f4f7; icon-size: 15px;");
        this.set_applet_tooltip("FlowMint Launchpad (Super+A)");

        this.settings = new Settings.AppletSettings(this, metadata.uuid, instanceId);
        this.settings.bind("launch-key", "launchKey", this._bindKey.bind(this));

        this._isOpen = false;
        this._allApps = [];
        this._visibleApps = [];
        this._overlay = null;

        this._loadApps();
        this._bindKey();
        this._installedId = appsys.connect("installed-changed", () => this._loadApps());
    }

    _bindKey() {
        Main.keybindingManager.removeHotKey("flowmint-launchpad-toggle");
        if (this.launchKey) {
            Main.keybindingManager.addHotKey("flowmint-launchpad-toggle", this.launchKey, () => {
                this._toggle();
            });
        }
    }

    on_applet_clicked() {
        this._toggle();
    }

    on_applet_removed_from_panel() {
        this._close();
        Main.keybindingManager.removeHotKey("flowmint-launchpad-toggle");
        if (this._installedId) appsys.disconnect(this._installedId);
        this.settings.finalize();
    }

    _loadApps() {
        const seen = new Set();
        const apps = [];
        const tree = appsys.get_tree();
        const root = tree.get_root_directory();
        if (root) this._collectDir(root, seen, apps);
        apps.sort((a, b) => a.get_name().localeCompare(b.get_name()));
        this._allApps = apps;
        if (this._isOpen) this._renderGrid(this._allApps);
    }

    _collectDir(dir, seen, out) {
        const iter = dir.iter();
        let nextType;
        while ((nextType = iter.next()) !== CMenu.TreeItemType.INVALID) {
            if (nextType === CMenu.TreeItemType.ENTRY) {
                const entry = iter.get_entry();
                if (!entry.get_app_info().get_nodisplay()) {
                    const app = appsys.lookup_app(entry.get_desktop_file_id());
                    if (app && !seen.has(app.get_id())) {
                        seen.add(app.get_id());
                        out.push(app);
                    }
                }
            } else if (nextType === CMenu.TreeItemType.DIRECTORY) {
                this._collectDir(iter.get_directory(), seen, out);
            }
        }
    }

    _toggle() {
        if (this._isOpen) {
            this._close();
        } else {
            this._open();
        }
    }

    _open() {
        if (this._isOpen) return;
        const mon = Main.layoutManager.primaryMonitor;

        this._overlay = new St.Bin({
            style_class: "fm-lp-backdrop",
            reactive: true,
            x: mon.x,
            y: mon.y,
            width: mon.width,
            height: mon.height,
            x_align: St.Align.MIDDLE,
            y_align: St.Align.MIDDLE,
        });

        const panel = new St.BoxLayout({ style_class: "fm-lp-panel", vertical: true, reactive: true });
        this._overlay.set_child(panel);

        // Close when clicking dim backdrop outside panel
        this._overlay.connect("button-release-event", (_actor, event) => {
            const [ex, ey] = event.get_coords();
            const [px, py] = panel.get_transformed_position();
            const [pw, ph] = panel.get_transformed_size();
            if (ex < px || ex > px + pw || ey < py || ey > py + ph) {
                this._close();
            }
            return Clutter.EVENT_STOP;
        });

        // Escape key closes Launchpad
        this._overlay.connect("key-press-event", (_actor, event) => {
            if (event.get_key_symbol() === Clutter.KEY_Escape) {
                this._close();
                return Clutter.EVENT_STOP;
            }
            return Clutter.EVENT_PROPAGATE;
        });

        // Top centered search pill
        this._searchEntry = new St.Entry({
            style_class: "fm-lp-search",
            hint_text: "Cari semua aplikasi...",
            can_focus: true,
            track_hover: true,
        });
        this._searchEntry.set_secondary_icon(new St.Icon({ icon_name: "edit-find-symbolic", icon_size: 16 }));
        this._searchEntry.clutter_text.connect("text-changed", () => this._onSearch());
        this._searchEntry.clutter_text.connect("activate", () => {
            if (this._visibleApps.length > 0) {
                const top = this._visibleApps[0];
                this._close();
                top.open_new_window(-1);
            }
        });
        panel.add(this._searchEntry, { x_align: St.Align.MIDDLE });

        // Scrollable 6-column app grid
        const scroll = new St.ScrollView({
            style_class: "fm-lp-scroll",
            hscrollbar_policy: Gtk.PolicyType.NEVER,
            vscrollbar_policy: Gtk.PolicyType.AUTOMATIC,
        });
        this._gridBox = new St.BoxLayout({ style_class: "fm-lp-grid-rows", vertical: true });
        scroll.add_actor(this._gridBox);
        panel.add(scroll, { expand: true, y_fill: true });

        Main.uiGroup.add_actor(this._overlay);
        if (!Main.pushModal(this._overlay)) {
            Main.uiGroup.remove_actor(this._overlay);
            this._overlay.destroy();
            this._overlay = null;
            return;
        }

        this._isOpen = true;
        this._renderGrid(this._allApps);
        global.stage.set_key_focus(this._searchEntry);
    }

    _close() {
        if (!this._isOpen) return;
        this._isOpen = false;
        if (this._overlay) {
            Main.popModal(this._overlay);
            Main.uiGroup.remove_actor(this._overlay);
            this._overlay.destroy();
            this._overlay = null;
        }
    }

    _onSearch() {
        const q = this._searchEntry.get_text().trim().toLowerCase();
        if (!q) {
            this._renderGrid(this._allApps);
            return;
        }
        const filtered = this._allApps.filter((app) => {
            const name = (app.get_name() || "").toLowerCase();
            const desc = (app.get_description() || "").toLowerCase();
            return name.includes(q) || desc.includes(q);
        });
        this._renderGrid(filtered);
    }

    _renderGrid(apps) {
        this._gridBox.destroy_all_children();
        this._visibleApps = apps;

        if (apps.length === 0) {
            this._gridBox.add(new St.Label({ text: "Aplikasi tidak ditemukan.", style_class: "fm-lp-empty" }), { x_align: St.Align.MIDDLE });
            return;
        }

        for (let i = 0; i < apps.length; i += COLUMNS) {
            const row = new St.BoxLayout({ style_class: "fm-lp-row", vertical: false });
            const slice = apps.slice(i, i + COLUMNS);
            for (const app of slice) {
                const tile = new St.Button({ style_class: "fm-lp-tile", reactive: true, can_focus: true });
                const col = new St.BoxLayout({ vertical: true, x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER });
                col.add(app.create_icon_texture(46), { x_align: St.Align.MIDDLE });

                const lbl = new St.Label({ text: app.get_name(), style_class: "fm-lp-tile-label" });
                lbl.clutter_text.ellipsize = Pango.EllipsizeMode.END;
                col.add(lbl, { x_align: St.Align.MIDDLE });

                tile.set_child(col);
                tile.connect("clicked", () => {
                    this._close();
                    app.open_new_window(-1);
                });
                row.add(tile);
            }
            this._gridBox.add(row);
        }
    }
}

function main(metadata, orientation, panelHeight, instanceId) {
    return new FlowMintLaunchpad(metadata, orientation, panelHeight, instanceId);
}

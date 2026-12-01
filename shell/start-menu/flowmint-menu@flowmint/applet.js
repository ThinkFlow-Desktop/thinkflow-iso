/* SPDX-License-Identifier: GPL-3.0-or-later */
/* FlowMint 3-column Start Menu applet for Cinnamon 6.4 */

const Applet = imports.ui.applet;
const AppFavorites = imports.ui.appFavorites;
const Cinnamon = imports.gi.Cinnamon;
const CMenu = imports.gi.CMenu;
const Clutter = imports.gi.Clutter;
const Gio = imports.gi.Gio;
const GLib = imports.gi.GLib;
const Gtk = imports.gi.Gtk;
const Main = imports.ui.main;
const Pango = imports.gi.Pango;
const PopupMenu = imports.ui.popupMenu;
const Settings = imports.ui.settings;
const St = imports.gi.St;
const Tweener = imports.ui.tweener;
const Util = imports.misc.util;

const appsys = Cinnamon.AppSystem.get_default();
const VIEWPORT_BATCH = 10;

function stabilizePopupMenu(menu, shouldAnimate) {
    if (!menu || menu._fmStabilized) return;
    menu._fmStabilized = true;
    const MenuTransition = imports.menuTransition;
    MenuTransition.attachPopupTransition(menu, {
        openMs: 120,
        closeMs: 90,
        offsetY: 8,
        shouldAnimate: shouldAnimate || (() => true),
    });
}

class FlowMintMenuApplet extends Applet.TextIconApplet {
    constructor(metadata, orientation, panelHeight, instanceId) {
        super(orientation, panelHeight, instanceId);
        this.metadata = metadata;
        this.setAllowedLayout(Applet.AllowedLayout.BOTH);
        this._loadedTheme = null;
        this._ensureAppletStylesheet();
        const themeCtx = St.ThemeContext.get_for_stage(global.stage);
        this._themeCtxChangedId = themeCtx ? themeCtx.connect("changed", () => this._ensureAppletStylesheet()) : 0;
        this._themeSetId = Main.themeManager ? Main.themeManager.connect("theme-set", () => this._ensureAppletStylesheet()) : 0;

        this.settings = new Settings.AppletSettings(this, metadata.uuid, instanceId);
        this.settings.bind("menu-icon", "menuIcon", this._updateIcon.bind(this));
        this.settings.bind("menu-label", "menuLabel", this._updateIcon.bind(this));
        this.settings.bind("overlay-key", "overlayKey", this._bindKey.bind(this));

        this._updateIcon();
        this.set_applet_tooltip("ThinkFlow Start Menu");
        this._applet_icon.set_style("icon-size: 18px;");

        if (metadata && metadata.path && imports.searchPath.indexOf(metadata.path) === -1) {
            imports.searchPath.unshift(metadata.path);
        }
        this._cinnamonSettings = new Gio.Settings({ schema_id: "org.cinnamon" });
        this._ifaceSettings = new Gio.Settings({ schema_id: "org.cinnamon.desktop.interface" });
        const ecoStatePath = `${GLib.get_user_config_dir()}/flowmint/eco-state.json`;
        const shouldAnimate = () =>
            this._cinnamonSettings.get_boolean("desktop-effects") &&
            this._ifaceSettings.get_boolean("enable-animations") &&
            !GLib.file_test(ecoStatePath, GLib.FileTest.EXISTS);

        this.menuManager = new PopupMenu.PopupMenuManager(this);
        this.menu = new Applet.AppletPopupMenu(this, orientation);
        stabilizePopupMenu(this.menu, shouldAnimate);
        this.menu.setCustomStyleClass("fm-popup-shell");
        this.menu.box.set_style_class_name("fm-popup-box");
        this.menuManager.addMenu(this.menu);

        this._allApps = [];
        this._appRecords = [];
        this._appRecordById = new Map();
        this._currentTargetRecords = [];
        this._orderDirty = false;
        this._batchIdleId = 0;
        this._searchTimeoutId = 0;
        this._categories = [];
        this._activeCategory = "__all__";
        this._catButtons = {};
        this._visibleApps = [];

        this._buildUi();
        this._loadData();
        this._bindKey();

        this._installedId = appsys.connect("installed-changed", () => this._loadData());
        this._favId = AppFavorites.getAppFavorites().connect("changed", () => {
            this._populateSidebarFavorites();
            if (this._activeCategory === "__favorites__") {
                this._renderCategory("__favorites__");
            }
        });

        this.menu.connect("open-state-changed", (_menu, isOpen) => {
            if (isOpen) {
                const hadQuery = (this._searchEntry.get_text() || "").length > 0;
                if (hadQuery) {
                    this._searchEntry.set_text("");
                    this._renderCategory(this._activeCategory);
                } else {
                    this._scheduleRemainingApps();
                }
                global.stage.set_key_focus(this._searchEntry);
            } else {
                if (this._batchIdleId) {
                    GLib.source_remove(this._batchIdleId);
                    this._batchIdleId = 0;
                }
                if (this._searchTimeoutId) {
                    GLib.source_remove(this._searchTimeoutId);
                    this._searchTimeoutId = 0;
                }
                this._collapseToViewportBatch();
                const adj = this._appScroll ? this._appScroll.get_vscroll_bar().get_adjustment() : null;
                if (adj) adj.set_value(0);
            }
        });
    }

    _updateIcon() {
        const isLight = this._themeSettings && this._themeSettings.get_string("name") === "FlowMint-Light";
        const home = GLib.get_home_dir();
        const lightLogo = `${home}/.local/share/icons/FlowMint-Light/scalable/apps/distributor-logo.svg`;
        const darkLogo = `${home}/.local/share/icons/FlowMint/scalable/apps/distributor-logo.svg`;
        const defaultLogo = (isLight && GLib.file_test(lightLogo, GLib.FileTest.EXISTS)) ? lightLogo : darkLogo;
        const iconName = this.menuIcon || (GLib.file_test(defaultLogo, GLib.FileTest.EXISTS) ? defaultLogo : "start-here");
        if (GLib.file_test(iconName, GLib.FileTest.EXISTS)) {
            this.set_applet_icon_path(iconName);
        } else if (iconName.endsWith("-symbolic")) {
            this.set_applet_icon_symbolic_name(iconName);
        } else {
            this.set_applet_icon_name(iconName);
        }
        this.set_applet_label(this.menuLabel || "");
    }

    _toggleMenuInstant() {
        this.menu.toggle();
    }

    _bindKey() {
        Main.keybindingManager.removeHotKey("flowmint-menu-toggle");
        if (this.overlayKey) {
            Main.keybindingManager.addHotKey("flowmint-menu-toggle", this.overlayKey, () => {
                if (!Main.overview.visible && !Main.expo.visible) {
                    this._toggleMenuInstant();
                }
            });
        }
    }

    on_applet_clicked() {
        this._toggleMenuInstant();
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
        if (this._batchIdleId) {
            GLib.source_remove(this._batchIdleId);
            this._batchIdleId = 0;
        }
        if (this._searchTimeoutId) {
            GLib.source_remove(this._searchTimeoutId);
            this._searchTimeoutId = 0;
        }
        if (this._themeCtxChangedId) {
            try { St.ThemeContext.get_for_stage(global.stage).disconnect(this._themeCtxChangedId); } catch (_e) {}
            this._themeCtxChangedId = 0;
        }
        if (this._themeSetId && Main.themeManager) {
            try { Main.themeManager.disconnect(this._themeSetId); } catch (_e) {}
            this._themeSetId = 0;
        }
        Main.keybindingManager.removeHotKey("flowmint-menu-toggle");
        if (this._installedId) appsys.disconnect(this._installedId);
        if (this._favId) AppFavorites.getAppFavorites().disconnect(this._favId);
        this.settings.finalize();
    }

    _buildUi() {
        const section = new PopupMenu.PopupMenuSection();
        this.menu.addMenuItem(section);

        const root = new St.BoxLayout({ style_class: "fm-menu-root", vertical: false });
        this._root = root;
        this._themeSettings = new Gio.Settings({ schema_id: "org.cinnamon.theme" });
        const syncTheme = () => {
            if (this._themeSettings.get_string("name") === "FlowMint-Light") {
                this._root.add_style_class_name("fm-light");
            } else {
                this._root.remove_style_class_name("fm-light");
            }
            this._updateIcon();
        };
        syncTheme();
        this._themeSettings.connect("changed::name", syncTheme);
        section.actor.add_actor(root);

        // 1. Left Sidebar
        const sidebar = new St.BoxLayout({ style_class: "fm-sidebar", vertical: true });
        root.add(sidebar, { y_fill: true });

        // User avatar + name
        const avatarBox = new St.BoxLayout({ style_class: "fm-avatar-box", vertical: true, x_align: Clutter.ActorAlign.CENTER });
        const avatar = new St.Bin({ style_class: "fm-avatar", x_align: St.Align.MIDDLE, y_align: St.Align.MIDDLE });
        const facePath = GLib.build_filenamev([GLib.get_home_dir(), ".face"]);
        const acctPath = `/var/lib/AccountsService/icons/${GLib.get_user_name()}`;
        const avatarPath = GLib.file_test(facePath, GLib.FileTest.EXISTS)
            ? facePath
            : (GLib.file_test(acctPath, GLib.FileTest.EXISTS) ? acctPath : null);
        if (avatarPath) {
            avatar.set_style(`background-image: url("file://${avatarPath}");`);
        } else {
            avatar.set_child(new St.Icon({ icon_name: "avatar-default-symbolic", icon_size: 34 }));
        }
        const rawName = GLib.get_real_name();
        const displayName = (rawName && rawName !== "Unknown") ? rawName : GLib.get_user_name();
        const nameLabel = new St.Label({ text: displayName, style_class: "fm-username" });
        avatarBox.add(avatar, { x_align: St.Align.MIDDLE });
        avatarBox.add(nameLabel, { x_align: St.Align.MIDDLE });
        sidebar.add(avatarBox);

        sidebar.add(new St.Widget({ style_class: "fm-divider" }));

        // Places
        const home = GLib.get_home_dir();
        const places = [
            { label: "Desktop", icon: "user-desktop", path: GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP) || `${home}/Desktop` },
            { label: "Downloads", icon: "folder-download", path: GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) || `${home}/Downloads` },
        ];
        for (const place of places) {
            sidebar.add(this._makeSideButton(place.label, place.icon, () => {
                this.menu.close();
                Util.spawnCommandLine(`xdg-open "${place.path}"`);
            }));
        }

        sidebar.add(new St.Widget({ style_class: "fm-divider" }));

        // Pinned / Favorite apps with text labels
        this._sidebarFavBox = new St.BoxLayout({ vertical: true, style: "spacing: 2px;" });
        sidebar.add(this._sidebarFavBox);

        // Spacer + 3 circular power buttons
        sidebar.add(new St.Bin({ x_expand: true, y_expand: true }), { expand: true });
        const powerRow = new St.BoxLayout({ style_class: "fm-power-row", x_align: Clutter.ActorAlign.CENTER });
        powerRow.add(this._makePowerButton("system-lock-screen-symbolic", "Kunci layar", "fm-power-btn", () => {
            this.menu.close();
            Util.spawnCommandLine("cinnamon-screensaver-command -l");
        }));
        powerRow.add(this._makePowerButton("system-log-out-symbolic", "Keluar sesi", "fm-power-btn", () => {
            this.menu.close();
            Util.spawnCommandLine("cinnamon-session-quit --logout");
        }));
        powerRow.add(this._makePowerButton("system-shutdown-symbolic", "Matikan perangkat", "fm-power-btn fm-power-shutdown", () => {
            this.menu.close();
            Util.spawnCommandLine("cinnamon-session-quit --power-off");
        }));
        sidebar.add(powerRow, { x_align: St.Align.MIDDLE });

        // 2. Right Main Area (Categories + Apps + Bottom Search)
        const mainArea = new St.BoxLayout({ style_class: "fm-main-area", vertical: true });
        root.add(mainArea, { expand: true, y_fill: true });

        const columns = new St.BoxLayout({ style_class: "fm-columns", vertical: false });
        mainArea.add(columns, { expand: true, y_fill: true });

        // Middle column: Categories
        const catScroll = new St.ScrollView({ style_class: "fm-categories-scroll", hscrollbar_policy: Gtk.PolicyType.NEVER, vscrollbar_policy: Gtk.PolicyType.AUTOMATIC });
        this._catBox = new St.BoxLayout({ style_class: "fm-categories-box", vertical: true });
        catScroll.add_actor(this._catBox);
        columns.add(catScroll, { y_fill: true });

        // Right column: Applications & Recent Files (separate containers so _appBox actors stay cached)
        this._appScroll = new St.ScrollView({ style_class: "fm-apps-scroll", hscrollbar_policy: Gtk.PolicyType.NEVER, vscrollbar_policy: Gtk.PolicyType.AUTOMATIC });
        const appScrollContent = new St.BoxLayout({ vertical: true });
        this._appBox = new St.BoxLayout({ style_class: "fm-apps-box", vertical: true });
        this._recentBox = new St.BoxLayout({ style_class: "fm-apps-box", vertical: true, visible: false });
        appScrollContent.add(this._appBox);
        appScrollContent.add(this._recentBox);
        this._appScroll.add_actor(appScrollContent);
        columns.add(this._appScroll, { expand: true, y_fill: true });

        // Bottom full-width search bar
        this._searchEntry = new St.Entry({
            style_class: "fm-search-entry",
            hint_text: "Cari aplikasi...",
            can_focus: true,
            track_hover: true,
        });
        this._searchEntry.set_secondary_icon(new St.Icon({ icon_name: "edit-find-symbolic", icon_size: 16 }));
        this._searchEntry.clutter_text.connect("text-changed", () => this._onSearchChanged());
        this._searchEntry.clutter_text.connect("key-press-event", (_actor, event) => {
            if (event.get_key_symbol() === Clutter.KEY_Escape) {
                this.menu.close();
                return Clutter.EVENT_STOP;
            }
            return Clutter.EVENT_PROPAGATE;
        });
        this._searchEntry.clutter_text.connect("activate", () => {
            if (this._visibleApps.length > 0) {
                this.menu.close();
                this._visibleApps[0].open_new_window(-1);
            }
        });
        mainArea.add(this._searchEntry, { x_fill: true });
    }

    _makeSideButton(label, iconNameOrApp, onClick) {
        const btn = new St.Button({ style_class: "fm-side-btn", x_align: St.Align.START, x_fill: true, reactive: true });
        const box = new St.BoxLayout({ vertical: false, style: "spacing: 10px;" });
        const icon = (typeof iconNameOrApp === "string")
            ? new St.Icon({ icon_name: iconNameOrApp, icon_type: St.IconType.FULLCOLOR, icon_size: 20 })
            : iconNameOrApp.create_icon_texture(20);
        const text = new St.Label({ text: label, y_align: Clutter.ActorAlign.CENTER });
        text.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        box.add(icon);
        box.add(text);
        btn.set_child(box);
        btn.connect("clicked", onClick);
        return btn;
    }

    _makePowerButton(iconName, tooltip, styleClass, onClick) {
        const btn = new St.Button({ style_class: styleClass, reactive: true });
        btn.set_child(new St.Icon({ icon_name: iconName, icon_size: 16 }));
        btn.connect("clicked", onClick);
        return btn;
    }

    _createAppButton(app) {
        const btn = new St.Button({ style_class: "fm-app-btn", x_align: St.Align.START, x_fill: true, reactive: true });
        const row = new St.BoxLayout({ vertical: false, style: "spacing: 10px;" });
        row.add(app.create_icon_texture(28), { y_align: St.Align.MIDDLE });

        const textCol = new St.BoxLayout({ vertical: true, y_align: Clutter.ActorAlign.CENTER });
        const title = new St.Label({ text: app.get_name(), style_class: "fm-app-title" });
        title.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        textCol.add(title);

        const descText = app.get_description();
        if (descText) {
            const desc = new St.Label({ text: descText, style_class: "fm-app-desc" });
            desc.clutter_text.ellipsize = Pango.EllipsizeMode.END;
            textCol.add(desc);
        }

        row.add(textCol, { expand: true });
        btn.set_child(row);
        btn.connect("clicked", () => {
            this.menu.close(false);
            app.open_new_window(-1);
        });
        return btn;
    }

    _buildAppRecord(app) {
        const name = app.get_name() || "";
        const desc = app.get_description() || "";
        const id = app.get_id() || "";
        const info = app.get_app_info ? app.get_app_info() : null;
        const generic = info && info.get_generic_name ? (info.get_generic_name() || "") : "";
        const cats = info && info.get_categories ? (info.get_categories() || "") : "";
        let keywords = "";
        if (info && info.get_keywords) {
            try {
                keywords = (info.get_keywords() || []).join(" ");
            } catch (_e) {}
        }
        const actor = this._createAppButton(app);
        actor.visible = false;
        return {
            app,
            id,
            actor,
            nameLow: name.toLowerCase(),
            descLow: desc.toLowerCase(),
            idLow: id.toLowerCase(),
            genericLow: generic.toLowerCase(),
            catsLow: cats.toLowerCase(),
            keywordsLow: keywords.toLowerCase(),
        };
    }

    _loadData() {
        if (this._batchIdleId) {
            GLib.source_remove(this._batchIdleId);
            this._batchIdleId = 0;
        }
        this._allApps = [];
        this._appRecords = [];
        this._appRecordById = new Map();
        this._orderDirty = false;
        this._categories = [];
        const seenIds = new Set();

        const tree = appsys.get_tree();
        const root = tree.get_root_directory();
        if (root) {
            const iter = root.iter();
            let nextType;
            while ((nextType = iter.next()) !== CMenu.TreeItemType.INVALID) {
                if (nextType === CMenu.TreeItemType.DIRECTORY) {
                    const dir = iter.get_directory();
                    if (dir.get_is_nodisplay()) continue;
                    const catApps = [];
                    this._collectDirApps(dir, catApps);
                    if (catApps.length > 0) {
                        catApps.sort((a, b) => a.get_name().localeCompare(b.get_name()));
                        this._categories.push({
                            id: dir.get_menu_id(),
                            name: dir.get_name(),
                            icon: dir.get_icon(),
                            apps: catApps,
                        });
                        for (const app of catApps) {
                            if (!seenIds.has(app.get_id())) {
                                seenIds.add(app.get_id());
                                this._allApps.push(app);
                            }
                        }
                    }
                }
            }
        }

        // FlowSuite: dedicated folder for all core FlowMint suite applications
        const suiteDesktopIds = [
            "flowmint-settings.desktop",
            "flowmint-store.desktop",
            "flowmint-update.desktop",
            "flowmint-drivers.desktop",
            "flowmint-taskmanager.desktop",
            "flowmint-files.desktop",
            "flowmint-android-window.desktop",
            "flowmint-power.desktop",
            "nectarlink.desktop",
        ];
        this._flowSuiteApps = [];
        for (const id of suiteDesktopIds) {
            const app = appsys.lookup_app(id) || this._allApps.find((a) => a.get_id() === id);
            if (app) {
                this._flowSuiteApps.push(app);
                if (!seenIds.has(app.get_id())) {
                    seenIds.add(app.get_id());
                    this._allApps.push(app);
                }
            }
        }
        this._allApps.sort((a, b) => a.get_name().localeCompare(b.get_name()));
        this._categories = this._categories.filter((c) => c.id !== "FlowSuite" && c.name !== "FlowSuite");

        this._appBox.destroy_all_children();
        for (const app of this._allApps) {
            const rec = this._buildAppRecord(app);
            this._appRecords.push(rec);
            this._appRecordById.set(rec.id, rec);
            this._appBox.add(rec.actor);
        }

        this._populateSidebarFavorites();
        this._populateCategories();
        this._renderCategory("__all__");
    }

    _collectDirApps(dir, out) {
        const iter = dir.iter();
        let nextType;
        while ((nextType = iter.next()) !== CMenu.TreeItemType.INVALID) {
            if (nextType === CMenu.TreeItemType.ENTRY) {
                const entry = iter.get_entry();
                if (!entry.get_app_info().get_nodisplay()) {
                    const app = appsys.lookup_app(entry.get_desktop_file_id());
                    if (app) out.push(app);
                }
            } else if (nextType === CMenu.TreeItemType.DIRECTORY) {
                this._collectDirApps(iter.get_directory(), out);
            }
        }
    }

    _populateSidebarFavorites() {
        this._sidebarFavBox.destroy_all_children();
        const favs = AppFavorites.getAppFavorites().getFavorites().slice(0, 6);
        for (const app of favs) {
            this._sidebarFavBox.add(this._makeSideButton(app.get_name(), app, () => {
                this.menu.close();
                app.open_new_window(-1);
            }));
        }
    }

    _populateCategories() {
        this._catBox.destroy_all_children();
        this._catButtons = {};

        this._addCategoryButton("__all__", "All Applications", new St.Icon({ icon_name: "view-app-grid-symbolic", icon_size: 16 }));
        const logoFile = Gio.File.new_for_path(`${GLib.get_home_dir()}/.local/share/icons/FlowMint/scalable/apps/distributor-logo.svg`);
        const suiteIcon = logoFile.query_exists(null)
            ? new St.Icon({ gicon: new Gio.FileIcon({ file: logoFile }), icon_size: 16 })
            : new St.Icon({ icon_name: "applications-system-symbolic", icon_size: 16 });
        this._addCategoryButton("__flowsuite__", "FlowSuite", suiteIcon);
        for (const cat of this._categories) {
            const icon = cat.icon
                ? new St.Icon({ gicon: cat.icon, icon_size: 16 })
                : new St.Icon({ icon_name: "applications-other-symbolic", icon_size: 16 });
            this._addCategoryButton(cat.id, cat.name, icon);
        }
        this._addCategoryButton("__favorites__", "Favorites", new St.Icon({ icon_name: "starred-symbolic", icon_size: 16 }));
        this._addCategoryButton("__recent__", "Recent Files", new St.Icon({ icon_name: "document-open-recent-symbolic", icon_size: 16 }));
    }

    _addCategoryButton(id, label, iconActor) {
        const btn = new St.Button({ style_class: "fm-cat-btn", x_align: St.Align.START, x_fill: true, reactive: true });
        const box = new St.BoxLayout({ vertical: false, style: "spacing: 8px;" });
        const text = new St.Label({ text: label, y_align: Clutter.ActorAlign.CENTER });
        text.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        box.add(iconActor);
        box.add(text);
        btn.set_child(box);
        btn.connect("clicked", () => {
            this._searchEntry.set_text("");
            this._renderCategory(id);
        });
        this._catButtons[id] = btn;
        this._catBox.add(btn);
    }

    _setActiveCategoryStyle(id) {
        for (const [key, btn] of Object.entries(this._catButtons)) {
            if (key === id) {
                btn.add_style_class_name("fm-cat-btn-active");
            } else {
                btn.remove_style_class_name("fm-cat-btn-active");
            }
        }
    }

    _renderCategory(id) {
        this._activeCategory = id;
        this._setActiveCategoryStyle(id);

        if (id === "__recent__") {
            this._renderRecentFiles();
            return;
        }
        let list = this._allApps;
        if (id === "__flowsuite__") {
            list = this._flowSuiteApps || [];
        } else if (id === "__favorites__") {
            list = AppFavorites.getAppFavorites().getFavorites();
        } else if (id !== "__all__") {
            const found = this._categories.find((c) => c.id === id);
            list = found ? found.apps : [];
        }
        this._renderApps(list);
    }

    _onSearchChanged() {
        if (this._searchTimeoutId) {
            GLib.source_remove(this._searchTimeoutId);
            this._searchTimeoutId = 0;
        }
        const query = this._searchEntry.get_text().trim().toLowerCase();
        if (!query) {
            this._renderCategory(this._activeCategory);
            return;
        }
        this._searchTimeoutId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 25, () => {
            this._searchTimeoutId = 0;
            const scored = [];
            for (const rec of this._appRecords) {
                let score = 0;
                if (rec.nameLow.startsWith(query)) score = 4;
                else if (rec.nameLow.includes(query)) score = 3;
                else if (rec.genericLow.includes(query) || rec.idLow.includes(query)) score = 2;
                else if (rec.descLow.includes(query) || rec.keywordsLow.includes(query) || rec.catsLow.includes(query)) score = 1;
                if (score > 0) scored.push({ rec, score });
            }
            scored.sort((a, b) => (b.score - a.score) || a.rec.nameLow.localeCompare(b.rec.nameLow));
            this._renderApps(scored.map((item) => item.rec.app), true);
            return GLib.SOURCE_REMOVE;
        });
    }

    _renderApps(apps, isSearchOrder = false) {
        if (this._batchIdleId) {
            GLib.source_remove(this._batchIdleId);
            this._batchIdleId = 0;
        }
        this._recentBox.hide();
        this._appBox.show();
        this._visibleApps = apps;

        const adj = this._appScroll ? this._appScroll.get_vscroll_bar().get_adjustment() : null;
        if (adj) adj.set_value(0);

        const targetRecords = [];
        const wantedSet = new Set();
        for (const app of apps) {
            const rec = this._appRecordById.get(app.get_id());
            if (rec && !wantedSet.has(rec)) {
                wantedSet.add(rec);
                targetRecords.push(rec);
            }
        }

        if (isSearchOrder) {
            for (let i = 0; i < targetRecords.length; i++) {
                this._appBox.set_child_at_index(targetRecords[i].actor, i);
            }
            this._orderDirty = true;
        } else if (this._orderDirty) {
            for (let i = 0; i < this._appRecords.length; i++) {
                this._appBox.set_child_at_index(this._appRecords[i].actor, i);
            }
            this._orderDirty = false;
        }

        for (const rec of this._appRecords) {
            if (!wantedSet.has(rec) && rec.actor.visible) {
                rec.actor.visible = false;
            }
        }

        const firstCount = Math.min(VIEWPORT_BATCH, targetRecords.length);
        for (let i = 0; i < firstCount; i++) {
            targetRecords[i].actor.visible = true;
        }
        for (let i = firstCount; i < targetRecords.length; i++) {
            targetRecords[i].actor.visible = false;
        }
        this._currentTargetRecords = targetRecords;

        if (this.menu.isOpen) {
            this._scheduleRemainingApps();
        }
    }

    _collapseToViewportBatch() {
        for (let i = VIEWPORT_BATCH; i < this._currentTargetRecords.length; i++) {
            this._currentTargetRecords[i].actor.visible = false;
        }
    }

    _scheduleRemainingApps() {
        if (this._batchIdleId) {
            GLib.source_remove(this._batchIdleId);
            this._batchIdleId = 0;
        }
        const recs = this._currentTargetRecords;
        if (!this.menu.isOpen || recs.length <= VIEWPORT_BATCH) {
            return;
        }
        let nextIdx = VIEWPORT_BATCH;
        this._batchIdleId = GLib.timeout_add(GLib.PRIORITY_DEFAULT_IDLE, 160, () => {
            if (!this.menu.isOpen) {
                this._batchIdleId = 0;
                return GLib.SOURCE_REMOVE;
            }
            const end = Math.min(nextIdx + 24, recs.length);
            for (let i = nextIdx; i < end; i++) {
                recs[i].actor.visible = true;
            }
            nextIdx = end;
            if (nextIdx >= recs.length) {
                this._batchIdleId = 0;
                return GLib.SOURCE_REMOVE;
            }
            return GLib.SOURCE_CONTINUE;
        });
    }

    _renderRecentFiles() {
        if (this._batchIdleId) {
            GLib.source_remove(this._batchIdleId);
            this._batchIdleId = 0;
        }
        this._appBox.hide();
        this._recentBox.show();
        this._recentBox.destroy_all_children();
        this._visibleApps = [];

        const adj = this._appScroll ? this._appScroll.get_vscroll_bar().get_adjustment() : null;
        if (adj) adj.set_value(0);

        const rawItems = Gtk.RecentManager.get_default().get_items()
            .sort((a, b) => b.get_modified() - a.get_modified());
        const items = [];
        for (const it of rawItems) {
            if (it.is_local() && it.exists()) {
                items.push(it);
                if (items.length >= 15) break;
            }
        }

        if (items.length === 0) {
            this._recentBox.add(new St.Label({ text: "Belum ada file terbaru.", style_class: "fm-app-desc", style: "padding: 12px;" }));
            return;
        }

        for (const item of items) {
            const btn = new St.Button({ style_class: "fm-app-btn", x_align: St.Align.START, x_fill: true, reactive: true });
            const row = new St.BoxLayout({ vertical: false, style: "spacing: 10px;" });
            const gicon = item.get_gicon();
            const icon = gicon
                ? new St.Icon({ gicon: gicon, icon_size: 24 })
                : new St.Icon({ icon_name: "text-x-generic-symbolic", icon_size: 24 });
            row.add(icon, { y_align: St.Align.MIDDLE });

            const textCol = new St.BoxLayout({ vertical: true });
            const title = new St.Label({ text: item.get_display_name(), style_class: "fm-app-title" });
            title.clutter_text.ellipsize = Pango.EllipsizeMode.END;
            const uri = item.get_uri();
            const desc = new St.Label({ text: item.get_uri_display(), style_class: "fm-app-desc" });
            desc.clutter_text.ellipsize = Pango.EllipsizeMode.END;
            textCol.add(title);
            textCol.add(desc);

            row.add(textCol, { expand: true });
            btn.set_child(row);
            btn.connect("clicked", () => {
                this.menu.close(false);
                Gio.AppInfo.launch_default_for_uri(uri, null);
            });
            this._recentBox.add(btn);
        }
    }
}

function main(metadata, orientation, panelHeight, instanceId) {
    return new FlowMintMenuApplet(metadata, orientation, panelHeight, instanceId);
}

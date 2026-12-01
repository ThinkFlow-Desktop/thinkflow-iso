// SPDX-License-Identifier: GPL-3.0-or-later
// FlowMint Clock Hub — Applet panel atas terpadu (tombol daya, jam-tanggal, badge, & popup 3 tab)

const Applet = imports.ui.applet;
const Clutter = imports.gi.Clutter;
const Gio = imports.gi.Gio;
const GLib = imports.gi.GLib;
const Lang = imports.lang;
const Main = imports.ui.main;
const NotificationDestroyedReason = imports.ui.messageTray.NotificationDestroyedReason;
const PopupMenu = imports.ui.popupMenu;
const Settings = imports.ui.settings;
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

let UPowerGlib = null;
try {
    UPowerGlib = imports.gi.UPowerGlib;
} catch (e) {
    UPowerGlib = null;
}

let Slider = null;
try {
    Slider = imports.ui.slider;
} catch (e) {
    Slider = null;
}

const SHORT_DAYS = ["Min", "Sen", "Sel", "Rab", "Kam", "Jum", "Sab"];
const FULL_DAYS = ["Minggu", "Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu"];
const SHORT_MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"];
const FULL_MONTHS = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"];

const PAGE_ORDER = ["calendar", "media", "notifications"];
const PAGE_LABELS = {
    calendar: "Kalender",
    media: "Media",
    notifications: "Notifikasi"
};

function formatBadgeCount(count) {
    let n = Math.max(0, Number(count) || 0);
    return n > 99 ? "99+" : String(n);
}

function dateKeyStr(d) {
    let m = d.getMonth() + 1;
    let day = d.getDate();
    return `${d.getFullYear()}-${m < 10 ? "0" + m : m}-${day < 10 ? "0" + day : day}`;
}

function parseAgendaDateTime(dateStr, timeStr) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(String(dateStr || ""))) {
        return null;
    }
    let parts = dateStr.split("-").map(Number);
    let hh = 9;
    let mm = 0;
    let t = String(timeStr || "").trim().replace(".", ":");
    let m = /^(\d{1,2}):(\d{2})$/.exec(t);
    if (m) {
        hh = Math.max(0, Math.min(23, Number(m[1])));
        mm = Math.max(0, Math.min(59, Number(m[2])));
    }
    return new Date(parts[0], parts[1] - 1, parts[2], hh, mm, 0, 0);
}

function evaluateAgendaReminder(item, nowMs) {
    if (!item || !item.date) {
        return { action: "none" };
    }
    let evDate = parseAgendaDateTime(item.date, item.time);
    if (!evDate) {
        return { action: "none" };
    }
    let diffMs = evDate.getTime() - nowMs;
    if (diffMs <= 0) {
        return { action: "past" };
    }
    let diffMin = Math.floor(diffMs / 60000);
    if (diffMin > 300) {
        return { action: "none" };
    }
    let curBucket = Math.max(1, Math.ceil(diffMin / 60));
    if (!item.reminded_first) {
        return { action: "first", bucket: curBucket, diffMin: diffMin };
    }
    let prevBucket = Number(item.last_remind_hour) || 5;
    if (curBucket < prevBucket && curBucket >= 1) {
        return { action: "repeat", bucket: curBucket, diffMin: diffMin };
    }
    return { action: "none" };
}

function getIsoWeekNumber(dateObj) {
    let d = new Date(Date.UTC(dateObj.getFullYear(), dateObj.getMonth(), dateObj.getDate()));
    let dayNum = d.getUTCDay() || 7;
    d.setUTCDate(d.getUTCDate() + 4 - dayNum);
    let yearStart = new Date(Date.UTC(d.getUTCFullYear(), 0, 1));
    return Math.ceil((((d - yearStart) / 86400000) + 1) / 7);
}

function formatRelativeTimeId(origTime, nowTime) {
    if (!origTime) {
        return "";
    }
    let now = nowTime || new Date();
    let diff = Math.max(0, Math.floor((now.getTime() - origTime.getTime()) / 1000));
    if (diff <= 15) {
        return "baru saja";
    }
    if (diff < 60) {
        return `${diff} detik yang lalu`;
    }
    if (diff < 3600) {
        return `${Math.floor(diff / 60)} menit yang lalu`;
    }
    if (diff < 86400) {
        return `${Math.floor(diff / 3600)} jam yang lalu`;
    }
    let h = origTime.getHours();
    let m = origTime.getMinutes();
    let hh = h < 10 ? "0" + h : String(h);
    let mm = m < 10 ? "0" + m : String(m);
    return `${origTime.getDate()} ${SHORT_MONTHS[origTime.getMonth()]}, ${hh}:${mm}`;
}

function formatMediaTime(sec) {
    let s = Math.max(0, Math.floor(Number(sec) || 0));
    let h = Math.floor(s / 3600);
    let m = Math.floor((s % 3600) / 60);
    let r = s % 60;
    let padR = r < 10 ? "0" + r : String(r);
    if (h > 0) {
        let padM = m < 10 ? "0" + m : String(m);
        return `${h}:${padM}:${padR}`;
    }
    return `${m}:${padR}`;
}

function friendlyPlayerName(busName) {
    let raw = String(busName || "").replace(/^org\.mpris\.MediaPlayer2\./, "");
    raw = raw.replace(/\.instance.*$/, "");
    if (!raw) {
        return "Pemutar";
    }
    return raw.charAt(0).toUpperCase() + raw.slice(1);
}

function parseLyricsNowJson(rawText) {
    try {
        let obj = JSON.parse(rawText);
        if (obj && obj.kind === "lyric" && obj.line) {
            return { text: String(obj.line), muted: false };
        }
        if (obj && obj.kind === "instrumental") {
            return { text: "♪ instrumental", muted: true };
        }
    } catch (e) {
        // Fallback senyap ke not balok redup
    }
    return { text: "♪", muted: true };
}

function detectLyricScript(text) {
    if (!text) {
        return "latin";
    }
    if (/[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]/.test(text)) {
        return "arabic";
    }
    if (/[\u3040-\u30FF\u4E00-\u9FFF\u3400-\u4DBF\uAC00-\uD7AF]/.test(text)) {
        return "cjk";
    }
    return "latin";
}

class FlowMintClockHubApplet extends Applet.Applet {
    constructor(metadata, orientation, panel_height, instance_id) {
        super(orientation, panel_height, instance_id);
        this.metadata = metadata;
        this.orientation = orientation;
        this.setAllowedLayout(Applet.AllowedLayout.HORIZONTAL);

        this._minuteTimerId = 0;
        this._upClient = null;
        this._upSignalId = 0;
        this._popupBuilt = false;
        this._notifCount = 0;
        this._notifications = [];
        this._activeBanners = [];
        this._origShowNotification = null;
        this._bannerHooked = false;
        this._traySignalId = 0;
        this._notifSettings = null;
        this._dndSignalId = 0;
        this._activePage = "calendar";
        this._viewYear = new Date().getFullYear();
        this._viewMonth = new Date().getMonth();
        this._selectedDate = new Date();
        this._edsEventsByDay = {};
        this._ecoMonitor = null;
        this._ecoMonId = 0;
        this._tabButtons = {};
        this._tabDots = {};
        this._pages = {};
        this._mprisPlayers = [];
        this._selectedPlayer = null;
        this._mediaState = null;
        this._mediaProgressTimerId = 0;
        this._dbusNameSubId = 0;
        this._dbusPropSubId = 0;
        this._lyricMonitor = null;
        this._lyricMonId = 0;
        this._mediaDragging = false;

        // Pengaturan applet (skema Cinnamon)
        this.settings = new Settings.AppletSettings(this, metadata.uuid, instance_id);
        this.settings.bind("clock-format", "clockFormat", this._onSettingsChanged.bind(this));
        this.settings.bind("clock-font-size", "clockFontSize", this._onSettingsChanged.bind(this));
        this.settings.bind("date-font-size", "dateFontSize", this._onSettingsChanged.bind(this));
        this.settings.bind("week-start", "weekStart", this._onSettingsChanged.bind(this));
        this.settings.bind("show-week-numbers", "showWeekNumbers", this._onSettingsChanged.bind(this));
        this.settings.bind("show-agenda", "showAgenda", this._onSettingsChanged.bind(this));
        this.settings.bind("last-active-tab", "lastActiveTab");

        // Catatan: FlowMint Clock Hub selalu tampil di panel atas termasuk saat Mode Super Hemat.
        // Mode Hemat hanya menonaktifkan blur dan animasi popup (kelas fm-hub-popup-eco).
        this.actor.add_style_class_name("fm-clock-hub");
        this.actor.set_style("background-color: transparent; background-image: none; border: none; box-shadow: none;");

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
        this.menu.actor.add_style_class_name("fm-hub-shell");
        if (this.menu.box) {
            this.menu.box.add_style_class_name("fm-hub-box");
        }
        this.menuManager.addMenu(this.menu);
        this._lastEdsFetchMs = 0;
        this._lastEdsKey = "";
        this._ecoActive = null;
        this.menu.connect("open-state-changed", (_menu, isOpen) => {
            if (isOpen) {
                this._applyEcoPopupStyle();
                this._updateClockText();
                if (this._popupRoot) {
                    this._popupRoot.opacity = 255;
                    this._popupRoot.translation_x = 0;
                    this._popupRoot.scale_x = 1.0;
                    this._popupRoot.scale_y = 1.0;
                }
                if (this._activePage === "calendar") {
                    let nowMs = Date.now();
                    if (nowMs - this._lastEdsFetchMs > 30000) {
                        this._lastEdsFetchMs = nowMs;
                        this._fetchSystemCalendarEvents();
                    }
                } else if (this._activePage === "notifications") {
                    this._refreshNotificationTimestamps();
                }
            }
            this._updateMediaProgressTimer();
        });

        this._localAgenda = this._loadLocalAgenda();
        this._ensureAppletStylesheet();
        const themeCtx = St.ThemeContext.get_for_stage(global.stage);
        this._themeCtxChangedId = themeCtx ? themeCtx.connect("changed", () => this._ensureAppletStylesheet()) : 0;
        this._themeSetId = Main.themeManager ? Main.themeManager.connect("theme-set", () => this._ensureAppletStylesheet()) : 0;
        this._buildPanelUI();
        this._buildPowerMenu();
        this._bindNotificationTray();
        this._initEcoMonitor();
        this._bindResumeSignal();
        this._scheduleNextMinuteTick();
    }

    _buildPanelUI() {
        const transparentStyle = "background-color: transparent; background-image: none; border: none; box-shadow: none;";

        // 1. Tombol Daya [⏻] di sebelah jam tengah (tanpa latar belakang, menyatu dengan panel)
        this._powerBtn = new St.BoxLayout({
            style_class: "fm-power-btn",
            style: transparentStyle,
            reactive: true,
            track_hover: true,
            y_align: Clutter.ActorAlign.CENTER
        });
        this._powerBtn.add_actor(new St.Icon({
            icon_name: "system-shutdown-symbolic",
            icon_type: St.IconType.SYMBOLIC,
            icon_size: 14
        }));
        this._powerBtn.connect("button-press-event", (_a, event) => {
            if (event.get_button() !== 1) {
                return Clutter.EVENT_PROPAGATE;
            }
            if (this.menu.isOpen) {
                this.menu.close();
            }
            this._powerMenu.toggle();
            return Clutter.EVENT_STOP;
        });
        this.actor.add_actor(this._powerBtn);

        // 2. Jam & Tanggal Bertumpuk
        this._clockBtn = new St.BoxLayout({
            style_class: "fm-clock-btn",
            style: transparentStyle,
            reactive: true,
            track_hover: true,
            y_align: Clutter.ActorAlign.CENTER
        });
        let clockBox = new St.BoxLayout({
            vertical: true,
            style_class: "fm-clock-stack",
            y_align: Clutter.ActorAlign.CENTER
        });
        this._timeLabel = new St.Label({
            text: "--:--",
            style_class: "fm-clock-time",
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER
        });
        this._dateLabel = new St.Label({
            text: "---",
            style_class: "fm-clock-date",
            visible: false,
            x_align: Clutter.ActorAlign.CENTER
        });
        clockBox.add_actor(this._timeLabel);
        clockBox.add_actor(this._dateLabel);
        this._clockBtn.add_actor(clockBox);
        this._clockBtn.connect("button-press-event", (_a, event) => {
            if (event.get_button() !== 1) {
                return Clutter.EVENT_PROPAGATE;
            }
            this._openHubPopup("calendar");
            return Clutter.EVENT_STOP;
        });
        this.actor.add_actor(this._clockBtn);

        // 3. Badge Notifikasi [🔔 badge] (hanya tampil bila ada notifikasi)
        this._notifBtn = new St.BoxLayout({
            style_class: "fm-notif-btn",
            style: transparentStyle,
            reactive: true,
            track_hover: true,
            visible: false,
            y_align: Clutter.ActorAlign.CENTER
        });
        let notifBox = new St.BoxLayout({ y_align: Clutter.ActorAlign.CENTER });
        notifBox.add_actor(new St.Icon({
            icon_name: "preferences-system-notifications-symbolic",
            icon_type: St.IconType.SYMBOLIC,
            icon_size: 13
        }));
        this._notifBadge = new St.Label({
            text: "0",
            style_class: "fm-notif-badge",
            y_align: Clutter.ActorAlign.CENTER
        });
        notifBox.add_actor(this._notifBadge);
        this._notifBtn.add_actor(notifBox);
        this._notifBtn.connect("button-press-event", (_a, event) => {
            if (event.get_button() !== 1) {
                return Clutter.EVENT_PROPAGATE;
            }
            this._openHubPopup("notifications");
            return Clutter.EVENT_STOP;
        });
        this.actor.add_actor(this._notifBtn);

        this._applyFontSizes();
    }

    _buildPowerMenu() {
        // Manager terpisah agar hover dari popup kalender ke ikon daya tidak otomatis membuka menu daya
        this._powerMenuManager = new PopupMenu.PopupMenuManager(this);
        this._powerMenu = new PopupMenu.PopupMenu(this._powerBtn, 0.0, this.orientation);
        stabilizePopupMenu(this._powerMenu);
        this._powerMenu.actor.add_style_class_name("fm-hub-shell");
        if (this._powerMenu.box) {
            this._powerMenu.box.add_style_class_name("fm-hub-box");
        }
        Main.uiGroup.add_actor(this._powerMenu.actor);
        this._powerMenu.actor.hide();
        this._powerMenuManager.addMenu(this._powerMenu);

        this._powerMenu.actor.connect("key-press-event", (_a, event) => {
            if (event.get_key_symbol() === Clutter.KEY_Escape) {
                this._powerMenu.close();
                return Clutter.EVENT_STOP;
            }
            return Clutter.EVENT_PROPAGATE;
        });

        this._powerCard = new PopupMenu.PopupMenuSection();
        this._powerCard.actor.add_style_class_name("fm-power-card");
        this._powerMenu.addMenuItem(this._powerCard);

        // Hibernasi disembunyikan (swap sistem hanya 2 GiB vs RAM 16 GB)
        const actions = [
            ["Kunci layar", "system-lock-screen-symbolic", "cinnamon-screensaver-command --lock"],
            ["Tidur", "weather-clear-night-symbolic", "systemctl suspend"],
            null,
            ["Mulai ulang", "system-reboot-symbolic", "cinnamon-session-quit --reboot"],
            ["Matikan", "system-shutdown-symbolic", "cinnamon-session-quit --power-off"],
            ["Keluar", "system-log-out-symbolic", "cinnamon-session-quit --logout"]
        ];
        for (let spec of actions) {
            if (!spec) {
                this._powerCard.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
                continue;
            }
            let [label, iconName, cmd] = spec;
            let item = new PopupMenu.PopupIconMenuItem(label, iconName, St.IconType.SYMBOLIC);
            item.connect("activate", () => {
                this._powerMenu.close();
                Util.spawnCommandLine(cmd);
            });
            this._powerCard.addMenuItem(item);
        }
    }

    _bindResumeSignal() {
        if (!UPowerGlib) {
            return;
        }
        try {
            this._upClient = new UPowerGlib.Client();
            let sigName = "notify-resume";
            try {
                this._upSignalId = this._upClient.connect(sigName, () => this._scheduleNextMinuteTick());
            } catch (e) {
                this._upSignalId = this._upClient.connect("notify::resume", () => this._scheduleNextMinuteTick());
            }
        } catch (e) {
            this._upClient = null;
        }
    }

    _updateClockText() {
        let now = GLib.DateTime.new_now_local();
        let hour = now.get_hour();
        let minute = now.get_minute();
        let padMin = minute < 10 ? "0" + minute : String(minute);

        let timeStr = "";
        if (this.clockFormat === "12h") {
            let suffix = hour >= 12 ? "PM" : "AM";
            let h12 = hour % 12;
            if (h12 === 0) {
                h12 = 12;
            }
            let padH = h12 < 10 ? "0" + h12 : String(h12);
            timeStr = `${padH}:${padMin} ${suffix}`;
        } else {
            let padH = hour < 10 ? "0" + hour : String(hour);
            timeStr = `${padH}:${padMin}`;
        }
        this._timeLabel.set_text(timeStr);

        let dowIdx = now.get_day_of_week() % 7; // GLib: 1=Sen..7=Min -> 0=Min..6=Sab
        let dayNum = now.get_day_of_month();
        let monIdx = now.get_month() - 1;
        let fullDateStr = `${FULL_DAYS[dowIdx]}, ${dayNum} ${FULL_MONTHS[monIdx]} ${now.get_year()}`;
        this._dateLabel.set_text(fullDateStr);

        if (this._popupBuilt && this._heroTimeLabel) {
            this._heroTimeLabel.set_text(timeStr);
        }
        if (this._popupBuilt && this._heroDateLabel) {
            this._heroDateLabel.set_text(fullDateStr);
        }
    }

    _scheduleNextMinuteTick() {
        if (this._minuteTimerId) {
            GLib.source_remove(this._minuteTimerId);
            this._minuteTimerId = 0;
        }
        this._updateClockText();
        this._checkAgendaReminders();
        let now = GLib.DateTime.new_now_local();
        let delay = Math.max(1, 60 - now.get_second());
        this._minuteTimerId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, delay, () => {
            this._minuteTimerId = 0;
            this._scheduleNextMinuteTick();
            return GLib.SOURCE_REMOVE;
        });
    }

    _checkAgendaReminders() {
        if (!this._localAgenda || this._localAgenda.length === 0) {
            return;
        }
        let nowMs = Date.now();
        let changed = false;
        for (let item of this._localAgenda) {
            let res = evaluateAgendaReminder(item, nowMs);
            if (res.action === "first") {
                item.reminded_first = true;
                item.last_remind_hour = res.bucket;
                changed = true;
                let hRem = Math.floor(res.diffMin / 60);
                let mRem = res.diffMin % 60;
                let remTxt = hRem > 0 ? `${hRem} jam ${mRem} menit lagi` : `${mRem} menit lagi`;
                let body = (item.time ? `${item.time} · ` : "") + `${item.title} (mulai ${remTxt})`;
                Util.spawn(["notify-send", "-a", "ThinkFlow Agenda", "-i", "preferences-system-notifications-symbolic", "Pengingat Agenda", body]);
            } else if (res.action === "repeat") {
                item.last_remind_hour = res.bucket;
                changed = true;
                let body = (item.time ? `${item.time} · ` : "") + item.title;
                Util.spawn(["notify-send", "-a", "ThinkFlow Agenda", "-i", "preferences-system-notifications-symbolic", "-h", "boolean:transient:true", `Pengingat Berkala (${res.bucket} jam lagi)`, body]);
            }
        }
        if (changed) {
            this._saveLocalAgenda();
            if (this._popupBuilt) {
                this._renderAgenda14Days();
            }
        }
    }

    _setNotificationCount(count) {
        this._notifCount = Math.max(0, Number(count) || 0);
        if (this._notifCount <= 0) {
            this._notifBtn.hide();
        } else {
            this._notifBadge.set_text(formatBadgeCount(this._notifCount));
            this._notifBtn.show();
        }
    }

    _initEcoMonitor() {
        let ecoPath = GLib.get_home_dir() + "/.config/flowmint/eco-state.json";
        this._ecoActive = GLib.file_test(ecoPath, GLib.FileTest.EXISTS);
        try {
            let f = Gio.File.new_for_path(ecoPath);
            this._ecoMonitor = f.monitor_file(Gio.FileMonitorFlags.NONE, null);
            this._ecoMonId = this._ecoMonitor.connect("changed", () => {
                this._ecoActive = GLib.file_test(ecoPath, GLib.FileTest.EXISTS);
                this._applyEcoPopupStyle();
            });
        } catch (e) {
            this._ecoMonitor = null;
        }
    }

    _isEcoActive() {
        if (this._ecoActive === null) {
            this._ecoActive = GLib.file_test(GLib.get_home_dir() + "/.config/flowmint/eco-state.json", GLib.FileTest.EXISTS);
        }
        return this._ecoActive;
    }

    _applyEcoPopupStyle() {
        let eco = this._isEcoActive();
        if (this._popupRoot) {
            if (eco) {
                this._popupRoot.add_style_class_name("fm-hub-popup-eco");
            } else {
                this._popupRoot.remove_style_class_name("fm-hub-popup-eco");
            }
        }
        if (this._powerCard && this._powerCard.actor) {
            if (eco) {
                this._powerCard.actor.add_style_class_name("fm-power-card-eco");
            } else {
                this._powerCard.actor.remove_style_class_name("fm-power-card-eco");
            }
        }
    }

    _animateActorIn(actor, dir) {
        if (!actor || this._isEcoActive()) {
            if (actor) {
                actor.opacity = 255;
                actor.translation_x = 0;
                actor.scale_x = 1.0;
                actor.scale_y = 1.0;
            }
            return;
        }
        try {
            actor.set_pivot_point(0.5, 0.5);
            actor.opacity = 0;
            actor.translation_x = dir ? dir * 34 : 0;
            actor.scale_x = 0.98;
            actor.scale_y = 0.98;
            actor.ease({
                opacity: 255,
                translation_x: 0,
                scale_x: 1.0,
                scale_y: 1.0,
                duration: 240,
                mode: Clutter.AnimationMode.EASE_OUT_CUBIC
            });
        } catch (e) {
            actor.opacity = 255;
            actor.translation_x = 0;
            actor.scale_x = 1.0;
            actor.scale_y = 1.0;
        }
    }

    _openHubPopup(tabId) {
        if (this._powerMenu && this._powerMenu.isOpen) {
            this._powerMenu.close();
        }
        if (!this._popupBuilt) {
            this._buildPopupLazy();
        }
        let target = tabId || "calendar";
        const isMenuOpen = this.menu._tfMachine ? this.menu._tfMachine.isOpen : this.menu.isOpen;
        if (isMenuOpen) {
            if (this._activePage !== target) {
                this._switchPage(target, true);
            } else {
                this.menu.close();
            }
            return;
        }
        if (this._activePage !== target || (this._agendaCreatePage && this._agendaCreatePage.visible)) {
            this._switchPage(target, false);
        }
        this.menu.open();
    }

    _applyFontSizes() {
        let timePt = Math.max(10, Number(this.clockFontSize) || 10.5);
        let datePt = Number(this.dateFontSize) || 6.5;
        this._timeLabel.set_style(`font-size: ${timePt}pt; padding: 0px; margin: 0px;`);
        this._dateLabel.set_style(`font-size: ${datePt}pt; line-height: 1.0;`);
    }

    _makePillBtn(text, extraClass, onClick) {
        let cls = "fm-pill-btn" + (extraClass ? " " + extraClass : "");
        let btn = new St.Button({
            style_class: cls,
            reactive: true,
            can_focus: true
        });
        btn.set_child(new St.Label({
            text: text,
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER
        }));
        if (onClick) {
            btn.connect("clicked", onClick);
        }
        return btn;
    }

    _wrapMiddle(widget) {
        let bin = new St.Bin({
            y_align: Clutter.ActorAlign.CENTER,
            x_align: Clutter.ActorAlign.CENTER
        });
        bin.set_child(widget);
        return bin;
    }

    _buildPopupLazy() {
        this._popupRoot = new St.BoxLayout({
            vertical: true,
            style_class: "fm-hub-popup",
            can_focus: true
        });
        this._popupRoot.set_clip_to_allocation(true);

        // Header navigasi: [‹] [● Kalender | Media | Notifikasi] [›]
        let navRow = new St.BoxLayout({
            style_class: "fm-nav-row",
            x_align: Clutter.ActorAlign.FILL,
            y_align: Clutter.ActorAlign.CENTER
        });

        let prevPageBtn = new St.Button({ style_class: "fm-nav-arrow fm-col-1", reactive: true, can_focus: true });
        prevPageBtn.set_child(new St.Icon({ icon_name: "go-previous-symbolic", icon_type: St.IconType.SYMBOLIC, icon_size: 14 }));
        prevPageBtn.connect("clicked", () => this._stepPage(-1));

        let segWrap = new St.Bin({ style_class: "fm-col-10", x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER });
        let segBar = new St.BoxLayout({ style_class: "fm-seg-bar", x_align: Clutter.ActorAlign.CENTER });
        for (let pageId of PAGE_ORDER) {
            let btn = new St.Button({ style_class: "fm-seg-btn", reactive: true, can_focus: true });
            let inner = new St.BoxLayout({ style_class: "fm-seg-inner", y_align: Clutter.ActorAlign.CENTER });
            let dot = new St.Widget({ style_class: "fm-red-dot", visible: pageId === "calendar" });
            let lbl = new St.Label({ text: PAGE_LABELS[pageId] });
            inner.add_actor(this._wrapMiddle(dot));
            inner.add_actor(lbl);
            btn.set_child(inner);
            btn.connect("clicked", () => this._switchPage(pageId, true));
            segBar.add_actor(btn);
            this._tabButtons[pageId] = btn;
            this._tabDots[pageId] = dot;
        }
        segWrap.set_child(segBar);

        let nextPageBtn = new St.Button({ style_class: "fm-nav-arrow fm-col-1", reactive: true, can_focus: true });
        nextPageBtn.set_child(new St.Icon({ icon_name: "go-next-symbolic", icon_type: St.IconType.SYMBOLIC, icon_size: 14 }));
        nextPageBtn.connect("clicked", () => this._stepPage(1));

        navRow.add_actor(prevPageBtn);
        navRow.add_actor(segWrap);
        navRow.add_actor(nextPageBtn);
        this._popupRoot.add_actor(navRow);

        // Kontainer 3 halaman + sub-halaman khusus Tambah Agenda
        this._pageHost = new St.BoxLayout({ vertical: true, x_expand: true });
        this._pages.calendar = this._buildCalendarPage();
        this._pages.media = this._buildMediaPage();
        this._pages.notifications = this._buildNotificationsPage();
        this._agendaCreatePage = this._buildAgendaCreatePage();
        this._agendaCreatePage.visible = false;

        for (let pageId of PAGE_ORDER) {
            this._pages[pageId].visible = (pageId === "calendar");
            this._pageHost.add_actor(this._pages[pageId]);
        }
        this._pageHost.add_actor(this._agendaCreatePage);
        this._popupRoot.add_actor(this._pageHost);
        this.menu.addActor(this._popupRoot);
        this.menu.actor.connect("key-press-event", (actor, ev) => this._onMenuKeyPress(actor, ev));
        this._popupBuilt = true;

        this._applyEcoPopupStyle();
        this._updateClockText();
        this._syncNotificationsUI();
        this._switchPage("calendar", false);
    }

    _onMenuKeyPress(_actor, event) {
        let sym = event.get_key_symbol();
        if (sym === Clutter.KEY_Escape) {
            if (this._agendaCreatePage && this._agendaCreatePage.visible) {
                this._closeAgendaCreatePage();
                return Clutter.EVENT_STOP;
            }
            this.menu.close();
            return Clutter.EVENT_STOP;
        }
        // Jangan cegat Panah/Tab saat fokus berada di dalam sub-halaman Tambah Agenda
        if (this._agendaCreatePage && this._agendaCreatePage.visible) {
            return Clutter.EVENT_PROPAGATE;
        }
        if (sym === Clutter.KEY_Tab) {
            this._stepPage(1);
            return Clutter.EVENT_STOP;
        }
        if (sym === Clutter.KEY_ISO_Left_Tab) {
            this._stepPage(-1);
            return Clutter.EVENT_STOP;
        }
        if (this._activePage === "calendar") {
            if (sym === Clutter.KEY_Left) {
                this._shiftSelectedDay(-1);
                return Clutter.EVENT_STOP;
            }
            if (sym === Clutter.KEY_Right) {
                this._shiftSelectedDay(1);
                return Clutter.EVENT_STOP;
            }
            if (sym === Clutter.KEY_Up) {
                this._shiftSelectedDay(-7);
                return Clutter.EVENT_STOP;
            }
            if (sym === Clutter.KEY_Down) {
                this._shiftSelectedDay(7);
                return Clutter.EVENT_STOP;
            }
            if (sym === Clutter.KEY_Page_Up) {
                this._shiftMonth(-1);
                return Clutter.EVENT_STOP;
            }
            if (sym === Clutter.KEY_Page_Down) {
                this._shiftMonth(1);
                return Clutter.EVENT_STOP;
            }
        } else {
            if (sym === Clutter.KEY_Left) {
                this._stepPage(-1);
                return Clutter.EVENT_STOP;
            }
            if (sym === Clutter.KEY_Right) {
                this._stepPage(1);
                return Clutter.EVENT_STOP;
            }
        }
        return Clutter.EVENT_PROPAGATE;
    }

    _buildPlaceholderPage(title, subtitle) {
        let box = new St.BoxLayout({ vertical: true, style_class: "fm-placeholder-card" });
        box.add_actor(new St.Label({ text: title, style: "font-weight: 700; font-size: 11pt;" }));
        let sub = new St.Label({ text: subtitle, style_class: "fm-muted" });
        sub.clutter_text.line_wrap = true;
        box.add_actor(sub);
        return box;
    }

    _stepPage(delta) {
        let curIdx = PAGE_ORDER.indexOf(this._activePage);
        let nextIdx = (curIdx + delta + PAGE_ORDER.length) % PAGE_ORDER.length;
        this._switchPage(PAGE_ORDER[nextIdx], true);
    }

    _switchPage(pageId, animate) {
        if (!this._pages[pageId]) {
            return;
        }
        let oldIdx = PAGE_ORDER.indexOf(this._activePage);
        let newIdx = PAGE_ORDER.indexOf(pageId);
        let dir = newIdx >= oldIdx ? 1 : -1;

        this._activePage = pageId;
        this.lastActiveTab = pageId;
        if (this._agendaCreatePage) {
            this._agendaCreatePage.visible = false;
        }

        for (let id of PAGE_ORDER) {
            let active = (id === pageId);
            this._pages[id].visible = active;
            let btn = this._tabButtons[id];
            let dot = this._tabDots[id];
            if (btn) {
                if (active) {
                    btn.add_style_class_name("fm-seg-active");
                } else {
                    btn.remove_style_class_name("fm-seg-active");
                }
            }
            if (dot) {
                dot.visible = active;
            }
        }
        if (animate) {
            this._animateActorIn(this._pages[pageId], dir);
        }
        if (pageId === "notifications") {
            this._refreshNotificationTimestamps();
        }
        this._updateMediaProgressTimer();
    }

    _agendaFilePath() {
        let cfgHome = GLib.getenv("XDG_CONFIG_HOME") || (GLib.get_home_dir() + "/.config");
        return cfgHome + "/flowmint/agenda.json";
    }

    _loadLocalAgenda() {
        try {
            let p = this._agendaFilePath();
            if (GLib.file_test(p, GLib.FileTest.EXISTS)) {
                let [ok, bytes] = GLib.file_get_contents(p);
                if (ok) {
                    let raw = (typeof imports.byteArray !== "undefined") ? imports.byteArray.toString(bytes) : String(bytes);
                    let arr = JSON.parse(raw);
                    if (Array.isArray(arr)) {
                        return arr;
                    }
                }
            }
        } catch (e) {
            // Fallback array kosong
        }
        return [];
    }

    _saveLocalAgenda() {
        try {
            let p = this._agendaFilePath();
            let dir = GLib.path_get_dirname(p);
            GLib.mkdir_with_parents(dir, 0o755);
            GLib.file_set_contents(p, JSON.stringify(this._localAgenda, null, 2));
        } catch (e) {
            global.logError(e);
        }
    }

    _buildCalendarPage() {
        let page = new St.BoxLayout({ vertical: true, style_class: "fm-page-col" });

        // 1. Kartu Jam Saat Ini + Tanggal Lengkap + Tombol "Hari ini"
        let hero = new St.BoxLayout({ style_class: "fm-clock-hero-card", y_align: Clutter.ActorAlign.CENTER });
        let heroLeft = new St.BoxLayout({ vertical: true, x_expand: true });
        this._heroTimeLabel = new St.Label({ text: "--:--", style_class: "fm-hero-time" });
        this._heroDateLabel = new St.Label({ text: "---", style_class: "fm-hero-date" });
        heroLeft.add_actor(this._heroTimeLabel);
        heroLeft.add_actor(this._heroDateLabel);

        let todayBtn = this._makePillBtn("Hari ini", "", () => this._resetToToday());

        hero.add_actor(heroLeft);
        hero.add_actor(this._wrapMiddle(todayBtn));
        page.add_actor(hero);

        // 2. Kartu Kalender Bulanan (geser bulan sebelum/sesudah)
        let calCard = new St.BoxLayout({ vertical: true, style_class: "fm-cal-card" });
        let calHdr = new St.BoxLayout({ y_align: Clutter.ActorAlign.CENTER });

        let prevMonBtn = new St.Button({ style_class: "fm-nav-arrow", reactive: true, can_focus: true });
        prevMonBtn.set_child(new St.Icon({ icon_name: "go-previous-symbolic", icon_type: St.IconType.SYMBOLIC, icon_size: 13 }));
        prevMonBtn.connect("clicked", () => this._shiftMonth(-1));

        this._calMonthLabel = new St.Label({
            text: "",
            style_class: "fm-cal-month-title",
            x_expand: true,
            x_align: Clutter.ActorAlign.CENTER
        });

        let nextMonBtn = new St.Button({ style_class: "fm-nav-arrow", reactive: true, can_focus: true });
        nextMonBtn.set_child(new St.Icon({ icon_name: "go-next-symbolic", icon_type: St.IconType.SYMBOLIC, icon_size: 13 }));
        nextMonBtn.connect("clicked", () => this._shiftMonth(1));

        calHdr.add_actor(prevMonBtn);
        calHdr.add_actor(this._calMonthLabel);
        calHdr.add_actor(nextMonBtn);
        calCard.add_actor(calHdr);

        this._calGridBox = new St.BoxLayout({ vertical: true, style_class: "fm-cal-row" });
        calCard.add_actor(this._calGridBox);
        page.add_actor(calCard);

        // 3. Agenda 14 Hari Ke Depan + Tombol "+ Tambah" (membuka sub-halaman khusus tanpa memperbesar popup)
        this._agendaBox = new St.BoxLayout({ vertical: true, style_class: "fm-agenda-box", y_expand: true });
        let agHdrRow = new St.BoxLayout({ y_align: Clutter.ActorAlign.CENTER });
        agHdrRow.add_actor(new St.Label({ text: "14 HARI KE DEPAN", style_class: "fm-agenda-header", x_expand: true }));
        this._agendaStatusLabel = new St.Label({ text: "Tak ada acara", style_class: "fm-muted", style: "font-size: 8pt; margin-right: 8px;" });
        let addAgBtn = this._makePillBtn("+ Tambah", "", () => this._openAgendaCreatePage());
        agHdrRow.add_actor(this._agendaStatusLabel);
        agHdrRow.add_actor(this._wrapMiddle(addAgBtn));
        this._agendaBox.add_actor(agHdrRow);

        let agScroll = new St.ScrollView({ style_class: "fm-agenda-scroll" });
        agScroll.set_policy(St.PolicyType.NEVER, St.PolicyType.AUTOMATIC);
        agScroll.set_clip_to_allocation(true);
        this._agendaListBox = new St.BoxLayout({ vertical: true });
        agScroll.add_actor(this._agendaListBox);
        this._agendaBox.add_actor(agScroll);
        page.add_actor(this._agendaBox);

        // 4. Tautan Pengaturan Tanggal dan Waktu
        let footer = new St.BoxLayout({ x_align: Clutter.ActorAlign.END });
        let dtBtn = new St.Button({ label: "Pengaturan Tanggal dan Waktu", style_class: "fm-link-btn", reactive: true, can_focus: true });
        dtBtn.connect("clicked", () => {
            this.menu.close();
            Util.spawnCommandLine("cinnamon-settings calendar");
        });
        footer.add_actor(dtBtn);
        page.add_actor(footer);

        this._renderCalendarGrid();
        this._renderAgenda14Days();
        return page;
    }

    _buildAgendaCreatePage() {
        let page = new St.BoxLayout({ vertical: true, style_class: "fm-page-col" });

        let hdr = new St.BoxLayout({ y_align: Clutter.ActorAlign.CENTER });
        let backBtn = this._makePillBtn("← Kembali", "", () => this._closeAgendaCreatePage());
        hdr.add_actor(backBtn);
        hdr.add_actor(new St.Label({
            text: "Tambah Agenda Baru",
            style: "font-weight: 700; font-size: 10.5pt; margin-left: 10px;",
            x_expand: true
        }));
        page.add_actor(hdr);

        let card = new St.BoxLayout({ vertical: true, style_class: "fm-cal-card" });

        card.add_actor(new St.Label({ text: "Tanggal (YYYY-MM-DD)", style_class: "fm-muted", style: "font-size: 8.5pt;" }));
        let dateRow = new St.BoxLayout({ style_class: "fm-cal-row", y_align: Clutter.ActorAlign.CENTER });
        this._agendaDateEntry = new St.Entry({
            hint_text: "Contoh: 2026-11-28",
            style_class: "fm-agenda-entry",
            x_expand: true
        });
        let pickTodayBtn = this._makePillBtn("Hari ini", "", () => {
            this._agendaDateEntry.set_text(dateKeyStr(new Date()));
        });
        let pickTomBtn = this._makePillBtn("Besok", "", () => {
            let n = new Date();
            this._agendaDateEntry.set_text(dateKeyStr(new Date(n.getFullYear(), n.getMonth(), n.getDate() + 1)));
        });
        dateRow.add_actor(this._agendaDateEntry);
        dateRow.add_actor(pickTodayBtn);
        dateRow.add_actor(pickTomBtn);
        card.add_actor(dateRow);

        card.add_actor(new St.Label({ text: "Jam (opsional)", style_class: "fm-muted", style: "font-size: 8.5pt; margin-top: 4px;" }));
        this._agendaTimeEntry = new St.Entry({
            hint_text: "Contoh: 09:00",
            style_class: "fm-agenda-entry"
        });
        card.add_actor(this._agendaTimeEntry);

        card.add_actor(new St.Label({ text: "Judul Agenda", style_class: "fm-muted", style: "font-size: 8.5pt; margin-top: 4px;" }));
        this._agendaTitleEntry = new St.Entry({
            hint_text: "Tulis catatan atau kegiatan...",
            style_class: "fm-agenda-entry"
        });
        this._agendaTitleEntry.clutter_text.connect("activate", () => this._saveAgendaFromForm());
        card.add_actor(this._agendaTitleEntry);

        this._agendaErrLbl = new St.Label({
            text: "",
            style: "color: #F87171; font-size: 8.5pt;",
            visible: false
        });
        card.add_actor(this._agendaErrLbl);

        let btnRow = new St.BoxLayout({ style_class: "fm-cal-row", x_align: Clutter.ActorAlign.END, style: "margin-top: 6px;" });
        let cancelBtn = this._makePillBtn("Batal", "", () => this._closeAgendaCreatePage());
        let saveBtn = this._makePillBtn("Simpan", "fm-pill-accent", () => this._saveAgendaFromForm());
        btnRow.add_actor(cancelBtn);
        btnRow.add_actor(saveBtn);
        card.add_actor(btnRow);

        page.add_actor(card);
        return page;
    }

    _openAgendaCreatePage() {
        if (!this._agendaCreatePage || !this._pages.calendar) {
            return;
        }
        this._agendaDateEntry.set_text("");
        this._agendaTimeEntry.set_text("");
        this._agendaTitleEntry.set_text("");
        this._agendaErrLbl.hide();
        this._agendaCreatePage.visible = true;
        this._pages.calendar.visible = false;
        this._animateActorIn(this._agendaCreatePage, 1);
        this._agendaDateEntry.grab_key_focus();
    }

    _closeAgendaCreatePage() {
        if (!this._agendaCreatePage || !this._pages.calendar) {
            return;
        }
        try {
            if (this._popupRoot) {
                this._popupRoot.grab_key_focus();
            }
        } catch (e) {}
        this._pages.calendar.visible = true;
        this._agendaCreatePage.visible = false;
        this._animateActorIn(this._pages.calendar, -1);
    }

    _saveAgendaFromForm() {
        let dateStr = (this._agendaDateEntry.get_text() || "").trim();
        let title = (this._agendaTitleEntry.get_text() || "").trim();
        if (!/^\d{4}-\d{2}-\d{2}$/.test(dateStr)) {
            this._agendaErrLbl.set_text("Pilih atau isi tanggal dengan format YYYY-MM-DD.");
            this._agendaErrLbl.show();
            this._agendaDateEntry.grab_key_focus();
            return;
        }
        if (!title) {
            this._agendaErrLbl.set_text("Judul agenda tidak boleh kosong.");
            this._agendaErrLbl.show();
            this._agendaTitleEntry.grab_key_focus();
            return;
        }
        let timeStr = (this._agendaTimeEntry.get_text() || "").trim();
        this._localAgenda.push({
            id: `${Date.now()}-${Math.floor(Math.random() * 1000)}`,
            date: dateStr,
            time: timeStr,
            title: title,
            reminded_first: false,
            last_remind_hour: 6
        });
        this._saveLocalAgenda();
        this._checkAgendaReminders();
        this._renderCalendarGrid();
        this._renderAgenda14Days();
        this._closeAgendaCreatePage();
    }

    _deleteLocalAgendaItem(itemId) {
        this._localAgenda = this._localAgenda.filter(it => it.id !== itemId);
        this._saveLocalAgenda();
        this._renderCalendarGrid();
        this._renderAgenda14Days();
    }

    _shiftMonth(delta) {
        let d = new Date(this._viewYear, this._viewMonth + delta, 1);
        this._viewYear = d.getFullYear();
        this._viewMonth = d.getMonth();
        this._renderCalendarGrid();
        this._animateActorIn(this._calGridBox, delta > 0 ? 1 : -1);
    }

    _shiftSelectedDay(deltaDays) {
        let base = this._selectedDate || new Date();
        let next = new Date(base.getFullYear(), base.getMonth(), base.getDate() + deltaDays);
        this._selectedDate = next;
        this._viewYear = next.getFullYear();
        this._viewMonth = next.getMonth();
        this._renderCalendarGrid();
    }

    _resetToToday() {
        let now = new Date();
        this._selectedDate = now;
        this._viewYear = now.getFullYear();
        this._viewMonth = now.getMonth();
        this._renderCalendarGrid();
        this._renderAgenda14Days();
    }

    _renderCalendarGrid() {
        if (!this._calGridBox) {
            return;
        }
        this._calGridBox.destroy_all_children();
        this._calMonthLabel.set_text(`${FULL_MONTHS[this._viewMonth]} ${this._viewYear}`);

        let mondayStart = (this.weekStart !== "sunday");
        let showWk = Boolean(this.showWeekNumbers);
        let dows = mondayStart
            ? ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
            : ["Minggu", "Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu"];

        let hdrRow = new St.BoxLayout({ style_class: "fm-cal-row" });
        if (showWk) {
            hdrRow.add_actor(new St.Label({ text: "Mg", style_class: "fm-cal-weeknum", x_align: Clutter.ActorAlign.CENTER }));
        }
        for (let d of dows) {
            let dowLbl = new St.Label({
                text: d,
                style_class: "fm-cal-dow",
                x_align: Clutter.ActorAlign.CENTER,
                y_align: Clutter.ActorAlign.CENTER
            });
            dowLbl.clutter_text.set_line_alignment(1); // Pango.Alignment.CENTER
            let dowWrap = new St.Bin({
                style_class: "fm-cal-col",
                x_align: Clutter.ActorAlign.CENTER,
                y_align: Clutter.ActorAlign.CENTER
            });
            dowWrap.set_child(dowLbl);
            hdrRow.add_actor(dowWrap);
        }
        this._calGridBox.add_actor(hdrRow);

        let firstDay = new Date(this._viewYear, this._viewMonth, 1);
        let startOffset = mondayStart ? ((firstDay.getDay() + 6) % 7) : firstDay.getDay();
        let gridStart = new Date(this._viewYear, this._viewMonth, 1 - startOffset);

        let today = new Date();
        let tY = today.getFullYear();
        let tM = today.getMonth();
        let tD = today.getDate();

        let agendaDates = new Set();
        for (let item of (this._localAgenda || [])) {
            if (item && item.date) {
                agendaDates.add(item.date);
            }
        }
        for (let k of Object.keys(this._edsEventsByDay || {})) {
            if (this._edsEventsByDay[k] && this._edsEventsByDay[k].length > 0) {
                agendaDates.add(k);
            }
        }

        for (let week = 0; week < 6; week++) {
            let row = new St.BoxLayout({ style_class: "fm-cal-row" });
            let rowFirstDate = new Date(gridStart.getFullYear(), gridStart.getMonth(), gridStart.getDate() + week * 7);
            if (showWk) {
                row.add_actor(new St.Label({
                    text: String(getIsoWeekNumber(rowFirstDate)),
                    style_class: "fm-cal-weeknum",
                    x_align: Clutter.ActorAlign.CENTER
                }));
            }
            for (let col = 0; col < 7; col++) {
                let cellDate = new Date(gridStart.getFullYear(), gridStart.getMonth(), gridStart.getDate() + week * 7 + col);
                let cKey = dateKeyStr(cellDate);
                let inMonth = (cellDate.getMonth() === this._viewMonth);
                let isToday = (cellDate.getFullYear() === tY && cellDate.getMonth() === tM && cellDate.getDate() === tD);
                let dow = cellDate.getDay();
                let isWeekend = (dow === 0 || dow === 6);

                let isSelected = (this._selectedDate && cKey === dateKeyStr(this._selectedDate));

                let cls = "fm-cal-cell";
                if (isToday) {
                    cls += " fm-cal-today";
                } else if (isSelected) {
                    cls += " fm-cal-selected";
                } else if (!inMonth) {
                    cls += " fm-cal-other-month";
                } else if (isWeekend) {
                    cls += " fm-cal-weekend";
                }
                if (agendaDates.has(cKey) && !isToday) {
                    cls += " fm-cal-has-agenda";
                }

                let cellBtn = new St.Button({
                    style_class: cls,
                    reactive: true,
                    can_focus: false
                });
                cellBtn.set_child(new St.Label({
                    text: String(cellDate.getDate()),
                    x_align: Clutter.ActorAlign.CENTER,
                    y_align: Clutter.ActorAlign.CENTER
                }));
                cellBtn.connect("clicked", () => {
                    this._selectedDate = cellDate;
                    this._viewYear = cellDate.getFullYear();
                    this._viewMonth = cellDate.getMonth();
                    this._renderCalendarGrid();
                });
                let cellWrap = new St.Bin({
                    style_class: "fm-cal-col",
                    x_align: Clutter.ActorAlign.CENTER,
                    y_align: Clutter.ActorAlign.CENTER
                });
                cellWrap.set_child(cellBtn);
                row.add_actor(cellWrap);
            }
            this._calGridBox.add_actor(row);
        }
    }

    _renderAgenda14Days() {
        if (!this._agendaBox || !this._agendaListBox) {
            return;
        }
        this._agendaBox.visible = Boolean(this.showAgenda);
        if (!this._agendaBox.visible) {
            return;
        }
        this._agendaListBox.destroy_all_children();
        let now = new Date();
        let localByDay = {};
        for (let item of (this._localAgenda || [])) {
            if (!item || !item.date || !item.title) {
                continue;
            }
            if (!localByDay[item.date]) {
                localByDay[item.date] = [];
            }
            localByDay[item.date].push(item);
        }

        let totalUpcoming = 0;
        for (let i = 0; i < 14; i++) {
            let d = new Date(now.getFullYear(), now.getMonth(), now.getDate() + i);
            let dow = d.getDay();
            let dKey = dateKeyStr(d);
            let isToday = (i === 0);
            let isWeekend = (dow === 0 || dow === 6);
            let dateCls = "fm-agenda-date" + (isToday ? " fm-agenda-today" : (isWeekend ? " fm-agenda-weekend" : ""));
            let dateText = `${SHORT_DAYS[dow]}, ${d.getDate()} ${SHORT_MONTHS[d.getMonth()]}`;

            let locals = localByDay[dKey] || [];
            let eds = this._edsEventsByDay[dKey] || [];
            totalUpcoming += locals.length + eds.length;

            if (locals.length === 0 && eds.length === 0) {
                let row = new St.BoxLayout({ style_class: "fm-agenda-row", y_align: Clutter.ActorAlign.CENTER });
                let dateCol = new St.BoxLayout({ style_class: "fm-agenda-date-col", y_align: Clutter.ActorAlign.CENTER });
                let dotSlot = new St.Bin({ style_class: "fm-agenda-dot-slot", x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER });
                if (isToday) {
                    dotSlot.set_child(new St.Widget({ style_class: "fm-red-dot" }));
                }
                dateCol.add_actor(dotSlot);
                dateCol.add_actor(new St.Label({ text: dateText, style_class: dateCls }));
                row.add_actor(dateCol);
                let emptyLbl = new St.Label({
                    text: isToday ? "Hari ini" : "—",
                    style_class: isToday ? "fm-agenda-today" : "fm-muted",
                    style: "font-size: 8pt;",
                    x_expand: true
                });
                emptyLbl.clutter_text.ellipsize = 3;
                row.add_actor(emptyLbl);
                this._agendaListBox.add_actor(row);
                continue;
            }

            let nowMs = Date.now();
            for (let li of locals) {
                let evDate = parseAgendaDateTime(li.date, li.time);
                let isPast = Boolean(evDate && evDate.getTime() <= nowMs);
                let row = new St.BoxLayout({ style_class: "fm-agenda-row", y_align: Clutter.ActorAlign.CENTER });
                let dateCol = new St.BoxLayout({ style_class: "fm-agenda-date-col", y_align: Clutter.ActorAlign.CENTER });
                let dotSlot = new St.Bin({ style_class: "fm-agenda-dot-slot", x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER });
                if (!isPast) {
                    dotSlot.set_child(new St.Widget({ style_class: "fm-red-dot" }));
                }
                dateCol.add_actor(dotSlot);
                dateCol.add_actor(new St.Label({ text: dateText, style_class: isPast ? "fm-agenda-date fm-agenda-past" : dateCls }));
                row.add_actor(dateCol);
                let lblTxt = (li.time ? `${li.time} · ` : "") + li.title + (isPast ? " — Sudah lewat" : "");
                let sumLbl = new St.Label({
                    text: lblTxt,
                    style_class: isPast ? "fm-agenda-past" : "",
                    style: isPast ? "" : "font-size: 8.5pt; color: #F2F2F2;",
                    x_expand: true
                });
                sumLbl.clutter_text.ellipsize = 3;
                let delBtn = new St.Button({ label: "×", style_class: "fm-agenda-del-btn", reactive: true, can_focus: true });
                delBtn.connect("clicked", () => this._deleteLocalAgendaItem(li.id));
                row.add_actor(sumLbl);
                row.add_actor(this._wrapMiddle(delBtn));
                this._agendaListBox.add_actor(row);
            }

            for (let eTitle of eds) {
                let row = new St.BoxLayout({ style_class: "fm-agenda-row", y_align: Clutter.ActorAlign.CENTER });
                let dateCol = new St.BoxLayout({ style_class: "fm-agenda-date-col", y_align: Clutter.ActorAlign.CENTER });
                let dotSlot = new St.Bin({ style_class: "fm-agenda-dot-slot", x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER });
                dotSlot.set_child(new St.Widget({ style_class: "fm-red-dot" }));
                dateCol.add_actor(dotSlot);
                dateCol.add_actor(new St.Label({ text: dateText, style_class: dateCls }));
                row.add_actor(dateCol);
                let sumLbl = new St.Label({ text: eTitle, style_class: "fm-agenda-today", style: "font-size: 8.5pt;", x_expand: true });
                sumLbl.clutter_text.ellipsize = 3;
                row.add_actor(sumLbl);
                this._agendaListBox.add_actor(row);
            }
        }
        if (this._agendaStatusLabel) {
            this._agendaStatusLabel.set_text(totalUpcoming > 0 ? `${totalUpcoming} agenda` : "Tak ada acara");
        }
    }

    _fetchSystemCalendarEvents() {
        try {
            let now = new Date();
            let startSec = Math.floor(new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() / 1000);
            let endSec = startSec + 14 * 86400;
            Gio.DBus.session.call(
                "org.cinnamon.CalendarServer",
                "/org/cinnamon/CalendarServer",
                "org.cinnamon.CalendarServer",
                "GetEvents",
                new GLib.Variant("(xxb)", [startSec, endSec, false]),
                new GLib.VariantType("(a(sssbxxa{sv}))"),
                Gio.DBusCallFlags.NONE,
                2000,
                null,
                (conn, res) => {
                    try {
                        let [events] = conn.call_finish(res).deep_unpack();
                        let byDay = {};
                        let total = 0;
                        for (let ev of events) {
                            let summary = String(ev[1] || "").trim();
                            let startTs = Number(ev[4] || 0);
                            if (!summary || !startTs) {
                                continue;
                            }
                            let key = dateKeyStr(new Date(startTs * 1000));
                            if (!byDay[key]) {
                                byDay[key] = [];
                            }
                            byDay[key].push(summary);
                            total++;
                        }
                        let edsKey = JSON.stringify(byDay);
                        if (edsKey !== this._lastEdsKey) {
                            this._lastEdsKey = edsKey;
                            this._edsEventsByDay = byDay;
                            if (this._agendaStatusLabel) {
                                this._agendaStatusLabel.set_text(total > 0 ? `${total} acara` : "Tak ada acara");
                            }
                            this._renderAgenda14Days();
                        }
                    } catch (e) {
                        // CalendarServer tidak aktif / tanpa acara
                    }
                }
            );
        } catch (e) {
            // Fallback diam ke "Tak ada acara"
        }
    }

    _bindNotificationTray() {
        try {
            const Extension = imports.ui.extension;
            if (Extension && Extension.Type && Extension.Type.APPLET && Extension.Type.APPLET.roles) {
                Extension.Type.APPLET.roles["notifications"] = this.metadata.uuid;
            }
        } catch (e) {
            // Abaikan bila struktur internal berbeda
        }
        try {
            if (Main.messageTray) {
                this._traySignalId = Main.messageTray.connect("notify-applet-update", (_mtray, notification) => {
                    this._onNotificationAdded(notification);
                });
            }
        } catch (e) {
            global.logError(e);
        }
        try {
            this._notifSettings = new Gio.Settings({ schema_id: "org.cinnamon.desktop.notifications" });
            this._dndSignalId = this._notifSettings.connect("changed::display-notifications", () => {
                this._syncDndUi();
            });
        } catch (e) {
            this._notifSettings = null;
        }
        this._initBannerStack();
    }

    _initBannerStack() {
        if (this._bannerHooked || !Main.messageTray) {
            return;
        }
        try {
            this._origShowNotification = Main.messageTray._showNotification;
            this._bannerHooked = true;
            Main.messageTray._showNotification = () => {
                let queue = Main.messageTray._notificationQueue;
                while (queue && queue.length > 0) {
                    let n = queue.shift();
                    Main.messageTray._notification = null;
                    Main.messageTray._notificationState = 0; // State.HIDDEN
                    if (!n || !n.actor || n._destroyed) {
                        continue;
                    }
                    let dndOn = this._notifSettings && !this._notifSettings.get_boolean("display-notifications");
                    if (dndOn) {
                        this._onNotificationAdded(n);
                    } else {
                        this._pushBanner(n);
                    }
                }
            };
        } catch (e) {
            global.logError(e);
        }
    }

    _pushBanner(notification) {
        if (!notification || !notification.actor || notification._destroyed) {
            return;
        }
        let existing = this._activeBanners.find(b => b.notification === notification);
        if (existing) {
            existing.remainingMs = existing.totalMs;
            if (!existing.hovered) {
                this._startBannerCountdown(existing);
            } else {
                existing.barFill.remove_all_transitions();
                existing.barFill.scale_x = 1.0;
            }
            this._layoutBannerStack();
            return;
        }

        if (notification.actor.get_parent()) {
            notification.actor.unparent();
        }
        notification.actor.remove_style_class_name("notification-applet-padding");
        notification.actor.remove_style_class_name("fm-notif-item-wrap");
        notification.actor.set_style("width: 316px; max-width: 316px; min-width: 0px; background-color: transparent; background-image: none; border: none; box-shadow: none; padding: 0px; margin: 0px;");
        if (notification._table) {
            notification._table.set_style("background-color: transparent; background-image: none; border: none; box-shadow: none; padding: 0px; margin: 0px;");
        }
        if (notification._timeLabel) {
            notification._timeLabel.hide();
        }

        let card = new St.BoxLayout({
            vertical: true,
            style_class: "fm-banner-card",
            reactive: true,
            track_hover: true
        });
        card.set_pivot_point(0.5, 0.0);

        let body = new St.Bin({ style_class: "fm-banner-body", x_align: Clutter.ActorAlign.FILL });
        body.set_child(notification.actor);
        card.add_actor(body);

        let barTrack = new St.Bin({ style_class: "fm-banner-bar-track", x_align: Clutter.ActorAlign.START });
        let barFill = new St.Bin({
            style_class: "fm-banner-bar-fill",
            style: "background-color: #E2231A; border-radius: 999px; width: 316px; height: 3px;"
        });
        barFill.set_pivot_point(0.0, 0.5);
        barFill.scale_x = 1.0;
        barTrack.set_child(barFill);
        card.add_actor(barTrack);

        let durSec = (Main.messageTray && Main.messageTray.notificationDuration) ? Main.messageTray.notificationDuration : 5;
        let durationMs = Math.max(4000, durSec * 1000);

        let entry = {
            notification,
            card,
            body,
            barFill,
            totalMs: durationMs,
            remainingMs: durationMs,
            endTime: Date.now() + durationMs,
            timerId: 0,
            ecoTickId: 0,
            destroyId: 0,
            hovered: false,
            dismissed: false
        };

        card.connect("enter-event", () => {
            if (entry.dismissed) {
                return Clutter.EVENT_PROPAGATE;
            }
            entry.hovered = true;
            this._pauseBannerCountdown(entry);
            return Clutter.EVENT_PROPAGATE;
        });
        card.connect("leave-event", () => {
            if (entry.dismissed) {
                return Clutter.EVENT_PROPAGATE;
            }
            entry.hovered = false;
            this._startBannerCountdown(entry);
            return Clutter.EVENT_PROPAGATE;
        });

        entry.destroyId = notification.connect("destroy", () => {
            entry.destroyId = 0;
            this._dismissBanner(entry, true);
        });

        Main.layoutManager.addChrome(card, { affectsInputRegion: true });
        this._activeBanners.push(entry);
        this._syncNotificationsUI();
        this._layoutBannerStack();
        this._startBannerCountdown(entry);
    }

    _pauseBannerCountdown(entry) {
        if (entry.timerId) {
            GLib.source_remove(entry.timerId);
            entry.timerId = 0;
        }
        if (entry.ecoTickId) {
            GLib.source_remove(entry.ecoTickId);
            entry.ecoTickId = 0;
        }
        entry.remainingMs = Math.max(250, entry.endTime - Date.now());
        entry.barFill.remove_all_transitions();
        entry.barFill.scale_x = Math.max(0.0, Math.min(1.0, entry.remainingMs / entry.totalMs));
    }

    _startBannerCountdown(entry) {
        if (entry.dismissed) {
            return;
        }
        if (entry.timerId) {
            GLib.source_remove(entry.timerId);
            entry.timerId = 0;
        }
        if (entry.ecoTickId) {
            GLib.source_remove(entry.ecoTickId);
            entry.ecoTickId = 0;
        }
        let rem = Math.max(200, entry.remainingMs);
        entry.endTime = Date.now() + rem;
        entry.barFill.remove_all_transitions();
        entry.barFill.scale_x = Math.max(0.0, Math.min(1.0, rem / entry.totalMs));

        if (!this._isEcoActive()) {
            entry.barFill.ease({
                scale_x: 0.0,
                duration: rem,
                mode: Clutter.AnimationMode.LINEAR
            });
        } else {
            entry.ecoTickId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 180, () => {
                if (entry.dismissed || entry.hovered) {
                    entry.ecoTickId = 0;
                    return GLib.SOURCE_REMOVE;
                }
                let left = Math.max(0, entry.endTime - Date.now());
                entry.barFill.scale_x = Math.max(0.0, Math.min(1.0, left / entry.totalMs));
                if (left <= 0) {
                    entry.ecoTickId = 0;
                    return GLib.SOURCE_REMOVE;
                }
                return GLib.SOURCE_CONTINUE;
            });
        }

        entry.timerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, rem, () => {
            entry.timerId = 0;
            this._dismissBanner(entry, false);
            return GLib.SOURCE_REMOVE;
        });
    }

    _dismissBanner(entry, destroyedByUser) {
        if (!entry || entry.dismissed) {
            return;
        }
        entry.dismissed = true;
        if (entry.timerId) {
            GLib.source_remove(entry.timerId);
            entry.timerId = 0;
        }
        if (entry.ecoTickId) {
            GLib.source_remove(entry.ecoTickId);
            entry.ecoTickId = 0;
        }
        if (entry.destroyId && entry.notification) {
            try { entry.notification.disconnect(entry.destroyId); } catch (e) {}
            entry.destroyId = 0;
        }

        let idx = this._activeBanners.indexOf(entry);
        if (idx !== -1) {
            this._activeBanners.splice(idx, 1);
        }

        if (entry.notification && entry.notification.actor && entry.notification.actor.get_parent() === entry.body) {
            entry.body.remove_actor(entry.notification.actor);
        }
        try {
            Main.layoutManager.removeChrome(entry.card);
        } catch (e) {}
        try {
            entry.card.destroy();
        } catch (e) {}

        this._layoutBannerStack();

        if (!destroyedByUser && entry.notification && !entry.notification._destroyed) {
            this._onNotificationAdded(entry.notification);
        } else {
            this._syncNotificationsUI();
        }
    }

    _layoutBannerStack() {
        let n = this._activeBanners.length;
        if (n === 0) {
            return;
        }
        let mon = Main.layoutManager.primaryMonitor;
        if (!mon) {
            return;
        }
        const cardW = 340;
        const xBase = mon.x + mon.width - cardW - 12;
        const topY = mon.y + 38;
        const bottomLimit = mon.y + mon.height - 44;
        const gap = 8;
        const eco = this._isEcoActive();

        let heights = this._activeBanners.map((b) => {
            let [, natH] = b.card.get_preferred_height(cardW);
            return Math.max(72, Math.ceil(natH));
        });

        let totalH = heights.reduce((a, b) => a + b, 0) + gap * (n - 1);
        let placements = new Array(n);

        if (topY + totalH <= bottomLimit) {
            let y = topY;
            for (let i = 0; i < n; i++) {
                placements[i] = { y, scaleX: 1.0, opacity: 255 };
                y += heights[i] + gap;
            }
        } else {
            // Tumpuk dari bawah ke atas; kartu lama teratas menyelip rapi seperti dek kartu agar tidak menabrak dock
            let fullStart = n - 1;
            let usedBottomH = heights[n - 1];
            const minCompressedArea = Math.max(22, (n - 1) * 18);
            while (fullStart > 0) {
                let candidateH = usedBottomH + gap + heights[fullStart - 1];
                let remAbove = fullStart - 1;
                let needAbove = remAbove > 0 ? remAbove * 18 + gap : 0;
                if (topY + needAbove + candidateH <= bottomLimit) {
                    usedBottomH = candidateH;
                    fullStart--;
                } else {
                    break;
                }
            }

            let yBottomStart = bottomLimit - usedBottomH;
            let y = yBottomStart;
            for (let i = fullStart; i < n; i++) {
                placements[i] = { y, scaleX: 1.0, opacity: 255 };
                y += heights[i] + gap;
            }

            let compressedCount = fullStart;
            if (compressedCount > 0) {
                let availAbove = Math.max(24, yBottomStart - topY - gap);
                let step = Math.max(14, Math.min(26, Math.floor(availAbove / compressedCount)));
                for (let i = 0; i < compressedCount; i++) {
                    let depth = compressedCount - i;
                    let sx = Math.max(0.88, 1.0 - depth * 0.03);
                    let op = Math.max(175, 255 - depth * 18);
                    placements[i] = {
                        y: topY + i * step,
                        scaleX: sx,
                        opacity: op
                    };
                }
            }
        }

        for (let i = 0; i < n; i++) {
            let b = this._activeBanners[i];
            let p = placements[i];
            b.card.raise_top();
            if (eco) {
                b.card.set_position(xBase, Math.round(p.y));
                b.card.scale_x = p.scaleX;
                b.card.opacity = p.opacity;
            } else {
                if (b.card.x === 0 && b.card.y === 0) {
                    b.card.set_position(xBase, Math.round(p.y));
                    b.card.opacity = 0;
                }
                b.card.ease({
                    x: xBase,
                    y: Math.round(p.y),
                    scale_x: p.scaleX,
                    opacity: p.opacity,
                    duration: 180,
                    mode: Clutter.AnimationMode.EASE_OUT_QUAD
                });
            }
        }
    }

    on_applet_added_to_panel() {
        try {
            const Extension = imports.ui.extension;
            if (Extension && Extension.Type && Extension.Type.APPLET && Extension.Type.APPLET.roles) {
                Extension.Type.APPLET.roles["notifications"] = this.metadata.uuid;
            }
        } catch (e) {}
    }

    _onNotificationAdded(notification) {
        if (!notification || !notification.actor) {
            return;
        }
        // Pengingat berulang tiap 1 jam bersifat sementara (ephemeral), tidak disimpan di daftar notifikasi
        let nTitle = String(notification.title || "");
        if (nTitle.startsWith("Pengingat Berkala")) {
            return;
        }
        if (notification.actor.get_parent()) {
            notification.actor.unparent();
        }
        let existingIdx = this._notifications.indexOf(notification);
        if (existingIdx !== -1) {
            if (notification._destroyed) {
                this._notifications.splice(existingIdx, 1);
            } else {
                notification._inNotificationBin = true;
                notification.actor.add_style_class_name("notification-applet-padding");
                notification.actor.add_style_class_name("fm-notif-item-wrap");
                notification.actor.set_style("width: 432px; max-width: 432px; min-width: 0px; margin: 0px; background-color: #161618; background-image: none; border: 1px solid #2A2A2D; border-radius: 12px; padding: 10px 12px; box-shadow: none;");
                if (notification._table) {
                    notification._table.set_style("background-color: transparent; background-image: none; border: none; box-shadow: none; padding: 0px; margin: 0px;");
                }
                if (this._notifBin) {
                    this._notifBin.insert_child_at_index(notification.actor, 0);
                }
                if (notification._timeLabel) {
                    notification._timeLabel.show();
                }
            }
            this._syncNotificationsUI();
            return;
        }
        if (notification._destroyed) {
            return;
        }

        notification._inNotificationBin = true;
        this._notifications.push(notification);
        notification.actor._parent_container = this._notifBin || null;
        notification.actor.add_style_class_name("notification-applet-padding");
        notification.actor.add_style_class_name("fm-notif-item-wrap");
        notification.actor.set_style("width: 432px; max-width: 432px; min-width: 0px; margin: 0px; background-color: #161618; background-image: none; border: 1px solid #2A2A2D; border-radius: 12px; padding: 10px 12px; box-shadow: none;");
        if (notification._table) {
            notification._table.set_style("background-color: transparent; background-image: none; border: none; box-shadow: none; padding: 0px; margin: 0px;");
        }

        if (this._notifBin) {
            this._notifBin.insert_child_at_index(notification.actor, 0);
        }
        if (notification._timeLabel) {
            notification._timeLabel.show();
        }
        notification.connect("scrolling-changed", (_n, scrolling) => {
            this.menu.passEvents = scrolling;
        });
        notification.connect("destroy", () => {
            let idx = this._notifications.indexOf(notification);
            if (idx !== -1) {
                this._notifications.splice(idx, 1);
            }
            this._syncNotificationsUI();
        });

        this._syncNotificationsUI();
    }

    _buildNotificationsPage() {
        let page = new St.BoxLayout({ vertical: true, style_class: "fm-page-col" });

        // Header jumlah + tombol Bersihkan semua
        let hdr = new St.BoxLayout({ style_class: "fm-notif-header", y_align: Clutter.ActorAlign.CENTER });
        this._notifCountLabel = new St.Label({
            text: "Pemberitahuan",
            style_class: "fm-notif-count-label",
            x_expand: true
        });
        this._clearNotifBtn = this._makePillBtn("Bersihkan semua", "", () => this._clearAllNotifications());
        this._clearNotifBtnWrap = this._wrapMiddle(this._clearNotifBtn);
        this._clearNotifBtnWrap.visible = false;
        hdr.add_actor(this._notifCountLabel);
        hdr.add_actor(this._clearNotifBtnWrap);
        page.add_actor(hdr);

        // Sakelar Jangan Ganggu (org.cinnamon.desktop.notifications -> display-notifications)
        let dndRow = new St.BoxLayout({ style_class: "fm-notif-dnd-row", y_align: Clutter.ActorAlign.CENTER });
        let dndInfo = new St.BoxLayout({ vertical: true, x_expand: true });
        dndInfo.add_actor(new St.Label({ text: "Jangan ganggu", style: "font-weight: 600; font-size: 9.5pt;" }));
        dndInfo.add_actor(new St.Label({ text: "Senyapkan banner notifikasi baru", style_class: "fm-muted", style: "font-size: 8pt;" }));
        this._dndBtn = new St.Button({ style_class: "fm-dnd-pill", reactive: true, can_focus: true });
        this._dndBtn.set_child(new St.Label({ text: "Mati", x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER }));
        this._dndBtn.connect("clicked", () => this._toggleDnd());
        dndRow.add_actor(dndInfo);
        dndRow.add_actor(this._wrapMiddle(this._dndBtn));
        page.add_actor(dndRow);

        // Daftar Notifikasi (scroll) + Keadaan Kosong
        this._notifScroll = new St.ScrollView({ style_class: "fm-notif-scroll", x_fill: true, y_fill: true, y_expand: true });
        this._notifScroll.set_policy(St.PolicyType.NEVER, St.PolicyType.AUTOMATIC);
        this._notifScroll.set_clip_to_allocation(true);
        let vscroll = this._notifScroll.get_vscroll_bar();
        if (vscroll) {
            vscroll.connect("scroll-start", () => { this.menu.passEvents = true; });
            vscroll.connect("scroll-stop", () => { this.menu.passEvents = false; });
        }
        this._notifBin = new St.BoxLayout({ vertical: true, style_class: "fm-notif-bin" });
        this._notifScroll.add_actor(this._notifBin);
        page.add_actor(this._notifScroll);

        // Pindahkan notifikasi yang masuk sebelum popup pertama kali dibangun
        for (let i = this._notifications.length - 1; i >= 0; i--) {
            let n = this._notifications[i];
            if (n && n.actor && !n._destroyed) {
                if (n.actor.get_parent()) {
                    n.actor.unparent();
                }
                n.actor._parent_container = this._notifBin;
                n.actor.add_style_class_name("notification-applet-padding");
                n.actor.add_style_class_name("fm-notif-item-wrap");
                n.actor.set_style("width: 432px; max-width: 432px; min-width: 0px; margin: 0px; background-color: #161618; background-image: none; border: 1px solid #2A2A2D; border-radius: 12px; padding: 10px 12px; box-shadow: none;");
                if (n._table) {
                    n._table.set_style("background-color: transparent; background-image: none; border: none; box-shadow: none; padding: 0px; margin: 0px;");
                }
                this._notifBin.add_actor(n.actor);
            }
        }

        this._notifEmptyBox = new St.Bin({
            style_class: "fm-notif-empty",
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER,
            y_expand: true
        });
        let notifEmptyInner = new St.BoxLayout({ vertical: true, style: "spacing: 8px;" });
        notifEmptyInner.add_actor(new St.Icon({
            icon_name: "preferences-system-notifications-symbolic",
            icon_type: St.IconType.SYMBOLIC,
            icon_size: 28,
            style_class: "fm-muted",
            x_align: Clutter.ActorAlign.CENTER
        }));
        notifEmptyInner.add_actor(new St.Label({
            text: "Tidak ada pemberitahuan",
            style_class: "fm-muted",
            x_align: Clutter.ActorAlign.CENTER
        }));
        this._notifEmptyBox.set_child(notifEmptyInner);
        page.add_actor(this._notifEmptyBox);

        // Tautan Pengaturan Pemberitahuan
        let footer = new St.BoxLayout({ x_align: Clutter.ActorAlign.END });
        let settingsBtn = new St.Button({ label: "Pengaturan Pemberitahuan", style_class: "fm-link-btn", reactive: true, can_focus: true });
        settingsBtn.connect("clicked", () => {
            this.menu.close();
            Util.spawnCommandLine("cinnamon-settings notifications");
        });
        footer.add_actor(settingsBtn);
        page.add_actor(footer);

        this._syncDndUi();
        this._syncNotificationsUI();
        return page;
    }

    _syncDndUi() {
        if (!this._dndBtn || !this._notifSettings) {
            return;
        }
        let dndOn = !this._notifSettings.get_boolean("display-notifications");
        let lbl = this._dndBtn.get_child();
        if (lbl && typeof lbl.set_text === "function") {
            lbl.set_text(dndOn ? "Aktif" : "Mati");
        } else {
            this._dndBtn.set_label(dndOn ? "Aktif" : "Mati");
        }
        if (dndOn) {
            this._dndBtn.add_style_class_name("fm-dnd-pill-on");
        } else {
            this._dndBtn.remove_style_class_name("fm-dnd-pill-on");
        }
    }

    _toggleDnd() {
        if (!this._notifSettings) {
            return;
        }
        let cur = this._notifSettings.get_boolean("display-notifications");
        this._notifSettings.set_boolean("display-notifications", !cur);
        this._syncDndUi();
    }

    _syncNotificationsUI() {
        let badgeCount = this._notifications.filter(n => n && !n._destroyed).length;
        this._setNotificationCount(badgeCount);
        if (!this._notifCountLabel) {
            return;
        }
        let listCount = this._notifBin
            ? this._notifications.filter(n => n && !n._destroyed && n.actor && n.actor.get_parent() === this._notifBin).length
            : badgeCount;
        this._notifCountLabel.set_text(listCount === 0 ? "Pemberitahuan" : `${listCount} pemberitahuan`);
        if (this._clearNotifBtnWrap) {
            this._clearNotifBtnWrap.visible = (listCount > 0);
        }
        this._notifScroll.visible = (listCount > 0);
        this._notifEmptyBox.visible = (listCount === 0);
        this._notifBin.queue_relayout();
    }

    _refreshNotificationTimestamps() {
        let now = new Date();
        for (let n of this._notifications) {
            if (n && n._timeLabel && n._timestamp) {
                try {
                    n._timeLabel.clutter_text.set_text(formatRelativeTimeId(n._timestamp, now));
                } catch (e) {
                    // Abaikan bila struktur internal notifikasi berbeda
                }
            }
        }
    }

    _clearAllNotifications() {
        for (let i = this._notifications.length - 1; i >= 0; i--) {
            let n = this._notifications[i];
            if (n) {
                if (this._notifBin && n.actor && n.actor.get_parent() === this._notifBin) {
                    this._notifBin.remove_actor(n.actor);
                }
                n.destroy(NotificationDestroyedReason.DISMISSED);
            }
        }
        this._notifications = [];
        this._syncNotificationsUI();
    }

    // =========================================================================
    // Halaman 2: Media Putar (MPRIS D-Bus + Lirik ~/.cache/flowmint/now.json)
    // =========================================================================
    _buildMediaPage() {
        let page = new St.BoxLayout({ vertical: true, style_class: "fm-page-col" });

        this._playerPillsScroll = new St.ScrollView({ style_class: "fm-player-pills-scroll", visible: false });
        this._playerPillsScroll.set_policy(St.PolicyType.AUTOMATIC, St.PolicyType.NEVER);
        this._playerPillsScroll.set_clip_to_allocation(true);
        this._playerPillsBox = new St.BoxLayout({ style_class: "fm-player-pills" });
        this._playerPillsScroll.add_actor(this._playerPillsBox);
        page.add_actor(this._playerPillsScroll);

        this._mediaCard = new St.BoxLayout({ vertical: true, style_class: "fm-media-card", visible: false });

        let topRow = new St.BoxLayout({ style_class: "fm-media-top", y_align: Clutter.ActorAlign.CENTER });
        this._mediaArtBox = new St.Bin({ style_class: "fm-media-art-box", x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER });
        this._mediaArtIcon = new St.Icon({ icon_name: "audio-x-generic-symbolic", icon_type: St.IconType.SYMBOLIC, icon_size: 32, style_class: "fm-muted" });
        this._mediaArtBox.set_child(this._mediaArtIcon);

        let metaCol = new St.BoxLayout({ vertical: true, style_class: "fm-media-meta", x_expand: true });
        this._mediaTitleLabel = new St.Label({ text: "—", style_class: "fm-media-title" });
        this._mediaTitleLabel.clutter_text.ellipsize = 3; // Pango.EllipsizeMode.END
        this._mediaTitleLabel.clutter_text.single_line_mode = true;
        this._mediaArtistLabel = new St.Label({ text: "—", style_class: "fm-media-artist" });
        this._mediaArtistLabel.clutter_text.ellipsize = 3;
        this._mediaArtistLabel.clutter_text.single_line_mode = true;
        this._mediaLyricLabel = new St.Label({ text: "♪", style_class: "fm-media-lyric fm-muted" });
        this._mediaLyricLabel.clutter_text.ellipsize = 3;
        this._mediaLyricLabel.clutter_text.single_line_mode = true;
        metaCol.add_actor(this._mediaTitleLabel);
        metaCol.add_actor(this._mediaArtistLabel);
        metaCol.add_actor(this._mediaLyricLabel);

        topRow.add_actor(this._mediaArtBox);
        topRow.add_actor(metaCol);
        this._mediaCard.add_actor(topRow);

        // Bilah progres (geser bila Slider tersedia)
        if (Slider && Slider.Slider) {
            this._mediaSlider = new Slider.Slider(0);
            this._mediaSlider.connect("drag-begin", () => { this._mediaDragging = true; });
            this._mediaSlider.connect("drag-end", () => {
                this._mediaDragging = false;
                this._seekMediaFraction(this._mediaSlider.value);
            });
            this._mediaSlider.connect("value-changed", (_s, val) => {
                if (!this._mediaDragging && this._mediaState && this._mediaState.lengthUsec > 0) {
                    let curSec = Math.floor((val * this._mediaState.lengthUsec) / 1000000);
                    this._mediaPosLabel.set_text(formatMediaTime(curSec));
                }
            });
            this._mediaCard.add_actor(this._mediaSlider.actor);
        } else {
            this._mediaSlider = null;
        }

        let timeRow = new St.BoxLayout({ style_class: "fm-media-time-row" });
        this._mediaPosLabel = new St.Label({ text: "0:00", x_expand: true });
        this._mediaDurLabel = new St.Label({ text: "0:00" });
        timeRow.add_actor(this._mediaPosLabel);
        timeRow.add_actor(this._mediaDurLabel);
        this._mediaCard.add_actor(timeRow);

        // Tombol kontrol: Sebelumnya, Putar/Jeda, Berikutnya
        let ctrls = new St.BoxLayout({ style_class: "fm-media-controls", x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER });

        let prevBtn = new St.Button({ style_class: "fm-media-ctrl-btn", reactive: true, can_focus: true });
        prevBtn.set_child(new St.Icon({ icon_name: "media-skip-backward-symbolic", icon_type: St.IconType.SYMBOLIC, icon_size: 16 }));
        prevBtn.connect("clicked", () => this._callPlayerMethod("Previous"));

        this._playPauseBtn = new St.Button({ style_class: "fm-media-play-btn", reactive: true, can_focus: true });
        this._playPauseIcon = new St.Icon({ icon_name: "media-playback-start-symbolic", icon_type: St.IconType.SYMBOLIC, icon_size: 18 });
        this._playPauseBtn.set_child(this._playPauseIcon);
        this._playPauseBtn.connect("clicked", () => this._callPlayerMethod("PlayPause"));

        let nextBtn = new St.Button({ style_class: "fm-media-ctrl-btn", reactive: true, can_focus: true });
        nextBtn.set_child(new St.Icon({ icon_name: "media-skip-forward-symbolic", icon_type: St.IconType.SYMBOLIC, icon_size: 16 }));
        nextBtn.connect("clicked", () => this._callPlayerMethod("Next"));

        ctrls.add_actor(prevBtn);
        ctrls.add_actor(this._playPauseBtn);
        ctrls.add_actor(nextBtn);
        this._mediaCard.add_actor(ctrls);

        this._mediaEmptyBox = new St.Bin({
            style_class: "fm-media-empty",
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER,
            y_expand: true
        });
        let mediaEmptyInner = new St.BoxLayout({ vertical: true, style: "spacing: 8px;" });
        mediaEmptyInner.add_actor(new St.Icon({ icon_name: "audio-x-generic-symbolic", icon_type: St.IconType.SYMBOLIC, icon_size: 28, style_class: "fm-muted", x_align: Clutter.ActorAlign.CENTER }));
        mediaEmptyInner.add_actor(new St.Label({ text: "Tidak ada media yang diputar", style_class: "fm-muted", x_align: Clutter.ActorAlign.CENTER }));
        this._mediaEmptyBox.set_child(mediaEmptyInner);

        page.add_actor(this._mediaCard);
        page.add_actor(this._mediaEmptyBox);

        this._initMediaListeners();
        this._initLyricMonitor();
        this._discoverMprisPlayers();
        return page;
    }

    _initMediaListeners() {
        try {
            this._dbusNameSubId = Gio.DBus.session.signal_subscribe(
                "org.freedesktop.DBus",
                "org.freedesktop.DBus",
                "NameOwnerChanged",
                "/org/freedesktop/DBus",
                null,
                Gio.DBusCallFlags.NONE,
                (_conn, _sender, _path, _iface, _signal, params) => {
                    try {
                        let [name] = params.deep_unpack();
                        if (name && name.startsWith("org.mpris.MediaPlayer2.")) {
                            this._discoverMprisPlayers();
                        }
                    } catch (e) {
                        // Abaikan
                    }
                }
            );
            this._dbusPropSubId = Gio.DBus.session.signal_subscribe(
                null,
                "org.freedesktop.DBus.Properties",
                "PropertiesChanged",
                "/org/mpris/MediaPlayer2",
                "org.mpris.MediaPlayer2.Player",
                Gio.DBusCallFlags.NONE,
                (_conn, sender) => {
                    if (this._selectedPlayer) {
                        this._refreshMediaProperties(this._selectedPlayer);
                    } else if (sender) {
                        this._discoverMprisPlayers();
                    }
                }
            );
        } catch (e) {
            global.logError(e);
        }
    }

    _discoverMprisPlayers() {
        try {
            Gio.DBus.session.call(
                "org.freedesktop.DBus",
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus",
                "ListNames",
                null,
                new GLib.VariantType("(as)"),
                Gio.DBusCallFlags.NONE,
                2000,
                null,
                (conn, res) => {
                    try {
                        let [names] = conn.call_finish(res).deep_unpack();
                        this._mprisPlayers = names.filter(n => n.startsWith("org.mpris.MediaPlayer2."));
                        if (this._mprisPlayers.length === 0) {
                            this._selectedPlayer = null;
                            this._mediaState = null;
                            this._renderMediaState();
                            return;
                        }
                        if (!this._selectedPlayer || this._mprisPlayers.indexOf(this._selectedPlayer) === -1) {
                            this._selectedPlayer = this._mprisPlayers[0];
                        }
                        this._renderPlayerPills();
                        this._refreshMediaProperties(this._selectedPlayer);
                    } catch (e) {
                        // Abaikan
                    }
                }
            );
        } catch (e) {
            // Abaikan
        }
    }

    _renderPlayerPills() {
        if (!this._playerPillsBox) {
            return;
        }
        this._playerPillsBox.destroy_all_children();
        let showPills = (this._mprisPlayers.length > 1);
        if (this._playerPillsScroll) {
            this._playerPillsScroll.visible = showPills;
            this._playerPillsScroll.set_policy(
                this._mprisPlayers.length > 3 ? St.PolicyType.AUTOMATIC : St.PolicyType.NEVER,
                St.PolicyType.NEVER
            );
        }
        this._playerPillsBox.visible = showPills;
        if (!showPills) {
            return;
        }
        for (let bus of this._mprisPlayers) {
            let pill = new St.Button({
                label: friendlyPlayerName(bus),
                style_class: "fm-player-pill" + (bus === this._selectedPlayer ? " fm-player-pill-active" : ""),
                reactive: true,
                can_focus: true
            });
            pill.connect("clicked", () => {
                this._selectedPlayer = bus;
                this._renderPlayerPills();
                this._refreshMediaProperties(bus);
            });
            this._playerPillsBox.add_actor(pill);
        }
    }

    _refreshMediaProperties(busName) {
        if (!busName) {
            return;
        }
        try {
            Gio.DBus.session.call(
                busName,
                "/org/mpris/MediaPlayer2",
                "org.freedesktop.DBus.Properties",
                "GetAll",
                new GLib.Variant("(s)", ["org.mpris.MediaPlayer2.Player"]),
                new GLib.VariantType("(a{sv})"),
                Gio.DBusCallFlags.NONE,
                2000,
                null,
                (conn, res) => {
                    try {
                        let [props] = conn.call_finish(res).deep_unpack();
                        let meta = props.Metadata ? props.Metadata.deep_unpack() : {};
                        let unpack = (v) => (v && typeof v.deep_unpack === "function") ? v.deep_unpack() : v;

                        let title = unpack(meta["xesam:title"]) || "Tanpa Judul";
                        let artists = unpack(meta["xesam:artist"]);
                        let artist = Array.isArray(artists) ? artists.join(", ") : String(artists || "");
                        let artUrl = String(unpack(meta["mpris:artUrl"]) || "");
                        let trackId = String(unpack(meta["mpris:trackid"]) || "");
                        let lengthUsec = Number(unpack(meta["mpris:length"]) || 0);
                        let posUsec = Number(props.Position ? props.Position.deep_unpack() : 0);
                        let status = String(props.PlaybackStatus ? props.PlaybackStatus.deep_unpack() : "Stopped");

                        this._mediaState = { status, title, artist, artUrl, trackId, lengthUsec, posUsec };
                        this._renderMediaState();
                        this._updateMediaProgressTimer();
                    } catch (e) {
                        // Pemutar kemungkinan sudah tertutup
                    }
                }
            );
        } catch (e) {
            // Abaikan
        }
    }

    _queryMediaPosition() {
        if (!this._selectedPlayer || this._mediaDragging) {
            return;
        }
        try {
            Gio.DBus.session.call(
                this._selectedPlayer,
                "/org/mpris/MediaPlayer2",
                "org.freedesktop.DBus.Properties",
                "Get",
                new GLib.Variant("(ss)", ["org.mpris.MediaPlayer2.Player", "Position"]),
                new GLib.VariantType("(v)"),
                Gio.DBusCallFlags.NONE,
                1500,
                null,
                (conn, res) => {
                    try {
                        let [val] = conn.call_finish(res).deep_unpack();
                        let posUsec = Number(typeof val.deep_unpack === "function" ? val.deep_unpack() : val) || 0;
                        if (this._mediaState) {
                            this._mediaState.posUsec = posUsec;
                            this._renderMediaPositionOnly();
                        }
                    } catch (e) {
                        // Abaikan
                    }
                }
            );
        } catch (e) {
            // Abaikan
        }
    }

    _updateMediaProgressTimer() {
        let shouldRun = Boolean(this.menu && this.menu.isOpen && this._activePage === "media" && this._selectedPlayer);
        if (shouldRun && !this._mediaProgressTimerId) {
            this._queryMediaPosition();
            this._mediaProgressTimerId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 1, () => {
                if (!this.menu.isOpen || this._activePage !== "media" || !this._selectedPlayer) {
                    this._mediaProgressTimerId = 0;
                    return GLib.SOURCE_REMOVE;
                }
                this._queryMediaPosition();
                return GLib.SOURCE_CONTINUE;
            });
        } else if (!shouldRun && this._mediaProgressTimerId) {
            GLib.source_remove(this._mediaProgressTimerId);
            this._mediaProgressTimerId = 0;
        }
    }

    _renderMediaPositionOnly() {
        if (!this._mediaState) {
            return;
        }
        let len = this._mediaState.lengthUsec || 0;
        let pos = this._mediaState.posUsec || 0;
        this._mediaPosLabel.set_text(formatMediaTime(pos / 1000000));
        this._mediaDurLabel.set_text(len > 0 ? formatMediaTime(len / 1000000) : "0:00");
        if (this._mediaSlider && !this._mediaDragging) {
            this._mediaSlider.setValue(len > 0 ? Math.max(0, Math.min(1, pos / len)) : 0);
        }
    }

    _renderMediaState() {
        if (!this._mediaCard || !this._mediaEmptyBox) {
            return;
        }
        let st = this._mediaState;
        let hasMedia = Boolean(st && this._selectedPlayer);
        this._mediaCard.visible = hasMedia;
        this._mediaEmptyBox.visible = !hasMedia;
        if (!hasMedia) {
            this._renderPlayerPills();
            return;
        }

        this._mediaTitleLabel.set_text(st.title || "Tanpa Judul");
        this._mediaArtistLabel.set_text(st.artist || friendlyPlayerName(this._selectedPlayer));
        this._playPauseIcon.set_icon_name(
            st.status === "Playing" ? "media-playback-pause-symbolic" : "media-playback-start-symbolic"
        );

        // Sampul album lokal (file://) atau ikon musik bawaan
        if (st.artUrl && st.artUrl.startsWith("file://")) {
            let filePath = st.artUrl.replace(/^file:\/\//, "");
            try {
                let gfile = Gio.File.new_for_path(decodeURIComponent(filePath));
                this._mediaArtBox.set_child(new St.Icon({
                    gicon: new Gio.FileIcon({ file: gfile }),
                    icon_size: 84
                }));
            } catch (e) {
                this._mediaArtBox.set_child(this._mediaArtIcon);
            }
        } else {
            this._mediaArtBox.set_child(this._mediaArtIcon);
        }

        this._renderMediaPositionOnly();
        this._readLyricsFile();
    }

    _seekMediaFraction(frac) {
        if (!this._selectedPlayer || !this._mediaState || !(this._mediaState.lengthUsec > 0)) {
            return;
        }
        let targetUsec = Math.floor(Math.max(0, Math.min(1, frac)) * this._mediaState.lengthUsec);
        let trackPath = this._mediaState.trackId || "/org/mpris/MediaPlayer2/TrackList/NoTrack";
        try {
            Gio.DBus.session.call(
                this._selectedPlayer,
                "/org/mpris/MediaPlayer2",
                "org.mpris.MediaPlayer2.Player",
                "SetPosition",
                new GLib.Variant("(ox)", [trackPath, targetUsec]),
                null,
                Gio.DBusCallFlags.NONE,
                1500,
                null,
                null
            );
            this._mediaState.posUsec = targetUsec;
            this._renderMediaPositionOnly();
        } catch (e) {
            // Abaikan
        }
    }

    _callPlayerMethod(method) {
        if (!this._selectedPlayer) {
            return;
        }
        try {
            Gio.DBus.session.call(
                this._selectedPlayer,
                "/org/mpris/MediaPlayer2",
                "org.mpris.MediaPlayer2.Player",
                method,
                null,
                null,
                Gio.DBusCallFlags.NONE,
                1500,
                null,
                () => this._refreshMediaProperties(this._selectedPlayer)
            );
        } catch (e) {
            // Abaikan
        }
    }

    _initLyricMonitor() {
        let nowPath = GLib.get_home_dir() + "/.cache/flowmint/now.json";
        try {
            let file = Gio.File.new_for_path(nowPath);
            this._lyricMonitor = file.monitor_file(Gio.FileMonitorFlags.NONE, null);
            this._lyricMonId = this._lyricMonitor.connect("changed", (_mon, _f, _o, evType) => {
                if (evType === Gio.FileMonitorEvent.CHANGED || evType === Gio.FileMonitorEvent.CREATED || evType === Gio.FileMonitorEvent.CHANGES_DONE_HINT) {
                    this._readLyricsFile();
                }
            });
        } catch (e) {
            this._lyricMonitor = null;
        }
        this._readLyricsFile();
    }

    _readLyricsFile() {
        if (!this._mediaLyricLabel) {
            return;
        }
        let nowPath = GLib.get_home_dir() + "/.cache/flowmint/now.json";
        try {
            let [ok, bytes] = GLib.file_get_contents(nowPath);
            if (ok) {
                let raw = (typeof imports.byteArray !== "undefined") ? imports.byteArray.toString(bytes) : String(bytes);
                let parsed = parseLyricsNowJson(raw);
                this._mediaLyricLabel.set_text(parsed.text);
                this._mediaLyricLabel.remove_style_class_name("fm-media-lyric-ar");
                this._mediaLyricLabel.remove_style_class_name("fm-media-lyric-cjk");
                if (parsed.muted) {
                    this._mediaLyricLabel.add_style_class_name("fm-muted");
                } else {
                    this._mediaLyricLabel.remove_style_class_name("fm-muted");
                    let scr = detectLyricScript(parsed.text);
                    if (scr === "arabic") {
                        this._mediaLyricLabel.add_style_class_name("fm-media-lyric-ar");
                    } else if (scr === "cjk") {
                        this._mediaLyricLabel.add_style_class_name("fm-media-lyric-cjk");
                    }
                }
                return;
            }
        } catch (e) {
            // File belum ada
        }
        this._mediaLyricLabel.set_text("♪");
        this._mediaLyricLabel.add_style_class_name("fm-muted");
    }

    _onSettingsChanged() {
        this._applyFontSizes();
        this._updateClockText();
        if (this._popupBuilt) {
            this._renderCalendarGrid();
            this._renderAgenda14Days();
        }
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
        if (this._minuteTimerId) {
            GLib.source_remove(this._minuteTimerId);
            this._minuteTimerId = 0;
        }
        if (this._mediaProgressTimerId) {
            GLib.source_remove(this._mediaProgressTimerId);
            this._mediaProgressTimerId = 0;
        }
        if (this._dbusNameSubId) {
            try { Gio.DBus.session.signal_unsubscribe(this._dbusNameSubId); } catch (e) {}
            this._dbusNameSubId = 0;
        }
        if (this._dbusPropSubId) {
            try { Gio.DBus.session.signal_unsubscribe(this._dbusPropSubId); } catch (e) {}
            this._dbusPropSubId = 0;
        }
        if (this._lyricMonitor) {
            try {
                if (this._lyricMonId) {
                    this._lyricMonitor.disconnect(this._lyricMonId);
                }
                this._lyricMonitor.cancel();
            } catch (e) {}
            this._lyricMonitor = null;
            this._lyricMonId = 0;
        }
        if (this._ecoMonitor) {
            try {
                if (this._ecoMonId) {
                    this._ecoMonitor.disconnect(this._ecoMonId);
                }
                this._ecoMonitor.cancel();
            } catch (e) {}
            this._ecoMonitor = null;
            this._ecoMonId = 0;
        }
        if (this._bannerHooked && Main.messageTray && this._origShowNotification) {
            Main.messageTray._showNotification = this._origShowNotification;
            this._origShowNotification = null;
            this._bannerHooked = false;
        }
        if (this._activeBanners && this._activeBanners.length > 0) {
            for (let b of this._activeBanners.slice()) {
                this._dismissBanner(b, true);
            }
            this._activeBanners = [];
        }
        if (this._traySignalId && Main.messageTray) {
            try {
                Main.messageTray.disconnect(this._traySignalId);
            } catch (e) {
                // Abaikan
            }
            this._traySignalId = 0;
        }
        if (this._dndSignalId && this._notifSettings) {
            try {
                this._notifSettings.disconnect(this._dndSignalId);
            } catch (e) {
                // Abaikan
            }
            this._dndSignalId = 0;
        }
        if (this._upClient && this._upSignalId) {
            try {
                this._upClient.disconnect(this._upSignalId);
            } catch (e) {
                // Abaikan bila sinyal sudah terlepas
            }
            this._upSignalId = 0;
        }
        if (this._powerMenu) {
            this._powerMenu.destroy();
            this._powerMenu = null;
        }
        this.settings.finalize();
    }
}

function main(metadata, orientation, panel_height, instance_id) {
    return new FlowMintClockHubApplet(metadata, orientation, panel_height, instance_id);
}

/* SPDX-License-Identifier: GPL-3.0-or-later */
/* FlowMint 5s Notification Countdown — strict 5-second auto-dismiss for all notifications (including critical/hovered) so queue never stalls */

const GLib = imports.gi.GLib;
const MessageTray = imports.ui.messageTray;
const St = imports.gi.St;
const Tweener = imports.ui.tweener;

const TIMEOUT_MS = 5000;
const TIMEOUT_SEC = 5.0;

let origUpdateShowing = null;
let origHideNotification = null;
let origShowCompleted = null;
let origNotificationTimeout = null;
let _hardTimerId = 0;

function _clearHardTimer() {
    if (_hardTimerId > 0) {
        GLib.source_remove(_hardTimerId);
        _hardTimerId = 0;
    }
}

function _cleanupBar(notif) {
    if (!notif || !notif._fmBar) return;
    const bar = notif._fmBar;
    notif._fmBar = null;
    try {
        Tweener.removeTweens(bar);
        bar.destroy();
    } catch (_e) {}
}

function _attachCountdownBar(tray) {
    const notif = tray._notification;
    if (!notif || !notif._bannerBox) return;
    _cleanupBar(notif);
    const bar = new St.Widget({
        style: "background-color: #E2231A; height: 3px; border-radius: 2px; margin-top: 6px;",
        x_expand: false
    });
    notif._bannerBox.add_actor(bar);
    notif._fmBar = bar;
    const actorW = (notif.actor && notif.actor.width > 40) ? notif.actor.width - 36 : 260;
    bar.set_width(actorW);
    Tweener.addTween(bar, {
        width: 0,
        time: TIMEOUT_SEC,
        transition: "linear"
    });
}

function _forceDismissCurrent(tray) {
    _clearHardTimer();
    if (!tray || !tray._notification) return;
    tray._updateNotificationTimeout(0);
    // Lower CRITICAL urgency on expire so Cinnamon _updateState() sees notificationExpired === true
    if (tray._notification.urgency === MessageTray.Urgency.CRITICAL) {
        tray._notification.urgency = MessageTray.Urgency.NORMAL;
    }
    if (tray._notificationState === MessageTray.State.SHOWN) {
        tray._hideNotification();
    } else if (tray._notificationState === MessageTray.State.SHOWING) {
        tray._notificationRemoved = true;
        tray._updateState();
    }
}

function _scheduleHardDismiss(tray) {
    _clearHardTimer();
    const targetNotif = tray._notification;
    if (!targetNotif) return;
    _hardTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, TIMEOUT_MS, () => {
        _hardTimerId = 0;
        if (tray._notification === targetNotif) {
            _forceDismissCurrent(tray);
        }
        return GLib.SOURCE_REMOVE;
    });
}

function enable() {
    const proto = MessageTray.MessageTray.prototype;

    if (!origUpdateShowing) {
        origUpdateShowing = proto._updateShowingNotification;
        proto._updateShowingNotification = function () {
            _attachCountdownBar(this);
            _scheduleHardDismiss(this);
            origUpdateShowing.apply(this, arguments);
        };
    }

    if (!origShowCompleted) {
        origShowCompleted = proto._showNotificationCompleted;
        proto._showNotificationCompleted = function () {
            this._updateNotificationTimeout(0);
            this._updateNotificationTimeout(TIMEOUT_MS);
        };
    }

    if (!origNotificationTimeout) {
        origNotificationTimeout = proto._notificationTimeout;
        proto._notificationTimeout = function () {
            // Always expire immediately after 5s regardless of mouse movement, hover, or CRITICAL urgency
            _forceDismissCurrent(this);
            return false;
        };
    }

    if (!origHideNotification) {
        origHideNotification = proto._hideNotification;
        proto._hideNotification = function () {
            _clearHardTimer();
            if (this._notification) {
                _cleanupBar(this._notification);
            }
            origHideNotification.apply(this, arguments);
        };
    }
}

function disable() {
    _clearHardTimer();
    const proto = MessageTray.MessageTray.prototype;
    if (origUpdateShowing) {
        proto._updateShowingNotification = origUpdateShowing;
        origUpdateShowing = null;
    }
    if (origShowCompleted) {
        proto._showNotificationCompleted = origShowCompleted;
        origShowCompleted = null;
    }
    if (origNotificationTimeout) {
        proto._notificationTimeout = origNotificationTimeout;
        origNotificationTimeout = null;
    }
    if (origHideNotification) {
        proto._hideNotification = origHideNotification;
        origHideNotification = null;
    }
}

function init() {}

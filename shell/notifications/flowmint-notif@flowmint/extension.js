/* SPDX-License-Identifier: GPL-3.0-or-later */
/* FlowMint 5s Notification Countdown — attaches progress bar safely inside Notification._bannerBox (St.BoxLayout), NOT Notification.actor (St.Button/St.Bin) */

const MessageTray = imports.ui.messageTray;
const St = imports.gi.St;
const Tweener = imports.ui.tweener;

let origShowCompleted = null;
let origShowNotification = null;

function _cleanupBar(notif) {
    if (!notif || !notif._fmBar) return;
    const bar = notif._fmBar;
    notif._fmBar = null;
    try {
        Tweener.removeTweens(bar);
        bar.destroy();
    } catch (_e) {}
}

function enable() {
    const proto = MessageTray.MessageTray.prototype;

    if (!origShowNotification) {
        origShowNotification = proto._showNotification;
        proto._showNotification = function () {
            origShowNotification.apply(this, arguments);
            const notif = this._notification;
            if (notif && notif._bannerBox) {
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
                    time: 5.0,
                    transition: "linear"
                });
            }
        };
    }

    if (!origShowCompleted) {
        origShowCompleted = proto._showNotificationCompleted;
        proto._showNotificationCompleted = function () {
            this._updateNotificationTimeout(0);
            this._updateNotificationTimeout(5000);
            if (this._updateShowingNotificationCompleted) {
                this._updateShowingNotificationCompleted();
            }
        };
    }
}

function disable() {
    const proto = MessageTray.MessageTray.prototype;
    if (origShowCompleted) {
        proto._showNotificationCompleted = origShowCompleted;
        origShowCompleted = null;
    }
    if (origShowNotification) {
        proto._showNotification = origShowNotification;
        origShowNotification = null;
    }
}

function init() {}

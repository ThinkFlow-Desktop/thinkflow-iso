/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Cancelable, race-free popup transition state machine for ThinkFlow Cinnamon applets */

function MenuTransitionMachine() {
    this.state = "closed";
    this.seq = 0;
}

MenuTransitionMachine.prototype = {
    get isOpen() {
        return this.state === "open" || this.state === "opening";
    },

    requestOpen: function (animate) {
        this.seq += 1;
        this.state = animate ? "opening" : "open";
        return this.seq;
    },

    finishOpen: function (seq) {
        if (seq !== this.seq) return false;
        this.state = "open";
        return true;
    },

    requestClose: function (animate) {
        this.seq += 1;
        this.state = animate ? "closing" : "closed";
        return this.seq;
    },

    finishClose: function (seq) {
        if (seq !== this.seq) return false;
        this.state = "closed";
        return true;
    },

    toggle: function (animate) {
        if (this.isOpen) {
            return { action: "close", seq: this.requestClose(animate) };
        }
        return { action: "open", seq: this.requestOpen(animate) };
    },
};

function _getAnimationModes() {
    try {
        const Clutter = imports.gi.Clutter;
        return {
            EASE_OUT_QUAD: Clutter.AnimationMode.EASE_OUT_QUAD,
            EASE_IN_QUAD: Clutter.AnimationMode.EASE_IN_QUAD,
        };
    } catch (_e) {
        return { EASE_OUT_QUAD: 8, EASE_IN_QUAD: 7 };
    }
}

function _stopActorTransitions(actor) {
    if (!actor) return;
    if (typeof actor.remove_all_transitions === "function") {
        actor.remove_all_transitions();
    }
}

function _callCurrentPrototypeMethod(menu, name, fallback, args) {
    // Resolve each time so reloaded Cinnamon extensions cannot leave stale monkey-patches captured.
    const prototype = Object.getPrototypeOf(menu);
    const method = prototype && prototype[name];
    return (typeof method === "function" ? method : fallback).apply(menu, args);
}

function attachPopupTransition(menu, opts) {
    if (!menu || menu._tfTransitionAttached) return menu ? menu._tfMachine : null;
    menu._tfTransitionAttached = true;

    const options = opts || {};
    const openMs = typeof options.openMs === "number" ? options.openMs : 120;
    const closeMs = typeof options.closeMs === "number" ? options.closeMs : 90;
    const offsetY = typeof options.offsetY === "number" ? options.offsetY : 8;
    const shouldAnimate = typeof options.shouldAnimate === "function" ? options.shouldAnimate : () => true;
    const modes = _getAnimationModes();

    const machine = new MenuTransitionMachine();
    if (menu.isOpen) {
        machine.state = "open";
    }
    menu._tfMachine = machine;

    const origOpen = menu.open.bind(menu);
    const origClose = menu.close.bind(menu);

    menu.open = function (animate) {
        const targetActor = menu.box || menu.actor;
        const wasAlreadyOpen = Boolean(menu.isOpen);
        const doAnim = animate !== false && shouldAnimate() && targetActor && typeof targetActor.ease === "function";
        const seq = machine.requestOpen(doAnim);

        if (menu.actor) {
            _stopActorTransitions(menu.actor);
            if (menu.actor !== targetActor || !wasAlreadyOpen) {
                menu.actor.opacity = 255;
            }
            menu.actor.set_size(-1, -1);
        }
        _stopActorTransitions(targetActor);
        menu.animating = false;

        if (!wasAlreadyOpen) {
            _callCurrentPrototypeMethod(menu, "open", origOpen, [false]);
        }

        if (!doAnim) {
            if (targetActor) {
                targetActor.opacity = 255;
                targetActor.translation_y = 0;
            }
            machine.finishOpen(seq);
            return;
        }

        if (!wasAlreadyOpen) {
            targetActor.opacity = 0;
            targetActor.translation_y = offsetY;
        }
        targetActor.ease({
            opacity: 255,
            translation_y: 0,
            duration: openMs,
            mode: modes.EASE_OUT_QUAD,
            onStopped: () => {
                if (seq !== machine.seq) return;
                targetActor.opacity = 255;
                targetActor.translation_y = 0;
                machine.finishOpen(seq);
            },
        });
    };

    menu.close = function (animate) {
        const targetActor = menu.box || menu.actor;
        const doAnim = animate !== false && shouldAnimate() && targetActor && typeof targetActor.ease === "function" && menu.isOpen;
        const seq = machine.requestClose(doAnim);

        if (menu.actor) _stopActorTransitions(menu.actor);
        _stopActorTransitions(targetActor);
        menu.animating = false;

        if (!doAnim) {
            if (targetActor) {
                targetActor.opacity = 255;
                targetActor.translation_y = 0;
            }
            if (menu.isOpen) _callCurrentPrototypeMethod(menu, "close", origClose, [false]);
            machine.finishClose(seq);
            return;
        }

        targetActor.ease({
            opacity: 0,
            translation_y: offsetY,
            duration: closeMs,
            mode: modes.EASE_IN_QUAD,
            onStopped: () => {
                if (seq !== machine.seq) return;
                targetActor.opacity = 255;
                targetActor.translation_y = 0;
                if (menu.isOpen) _callCurrentPrototypeMethod(menu, "close", origClose, [false]);
                machine.finishClose(seq);
            },
        });
    };

    menu.toggle = function () {
        if (machine.isOpen) {
            menu.close(true);
        } else {
            menu.open(true);
        }
    };

    return machine;
}

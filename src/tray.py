"""Tray icon: none means not running, a red one means running but broken."""
import os
import sys
import threading
import time
import subprocess
import platform

import pystray
from PIL import Image, ImageDraw

from system import autostart, updater
from system.dialogs import ask, notify
from system.logs import log
from system.runtime import AT_LOGIN, app_dir

UPDATE_CHECK_SECONDS = 24 * 3600
# Only the launch check asks; it retries while the network comes up after login.
LAUNCH_RETRY_SECONDS = (15, 30, 60)
# Checks go by the wall clock, since sleep() doesn't count time spent asleep.
UPDATE_POLL_SECONDS = 15 * 60

MENU = "menu bar icon's menu" if platform.system() == "Darwin" else "tray icon's menu"
TITLE = " ".join(filter(None, ["Gmail OTP Watcher", updater.VERSION]))
HERE = app_dir()
LOG_PATH = os.path.join(HERE, "otp_watcher.log")

# state -> (dot color, human label)
STATES = {
    "starting": ("#d4a017", "Starting..."),
    "updating": ("#d4a017", "Updating..."),
    "running": ("#2e9e4f", "Watching"),
    "trouble": ("#d13438", "NOT WORKING (retrying)"),
    "stopped": ("#8a8a8a", "Stopped"),
    "failed": ("#d13438", "NOT RUNNING"),
}


def _icon_image(color, alert=False, out=64):
    """Envelope with a status dot, drawn at 256px and downscaled to `out`."""
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Envelope body
    box = (24, 56, 232, 192)
    d.rounded_rectangle(box, radius=16, fill="#f2f2f2", outline="#3c3c3c", width=10)
    # Flap
    d.line([(24, 64), (128, 148), (232, 64)], fill="#3c3c3c", width=12, joint="curve")

    # Status dot, bottom-right
    d.ellipse((150, 150, 246, 246), fill=color, outline="#ffffff", width=10)
    if alert:
        d.line([(198, 172), (198, 208)], fill="#ffffff", width=12)
        d.ellipse((190, 220, 206, 236), fill="#ffffff")

    return img if out == size else img.resize((out, out), Image.LANCZOS)


def _open_log():
    if not os.path.exists(LOG_PATH):
        return  # nothing logged yet (interactive run)
    if platform.system() == "Windows":
        os.startfile(LOG_PATH)  # noqa: S606 - user-initiated, fixed path
    elif platform.system() == "Darwin":
        subprocess.run(["open", LOG_PATH])
    else:
        subprocess.run(["xdg-open", LOG_PATH])


def _clip(text, limit):
    """Single-line, length-capped text for tooltips and menu labels."""
    text = " ".join(str(text).split())
    limit = max(limit, 12)
    return text if len(text) <= limit else text[:limit - 3] + "..."


def run(run_watcher):
    """Show the tray icon and run the watcher beneath it. Returns an exit code."""
    result = {"code": 0}
    state = {"name": "starting", "detail": ""}
    worker = {"thread": None}

    icon = pystray.Icon("otp_watcher", _icon_image(STATES["starting"][0]),
                        TITLE + " - Starting...")

    def apply_state(name, detail):
        state["name"], state["detail"] = name, detail
        color, label = STATES.get(name, STATES["stopped"])
        icon.icon = _icon_image(color, alert=(name in ("failed", "trouble")))
        # Windows caps the tooltip near 128 chars, so trim the reason to fit.
        head = TITLE + " - " + label
        icon.title = head + (chr(10) + _clip(detail, 120 - len(head)) if detail else "")
        icon.update_menu()

    def on_main(fn, *args):
        if platform.system() == "Darwin":
            # AppKit kills the process if the menu bar is touched off the main thread.
            from PyObjCTools import AppHelper
            AppHelper.callAfter(fn, *args)
        else:
            fn(*args)

    # So an update question never lands in the middle of first-launch setup.
    settled = threading.Event()

    def set_state(name, detail="", failure=None):
        on_main(apply_state, name, detail)
        if name != "starting":
            settled.set()

    update = {"release": None}

    def update_now(release):
        before = state["name"], state["detail"]
        on_main(apply_state, "updating", f"Updating to {release['tag_name']}...")
        try:
            updater.apply(release)
        except Exception as e:
            log.error(f"Update failed: {e}")
            on_main(apply_state, *before)
            notify("Gmail OTP Watcher couldn't update",
                   f"{e}\n\nIt's still running version {updater.VERSION}.")
            return
        on_main(icon.stop)  # the new version starts once this one exits

    def offer_update(release, asked_from_menu=False):
        tag = release["tag_name"]
        current = f"Gmail OTP Watcher {tag} is available. You're using {updater.VERSION}."
        if not updater.RELEASE:
            ask("Update available",
                f"{current}\n\nTo update, pull the latest code and run install.py.")
            updater.dismiss(tag)
        elif asked_from_menu or ask(
                "Update available",
                f"{current}\n\nDo you want to install it now? Gmail OTP Watcher will restart "
                "automatically.\n\nIf you choose not to, you won't be reminded about "
                f"this version. You can still install it from the {MENU}.",
                yes="Update", no="Not now"):
            update_now(release)
        else:
            updater.dismiss(tag)

    def newest():
        """(newer release or None, whether the check got an answer)."""
        try:
            return updater.newer_release(), True
        except Exception as e:
            log.info(f"Update check failed: {e}")
            return None, False

    def show_update(release):
        update["release"] = release
        on_main(icon.update_menu)

    def check_for_updates():
        settled.wait()
        release, ok = newest()
        for wait in LAUNCH_RETRY_SECONDS:
            if ok:
                break
            time.sleep(wait)
            release, ok = newest()
        if release:
            show_update(release)
            if updater.dismissed() != release["tag_name"]:
                offer_update(release)
        last_ok = time.time() if ok else None
        while True:
            # A failed check is retried at the next poll.
            time.sleep(UPDATE_POLL_SECONDS)
            if last_ok and time.time() - last_ok < UPDATE_CHECK_SECONDS:
                continue
            release, ok = newest()
            if ok:
                last_ok = time.time()
            if release:
                show_update(release)

    def update_text(_):
        release = update["release"]
        return f"Update available: {release['tag_name']}" if release else ""

    def on_update(_):
        release = update["release"]
        if release:
            threading.Thread(target=offer_update, args=(release, True), daemon=True).start()

    def on_start_at_login(_):
        autostart.turn_off() if autostart.is_on() else autostart.turn_on()
        icon.update_menu()

    def start_worker():
        def body():
            result["code"] = 0  # a restart clears the previous run's code
            result["code"] = run_watcher(set_state)
        worker["thread"] = threading.Thread(target=body, daemon=True)
        worker["thread"].start()

    def status_text(_):
        label = STATES.get(state["name"], STATES["stopped"])[1]
        return TITLE + ": " + label

    def can_restart(_):
        t = worker["thread"]
        return t is None or not t.is_alive()

    def on_restart(_):
        if can_restart(None):
            set_state("starting", "Restarting...")
            start_worker()

    def on_quit(_):
        icon.stop()

    icon.menu = pystray.Menu(
        pystray.MenuItem(status_text, None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Open log", lambda _: _open_log()),
        pystray.MenuItem("Restart watcher", on_restart, visible=can_restart),
        pystray.MenuItem(update_text, on_update, visible=lambda _: update["release"] is not None),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Start at login", on_start_at_login,
                         checked=lambda _: autostart.is_on(),
                         visible=getattr(sys, "frozen", False)),
        pystray.MenuItem("Quit", on_quit),
    )

    just_updated = updater.cleanup()
    last = updater.swap_last_version()
    updated = bool(updater.VERSION) and (just_updated or bool(last and last != updater.VERSION))
    autostart.sync()
    if getattr(sys, "frozen", False) and platform.system() == "Windows":
        try:
            from system import windows_uninstall
            windows_uninstall.register()
        except Exception as e:
            log.info(f"Couldn't add to Installed apps: {e}")

    def announce(icon):
        # Otherwise opening it seems to do nothing: Windows hides new tray icons.
        # Not on macOS, where the icon shows anyway and osascript would label it Script Editor.
        if platform.system() == "Darwin":
            return
        time.sleep(2)  # Windows drops a notification sent while the icon is still being added
        where = "Find it in the system tray (under ^ if it's hidden)."
        try:
            if updated:
                icon.notify(f"Updated to {updater.VERSION} and running. {where}",
                            "Gmail OTP Watcher")
            else:
                icon.notify(f"Running in the background. {where}", "Gmail OTP Watcher")
        except Exception as e:
            log.info(f"Couldn't show the startup notification: {e}")

    def setup(icon):
        # Only once the icon shows: on Windows, a state change before that is lost.
        icon.visible = True
        if updated or not AT_LOGIN:
            threading.Thread(target=announce, args=(icon,), daemon=True).start()
        start_worker()
        threading.Thread(target=check_for_updates, daemon=True).start()

    icon.run(setup)  # blocks on the main thread until Quit
    return result["code"]

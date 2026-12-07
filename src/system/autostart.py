"""Start at login for the packaged app: a launch agent on macOS, a Startup
folder shortcut on Windows, both pointing at the running executable."""
import os
import plistlib
import subprocess
import sys

from system.runtime import APP_NAME, FROZEN, MAC, NO_WINDOW, OLD_APP_NAME, app_dir, ps_quote

LABEL = "com.gmail-otp-watcher"

# Turned off from the menu: a later launch mustn't turn it back on.
def _off_marker():
    return os.path.join(app_dir(), "start-at-login-off")

if MAC:
    ENTRY = os.path.expanduser(f"~/Library/LaunchAgents/{LABEL}.plist")
else:
    STARTUP = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                           "Start Menu", "Programs", "Startup")
    ENTRY = os.path.join(STARTUP, APP_NAME + ".lnk")
    OLD_ENTRY = os.path.join(STARTUP, OLD_APP_NAME + ".lnk")


def is_on():
    return os.path.exists(ENTRY)


def _write_entry():
    if MAC:
        agent = {
            "Label": LABEL,
            "ProgramArguments": [sys.executable, "--at-login"],
            "RunAtLoad": True,
            "LimitLoadToSessionType": "Aqua",
        }
        if os.path.exists(ENTRY):
            with open(ENTRY, "rb") as f:
                if plistlib.load(f) == agent:
                    return
        os.makedirs(os.path.dirname(ENTRY), exist_ok=True)
        # Not loaded: that would start a second copy. launchd loads it at login.
        with open(ENTRY, "wb") as f:
            plistlib.dump(agent, f)
    else:
        ps = (f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut({ps_quote(ENTRY)}); "
              f"$s.TargetPath = {ps_quote(sys.executable)}; $s.Arguments = '--at-login'; "
              f"$s.WorkingDirectory = {ps_quote(os.path.dirname(sys.executable))}; $s.Save()")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       check=True, creationflags=NO_WINDOW)


def sync():
    """On launch, register or re-point start at login unless it's turned off."""
    if not FROZEN:
        return
    if not os.path.exists(_off_marker()):
        try:
            if not MAC and os.path.exists(OLD_ENTRY):
                os.remove(OLD_ENTRY)  # made under the old name
            _write_entry()
        except Exception as e:  # never worth keeping the watcher from starting
            print(f"(couldn't register start at login: {e})")


def turn_on():
    if os.path.exists(_off_marker()):
        os.remove(_off_marker())
    _write_entry()


def turn_off():
    open(_off_marker(), "w").close()
    if os.path.exists(ENTRY):
        os.remove(ENTRY)

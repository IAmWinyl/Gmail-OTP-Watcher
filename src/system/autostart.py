"""Start at login for the packaged app: a launch agent on macOS, a Startup
folder shortcut on Windows, both pointing at the running executable."""
import os
import platform
import plistlib
import subprocess
import sys

from system.runtime import APP_NAME, NO_WINDOW, OLD_APP_NAME, app_dir

LABEL = "com.gmail-otp-watcher"
MAC = platform.system() == "Darwin"

# Turned off from the menu: a later launch mustn't turn it back on.
OFF_MARKER = os.path.join(app_dir(), "start-at-login-off")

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
        q = lambda s: s.replace("'", "''")
        ps = (f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut('{q(ENTRY)}'); "
              f"$s.TargetPath = '{q(sys.executable)}'; $s.Arguments = '--at-login'; "
              f"$s.WorkingDirectory = '{q(os.path.dirname(sys.executable))}'; $s.Save()")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       check=True, creationflags=NO_WINDOW)


def sync():
    """On launch, register or re-point start at login unless it's turned off."""
    if not getattr(sys, "frozen", False):
        return
    if not os.path.exists(OFF_MARKER):
        try:
            if not MAC and os.path.exists(OLD_ENTRY):
                os.remove(OLD_ENTRY)  # made under the old name
            _write_entry()
        except Exception as e:  # never worth keeping the watcher from starting
            print(f"(couldn't register start at login: {e})")


def turn_on():
    if os.path.exists(OFF_MARKER):
        os.remove(OFF_MARKER)
    _write_entry()


def turn_off():
    open(OFF_MARKER, "w").close()
    if os.path.exists(ENTRY):
        os.remove(ENTRY)

"""Packaged or source run, and where the app's files live."""
import os
import platform
import sys

# The project folder when run from source (src/system/ is two levels down).
_PROJECT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MAC = platform.system() == "Darwin"
WINDOWS = platform.system() == "Windows"

# Windows: run helpers without flashing a console window.
NO_WINDOW = 0x08000000


FROZEN = getattr(sys, "frozen", False)
# The packaged app is always a tray app, so there are no flags to remember.
TRAY = "--tray" in sys.argv or FROZEN
# Set by the start-at-login entry, so a login start stays quiet.
AT_LOGIN = "--at-login" in sys.argv


APP_NAME = "Gmail OTP Watcher"
OLD_APP_NAME = "OTP Watcher"  # the name before the rename


def user_data_dir(name=APP_NAME):
    """Per-user data folder: Application Support on macOS, %LOCALAPPDATA% on Windows."""
    if WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, name)
    return os.path.expanduser(f"~/Library/Application Support/{name}")


def migrate_data():
    """Move the data folder over from the old name, keeping the sign-in."""
    old, new = user_data_dir(OLD_APP_NAME), user_data_dir()
    if FROZEN and os.path.isdir(old) and not os.path.exists(new):
        try:
            os.rename(old, new)
        except OSError:
            pass  # in use by an old copy; it signs in again instead


def app_dir():
    """Where the user's files live (token, log, lock): the data folder when
    packaged, so updates can replace the app freely; else the project folder."""
    if FROZEN:
        path = user_data_dir()
        os.makedirs(path, exist_ok=True)
        return path
    return _PROJECT


def ps_quote(text):
    """text as a single-quoted PowerShell string."""
    return "'" + text.replace("'", "''") + "'"


def bundled_path(name):
    """A read-only asset: inside the build when packaged, else in resources/."""
    return os.path.join(getattr(sys, "_MEIPASS", None)
                        or os.path.join(_PROJECT, "resources"), name)

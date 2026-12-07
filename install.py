"""Build Gmail OTP Watcher, install it, and start it now and at every login.
Rerun it after pulling new code to update.

Usage:
  python3 install.py              install or update
  python3 install.py --uninstall  stop it and remove it completely
"""
import argparse
import glob
import json
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "Gmail OTP Watcher"
OLD_NAME = "OTP Watcher"  # the name before the rename
LABEL = "com.gmail-otp-watcher"
SYSTEM = platform.system()
MAC = SYSTEM == "Darwin"
WINDOWS = SYSTEM == "Windows"

VENV = os.path.join(HERE, ".venv")
VENV_PY = (os.path.join(VENV, "Scripts", "python.exe") if WINDOWS
           else os.path.join(VENV, "bin", "python3"))


def locations(name):
    """(app, data folder, Windows login shortcut) for an app called name."""
    if MAC:
        # Admins get the main Applications folder, others the one in their home folder.
        apps = ("/Applications" if os.access("/Applications", os.W_OK)
                else os.path.expanduser("~/Applications"))
        return (f"{apps}/{name}.app",
                os.path.expanduser(f"~/Library/Application Support/{name}"), None)
    local = os.environ["LOCALAPPDATA"]
    return (os.path.join(local, "Programs", name, name + ".exe"),
            os.path.join(local, name),
            os.path.join(os.environ["APPDATA"], "Microsoft", "Windows", "Start Menu",
                         "Programs", "Startup", name + ".lnk"))


if not (MAC or WINDOWS):
    sys.exit("Only macOS and Windows are supported.")
APP, DATA, SHORTCUT = locations(NAME)
OLD_APP, OLD_DATA, OLD_SHORTCUT = locations(OLD_NAME)
if MAC:
    AGENTS = os.path.expanduser("~/Library/LaunchAgents")
    AGENT = os.path.join(AGENTS, LABEL + ".plist")
    DOMAIN = f"gui/{os.getuid()}"

README_SETUP = "the 'Google API setup' section of README.md"


def run(*cmd, check=True, quiet=False):
    return subprocess.run(cmd, check=check,
                          stderr=subprocess.DEVNULL if quiet else None)


def find_credentials():
    """The installed or downloaded OAuth client file, or None for the app to ask."""
    candidates = [os.path.join(DATA, "credentials.json"),
                  os.path.join(HERE, "credentials.json"),
                  os.path.join(HERE, "dist", "credentials.json")]  # old .exe setup
    candidates += sorted(glob.glob(os.path.join(HERE, "client_secret_*.json")),
                         key=os.path.getmtime, reverse=True)
    for path in candidates:
        if not os.path.exists(path):
            continue
        with open(path) as f:
            client = json.load(f)
        if "installed" not in client:
            sys.exit(f"{path} is not a Desktop app OAuth client. Create one of type "
                     f"'Desktop app' instead, as described in {README_SETUP}.")
        return path
    return None


def build():
    if not os.path.exists(VENV_PY):
        print("Creating the virtual environment...")
        run(sys.executable, "-m", "venv", VENV)
    print("Installing packages...")
    run(VENV_PY, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
        "-r", os.path.join(HERE, "requirements.txt"), "pyinstaller")
    print("Building the app (this takes a minute)...")
    if run(VENV_PY, os.path.join(HERE, "tools", "build.py"), check=False).returncode:
        sys.exit("The build failed (see above).")
    return os.path.join(HERE, "dist", NAME + (".app" if MAC else ".exe"))


def stop():
    """Stop any running copy, including launch agents from the old manual setup."""
    if MAC:
        run("launchctl", "bootout", f"{DOMAIN}/{LABEL}", check=False, quiet=True)
        for path in glob.glob(os.path.join(AGENTS, "*.plist")):
            with open(path, "rb") as f:
                try:
                    label = plistlib.load(f).get("Label", "")
                except Exception:
                    continue
            if "gmailotpwatcher" in label:
                print(f"Removing the old launch agent {label}")
                run("launchctl", "bootout", f"{DOMAIN}/{label}", check=False)
                os.remove(path)
        for name in (NAME, OLD_NAME):
            run("pkill", "-f", f"{name}.app/Contents/MacOS/", check=False)
    else:
        for name in (NAME, OLD_NAME):
            run("taskkill", "/IM", name + ".exe", "/F", check=False, quiet=True)
        time.sleep(1)  # let Windows release the .exe before it's replaced


def place_secrets(creds):
    """Copy credentials and any sign-in to the data folder, before the build
    replaces dist/ (where the old .exe setup kept them)."""
    os.makedirs(DATA, exist_ok=True)
    dest = os.path.join(DATA, "credentials.json")
    if creds and os.path.abspath(creds) != os.path.abspath(dest):
        shutil.copy2(creds, dest)
    # Reuse an existing sign-in so there's no browser trip.
    for token in (os.path.join(HERE, "token.json"), os.path.join(HERE, "dist", "token.json")):
        if os.path.exists(token) and not os.path.exists(os.path.join(DATA, "token.json")):
            shutil.copy2(token, os.path.join(DATA, "token.json"))


def place_app(built):
    if MAC:
        shutil.rmtree(APP, ignore_errors=True)
        os.makedirs(os.path.dirname(APP), exist_ok=True)
        # ditto keeps the bundle's symlinks and signature intact.
        run("ditto", built, APP)
    else:
        os.makedirs(os.path.dirname(APP), exist_ok=True)
        shutil.copy2(built, APP)


def launch():
    """Start the app. It registers itself to start at login on launch."""
    if MAC:
        run("open", APP)
    else:
        os.startfile(APP)


def remove_old_install():
    """Remove what an install under the old name left, keeping its data."""
    if MAC:
        shutil.rmtree(OLD_APP, ignore_errors=True)
    else:
        shutil.rmtree(os.path.dirname(OLD_APP), ignore_errors=True)
        if os.path.exists(OLD_SHORTCUT):
            os.remove(OLD_SHORTCUT)


def install():
    # A copy running from dist/ would block the build from replacing it.
    print("Stopping any running copy...")
    stop()
    if os.path.isdir(OLD_DATA) and not os.path.exists(DATA):
        os.rename(OLD_DATA, DATA)  # keeps the sign-in from the old name
    place_secrets(find_credentials())
    built = build()
    place_app(built)
    remove_old_install()
    launch()
    menu = "menu bar icon" if MAC else "tray icon"
    print(f"\n{NAME} installed and running.")
    print(f"It starts automatically at login. To turn this off, click the {menu} "
          "and uncheck \"Start at login\".\n")
    print(f"  App:   {APP}")
    print(f"  Data:  {DATA}")
    steps = []
    if not os.path.exists(os.path.join(DATA, "credentials.json")):
        steps.append("Choose the client_secret file from your Google Cloud project.")
    if not os.path.exists(os.path.join(DATA, "token.json")):
        steps.append("Allow Gmail access in the browser window that opens.")
    if steps:
        print("\nTo finish setup:")
        for n, step in enumerate(steps, 1):
            print(f"  {n}. {step}")


def uninstall():
    """Stop it and delete the app, its login entry and its data (not the project)."""
    stop()
    if MAC:
        if os.path.exists(AGENT):
            os.remove(AGENT)
        shutil.rmtree(APP, ignore_errors=True)
    else:
        if os.path.exists(SHORTCUT):
            os.remove(SHORTCUT)
        import winreg
        try:  # the Installed apps entry the app adds for itself
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Uninstall\OTPWatcher")
        except FileNotFoundError:
            pass
        shutil.rmtree(os.path.dirname(APP), ignore_errors=True)
    remove_old_install()
    shutil.rmtree(DATA, ignore_errors=True)
    shutil.rmtree(OLD_DATA, ignore_errors=True)
    print(f"{NAME} uninstalled. Removed the app, its login item, sign-in and log.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Install or remove Gmail OTP Watcher.")
    ap.add_argument("--uninstall", action="store_true")
    args = ap.parse_args()
    uninstall() if args.uninstall else install()

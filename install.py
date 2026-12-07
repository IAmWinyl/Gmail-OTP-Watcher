"""Build OTP Watcher, install it, and start it now and at every login.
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
NAME = "OTP Watcher"
LABEL = "com.gmail-otp-watcher"
SYSTEM = platform.system()
MAC = SYSTEM == "Darwin"
WINDOWS = SYSTEM == "Windows"

VENV = os.path.join(HERE, ".venv")
VENV_PY = (os.path.join(VENV, "Scripts", "python.exe") if WINDOWS
           else os.path.join(VENV, "bin", "python3"))

if MAC:
    # Admins get the main Applications folder, others the one in their home folder.
    APP = (f"/Applications/{NAME}.app" if os.access("/Applications", os.W_OK)
           else os.path.expanduser(f"~/Applications/{NAME}.app"))
    DATA = os.path.expanduser(f"~/Library/Application Support/{NAME}")
    AGENTS = os.path.expanduser("~/Library/LaunchAgents")
    AGENT = os.path.join(AGENTS, LABEL + ".plist")
    DOMAIN = f"gui/{os.getuid()}"
elif WINDOWS:
    APP = os.path.join(os.environ["LOCALAPPDATA"], "Programs", NAME, NAME + ".exe")
    DATA = os.path.join(os.environ["LOCALAPPDATA"], NAME)
    SHORTCUT = os.path.join(os.environ["APPDATA"], "Microsoft", "Windows", "Start Menu",
                            "Programs", "Startup", NAME + ".lnk")
else:
    sys.exit("Only macOS and Windows are supported.")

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
        run("pkill", "-f", f"{NAME}.app/Contents/MacOS/", check=False)
    else:
        run("taskkill", "/IM", NAME + ".exe", "/F", check=False, quiet=True)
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


def install():
    place_secrets(find_credentials())
    # A copy running from dist/ would block the build from replacing it.
    print("Stopping any running copy...")
    stop()
    built = build()
    place_app(built)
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
    shutil.rmtree(DATA, ignore_errors=True)
    print(f"{NAME} uninstalled. Removed the app, its login item, sign-in and log.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Install or remove OTP Watcher.")
    ap.add_argument("--uninstall", action="store_true")
    args = ap.parse_args()
    uninstall() if args.uninstall else install()

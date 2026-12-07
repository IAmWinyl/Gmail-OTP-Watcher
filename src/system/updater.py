"""Updates from GitHub releases. Self-built copies are only told a version is
out, since replacing them could throw away local changes."""
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile

import requests

from system.runtime import FROZEN, MAC, NO_WINDOW, app_dir, ps_quote



def _dismissed_path():
    return os.path.join(app_dir(), "update_dismissed")


def dismissed():
    """The release tag the user turned down, so it's never offered again."""
    try:
        with open(_dismissed_path()) as f:
            return f.read().strip() or None
    except OSError:
        return None


def dismiss(tag):
    try:
        with open(_dismissed_path(), "w") as f:
            f.write(tag)
    except OSError:
        pass


def _git(*args):
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        out = subprocess.run(["git", "-C", here, *args],
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def from_git():
    """(version, "owner/repo") from the git checkout; either can be None."""
    # Highest tag on HEAD first: describe picks any of several, and a build
    # stamped with a lower one keeps offering itself as an update.
    on_head = _git("tag", "--points-at", "HEAD", "--list", "v[0-9]*", "--sort=-version:refname")
    version = (on_head.split() or [None])[0] if on_head else None
    version = version or _git("describe", "--tags", "--abbrev=0", "--match", "v[0-9]*")
    m = re.search(r"github\.com[:/](.+?/.+?)(?:\.git)?/?$", _git("remote", "get-url", "origin") or "")
    return version, (m.group(1) if m else None)


try:
    from _version import VERSION, REPO, RELEASE  # written into builds by build.py
except ImportError:
    VERSION, REPO = from_git()
    RELEASE = False


def number(tag):
    """A release tag as people read it: v1.1.0 -> 1.1.0."""
    return (tag or "").lstrip("v")


def _parse(tag):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", tag or "")
    return tuple(int(x) for x in m.groups()) if m else None


def asset_name():
    if MAC:
        return f"OTP-Watcher-macos-{platform.machine()}.dmg"  # arm64 / x86_64
    return "OTP-Watcher-windows.exe"


def newer_release():
    """The newest GitHub release if it's newer than this copy, else None."""
    if not (_parse(VERSION) and REPO):
        return None  # untagged build or not from GitHub: nothing to compare to
    resp = requests.get(f"https://api.github.com/repos/{REPO}/releases/latest",
                        headers={"Accept": "application/vnd.github+json"}, timeout=15)
    if resp.status_code == 404:
        return None  # no releases yet
    resp.raise_for_status()
    release = resp.json()
    newest = _parse(release.get("tag_name"))
    return release if newest and newest > _parse(VERSION) else None


def old_exe(exe):
    """Where an update moves the running .exe, since Windows won't overwrite it."""
    return exe[:-4] + ".old.exe"


def cleanup():
    """Windows: remove the .old.exe an update left (it couldn't delete itself).
    True if there was one, i.e. this copy was just updated."""
    if FROZEN and not MAC:
        old = old_exe(sys.executable)
        if os.path.exists(old):
            try:
                os.remove(old)
            except OSError:
                pass
            return True
    return False


def swap_last_version():
    """The version that ran last time, recording this one in its place."""
    path = os.path.join(app_dir(), "last_version")
    try:
        with open(path) as f:
            last = f.read().strip() or None
    except OSError:
        last = None
    if VERSION:
        try:
            with open(path, "w") as f:
                f.write(VERSION)
        except OSError:
            pass
    return last


def apply(release):
    """Download and swap in the release; it starts once this process quits."""
    asset = next((a for a in release.get("assets", []) if a["name"] == asset_name()), None)
    if asset is None:
        raise RuntimeError(f"Release {release.get('tag_name')} has no {asset_name()}")

    tmp = tempfile.mkdtemp(prefix="otp-watcher-update-")
    download = os.path.join(tmp, asset["name"])
    with requests.get(asset["browser_download_url"], stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(download, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)

    pid = os.getpid()
    # The new copy outlives this one, so it mustn't reuse this one's unpacked files.
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    if MAC:
        app = os.path.abspath(os.path.join(sys.executable, "..", "..", ".."))
        staged = app + ".new"
        shutil.rmtree(staged, ignore_errors=True)
        mount = os.path.join(tmp, "mount")
        subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", mount,
                        download], check=True)
        try:
            # Stage first so a failure can't leave it half-copied; ditto keeps the signature.
            bundle = next(n for n in os.listdir(mount) if n.endswith(".app"))
            subprocess.run(["ditto", os.path.join(mount, bundle), staged], check=True)
        finally:
            subprocess.run(["hdiutil", "detach", mount, "-quiet"])
        os.rename(app, os.path.join(tmp, "previous.app"))
        os.rename(staged, app)
        subprocess.Popen(["/bin/sh", "-c",
                          f'while kill -0 {pid} 2>/dev/null; do sleep 0.2; done; open "$0"', app],
                         start_new_session=True, env=env)
    else:
        exe = sys.executable
        old = old_exe(exe)
        if os.path.exists(old):
            os.remove(old)
        # Windows won't overwrite a running .exe but will rename it.
        os.rename(exe, old)
        shutil.move(download, exe)
        subprocess.Popen(["powershell", "-NoProfile", "-Command",
                          f"Wait-Process -Id {pid} -ErrorAction SilentlyContinue; Start-Process {ps_quote(exe)}"],
                         creationflags=NO_WINDOW, env=env)

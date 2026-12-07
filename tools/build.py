"""Build the standalone app into dist/. install.py runs this for you.

Run: python tools/build.py [--release]
--release is for the GitHub release workflow; it lets the app update itself.
"""
import os
import platform
import plistlib
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
BUILD = os.path.join(ROOT, "build")
NAME = "Gmail OTP Watcher"
BUNDLE_ID = "com.gmail-otp-watcher"
MAC = platform.system() == "Darwin"


def make_icon():
    """Render the app icon from the same art the tray icon uses."""
    sys.path.insert(0, SRC)
    import tray
    img = tray._icon_image(tray.STATES["running"][0], out=256)
    os.makedirs(BUILD, exist_ok=True)
    if MAC:
        # PyInstaller converts a PNG to .icns itself (via Pillow).
        path = os.path.join(BUILD, "otp_watcher.png")
        img.save(path, format="PNG")
    else:
        path = os.path.join(BUILD, "otp_watcher.ico")
        img.save(path, format="ICO",
                 sizes=[(256, 256), (64, 64), (48, 48), (32, 32), (16, 16)])
    return path


def hide_from_dock(app):
    """Make the .app menu-bar-only, then re-sign: editing Info.plist breaks the
    signature, and Apple Silicon won't launch an unsigned app."""
    info = os.path.join(app, "Contents", "Info.plist")
    with open(info, "rb") as f:
        plist = plistlib.load(f)
    plist["LSUIElement"] = True
    with open(info, "wb") as f:
        plistlib.dump(plist, f)
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", app], check=True)


def write_version(release):
    """Bake the version, repo and build kind in for updater.py; removed afterwards."""
    sys.path.insert(0, SRC)
    from system import updater
    version, repo = updater.from_git()
    path = os.path.join(SRC, "_version.py")
    with open(path, "w") as f:
        f.write(f"VERSION = {version!r}\nREPO = {repo!r}\nRELEASE = {release!r}\n")
    print(f"Version {version or '(untagged)'} from {repo or '(no GitHub remote)'}")
    return path, version


def write_exe_info(version):
    """Windows version resource: its description is the name notifications show."""
    nums = tuple(int(n) for n in (version or "v0.0.0").lstrip("v").split(".")) + (0,)
    text = ".".join(str(n) for n in nums)
    strings = {"FileDescription": NAME, "ProductName": NAME,
               "FileVersion": text, "ProductVersion": text,
               "OriginalFilename": NAME + ".exe"}
    table = ", ".join(f"StringStruct({k!r}, {v!r})" for k, v in strings.items())
    path = os.path.join(BUILD, "exe_info.txt")
    with open(path, "w") as f:
        f.write(f"VSVersionInfo(ffi=FixedFileInfo(filevers={nums}, prodvers={nums}), "
                f"kids=[StringFileInfo([StringTable('040904B0', [{table}])]), "
                "VarFileInfo([VarStruct('Translation', [1033, 1200])])])")
    return path


def require_tk():
    """Exit early without Tk (Homebrew's Python lacks it): the app wouldn't open."""
    import importlib.util
    if importlib.util.find_spec("_tkinter") is None:
        version = f"{sys.version_info.major}.{sys.version_info.minor}"
        sys.exit("This Python doesn't include Tk, which the setup window needs.\n"
                 f"With Homebrew on macOS: brew install python-tk@{version}\n"
                 "On Windows: rerun the Python installer and turn on tcl/tk.")


def main():
    require_tk()
    release = "--release" in sys.argv
    icon = make_icon()
    version_file, version = write_version(release)
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--log-level", "ERROR",
        # No console window; on macOS this also makes the .app bundle.
        "--windowed",
        "--name", NAME,
        "--icon", icon,
        # The chime is read through bundled_path(), so ship it inside.
        "--add-data", f"{os.path.join(ROOT, 'resources', 'otp_chime.wav')}{os.pathsep}.",
        # Keep PyInstaller's generated spec file out of the project root.
        "--specpath", BUILD,
    ]
    if MAC:
        # pystray picks its backend at runtime; name it so it gets packed.
        cmd += ["--osx-bundle-identifier", BUNDLE_ID,
                "--hidden-import", "pystray._darwin"]
    else:
        # One .exe to copy around (PyInstaller is dropping onefile for .app).
        cmd += ["--onefile", "--version-file", write_exe_info(version),
                "--hidden-import", "pystray._win32",
                "--hidden-import", "PIL._tkinter_finder"]
    cmd.append(os.path.join(SRC, "main.py"))

    print(" ".join(cmd))
    try:
        if subprocess.run(cmd, cwd=ROOT).returncode != 0:
            sys.exit("build failed")
    finally:
        os.remove(version_file)

    if MAC:
        built = os.path.join(ROOT, "dist", NAME + ".app")
        hide_from_dock(built)
    else:
        built = os.path.join(ROOT, "dist", NAME + ".exe")
    print(f"\nBuilt {built}")
    return built


if __name__ == "__main__":
    main()

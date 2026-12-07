"""Gmail OTP Watcher: copies sign-in codes from Gmail to your clipboard.

--tray: show the tray icon (always on when packaged)
--debug: also log each email's sender, subject and copied code
"""
import platform
import sys

from system.logs import setup_logging
from system.runtime import FROZEN, TRAY, migrate_data
from system.single_instance import ensure_single_instance
from watcher import run_watcher


def main():
    migrate_data()  # before anything opens files in the data folder
    if FROZEN and platform.system() == "Windows" and "--uninstall" in sys.argv:
        # Before logging and the lock, which hold files the uninstall deletes.
        from system import windows_uninstall
        sys.exit(windows_uninstall.uninstall())
    setup_logging()
    ensure_single_instance()
    if TRAY:
        import setup_window
        if setup_window.needed() and not setup_window.run():
            sys.exit(0)  # closed before finishing; it opens again next launch
        import tray
        sys.exit(tray.run(run_watcher))
    sys.exit(run_watcher())


if __name__ == "__main__":
    main()

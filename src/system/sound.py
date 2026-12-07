"""Playing the "code copied" chime."""
import os
import platform
import subprocess

from system.runtime import bundled_path


SOUND_FILE = bundled_path("otp_chime.wav")


def beep():
    """Play the OTP chime without waiting for it, or a system sound if it's missing."""
    have_file = os.path.exists(SOUND_FILE)
    try:
        if platform.system() == "Windows":
            import winsound
            if have_file:
                winsound.PlaySound(SOUND_FILE, winsound.SND_FILENAME | winsound.SND_ASYNC)
            else:
                winsound.MessageBeep()
        else:
            subprocess.Popen(["afplay", SOUND_FILE if have_file
                              else "/System/Library/Sounds/Glass.aiff"])
    except Exception as e:
        print(f"(beep failed: {e})")

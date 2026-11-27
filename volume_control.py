
import ctypes
import time

# Windows volume key codes
VOLUME_UP = 0xAF
VOLUME_DOWN = 0xAE
VOLUME_MUTE = 0xAD

def press_key(key):
    ctypes.windll.user32.keybd_event(key, 0, 0, 0)
    ctypes.windll.user32.keybd_event(key, 0, 2, 0)


def control_volume(action):

    if action == "up":
        for _ in range(5):
            press_key(VOLUME_UP)
            time.sleep(0.05)

        return "Volume increased, sir."

    elif action == "down":
        for _ in range(5):
            press_key(VOLUME_DOWN)
            time.sleep(0.05)

        return "Volume decreased, sir."

    elif action == "mute":
        press_key(VOLUME_MUTE)

        return "Mute toggled, sir."

    return "Invalid volume command."


# Test volume control
if __name__ == "__main__":
    action = input("Volume command (up/down/mute): ")
    print(control_volume(action.lower().strip()))

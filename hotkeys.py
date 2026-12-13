"""Global hotkeys (Windows RegisterHotKey). Registration and the message loop share one thread."""
import ctypes
import sys
import threading

ACTIONS = {"reanalyze": "Re-analyze position", "overlay": "Show / hide overlay",
           "snapshot": "Screenshot and analyze", "orientation": "Cycle orientation",
           "side": "Cycle side to move"}
MODS = {"alt": 1, "ctrl": 2, "shift": 4, "win": 8}
NAMED = {"space": 0x20, "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24,
         "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "insert": 0x2D, "delete": 0x2E}
WM_HOTKEY, WM_QUIT, NOREPEAT = 0x0312, 0x0012, 0x4000


def parse(text):
    """'Ctrl+Alt+R' -> (modifiers, virtual key code). Empty text -> None (disabled)."""
    parts = [p.strip().lower() for p in text.split("+") if p.strip()]
    if not parts:
        return None
    *mods, key = parts
    flags = 0
    for m in mods:
        if m not in MODS:
            raise ValueError(f"Unknown modifier: {m}")
        flags |= MODS[m]
    if len(key) == 1 and key.isascii() and key.isalnum():
        vk = ord(key.upper())
    elif key[0] == "f" and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x6F + int(key[1:])
    elif key in NAMED:
        vk = NAMED[key]
    else:
        raise ValueError(f"Unknown key: {key}")
    if not flags and not 0x70 <= vk <= 0x87:
        raise ValueError("Add Ctrl, Alt, Shift or Win (only F1-F24 work alone)")
    return flags, vk


class Hotkeys:
    def __init__(self, callback):
        self.callback = callback   # called from the hotkey thread with the action name
        self.thread = None
        self.tid = None

    def start(self, bindings):
        """Registers the combinations; returns the actions that could not be registered."""
        self.stop()
        if sys.platform != "win32":
            return []
        failed, ready = [], threading.Event()
        self.thread = threading.Thread(target=self._run, args=(dict(bindings), failed, ready),
                                       daemon=True)
        self.thread.start()
        ready.wait(2)
        return failed

    def _run(self, bindings, failed, ready):
        from ctypes import wintypes
        u = ctypes.windll.user32
        msg = wintypes.MSG()
        u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)   # creates the thread message queue
        self.tid = ctypes.windll.kernel32.GetCurrentThreadId()
        ids = {}
        for i, (action, text) in enumerate(bindings.items(), 1):
            try:
                combo = parse(text)
            except ValueError:
                failed.append(action)
                continue
            if combo is None:
                continue
            if u.RegisterHotKey(None, i, combo[0] | NOREPEAT, combo[1]):
                ids[i] = action
            else:
                failed.append(action)
        ready.set()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in ids:
                self.callback(ids[msg.wParam])
        for i in ids:
            u.UnregisterHotKey(None, i)

    def stop(self):
        if self.thread and self.tid:
            ctypes.windll.user32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)
            self.thread.join(2)
        self.thread = self.tid = None

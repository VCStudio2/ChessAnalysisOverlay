"""Темна тема: темний заголовок вікна (ctypes/DWM), заокруглені кнопки, темні діалоги."""
import ctypes
import sys
import tkinter as tk
from tkinter import ttk

BG = "#1e1f22"
PANEL = "#2b2d31"
BORDER = "#3a3d44"
FG = "#e6e6e6"
MUTED = "#9aa0a6"
BLUE = "#3b82f6"
GREEN = "#22c55e"
RED = "#ef4444"
GRAY = "#3a3d44"


def _hex_to_colorref(h):
    r, g, b = int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)
    return r | (g << 8) | (b << 16)


def dark_titlebar(win):
    """Темний системний заголовок (Windows 10 20H1+ / Windows 11) через DwmSetWindowAttribute."""
    if sys.platform != "win32":
        return
    try:
        win.update_idletasks()
        u = ctypes.windll.user32
        hwnd = u.GetParent(win.winfo_id()) or win.winfo_id()
        dwm = ctypes.windll.dwmapi
        one = ctypes.c_int(1)
        for attr in (20, 19):   # DWMWA_USE_IMMERSIVE_DARK_MODE (нові / старі збірки)
            if dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(one), 4) == 0:
                break
        for attr, color in ((35, BG), (36, FG), (34, BORDER)):   # Windows 11: заголовок, текст, рамка
            val = ctypes.c_int(_hex_to_colorref(color))
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), 4)
        u.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x27)   # перемалювати рамку
    except Exception:
        pass


class RoundButton(tk.Canvas):
    def __init__(self, parent, text, command, color=GRAY, fg="white", width=200, height=34,
                 radius=12, font=("Segoe UI", 10, "bold"), bg=BG):
        super().__init__(parent, width=width, height=height, bg=bg, highlightthickness=0, bd=0)
        self.command, self.color, self.fg, self.r = command, color, fg, radius
        self.text, self.font, self.w, self.h = text, font, width, height
        self.hover = self.pressed = False
        self.bind("<Enter>", lambda e: self._set_state(hover=True))
        self.bind("<Leave>", lambda e: self._set_state(hover=False, pressed=False))
        self.bind("<ButtonPress-1>", lambda e: self._set_state(pressed=True))
        self.bind("<ButtonRelease-1>", self._release)
        self.draw()

    def _set_state(self, hover=None, pressed=None):
        if hover is not None:
            self.hover = hover
        if pressed is not None:
            self.pressed = pressed
        self.draw()

    def _release(self, e):
        was = self.pressed
        self._set_state(pressed=False)
        if was and 0 <= e.x <= self.w and 0 <= e.y <= self.h and self.command:
            self.command()

    @staticmethod
    def _shade(color, k):
        r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        f = lambda v: max(0, min(255, int(v * k)))
        return "#%02x%02x%02x" % (f(r), f(g), f(b))

    def draw(self):
        self.delete("all")
        col = self.color
        if self.pressed:
            col = self._shade(col, 0.8)
        elif self.hover:
            col = self._shade(col, 1.15)
        x1, y1, x2, y2, r = 1, 1, self.w - 1, self.h - 1, self.r
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
               x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        self.create_polygon(pts, smooth=True, fill=col, outline=col)
        self.create_text(self.w // 2, self.h // 2, text=self.text, fill=self.fg, font=self.font)

    def set(self, text=None, color=None):
        if text is not None:
            self.text = text
        if color is not None:
            self.color = color
        self.draw()


def style_ttk(root):
    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure("Dark.TCombobox", fieldbackground=PANEL, background=GRAY, foreground=FG,
                 arrowcolor=FG, bordercolor=BORDER, lightcolor=PANEL, darkcolor=PANEL,
                 selectbackground=PANEL, selectforeground=FG, padding=4)
    st.map("Dark.TCombobox", fieldbackground=[("readonly", PANEL)],
           foreground=[("readonly", FG)], background=[("active", BORDER)])
    root.option_add("*TCombobox*Listbox.background", PANEL)
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.option_add("*TCombobox*Listbox.selectBackground", BLUE)
    root.option_add("*TCombobox*Listbox.selectForeground", "white")


def dialog(root, title, text, yes="OK", no=None):
    """Темний модальний діалог. Повертає True/False (для варіанта з двома кнопками)."""
    top = tk.Toplevel(root)
    top.title(title)
    top.configure(bg=BG)
    top.attributes("-topmost", True)
    top.resizable(False, False)
    tk.Label(top, text=text, bg=BG, fg=FG, justify="left", wraplength=360,
             font=("Segoe UI", 10)).pack(padx=20, pady=(18, 12))
    res = {"v": False}
    row = tk.Frame(top, bg=BG)
    row.pack(pady=(0, 16))

    def done(v):
        res["v"] = v
        top.destroy()

    RoundButton(row, yes, lambda: done(True), color=BLUE, width=130).pack(side="left", padx=6)
    if no:
        RoundButton(row, no, lambda: done(False), width=130).pack(side="left", padx=6)
    top.protocol("WM_DELETE_WINDOW", lambda: done(False))
    dark_titlebar(top)
    top.update_idletasks()
    x = root.winfo_rootx() + 40
    y = root.winfo_rooty() + 60
    top.geometry(f"+{x}+{y}")
    top.grab_set()
    root.wait_window(top)
    return res["v"]

"""Transparent window over the board (arrows, icons, evaluation bar) and area selection."""
import ctypes
import sys
import tkinter as tk
import os
import chess
import cv2
import numpy as np

from config import ICON_DIRS
from miniboard import photo

from vision import fr_to_screen

KEY = "#ff00ff"  # this color becomes transparent


class Overlay:
    def __init__(self, root):
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.config(bg=KEY)
        self.canvas = tk.Canvas(self.win, bg=KEY, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        try:
            self.win.attributes("-transparentcolor", KEY)
        except tk.TclError:
            self.win.attributes("-alpha", 0.55)
        self.excluded = False   # True if Windows leaves this window out of screenshots
        self.visible = False
        self._setup_done = False
        self.region = None
        self.off = self.bar_w = 0
        self.win.withdraw()

    def _win32_setup(self):
        if self._setup_done or sys.platform != "win32":
            return
        self._setup_done = True
        try:
            u = ctypes.windll.user32
            hwnd = u.GetParent(self.win.winfo_id()) or self.win.winfo_id()
            style = u.GetWindowLongW(hwnd, -20)
            # WS_EX_LAYERED | WS_EX_TRANSPARENT (click-through) | WS_EX_TOOLWINDOW
            u.SetWindowLongW(hwnd, -20, style | 0x80000 | 0x20 | 0x80)
            # WDA_EXCLUDEFROMCAPTURE (Windows 10 2004+): the overlay is not captured
            self.excluded = bool(u.SetWindowDisplayAffinity(hwnd, 0x11))
        except Exception:
            pass

    def place(self, region, bar=False):
        """Covers the board; with bar=True also a strip for the evaluation bar on its left."""
        self.region = region
        x, y, w, h = region
        self.bar_w = max(18, int(w * 0.05)) if bar else 0
        extra = self.bar_w + 4 if bar else 0
        left = 0
        if sys.platform == "win32":
            left = ctypes.windll.user32.GetSystemMetrics(76)   # left edge of all monitors
        if x - extra < left:       # no room: draw the bar over the left edge of the board
            extra = 0
        self.off = extra
        self.win.geometry(f"{w + extra}x{h}+{x - extra}+{y}")

    def show(self):
        if self.region:
            self.win.deiconify()
            self.win.lift()
            self.win.update_idletasks()
            self._win32_setup()
            self.visible = True

    def hide(self):
        self.win.withdraw()
        self.visible = False

    def clear(self):
        self.canvas.delete("all")

    def draw_confirm(self, text="Is this the board?"):
        """Outline of the detected area: green frame, 8x8 grid and a caption."""
        self.clear()
        if not self.region:
            return
        _, _, w, h = self.region
        o = self.off
        for i in range(1, 8):
            self.canvas.create_line(o + i * w / 8, 0, o + i * w / 8, h, fill="#22c55e", dash=(3, 5))
            self.canvas.create_line(o, i * h / 8, o + w, i * h / 8, fill="#22c55e", dash=(3, 5))
        self.canvas.create_rectangle(o + 2, 2, o + w - 2, h - 2, outline="#22c55e", width=4)
        t = self.canvas.create_text(o + w // 2, h // 2, text=text, fill="white",
                                    font=("Segoe UI", 18, "bold"))
        bx = self.canvas.bbox(t)
        bg = self.canvas.create_rectangle(bx[0] - 10, bx[1] - 6, bx[2] + 10, bx[3] + 6,
                                          fill="#111111", outline="#22c55e")
        self.canvas.tag_lower(bg, t)

    def _icon(self, kind, size):
        """icons/<kind>.png scaled to size, or None."""
        if not hasattr(self, "icons"):
            self.icons = {}
        if (kind, size) not in self.icons:
            image = None
            for folder in ICON_DIRS:
                try:
                    data = np.fromfile(os.path.join(folder, kind + ".png"), np.uint8)
                    bgra = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
                    if bgra.shape[2] == 3:
                        bgra = cv2.cvtColor(bgra, cv2.COLOR_BGR2BGRA)
                    image = photo(bgra, size)
                    break
                except Exception:
                    continue
            self.icons[(kind, size)] = image
        return self.icons[(kind, size)]

    def _dashed(self, x0, y0, x1, y1, width):
        """Red dashed line drawn as segments (Windows Tk cannot dash thick lines)."""
        length = max(abs(x1 - x0), abs(y1 - y0))
        for start in range(0, int(length), 14):
            a, b = start / length, min(start + 8, length) / length
            self.canvas.create_line(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a,
                                    x0 + (x1 - x0) * b, y0 + (y1 - y0) * b,
                                    fill="#ff0000", width=width)

    def draw_grid(self):
        """Debug mode: recognized board bounds (thick) and squares (thin)."""
        _, _, w, h = self.region
        o = self.off
        for i in range(1, 8):
            self._dashed(o + i * w / 8, 0, o + i * w / 8, h, 1)
            self._dashed(o, i * h / 8, o + w, i * h / 8, 1)
        for line in ((2, 2, w - 2, 2), (2, h - 2, w - 2, h - 2), (2, 2, 2, h - 2),
                     (w - 2, 2, w - 2, h - 2)):
            self._dashed(o + line[0], line[1], o + line[2], line[3], 5)

    def draw(self, view, white_bottom, show_bar):
        """view: the dict produced by engine_view.analyze()."""
        self.clear()
        if not self.region:
            return
        _, _, w, h = self.region
        sw, sh, o = w / 8, h / 8, self.off
        s = min(sw, sh)
        cv = self.canvas

        def cell(sq):
            r, c = fr_to_screen(chess.square_file(sq), chess.square_rank(sq), white_bottom)
            return o + c * sw, r * sh

        for sq, color in view["squares"]:
            x, y = cell(sq)
            cv.create_rectangle(x + 2, y + 2, x + sw - 2, y + sh - 2, outline=color, width=4)
        for move, color, k in view["arrows"]:
            (x0, y0), (x1, y1) = cell(move.from_square), cell(move.to_square)
            cv.create_line(x0 + sw / 2, y0 + sh / 2, x1 + sw / 2, y1 + sh / 2, fill=color,
                           width=max(3, s * 0.16 * k), arrow=tk.LAST,
                           arrowshape=(s * 0.45 * k, s * 0.5 * k, s * 0.2 * k))
        if view["icon"]:
            sq, symbol, color, kind = view["icon"]
            x, y = cell(sq)
            r = max(9, s * 0.2)
            cx = min(max(x + sw, o + r), o + w - r)
            cy = min(max(y, r), h - r)
            image = self._icon(kind, int(2 * r))
            if image:
                cv.create_image(cx, cy, image=image)
            else:
                cv.create_oval(cx - r, cy - r, cx + r, cy + r, fill=color, outline="white", width=2)
                cv.create_text(cx, cy, text=symbol, fill="white",
                               font=("Segoe UI", -int(r * 1.15), "bold"))
        if show_bar and self.bar_w:
            self._draw_bar(view["eval"], white_bottom, h)

    def _draw_bar(self, evaluation, white_bottom, h):
        white, label = evaluation
        bw, cv = self.bar_w, self.canvas
        part = h * min(0.97, max(0.03, white))
        cv.create_rectangle(0, 0, bw, h, fill="#403d39", outline="")
        y0, y1 = (h - part, h) if white_bottom else (0, part)
        cv.create_rectangle(0, y0, bw, y1, fill="#f0f0f0", outline="")
        cv.create_line(0, h / 2, bw, h / 2, fill="#888888")
        # the label sits at the end of the side that is ahead
        at_bottom = (white >= 0.5) == white_bottom
        cv.create_text(bw / 2, h - 10 if at_bottom else 10, text=label,
                       fill="#202020" if white >= 0.5 else "#f0f0f0",
                       font=("Segoe UI", -max(9, int(bw * 0.4)), "bold"))


def select_region(root):
    """Full-screen translucent window: the user drags a rectangle around the board."""
    top = tk.Toplevel(root)
    top.attributes("-fullscreen", True)
    top.attributes("-alpha", 0.35)
    top.attributes("-topmost", True)
    top.config(cursor="cross")
    cv = tk.Canvas(top, bg="black", highlightthickness=0)
    cv.pack(fill="both", expand=True)
    top.update_idletasks()
    cv.create_text(top.winfo_width() // 2, 40, fill="white", font=("Segoe UI", 16, "bold"),
                   text="Drag around the board exactly along the edges of the squares.  Esc — cancel")
    st, res = {}, {}

    def down(e):
        st.update(x=e.x_root, y=e.y_root, cx=e.x, cy=e.y,
                  rect=cv.create_rectangle(e.x, e.y, e.x, e.y, outline="red", width=3))

    def drag(e):
        if "rect" in st:
            cv.coords(st["rect"], st["cx"], st["cy"], e.x, e.y)

    def up(e):
        if "x" not in st:
            return
        x0, x1 = sorted((st["x"], e.x_root))
        y0, y1 = sorted((st["y"], e.y_root))
        if x1 - x0 > 40 and y1 - y0 > 40:
            res["r"] = (x0, y0, x1 - x0, y1 - y0)
        top.destroy()

    cv.bind("<ButtonPress-1>", down)
    cv.bind("<B1-Motion>", drag)
    cv.bind("<ButtonRelease-1>", up)
    top.bind("<Escape>", lambda e: top.destroy())
    top.focus_force()
    top.grab_set()
    root.wait_window(top)
    return res.get("r")

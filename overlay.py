"""Прозоре вікно поверх дошки (стрілка найкращого ходу) і вибір області екрана."""
import ctypes
import sys
import tkinter as tk
import chess

from vision import fr_to_screen

KEY = "#ff00ff"  # колір, який стає прозорим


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
        self.excluded = False   # True, якщо Windows не включає вікно у скріншоти
        self.visible = False
        self._setup_done = False
        self.region = None
        self.win.withdraw()

    def _win32_setup(self):
        if self._setup_done or sys.platform != "win32":
            return
        self._setup_done = True
        try:
            u = ctypes.windll.user32
            hwnd = u.GetParent(self.win.winfo_id()) or self.win.winfo_id()
            style = u.GetWindowLongW(hwnd, -20)
            # WS_EX_LAYERED | WS_EX_TRANSPARENT (кліки проходять крізь) | WS_EX_TOOLWINDOW
            u.SetWindowLongW(hwnd, -20, style | 0x80000 | 0x20 | 0x80)
            # WDA_EXCLUDEFROMCAPTURE (Windows 10 2004+): оверлей не потрапляє у скріншот
            self.excluded = bool(u.SetWindowDisplayAffinity(hwnd, 0x11))
        except Exception:
            pass

    def place(self, region):
        self.region = region
        x, y, w, h = region
        self.win.geometry(f"{w}x{h}+{x}+{y}")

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

    def draw_confirm(self, text="Це дошка?"):
        """Контур знайденої області: зелена рамка, сітка 8x8 і підпис — для підтвердження."""
        self.clear()
        if not self.region:
            return
        _, _, w, h = self.region
        for i in range(1, 8):
            self.canvas.create_line(i * w / 8, 0, i * w / 8, h, fill="#22c55e", dash=(3, 5))
            self.canvas.create_line(0, i * h / 8, w, i * h / 8, fill="#22c55e", dash=(3, 5))
        self.canvas.create_rectangle(2, 2, w - 2, h - 2, outline="#22c55e", width=4)
        t = self.canvas.create_text(w // 2, h // 2, text=text, fill="white",
                                    font=("Segoe UI", 18, "bold"))
        bx = self.canvas.bbox(t)
        bg = self.canvas.create_rectangle(bx[0] - 10, bx[1] - 6, bx[2] + 10, bx[3] + 6,
                                          fill="#111111", outline="#22c55e")
        self.canvas.tag_lower(bg, t)

    def draw(self, move, white_bottom, text, good):
        self.clear()
        if not self.region:
            return
        _, _, w, h = self.region
        sw, sh = w / 8, h / 8
        color = "#22c55e" if good else "#f59e0b"

        def center(sq):
            r, c = fr_to_screen(chess.square_file(sq), chess.square_rank(sq), white_bottom)
            return (c + 0.5) * sw, (r + 0.5) * sh, c, r

        if move:
            x0, y0, c0, r0 = center(move.from_square)
            x1, y1, c1, r1 = center(move.to_square)
            for c, r in ((c0, r0), (c1, r1)):
                self.canvas.create_rectangle(c * sw + 2, r * sh + 2, (c + 1) * sw - 2,
                                             (r + 1) * sh - 2, outline=color, width=4)
            s = min(sw, sh)
            self.canvas.create_line(x0, y0, x1, y1, fill=color, width=max(4, s * 0.16),
                                    arrow=tk.LAST, arrowshape=(s * 0.45, s * 0.5, s * 0.2))
        t = self.canvas.create_text(8, 6, anchor="nw", text=text, fill="white",
                                    font=("Segoe UI", 11, "bold"))
        bx = self.canvas.bbox(t)
        bg = self.canvas.create_rectangle(bx[0] - 4, bx[1] - 2, bx[2] + 4, bx[3] + 2,
                                          fill="#111111", outline=color)
        self.canvas.tag_lower(bg, t)


def select_region(root):
    """Повноекранне напівпрозоре вікно: користувач обводить дошку мишею."""
    top = tk.Toplevel(root)
    top.attributes("-fullscreen", True)
    top.attributes("-alpha", 0.35)
    top.attributes("-topmost", True)
    top.config(cursor="cross")
    cv = tk.Canvas(top, bg="black", highlightthickness=0)
    cv.pack(fill="both", expand=True)
    top.update_idletasks()
    cv.create_text(top.winfo_width() // 2, 40, fill="white", font=("Segoe UI", 16, "bold"),
                   text="Обведіть дошку мишею точно по краях клітинок.  Esc — скасувати")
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

"""Debug window: what the tool sees (the same images Diagnostics saves) plus recognition data."""
import base64
import tkinter as tk

import cv2

from ui import BG, FG, dark_titlebar

SIZE = 320


def annotate(rec, img):
    """(copy of the board image with the grid and recognized pieces, brightness threshold)."""
    occ, thr = rec.scan(img)
    syms = rec.classify(occ, thr)
    out = img.copy()
    h, w = out.shape[:2]
    for r in range(8):
        for c in range(8):
            x0, y0 = int(c * w / 8), int(r * h / 8)
            cv2.rectangle(out, (x0, y0), (int((c + 1) * w / 8), int((r + 1) * h / 8)),
                          (128, 128, 128), 1)
            if (r, c) in occ:
                cv2.putText(out, f"{syms[(r, c)]} {occ[(r, c)][3]:.0f}", (x0 + 4, y0 + 18),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 255), 2)
    return out, thr


class DebugWindow:
    def __init__(self, root, on_close):
        self.win = tk.Toplevel(root)
        self.win.title("Debug")
        self.win.configure(bg=BG)
        self.win.protocol("WM_DELETE_WINDOW", on_close)
        row = tk.Frame(self.win, bg=BG)
        row.pack(padx=8, pady=8)
        self.images = [tk.Label(row, bg=BG), tk.Label(row, bg=BG)]
        for label in self.images:
            label.pack(side="left", padx=4)
        self.text = tk.Label(self.win, text="Waiting for a screenshot…", bg=BG, fg=FG,
                             justify="left", wraplength=2 * SIZE, font=("Consolas", 9))
        self.text.pack(anchor="w", padx=12, pady=(0, 8))
        dark_titlebar(self.win)

    def update(self, raw, annotated, text):
        for label, img in zip(self.images, (raw, annotated)):
            small = cv2.resize(img, (SIZE, SIZE), interpolation=cv2.INTER_AREA)
            label.image = tk.PhotoImage(
                data=base64.b64encode(cv2.imencode(".png", small)[1].tobytes()))
            label.config(image=label.image)
        self.text.config(text=text)

    def close(self):
        self.win.destroy()

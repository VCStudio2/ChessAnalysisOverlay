"""Editable mini board: drag pieces on it, from the palette onto it, or off it to remove."""
import base64
import tkinter as tk

import chess
import cv2

from ui import BG, MUTED
from vision import fr_to_screen, screen_to_fr

SQ = 32
LIGHT, DARK = "#eeeed2", "#769656"
GLYPHS = dict(zip("KQRBNPkqrbnp", "♔♕♖♗♘♙♚♛♜♝♞♟"))


def photo(bgra, size):
    """BGRA array -> tk image with hard-edged transparency."""
    img = cv2.resize(bgra, (size, size), interpolation=cv2.INTER_AREA)
    img[:, :, 3] = (img[:, :, 3] > 127) * 255
    return tk.PhotoImage(data=base64.b64encode(cv2.imencode(".png", img)[1].tobytes()))


class MiniBoard(tk.Frame):
    def __init__(self, parent, on_edit):
        super().__init__(parent, bg=BG)
        self.on_edit = on_edit
        self.pieces, self.wb = {}, True
        self.sprites, self.source = {}, None
        self.drag = None          # (symbol, origin square or None for the palette)
        self.board = self._canvas(8 * SQ, 8 * SQ, 0)
        self.palette = self._canvas(2 * SQ, 6 * SQ, 1)
        self.draw()

    def _canvas(self, w, h, column):
        cv = tk.Canvas(self, width=w, height=h, bg=BG, highlightthickness=0, cursor="hand2")
        cv.grid(row=0, column=column, sticky="n", padx=(0, 8))
        cv.bind("<ButtonPress-1>", self.press)
        cv.bind("<B1-Motion>", self.motion)
        cv.bind("<ButtonRelease-1>", self.release)
        return cv

    def show(self, pieces, wb, sprites):
        if sprites is not self.source:   # new templates: rebuild the images
            self.source = sprites
            self.sprites = {s: photo(a, SQ) for s, a in (sprites or {}).items()}
        self.wb = wb
        if not self.drag:
            self.pieces = dict(pieces)
            self.draw()

    def _piece(self, cv, sym, x, y, tag="piece"):
        if sym in self.sprites:
            cv.create_image(x, y, image=self.sprites[sym], tags=tag)
        else:
            cv.create_text(x, y, text=GLYPHS[sym], fill="#000000", tags=tag,
                           font=("Segoe UI Symbol", -int(SQ * 0.8)))

    def draw(self):
        cv = self.board
        cv.delete("all")
        for r in range(8):
            for c in range(8):
                cv.create_rectangle(c * SQ, r * SQ, (c + 1) * SQ, (r + 1) * SQ, width=0,
                                    fill=LIGHT if (r + c) % 2 == 0 else DARK)
        for sq, sym in self.pieces.items():
            r, c = fr_to_screen(chess.square_file(sq), chess.square_rank(sq), self.wb)
            self._piece(cv, sym, c * SQ + SQ / 2, r * SQ + SQ / 2)
        p = self.palette
        p.delete("all")
        for i, sym in enumerate("KQRBNPkqrbnp"):
            col, row = divmod(i, 6)
            p.create_rectangle(col * SQ, row * SQ, (col + 1) * SQ, (row + 1) * SQ,
                               fill=DARK if (row + col) % 2 else LIGHT, outline=MUTED)
            self._piece(p, sym, col * SQ + SQ / 2, row * SQ + SQ / 2)

    def _square(self, x, y):
        """Board square under root-window coordinates, or None."""
        c = (x - self.board.winfo_rootx()) // SQ
        r = (y - self.board.winfo_rooty()) // SQ
        if 0 <= c < 8 and 0 <= r < 8:
            return chess.square(*screen_to_fr(r, c, self.wb))
        return None

    def press(self, e):
        if e.widget is self.board:
            sq = self._square(e.x_root, e.y_root)
            if sq in self.pieces:
                self.drag = (self.pieces.pop(sq), sq)
                self.draw()
        else:
            i = (e.x // SQ) * 6 + e.y // SQ
            if 0 <= i < 12:
                self.drag = ("KQRBNPkqrbnp"[i], None)
        self.motion(e)

    def motion(self, e):
        if not self.drag:
            return
        self.board.delete("drag")
        self._piece(self.board, self.drag[0], e.x_root - self.board.winfo_rootx(),
                    e.y_root - self.board.winfo_rooty(), "drag")

    def release(self, e):
        if not self.drag:
            return
        (sym, origin), self.drag = self.drag, None
        target = self._square(e.x_root, e.y_root)
        if target is not None:
            if sym in "Kk":   # only one king of each color
                self.pieces = {s: p for s, p in self.pieces.items() if p != sym}
            self.pieces[target] = sym
        self.draw()
        if target != origin:   # dropped elsewhere, or a board piece removed
            self.on_edit(dict(self.pieces))

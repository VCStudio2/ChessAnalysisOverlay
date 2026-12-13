"""Piece recognition on a board image.

Without calibration:
  * occupancy and silhouette come from the difference to the square's background;
  * piece color comes from the brightness inside the silhouette;
  * piece type comes from kNN on the silhouette (font glyphs, shapes.npz).
When the starting position appears, the tool takes reference images from your own game
(auto-calibration) and compares against them, which is more accurate than silhouettes.
Manual calibration remains as an optional fallback.
"""
import os
import numpy as np
import cv2

from shapefeat import TYPES, fill_silhouette, shape_feature, bbox_height_frac

SQ = 64      # square size after scaling
M = 5        # width of the edge used to estimate the background
DIFF = 45.0  # color difference threshold from the background
MIN_HEIGHT = 0.46   # a piece is at least 46% of the square height (drops move-hint dots)
DEFAULT_OCC = 0.10  # occupancy threshold without calibration
SHAPES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shapes.npz")

# Starting position from White's side: row 0 = 8th rank.
START_ROWS = ["rnbqkbnr", "pppppppp", "........", "........",
              "........", "........", "PPPPPPPP", "RNBQKBNR"]


def screen_to_fr(row, col, white_bottom):
    """Screen cell (row from the top, column from the left) -> (file 0..7, rank 0..7)."""
    return (col, 7 - row) if white_bottom else (7 - col, row)


def fr_to_screen(file, rank, white_bottom):
    return (7 - rank, file) if white_bottom else (rank, 7 - file)


def split_board(img):
    h, w = img.shape[:2]
    cells = {}
    for r in range(8):
        for c in range(8):
            y0, y1 = round(r * h / 8), round((r + 1) * h / 8)
            x0, x1 = round(c * w / 8), round((c + 1) * w / 8)
            cells[(r, c)] = cv2.resize(img[y0:y1, x0:x1], (SQ, SQ),
                                       interpolation=cv2.INTER_AREA)
    return cells


def features(cell):
    f = cell.astype(np.float32)
    ring = np.concatenate([
        f[:M].reshape(-1, 3), f[-M:].reshape(-1, 3),
        f[M:-M, :M].reshape(-1, 3), f[M:-M, -M:].reshape(-1, 3)])
    bg = np.median(ring, axis=0)
    inner = f[M:-M, M:-M]
    mask = np.linalg.norm(inner - bg, axis=2) > DIFF
    return inner, mask


def luminance(inner, filled):
    """Piece brightness: 75th percentile over the silhouette without its mixed edge pixels.
    The dark outline of a white piece covers the smaller part of it, so white pieces stay
    light and black pieces stay dark."""
    core = cv2.erode(filled.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    px = inner[core] if core.sum() >= 15 else inner[filled]
    return float(np.percentile(px @ np.array([0.114, 0.587, 0.299], np.float32), 75))


def color_threshold(lums):
    """Black/white threshold: the middle of the largest gap in the sorted brightness values."""
    a = np.sort(np.asarray(lums, np.float32))
    if len(a) < 2:
        return 128.0
    gaps = np.diff(a)
    i = int(np.argmax(gaps))
    t = float((a[i] + a[i + 1]) / 2)
    return 128.0 if gaps[i] < 25 or not 90 <= t <= 170 else t


class ShapeClassifier:
    def __init__(self, path):
        d = np.load(path)
        self.X, self.y = d["X"], d["y"].astype(int)

    def scores(self, f, k=9):
        d = ((self.X - f) ** 2).sum(axis=1)
        idx = np.argpartition(d, k)[:k]
        w = 1.0 / (d[idx] + 1e-3)
        s = np.zeros(len(TYPES), np.float32)
        np.add.at(s, self.y[idx], w)
        return s / s.sum()


class Recognizer:
    def __init__(self):
        self.sprites = {}
        self.symbols = []
        self.imgs = None
        self.masks = None
        self.tlum = None
        self.occ_thr = DEFAULT_OCC
        self.shape = ShapeClassifier(SHAPES) if os.path.isfile(SHAPES) else None
        self.last_mode = "—"

    @property
    def ready(self):
        """Are there templates (manual or auto-learned)."""
        return bool(self.symbols)

    # ---------- scanning ----------
    def scan(self, img):
        occupied = {}
        for pos, cell in split_board(img).items():
            inner, mask = features(cell)
            if mask.mean() < self.occ_thr:
                continue
            filled = fill_silhouette(mask)
            if bbox_height_frac(filled) < MIN_HEIGHT:
                continue
            occupied[pos] = (inner, mask, filled, luminance(inner, filled))
        thr = color_threshold([v[3] for v in occupied.values()])
        return occupied, thr

    # ---------- calibration ----------
    def calibrate(self, img, white_bottom):
        """Takes reference images of the pieces from the starting position (32 pieces)."""
        syms, imgs, fills, lums, empty_fr, piece_fr = [], [], [], [], [], []
        for (r, c), cell in split_board(img).items():
            f, rank = screen_to_fr(r, c, white_bottom)
            sym = START_ROWS[7 - rank][f]
            inner, mask = features(cell)
            if sym == ".":
                empty_fr.append(mask.mean())
                continue
            filled = fill_silhouette(mask)
            syms.append(sym)
            imgs.append(inner)
            fills.append(filled)
            lums.append(luminance(inner, filled))
            piece_fr.append(mask.mean())
        if min(piece_fr) <= max(empty_fr):
            raise ValueError(
                "Could not tell pieces from empty squares. Check that the area outlines "
                "the board exactly and that it shows the starting position.")
        self.occ_thr = max(0.05, (min(piece_fr) + max(empty_fr)) / 2)
        self.capture_sprites(img, white_bottom)
        self._set_templates(syms, np.stack(imgs), np.stack(fills), np.array(lums, np.float32))

    def capture_sprites(self, img, white_bottom):
        """Cut-out pictures of the pieces (BGRA) from the starting position, for the mini board."""
        sprites = {}
        for (r, c), cell in split_board(img).items():
            f, rank = screen_to_fr(r, c, white_bottom)
            sym = START_ROWS[7 - rank][f]
            if sym == "." or sym in sprites:
                continue
            _, mask = features(cell)
            alpha = np.zeros((SQ, SQ), np.uint8)
            alpha[M:-M, M:-M] = fill_silhouette(mask).astype(bool) * 255
            sprites[sym] = np.dstack([cell, alpha])
        self.sprites = sprites

    def _set_templates(self, syms, imgs, fills, lums):
        self.symbols, self.imgs, self.masks, self.tlum = syms, imgs, fills, lums

    def autolearn(self, img):
        """If the board shows the starting position, learns templates. Returns white_bottom or None."""
        occ, thr = self.scan(img)
        if len(occ) != 32:
            return None
        if {r for (r, c) in occ} != {0, 1, 6, 7} or \
                any(sum(1 for (r, c) in occ if r == row) != 8 for row in (0, 1, 6, 7)):
            return None
        top = np.mean([v[3] for (r, c), v in occ.items() if r < 2])
        bottom = np.mean([v[3] for (r, c), v in occ.items() if r > 5])
        if abs(top - bottom) < 40:
            return None
        white_bottom = bottom > top   # lighter pieces are White
        try:
            self.calibrate(img, white_bottom)
        except ValueError:
            return None
        return white_bottom

    def save(self, path):
        np.savez_compressed(path, symbols=np.array(self.symbols), imgs=self.imgs,
                            filled=self.masks, lums=self.tlum, thr=np.array([self.occ_thr]),
                            version=np.array([2]),
                            **{f"sprite_{'w' if s.isupper() else 'b'}{s}": a
                               for s, a in self.sprites.items()})

    def load(self, path):
        d = np.load(path)
        if "version" not in d.files:
            raise ValueError("old calibration format")
        self.occ_thr = float(d["thr"][0])
        self.sprites = {k[-1]: d[k] for k in d.files if k.startswith("sprite_")}
        self._set_templates([str(s) for s in d["symbols"]], d["imgs"], d["filled"], d["lums"])

    def forget(self):
        self.symbols, self.imgs, self.masks, self.tlum = [], None, None, None
        self.occ_thr = DEFAULT_OCC
        self.sprites = {}

    # ---------- recognition ----------
    def recognize(self, img):
        """Returns {(row, column): piece symbol}."""
        occ, thr = self.scan(img)
        return self.classify(occ, thr)

    def classify(self, occ, thr):
        out = {}
        if self.ready:
            self.last_mode = "templates"
            for pos, (inner, _, filled, lum) in occ.items():
                inter = self.masks & filled
                n_inter = inter.sum(axis=(1, 2))
                iou = n_inter / np.maximum((self.masks | filled).sum(axis=(1, 2)), 1)
                cdiff = (np.abs(self.imgs - inner).mean(axis=3) * inter).sum(axis=(1, 2))
                cdiff = cdiff / np.maximum(n_inter, 1) / 255.0
                score = iou - cdiff - 0.6 * np.abs(self.tlum - lum) / 255.0
                out[pos] = self.symbols[int(np.argmax(score))]
            return out
        if self.shape is None:
            raise RuntimeError("shapes.npz is missing - run manual calibration.")
        self.last_mode = "silhouettes"
        scores = {}
        for pos, (_, _, filled, lum) in occ.items():
            f = shape_feature(filled)
            scores[pos] = self.shape.scores(f) if f is not None else np.full(6, 1 / 6, np.float32)
        white_of = {pos: v[3] > thr for pos, v in occ.items()}
        for pos, s in scores.items():
            s = s.copy()
            if pos[0] in (0, 7):          # no pawns on the 1st and 8th ranks
                s[TYPES.index("P")] = -1
            scores[pos] = s
        kinds = {pos: int(np.argmax(s)) for pos, s in scores.items()}
        # exactly one king of each color
        k = TYPES.index("K")
        for color in (True, False):
            cells = [p for p in kinds if white_of[p] == color]
            kings = [p for p in cells if kinds[p] == k]
            if len(kings) > 1:
                keep = max(kings, key=lambda p: scores[p][k])
                for p in kings:
                    if p != keep:
                        s = scores[p].copy(); s[k] = -1
                        kinds[p] = int(np.argmax(s))
            elif not kings:
                cand = [p for p in cells if kinds[p] != TYPES.index("P")] or cells
                if cand:
                    kinds[max(cand, key=lambda p: scores[p][k])] = k
        for pos, t in kinds.items():
            ch = TYPES[t]
            out[pos] = ch if white_of[pos] else ch.lower()
        return out

"""Автопошук шахової дошки на скріншоті: сітка 8x8 однакових квадратів двох чергових кольорів.

Метод: беремо найчастіші суцільні кольори екрана, для кожного знаходимо зв'язні плями
майже квадратної форми (клітинка з фігурою теж лишається плямою з тим самим описаним
прямокутником), а потім шукаємо серед них решітку 8x8, де кольори чергуються як на шахівниці.
"""
import numpy as np
import cv2


def _candidates(img):
    h, w = img.shape[:2]
    small = img[::3, ::3].astype(np.int32)
    key_small = small[..., 0] | (small[..., 1] << 8) | (small[..., 2] << 16)
    vals, counts = np.unique(key_small.ravel(), return_counts=True)
    order = np.argsort(counts)[::-1][:40]
    keys = [(int(vals[i])) for i in order if counts[i] >= 150]
    full = img.astype(np.int32)
    key = full[..., 0] | (full[..., 1] << 8) | (full[..., 2] << 16)
    out = []
    lo, hi = 24, min(400, min(h, w) // 8 + 1)
    for k in keys:
        mask = (key == k).astype(np.uint8)
        n, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
        for x, y, bw, bh, area in stats[1:]:
            if lo <= bw <= hi and abs(bw - bh) <= max(2, 0.04 * bw) and area >= 0.35 * bw * bh:
                out.append((int(x), int(y), int(bw), int(bh), k))
    return out


def find_board(img):
    """img — BGR-скріншот. Повертає (x, y, розмір) квадратної області дошки або None."""
    cands = _candidates(img)
    if len(cands) < 18:
        return None
    arr = np.array([(c[0], c[1], c[2]) for c in cands], np.float32)
    colors = [c[4] for c in cands]
    best, best_score = None, 0
    seen_anchor = set()
    for i, (ax, ay, aw) in enumerate(arr):
        akey = (int(ax) // 3, int(ay) // 3, int(aw))
        if akey in seen_anchor:
            continue
        seen_anchor.add(akey)
        same = np.abs(arr[:, 2] - aw) <= 2
        dx = (arr[:, 0] - ax) / aw
        dy = (arr[:, 1] - ay) / aw
        ix, iy = np.rint(dx), np.rint(dy)
        ok = same & (np.abs(dx - ix) < 0.16) & (np.abs(dy - iy) < 0.16) & \
            (np.abs(ix) <= 7) & (np.abs(iy) <= 7)
        idx = np.nonzero(ok)[0]
        if len(idx) < 18:
            continue
        cells = {}
        for j in idx:
            cells[(int(ix[j]), int(iy[j]))] = (colors[j], j)
        xs = [c[0] for c in cells]
        ys = [c[1] for c in cells]
        for wx in range(min(xs), max(xs) - 6 + 1 if max(xs) - min(xs) >= 7 else min(xs) + 1):
            for wy in range(min(ys), max(ys) - 6 + 1 if max(ys) - min(ys) >= 7 else min(ys) + 1):
                win = {c: v for c, v in cells.items()
                       if wx <= c[0] < wx + 8 and wy <= c[1] < wy + 8}
                if len(win) < 18:
                    continue
                score, dom = 0, []
                for par in (0, 1):
                    cols = [v[0] for c, v in win.items() if (c[0] + c[1]) % 2 == par]
                    if not cols:
                        break
                    vals, cnt = np.unique(cols, return_counts=True)
                    dom.append(vals[np.argmax(cnt)])
                    score += int(cnt.max())
                if len(dom) == 2 and dom[0] != dom[1] and score > best_score:
                    best_score, best = score, (wx, wy, win, aw)
    if best is None or best_score < 18:
        return None
    wx, wy, win, aw = best
    # уточнення кроку решітки лінійною регресією (описаний прямокутник трохи менший за клітинку)
    gi = np.array([c for c in win], np.float32)
    px_ = np.array([arr[v[1]][0] for v in win.values()], np.float32)
    py_ = np.array([arr[v[1]][1] for v in win.values()], np.float32)
    pw = float(np.median([arr[v[1]][2] for v in win.values()]))
    fx = np.polyfit(gi[:, 0], px_, 1) if len(set(gi[:, 0])) > 1 else (aw, px_[0])
    fy = np.polyfit(gi[:, 1], py_, 1) if len(set(gi[:, 1])) > 1 else (aw, py_[0])
    pitch = float((fx[0] + fy[0]) / 2)
    if abs(pitch - pw) > 3:
        pitch = pw
    inset = (pitch - pw) / 2
    size = int(round(8 * pitch))
    x = int(round(fx[1] + wx * pitch - inset))
    y = int(round(fy[1] + wy * pitch - inset))
    h, w = img.shape[:2]
    if x < 0 or y < 0 or x + size > w + 2 or y + size > h + 2:
        return None
    return x, y, size

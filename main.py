"""Chess Overlay Analyzer — main window.

Loop: every N seconds a screenshot of the board area is saved to a temporary PNG,
read back and deleted immediately, the position is recognized and analyzed,
and the best move is drawn as an overlay on top of the board.
"""
import ctypes
import json
import os
import queue
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk
from tkinter import filedialog

if sys.platform == "win32":  # physical pixels, so that tk and screenshot coordinates match
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

import chess
import cv2
import mss
import mss.tools
import numpy as np

from analysis import Analyzer
from boardfind import find_board
from overlay import Overlay, select_region
from ui import (BG, PANEL, BORDER, FG, MUTED, BLUE, GREEN, RED, GRAY, RoundButton,
                dark_titlebar, style_ttk, dialog)
from vision import Recognizer, screen_to_fr, START_ROWS

# config.json, calibration.npz, diag and stockfish live next to the exe (or the script)
APP_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False)
                                           else __file__))
CONFIG = os.path.join(APP_DIR, "config.json")
CALIB = os.path.join(APP_DIR, "calibration.npz")

ORIENT = {"Auto": "auto", "White at bottom": "white", "Black at bottom": "black"}
SIDE = {"Auto": "auto", "White": "white", "Black": "black"}
MODE_NAMES = {"зразки": "templates", "силуети": "silhouettes"}   # Recognizer.last_mode values
START_MAP = {chess.square(f, 7 - r): ch for r, row in enumerate(START_ROWS)
             for f, ch in enumerate(row) if ch != "."}


def capture(region):
    """Screenshot to a temporary file -> image -> the file is deleted."""
    x, y, w, h = region
    fd, path = tempfile.mkstemp(prefix="chess_shot_", suffix=".png")
    os.close(fd)
    try:
        with mss.mss() as sct:
            shot = sct.grab({"left": x, "top": y, "width": w, "height": h})
            mss.tools.to_png(shot.rgb, shot.size, output=path)
        # imdecode instead of imread — also works with non-ASCII paths
        return cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def capture_monitors():
    """Screenshots of all monitors, in memory only (nothing is written to disk): [(image, left, top)]."""
    out = []
    with mss.mss() as sct:
        for mon in sct.monitors[1:]:
            shot = sct.grab(mon)
            out.append((np.ascontiguousarray(np.array(shot)[:, :, :3]), mon["left"], mon["top"]))
    return out


def find_engine():
    """Looks for stockfish*.exe (or stockfish* on Linux/macOS) in the app folder and its subfolders."""
    for dirpath, dirs, files in os.walk(APP_DIR):
        if dirpath[len(APP_DIR):].count(os.sep) >= 3:   # do not dive deep (the exe may sit in Downloads)
            dirs[:] = []
        for name in sorted(files):
            low = name.lower()
            if low.startswith("stockfish") and (low.endswith(".exe") or
                                                (sys.platform != "win32" and "." not in low)):
                return os.path.join(dirpath, name)
    return ""


GLYPHS = {"K": "♔", "Q": "♕", "R": "♖", "B": "♗", "N": "♘", "P": "♙",
          "k": "♚", "q": "♛", "r": "♜", "b": "♝", "n": "♞", "p": "♟"}


def board_text(pieces, white_bottom):
    """Text mini-board of the recognized position (to spot recognition errors at a glance)."""
    rows = []
    for r in range(8):
        line = ""
        for c in range(8):
            f, rk = screen_to_fr(r, c, white_bottom)
            sym = pieces.get(chess.square(f, rk))
            line += (GLYPHS[sym] if sym else ("·" if (r + c) % 2 == 0 else " ")) + " "
        rows.append(line.rstrip())
    return "\n".join(rows)


def track_board(prev, pieces):
    """Finds which 1–2 legal moves turn the previous position into the new piece placement.
    This pins down the side to move exactly, even if both you and the bot moved between screenshots."""
    target = build_board(pieces, chess.WHITE).board_fen()
    if prev.board_fen() == target:
        return prev.copy()
    b = prev.copy()
    for m1 in list(b.legal_moves):
        b.push(m1)
        if b.board_fen() == target:
            return b
        for m2 in list(b.legal_moves):
            b.push(m2)
            if b.board_fen() == target:
                return b
            b.pop()
        b.pop()
    return None


def build_board(pieces, turn):
    b = chess.Board(None)
    for sq, sym in pieces.items():
        b.set_piece_at(sq, chess.Piece.from_symbol(sym))
    b.turn = turn
    rights = ""
    if pieces.get(chess.E1) == "K":
        rights += ("K" if pieces.get(chess.H1) == "R" else "") + \
                  ("Q" if pieces.get(chess.A1) == "R" else "")
    if pieces.get(chess.E8) == "k":
        rights += ("k" if pieces.get(chess.H8) == "r" else "") + \
                  ("q" if pieces.get(chess.A8) == "r" else "")
    b.set_castling_fen(rights or "-")
    return b


class App:
    def __init__(self, root):
        self.root = root
        root.title("Chess Overlay Analyzer")
        root.configure(bg=BG)
        root.attributes("-topmost", True)
        root.resizable(False, False)
        style_ttk(root)
        self.cfg = self.load_cfg()
        self.rec = Recognizer()
        if os.path.exists(CALIB):
            try:
                self.rec.load(CALIB)
            except Exception:
                pass
        self.overlay = Overlay(root)
        if self.cfg.get("region"):
            self.overlay.place(tuple(self.cfg["region"]))
        self.analyzer = None
        self.running = False
        self.busy = False
        self.pending = None
        self.q = queue.Queue()
        self.white_bottom = None
        self.board_prev = None
        self.view = ""
        self.cache = (None, None)
        self.build_ui()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        dark_titlebar(root)
        root.after(100, self.poll)

    # ---------- settings ----------
    def load_cfg(self):
        try:
            with open(CONFIG, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def save_cfg(self):
        self.cfg.update(engine=self.v_engine.get(), interval=self.v_interval.get(),
                        think=self.v_think.get(), orient=self.v_orient.get())
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(self.cfg, f, ensure_ascii=False, indent=2)

    # ---------- interface ----------
    def entry_style(self):
        return dict(bg=PANEL, fg=FG, insertbackground=FG, relief="flat", highlightthickness=1,
                    highlightbackground=BORDER, highlightcolor=BLUE)

    def build_ui(self):
        fr = tk.Frame(self.root, bg=BG)
        fr.pack(fill="both", expand=True, padx=14, pady=12)
        tk.Label(fr, text="Chess Overlay Analyzer", bg=BG, fg=FG,
                 font=("Segoe UI", 13, "bold")).pack(anchor="w", pady=(0, 8))
        RoundButton(fr, "1. Find the board automatically", self.find_auto, color=BLUE,
                    width=392, height=36).pack(pady=3)
        self.btn_manual = RoundButton(fr, "Select the area manually", self.pick_region, width=392)
        self.btn_manual.pack(pady=3)

        # confirmation panel for the detected area
        self.confirm = tk.Frame(fr, bg=PANEL, highlightthickness=1, highlightbackground=GREEN)
        self.l_confirm = tk.Label(self.confirm, text="", bg=PANEL, fg=FG, justify="left",
                                  wraplength=360, font=("Segoe UI", 10))
        self.l_confirm.pack(padx=10, pady=(8, 6), anchor="w")
        row = tk.Frame(self.confirm, bg=PANEL)
        row.pack(pady=(0, 8))
        RoundButton(row, "Yes, that's the board", self.confirm_yes, color=GREEN, width=170,
                    bg=PANEL).pack(side="left", padx=5)
        RoundButton(row, "No, I'll select it manually", self.confirm_no, width=170,
                    bg=PANEL).pack(side="left", padx=5)

        box = tk.Frame(fr, bg=PANEL)
        box.pack(fill="x", pady=8)
        lab = dict(bg=PANEL, fg=MUTED, font=("Segoe UI", 9))
        tk.Label(box, text="Stockfish", **lab).grid(row=0, column=0, sticky="w", padx=10, pady=(8, 3))
        self.v_engine = tk.StringVar(value=self.cfg.get("engine") or find_engine())
        tk.Entry(box, textvariable=self.v_engine, width=34, **self.entry_style()) \
            .grid(row=0, column=1, padx=4, pady=(8, 3))
        RoundButton(box, "…", self.browse, width=34, height=26, radius=9, bg=PANEL) \
            .grid(row=0, column=2, padx=(0, 10), pady=(8, 3))
        tk.Label(box, text="Interval, s", **lab).grid(row=1, column=0, sticky="w", padx=10, pady=3)
        self.v_interval = tk.DoubleVar(value=self.cfg.get("interval", 2.0))
        tk.Spinbox(box, from_=0.5, to=30, increment=0.5, textvariable=self.v_interval, width=8,
                   buttonbackground=GRAY, **self.entry_style()).grid(row=1, column=1, sticky="w", padx=4)
        tk.Label(box, text="Analysis time, s", **lab).grid(row=2, column=0, sticky="w", padx=10, pady=3)
        self.v_think = tk.DoubleVar(value=self.cfg.get("think", 0.5))
        tk.Spinbox(box, from_=0.1, to=10, increment=0.1, textvariable=self.v_think, width=8,
                   buttonbackground=GRAY, **self.entry_style()).grid(row=2, column=1, sticky="w", padx=4)
        tk.Label(box, text="Orientation", **lab).grid(row=3, column=0, sticky="w", padx=10, pady=3)
        saved = self.cfg.get("orient")
        self.v_orient = tk.StringVar(value=saved if saved in ORIENT else "Auto")
        ttk.Combobox(box, textvariable=self.v_orient, values=list(ORIENT), state="readonly",
                     width=14, style="Dark.TCombobox").grid(row=3, column=1, sticky="w", padx=4)
        tk.Label(box, text="Side to move", **lab).grid(row=4, column=0, sticky="w", padx=10, pady=(3, 8))
        self.v_side = tk.StringVar(value="Auto")
        ttk.Combobox(box, textvariable=self.v_side, values=list(SIDE), state="readonly",
                     width=14, style="Dark.TCombobox").grid(row=4, column=1, sticky="w", padx=4, pady=(3, 8))

        self.btn = RoundButton(fr, "▶  Start", self.toggle, color=GREEN, width=392, height=40,
                               radius=14, font=("Segoe UI", 12, "bold"))
        self.btn.pack(pady=4)
        row2 = tk.Frame(fr, bg=BG)
        row2.pack(pady=3)
        for text, cmd in (("Learn templates", self.calibrate), ("Diagnostics", self.diagnostics),
                          ("Reset templates", self.reset_templates)):
            RoundButton(row2, text, cmd, width=126, height=28, radius=10,
                        font=("Segoe UI", 9, "bold")).pack(side="left", padx=3)

        self.l_eval = tk.Label(fr, text="", bg=BG, fg=FG, font=("Segoe UI", 11, "bold"),
                               wraplength=392, justify="left")
        self.l_eval.pack(anchor="w", pady=(8, 2))
        self.l_view = tk.Label(fr, text="", bg=BG, fg=FG, font=("DejaVu Sans Mono", 11),
                               justify="left")
        self.l_view.pack(anchor="w")
        self.l_fen = tk.Label(fr, text="", bg=BG, fg=MUTED, font=("Consolas", 8),
                              wraplength=392, justify="left")
        self.l_fen.pack(anchor="w", pady=2)
        self.l_status = tk.Label(fr, text=self.initial_status(), bg=BG, fg=MUTED,
                                 wraplength=392, justify="left", font=("Segoe UI", 9))
        self.l_status.pack(anchor="w", pady=2)

    def initial_status(self):
        if not self.cfg.get("region"):
            return "Start with step 1: find the board on the screen."
        if self.rec.ready:
            return "Ready (saved piece templates found). Press \"Start\"."
        return ("Ready. The tool will capture piece templates from the starting position by itself — "
                "it is best to press \"Start\" right when a game has just begun.")

    def status(self, text, color=MUTED):
        self.l_status.config(text=text, fg=color)

    def browse(self):
        path = filedialog.askopenfilename(title="Select the Stockfish executable")
        if path:
            self.v_engine.set(path)

    # ---------- area selection ----------
    def find_auto(self):
        if self.running:
            self.stop()
        self.confirm.pack_forget()
        self.status("Looking for the board (8×8 grid) on the screen…")
        self.root.update()
        self.overlay.hide()
        self.root.withdraw()
        self.root.update()
        time.sleep(0.4)
        try:
            shots = capture_monitors()
        finally:
            self.root.deiconify()
        found = None
        for img, left, top in shots:
            r = find_board(img)
            if r:
                found = (left + r[0], top + r[1], r[2], r[2])
                break
        if not found:
            self.status("Could not find the board automatically.", "#f87171")
            if dialog(self.root, "Board not found",
                      "Could not find an 8×8 grid of equal squares in two alternating colors. "
                      "The board may be covered by another window or have textured squares.\n\n"
                      "Select the area manually?", "Select", "Cancel"):
                self.pick_region()
            return
        self.pending = found
        self.overlay.place(found)
        self.overlay.draw_confirm("Is this the board?")
        self.overlay.show()
        self.l_confirm.config(text=f"Board found: {found[2]}×{found[3]} px. A green frame with an 8×8 grid "
                                   "is shown over it on the screen. Is it detected correctly?")
        self.confirm.pack(fill="x", pady=4, after=self.btn_manual)
        self.status("Please confirm the detected area.")

    def confirm_yes(self):
        if self.pending:
            self.cfg["region"] = list(self.pending)
            self.save_cfg()
            self.status("Area saved. You can press \"Start\".", GREEN)
        self.pending = None
        self.confirm.pack_forget()
        self.overlay.clear()
        self.overlay.hide()

    def confirm_no(self):
        self.pending = None
        self.confirm.pack_forget()
        self.overlay.clear()
        self.overlay.hide()
        self.pick_region()

    def pick_region(self):
        self.overlay.hide()
        self.root.withdraw()
        try:
            region = select_region(self.root)
        finally:
            self.root.deiconify()
        if region:
            self.cfg["region"] = list(region)
            self.overlay.place(region)
            self.save_cfg()
            self.status(f"Area: {region[2]}×{region[3]} px. You can press \"Start\".", GREEN)

    def grab(self):
        was = self.overlay.visible and not self.overlay.excluded
        if was:
            self.overlay.hide()
            self.root.update()
            time.sleep(0.08)
        try:
            return capture(self.cfg["region"])
        finally:
            if was:
                self.overlay.show()

    # ---------- templates ----------
    def calibrate(self):
        if not self.cfg.get("region"):
            dialog(self.root, "Templates", "Find the board area first.")
            return
        white_bottom = ORIENT[self.v_orient.get()] != "black"
        try:
            self.rec.calibrate(self.grab(), white_bottom)
            self.rec.save(CALIB)
        except Exception as e:
            dialog(self.root, "Templates", str(e))
            return
        self.status(f"Piece templates saved ({len(self.rec.symbols)}).", GREEN)

    def reset_templates(self):
        self.rec.forget()
        try:
            os.remove(CALIB)
        except OSError:
            pass
        self.status("Templates reset. The next starting position will teach them again.")

    def diagnostics(self):
        """Saves board.png and annotated.png (what the tool actually sees) — only on your command."""
        if not self.cfg.get("region"):
            dialog(self.root, "Diagnostics", "Find the board area first.")
            return
        try:
            img = self.grab()
            occ, thr = self.rec.scan(img)
            syms = self.rec.classify(occ, thr)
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
            folder = os.path.join(APP_DIR, "diag")
            os.makedirs(folder, exist_ok=True)
            for name, im in (("board.png", img), ("annotated.png", out)):
                cv2.imencode(".png", im)[1].tofile(os.path.join(folder, name))
        except Exception as e:
            dialog(self.root, "Diagnostics", f"Error: {e}")
            return
        dialog(self.root, "Diagnostics",
               f"Saved to the diag folder:\nboard.png — the board as the tool sees it,\n"
               f"annotated.png — recognized pieces (letter and brightness, threshold {thr:.0f}, "
               f"mode: {MODE_NAMES.get(self.rec.last_mode, self.rec.last_mode)}).\n\n"
               f"These are the only images that are kept — delete the folder when you no "
               f"longer need it.")

    # ---------- start / stop ----------
    def toggle(self):
        if self.running:
            self.stop()
            return
        if not self.cfg.get("region"):
            dialog(self.root, "Start", "Find the board area first (step 1).")
            return
        if not self.rec.ready and self.rec.shape is None:
            dialog(self.root, "Start", "There is no shapes.npz and no saved templates: set up the starting "
                                       "position and press \"Learn templates\".")
            return
        path = self.v_engine.get().strip().strip('"').strip("'")
        if not os.path.isfile(path):
            found = find_engine()
            if path and not found:
                dialog(self.root, "Engine", f"File not found:\n{path}")
                return
            path = found
        self.v_engine.set(path)
        if not path and not dialog(
                self.root, "Stockfish not found",
                "Without Stockfish only the built-in 3-ply search is available: it plays at "
                "a beginner level, so the suggestions will be weak.\n\nContinue anyway?",
                "Continue", "Cancel"):
            return
        try:
            self.analyzer = Analyzer(path)
        except Exception as e:
            dialog(self.root, "Engine", f"Could not start the engine:\n{e}")
            return
        self.save_cfg()
        self.running = True
        self.white_bottom = None
        self.board_prev = None
        self.cache = (None, None)
        self.btn.set("■  Stop", RED)
        weak = self.analyzer.engine is None
        msg = f"Engine: {self.analyzer.name}."
        if weak:
            msg = "WARNING: Stockfish is not connected, using the weak built-in search. " + msg
        elif not self.rec.ready:
            msg += (" No piece templates yet — working approximately (by silhouettes) until the "
                    "first starting position is seen.")
        self.status(msg, "#f87171" if weak else MUTED)
        self.overlay.show()
        self.tick()

    def stop(self):
        self.running = False
        self.btn.set("▶  Start", GREEN)
        self.overlay.clear()
        self.overlay.hide()
        if self.analyzer and not self.busy:
            self.analyzer.close()
        self.status("Stopped.")

    def tick(self):
        if not self.running:
            return
        if not self.busy:
            self.busy = True
            try:
                img = self.grab()
                args = (img, ORIENT[self.v_orient.get()], SIDE[self.v_side.get()],
                        float(self.v_think.get()), self.analyzer)
                threading.Thread(target=self.work, args=args, daemon=True).start()
            except Exception as e:
                self.busy = False
                self.status(f"Screenshot error: {e}", "#f87171")
        try:
            interval = max(0.3, float(self.v_interval.get()))
        except (tk.TclError, ValueError):
            interval = 2.0
        self.root.after(int(interval * 1000), self.tick)

    # ---------- work in a background thread ----------
    def work(self, img, orient, side, think, analyzer):
        try:
            if not self.rec.ready:   # auto-learning: if we see the starting position
                wb0 = self.rec.autolearn(img)
                if wb0 is not None:
                    self.white_bottom = wb0
                    self.board_prev = chess.Board()
                    try:
                        self.rec.save(CALIB)
                    except Exception:
                        pass
                    self.q.put(("note", "Starting position detected: piece templates were captured from your game "
                                        "and saved (auto-learning)."))
            screen = self.rec.recognize(img)
            if orient != "auto":
                self.white_bottom = orient == "white"
            elif self.white_bottom is None:   # determined once and never changed afterwards
                w = [r for (r, c), p in screen.items() if p.isupper()]
                k = [r for (r, c), p in screen.items() if p.islower()]
                self.white_bottom = (sum(w) / len(w) > sum(k) / len(k)) if w and k else True
            wb = self.white_bottom
            pieces = {chess.square(*screen_to_fr(r, c, wb)): p for (r, c), p in screen.items()}
            self.view = board_text(pieces, wb)

            board, guessed = None, False
            if pieces == START_MAP:
                board = chess.Board()
            elif self.board_prev is not None:
                board = track_board(self.board_prev, pieces)
                if board is None:   # the previous side to move may have been guessed wrong — try the opposite
                    flipped = self.board_prev.copy()
                    flipped.turn = not flipped.turn
                    board = track_board(flipped, pieces)
            if board is None:
                turn = chess.WHITE
                if side != "auto":
                    turn = chess.WHITE if side == "white" else chess.BLACK
                else:
                    guessed = self.board_prev is None
                board = build_board(pieces, turn)
                if side == "auto" and not board.is_valid():
                    alt = build_board(pieces, not turn)
                    if alt.is_valid():
                        board = alt
            if side != "auto":
                board.turn = chess.WHITE if side == "white" else chess.BLACK
            if not board.is_valid():
                self.q.put(("invalid", board.fen(), wb))
                return
            self.board_prev = board.copy()
            if board.is_game_over():
                self.q.put(("over", board, wb))
                return
            key = board.fen()
            if self.cache[0] == key:
                res = self.cache[1]
            else:
                res = analyzer.best(board, think)
                self.cache = (key, res)
            self.q.put(("ok", board, wb, res, guessed))
        except Exception as e:
            self.q.put(("error", str(e)))
        finally:
            self.busy = False

    def poll(self):
        try:
            while True:
                self.handle(self.q.get_nowait())
        except queue.Empty:
            pass
        if not self.running and self.analyzer and not self.busy:
            self.analyzer.close()
            self.analyzer = None
        self.root.after(100, self.poll)

    def handle(self, msg):
        if not self.running:
            return
        kind = msg[0]
        if kind == "ok":
            _, board, wb, (move, cp, mate), guessed = msg
            side = "White" if board.turn else "Black"
            if mate is not None:
                ev = f"mate in {abs(mate)}" + (" ✔" if mate > 0 else " ✘")
            else:
                ev = f"{cp / 100:+.2f}"
            good = (mate is not None and mate > 0) or (mate is None and cp >= 150)
            text = f"Move: {side}   {board.san(move)}   ({ev})"
            self.overlay.draw(move, wb, text, good)
            self.l_eval.config(text=text + ("   — winning" if good else ""),
                               fg="#4ade80" if good else "#fbbf24")
            self.l_fen.config(text=board.fen())
            if guessed:
                self.status("The side to move is unknown (started mid-game) — assuming White to move. "
                            "If that is wrong, pick \"Side to move\" manually; after the next move "
                            "the tool will correct itself.")
        elif kind == "note":
            self.status(msg[1])
        elif kind == "over":
            _, board, wb = msg
            text = "Checkmate" if board.is_checkmate() else "Draw"
            self.overlay.draw(None, wb, text, False)
            self.l_eval.config(text=text, fg=MUTED)
            self.l_fen.config(text=board.fen())
        elif kind == "invalid":
            self.overlay.clear()
            self.l_eval.config(text="Position was recognized incorrectly", fg="#f87171")
            self.l_fen.config(text=msg[1])
        elif kind == "error":
            self.status(f"Error: {msg[1]}")
        self.l_view.config(text=self.view)

    def on_close(self):
        self.running = False
        try:
            self.save_cfg()
        except Exception:
            pass
        if self.analyzer:
            self.analyzer.close()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()

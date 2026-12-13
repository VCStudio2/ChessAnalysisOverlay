"""Chess Overlay Analyzer — main window.

Loop: every N seconds a screenshot of the board area is saved to a temporary PNG,
read back and deleted immediately, the position is recognized and analyzed,
and arrows, an evaluation bar and move quality icons are drawn over the board.
"""
import copy
import ctypes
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

import config
import engine_view
from debugview import DebugWindow, annotate
from miniboard import MiniBoard
from analysis import Analyzer
from boardfind import find_board
from config import APP_DIR, CALIB
from hotkeys import Hotkeys
from overlay import Overlay, select_region
from ui import (BG, PANEL, BORDER, FG, MUTED, BLUE, GREEN, RED, GRAY, RoundButton,
                dark_titlebar, style_ttk, dialog)
from settings_ui import build_settings, build_about
from vision import Recognizer, screen_to_fr, START_ROWS

ORIENT = {"Auto": "auto", "White at bottom": "white", "Black at bottom": "black"}
SIDE = {"Auto": "auto", "White": "white", "Black": "black"}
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
            if low.lstrip("_").startswith("stockfish") and (low.endswith(".exe") or
                                                (sys.platform != "win32" and "." not in low)):
                return os.path.join(dirpath, name)
    return ""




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


class Session:
    """Tracking state of one Start..Stop run; a stale worker can only change its own session."""

    def __init__(self):
        self.auto_bottom = None    # orientation detected once
        self.white_bottom = None
        self.prev = None
        self.unmatched = None      # last placement that no legal move explains
        self.cache = {}
        self.rec = None            # placement as last recognized on the screen
        self.fix = None            # manual correction: (white_bottom, recognized, corrected)


def match_changed(prev, changed):
    """Placement after the legal move that changes exactly these squares, or None."""
    before = prev.piece_map()
    for move in prev.legal_moves:
        b = prev.copy(stack=False)
        b.push(move)
        after = b.piece_map()
        if {s for s in chess.SQUARES if before.get(s) != after.get(s)} == changed:
            return {s: p.symbol() for s, p in after.items()}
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
        self.cfg = config.load()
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
        self.session = Session()
        self.last_view = None      # what is on the overlay: (view, white_bottom)
        self.overlay_on = True
        self.timer = None
        self.debug_win = None
        self.wanted = None         # one-shot request waiting for the worker: "reanalyze"/"snapshot"
        self.hotkeys = Hotkeys(lambda action: self.q.put(("hotkey", action)))
        self.build_ui()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        dark_titlebar(root)
        root.after(100, self.poll)
        failed = self.hotkeys.start(self.cfg["hotkeys"])
        if failed:
            self.status("Some hotkeys are taken by another program, change them in Settings.", "#f87171")

    # ---------- settings ----------
    def save_cfg(self):
        self.cfg.update(engine=self.v_engine.get(), orient=self.v_orient.get())
        for key, var in (("interval", self.v_interval), ("think", self.v_think)):
            try:
                self.cfg[key] = var.get()
            except tk.TclError:
                pass
        config.save(self.cfg)

    def settings_changed(self):
        self.save_cfg()
        self.session.cache = {}
        if self.running:
            self.tick()
        else:
            self.redraw()

    def apply_hotkeys(self):
        self.save_cfg()
        return self.hotkeys.start(self.cfg["hotkeys"])

    def set_debug(self, on):
        self.cfg["debug"] = on
        self.save_cfg()
        self.show_debug_state()
        if on and not self.debug_win:
            self.debug_win = DebugWindow(self.root, lambda: self.set_debug(False))
        elif not on and self.debug_win:
            self.debug_win.close()
            self.debug_win = None
        self.redraw()
        if on and self.cfg.get("region"):
            self.request("snapshot")

    def request(self, action):
        """Analyze now, whether running or not."""
        if not self.cfg.get("region") or self.pending:
            return
        self.wanted = action
        if self.running:
            self.tick()
        else:
            self.one_shot()

    def board_edited(self, pieces, keep=True):
        """The mini board was changed by hand: analyze that position."""
        old, new = self.session, Session()
        new.auto_bottom, new.white_bottom, new.rec = old.auto_bottom, old.white_bottom, old.rec
        if keep:
            seen = old.fix[1] if old.fix else old.rec
            new.fix = (self.mini.wb, seen, pieces)
        new.prev = build_board(pieces, old.prev.turn if old.prev else chess.WHITE)
        self.session = new
        self.last_view = None
        self.mini.show(pieces, self.mini.wb, self.rec.sprites)
        self.redraw()
        self.request("edit")

    def reset_board(self):
        if self.session.rec is not None:
            self.board_edited(dict(self.session.rec), keep=False)

    def on_hotkey(self, action):
        if action == "overlay":
            self.overlay_on = not self.overlay_on
            self.redraw()
            self.status(f"Overlay {'on' if self.overlay_on else 'off'}.")
            return
        if action in ("orientation", "side"):
            var, values = (self.v_orient, ORIENT) if action == "orientation" else (self.v_side, SIDE)
            names = list(values)
            var.set(names[(names.index(var.get()) + 1) % len(names)])
            self.status(f"{'Orientation' if action == 'orientation' else 'Side to move'}: {var.get()}")
            if self.running:
                self.tick()
            return
        if not self.cfg.get("region"):
            self.status("Find the board area first (step 1).", "#f87171")
            return
        if self.pending:
            return
        self.wanted = action
        if self.running:
            self.tick()
        else:
            self.one_shot()

    # ---------- interface ----------
    def entry_style(self):
        return dict(bg=PANEL, fg=FG, insertbackground=FG, relief="flat", highlightthickness=1,
                    highlightbackground=BORDER, highlightcolor=BLUE)

    def build_ui(self):
        outer = tk.Frame(self.root, bg=BG)
        outer.pack(fill="both", expand=True, padx=14, pady=12)
        tk.Label(outer, text="Chess Overlay Analyzer", bg=BG, fg=FG,
                 font=("Segoe UI", 13, "bold")).pack(anchor="w", pady=(0, 8))
        bar = tk.Frame(outer, bg=BG)
        bar.pack(fill="x", pady=(0, 6))
        self.tabs, self.tab_buttons = {}, {}
        for name in ("Main", "Settings", "About"):
            self.tabs[name] = tk.Frame(outer, bg=BG)
            self.tab_buttons[name] = RoundButton(bar, name, lambda n=name: self.show_tab(n),
                                                 width=128, height=28, radius=10)
            self.tab_buttons[name].pack(side="left", padx=(0, 4))
        fr = self.tabs["Main"]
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
        saved = self.cfg["orient"]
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
        self.mini = MiniBoard(fr, self.board_edited)
        self.mini.pack(anchor="w")
        self.mini.show(START_MAP, True, self.rec.sprites)
        RoundButton(fr, "Reset mini board to screen", self.reset_board, width=392,
                    height=26, radius=9, font=("Segoe UI", 9, "bold")).pack(pady=3)
        self.l_fen = tk.Label(fr, text="", bg=BG, fg=MUTED, font=("Consolas", 8),
                              wraplength=392, justify="left")
        self.l_fen.pack(anchor="w", pady=2)
        self.l_status = tk.Label(fr, text=self.initial_status(), bg=BG, fg=MUTED,
                                 wraplength=392, justify="left", font=("Segoe UI", 9))
        self.l_status.pack(anchor="w", pady=2)

        self.show_debug_state = build_settings(self.tabs["Settings"], self.cfg, self.settings_changed,
                                               self.apply_hotkeys, self.set_debug)
        if self.cfg["debug"]:
            self.root.after(200, lambda: self.set_debug(True))
        build_about(self.tabs["About"])
        self.show_tab("Main")

    def show_tab(self, name):
        for key, frame in self.tabs.items():
            frame.pack_forget()
            self.tab_buttons[key].set(color=BLUE if key == name else GRAY)
        self.tabs[name].pack(fill="both", expand=True)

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
        self.last_view = None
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
            self.last_view = None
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
            out, thr = annotate(self.rec, img)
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
               f"mode: {self.rec.last_mode}).\n\n"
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
        if not self.start_engine():
            return
        self.save_cfg()
        self.running = True
        old, self.session = self.session, Session()
        if old.fix:   # keep a manual correction made while stopped
            for name in ("auto_bottom", "white_bottom", "prev", "rec", "fix"):
                setattr(self.session, name, getattr(old, name))
        self.btn.set("■  Stop", RED)
        weak = self.analyzer.engine is None
        msg = f"Engine: {self.analyzer.name}."
        if weak:
            msg = "WARNING: Stockfish is not connected, using the weak built-in search. " + msg
        elif not self.rec.ready:
            msg += (" No piece templates yet — working approximately (by silhouettes) until the "
                    "first starting position is seen.")
        self.status(msg, "#f87171" if weak else MUTED)
        self.tick()

    def start_engine(self):
        path = self.v_engine.get().strip().strip('"').strip("'")
        if not os.path.isfile(path):
            found = find_engine()
            if path and not found:
                dialog(self.root, "Engine", f"File not found:\n{path}")
                return False
            path = found
        self.v_engine.set(path)
        if not path and not dialog(
                self.root, "Stockfish not found",
                "Without Stockfish only the built-in 3-ply search is available: it plays at "
                "a beginner level, so the suggestions will be weak.\n\nContinue anyway?",
                "Continue", "Cancel"):
            return False
        if self.analyzer and not self.busy:
            self.analyzer.close()
        try:
            self.analyzer = Analyzer(path)
        except Exception as e:
            dialog(self.root, "Engine", f"Could not start the engine:\n{e}")
            return False
        self.save_cfg()
        return True

    def stop(self):
        self.running = False
        self.wanted = None
        self.cancel_tick()
        self.btn.set("▶  Start", GREEN)
        self.last_view = None
        self.overlay.clear()
        self.overlay.hide()
        if self.analyzer and not self.busy:   # a busy worker closes its engine itself
            self.analyzer.close()
        self.analyzer = None
        self.status("Stopped.")

    def cancel_tick(self):
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None

    def tick(self):
        """Takes a screenshot and analyzes it; repeats every interval while running."""
        self.cancel_tick()
        if not self.running:
            return
        if not self.busy:
            self.launch()
        try:
            interval = max(0.3, float(self.v_interval.get()))
        except (tk.TclError, ValueError):
            interval = 2.0
        if self.wanted:          # the worker is busy: retry soon
            interval = 0.2
        self.timer = self.root.after(int(interval * 1000), self.tick)

    def one_shot(self):
        """Screenshot and analysis while stopped; the result stays on the overlay."""
        if self.busy:
            self.root.after(200, self.one_shot)
            return
        if self.wanted and not self.running:
            if not self.analyzer and not self.start_engine():
                self.wanted = None
                return
            if not self.session.fix:
                self.session = Session()
            self.launch()

    def launch(self):
        self.busy = True
        try:
            img = self.grab()
            forced, self.wanted = self.wanted, None
            if forced == "reanalyze":
                self.session.cache = {}
            opts = {"orient": ORIENT[self.v_orient.get()], "side": SIDE[self.v_side.get()],
                    "think": float(self.v_think.get()), "forced": bool(forced),
                    "cfg": copy.deepcopy(self.cfg)}
            threading.Thread(target=self.work, args=(img, opts, self.analyzer, self.session),
                             daemon=True).start()
        except Exception as e:
            self.busy = False
            self.wanted = None
            self.status(f"Screenshot error: {e}", "#f87171")

    # ---------- work in a background thread ----------
    def work(self, img, opts, analyzer, session):
        def post(kind, *data):
            self.q.put((kind, session) + data)

        try:
            if not self.rec.ready:   # auto-learning: if we see the starting position
                wb0 = self.rec.autolearn(img)
                if wb0 is not None:
                    session.auto_bottom = wb0
                    session.prev = chess.Board()
                    try:
                        self.rec.save(CALIB)
                    except Exception:
                        pass
                    post("note", "Starting position detected: piece templates were captured from "
                                 "your game and saved (auto-learning).")
            screen = self.rec.recognize(img)
            orient, side = opts["orient"], opts["side"]
            if orient != "auto":
                wb = orient == "white"
            else:
                if session.auto_bottom is None:   # determined once and never changed afterwards
                    w = [r for (r, c), p in screen.items() if p.isupper()]
                    k = [r for (r, c), p in screen.items() if p.islower()]
                    session.auto_bottom = (sum(w) / len(w) > sum(k) / len(k)) if w and k else True
                wb = session.auto_bottom
            if session.white_bottom is not None and wb != session.white_bottom:
                session.prev = None   # the board was flipped: tracked history is meaningless
            session.white_bottom = wb
            pieces = {chess.square(*screen_to_fr(r, c, wb)): p for (r, c), p in screen.items()}
            if not self.rec.sprites and pieces == START_MAP:   # calibration without pictures
                self.rec.capture_sprites(img, wb)
                try:
                    self.rec.save(CALIB)
                except Exception:
                    pass

            # apply the manual correction: squares that did not change keep the edited content
            seen_now, fix = dict(pieces), session.fix
            if fix and (fix[0] != wb or seen_now == START_MAP):
                session.fix = fix = None
            if fix:
                seen = seen_now if fix[1] is None else fix[1]
                changed = {s for s in chess.SQUARES if seen_now.get(s) != seen.get(s)}
                pieces = dict(fix[2])
                for s in changed:
                    if s in seen_now:
                        pieces[s] = seen_now[s]
                    else:
                        pieces.pop(s, None)
                if changed and session.prev and track_board(session.prev, pieces) is None:
                    pieces = match_changed(session.prev, changed) or pieces
            if opts["cfg"]["debug"]:
                marked, thr = annotate(self.rec, img)
                post("debug", img, marked,
                     f"mode: {self.rec.last_mode}   brightness threshold: {thr:.0f}   "
                     f"white at bottom: {wb}   manual correction: {bool(session.fix)}\n"
                     f"recognized: {build_board(seen_now, True).board_fen()}\n"
                     f"used:       {build_board(pieces, True).board_fen()}")

            board, guessed = None, False
            if pieces == START_MAP:
                board = chess.Board()
            elif session.prev is not None:
                board = track_board(session.prev, pieces)
                if board is None:   # the previous side to move may have been guessed wrong
                    flipped = session.prev.copy(stack=False)
                    flipped.turn = not flipped.turn
                    board = track_board(flipped, pieces)
                # a frame taken during a move animation: wait until the picture repeats
                if board is None and not opts["forced"] and session.unmatched != pieces:
                    session.unmatched = pieces
                    return
            session.unmatched = None
            session.rec = seen_now
            if fix:
                session.fix = (wb, seen_now, pieces)
            post("board", pieces, wb)
            if board is None:
                turn = chess.WHITE
                if side != "auto":
                    turn = chess.WHITE if side == "white" else chess.BLACK
                else:
                    guessed = session.prev is None
                board = build_board(pieces, turn)
                if side == "auto" and not board.is_valid():
                    alt = build_board(pieces, not turn)
                    if alt.is_valid():
                        board = alt
            if side != "auto" and board.turn != (side == "white"):
                board = board.copy(stack=False)   # forced turn: the move history does not apply
                board.turn = side == "white"
                board.ep_square = None
            if not board.is_valid():
                post("invalid", board.fen(), wb)
                return
            session.prev = board.copy()
            res = engine_view.analyze(analyzer, board, wb, opts["cfg"], opts["think"], session.cache)
            post("ok", board, wb, res, guessed)
        except Exception as e:
            post("error", str(e))
        finally:
            if analyzer is not self.analyzer:   # stopped or restarted meanwhile
                analyzer.close()
            self.busy = False

    def poll(self):
        try:
            while True:
                self.handle(self.q.get_nowait())
        except queue.Empty:
            pass
        except Exception as e:
            self.status(f"Error: {e}", "#f87171")
        if not self.running and not self.wanted and self.analyzer and not self.busy:
            self.analyzer.close()
            self.analyzer = None
        self.root.after(100, self.poll)

    def redraw(self):
        if self.pending:
            return
        debug = self.cfg["debug"] and self.cfg.get("region")
        if not (self.overlay_on and (self.last_view or debug)):
            self.overlay.clear()
            self.overlay.hide()
            return
        view, wb = self.last_view or (None, True)
        show_bar = bool(view) and self.cfg["show"]["evalbar"]
        self.overlay.place(tuple(self.cfg["region"]), bar=show_bar)
        self.overlay.show()
        if view:
            self.overlay.draw(view, wb, show_bar)
        else:
            self.overlay.clear()
        if debug:
            self.overlay.draw_grid()

    def handle(self, msg):
        kind = msg[0]
        if kind == "hotkey":
            self.on_hotkey(msg[1])
            return
        if msg[1] is not self.session:   # result of an earlier run
            return
        if kind == "board":
            self.mini.show(msg[2], msg[3], self.rec.sprites)
        elif kind == "debug":
            if self.debug_win:
                self.debug_win.update(*msg[2:])
        elif kind == "ok":
            _, _, board, wb, res, guessed = msg
            self.last_view = (res, wb)
            self.redraw()
            self.show_result(board, res)
            if guessed:
                self.status("The side to move is unknown (started mid-game) — assuming White to move. "
                            "If that is wrong, pick \"Side to move\" manually; after the next move "
                            "the tool will correct itself.")
        elif kind == "note":
            self.status(msg[2])
        elif kind == "invalid":
            self.last_view = None
            self.redraw()
            self.l_eval.config(text="Position was recognized incorrectly", fg="#f87171")
            self.l_fen.config(text=msg[2])
        elif kind == "error":
            self.status(f"Error: {msg[2]}", "#f87171")

    def show_result(self, board, res):
        color = FG
        if board.is_game_over():
            text = "Checkmate" if board.is_checkmate() else "Draw"
        else:
            side = "White" if board.turn else "Black"
            text = f"{side} to move"
            if res["move"]:
                text = f"Move: {side}   {board.san(res['move'])}"
            line = res["line"]
            if line:
                if line.mate is not None:
                    text += f"   (mate in {abs(line.mate)}{' ✔' if line.mate > 0 else ' ✘'})"
                else:
                    text += f"   ({line.cp / 100:+.2f})"
                if (line.mate or 0) > 0 or (line.mate is None and line.cp >= 150):
                    text, color = text + "   — winning", "#4ade80"
        if res["quality"]:
            text += "\nLast move: %s — %s" % res["quality"]
        self.l_eval.config(text=text, fg=color)
        self.l_fen.config(text=board.fen())

    def on_close(self):
        self.running = False
        self.hotkeys.stop()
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

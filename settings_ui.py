"""Contents of the Settings and About tabs."""
import tkinter as tk
import webbrowser
from tkinter import colorchooser

import cleanup
import config
import hotkeys
from ui import BG, PANEL, BORDER, FG, MUTED, BLUE, GRAY, RoundButton, dialog

COLORS = {"best": "Best move", "good": "Good move", "ok": "Playable move",
          "threat": "Opponent moves"}
SHOW = {"best": "Best move arrow", "good": "Good move arrows", "ok": "Playable move arrow",
        "squares": "Best move squares", "opp_squares": "Opponent move squares", "threats": "Opponent threats",
        "opponent": "Opponent's likely moves", "evalbar": "Evaluation bar",
        "icons": "Move quality icons"}

# Main authors, from the AUTHORS file of official-stockfish/Stockfish
AUTHORS = ("Founders: Tord Romstad, Marco Costalba, Joona Kiiski, Gary Linscott\n"
           "NNUE: Yu Nasu, Motohiro Isozaki, Hisayori Noda\n"
           "and many other contributors.")


def _title(parent, text):
    tk.Label(parent, text=text, bg=BG, fg=FG, font=("Segoe UI", 10, "bold")) \
        .pack(anchor="w", pady=(8, 2))


def _panel(parent):
    box = tk.Frame(parent, bg=PANEL)
    box.pack(fill="x")
    return box


def _label(box, text, row, column=0):
    tk.Label(box, text=text, bg=PANEL, fg=MUTED, font=("Segoe UI", 9)) \
        .grid(row=row, column=column, sticky="w", padx=10, pady=2)


def _entry(box, var, width):
    return tk.Entry(box, textvariable=var, width=width, bg=PANEL, fg=FG, insertbackground=FG,
                    relief="flat", highlightthickness=1, highlightbackground=BORDER,
                    highlightcolor=BLUE)


def build_settings(parent, cfg, on_change, on_hotkeys, on_debug):
    """on_change() after any setting; on_hotkeys() -> list of failed actions."""
    _title(parent, "Arrow colors")
    box = _panel(parent)
    for i, (key, text) in enumerate(COLORS.items()):
        row, col = divmod(i, 2)
        _label(box, text, row, col * 2)
        btn = RoundButton(box, "", None, color=cfg["colors"][key], width=46, height=22, radius=8,
                          bg=PANEL)

        def choose(key=key, btn=btn):
            color = colorchooser.askcolor(cfg["colors"][key], parent=parent)[1]
            if color and color.lower() != "#ff00ff":   # magenta is the transparent key color
                cfg["colors"][key] = color
                btn.set(color=color)
                on_change()

        btn.command = choose
        btn.grid(row=row, column=col * 2 + 1, padx=4, pady=2)

    _title(parent, "Overlay elements")
    box = _panel(parent)
    for i, (key, text) in enumerate(SHOW.items()):
        var = tk.BooleanVar(value=cfg["show"][key])

        def toggle(key=key, var=var):
            cfg["show"][key] = var.get()
            on_change()

        tk.Checkbutton(box, text=text, variable=var, command=toggle, bg=PANEL, fg=FG,
                       selectcolor=BG, activebackground=PANEL, activeforeground=FG,
                       highlightthickness=0, font=("Segoe UI", 9)) \
            .grid(row=i // 2, column=i % 2, sticky="w", padx=8)

    _title(parent, "Engine")
    box = _panel(parent)
    _label(box, "Strength, % (100 = full)", 0)
    strength = tk.IntVar(value=cfg["strength"])
    scale = tk.Scale(box, from_=0, to=100, orient="horizontal", variable=strength, length=190,
                     bg=PANEL, fg=FG, troughcolor=BG, highlightthickness=0, activebackground=BLUE)
    scale.grid(row=0, column=1, sticky="w")

    def set_strength(_event=None):
        cfg["strength"] = strength.get()
        on_change()

    scale.bind("<ButtonRelease-1>", set_strength)
    scale.bind("<KeyRelease>", set_strength)
    for row, (key, text) in enumerate((("green_cp", "Good: loses up to (centipawns)"),
                                       ("yellow_cp", "Playable: loses up to (centipawns)")), 1):
        _label(box, text, row)
        var = tk.StringVar(value=str(cfg[key]))

        def set_cp(_event=None, key=key, var=var):
            try:
                value = max(0, min(2000, int(var.get())))
            except ValueError:
                value = cfg[key]
            var.set(str(value))
            if value != cfg[key]:
                cfg[key] = value
                on_change()

        entry = _entry(box, var, 8)
        entry.grid(row=row, column=1, sticky="w", pady=2)
        entry.bind("<FocusOut>", set_cp)
        entry.bind("<Return>", set_cp)

    _title(parent, "Global hotkeys (e.g. Ctrl+Alt+R, empty = off)")
    box = _panel(parent)
    variables = {}
    for row, (key, text) in enumerate(hotkeys.ACTIONS.items()):
        _label(box, text, row)
        variables[key] = tk.StringVar(value=cfg["hotkeys"][key])
        _entry(box, variables[key], 18).grid(row=row, column=1, sticky="w", pady=2)
    note = tk.Label(parent, text="", bg=BG, fg=MUTED, wraplength=392, justify="left",
                    font=("Segoe UI", 9))

    def apply():
        try:
            combos = [hotkeys.parse(v.get()) for v in variables.values()]
            used = [c for c in combos if c]
            if len(used) != len(set(used)):
                raise ValueError("The same combination is used twice")
        except ValueError as e:
            note.config(text=str(e), fg="#f87171")
            return
        for key, var in variables.items():
            cfg["hotkeys"][key] = var.get().strip()
        failed = on_hotkeys()
        if failed:
            note.config(text="Already taken by another program: " +
                        ", ".join(hotkeys.ACTIONS[a] for a in failed), fg="#f87171")
        else:
            note.config(text="Hotkeys applied.", fg="#4ade80")

    RoundButton(parent, "Apply hotkeys", apply, color=BLUE, width=392, height=30).pack(pady=(6, 0))
    note.pack(anchor="w")

    def clear_temp():
        root = parent.winfo_toplevel()
        files = cleanup.find()
        if not files:
            dialog(root, "Temporary files", "There are no temporary files.")
            return
        if not dialog(root, "Temporary files",
                      f"Delete {len(files)} temporary file(s), {cleanup.size(files) / 1024:.0f} KB?\n\n"
                      "Screenshots left in the temp folder, diagnostics and caches. "
                      "Settings and piece templates are kept.", "Delete", "Cancel"):
            return
        failed = cleanup.delete(files)
        if failed:
            dialog(root, "Temporary files", f"Could not delete {failed} file(s), they may be in use.")
        else:
            dialog(root, "Temporary files", "Temporary files deleted.")

    row = tk.Frame(parent, bg=BG)
    row.pack()
    debug = RoundButton(row, "", None, width=194, height=30)
    debug.command = lambda: on_debug(not cfg["debug"])
    debug.pack(side="left", padx=2)
    RoundButton(row, "Delete temporary files", clear_temp, width=194, height=30).pack(side="left", padx=2)

    def show_debug():
        debug.set(text=f"Debug mode: {'ON' if cfg['debug'] else 'OFF'}",
                  color=BLUE if cfg["debug"] else GRAY)

    show_debug()
    return show_debug


def build_about(parent):
    def text(value, color=FG, **kw):
        tk.Label(parent, text=value, bg=BG, fg=color, justify="left", wraplength=392, **kw) \
            .pack(anchor="w", pady=2)

    def link(url):
        label = tk.Label(parent, text=url, bg=BG, fg="#60a5fa", cursor="hand2",
                         font=("Segoe UI", 9, "underline"))
        label.pack(anchor="w")
        label.bind("<Button-1>", lambda e: webbrowser.open(url))

    text(f"Version {config.VERSION}", font=("Segoe UI", 11, "bold"))
    text("License: GPL-3.0-or-later. This program comes with no warranty.")
    text("For testing bots in your own chess program only. Do not use it in online games.",
         "#fbbf24")
    link(config.REPO_URL)
    _title(parent, "Stockfish (GPL-3.0), main authors")
    text(AUTHORS)
    link(config.STOCKFISH_URL)

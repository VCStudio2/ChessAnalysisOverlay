"""Version, paths and settings stored in config.json."""
import copy
import json
import os
import sys

VERSION = "2.0"   # shown on the About tab
REPO_URL = "https://github.com/VCStudio2/ChessAnalysisOverlay"
STOCKFISH_URL = "https://github.com/official-stockfish/Stockfish"

# config.json, calibration.npz, diag and stockfish live next to the exe (or the script)
APP_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False)
                                           else __file__))
CONFIG = os.path.join(APP_DIR, "config.json")
CALIB = os.path.join(APP_DIR, "calibration.npz")
# icons next to the exe / script win over the ones bundled into the exe
ICON_DIRS = [os.path.join(APP_DIR, "icons"),
             os.path.join(getattr(sys, "_MEIPASS", APP_DIR), "icons")]

DEFAULTS = {
    "engine": "", "interval": 2.0, "think": 0.5, "orient": "Auto", "region": None,
    "strength": 100, "debug": False,
    "green_cp": 50, "yellow_cp": 150,
    "colors": {"best": "#3b82f6", "good": "#22c55e", "ok": "#eab308", "threat": "#ef4444"},
    "show": {"best": True, "good": True, "ok": True, "threats": True, "opponent": True,
             "squares": True, "opp_squares": True, "evalbar": True, "icons": True},
    "hotkeys": {"reanalyze": "Ctrl+Alt+R", "overlay": "Ctrl+Alt+O", "snapshot": "Ctrl+Alt+S",
                "orientation": "Ctrl+Alt+W", "side": "Ctrl+Alt+T"},
}


def load():
    cfg = copy.deepcopy(DEFAULTS)
    try:
        with open(CONFIG, encoding="utf-8") as f:
            saved = json.load(f)
        for key, value in saved.items():
            if isinstance(cfg.get(key), dict):
                if isinstance(value, dict):
                    cfg[key].update(value)
            else:
                cfg[key] = value
    except Exception:
        pass
    return cfg


def save(cfg):
    with open(CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)

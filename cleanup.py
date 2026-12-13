"""Finds and removes temporary files. Settings and piece templates are never touched."""
import glob
import os
import sys
import tempfile

from config import APP_DIR


def find():
    """Temporary files: leftover screenshots, diagnostics and, when run from source, caches."""
    patterns = [os.path.join(glob.escape(tempfile.gettempdir()), "chess_shot_*.png")]
    folders = ["diag"]
    if not getattr(sys, "frozen", False):
        folders += ["__pycache__", os.path.join("tools", "__pycache__"),
                    os.path.join("build", "ChessOverlay")]   # PyInstaller work folder
    files = [p for pattern in patterns for p in glob.glob(pattern)]
    for folder in folders:
        for root, _, names in os.walk(os.path.join(APP_DIR, folder)):
            files += [os.path.join(root, n) for n in names]
    return [p for p in files if os.path.isfile(p)]


def size(files):
    return sum(os.path.getsize(p) for p in files if os.path.exists(p))


def delete(files):
    """Returns the number of files that could not be removed; drops emptied folders."""
    failed = 0
    for path in files:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except OSError:
            failed += 1
    app = os.path.normcase(APP_DIR)
    for folder in sorted({os.path.dirname(p) for p in files}, key=len, reverse=True):
        if os.path.normcase(folder).startswith(app + os.sep):
            try:
                os.rmdir(folder)     # only succeeds if empty
            except OSError:
                pass
    return failed

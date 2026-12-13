# Chess Overlay Analyzer

A small Windows tool for **testing chess bots in your own chess program**. It looks at a region of your screen, recognizes the chess position from a screenshot, asks [Stockfish](https://stockfishchess.org/) for the best move, and draws that move as an overlay on top of the board — so you can compare what your bot plays with what a strong engine recommends.

> [CAUTION]
> ## Do not use this tool in online games
> Using engine assistance in online games — rated or unrated, against humans or bots on a public server — breaks the rules of virtually every chess platform (including Chess.com and Lichess) and is cheating.
>
> Fair-play systems detect engine-correlated play statistically, and the usual outcome is a **permanent account ban**, often without any chance of appeal. Screen-reading tools are not "invisible": the ban is based on your moves, not on how the tool works.
>
> This project is intended only for **offline use**: testing or training your own bots and engines, analyzing positions in software you control, and learning how screen-based board recognition works. The authors and contributors take no responsibility for how you use it or for any consequences, including account bans.

## Features

- **Automatic board detection** — finds an 8×8 grid of equal squares in two alternating colors on the screen, shows the detected area as a frame over the board and asks you to confirm it. Works best with a standart set of colors (manual selection is available too).
- **Piece recognition from images** — piece color from mean brightness, piece type by comparing against reference images of your own game's pieces. The templates are captured automatically the first time the board is in the starting position and are saved for later. Until then a rougher silhouette-based fallback is used. The pieces auto-recognition system is not perfect, so it is recommended to calibrate on the starting pieces layout before making any moves.
- **Exact side-to-move tracking** — the tool searches for the 1–2 legal moves that turn the previous position into the new one, so it keeps up even when two moves were played between screenshots.
- **Move arrows** — best (blue), good (green) and playable (yellow) moves via MultiPV; opponent threats and likely moves (red). Your side is the one at the bottom of the board.
- **Evaluation bar** to the left of the board and **move quality icons** (best … blunder, thresholds follow the published chess.com expected points table; brilliant/great are approximations).
- **Settings tab** — arrow colors, overlay elements, engine strength, thresholds, global hotkeys, deleting temporary files. Stored in `config.json`.
- **Stockfish support** via UCI, with a very weak built-in search as a last resort.
- **Dark UI** with rounded buttons and a dark title bar.
- **Diagnostics button** — saves what the tool sees (`board.png`, `annotated.png`) so recognition problems are easy to report.

## How it works

1. Every *N* seconds a screenshot of the board region is taken. It is written to a temporary file, read back and **deleted immediately** (board auto-detection works in memory only).
2. The board is split into 64 cells; occupied cells and piece silhouettes are found by comparing each cell with its own background color, so highlights and move hints do not matter.
3. Pieces are classified, a `chess.Board` is built (tracked from the previous position when possible) and sent to Stockfish.
4. Arrows, the evaluation bar and the last move icon are drawn over the board.

## Requirements

- Windows 10/11 (the title bar, overlay and capture exclusion use Windows APIs; the core logic is cross-platform Python)
- Python 3.10+ (with the `py` launcher)
- A Stockfish binary (see below)

Python dependencies are listed in `requirements.txt` (`chess`, `mss`, `numpy`, `opencv-python`).

## Installation

```bat
git clone https://github.com/VCStudio2/ChessAnalysisOverlay.git
cd [your local path to the repo]
run.bat
```

`run.bat` installs the dependencies automatically and starts the app.

### Stockfish

The app looks for `stockfish.exe` in its own folder and up to three levels of subfolders, or you can pick the file manually with the **…** button.

Without Stockfish the app falls back to a built-in 3-ply search that plays at beginner level, and it warns you about this.

> If you redistribute Stockfish together with this project, you must also include its license (`Copying.txt`) and the source code of the exact build, or a pointer to it. See [Licensing](#license).

## Usage

1. Open your chess program and make sure the whole board is visible.
2. Click **Find the board automatically** and confirm the green frame, or use **Select the area manually** if your board's color is not 2 alternating plain colors.
3. Click **Start**. For the best accuracy, press Start when a game has just begun: the tool captures piece templates from the starting position and saves them to `calibration.npz`.
4. The recognized position (mini-board and FEN) and the engine's recommendation appear in the window and as an overlay.

Other buttons:

| Button | What it does |
|---|---|
| Learn templates | Captures piece templates from the current board; the board must be in the starting position. |
| Reset templates | Deletes the saved templates (required after changing the piece theme). |
| Diagnostics | Saves `diag/board.png` and `diag/annotated.png`. Delete the folder when you no longer need it. |

### Global hotkeys (Windows)

| Default | Action |
|---|---|
| Ctrl+Alt+R | Re-analyze the position |
| Ctrl+Alt+O | Show / hide the overlay |
| Ctrl+Alt+S | Screenshot and analyze (also while stopped) |
| Ctrl+Alt+W | Cycle orientation (Auto / White / Black) |
| Ctrl+Alt+T | Cycle side to move (Auto / White / Black) |

At a strength below 100 % only the move the weakened engine would play is shown; evaluation and move quality always use full strength.

If the suggestions look odd, first compare the mini-board in the window with the real board — recognition errors are the most common cause.

## Building a single `.exe`

```bat
build.bat
```

The result is `dist\ChessOverlay.exe` (built with PyInstaller, `shapes.npz` is embedded). Put the `stockfish` .exe file next to the build exe; `config.json`, `calibration.npz` and `diag/` are also created next to it. The first start of a one-file build is slow because it unpacks itself to a temporary folder; some antivirus programs flag PyInstaller executables — add an exception if that happens.

## Limitations

- Board auto-detection needs flat-colored squares; textured boards require manual selection.
- Piece recognition depends on the piece theme. Templates are learned from your game; the silhouette fallback is approximate.
- Castling rights are inferred from piece placement when the game was not tracked from the start; en passant is only handled for tracked games.
- Only one board region is analyzed at a time.

## Project structure

| File | Purpose |
|---|---|
| `main.py` | Main window, capture loop, move tracking module|
| `ui.py` | Dark theme, rounded buttons, dark dialogs module|
| `boardfind.py` | Automatic board detection module|
| `vision.py`, `shapefeat.py` | Cell analysis and piece recognition module|
| `engine_view.py`, `quality.py` | What to show for a position; move quality module |
| `config.py`, `settings_ui.py`, `hotkeys.py` | Settings file, Settings/About tabs, global hotkeys |
| `miniboard.py`, `debugview.py` | Editable mini board, debug window |
| `icons/` | Move quality icons (PNG, replace with your own) |
| `cleanup.py` | Deleting temporary files |
| `analysis.py` | Stockfish (UCI) wrapper and the weak fallback search module|
| `overlay.py` | Overlay window and region selection module|
| `tools/make_shapes.py` | Regenerates `shapes.npz` (silhouette fallback data) |
| `build.bat`, `run.bat` | Build and launch .bat scripts |

## AI assistance

Small parts of this project's code were written with the help of [Claude](https://www.anthropic.com/claude), an AI assistant made by Anthropic. The software is provided as is, without any warranty.

## License

This project is licensed under the **GNU General Public License v3.0 or later** (GPL-3.0-or-later). See the [LICENSE](LICENSE) file.

Copyright (C) `2026` `VCStudio2`

The project uses and may redistribute third-party software under its own licenses:

| Component | License |
|---|---|
| [Stockfish](https://github.com/official-stockfish/Stockfish) | GPL-3.0 |
| [python-chess](https://github.com/niklasf/python-chess) (`chess`) | GPL-3.0-or-later |
| [mss](https://github.com/BoboTiG/python-mss) | MIT |
| [NumPy](https://numpy.org/) | BSD-3-Clause |
| [OpenCV](https://opencv.org/) (`opencv-python`) | Apache-2.0 |
| [PyInstaller](https://pyinstaller.org/) (build only) | GPL-2.0-or-later with a bootloader exception |
| [Pillow](https://python-pillow.org/) (only for `tools/make_shapes.py`) | MIT-CMU (HPND) |

`shapes.npz` contains only numeric silhouette features computed from chess glyphs of the DejaVu Sans, GNU FreeFont (FreeMono, FreeSerif) and GNU Unifont fonts; no font files are distributed.

The .exe file icon is from the [Aurora Station wiki page](https://wiki.aurorastation.org/index.php/Stellar_Corporate_Conglomerate), author not specified.

Stockfish is a separate program started as a subprocess. If you ship a Stockfish binary in this repository or in a release archive, keep its `Copying.txt` and `AUTHORS` files next to it and add a note with a link to the matching source code (for example, the release tag on <https://github.com/official-stockfish/Stockfish>). Please verify the current terms of every dependency before redistributing.

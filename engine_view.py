"""Turns a position into what has to be shown: arrows, evaluation and the last move icon."""
import chess

import quality
from analysis import MATE

MULTIPV = 5


def cached_lines(analyzer, board, think, cache):
    key = (board.fen(), think)
    if key not in cache:
        if len(cache) > 200:
            cache.clear()
        cache[key] = analyzer.lines(board, think, MULTIPV)
    return cache[key]


def _eval_of(board, lines):
    """(White's expected result, label) for the evaluation bar."""
    if board.is_checkmate():
        return (0.0, "0-1") if board.turn else (1.0, "1-0")
    if board.is_game_over() or not lines:
        return 0.5, "½"
    cp, mate = lines[0].cp, lines[0].mate
    if not board.turn:
        cp, mate = -cp, None if mate is None else -mate
    label = f"M{abs(mate)}" if mate is not None else f"{abs(cp) / 100:.1f}"
    return quality.win_prob(cp, mate), label


def analyze(analyzer, board, player, cfg, think, cache):
    """player: the colour at the bottom of the board. Returns a dict for the overlay."""
    show, colors = cfg["show"], cfg["colors"]
    over = board.is_game_over()
    lines = [] if over else cached_lines(analyzer, board, think, cache)
    res = {"arrows": [], "squares": [], "icon": None, "eval": _eval_of(board, lines),
           "move": None, "line": None, "quality": None}

    def arrow(move, color, width=1.0):
        res["arrows"].append((move, colors[color], width))
        if color == "threat" and show["opp_squares"]:
            res["squares"].append((move.to_square, colors[color]))

    # quality of the move that led to this position
    if board.move_stack:
        before = board.copy()
        move = before.pop()
        prev_lines = cached_lines(analyzer, before, think, cache)
        if prev_lines:
            if board.is_checkmate():
                after = 1.0
            elif over or not lines:
                after = 0.5
            else:
                after = 1.0 - quality.win_prob(lines[0].cp, lines[0].mate)
            kind = quality.classify(before, move, prev_lines, after)
            res["quality"] = (before.san(move), quality.KINDS[kind][2])
            if show["icons"]:
                res["icon"] = (move.to_square,) + quality.KINDS[kind][:2] + (kind,)
    if over or not lines:
        return res

    top = lines[0]
    if board.turn == player:
        options = analyzer.strength_options(cfg["strength"])
        if options:   # weakened engine: show only the move it would actually play
            move = analyzer.pick(board, think, options)
            line = next((x for x in lines if x.move == move), None)
        else:
            move, line = top.move, top
        res["move"], res["line"] = move, line
        if not options:
            greens, yellows = 0, 0
            for x in lines[1:]:
                loss = top.cp - x.cp
                if loss <= cfg["green_cp"] and show["good"] and greens < 2:
                    arrow(x.move, "good", 0.7)
                    greens += 1
                elif cfg["green_cp"] < loss <= cfg["yellow_cp"] and show["ok"] and not yellows:
                    arrow(x.move, "ok", 0.6)
                    yellows += 1
        if show["best"] and move:
            arrow(move, "best")   # drawn last, on top of the others
            if show["squares"]:
                res["squares"] += [(move.from_square, colors["best"]),
                                   (move.to_square, colors["best"])]
        # opponent's threats: what they would do if it were their turn right now
        if show["threats"] and not board.is_check():
            null = board.copy(stack=False)
            null.push(chess.Move.null())
            null = null.copy(stack=False)
            if null.is_valid() and not null.is_game_over():
                threats = cached_lines(analyzer, null, think, cache)
                shown = 0
                for x in threats:
                    forcing = null.is_capture(x.move) or null.gives_check(x.move)
                    if shown == 0 or (forcing and threats[0].cp - x.cp <= cfg["yellow_cp"]):
                        arrow(x.move, "threat", 0.7 if shown == 0 else 0.5)
                        shown += 1
                    if shown == 2:
                        break
    else:
        res["move"], res["line"] = top.move, top
        if show["opponent"]:
            likely = [x for x in lines[:3] if top.cp - x.cp <= cfg["yellow_cp"]
                      and (abs(top.cp) < MATE - 1000 or x is top)]
            for i, x in reversed(list(enumerate(likely))):
                arrow(x.move, "threat", 0.9 - 0.25 * i)
    return res

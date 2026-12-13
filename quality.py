"""Move quality from the loss of expected result, similar to the chess.com game review.

Thresholds follow the published chess.com "Expected Points" table. The win probability curve
is a rating-independent logistic approximation; "brilliant" and "great" are rough heuristics.
"""
import math

import chess

from analysis import VALUES

# name: (symbol, color, title)
KINDS = {
    "brilliant": ("!!", "#14b8a6", "Brilliant (approx.)"),
    "great": ("!", "#3b82f6", "Great (approx.)"),
    "best": ("★", "#16a34a", "Best"),
    "excellent": ("✓", "#22c55e", "Excellent"),
    "good": ("+", "#65a30d", "Good"),
    "inaccuracy": ("?!", "#ca8a04", "Inaccuracy"),
    "mistake": ("?", "#ea580c", "Mistake"),
    "blunder": ("??", "#dc2626", "Blunder"),
}


def win_prob(cp, mate=None):
    if mate is not None:
        return 1.0 if mate > 0 else 0.0
    return 1.0 / (1.0 + math.exp(-0.00368208 * max(-4000, min(4000, cp))))


def _is_sacrifice(before, move):
    piece = before.piece_at(move.from_square)
    if piece is None or piece.piece_type in (chess.PAWN, chess.KING):
        return False
    captured = before.piece_at(move.to_square)
    gain = VALUES[captured.piece_type] if captured else 0
    after = before.copy(stack=False)
    after.push(move)
    attackers = [after.piece_at(s) for s in after.attackers(after.turn, move.to_square)]
    if not attackers or VALUES[piece.piece_type] - gain < 200:
        return False
    defended = bool(after.attackers(not after.turn, move.to_square))
    cheapest = min(VALUES[a.piece_type] or 10000 for a in attackers)
    return not defended or cheapest < VALUES[piece.piece_type]


def classify(before, move, lines, after_win):
    """before: position before the move; lines: its analysis (best first);
    after_win: expected result of the mover after the move."""
    best = win_prob(lines[0].cp, lines[0].mate)
    is_best = move == lines[0].move
    loss = 0.0 if is_best else max(0.0, best - after_win)
    if loss < 0.02:
        if 0.45 < after_win < 0.97 and _is_sacrifice(before, move):
            return "brilliant"
        if (is_best and len(lines) > 1 and not before.is_capture(move)
                and best - win_prob(lines[1].cp, lines[1].mate) > 0.15):
            return "great"
    if is_best or loss <= 0.0005:
        return "best"
    for name, limit in (("excellent", 0.02), ("good", 0.05), ("inaccuracy", 0.10),
                        ("mistake", 0.20)):
        if loss <= limit:
            return name
    return "blunder"

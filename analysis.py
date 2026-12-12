"""Пошук найкращого ходу: Stockfish (UCI), якщо вказано шлях, інакше простий
вбудований alpha-beta пошук (слабкий, лише щоб утиліта працювала без рушія)."""
import os
import chess
import chess.engine

VALUES = {chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 330,
          chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0}
MATE = 100000


class Analyzer:
    def __init__(self, engine_path=""):
        self.engine = None
        self.name = "вбудований пошук (глибина 3)"
        if engine_path and os.path.isfile(engine_path):
            self.engine = chess.engine.SimpleEngine.popen_uci(engine_path)
            self.name = self.engine.id.get("name", "UCI-рушій")

    def close(self):
        if self.engine:
            try:
                self.engine.quit()
            except Exception:
                pass
            self.engine = None

    def best(self, board, think_time):
        """-> (move, cp, mate); cp і mate з точки зору сторони, що ходить."""
        if self.engine:
            info = self.engine.analyse(board, chess.engine.Limit(time=think_time))
            pv = info.get("pv")
            move = pv[0] if pv else self.engine.play(
                board, chess.engine.Limit(time=think_time)).move
            sc = info["score"].pov(board.turn)
            return move, sc.score(mate_score=MATE), sc.mate()
        return self._fallback(board, 3)

    # ---- вбудований пошук ----
    def _eval(self, b):
        s = 0
        for p in b.piece_map().values():
            v = VALUES[p.piece_type]
            s += v if p.color == b.turn else -v
        return s

    def _negamax(self, b, depth, alpha, beta):
        if b.is_checkmate():
            return -MATE - depth
        if b.is_stalemate() or b.is_insufficient_material():
            return 0
        if depth == 0:
            return self._eval(b)
        for m in sorted(b.legal_moves, key=lambda m: not b.is_capture(m)):
            b.push(m)
            v = -self._negamax(b, depth - 1, -beta, -alpha)
            b.pop()
            if v > alpha:
                alpha = v
                if alpha >= beta:
                    break
        return alpha

    def _fallback(self, board, depth):
        b = board.copy()
        best, best_v = None, -MATE * 2
        for m in sorted(b.legal_moves, key=lambda m: not b.is_capture(m)):
            b.push(m)
            v = -self._negamax(b, depth - 1, -MATE * 2, -best_v)
            b.pop()
            if best is None or v > best_v:
                best, best_v = m, v
        mate = None
        if abs(best_v) >= MATE - 10:
            plies = depth - (abs(best_v) - MATE)
            mate = (plies + 1) // 2 if best_v > 0 else -((plies + 1) // 2)
        return best, best_v, mate

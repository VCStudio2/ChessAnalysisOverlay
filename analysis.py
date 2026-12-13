"""Position analysis: Stockfish (UCI) if available, otherwise a simple built-in alpha-beta
search (weak, only so that the tool works without an engine)."""
import os
from collections import namedtuple

import chess
import chess.engine

VALUES = {chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 330,
          chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0}
MATE = 100000

# cp and mate are from the point of view of the side to move
Line = namedtuple("Line", "move cp mate")


class Analyzer:
    def __init__(self, engine_path=""):
        self.engine = None
        self.name = "built-in search (depth 3)"
        if engine_path and os.path.isfile(engine_path):
            self.engine = chess.engine.SimpleEngine.popen_uci(engine_path)
            self.name = self.engine.id.get("name", "UCI engine")

    def close(self):
        if self.engine:
            try:
                self.engine.quit()
            except Exception:
                pass
            self.engine = None

    def lines(self, board, think_time, multipv=1):
        """Best moves at full strength, best first."""
        if not self.engine:
            return self._fallback(board, 3)[:multipv]
        infos = self.engine.analyse(board, chess.engine.Limit(time=think_time), multipv=multipv)
        out = []
        for info in infos:
            if info.get("pv") and "score" in info:
                sc = info["score"].pov(board.turn)
                out.append(Line(info["pv"][0], sc.score(mate_score=MATE), sc.mate()))
        return out

    def strength_options(self, percent):
        """UCI options for a playing strength below 100 %, limits are taken from the engine."""
        if not self.engine or percent >= 100:
            return {}
        opts = self.engine.options

        def scale(o):
            return int(round(o.min + (o.max - o.min) * max(0, percent) / 100))

        if "UCI_LimitStrength" in opts and "UCI_Elo" in opts:
            return {"UCI_LimitStrength": True, "UCI_Elo": scale(opts["UCI_Elo"])}
        if "Skill Level" in opts:
            return {"Skill Level": scale(opts["Skill Level"])}
        return {}

    def pick(self, board, think_time, options):
        """The move a strength-limited engine would play (options are restored afterwards)."""
        return self.engine.play(board, chess.engine.Limit(time=think_time), options=options).move

    # ---- built-in search ----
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
        b = board.copy(stack=False)
        out = []
        for m in list(b.legal_moves):
            b.push(m)
            v = -self._negamax(b, depth - 1, -MATE * 2, MATE * 2)
            b.pop()
            mate = None
            if abs(v) >= MATE - 10:
                plies = depth - (abs(v) - MATE)
                mate = (plies + 1) // 2 if v > 0 else -((plies + 1) // 2)
            out.append(Line(m, v, mate))
        return sorted(out, key=lambda x: -x.cp)

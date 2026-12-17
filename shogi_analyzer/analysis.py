"""棋譜の全局面をエンジンで解析し、1手ごとの勝率の落ち幅を出す。"""

from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass, field, asdict

import cshogi

from .kifu import Game
from .usi import USIEngine, Score, SearchResult

# 評価値(cp)→勝率 の変換係数。将棋ソフトでよく使われる 600 を既定値にする。
DEFAULT_WINRATE_SCALE = 600.0

# 勝率の落ち幅(0〜1)による分類のしきい値
THRESHOLDS = [
    (0.30, "大悪手"),
    (0.15, "悪手"),
    (0.07, "疑問手"),
]


def winrate(score: Score, scale: float = DEFAULT_WINRATE_SCALE) -> float:
    """手番側から見た勝率(0〜1)。"""
    if score.mate is not None:
        return 1.0 if score.mate > 0 else 0.0
    cp = score.cp or 0
    return 1.0 / (1.0 + math.exp(-cp / scale))


def classify(loss: float) -> str | None:
    for th, label in THRESHOLDS:
        if loss >= th:
            return label
    return None


@dataclass
class PositionEval:
    ply: int                  # この局面までに指された手数(0 = 開始局面)
    turn: int                 # 手番 (0=先手, 1=後手)
    score: dict               # 手番側から見た評価 {"cp":..., "mate":...}
    bestmove: str | None
    pv: list[str]
    terminal: bool = False    # 詰み等で指し手がない局面


@dataclass
class MoveEval:
    ply: int                  # 何手目か(1始まり)
    side: int                 # 指した側
    move: str                 # 実際に指した手(USI)
    bestmove: str | None      # その局面での最善手(USI)
    before: float             # 指す前の、指した側から見た勝率
    after: float              # 指した後の、指した側から見た勝率
    loss: float               # 勝率の落ち幅(>=0)
    label: str | None         # 疑問手/悪手/大悪手
    time: int | None = None   # 消費秒数


@dataclass
class Analysis:
    engine_name: str
    settings: dict
    positions: list[PositionEval] = field(default_factory=list)
    moves: list[MoveEval] = field(default_factory=list)

    def sente_winrates(self, scale: float = DEFAULT_WINRATE_SCALE) -> list[float]:
        out = []
        for p in self.positions:
            w = winrate(Score.from_dict(p.score), scale)
            out.append(w if p.turn == cshogi.BLACK else 1.0 - w)
        return out

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=1)

    @staticmethod
    def from_json(text: str) -> "Analysis":
        d = json.loads(text)
        return Analysis(
            engine_name=d["engine_name"],
            settings=d["settings"],
            positions=[PositionEval(**p) for p in d["positions"]],
            moves=[MoveEval(**m) for m in d["moves"]],
        )


def analyze_game(game: Game, engine: USIEngine, byoyomi_ms: int = 1000,
                 nodes: int | None = None, scale: float = DEFAULT_WINRATE_SCALE,
                 progress: bool = True, on_progress=None) -> Analysis:
    board = cshogi.Board(game.start_sfen)
    positions: list[PositionEval] = []
    n = len(game.moves)
    for ply in range(n + 1):
        if progress:
            print(f"\r解析中 {ply}/{n}", end="", file=sys.stderr, flush=True)
        if on_progress:
            on_progress(ply, n)
        if board.is_game_over():
            positions.append(PositionEval(ply, board.turn, Score(mate=-1).to_dict(), None, [], True))
        else:
            r: SearchResult = engine.analyze(game.start_sfen, game.moves[:ply], byoyomi_ms, nodes)
            score = r.score
            if r.bestmove == "resign" and score.mate is None and (score.cp or 0) > -3000:
                score = Score(cp=-3000)
            elif r.bestmove == "win":
                score = Score(mate=1)
            best = None if r.bestmove in ("resign", "win") else r.bestmove
            positions.append(PositionEval(ply, board.turn, score.to_dict(), best, r.pv))
        if ply < n:
            board.push_usi(game.moves[ply])
    if progress:
        print(file=sys.stderr)

    analysis = Analysis(
        engine_name=engine.name,
        settings={"byoyomi_ms": byoyomi_ms, "nodes": nodes, "winrate_scale": scale},
        positions=positions,
    )
    analysis.moves = compute_move_evals(game, positions, scale)
    return analysis


def compute_move_evals(game: Game, positions: list[PositionEval],
                       scale: float = DEFAULT_WINRATE_SCALE) -> list[MoveEval]:
    moves = []
    for k in range(1, len(game.moves) + 1):
        pb, pa = positions[k - 1], positions[k]
        side = pb.turn
        before = winrate(Score.from_dict(pb.score), scale)
        after = 1.0 - winrate(Score.from_dict(pa.score), scale)
        played = game.moves[k - 1]
        if played == pb.bestmove:
            # 最善手を指したなら、探索の揺れで出る差は悪手扱いしない
            loss = 0.0
        else:
            loss = max(0.0, before - after)
        moves.append(MoveEval(
            ply=k, side=side, move=played, bestmove=pb.bestmove,
            before=before, after=after, loss=loss, label=classify(loss),
            time=game.times[k - 1] if k - 1 < len(game.times) else None,
        ))
    return moves

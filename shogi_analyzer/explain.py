"""悪手の「なぜ悪いか」と、対局全体の敗因をルールベースで説明する。"""

from __future__ import annotations

from dataclasses import dataclass, field

import cshogi

from .analysis import Analysis, MoveEval, PositionEval, winrate
from .kifu import Game, SIDE_NAMES
from .notation import MARKS, move_to_ja, line_to_ja
from .usi import Score

# 駒の価値(歩=1)。説明用のおおまかな値。
# cshogi の駒種: 1歩 2香 3桂 4銀 5角 6飛 7金 8玉 9と 10成香 11成桂 12成銀 13馬 14龍
PIECE_VALUE = {1: 1, 2: 3, 3: 4, 4: 5, 5: 8, 6: 10, 7: 6, 8: 0,
               9: 5, 10: 5, 11: 5, 12: 5, 13: 11, 14: 12}
HAND_VALUE = [1, 3, 4, 5, 6, 8, 10]  # 持ち駒の並び: 歩香桂銀金角飛
PIECE_NAME = {1: "歩", 2: "香", 3: "桂", 4: "銀", 5: "角", 6: "飛", 7: "金", 8: "玉",
              9: "と金", 10: "成香", 11: "成桂", 12: "成銀", 13: "馬", 14: "龍"}

PHASES = [(30, "序盤"), (80, "中盤"), (10**9, "終盤")]
PV_PLIES = 8  # 駒の損得を見るときに進める読み筋の手数(自分の手を含めて数える)


def phase_of(ply: int) -> str:
    for limit, name in PHASES:
        if ply <= limit:
            return name
    return "終盤"


def material(board: cshogi.Board, side: int) -> int:
    """side から見た駒の損得(自分の駒の価値 - 相手の駒の価値)。"""
    total = 0
    for p in board.pieces:
        if p == 0:
            continue
        color = cshogi.BLACK if p < 16 else cshogi.WHITE
        v = PIECE_VALUE.get(p & 15, 0)
        total += v if color == side else -v
    for color, hand in enumerate(board.pieces_in_hand):
        v = sum(n * HAND_VALUE[i] for i, n in enumerate(hand))
        total += v if color == side else -v
    return total


@dataclass
class LineInfo:
    material_change: int          # 読み筋を進めたときの、指した側の駒の損得の変化
    opponent_checks: int          # 読み筋の中で相手が王手した回数
    captured_by_opponent: list[str] = field(default_factory=list)
    captured_by_me: list[str] = field(default_factory=list)


def follow_line(board: cshogi.Board, moves: list[str], me: int, plies: int = PV_PLIES) -> LineInfo:
    """読み筋を進めて駒の損得を見る。最後に自分が駒を取って終わると得に見えすぎるので、
    相手の手で終わるところまでで打ち切る。"""
    b = board.copy()
    moves = moves[:plies]
    if b.turn == me:
        n = len(moves) - (len(moves) % 2)        # 自分→相手→…→相手 で偶数手
    else:
        n = len(moves) - (1 - len(moves) % 2)    # 相手→自分→…→相手 で奇数手
    moves = moves[:max(n, 0)]
    start = material(b, me)
    checks = 0
    lost, gained = [], []
    for u in moves:
        m = b.move_from_usi(u)
        if not m or not b.is_legal(m):
            break
        cap = b.piece(cshogi.move_to(m)) if not cshogi.move_is_drop(m) else 0
        mover = b.turn
        b.push(m)
        if cap:
            name = PIECE_NAME.get(cap & 15, "?")
            (gained if mover == me else lost).append(name)
        if mover != me and b.is_check():
            checks += 1
    return LineInfo(material(b, me) - start, checks, lost, gained)


@dataclass
class MoveExplanation:
    ply: int
    side: int
    played_ja: str
    best_ja: str | None
    best_line_ja: str
    refutation_ja: str          # 実際の手の後の相手の最善の応手(読み筋)
    reasons: list[str]
    phase: str


def explain_move(game: Game, analysis: Analysis, mv: MoveEval) -> MoveExplanation:
    board = cshogi.Board(game.start_sfen)
    for u in game.moves[: mv.ply - 1]:
        board.push_usi(u)
    prev = board.peek() if board.history else None
    pb: PositionEval = analysis.positions[mv.ply - 1]
    pa: PositionEval = analysis.positions[mv.ply]
    me = mv.side
    played_ja = move_to_ja(board, mv.move, prev)
    best_ja = move_to_ja(board, mv.bestmove, prev) if mv.bestmove else None
    best_line_ja = line_to_ja(board, pb.pv, 10)

    after_board = board.copy()
    after_board.push_usi(mv.move)
    refutation_ja = line_to_ja(after_board, pa.pv, 10)

    reasons: list[str] = []
    sb, sa = Score.from_dict(pb.score), Score.from_dict(pa.score)
    opp = MARKS[1 - me]

    # 1. 詰みを逃した / 詰みを許した
    if sb.mate is not None and sb.mate > 0 and not (sa.mate is not None and sa.mate < 0):
        reasons.append(f"ここでは{best_ja}から{sb.mate}手で詰ませる手順がありました。詰みを逃しています。")
    if sa.mate is not None and sa.mate > 0:
        if sb.mate is not None and sb.mate < 0:
            reasons.append(f"すでに相手に詰み筋があり、どう指しても詰まされる局面でした（{sa.mate}手詰め）。")
        else:
            reasons.append(f"この手で相手に{sa.mate}手詰めが生じました。最善手なら詰みはありません。")

    # 2. 駒の損得（相手の応手を数手進めて比べる）
    refute = follow_line(after_board, pa.pv, me, PV_PLIES - 1)
    best = follow_line(board, pb.pv, me, PV_PLIES)
    diff = best.material_change - refute.material_change
    if pa.pv and diff >= 2:  # 取り返せる交換なら言わない
        first = after_board.move_from_usi(pa.pv[0])
        if first and not cshogi.move_is_drop(first):
            cap = after_board.piece(cshogi.move_to(first))
            if cap and PIECE_VALUE.get(cap & 15, 0) >= 3:
                reasons.append(f"直後に{line_to_ja(after_board, pa.pv[:1])}と"
                               f"{PIECE_NAME.get(cap & 15)}を取られます。")
    if diff >= 3:
        lost = "・".join(refute.captured_by_opponent) or "駒"
        reasons.append(f"読み筋を{PV_PLIES}手ほど進めると、最善手と比べて歩{diff}枚分ほどの駒損になります"
                       f"（取られる駒: {lost}）。")
    if refute.opponent_checks >= 2 and not any("詰" in r for r in reasons):
        reasons.append(f"相手の王手が{refute.opponent_checks}回続く展開になり、自玉が危険になります。")

    # 3. 最善手で取れた駒を見逃した
    if mv.bestmove:
        bm = board.move_from_usi(mv.bestmove)
        if bm and not cshogi.move_is_drop(bm):
            cap = board.piece(cshogi.move_to(bm))
            if cap and PIECE_VALUE.get(cap & 15, 0) >= 5 and best.material_change >= 3:
                reasons.append(f"最善手の{best_ja}なら{PIECE_NAME.get(cap & 15)}が取れていました。")

    if not reasons:
        reasons.append("駒の損得よりも、駒の働きや玉の堅さで差がつく手です。"
                       "最善手と読み筋を盤面で見比べてみてください。")

    if mv.time is not None:
        if mv.time <= 2 and mv.loss >= 0.15:
            reasons.append(f"考慮時間は{mv.time}秒でした。ノータイムで指して形勢を損ねています。")

    return MoveExplanation(mv.ply, me, played_ja, best_ja, best_line_ja, refutation_ja,
                           reasons, phase_of(mv.ply))


@dataclass
class LossSummary:
    my_side: int | None
    lost: bool | None
    worst: list[MoveEval]                # 落ち幅の大きい手(自分の手)
    turning_point: MoveEval | None       # 形勢を損ねて、その後一度も戻らなかった手
    phase_stats: dict                    # 局面ごとの疑問手・悪手の数
    headline: str


def summarize(game: Game, analysis: Analysis, my_side: int | None, top_n: int = 3) -> LossSummary:
    moves = analysis.moves
    targets = [m for m in moves if my_side is None or m.side == my_side]
    worst = sorted([m for m in targets if m.label], key=lambda m: -m.loss)[:top_n]

    lost = None
    if my_side is not None and game.winner is not None:
        lost = game.winner != my_side

    # 「形勢逆転の手」: 指した側の勝率が50%以上から50%未満になり、以後その側が一度も50%に戻らなかった手
    sente = analysis.sente_winrates(analysis.settings.get("winrate_scale", 600.0))
    turning = None
    for m in targets:
        view = [w if m.side == cshogi.BLACK else 1 - w for w in sente]
        if view[m.ply - 1] >= 0.5 and view[m.ply] < 0.5 and all(v < 0.5 for v in view[m.ply:]):
            turning = m
    if turning and turning.label and turning not in worst:
        worst.append(turning)  # 逆転の手は必ず詳しく見せる
    phase_stats: dict[str, dict] = {}
    for _, name in PHASES:
        ms = [m for m in targets if phase_of(m.ply) == name]
        phase_stats[name] = {
            "moves": len(ms),
            "dubious": sum(1 for m in ms if m.label),
            "bad": sum(1 for m in ms if m.label in ("悪手", "大悪手")),
            "loss_sum": sum(m.loss for m in ms),
        }

    if not worst:
        headline = "大きな悪手は見つかりませんでした。"
        if lost:
            headline += "小さな損の積み重ねか、時間切れなど盤上以外の要因で負けた可能性があります。"
    else:
        key = worst[0]
        who = "" if my_side is not None else SIDE_NAMES[key.side] + "の"
        headline = (f"{'一番の敗因' if lost else '一番の問題手'}は{who}{key.ply}手目（{phase_of(key.ply)}）。"
                    f"勝率 {key.before:.0%} → {key.after:.0%}。")
        if turning and turning is not key:
            headline += f"形勢が逆転したのは{turning.ply}手目です。"
        worst_phase = max(phase_stats.items(), key=lambda kv: kv[1]["loss_sum"])[0]
        headline += f"{worst_phase}で勝率を一番落としています。"
    return LossSummary(my_side, lost, worst, turning, phase_stats, headline)

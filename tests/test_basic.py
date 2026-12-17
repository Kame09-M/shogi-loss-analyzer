"""エンジンなしで動く基本テスト。 python -m pytest tests"""

from pathlib import Path

import cshogi

from shogi_analyzer.analysis import PositionEval, compute_move_evals, winrate, classify
from shogi_analyzer.explain import follow_line, material
from shogi_analyzer.kifu import parse_text, load_game, find_player_side
from shogi_analyzer.usi import Score, _parse_info

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "sample_wars.kif"

WARS_KIF = """開始日時：2026/12/10 21:15:03
棋戦：将棋ウォーズ(10分切れ負け)
手合割：平手
先手：alice 1級
後手：bob 初段
手数----指手---------消費時間--
   1 7六歩(77)   ( 0:01/00:00:01)
   2 3四歩(33)   ( 0:02/00:00:02)
   3 2二角成(88)   ( 0:03/00:00:04)
   4 同銀(31)   ( 0:01/00:00:03)
   5 切れ負け
まで4手で時間切れにより後手の勝ち
"""


def test_parse_wars_style_kif():
    g = parse_text(WARS_KIF)
    assert g.moves == ["7g7f", "3c3d", "8h2b+", "3a2b"]
    assert g.names == ["alice 1級", "bob 初段"]
    assert g.winner == cshogi.WHITE
    assert g.times[:4] == [1, 2, 3, 1]
    assert find_player_side(g, "alice") == cshogi.BLACK
    assert find_player_side(g, "後手") == cshogi.WHITE


def test_parse_usi_and_csa():
    g = parse_text("position startpos moves 7g7f 3c3d")
    assert g.moves == ["7g7f", "3c3d"]
    g = parse_text("N+alice\nN-bob\nPI\n+\n+7776FU\nT3\n-3334FU\nT5\n%TORYO\n")
    assert g.moves == ["7g7f", "3c3d"] and g.times == [3, 5] and g.winner == cshogi.WHITE


def test_sample_file_loads():
    g = load_game(str(SAMPLE))
    assert len(g.moves) == 124 and g.winner == cshogi.WHITE


def test_winrate_and_classify():
    assert abs(winrate(Score(cp=0)) - 0.5) < 1e-9
    assert winrate(Score(mate=3)) == 1.0 and winrate(Score(mate=-1)) == 0.0
    assert classify(0.31) == "大悪手" and classify(0.2) == "悪手" and classify(0.08) == "疑問手"
    assert classify(0.02) is None


def test_move_eval_uses_both_sides_views():
    g = parse_text("position startpos moves 7g7f 3c3d")
    pos = [
        PositionEval(0, 0, {"cp": 0, "mate": None}, "2g2f", []),
        PositionEval(1, 1, {"cp": 600, "mate": None}, "8c8d", []),  # 先手が7六歩を指したら後手が良くなった
        PositionEval(2, 0, {"cp": 0, "mate": None}, "2g2f", []),
    ]
    ev = compute_move_evals(g, pos)
    assert ev[0].before == 0.5 and ev[0].after < 0.3 and ev[0].label == "悪手"
    assert ev[1].loss > 0.2  # 後手も勝率を落とした


def test_parse_info_line():
    info = _parse_info("info depth 10 seldepth 12 multipv 1 score cp -45 nodes 1000 pv 7g7f 3c3d")
    assert info["score"] == Score(cp=-45) and info["pv"] == ["7g7f", "3c3d"]
    info = _parse_info("info depth 5 score mate -3 pv 5a4b")
    assert info["score"] == Score(mate=-3)


def test_follow_line_counts_material_until_opponent_move():
    b = cshogi.Board()
    for u in ["7g7f", "3c3d"]:
        b.push_usi(u)
    assert material(b, cshogi.BLACK) == 0
    # 先手が角を交換して、後手が取り返すところまで: 損得なし
    info = follow_line(b, ["8h2b+", "3a2b"], cshogi.BLACK, 2)
    assert info.material_change == 0
    # 後手の応手で終わらない読み筋(1手だけ)は数えない
    info = follow_line(b, ["8h2b+"], cshogi.BLACK, 1)
    assert info.material_change == 0

"""指し手の日本語表記などの小物。"""

from __future__ import annotations

import cshogi
import cshogi.KIF

MARKS = ["▲", "△"]


def move_to_ja(board: cshogi.Board, usi: str, prev_move: int | None = None) -> str:
    """board(指す前の局面)での USI 指し手を「▲７六歩(77)」形式にする。"""
    m = board.move_from_usi(usi)
    if not m:
        return usi
    return MARKS[board.turn] + cshogi.KIF.move_to_kif(m, prev_move)


def line_to_ja(board: cshogi.Board, usi_moves: list[str], limit: int = 10) -> str:
    """読み筋(PV)を日本語表記の文字列にする。board は変更しない。"""
    b = board.copy()
    prev = b.peek() if b.move_number > 1 and b.history else None
    out = []
    for u in usi_moves[:limit]:
        m = b.move_from_usi(u)
        if not m or not b.is_legal(m):
            break
        out.append(MARKS[b.turn] + cshogi.KIF.move_to_kif(m, prev))
        b.push(m)
        prev = m
    return " ".join(out)

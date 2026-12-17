"""棋譜(KIF / CSA / USI)を読み込んで、開始局面と指し手(USI形式)の列にする。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import cshogi
import cshogi.KIF

BLACK, WHITE = cshogi.BLACK, cshogi.WHITE
SIDE_NAMES = ["先手", "後手"]


@dataclass
class Game:
    start_sfen: str
    moves: list[str]                       # USI形式の指し手
    names: list[str | None] = field(default_factory=lambda: [None, None])
    times: list[int | None] = field(default_factory=list)  # 1手ごとの消費秒数
    winner: int | None = None              # BLACK / WHITE / None(不明・引き分け)
    result_text: str = ""
    header: dict[str, str] = field(default_factory=dict)


class KifuError(Exception):
    pass


def load_game(path_or_text: str) -> Game:
    p = Path(path_or_text)
    if len(path_or_text) < 1024 and "\n" not in path_or_text and p.exists():
        text = _read_text(p)
    else:
        text = path_or_text
    return parse_text(text)


def _read_text(p: Path) -> str:
    raw = p.read_bytes()
    for enc in ("utf-8-sig", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_text(text: str) -> Game:
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise KifuError("棋譜が空です")
    first = text.split("\n", 1)[0].strip()
    if first.startswith(("position", "startpos", "sfen")):
        return _parse_usi(text)
    if re.search(r"^[+-]\d{4}[A-Z]{2}", text, re.M):
        return _parse_csa(text)
    return _parse_kif(text)


# ---------------------------------------------------------------- USI
def _parse_usi(text: str) -> Game:
    tokens = text.split()
    if tokens[0] == "position":
        tokens = tokens[1:]
    if tokens[0] == "startpos":
        sfen = cshogi.STARTING_SFEN
        rest = tokens[1:]
    elif tokens[0] == "sfen":
        sfen = " ".join(tokens[1:5])
        rest = tokens[5:]
    else:
        raise KifuError("USI形式の position 行を読めませんでした")
    moves = rest[1:] if rest and rest[0] == "moves" else []
    _validate(sfen, moves)
    return Game(start_sfen=sfen, moves=moves, times=[None] * len(moves))


# ---------------------------------------------------------------- CSA
def _parse_csa(text: str) -> Game:
    board = cshogi.Board()
    names: list[str | None] = [None, None]
    moves: list[str] = []
    times: list[int | None] = []
    winner = None
    result = ""
    for line in text.split("\n"):
        for part in line.split(","):
            part = part.strip()
            if part.startswith("N+"):
                names[BLACK] = part[2:]
            elif part.startswith("N-"):
                names[WHITE] = part[2:]
            elif re.match(r"^[+-]\d{4}[A-Z]{2}$", part):
                m = board.move_from_csa(part[1:])
                if not m or not board.is_legal(m):
                    raise KifuError(f"{len(moves) + 1}手目 {part} が不正な手です")
                moves.append(cshogi.move_to_usi(m))
                board.push(m)
                times.append(None)
            elif part.startswith("T") and part[1:].isdigit() and times:
                times[-1] = int(part[1:])
            elif part.startswith("%"):
                result = part
                if part in ("%TORYO", "%TIME_UP", "%ILLEGAL_MOVE"):
                    winner = 1 - board.turn  # 手番側の負け
                elif part == "%KACHI":
                    winner = board.turn
    return Game(start_sfen=cshogi.STARTING_SFEN, moves=moves, names=names, times=times,
                winner=winner, result_text=result)


# ---------------------------------------------------------------- KIF
_HALF_TO_FULL = str.maketrans("123456789", "１２３４５６７８９")
_KANJI_NUM = "一二三四五六七八九"


def _normalize_kif(text: str) -> str:
    out = []
    for line in text.split("\n"):
        m = re.match(r"^(\s*\d+\s+)(.*)$", line)
        if m and not line.lstrip().startswith("*"):
            body = m.group(2)
            # 「同歩」「同 歩」→「同　歩」
            body = re.sub(r"^同[ 　]*", "同　", body)
            # 「7六歩」のような半角の筋 → 全角
            body = re.sub(r"^([1-9])(?=[" + _KANJI_NUM + "])",
                          lambda mm: mm.group(1).translate(_HALF_TO_FULL), body)
            # 「(77)」の前の余分な空白
            body = re.sub(r"\s+\((\d\d)\)", r"(\1)", body)
            line = m.group(1) + body
        out.append(line)
    return "\n".join(out)


def _parse_kif(text: str) -> Game:
    norm = _normalize_kif(text)
    try:
        parser = cshogi.KIF.Parser.parse_str(norm)
    except Exception as e:  # cshogi の例外は種類が色々なのでまとめて扱う
        raise KifuError(f"KIFの読み込みに失敗しました: {e}") from e
    if not parser.moves and "手数" not in text and "手合割" not in text:
        raise KifuError("棋譜の形式を判別できませんでした（KIF / CSA / USI に対応）")

    board = cshogi.Board(parser.sfen)
    usi_moves = []
    for i, m in enumerate(parser.moves):
        if not board.is_legal(m):
            raise KifuError(f"{i + 1}手目が不正な手として読み込まれました。棋譜の形式を確認してください")
        usi_moves.append(cshogi.move_to_usi(m))
        board.push(m)

    winner = parser.win if parser.win in (cshogi.BLACK_WIN, cshogi.WHITE_WIN) else None
    if winner is not None:
        winner = BLACK if winner == cshogi.BLACK_WIN else WHITE
    result_line = ""
    for line in text.split("\n"):
        if line.strip().startswith("まで"):
            result_line = line.strip()
    if winner is None and result_line:
        # 将棋ウォーズの「時間切れにより後手の勝ち」なども拾う
        mm = re.search(r"(先手|後手|下手|上手)の(勝ち|反則勝ち|入玉勝ち)", result_line)
        if mm:
            winner = BLACK if mm.group(1) in ("先手", "下手") else WHITE
    if winner is None:
        # 「投了」「切れ負け」「詰み」などで終わっている場合は、その時点の手番側の負け
        if re.search(r"^\s*\d+\s+(投了|切れ負け|詰み)", text, re.M):
            winner = 1 - board.turn

    times = list(parser.times[: len(usi_moves)])
    times += [None] * (len(usi_moves) - len(times))
    return Game(
        start_sfen=parser.sfen,
        moves=usi_moves,
        names=[_clean_name(n) for n in parser.names],
        times=times,
        winner=winner,
        result_text=result_line,
        header=dict(parser.var_info),
    )


def _clean_name(n: str | None) -> str | None:
    return n.strip() if n else n


def _validate(sfen: str, moves: list[str]) -> None:
    board = cshogi.Board(sfen)
    for i, u in enumerate(moves):
        m = board.move_from_usi(u)
        if not m or not board.is_legal(m):
            raise KifuError(f"{i + 1}手目 {u} が不正な手です")
        board.push(m)


def find_player_side(game: Game, me: str | None) -> int | None:
    """--me で指定された名前(または「先手」「後手」)から自分の手番を決める。"""
    if me is None:
        return None
    if me in ("先手", "black", "b", "sente"):
        return BLACK
    if me in ("後手", "white", "w", "gote"):
        return WHITE
    for side in (BLACK, WHITE):
        n = game.names[side]
        if n and (n == me or n.split()[0] == me or n.startswith(me)):
            return side
    return None

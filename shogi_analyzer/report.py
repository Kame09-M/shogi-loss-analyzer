"""解析結果を1つのHTMLファイル(外部ファイル不要)にまとめる。"""

from __future__ import annotations

import html

import cshogi

from .analysis import Analysis
from .explain import MoveExplanation, LossSummary, explain_move, summarize, phase_of
from .kifu import Game, SIDE_NAMES
from .notation import move_to_ja

KANJI = {1: "歩", 2: "香", 3: "桂", 4: "銀", 5: "角", 6: "飛", 7: "金", 8: "玉",
         9: "と", 10: "杏", 11: "圭", 12: "全", 13: "馬", 14: "龍"}
HAND_KANJI = ["歩", "香", "桂", "銀", "金", "角", "飛"]
LABEL_COLOR = {"疑問手": "#e0a800", "悪手": "#e8590c", "大悪手": "#c92a2a"}
FILE_JA = "１２３４５６７８９"
RANK_JA = "一二三四五六七八九"


def esc(s) -> str:
    return html.escape(str(s))


# ------------------------------------------------------------------ 盤面
def board_svg(board: cshogi.Board, played: str | None = None, best: str | None = None,
              flip: bool = False, cell: int = 36) -> str:
    pad_x, pad_top = 24, 34
    size = cell * 9
    W, H = size + pad_x * 2, size + pad_top * 2
    parts = [f'<svg class="board" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
             f'xmlns="http://www.w3.org/2000/svg" font-family="serif">']
    parts.append(f'<rect x="{pad_x}" y="{pad_top}" width="{size}" height="{size}" fill="#f3d9a4" stroke="#333"/>')

    def xy(sq: int) -> tuple[float, float]:
        f, r = sq // 9, sq % 9
        col, row = (f, 8 - r) if flip else (8 - f, r)
        return pad_x + col * cell, pad_top + row * cell

    def hl(usi: str | None, color: str):
        if not usi:
            return None
        m = board.move_from_usi(usi)
        if not m:
            return None
        to = cshogi.move_to(m)
        x, y = xy(to)
        parts.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" fill="{color}" fill-opacity="0.35"/>')
        if not cshogi.move_is_drop(m):
            fx, fy = xy(cshogi.move_from(m))
            parts.append(f'<rect x="{fx}" y="{fy}" width="{cell}" height="{cell}" fill="{color}" fill-opacity="0.15"/>')
            return (fx + cell / 2, fy + cell / 2, x + cell / 2, y + cell / 2)
        return None

    played_line = hl(played, "#e03131")
    best_line = hl(best, "#1c7ed6") if best and best != played else None

    for i in range(1, 9):
        parts.append(f'<line x1="{pad_x + i * cell}" y1="{pad_top}" x2="{pad_x + i * cell}" y2="{pad_top + size}" stroke="#333" stroke-width="0.6"/>')
        parts.append(f'<line x1="{pad_x}" y1="{pad_top + i * cell}" x2="{pad_x + size}" y2="{pad_top + i * cell}" stroke="#333" stroke-width="0.6"/>')
    for c in range(9):
        f = c if flip else 8 - c
        parts.append(f'<text x="{pad_x + c * cell + cell / 2}" y="{pad_top - 4}" font-size="11" text-anchor="middle">{FILE_JA[f]}</text>')
    for r in range(9):
        rr = 8 - r if flip else r
        parts.append(f'<text x="{pad_x + size + 4}" y="{pad_top + r * cell + cell / 2 + 4}" font-size="11">{RANK_JA[rr]}</text>')

    for sq, p in enumerate(board.pieces):
        if not p:
            continue
        x, y = xy(sq)
        cx, cy = x + cell / 2, y + cell / 2
        gote = p >= 16
        rotate = gote != flip
        color = "#b00" if (p & 15) >= 9 else "#111"
        tr = f' transform="rotate(180 {cx} {cy})"' if rotate else ""
        parts.append(f'<text x="{cx}" y="{cy + cell * 0.28}" font-size="{cell * 0.72}" text-anchor="middle" fill="{color}"{tr}>{KANJI.get(p & 15, "?")}</text>')

    for line, color in ((best_line, "#1c7ed6"), (played_line, "#e03131")):
        if line:
            x1, y1, x2, y2 = line
            parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="4" stroke-opacity="0.75" marker-end="url(#ah{color[1:]})"/>')
    parts.append('<defs>' + "".join(
        f'<marker id="ah{c[1:]}" markerWidth="4" markerHeight="4" refX="2" refY="2" orient="auto">'
        f'<path d="M0,0 L4,2 L0,4 z" fill="{c}"/></marker>' for c in ("#e03131", "#1c7ed6")) + '</defs>')

    def hand_text(color: int) -> str:
        h = board.pieces_in_hand[color]
        items = [HAND_KANJI[i] + (str(n) if n > 1 else "") for i, n in reversed(list(enumerate(h))) if n]
        return ("▲先手" if color == 0 else "△後手") + "の持駒：" + (" ".join(items) or "なし")

    bottom, top = (cshogi.WHITE, cshogi.BLACK) if flip else (cshogi.BLACK, cshogi.WHITE)
    parts.append(f'<text x="{pad_x}" y="{pad_top - 18}" font-size="12">{esc(hand_text(top))}</text>')
    parts.append(f'<text x="{pad_x}" y="{pad_top + size + 22}" font-size="12">{esc(hand_text(bottom))}</text>')
    parts.append("</svg>")
    return "".join(parts)


# ------------------------------------------------------------------ グラフ
def winrate_graph(analysis: Analysis, view_side: int, my_side_known: bool) -> str:
    sente = analysis.sente_winrates(analysis.settings.get("winrate_scale", 600.0))
    ws = sente if view_side == cshogi.BLACK else [1 - w for w in sente]
    n = max(1, len(ws) - 1)
    W, H, L, R, T, B = 860, 260, 40, 10, 10, 26
    pw, ph = W - L - R, H - T - B

    def X(i):
        return L + pw * i / n

    def Y(w):
        return T + ph * (1 - w)

    parts = [f'<svg viewBox="0 0 {W} {H}" width="100%" xmlns="http://www.w3.org/2000/svg" class="graph">']
    for p in (0, 0.25, 0.5, 0.75, 1):
        parts.append(f'<line x1="{L}" y1="{Y(p)}" x2="{W - R}" y2="{Y(p)}" stroke="{"#888" if p == 0.5 else "#ddd"}" stroke-width="1"/>')
        parts.append(f'<text x="{L - 4}" y="{Y(p) + 4}" font-size="10" text-anchor="end">{int(p * 100)}%</text>')
    for _, lim in ((0, 30), (0, 80)):
        if lim < n:
            parts.append(f'<line x1="{X(lim)}" y1="{T}" x2="{X(lim)}" y2="{T + ph}" stroke="#ccc" stroke-dasharray="3,3"/>')
    step = 10 if n <= 150 else 20
    for i in range(0, n + 1, step):
        parts.append(f'<text x="{X(i)}" y="{H - 8}" font-size="10" text-anchor="middle">{i}</text>')
    pts = " ".join(f"{X(i):.1f},{Y(w):.1f}" for i, w in enumerate(ws))
    parts.append(f'<polygon points="{X(0)},{Y(0)} {pts} {X(len(ws) - 1)},{Y(0)}" fill="#4dabf7" fill-opacity="0.18"/>')
    parts.append(f'<polyline points="{pts}" fill="none" stroke="#1c7ed6" stroke-width="2"/>')
    for m in analysis.moves:
        if not m.label or (my_side_known and m.side != view_side):
            continue
        c = LABEL_COLOR[m.label]
        r = {"疑問手": 3.5, "悪手": 5, "大悪手": 6.5}[m.label]
        parts.append(f'<a href="#ply-{m.ply}"><circle cx="{X(m.ply):.1f}" cy="{Y(ws[m.ply]):.1f}" r="{r}" fill="{c}">'
                     f'<title>{m.ply}手目 {m.label}（勝率 {m.before:.0%}→{m.after:.0%}）</title></circle></a>')
    parts.append("</svg>")
    return "".join(parts)


# ------------------------------------------------------------------ 本体
CSS = """
body{font-family:-apple-system,"Hiragino Sans","Noto Sans JP",sans-serif;max-width:960px;margin:24px auto;padding:0 16px;color:#222;line-height:1.6}
h1{font-size:22px;margin-bottom:4px} h2{font-size:18px;border-left:5px solid #1c7ed6;padding-left:8px;margin-top:32px}
.meta{color:#666;font-size:13px}
.headline{background:#fff4e6;border:1px solid #ffc078;border-radius:8px;padding:12px 16px;font-size:17px;font-weight:600}
.card{border:1px solid #ddd;border-radius:8px;padding:12px 16px;margin:16px 0;display:flex;gap:16px;flex-wrap:wrap}
.card .info{flex:1;min-width:280px}
.tag{display:inline-block;color:#fff;border-radius:4px;padding:0 6px;font-size:12px;margin-right:6px}
.played{color:#e03131;font-weight:600} .best{color:#1c7ed6;font-weight:600}
.line{font-size:13px;color:#444;background:#f8f9fa;border-radius:4px;padding:4px 8px}
table{border-collapse:collapse;width:100%;font-size:13px} th,td{border-bottom:1px solid #eee;padding:3px 6px;text-align:left}
tr.mine td:first-child{font-weight:600}
.legend span{margin-right:12px;font-size:12px}
.note{font-size:12px;color:#777}
"""


def render_report(game: Game, analysis: Analysis, my_side: int | None, top_n: int = 3) -> str:
    summary: LossSummary = summarize(game, analysis, my_side, top_n)
    view = my_side if my_side is not None else cshogi.BLACK
    flip = my_side == cshogi.WHITE

    names = [game.names[0] or "先手", game.names[1] or "後手"]
    if game.winner is None:
        result = game.result_text or "結果不明"
    else:
        result = f"{SIDE_NAMES[game.winner]}（{names[game.winner]}）の勝ち"
        if game.result_text:
            result += f" ／ {game.result_text}"
    me_text = "" if my_side is None else f"あなた: {SIDE_NAMES[my_side]}（{names[my_side]}）"

    out = ['<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8">',
           f'<title>棋譜解析 {esc(names[0])} vs {esc(names[1])}</title><style>{CSS}</style></head><body>']
    out.append(f'<h1>▲{esc(names[0])} vs △{esc(names[1])}</h1>')
    out.append(f'<div class="meta">{esc(result)}　{esc(me_text)}　{len(game.moves)}手<br>'
               f'エンジン: {esc(analysis.engine_name)}　'
               f'{"ノード数 " + str(analysis.settings["nodes"]) if analysis.settings.get("nodes") else "1局面 " + str(analysis.settings.get("byoyomi_ms")) + "ms"}</div>')

    out.append('<h2>まとめ</h2>')
    out.append(f'<div class="headline">{esc(summary.headline)}</div>')
    if summary.turning_point:
        tp = summary.turning_point
        anchor = f"ply-{tp.ply}" if tp.label else f"row-{tp.ply}"
        out.append(f'<p>形勢が入れ替わり、その後一度も取り戻せなかったのは <a href="#{anchor}">{tp.ply}手目</a> です'
                   f'（勝率 {tp.before:.0%} → {tp.after:.0%}）。</p>')

    rows = "".join(
        f'<tr><td>{name}</td><td>{s["moves"]}</td><td>{s["dubious"]}</td><td>{s["bad"]}</td><td>{s["loss_sum"] * 100:.0f}</td></tr>'
        for name, s in summary.phase_stats.items())
    out.append('<table style="max-width:520px"><tr><th>局面</th><th>手数</th><th>疑問手以上</th><th>悪手以上</th>'
               f'<th>失った勝率の合計(%)</th></tr>{rows}</table>'
               '<p class="note">序盤=30手目まで、中盤=80手目まで、終盤=それ以降（手数による目安です）。</p>')

    out.append(f'<h2>勝率グラフ（{"あなた" if my_side is not None else "先手"}から見た勝率）</h2>')
    out.append('<div class="legend">' + "".join(
        f'<span><svg width="10" height="10"><circle cx="5" cy="5" r="5" fill="{c}"/></svg> {l}</span>'
        for l, c in LABEL_COLOR.items()) + '<span class="note">点をクリックするとその手の解説へ移動します</span></div>')
    out.append(winrate_graph(analysis, view, my_side is not None))

    out.append(f'<h2>{"敗因の候補" if summary.lost else "問題手"}（勝率を大きく落とした手）</h2>')
    if not summary.worst:
        out.append('<p>疑問手以上の手は見つかりませんでした。</p>')
    explained = {}
    for mv in summary.worst:
        ex = explain_move(game, analysis, mv)
        explained[mv.ply] = ex
        out.append(_move_card(game, analysis, mv, ex, flip))

    # その他の悪手(自分の手)も簡単に
    others = [m for m in analysis.moves if m.label and m.ply not in explained
              and (my_side is None or m.side == my_side)]
    if others:
        out.append('<h2>その他の疑問手・悪手</h2>')
        for mv in others:
            ex = explain_move(game, analysis, mv)
            out.append(_move_card(game, analysis, mv, ex, flip, compact=True))

    out.append('<h2>全指し手</h2><table><tr><th>手数</th><th>指し手</th><th>最善手</th><th>指した側の勝率</th><th>落ち幅</th><th>判定</th><th>消費</th></tr>')
    board = cshogi.Board(game.start_sfen)
    prev = None
    for mv in analysis.moves:
        played = move_to_ja(board, mv.move, prev)
        best = move_to_ja(board, mv.bestmove, prev) if mv.bestmove else "-"
        tag = f'<span class="tag" style="background:{LABEL_COLOR[mv.label]}">{mv.label}</span>' if mv.label else ""
        cls = "mine" if my_side is not None and mv.side == my_side else ""
        link = f'<a href="#ply-{mv.ply}">{mv.ply}</a>' if mv.label else str(mv.ply)
        out.append(f'<tr class="{cls}" id="row-{mv.ply}"><td>{link}</td><td>{esc(played)}</td><td>{esc(best if mv.move != mv.bestmove else "（同じ）")}</td>'
                   f'<td>{mv.before:.0%} → {mv.after:.0%}</td><td>{mv.loss * 100:.0f}%</td><td>{tag}</td>'
                   f'<td>{"" if mv.time is None else str(mv.time) + "秒"}</td></tr>')
        m = board.move_from_usi(mv.move)
        board.push(m)
        prev = m
    out.append('</table>')
    out.append('<p class="note">勝率は評価値から 1/(1+exp(-評価値/'
               f'{analysis.settings.get("winrate_scale", 600):.0f})) で換算しています。'
               '落ち幅 7%以上=疑問手、15%以上=悪手、30%以上=大悪手。1局面ずつ短時間で読んでいるので、数%の差は誤差の範囲です。</p>')
    out.append('</body></html>')
    return "\n".join(out)


def _move_card(game: Game, analysis: Analysis, mv, ex: MoveExplanation, flip: bool, compact: bool = False) -> str:
    board = cshogi.Board(game.start_sfen)
    for u in game.moves[: mv.ply - 1]:
        board.push_usi(u)
    svg = board_svg(board, played=mv.move, best=mv.bestmove, flip=flip, cell=28 if compact else 36)
    tag = f'<span class="tag" style="background:{LABEL_COLOR[mv.label]}">{mv.label}</span>'
    reasons = "".join(f"<li>{esc(r)}</li>" for r in ex.reasons)
    best = (f'<div>最善手: <span class="best">{esc(ex.best_ja)}</span></div>'
            f'<div class="line">最善の読み筋: {esc(ex.best_line_ja)}</div>') if ex.best_ja else ""
    refute = f'<div class="line">実戦の手の後の相手の最善手順: {esc(ex.refutation_ja)}</div>' if ex.refutation_ja else ""
    return (f'<div class="card" id="ply-{mv.ply}"><div>{svg}</div><div class="info">'
            f'<div>{tag}<b>{mv.ply}手目</b>（{ex.phase}）　勝率 {mv.before:.0%} → {mv.after:.0%}'
            f'（-{mv.loss * 100:.0f}%）</div>'
            f'<div>実戦: <span class="played">{esc(ex.played_ja)}</span>'
            f'{"　消費 " + str(mv.time) + "秒" if mv.time is not None else ""}</div>{best}'
            f'<ul>{reasons}</ul>{refute}</div></div>')


def render_report_fragment(game: Game, analysis: Analysis, my_side: int | None, top_n: int = 3) -> str:
    """アプリ画面の下に埋め込む用に、レポートの「まとめ」以降だけを返す。"""
    full = render_report(game, analysis, my_side, top_n)
    start = full.index("<h2>まとめ</h2>")
    end = full.rindex("</body>")
    return full[start:end]

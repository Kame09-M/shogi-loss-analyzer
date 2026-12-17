"""コマンドライン: 棋譜を解析して HTML レポートを出す。

例:
    python -m shogi_analyzer game.kif --engine ~/shogi/engine/YaneuraOu --me 自分の名前
"""

from __future__ import annotations

import argparse
import os
import sys
import webbrowser
from pathlib import Path

from .analysis import Analysis, analyze_game, compute_move_evals, DEFAULT_WINRATE_SCALE
from .kifu import load_game, find_player_side, KifuError, SIDE_NAMES
from .report import render_report
from .usi import USIEngine


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="shogi_analyzer", description="棋譜を解析して敗因レポート(HTML)を作ります")
    ap.add_argument("kifu", help="棋譜ファイル(KIF / CSA / USI)。'-' で標準入力から（貼り付け用）")
    ap.add_argument("--engine", default=os.environ.get("SHOGI_ENGINE"),
                    help="USIエンジンの実行ファイル（環境変数 SHOGI_ENGINE でも指定可）")
    ap.add_argument("--me", help="自分の名前、または「先手」「後手」")
    ap.add_argument("--time", type=int, default=1000, help="1局面あたりの思考時間(ミリ秒) 既定: 1000")
    ap.add_argument("--nodes", type=int, help="時間の代わりにノード数で探索量を固定する")
    ap.add_argument("--threads", type=int, default=4, help="エンジンのスレッド数 既定: 4")
    ap.add_argument("--hash", type=int, default=256, help="置換表のサイズ(MB) 既定: 256")
    ap.add_argument("--option", action="append", default=[], metavar="NAME=VALUE",
                    help="その他のUSIオプション（複数回指定可）")
    ap.add_argument("--top", type=int, default=3, help="敗因候補として詳しく出す手の数 既定: 3")
    ap.add_argument("--scale", type=float, default=DEFAULT_WINRATE_SCALE, help="評価値→勝率の換算係数 既定: 600")
    ap.add_argument("-o", "--output", help="出力するHTMLのパス（既定: 棋譜と同じ名前の .html）")
    ap.add_argument("--json", help="解析結果をJSONで保存/再利用するパス（あればエンジンを使わずレポートだけ作り直す）")
    ap.add_argument("--open", action="store_true", help="できたレポートをブラウザで開く")
    args = ap.parse_args(argv)

    try:
        if args.kifu == "-":
            print("棋譜を貼り付けて、最後に Ctrl-D を押してください", file=sys.stderr)
            game = load_game(sys.stdin.read())
            out = Path(args.output or "report.html")
        else:
            game = load_game(args.kifu)
            out = Path(args.output or Path(args.kifu).with_suffix(".html"))
    except (KifuError, OSError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1

    my_side = find_player_side(game, args.me)
    if args.me and my_side is None:
        print(f"注意: 「{args.me}」が対局者名に見つかりません（先手: {game.names[0]} / 後手: {game.names[1]}）。"
              "両者の手を対象にします。", file=sys.stderr)

    analysis = None
    if args.json and Path(args.json).exists():
        analysis = Analysis.from_json(Path(args.json).read_text(encoding="utf-8"))
        if len(analysis.positions) != len(game.moves) + 1:
            print("注意: JSONの手数が棋譜と合わないので解析し直します", file=sys.stderr)
            analysis = None
        else:
            analysis.settings["winrate_scale"] = args.scale
            analysis.moves = compute_move_evals(game, analysis.positions, args.scale)

    if analysis is None:
        if not args.engine:
            print("エラー: --engine でエンジンの実行ファイルを指定してください", file=sys.stderr)
            return 1
        options = {"Threads": str(args.threads), "USI_Hash": str(args.hash),
                   "BookFile": "no_book", "ConsiderationMode": "true",
                   "NetworkDelay": "0", "NetworkDelay2": "0"}
        for kv in args.option:
            k, _, v = kv.partition("=")
            options[k] = v
        print(f"{len(game.moves)}手の棋譜を解析します（1局面 {args.nodes or args.time}"
              f"{'ノード' if args.nodes else 'ms'}）", file=sys.stderr)
        try:
            with USIEngine(args.engine, options) as engine:
                analysis = analyze_game(game, engine, args.time, args.nodes, args.scale)
        except (FileNotFoundError, RuntimeError) as e:
            print(f"エラー: {e}", file=sys.stderr)
            return 1
        if args.json:
            Path(args.json).write_text(analysis.to_json(), encoding="utf-8")

    out.write_text(render_report(game, analysis, my_side, args.top), encoding="utf-8")
    print(f"レポートを書き出しました: {out.resolve()}", file=sys.stderr)
    if my_side is not None and game.winner is not None:
        print(f"結果: {SIDE_NAMES[game.winner]}の勝ち（あなたは{SIDE_NAMES[my_side]}）", file=sys.stderr)
    if args.open:
        webbrowser.open(out.resolve().as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())

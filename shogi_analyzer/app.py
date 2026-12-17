"""ブラウザで使う解析アプリ（ローカルサーバー）。

    python -m shogi_analyzer.app            # ブラウザが開く
    python -m shogi_analyzer.app --engine ~/shogi/engine/YaneuraOu

外部のライブラリは使わず、Python 標準の http.server で動かす。
解析結果は ~/shogi/games/ に保存し、起動画面から開き直せる。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cshogi

from .analysis import Analysis, analyze_game, compute_move_evals, DEFAULT_WINRATE_SCALE
from .explain import explain_move, summarize, phase_of
from .kifu import Game, load_game, parse_text, find_player_side, KifuError, SIDE_NAMES
from .notation import move_to_ja, line_to_ja
from .report import render_report_fragment, CSS as REPORT_CSS
from .usi import USIEngine

STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_HISTORY = Path.home() / "shogi" / "games"


# ------------------------------------------------------------------ エンジンの場所
def find_engine(explicit: str | None) -> tuple[str | None, str]:
    """使うエンジンと、その説明を返す。"""
    cands = []
    if explicit:
        cands.append(explicit)
    if os.environ.get("SHOGI_ENGINE"):
        cands.append(os.environ["SHOGI_ENGINE"])
    home = Path.home() / "shogi"
    nnue = home / "engine" / "YaneuraOu"
    if nnue.exists() and (home / "engine" / "eval" / "nn.bin").exists():
        cands.append(str(nnue))
    cands.append(str(home / "engine-material" / "YaneuraOu"))
    for c in cands:
        p = Path(os.path.expanduser(c))
        if p.exists():
            kind = "簡易版（駒の損得のみ）" if "material" in str(p) else "通常"
            return str(p), kind
    return None, "見つかりません"


# ------------------------------------------------------------------ 解析結果 → 画面用JSON
def build_view(game: Game, analysis: Analysis, my_side: int | None) -> dict:
    scale = analysis.settings.get("winrate_scale", DEFAULT_WINRATE_SCALE)
    sente = analysis.sente_winrates(scale)
    summary = summarize(game, analysis, my_side)

    board = cshogi.Board(game.start_sfen)
    positions = []
    moves = []
    prev = None
    for ply, pe in enumerate(analysis.positions):
        best_ja = move_to_ja(board, pe.bestmove, prev) if pe.bestmove else None
        positions.append({
            "sfen": board.sfen(),
            "sente_winrate": sente[ply],
            "score": pe.score,
            "best": pe.bestmove,
            "best_ja": best_ja,
            "pv_ja": line_to_ja(board, pe.pv, 10),
        })
        if ply < len(game.moves):
            mv = analysis.moves[ply]
            item = {
                "ply": mv.ply, "side": mv.side, "usi": mv.move,
                "ja": move_to_ja(board, mv.move, prev),
                "best": mv.bestmove, "best_ja": best_ja,
                "before": mv.before, "after": mv.after, "loss": mv.loss,
                "label": mv.label, "time": mv.time, "phase": phase_of(mv.ply),
            }
            if mv.label:
                ex = explain_move(game, analysis, mv)
                item["reasons"] = ex.reasons
                item["refutation_ja"] = ex.refutation_ja
            moves.append(item)
            m = board.move_from_usi(game.moves[ply])
            board.push(m)
            prev = m

    return {
        "names": [game.names[0] or "先手", game.names[1] or "後手"],
        "winner": game.winner,
        "result_text": game.result_text,
        "my_side": my_side,
        "engine": analysis.engine_name,
        "settings": analysis.settings,
        "positions": positions,
        "moves": moves,
        "summary": {
            "headline": summary.headline,
            "lost": summary.lost,
            "turning_ply": summary.turning_point.ply if summary.turning_point else None,
            "worst": [m.ply for m in summary.worst],
        },
        "report_html": render_report_fragment(game, analysis, my_side),
    }


# ------------------------------------------------------------------ 解析ジョブ
class Job:
    def __init__(self, kifu_text: str, me: str | None, think_ms: int):
        self.id = uuid.uuid4().hex[:12]
        self.kifu_text = kifu_text
        self.me = me
        self.think_ms = think_ms
        self.done = 0
        self.total = 0
        self.status = "queued"   # queued / running / done / error
        self.error: str | None = None
        self.result_id: str | None = None


class AppState:
    def __init__(self, engine: str | None, engine_kind: str, history: Path, threads: int, hash_mb: int):
        self.engine = engine
        self.engine_kind = engine_kind
        self.history = history
        self.threads = threads
        self.hash_mb = hash_mb
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()  # エンジンは1つずつ動かす

    # 保存: <id>.kif / <id>.json(解析データ) / <id>.meta.json(一覧用)
    def save(self, game: Game, kifu_text: str, analysis: Analysis, me: str | None, my_side: int | None) -> str:
        self.history.mkdir(parents=True, exist_ok=True)
        start = game.header.get("開始日時", "")
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        m = re.match(r"(\d{4})/(\d{2})/(\d{2}) (\d{2}):(\d{2})", start)
        if m:
            stamp = f"{m[1]}-{m[2]}-{m[3]}_{m[4]}{m[5]}"
        opp = game.names[1 - my_side] if my_side is not None else game.names[1]
        base = re.sub(r"[^\w\-]", "_", f"{stamp}_{(opp or 'game').split()[0]}")
        rid, n = base, 2
        while (self.history / f"{rid}.meta.json").exists():  # 同じ対局を解析し直しても上書きしない
            rid, n = f"{base}_{n}", n + 1
        (self.history / f"{rid}.kif").write_text(kifu_text, encoding="utf-8")
        (self.history / f"{rid}.json").write_text(analysis.to_json(), encoding="utf-8")
        meta = {
            "id": rid, "names": game.names, "me": me, "my_side": my_side,
            "winner": game.winner, "moves": len(game.moves), "started": start,
            "analyzed": datetime.now().isoformat(timespec="seconds"),
        }
        (self.history / f"{rid}.meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        return rid

    def list_history(self) -> list[dict]:
        if not self.history.exists():
            return []
        out = []
        for p in sorted(self.history.glob("*.meta.json"), reverse=True):
            try:
                out.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        return out[:50]

    def load_view(self, rid: str) -> dict:
        if not re.fullmatch(r"[\w\-]+", rid):
            raise FileNotFoundError(rid)
        meta = json.loads((self.history / f"{rid}.meta.json").read_text(encoding="utf-8"))
        game = load_game(str(self.history / f"{rid}.kif"))
        analysis = Analysis.from_json((self.history / f"{rid}.json").read_text(encoding="utf-8"))
        analysis.moves = compute_move_evals(game, analysis.positions,
                                            analysis.settings.get("winrate_scale", DEFAULT_WINRATE_SCALE))
        view = build_view(game, analysis, meta.get("my_side"))
        view["id"] = rid
        return view

    def run_job(self, job: Job) -> None:
        try:
            game = parse_text(job.kifu_text)
            my_side = find_player_side(game, job.me)
            job.total = len(game.moves) + 1
            options = {"Threads": str(self.threads), "USI_Hash": str(self.hash_mb),
                       "BookFile": "no_book", "ConsiderationMode": "true",
                       "NetworkDelay": "0", "NetworkDelay2": "0"}
            with self.lock:
                job.status = "running"
                with USIEngine(self.engine, options) as engine:
                    analysis = analyze_game(game, engine, job.think_ms, progress=False,
                                            on_progress=lambda i, n: setattr(job, "done", i))
            job.done = job.total
            job.result_id = self.save(game, job.kifu_text, analysis, job.me, my_side)
            job.status = "done"
        except KifuError as e:
            job.status, job.error = "error", str(e)
        except Exception as e:  # 画面に出すために全部拾う
            traceback.print_exc()
            job.status, job.error = "error", f"解析中にエラーが起きました: {e}"


# ------------------------------------------------------------------ HTTP
class Handler(BaseHTTPRequestHandler):
    state: AppState  # serve() で設定

    def log_message(self, fmt, *args):  # アクセスログは出さない
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        st = self.state
        if path in ("/", "/index.html"):
            html = (STATIC_DIR / "index.html").read_text(encoding="utf-8").replace("/*REPORT_CSS*/", REPORT_CSS)
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        if path == "/api/status":
            return self._json({"engine": st.engine, "engine_kind": st.engine_kind,
                               "history_dir": str(st.history)})
        if path == "/api/history":
            return self._json(st.list_history())
        m = re.fullmatch(r"/api/job/(\w+)", path)
        if m:
            job = st.jobs.get(m[1])
            if not job:
                return self._json({"error": "not found"}, 404)
            return self._json({"status": job.status, "done": job.done, "total": job.total,
                               "error": job.error, "result_id": job.result_id})
        m = re.fullmatch(r"/api/result/([\w\-]+)", path)
        if m:
            try:
                return self._json(st.load_view(m[1]))
            except (OSError, ValueError, KifuError) as e:
                return self._json({"error": f"読み込めませんでした: {e}"}, 404)
        self._send(404, b"not found", "text/plain")

    def do_POST(self):
        st = self.state
        if self.path != "/api/analyze":
            return self._send(404, b"not found", "text/plain")
        length = int(self.headers.get("Content-Length", 0))
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except ValueError:
            return self._json({"error": "リクエストが読めません"}, 400)
        text = (data.get("kifu") or "").strip()
        if not text:
            return self._json({"error": "棋譜を貼り付けてください"}, 400)
        try:
            parse_text(text)  # 先に形式だけ確かめてすぐ返す
        except KifuError as e:
            return self._json({"error": str(e)}, 400)
        if not st.engine:
            return self._json({"error": "エンジンが見つかりません。README の手順でやねうら王を用意してください"}, 400)
        think = int(data.get("think_ms") or 1000)
        job = Job(text, (data.get("me") or "").strip() or None, max(100, min(think, 30000)))
        st.jobs[job.id] = job
        threading.Thread(target=st.run_job, args=(job,), daemon=True).start()
        return self._json({"job": job.id})


def serve(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="shogi_analyzer.app", description="将棋の敗因解析アプリを起動します")
    ap.add_argument("--engine", help="USIエンジンの実行ファイル")
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--hash", type=int, default=256)
    ap.add_argument("--history", default=str(DEFAULT_HISTORY), help="解析結果を保存するフォルダ")
    ap.add_argument("--no-browser", action="store_true", help="ブラウザを開かない")
    args = ap.parse_args(argv)

    engine, kind = find_engine(args.engine)
    Handler.state = AppState(engine, kind, Path(os.path.expanduser(args.history)), args.threads, args.hash)

    server = None
    for port in range(args.port, args.port + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    if server is None:
        print("空いているポートが見つかりませんでした", file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"将棋 敗因解析アプリ: {url}")
    print(f"エンジン: {engine or '見つかりません'}（{kind}）")
    print("終了するときは このウィンドウで Ctrl-C を押してください")
    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(serve())

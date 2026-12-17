"""USIエンジンとやり取りする最小限のドライバ。"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field


@dataclass
class Score:
    """手番側から見た評価値。cp(センチポーン)か詰み手数のどちらか。"""

    cp: int | None = None
    mate: int | None = None  # 正: 手番側が詰ませる / 負: 手番側が詰まされる

    def negate(self) -> "Score":
        return Score(
            cp=None if self.cp is None else -self.cp,
            mate=None if self.mate is None else -self.mate,
        )

    def to_dict(self) -> dict:
        return {"cp": self.cp, "mate": self.mate}

    @staticmethod
    def from_dict(d: dict) -> "Score":
        return Score(cp=d.get("cp"), mate=d.get("mate"))


@dataclass
class SearchResult:
    bestmove: str
    score: Score
    pv: list[str] = field(default_factory=list)
    depth: int | None = None


class USIEngine:
    def __init__(self, path: str, options: dict[str, str] | None = None):
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.exists(path):
            raise FileNotFoundError(f"エンジンが見つかりません: {path}")
        # やねうら王は実行ファイルのあるフォルダから eval/ や book/ を探すので cwd を合わせる
        self.proc = subprocess.Popen(
            [path],
            cwd=os.path.dirname(path),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        self.name = "unknown"
        self._send("usi")
        for line in self._read_until("usiok"):
            if line.startswith("id name "):
                self.name = line[len("id name "):]
        for k, v in (options or {}).items():
            self._send(f"setoption name {k} value {v}")
        self._send("isready")
        list(self._read_until("readyok"))
        self._send("usinewgame")

    def _send(self, cmd: str) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(cmd + "\n")
        self.proc.stdin.flush()

    def _read_until(self, token: str):
        assert self.proc.stdout is not None
        while True:
            line = self.proc.stdout.readline()
            if line == "":
                raise RuntimeError(f"エンジンが終了しました（'{token}' 待ちの間）")
            line = line.strip()
            yield line
            if line.startswith(token):
                return

    def analyze(self, sfen: str, moves: list[str], byoyomi_ms: int | None = None,
                nodes: int | None = None) -> SearchResult:
        pos = f"position sfen {sfen}"
        if moves:
            pos += " moves " + " ".join(moves)
        self._send(pos)
        if nodes:
            self._send(f"go nodes {nodes}")
        else:
            self._send(f"go byoyomi {byoyomi_ms or 1000}")

        last: dict = {}
        by_first: dict[str, dict] = {}  # 読み筋の1手目ごとの最新の info
        bestmove = "resign"
        for line in self._read_until("bestmove"):
            if line.startswith("info ") and " pv " in line and " score " in line:
                info = _parse_info(line)
                if info.get("multipv", 1) != 1 or not info.get("pv"):
                    continue
                exact = info.get("bound") is None
                if exact or not last:
                    last = info
                if exact or info["pv"][0] not in by_first:
                    by_first[info["pv"][0]] = info
            elif line.startswith("bestmove"):
                bestmove = line.split()[1]
        if bestmove in by_first:
            last = by_first[bestmove]
        score = last.get("score", Score(cp=0))
        pv = last.get("pv", [])
        if bestmove in ("resign", "win"):
            pv = []
        elif not pv or pv[0] != bestmove:
            pv = [bestmove]
        return SearchResult(bestmove=bestmove, score=score, pv=pv, depth=last.get("depth"))

    def close(self) -> None:
        try:
            self._send("quit")
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _parse_info(line: str) -> dict:
    tokens = line.split()[1:]
    info: dict = {}
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t == "pv":
            info["pv"] = tokens[i + 1:]
            break
        if t == "string":
            break
        if t == "score":
            kind, val = tokens[i + 1], tokens[i + 2]
            i += 3
            if kind == "cp":
                info["score"] = Score(cp=int(val))
            else:  # mate
                if val in ("+", "-"):  # 手数不明の詰み
                    info["score"] = Score(mate=1 if val == "+" else -1)
                else:
                    m = int(val)
                    # "mate 0" / "mate -0" は手番側がすでに詰んでいる意味なので -1 扱いにする
                    info["score"] = Score(mate=m if m != 0 else -1)
            if i < len(tokens) and tokens[i] in ("lowerbound", "upperbound"):
                info["bound"] = tokens[i]
                i += 1
            continue
        if t in ("depth", "seldepth", "multipv", "nodes", "nps", "time", "hashfull"):
            try:
                info[t] = int(tokens[i + 1])
            except (IndexError, ValueError):
                pass
            i += 2
            continue
        i += 1
    return info

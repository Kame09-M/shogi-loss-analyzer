# shogi-loss-analyzer

将棋ウォーズなどの自分の棋譜を無料の将棋エンジンで解析して、**「なぜ負けたのか」** を1枚のHTMLレポートにまとめるツールです。

レポートに出るもの:

- **まとめ**: 一番の敗因になった手と、形勢が入れ替わってから一度も戻らなかった手
- **勝率グラフ**: 自分から見た勝率の推移。疑問手・悪手・大悪手に印がつき、クリックで解説へ飛べます
- **敗因の候補**: 勝率を大きく落とした手ごとに、局面図（実戦の手は赤、最善手は青の矢印）、最善手と読み筋、相手の咎め方、ルールベースの説明（駒損・詰み逃し・詰まされ筋・王手が続く・ノータイムの悪手 など）
- **序盤・中盤・終盤ごとの集計** と **全指し手の一覧**

## 仕組み

1. 棋譜の全局面を USI エンジンに数百ms〜数秒ずつ読ませて、評価値と読み筋を取る
2. 評価値を勝率に換算する（`1 / (1 + exp(-評価値/600))`）
3. 1手ごとに「指す前の勝率 − 指した後の勝率」を出し、7%以上=疑問手、15%以上=悪手、30%以上=大悪手 とする
4. 落ち幅の大きい手について、相手の最善の応手を数手進めて駒の損得・王手の回数・詰みの有無を調べ、説明文にする

## Mac (Apple Silicon) での準備

### 1. Python の環境

Mac 標準の Python 3.9 では cshogi のインストールに失敗することがあります。Homebrew の Python 3.12 などを使ってください。

```sh
brew install python@3.12
```

```sh
cd shogi-loss-analyzer
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. やねうら王をビルドする

Mac 用の実行ファイルは配布されていないので、ソースからビルドします（Xcode のコマンドラインツールが必要: `xcode-select --install`）。

```sh
mkdir -p ~/shogi && cd ~/shogi
git clone --depth 1 https://github.com/yaneurao/YaneuraOu.git
cd YaneuraOu/source
make -j8 normal YANEURAOU_EDITION=YANEURAOU_ENGINE_NNUE TARGET_CPU=APPLEM1 COMPILER=clang++
```

できた実行ファイル（`YaneuraOu-by-gcc` など、`ls` で確認）を `~/shogi/engine/` に置きます。

```sh
mkdir -p ~/shogi/engine/eval
cp YaneuraOu-by-gcc ~/shogi/engine/YaneuraOu
```

### 3. 評価関数を入れる

NNUE 版のやねうら王は評価関数ファイル `nn.bin` が必要です。水匠5 などの無料の評価関数を配布元から入手し、`~/shogi/engine/eval/nn.bin` に置いてください。評価関数ごとに対応するビルドの種類が違うことがあるので、配布ページの説明に合わせてください。

> 評価関数がまだないときは、評価関数ファイルのいらない「駒得だけ」のエンジンでも動作確認はできます（ただし弱いので解説の質は落ちます）:
> `make -j8 normal YANEURAOU_EDITION=YANEURAOU_ENGINE_MATERIAL TARGET_CPU=APPLEM1 COMPILER=clang++`

## アプリとして使う（おすすめ）

Finder でこのフォルダの **`将棋解析.command`** をダブルクリックすると、ブラウザに解析画面が開きます（ターミナルで `python -m shogi_analyzer.app` でも同じ）。

1. 将棋ウォーズでコピーした棋譜を貼り付け、自分の名前を入れて「解析する」
2. 左に盤面（◀ ▶ ボタンか ← → キーで1手ずつ）、右に表示中の手の解説と勝率グラフ。グラフや「悪い手へ移動」を押すとその手へ飛びます
3. 「指す前（実戦と最善を比較）」にすると、実戦の手を赤、最善手を青の矢印で比べられます
4. 下にスクロールすると、まとめ・敗因の候補・全指し手のレポート
5. 解析結果は `~/shogi/games/` に保存され、起動画面の「これまでの解析」から開き直せます

エンジンは `~/shogi/engine/YaneuraOu`（`~/shogi/engine/eval/nn.bin` があるとき）→ `~/shogi/engine-material/YaneuraOu` の順に自動で探します。別の場所なら `将棋解析.command --engine パス` か環境変数 `SHOGI_ENGINE` で指定します。

## コマンドで使う

### 将棋ウォーズの棋譜を用意する

将棋ウォーズのアプリで対局を開き、棋譜のコピー（KIF形式）をしてテキストファイルに保存します（例: `games/2026-12-17.kif`）。
サイトから棋譜を自動で集める機能は、利用規約に触れるおそれがあるので入れていません。

### 解析する

```sh
python -m shogi_analyzer games/2026-12-17.kif \
  --engine ~/shogi/engine/YaneuraOu \
  --me 自分のユーザー名 \
  --time 1000 \
  --json games/2026-12-17.json \
  --open
```

- `--me` : 自分の名前（棋譜の「先手：」「後手：」の名前）か `先手` / `後手`。自分の手だけを敗因の対象にし、後手なら盤面も後手側から表示します
- `--time` : 1局面あたりの思考時間(ms)。100手なら1000msで2分弱。精度を上げたいときは増やす
- `--json` : 解析結果を保存します。次回からはエンジンを動かさずにレポートだけ作り直せます
- `--open` : できたレポートをブラウザで開く
- 棋譜ファイルの代わりに `-` を指定すると、ターミナルに貼り付けて解析できます

毎回 `--engine` を書くのが面倒なら `export SHOGI_ENGINE=~/shogi/engine/YaneuraOu` を `~/.zshrc` に書いておきます。

対応している棋譜: KIF（将棋ウォーズのKIFを含む）、CSA、USI（`position startpos moves ...`）。

## サンプル

`samples/sample_wars.kif` は動作確認用に作った架空の対局（エンジン同士に一部わざと悪手を混ぜたもの）です。

```sh
python -m shogi_analyzer samples/sample_wars.kif --engine ~/shogi/engine/YaneuraOu --me masa_test --open
```

## テスト

```sh
pip install pytest
python -m pytest tests
```

## 注意

- 1局面ずつ短い時間で読んでいるので、勝率の数%の差は誤差です。気になる手は ShogiHome などの検討モードで深く読ませて確認してください。
- 序盤・中盤・終盤の区切りは手数による目安です（30手・80手）。
- 説明文はルールベースの簡単なものです。

## ライセンス

GPL-3.0（盤面処理に GPL-3.0 の [cshogi](https://github.com/TadaoYamaoka/cshogi) を使っているため）。やねうら王も GPL-3.0、評価関数はそれぞれの配布条件に従ってください。

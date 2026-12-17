#!/bin/bash
# ダブルクリックで解析アプリを起動します（Mac）。終了はこのウィンドウを閉じるか Ctrl-C。
cd "$(dirname "$0")"
if [ -x .venv/bin/python ]; then
  exec .venv/bin/python -m shogi_analyzer.app "$@"
else
  exec python3 -m shogi_analyzer.app "$@"
fi

#!/bin/sh
# 证保经营分析工作台启动脚本
# 用法：./run.sh   或   PORT=23456 ./run.sh
cd "$(dirname "$0")" || exit 1
PORT="${PORT:-23456}"
HOST="${HOST:-0.0.0.0}"
exec python3 -m uvicorn backend.app:app --host "$HOST" --port "$PORT"

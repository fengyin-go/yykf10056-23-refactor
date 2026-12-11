#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
# 验收镜像/预置环境可能已经把依赖装进 .venv（其中不一定带 pip），
# 此时直接启动；只有缺少运行依赖时才尝试安装 requirements。
if ! .venv/bin/python -c "import fastapi, uvicorn" >/dev/null 2>&1; then
  if .venv/bin/python -m pip --version >/dev/null 2>&1; then
    .venv/bin/python -m pip install -q -r requirements.txt
  elif command -v pip3 >/dev/null 2>&1; then
    pip3 install -q -r requirements.txt
  else
    echo "缺少 fastapi/uvicorn，且环境中没有可用的 pip，无法安装 requirements.txt" >&2
    exit 1
  fi
fi
exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000

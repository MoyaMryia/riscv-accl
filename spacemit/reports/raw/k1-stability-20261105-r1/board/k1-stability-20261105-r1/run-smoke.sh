#!/usr/bin/env bash
# 冒烟预检：2 次 1024 词元请求，单独输出目录。
set -uo pipefail
cd "$HOME/Projects/riscv-accl-bench-2026-09-27/k1-stability-20261105-r1"
bash with-lock.sh bash run.sh smoke-results > smoke.log 2>&1
echo $? > smoke-exit

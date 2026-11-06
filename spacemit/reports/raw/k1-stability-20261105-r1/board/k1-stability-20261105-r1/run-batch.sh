#!/usr/bin/env bash
# 正式批次：10 次请求，协议见批次目录 PROTOCOL.md。
set -uo pipefail
cd "$HOME/Projects/riscv-accl-bench-2026-09-27/k1-stability-20261105-r1"
bash with-lock.sh bash run.sh results > run.log 2>&1
echo $? > exit-status
date -Is > finished-at

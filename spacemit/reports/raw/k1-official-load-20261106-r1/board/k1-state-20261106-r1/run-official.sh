#!/usr/bin/env bash
# 官方加工产物的 K1 加载与短回答批次。
set -uo pipefail
cd "$HOME/Projects/riscv-accl-bench-2026-09-27/k1-state-20261106-r1"
bash with-lock.sh bash stage-official.sh > official.log 2>&1
echo $? > official-exit
date -Is > official-finished-at

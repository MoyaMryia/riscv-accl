#!/usr/bin/env bash
# 顺序执行：官方加载，然后长状态批次。各自取共用锁并各自记录退出码。
set -uo pipefail
cd "$HOME/Projects/riscv-accl-bench-2026-09-27/k1-state-20261106-r1"
bash with-lock.sh bash stage-official.sh > official.log 2>&1
echo $? > official-exit
bash with-lock.sh bash stage-state.sh > state.log 2>&1
echo $? > state-exit
date -Is > finished-at

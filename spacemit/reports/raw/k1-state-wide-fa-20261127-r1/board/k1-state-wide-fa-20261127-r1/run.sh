#!/usr/bin/env bash
set -uo pipefail
DEST="$HOME/Projects/riscv-accl-bench-2026-09-27/k1-state-wide-fa-20261127-r1"
R3="$HOME/Projects/riscv-accl-bench-2026-09-27/k1-final-default-20261013-r1/final-r3"
cd "$DEST"
bash with-lock.sh python3 -B tools/run_4b_8192.py \
  --batch-root "$DEST" \
  --original-r3 "$R3" \
  --output "$DEST/results" \
  --models "$HOME/Projects/spacemit-llama/models" \
  --spert "$HOME/Projects/spacemit-llama/spert/spine-runtime.riscv64.0.6.2" \
  --tcm "$HOME/Projects/llm-bench/.toolchain/spine-tcm" > state.log 2>&1
echo $? > exit-status
date -Is > finished-at

#!/usr/bin/env bash
# 官方加工产物加载批次。
set -uo pipefail
cd "$HOME/Projects/riscv-accl-bench-2026-09-27/k1-state-20261106-r1"
python3 tools/official_load.py \
  --original "$HOME/Projects/riscv-accl-bench-2026-09-27/k1-final-default-20261013-r1" \
  --output official-results --artifacts "$HOME/Projects/spacemit-llama/models/official" \
  --models "$HOME/Projects/spacemit-llama/models" \
  --spert "$HOME/Projects/spacemit-llama/spert/spine-runtime.riscv64.0.6.2" \
  --tcm "$HOME/Projects/llm-bench/.toolchain/spine-tcm"

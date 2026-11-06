#!/usr/bin/env bash
set -uo pipefail
cd "$HOME/Projects/riscv-accl-bench-2026-09-27/k1-state-20261106-r2"
python3 tools/long_state.py \
  --original "$HOME/Projects/riscv-accl-bench-2026-09-27/k1-final-default-20261013-r1" \
  --output results --models "$HOME/Projects/spacemit-llama/models" \
  --spert "$HOME/Projects/spacemit-llama/spert/spine-runtime.riscv64.0.6.2" \
  --tcm "$HOME/Projects/llm-bench/.toolchain/spine-tcm" \
  --only-models 4B --answer-tokens 256

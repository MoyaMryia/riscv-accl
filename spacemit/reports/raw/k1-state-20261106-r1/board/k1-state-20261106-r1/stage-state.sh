#!/usr/bin/env bash
# 长状态批次；参数 smoke 只运行两次参考形状请求。
set -uo pipefail
cd "$HOME/Projects/riscv-accl-bench-2026-09-27/k1-state-20261106-r1"
output=results; extra=()
if [ "${1:-}" = smoke ]; then output=smoke-results; extra+=(--smoke); fi
python3 tools/long_state.py \
  --original "$HOME/Projects/riscv-accl-bench-2026-09-27/k1-final-default-20261013-r1" \
  --output "$output" --models "$HOME/Projects/spacemit-llama/models" \
  --spert "$HOME/Projects/spacemit-llama/spert/spine-runtime.riscv64.0.6.2" \
  --tcm "$HOME/Projects/llm-bench/.toolchain/spine-tcm" "${extra[@]}"

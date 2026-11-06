#!/usr/bin/env bash
# 最终臂长输入重复稳定性批次。协议见 ../../spacemit/experiments/2026-11-05-repeat-stability.md。
set -euo pipefail
cd "$HOME/Projects/riscv-accl-bench-2026-09-27/k1-stability-20261105-r1"
output=${1:-results}
extra=()
if [ "$output" = 'smoke-results' ]; then extra+=(--smoke); fi
python3 tools/repeat.py \
 --original "$HOME/Projects/riscv-accl-bench-2026-09-27/k1-final-default-20261013-r1" \
 --output "$output" --models "$HOME/Projects/spacemit-llama/models" \
 --spert "$HOME/Projects/spacemit-llama/spert/spine-runtime.riscv64.0.6.2" \
 --tcm "$HOME/Projects/llm-bench/.toolchain/spine-tcm" "${extra[@]}"

#!/usr/bin/env bash
set -uo pipefail
b=$HOME/Projects/riscv-accl-bench-2026-09-27
d=$b/bert-gain-20261107-r1
exec 9>"$b/document-quality-suite.lock"
flock 9
export K1_PACKAGE_LOCK_FD=9
cd "$d"
python3 tools/encode_board.py --server "$b/k1-final-default-20261013-r1/final-r3/build/bin/llama-server" --spert "$HOME/Projects/spacemit-llama/spert/spine-runtime.riscv64.0.6.2" --tcm "$HOME/Projects/llm-bench/.toolchain/spine-tcm" --model "$d/encoder-f32.gguf" --head "$d/head.json" --reference "$d/reference.json" --receipt "$d/encoder-receipt.json" --output "$d/encoding" >encoding.log 2>&1
status=$?
printf '%s\n' "$status" >encoding-exit-status
exit "$status"

#!/usr/bin/env bash
set -uo pipefail
cd "$HOME/Projects/riscv-accl-bench-2026-09-27/k1-ablation-20261106-r1"
bash with-lock.sh bash stage.sh > ablation.log 2>&1
echo $? > exit-status
date -Is > finished-at

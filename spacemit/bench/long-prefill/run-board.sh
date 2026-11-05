#!/usr/bin/env bash
# 持有共用锁，并执行已固定的长输入诊断。
set -euo pipefail
prefill_root=$(realpath "$1")
mkdir "$prefill_root/driver-once"
exec >> "$prefill_root/driver.log" 2>&1
trap 'prefill_status=$?; printf "%s\n" "$prefill_status" > "$prefill_root/exit-status"; date -Is > "$prefill_root/finished-at"' EXIT
exec 9> "$HOME/Projects/riscv-accl-bench-2026-09-27/document-quality-suite.lock"
flock -n 9
if pgrep -x llama-server >/dev/null || pgrep -x llama-bench >/dev/null; then
    echo 'An inference process is active.' >&2
    exit 75
fi
cd "$prefill_root"
date -Is > started-at
uname -a > uname.txt
cat /proc/meminfo > meminfo-before.txt
for prefill_cpu in /sys/devices/system/cpu/cpu[0-9]*/cpufreq; do
    printf '%s %s %s\n' "$prefill_cpu" "$(cat "$prefill_cpu/scaling_governor")" "$(cat "$prefill_cpu/scaling_cur_freq")"
done > frequency.txt
for prefill_zone in /sys/class/thermal/thermal_zone*/temp; do
    printf '%s %s\n' "$prefill_zone" "$(cat "$prefill_zone")"
done > temperature-before.txt
CI_PREFILL_BENCH_ROOT=tools bash tools/ci-local.sh long-prefill > preflight.log 2>&1
python3 tools/long-prefill/profile.py run "$prefill_root"

#!/usr/bin/env bash
# Build the probes, record the machine state, then run the frozen arms.
set -uo pipefail
run_root=$(realpath "$1") || exit 1
[[ -f "$run_root/PROTOCOL.md" ]] || { echo 'PROTOCOL.md is missing from the run root' >&2; exit 1; }
exec >> "$run_root/driver.log" 2>&1
trap 'run_status=$?; printf "%s\n" "$run_status" > "$run_root/exit-status"' EXIT
exec 9> "$HOME/Projects/riscv-accl-bench-2026-09-27/document-quality-suite.lock"
flock -n 9 || exit 75
if pgrep -x llama-server >/dev/null || pgrep -x llama-bench >/dev/null; then
    echo 'An inference process is active.' >&2
    exit 75
fi
cd "$run_root" || exit 1

uname -a > uname.txt
lscpu > lscpu.txt
cat /proc/cpuinfo > cpuinfo.txt
cat /proc/meminfo > meminfo-before.txt
cat /proc/loadavg > loadavg.txt
for cpu in 0 1 2 3 4 5 6 7; do
    printf 'cpu%s governor=%s cur_freq=%s capacity=%s\n' "$cpu" \
        "$(cat /sys/devices/system/cpu/cpu$cpu/cpufreq/scaling_governor)" \
        "$(cat /sys/devices/system/cpu/cpu$cpu/cpufreq/scaling_cur_freq)" \
        "$(cat /sys/devices/system/cpu/cpu$cpu/cpu_capacity)"
done > frequency.txt
for zone in /sys/class/thermal/thermal_zone*/temp; do
    printf '%s=%s\n' "$zone" "$(cat "$zone")"
done > temperature-before.txt
grep -E '^(processor|marchid|isa)' /proc/cpuinfo > cpuinfo-identity.txt

probe_cc="$HOME/Projects/llm-bench/.toolchain/gcc14/usr/bin/gcc-14"
"$probe_cc" --version > compiler.txt
if ! timeout 120 "$probe_cc" -O2 -march=rv64gcv -mabi=lp64d \
        tools/inference-placement/capability.c -o capability > build-capability.log 2>&1; then
    echo 'capability build failed' >&2
    exit 1
fi
: > capability.jsonl
for cpu in 0 1 2 3 4 5 6 7; do
    for check in vlen clock vfma vmadot; do
        line=$(timeout 120 taskset -c "$cpu" ./capability "$check" 2>/dev/null)
        status=$?
        printf '{"cpu":%s,"exit":%s,"text":%s}\n' "$cpu" "$status" "${line:-null}" >> capability.jsonl
    done
done

python3 tools/inference-placement/placement.py --root "$run_root" \
    --model-dir "$HOME/Projects/spacemit-llama/models" \
    --bench "$HOME/Projects/riscv-accl-bench-2026-09-27/k1-final-default-20261013-r1/final-r3/build/bin/llama-bench" \
    --worker "$run_root/tools/inference-placement/worker.py" \
    --plan > plan.log 2>&1 || exit 1

LD_LIBRARY_PATH="$HOME/Projects/riscv-accl-bench-2026-09-27/k1-final-default-20261013-r1/final-r3/build/bin" \
    python3 tools/inference-placement/run_batch.py specs/plan.json results > controller.log 2>&1
controller_status=$?
if [[ $controller_status -ne 0 ]]; then
    echo "controller exit status $controller_status" >&2
    exit 2
fi
python3 tools/inference-placement/placement.py --root "$run_root" --reduce > reduce.log 2>&1 || exit 1
for zone in /sys/class/thermal/thermal_zone*/temp; do
    printf '%s=%s\n' "$zone" "$(cat "$zone")"
done > temperature-after.txt
cat /proc/loadavg > loadavg-after.txt
exit 0

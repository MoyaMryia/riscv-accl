#!/usr/bin/env bash
# Build the probes, record the machine state, then run the frozen arms.
set -euo pipefail
if [[ $# -ne 1 ]]; then
    echo 'usage: run-board.sh RUN_ROOT' >&2
    exit 2
fi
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

cpus=(0 1 2 3 4 5 6 7)
bin_root="$HOME/Projects/riscv-accl-bench-2026-09-27/k1-final-default-20261013-r1/final-r3/build/bin"

uname -a > uname.txt
lscpu > lscpu.txt
cat /proc/cpuinfo > cpuinfo.txt
cat /proc/meminfo > meminfo-before.txt
cat /proc/loadavg > loadavg.txt
for cpu in "${cpus[@]}"; do
    printf 'cpu%s governor=%s cur_freq=%s capacity=%s\n' "$cpu" \
        "$(cat "/sys/devices/system/cpu/cpu$cpu/cpufreq/scaling_governor")" \
        "$(cat "/sys/devices/system/cpu/cpu$cpu/cpufreq/scaling_cur_freq")" \
        "$(cat "/sys/devices/system/cpu/cpu$cpu/cpu_capacity")"
done > frequency.txt
for zone in /sys/class/thermal/thermal_zone*/temp; do
    printf '%s=%s\n' "$zone" "$(cat "$zone")"
done > temperature-before.txt
grep -E '^(processor|marchid|isa)' /proc/cpuinfo > cpuinfo-identity.txt

probe_cc="$HOME/Projects/llm-bench/.toolchain/gcc14/usr/bin/gcc-14"
"$probe_cc" --version > compiler.txt
timeout 120 "$probe_cc" -O2 -march=rv64gcv -mabi=lp64d \
    tools/inference-placement/capability.c -o capability > build-capability.log 2>&1

# Allowed probe exit status: 0 for every check, and 132 for vmadot on a core
# without the IME extension.
: > capability.jsonl
for cpu in "${cpus[@]}"; do
    for check in vlen clock vfma vmadot; do
        status=0
        line=$(timeout 120 taskset -c "$cpu" ./capability "$check" 2>/dev/null) || status=$?
        if [[ $check == vmadot ]]; then
            [[ $status -eq 0 || $status -eq 132 ]] || { echo "probe vmadot cpu$cpu exit $status" >&2; exit 1; }
        else
            [[ $status -eq 0 ]] || { echo "probe $check cpu$cpu exit $status" >&2; exit 1; }
        fi
        printf '{"cpu":%s,"check":"%s","exit":%s,"text":%s}\n' \
            "$cpu" "$check" "$status" "${line:-null}" >> capability.jsonl
    done
done

python3 tools/inference-placement/placement.py --root "$run_root" \
    --model-dir "$HOME/Projects/spacemit-llama/models" \
    --bench "$bin_root/llama-bench" \
    --worker "$run_root/tools/inference-placement/worker.py" \
    --plan > plan.log 2>&1

LD_LIBRARY_PATH="$bin_root" python3 tools/inference-placement/run_batch.py \
    --plan specs/plan.json --results results > controller.log 2>&1
python3 tools/inference-placement/placement.py --root "$run_root" --reduce > reduce.log 2>&1

python3 - "$run_root" <<'PY' > gate.log 2>&1
import json
import sys
from pathlib import Path
sys.path.insert(0, 'tools/inference-placement')
import placement
root = Path(sys.argv[1])
summary = json.loads((root / 'results' / 'summary.json').read_text(encoding='utf-8'))
reduction = json.loads((root / 'results' / 'reduction.json').read_text(encoding='utf-8'))
planned = len(json.loads((root / 'specs' / 'plan.json').read_text(encoding='utf-8')))
counts = summary['counts']
settled = sum(counts.values())
problems = []
if planned != placement.EXPECTED_JOBS:
    problems.append('planned %d, frozen %d' % (planned, placement.EXPECTED_JOBS))
if summary['planned'] != planned or settled != planned:
    problems.append('settled %d of planned %d' % (settled, planned))
if not summary['batch_success']:
    problems.append('batch_success is false')
if len(reduction['arms']) != sum(len(arms) for arms in placement.PLAN_ARMS.values()):
    problems.append('reduced %d arms' % len(reduction['arms']))
print(json.dumps({'planned': planned, 'settled': settled, 'counts': counts,
                  'arms': len(reduction['arms']), 'candidates': len(reduction['candidates']),
                  'problems': problems}, ensure_ascii=False))
sys.exit(1 if problems else 0)
PY

for zone in /sys/class/thermal/thermal_zone*/temp; do
    printf '%s=%s\n' "$zone" "$(cat "$zone")"
done > temperature-after.txt
cat /proc/loadavg > loadavg-after.txt
exit 0

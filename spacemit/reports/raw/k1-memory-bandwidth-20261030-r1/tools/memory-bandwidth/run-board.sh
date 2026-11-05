#!/usr/bin/env bash
# 在独立目录中构建探针，并执行冻结矩阵。
set -uo pipefail
memory_root=$(realpath "$1") || exit 1
exec >> "$memory_root/driver.log" 2>&1
trap 'memory_status=$?; printf "%s\n" "$memory_status" > "$memory_root/exit-status"' EXIT
exec 9> "$HOME/Projects/riscv-accl-bench-2026-09-27/document-quality-suite.lock"
flock -n 9 || exit 75
if pgrep -x llama-server >/dev/null || pgrep -x llama-bench >/dev/null; then
    echo 'An inference process is active.' >&2
    exit 75
fi
cd "$memory_root" || exit 1
uname -a > uname.txt
lscpu > lscpu.txt
cat /proc/meminfo > meminfo-before.txt
cat /proc/cpuinfo > cpuinfo.txt
sudo -n cat /sys/kernel/debug/clk/clk_summary > clocks.txt 2> clocks.stderr
memory_cxx="$HOME/Projects/llm-bench/.toolchain/gcc14/usr/bin/g++-14"
memory_cc="$HOME/Projects/llm-bench/.toolchain/gcc14/usr/bin/gcc-14"
"$memory_cxx" --version > compiler.txt
python3 tools/memory-bandwidth/bandwidth.py prepare "$memory_root" || exit 1
memory_rounds=$(python3 -c 'import json; print(json.load(open("plan.json"))["stream_rounds"])') || exit 1
timeout 120 "$memory_cxx" -O3 -std=c++17 -pthread -march=rv64gcv -mabi=lp64d \
    k1-memory-read.cpp -o memory-read > build-read.log 2>&1
printf '%s\n' "$?" > build-read.exit
for memory_mib in 256 768; do
    memory_elements=$((memory_mib * 1024 * 1024 / 8))
    timeout 120 "$memory_cc" -O3 -fopenmp -march=rv64gcv -mabi=lp64d \
        -DSTREAM_ARRAY_SIZE="$memory_elements" -DNTIMES="$memory_rounds" stream.c \
        -o "stream-$memory_mib" > "build-stream-$memory_mib.log" 2>&1
    printf '%s\n' "$?" > "build-stream-$memory_mib.exit"
done
python3 -m unittest discover -s tools/memory-bandwidth -p 'test_*.py' -v > preflight-worker.log 2>&1 || exit 1
python3 -m unittest discover -s tools/mtp-r3 -p 'test_batch_controller.py' -v > preflight-controller.log 2>&1 || exit 1
python3 tools/memory-bandwidth/bandwidth.py run "$memory_root"
memory_result=$?
cat /proc/meminfo > meminfo-after.txt
exit "$memory_result"

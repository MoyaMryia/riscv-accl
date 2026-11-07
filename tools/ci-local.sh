#!/usr/bin/env bash
# 本地和 CI 共用的检查命令。CI 依赖安装留在 workflow 中。
#   tools/ci-local.sh <lint|python|docs>  在工作区运行一个阶段
#   tools/ci-local.sh --staged       提交前检查，pre-commit hook 调用
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# 触发路径（扩展正则，匹配暂存文件路径）。
PYTHON_PATHS='^(tools/|spacemit/bench/qemu-screen/predictor/freeze-sources\.py$|spacemit/bench/mtp-r3/|spacemit/bench/memory-bandwidth/|spacemit/bench/inference-placement/|spacemit/bench/long-prefill/|spacemit/bench/repeat-stability/|spacemit/bench/long-state/|spacemit/bench/ablation/|spacemit/bench/bert-gain/|spacemit/bench/final-default/|spacemit/models/tools/|spacemit/final-release/|spacemit/serve/cached-document-chat\.py$|spacemit/serve/decode-router/)'
DOC_PATHS='\.(md|tex|pdf)$|^\.gitignore$|^tools/check-docs\.py$|^tools/doc_links_baseline\.json$|^spacemit/reports/(raw|snapshots)/'
SHELL_PATHS='^spacemit/final-release/[^/]*\.sh$'

stage_lint() { python3 tools/writing_lint.py "$@"; }
stage_docs() { python3 tools/check-docs.py "$@"; }
stage_shell() {
    local script
    [ "$#" -gt 0 ] || { echo "shell 阶段需要文件路径" >&2; exit 2; }
    for script in "$@"; do bash -n "$script"; done
}
stage_memory() {
    local memory_bench_root=${CI_MEMORY_BENCH_ROOT:-spacemit/bench}
    python3 -m unittest discover -s "$memory_bench_root/memory-bandwidth" -p 'test_*.py' -v
}
stage_placement() {
    local placement_bench_root=${CI_PLACEMENT_BENCH_ROOT:-spacemit/bench}
    python3 -m unittest discover -s "$placement_bench_root/inference-placement" -p 'test_*.py' -v
}
stage_long_prefill() {
    local prefill_bench_root=${CI_PREFILL_BENCH_ROOT:-spacemit/bench}
    python3 -m unittest discover -s "$prefill_bench_root/long-prefill" -p 'test_*.py' -v
}
stage_repeat() {
    local repeat_bench_root=${CI_REPEAT_BENCH_ROOT:-spacemit/bench}
    python3 -m unittest discover -s "$repeat_bench_root/repeat-stability/tools" -p 'test_*.py' -v
}
stage_long_state() {
    local state_bench_root=${CI_STATE_BENCH_ROOT:-spacemit/bench}
    python3 -m unittest discover -s "$state_bench_root/long-state/tools" -p 'test_*.py' -v
    python3 -m unittest discover -s "$state_bench_root/ablation/tools" -p 'test_*.py' -v
    python3 -m unittest discover -s spacemit/final-release -p 'test_*.py' -v
}
stage_python() {
    stage_memory
    stage_placement
    stage_long_prefill
    stage_repeat
    stage_long_state
    bash -n spacemit/serve/decode-router/reproduce-bert.sh
    bash -n spacemit/bench/bert-gain/run-board.sh
    python3 -m unittest discover -s spacemit/bench/bert-gain -p 'test_*.py' -v
    python3 -m unittest discover -s tools/tests -p 'test_*.py' -v
    python3 -m unittest discover -s spacemit/bench/mtp-r3 -p 'test_*.py' -v
    python3 -m unittest discover -s spacemit/bench/final-default -p 'test_selection.py' -v
    python3 -m unittest discover -s spacemit/models/tools -p 'test_*.py' -v
    python3 -m unittest discover -s spacemit/serve/decode-router -p 'test_*.py' -v
}

# 测试读取工作区。检查范围内的工作区必须与暂存区一致，测试结果才对应将要提交的内容。
require_clean() {
    local paths="$1" dirty
    dirty=$( { git diff --name-only; git ls-files --others --exclude-standard; } | grep -E "$paths" || true)
    if [ -n "$dirty" ]; then
        echo "以下文件有未暂存或未跟踪的改动。暂存、还原或移走后再提交：" >&2
        echo "$dirty" >&2
        exit 1
    fi
}

staged() {
    local changed base shell_changed=()
    changed=$(git diff --cached --name-only)
    [ -n "$changed" ] || exit 0
    base=HEAD
    git rev-parse -q --verify HEAD >/dev/null || base=
    stage_lint --staged ${base:+--base-ref "$base"}
    if grep -qE "$DOC_PATHS" <<<"$changed"; then
        require_clean "$DOC_PATHS"
        echo "== docs ==" >&2
        stage_docs --staged ${base:+--base-ref "$base"}
    fi
    if grep -qE "$SHELL_PATHS" <<<"$changed"; then
        require_clean "$SHELL_PATHS"
        echo "== shell ==" >&2
        mapfile -t shell_changed < <(grep -E "$SHELL_PATHS" <<<"$changed")
        stage_shell "${shell_changed[@]}"
    fi
    if grep -qE "$PYTHON_PATHS" <<<"$changed"; then
        require_clean "$PYTHON_PATHS"
        echo "== python ==" >&2
        stage_python
    fi
}

case "${1:-}" in
    --staged) staged ;;
    lint) shift; stage_lint "$@" ;;
    python) stage_python ;;
    memory) stage_memory ;;
    placement) stage_placement ;;
    long-prefill) stage_long_prefill ;;
    repeat) stage_repeat ;;
    long-state) stage_long_state ;;
    docs) shift; stage_docs "$@" ;;
    shell) shift; stage_shell "$@" ;;
    *) echo "用法：$0 <lint|python|memory|placement|long-prefill|repeat|long-state|docs|shell 文件|--staged>" >&2; exit 2 ;;
esac

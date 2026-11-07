#!/usr/bin/env bash
# 在 tmux 内持共用锁，运行一个新冻结计划。
set -uo pipefail
if [[ $# != 2 || -z ${TMUX:-} ]]; then
    echo '用法：在 tmux 内运行 run-board.sh PLAN_DIR SHARED_LOCK' >&2
    exit 2
fi
plan=$(realpath "$1")
lock=$2
if [[ -e $plan/run.log || -e $plan/exit-status ]]; then
    echo '运行记录已存在。必须使用新目录。' >&2
    exit 2
fi
exec 9>"$lock"
flock 9
export K1_PACKAGE_LOCK_FD=9
tools=$(cd "$(dirname "$0")" && pwd)
# RSS 记录只提供观测，不改变测试退出码。
python3 "$tools/rss-watch.py" --directory "$plan/memory" >"$plan/rss-watch.log" 2>&1 &
watcher=$!
python3 "$(dirname "$0")/collect.py" run --plan "$plan" >"$plan/run.log" 2>&1
status=$?
kill -TERM "$watcher" 2>/dev/null || true
wait "$watcher" 2>/dev/null || true
printf '%s\n' "$status" >"$plan/exit-status"
date -Is >"$plan/finished-at"
exit "$status"

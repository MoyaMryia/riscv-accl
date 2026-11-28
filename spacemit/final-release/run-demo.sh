#!/usr/bin/env bash
# 一键终端演示。不生成视频。SSH 断线不结束 tmux 中的演示。
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
session=k1-demo

pane() {
    local result=$1 status=0
    shift
    python3 "$here/demo.py" "$@" || status=$?
    if [ -n "$result" ]; then
        (set -C; printf '%s\n' "$status" > "$result")
    fi
    printf '\n演示退出码：%s\n' "$status"
    printf '本次记录目录以上方输出为准。按 Enter 关闭本窗口。\n'
    read -r _ || true
    return "$status"
}

if [ "${1:-}" = __pane ]; then
    shift
    [ -n "${TMUX:-}" ] || { echo '内部入口必须在 tmux 中运行。' >&2; exit 2; }
    pane "$@"
    exit $?
fi

# 直接模式在当前终端运行演示，不创建外层 tmux 会话。
direct=0
forward=()
for argument in "$@"; do
    if [ "$argument" = --no-tmux ]; then
        direct=1
    else
        forward+=("$argument")
    fi
done
for argument in ${forward[@]+"${forward[@]}"}; do
    if [ "$argument" = --check ] || [ "$argument" = --help ]; then
        exec python3 "$here/demo.py" "${forward[@]}"
    fi
done
if [ "$direct" = 1 ]; then
    status=0
    python3 "$here/demo.py" ${forward[@]+"${forward[@]}"} || status=$?
    printf '\n演示退出码：%s\n' "$status"
    printf '本次记录目录以上方输出为准。按 Enter 关闭。\n'
    read -r _ || true
    exit "$status"
fi
command -v tmux >/dev/null || { echo '缺少 tmux。' >&2; exit 2; }

if [ -n "${TMUX:-}" ]; then
    pane '' "$@"
    exit $?
fi

# 核对完整会话名与所属目录，不接入其他任务的会话。
if tmux list-sessions -F '#{session_name}' 2>/dev/null | grep -Fxq -- "$session"; then
    owner=$(tmux show-options -t "=$session" -v @riscv_demo_root 2>/dev/null || true)
    if [ "$owner" != "$here" ]; then
        echo '同名会话属于其他任务。请保留该会话。' >&2
        exit 2
    fi
    result=$(tmux show-options -t "=$session" -v @riscv_demo_status)
    printf '重新接入已有演示。本次参数不改变正在执行的运行。\n'
else
    state=$(mktemp -d "${TMPDIR:-/tmp}/k1-demo-launch.XXXXXXXX")
    result=$state/status
    startup=$(printf '%q ' bash "$here/run-demo.sh" __pane "$result" "$@")
    # 保留调用者的工作目录，使相对路径在 tmux 内外的含义一致。
    tmux new-session -d -s "$session" -c "$PWD" "$startup"
    tmux set-option -t "=$session" @riscv_demo_root "$here"
    tmux set-option -t "=$session" @riscv_demo_status "$result"
fi
printf '断线后执行：tmux attach -t %s\n' "$session"
attach_status=0
tmux attach-session -t "=$session" || attach_status=$?
if [ ! -f "$result" ]; then
    printf '未取得演示最终状态。演示可能仍在运行，请重连查看。\n'
    [ "$attach_status" -eq 0 ] || exit "$attach_status"
    exit 3
fi
IFS= read -r status < "$result"
if [[ ! "$status" =~ ^(0|[1-9][0-9]{0,2})$ ]] || [ "$status" -gt 255 ]; then
    echo '演示状态文件无效。请保留记录并检查本次会话。' >&2
    exit 2
fi
exit "$status"

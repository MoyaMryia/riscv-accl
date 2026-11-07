#!/usr/bin/env python3
"""记录 llama-server 的驻留内存与系统可用内存。

用法：python3 rss-watch.py --directory RUN_DIR [--interval 5]

输出：
- RUN_DIR/rss.jsonl       每个采样一行
- RUN_DIR/rss-summary.json 结束时写入的汇总

本工具只记录，不终止进程，也不改变启动参数。
没有样本时汇总记录 samples=0，不写入峰值。
"""
import argparse
import json
from pathlib import Path
import signal
import sys
import time

COMM = 'llama-server'


def read_rss(proc_root=Path('/proc')):
    """返回所有 llama-server 进程的驻留内存合计，单位 KiB。"""
    total = 0
    seen = 0
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if (entry / 'comm').read_text().strip() != COMM:
                continue
            for line in (entry / 'status').read_text().splitlines():
                if line.startswith('VmRSS:'):
                    total += int(line.split()[1])
                    seen += 1
                    break
        except (FileNotFoundError, ProcessLookupError, PermissionError, ValueError):
            continue
    return total, seen


def available(proc_root=Path('/proc')):
    for line in (proc_root / 'meminfo').read_text().splitlines():
        if line.startswith('MemAvailable:'):
            return int(line.split()[1])
    raise RuntimeError('MemAvailable is absent')


def summarize(rows, interval, started, ended):
    peaks = [row for row in rows if row['rss_kib']]
    peak = max(peaks, key=lambda row: row['rss_kib']) if peaks else None
    return dict(interval_s=interval, samples=len(rows),
        started=started, ended=ended,
        peak_rss_kib=None if peak is None else peak['rss_kib'],
        peak_at_s=None if peak is None else peak['elapsed_s'],
        peak_processes=None if peak is None else peak['processes'],
        min_available_kib=min((row['available_kib'] for row in rows), default=None),
        servers_seen=any(row['processes'] for row in rows))


def save(path, data):
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(data, indent=2) + '\n')
    temp.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--interval', type=float, default=5.0)
    args = parser.parse_args()
    if args.interval <= 0:
        raise SystemExit('采样间隔必须为正数。')
    directory = args.directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    rows = []
    started = time.strftime('%Y-%m-%dT%H:%M:%S%z')
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(True))
    signal.signal(signal.SIGINT, lambda *_: stop.append(True))
    begin = time.monotonic()
    with (directory / 'rss.jsonl').open('w') as stream:
        while not stop:
            rss, processes = read_rss()
            row = dict(elapsed_s=round(time.monotonic() - begin, 3), rss_kib=rss,
                processes=processes, available_kib=available())
            rows.append(row)
            stream.write(json.dumps(row) + '\n')
            stream.flush()
            deadline = time.monotonic() + args.interval
            while not stop and time.monotonic() < deadline:
                time.sleep(min(0.2, args.interval))
    save(directory / 'rss-summary.json',
        summarize(rows, args.interval, started, time.strftime('%Y-%m-%dT%H:%M:%S%z')))
    return 0


if __name__ == '__main__':
    sys.exit(main())

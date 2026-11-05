#!/usr/bin/env python3
"""Report the CPU placement and CPU time of every thread of one llama-bench run.

Usage: threadmap.py <cpu-list-or-none> <seconds> -- <command...>
"""
import collections
import json
import os
import subprocess
import sys
import time

USAGE = 'usage: threadmap.py <cpu-list|none> <seconds> -- <command...>'


def proc_stat(pid, tid):
    try:
        with open('/proc/%d/task/%d/stat' % (pid, tid), 'rb') as handle:
            raw = handle.read().decode('utf-8', 'replace')
    except (FileNotFoundError, ProcessLookupError):
        return None
    fields = raw[raw.rfind(')') + 2:].split()
    return {'cpu': int(fields[36]), 'utime': int(fields[11]), 'stime': int(fields[12])}


def main():
    if len(sys.argv) < 5 or sys.argv[3] != '--':
        print(USAGE, file=sys.stderr)
        return 2
    cpus, seconds, command = sys.argv[1], float(sys.argv[2]), sys.argv[4:]
    if cpus != 'none':
        command = ['taskset', '-c', cpus] + command
    proc = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    histogram = collections.Counter()
    per_thread = collections.Counter()
    threads_seen = set()
    allowed = None
    start = time.monotonic()
    try:
        while proc.poll() is None and time.monotonic() - start < seconds:
            if allowed is None:
                try:
                    with open('/proc/%d/status' % proc.pid, encoding='utf-8') as handle:
                        for line in handle:
                            if line.startswith('Cpus_allowed_list'):
                                allowed = line.split(':', 1)[1].strip()
                except FileNotFoundError:
                    pass
            try:
                tids = os.listdir('/proc/%d/task' % proc.pid)
            except FileNotFoundError:
                break
            for tid in tids:
                info = proc_stat(proc.pid, int(tid))
                if info is None:
                    continue
                threads_seen.add(int(tid))
                histogram[info['cpu']] += 1
                per_thread[int(tid)] = info
            time.sleep(0.25)
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait()
    total = sum(histogram.values()) or 1
    print(json.dumps({
        'requested_cpus': cpus,
        'allowed_list': allowed,
        'threads': len(threads_seen),
        'samples': total,
        'cpu_share': {str(cpu): round(count / total, 3) for cpu, count in sorted(histogram.items())},
        'per_thread_ticks': {str(tid): {'cpu': info['cpu'], 'utime': info['utime'], 'stime': info['stime']}
                             for tid, info in sorted(per_thread.items())},
    }, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())

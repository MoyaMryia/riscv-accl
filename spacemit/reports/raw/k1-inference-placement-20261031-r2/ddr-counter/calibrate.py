#!/usr/bin/env python3
"""Calibrate /dev/ddr_bw against known-byte loads, with a CPU-only control.

Samples every INTERVAL seconds while the load runs, and sums the interval
deltas so that 32-bit wrap does not corrupt the total.
"""
import json
import os
import struct
import subprocess
import sys
import time

DEV = "/dev/ddr_bw"
SIZE = 104
INTERVAL = 0.5
WARMUP_SAMPLES = 1


def snap(fd):
    raw = os.pread(fd, SIZE, 0)
    if len(raw) != SIZE:
        raise ValueError("short read %d" % len(raw))
    return time.monotonic(), struct.unpack("<26I", raw)


def run(mode, mib, seconds, threads):
    fd = os.open(DEV, os.O_RDONLY)
    try:
        child = subprocess.Popen(["./load", mode, str(mib), str(seconds), str(threads), "7"],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        prev = snap(fd)
        sums = [0] * 26
        windows = 0
        while child.poll() is None:
            time.sleep(INTERVAL)
            cur = snap(fd)
            if child.poll() is not None:
                break
            for i in range(26):
                sums[i] = (sums[i] + ((cur[1][i] - prev[1][i]) & 0xFFFFFFFF)) & 0xFFFFFFFF
            windows += 1
            prev = cur
        out, err = child.communicate()
    finally:
        os.close(fd)
    if child.returncode != 0:
        raise SystemExit("load failed: %s" % err)
    load = json.loads(out.strip().splitlines()[-1])
    window = windows * INTERVAL
    return {"mode": mode, "mib": mib, "threads": threads, "threads_arg": threads,
            "window_s": window, "GB_per_s": load["GB_per_s"],
            "payload_bytes": load["payload_bytes"], "sum": sums,
            "sum_per_s": [round(v / window) for v in sums]}


def main():
    for spec in sys.argv[1:]:
        mode, mib, seconds, threads = spec.split(":")
        row = run(mode, int(mib), float(seconds), int(threads))
        print(json.dumps(row, ensure_ascii=False))
        sys.stdout.flush()
        time.sleep(1.5)


if __name__ == "__main__":
    main()

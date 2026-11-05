#!/usr/bin/env python3
"""Sample every /dev/ddr_bw field at a short interval while a known load runs."""
import json
import os
import struct
import subprocess
import sys
import time

DEV = "/dev/ddr_bw"
SIZE = 104
INTERVAL = 0.2


def snap(fd):
    raw = os.pread(fd, SIZE, 0)
    if len(raw) != SIZE:
        raise ValueError("short read %d" % len(raw))
    return time.monotonic(), struct.unpack("<26I", raw)


def run(label, argv, count):
    fd = os.open(DEV, os.O_RDONLY)
    try:
        child = subprocess.Popen(argv, stdout=subprocess.PIPE, text=True)
        prev = snap(fd)
        print("# %s" % label)
        for _ in range(count):
            time.sleep(INTERVAL)
            cur = snap(fd)
            dt = cur[0] - prev[0]
            d = [(cur[1][i] - prev[1][i]) & 0xFFFFFFFF for i in range(26)]
            print("  dt=%6.4f w80=%6d " % (dt, cur[1][20])
                  + " ".join("%d:%d" % (i, d[i]) for i in range(26) if i not in (3, 5, 7, 9, 11, 13, 21, 23, 25)))
            sys.stdout.flush()
            prev = cur
        out, _ = child.communicate()
        print("  load: %s" % out.strip())
    finally:
        os.close(fd)


label = sys.argv[1]
argv = sys.argv[2].split()
count = int(sys.argv[3]) if len(sys.argv) > 3 else 20
run(label, argv, count)

#!/usr/bin/env python3
"""Characterise the /dev/ddr_bw sample window with controlled read intervals."""
import os
import struct
import sys
import time

DEV = "/dev/ddr_bw"
SIZE = 104


def snap(fd):
    raw = os.pread(fd, SIZE, 0)
    if len(raw) != SIZE:
        raise ValueError("short read %d" % len(raw))
    return time.monotonic(), struct.unpack("<26I", raw)


fd = os.open(DEV, os.O_RDONLY)
prev = None
idx = 0
try:
    for delay in [0.1, 0.5, 1.0, 2.0, 1.0, 0.1]:
        for _ in range(2):
            t, v = snap(fd)
            if prev is None:
                print("%2d real=%8.4f  (baseline) u32=%s" % (idx, 0.0, v))
            else:
                real = t - prev[0]
                d = [(v[i] - prev[1][i]) & 0xFFFFFFFF for i in range(26)]
                du = [((v[i] | (v[i + 1] << 32)) - (prev[1][i] | (prev[1][i + 1] << 32))) & 0xFFFFFFFFFFFFFFFF
                      for i in range(0, 26, 2)]
                print("%2d real=%8.4f  w80=%10d  d2=%12d d4=%12d d6=%12d d12=%8d "
                      "d56=%20d d64=%20d d72=%20d"
                      % (idx, real, v[20], d[2], d[4], d[6], d[12],
                         du[7], du[8], du[9]))
                print("      d14=%12d d16=%12d d18=%12d du56=%d du64=%d du72=%d"
                      % (d[14], d[16], d[18], du[7], du[8], du[9]))
            sys.stdout.flush()
            prev = (t, v)
            idx += 1
            time.sleep(delay)
finally:
    os.close(fd)

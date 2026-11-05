#!/usr/bin/env python3
"""冻结带宽矩阵，运行独立工作进程，并保留原始输出。"""
import argparse
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mtp-r3'))
import batch_controller

READ_ROUNDS = 5
STREAM_ROUNDS = 11
TIMEOUT_S = 120
FACTORS = {'Copy': 2, 'Scale': 2, 'Add': 3, 'Triad': 3}
CPU_SETS = ['0', '4', '0,1', '0,4', '0,1,2,3', '4,5,6,7', '0,1,2,3,4,5,6,7']
SIZES = {'read': (256, 1024, 2304), 'stream': (256, 768)}


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def parse_read(text, spec):
    rows = [json.loads(line) for line in text.splitlines()]
    if len(rows) != READ_ROUNDS:
        raise ValueError('read sample count mismatch')
    for index, row in enumerate(rows):
        if (row['round'] != index or row['buffer_bytes'] != spec['mib'] * 1024**2
                or row['cpus'] != spec['cpus'] or row['validated'] is not True
                or row['kernel'] != 'rvv_full_read'):
            raise ValueError('read identity or validation mismatch')
        passes, elapsed = row['passes'], row['seconds']
        if not isinstance(passes, int) or passes < 1 or not math.isfinite(elapsed) or elapsed <= 0:
            raise ValueError('invalid read count or time')
        payload = row['buffer_bytes'] * passes
        rate = payload / elapsed / 1e9
        if row['read_bytes'] != payload or not math.isclose(row['GB_per_s'], rate, rel_tol=2e-5):
            raise ValueError('read byte count or rate mismatch')
    return rows


def parse_stream(text, spec):
    elements = spec['mib'] * 1024**2 // 8
    threads = len(spec['cpus'].split(','))
    required = [f'Array size = {elements} (elements)',
                f'Each kernel will be executed {STREAM_ROUNDS} times.',
                'Solution Validates: avg error less than']
    if any(value not in text for value in required) or 'Failed Validation' in text:
        raise ValueError('STREAM identity or validation mismatch')
    for label in ('requested', 'counted'):
        counts = re.findall(r'^Number of Threads ' + label + r' = (\d+)\s*$', text, re.M)
        if counts != [str(threads)]:
            raise ValueError('STREAM thread count mismatch')
    rows = {}
    for name, best, average, minimum, maximum in re.findall(
            r'^(Copy|Scale|Add|Triad):\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s*$', text, re.M):
        best, average, minimum, maximum = map(float, (best, average, minimum, maximum))
        if name in rows or not all(math.isfinite(x) and x > 0 for x in (best, average, minimum, maximum)):
            raise ValueError('invalid STREAM rates or times')
        if not minimum <= average <= maximum:
            raise ValueError('inconsistent STREAM times')
        payload = FACTORS[name] * spec['mib'] * 1024**2
        if not math.isclose(best * 1e6, payload / minimum, rel_tol=0.001):
            raise ValueError('STREAM byte count or rate mismatch')
        rows[name] = {'best_GB_per_s': best / 1000,
                      'average_GB_per_s': payload / average / 1e9,
                      'payload_bytes': payload, 'average_seconds': average,
                      'minimum_seconds': minimum, 'maximum_seconds': maximum}
    if set(rows) != set(FACTORS):
        raise ValueError('STREAM kernel count mismatch')
    return rows


def parse_affinity(text, cpus):
    if ',' not in cpus and not text.strip():
        return
    observed = re.findall(r'^level 1 thread \S+ affinity (\d+)\s*$', text, re.M)
    if sorted(observed, key=int) != sorted(cpus.split(','), key=int):
        raise ValueError('STREAM CPU affinity mismatch')


def snapshot():
    values = {'time_ns': time.time_ns()}
    paths = [Path('/proc/meminfo'), Path('/proc/loadavg')]
    paths += list(Path('/sys/devices/system/cpu/cpufreq').glob('policy*/scaling_cur_freq'))
    paths += list(Path('/sys/class/thermal').glob('thermal_zone*/temp'))
    for path in paths:
        values[str(path)] = path.read_text().strip()
    return values


def worker(spec_path, output):
    spec = json.loads(spec_path.read_text())
    if (spec['kind'] not in ('read', 'stream') or spec['cpus'] not in CPU_SETS
            or spec['mib'] not in SIZES[spec['kind']]
            or not Path(spec['binary']).is_file()):
        raise ValueError('invalid worker configuration')
    save(output / 'request.json', spec)
    build_name = 'build-read.exit' if spec['kind'] == 'read' else f'build-stream-{spec["mib"]}.exit'
    if int((Path(spec['binary']).parent / build_name).read_text()) != 0:
        raise ValueError('native build or dependency check failed')
    save(output / 'before.json', snapshot())
    env = os.environ.copy()
    if spec['kind'] == 'read':
        argv = [spec['binary'], str(spec['mib']), spec['cpus'], str(READ_ROUNDS), '1']
    else:
        cpus = spec['cpus'].split(',')
        env.update(OMP_NUM_THREADS=str(len(cpus)), OMP_DYNAMIC='FALSE',
                   OMP_PROC_BIND='TRUE', OMP_PLACES=','.join('{' + cpu + '}' for cpu in cpus),
                   OMP_DISPLAY_AFFINITY='TRUE')
        argv = ['taskset', '--cpu-list', spec['cpus'], spec['binary']]
    save(output / 'command.json', {'argv': argv, 'omp': {k: v for k, v in env.items() if k.startswith('OMP_')}})
    with (output / 'native.log').open('w') as stdout, (output / 'native.stderr').open('w') as stderr:
        process = subprocess.run(argv, stdout=stdout, stderr=stderr, env=env)
    save(output / 'native-exit.json', {'returncode': process.returncode})
    save(output / 'after.json', snapshot())
    process.check_returncode()
    if spec['kind'] == 'stream':
        parse_affinity((output / 'native.stderr').read_text(), spec['cpus'])
    parser = parse_read if spec['kind'] == 'read' else parse_stream
    result = parser((output / 'native.log').read_text(), spec)
    save(output / 'result.json', result)
    save(output / 'outcome.json', {'status': 'passed', 'reason': 'native_validation_and_complete_output'})


def prepare(root, stream_only=False):
    specs = root / 'specs'
    specs.mkdir()
    cases = [('read', size, cpus) for size in SIZES['read'] for cpus in CPU_SETS]
    cases += [('stream', size, cpus) for size in SIZES['stream']
              for cpus in ('0', '0,1,2,3', '0,1,2,3,4,5,6,7')]
    if stream_only:
        cases = [case for case in cases if case[0] == 'stream']
    jobs = []
    for block in range(2):
        ordered = cases if block == 0 else list(reversed(cases))
        for kind, size, cpus in ordered:
            name = f'b{block}-{kind}-{size}-{cpus.replace(",", "_")}'
            binary = root / ('memory-read' if kind == 'read' else f'stream-{size}')
            spec = {'kind': kind, 'mib': size, 'cpus': cpus, 'block': block, 'binary': str(binary)}
            path = specs / (name + '.json')
            save(path, spec)
            jobs.append({'id': name, 'argv': [sys.executable, str(Path(__file__).resolve()),
                         'worker', str(path), str(root / 'results/attempts' / name)],
                         'timeout_s': TIMEOUT_S, 'dependency': str(binary)})
    save(root / 'plan.json', {'jobs': jobs, 'retries': 0, 'read_rounds': READ_ROUNDS,
                             'stream_rounds': STREAM_ROUNDS, 'stream_sizes': SIZES['stream'],
                             'block_order': ['forward', 'reverse']})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=('prepare', 'run', 'worker'))
    parser.add_argument('path', type=Path)
    parser.add_argument('output', nargs='?', type=Path)
    parser.add_argument('--stream-only', action='store_true')
    args = parser.parse_args()
    if args.mode == 'worker':
        if args.output is None:
            parser.error('worker requires an output directory')
        worker(args.path, args.output)
    elif args.mode == 'prepare':
        prepare(args.path.resolve(), args.stream_only)
    else:
        plan = json.loads((args.path / 'plan.json').read_text())
        summary = batch_controller.run(plan['jobs'], args.path / 'results')
        return batch_controller.exit_code(summary)
    return 0


if __name__ == '__main__':
    sys.exit(main())

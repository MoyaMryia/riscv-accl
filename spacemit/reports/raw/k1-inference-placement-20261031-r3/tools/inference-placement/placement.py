#!/usr/bin/env python3
"""Build the frozen placement plan and reduce the measured arms.

The plan holds one job for each arm and repeat.  The reducer compares each
arm with the default placement arm of the same model.  A candidate arm needs
more than GATE_RATIO on both the prompt and the generation rate.

The reducer fails when a planned arm has a sample count other than REPEATS.
A lost arm must not become a reported value.
"""
import argparse
import json
import math
from pathlib import Path
import statistics
import sys

GATE_RATIO = 1.03
READ_RECORDS = 2
REPEATS = 2
SPLIT_PROMPT = 512
SPLIT_GENERATION = 32
BATCH = 32
UBATCH = 32
TIMEOUT_S = 600
WORKER_TIMEOUT_MARGIN_S = 20

MODELS = {
    '2B': 'Qwen3.5-2B-MTP-Q4_0-embQ4_0-dv64k.gguf',
    '4B': 'Qwen3.5-4B-MTP-Q4_0-embQ4_0-dv64k.gguf',
}

# id -> (thread count, CPU list or None for the default scheduler placement)
ARMS = {
    'base': (4, None),
    'cl0': (4, '0-3'),
    'cl1': (4, '4-7'),
    'cc2': (4, '0,1,4,5'),
    't6': (6, None),
    't8': (8, None),
}

PLAN_ARMS = {
    '2B': ('base', 'cl0', 'cl1', 'cc2', 't6', 't8'),
    '4B': ('base', 'cl1', 'cc2', 't8'),
}

BASELINE_ARM = 'base'
EXPECTED_JOBS = sum(len(arms) for arms in PLAN_ARMS.values()) * REPEATS


def job_id(model, arm, repeat):
    return '%s-%s-r%d' % (model, arm, repeat)


def plan_ids():
    return [job_id(model, arm, repeat)
            for model, arms in PLAN_ARMS.items()
            for arm in arms
            for repeat in range(REPEATS)]


def bench_argv(bench, model_path, threads):
    return [bench, '-m', model_path, '-p', str(SPLIT_PROMPT), '-n', str(SPLIT_GENERATION),
            '-t', str(threads), '-b', str(BATCH), '-ub', str(UBATCH),
            '-ctk', 'f16', '-ctv', 'f16', '-fa', 'on', '-r', '1', '-o', 'json']


def build_jobs(model_dir, bench, worker, outcome_root):
    jobs = []
    for model in PLAN_ARMS:
        model_path = str(Path(model_dir) / MODELS[model])
        for arm in PLAN_ARMS[model]:
            threads, cpus = ARMS[arm]
            for repeat in range(REPEATS):
                ident = job_id(model, arm, repeat)
                command = bench_argv(bench, model_path, threads)
                if cpus is not None:
                    command = ['taskset', '-c', cpus] + command
                jobs.append({
                    'id': ident,
                    'argv': [sys.executable, str(worker),
                             '--outcome', str(Path(outcome_root) / 'attempts' / ident / 'outcome.json'),
                             '--model-record', model,
                             '--arm', arm,
                             '--threads', str(threads),
                             '--prompt', str(SPLIT_PROMPT),
                             '--generation', str(SPLIT_GENERATION),
                             '--',
                             *[str(item) for item in command]],
                    'timeout_s': TIMEOUT_S,
                    'dependency': 'independent',
                })
    if len(jobs) != EXPECTED_JOBS:
        raise ValueError('plan size %d does not match the frozen count %d' % (len(jobs), EXPECTED_JOBS))
    return jobs


def parse_records(text):
    """Return the prompt and generation records from llama-bench JSON output."""
    data = json.loads(text)
    if not isinstance(data, list):
        raise ValueError('llama-bench output is not a list')
    prompt = [row for row in data if row.get('n_prompt') == SPLIT_PROMPT and row.get('n_gen') == 0]
    generation = [row for row in data if row.get('n_prompt') == 0 and row.get('n_gen') == SPLIT_GENERATION]
    if len(prompt) != READ_RECORDS // 2 or len(generation) != READ_RECORDS // 2:
        raise ValueError('llama-bench record count mismatch')
    return prompt[0], generation[0]


def _number(record, key, label):
    if key not in record:
        raise ValueError('%s field %s is absent' % (label, key))
    value = record[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError('%s field %s is not a finite number' % (label, key))
    return value


def validate_record(record, threads, label):
    if _number(record, 'n_threads', label) != threads:
        raise ValueError('%s thread count mismatch' % label)
    value = _number(record, 'avg_ts', label)
    if value <= 0:
        raise ValueError('%s rate is not positive' % label)
    return float(value)


def reduce_rows(rows):
    """Group measured rows per model and arm, then gate every candidate arm.

    Every planned arm must hold exactly REPEATS rows.  A missing or extra row
    is an error, not a reported value.
    """
    groups = {}
    for row in rows:
        groups.setdefault((row['model'], row['arm']), []).append(row)
    summary = {'gate_ratio': GATE_RATIO, 'repeats': REPEATS, 'arms': [], 'candidates': []}
    for model in PLAN_ARMS:
        for arm in PLAN_ARMS[model]:
            group = groups.get((model, arm))
            if group is None or len(group) != REPEATS:
                raise ValueError('arm %s-%s holds %s samples, expected %d'
                                 % (model, arm, 'no' if group is None else len(group), REPEATS))
    for model in PLAN_ARMS:
        base_pp = statistics.median(row['pp_ts'] for row in groups[(model, BASELINE_ARM)])
        base_tg = statistics.median(row['tg_ts'] for row in groups[(model, BASELINE_ARM)])
        for arm in PLAN_ARMS[model]:
            group = groups[(model, arm)]
            pp = statistics.median(row['pp_ts'] for row in group)
            tg = statistics.median(row['tg_ts'] for row in group)
            entry = {'model': model, 'arm': arm, 'samples': len(group),
                     'pp_ts': pp, 'tg_ts': tg,
                     'pp_ratio': pp / base_pp, 'tg_ratio': tg / base_tg,
                     'pp_range': [min(row['pp_ts'] for row in group), max(row['pp_ts'] for row in group)],
                     'tg_range': [min(row['tg_ts'] for row in group), max(row['tg_ts'] for row in group)]}
            summary['arms'].append(entry)
            if arm != BASELINE_ARM and entry['pp_ratio'] > GATE_RATIO and entry['tg_ratio'] > GATE_RATIO:
                summary['candidates'].append({'model': model, 'arm': arm})
    return summary


def load_measured(results_root):
    """Read one outcome file for each planned attempt.

    An attempt without an outcome file stops the reduction.  A file glob would
    hide that attempt and shorten the sample count.
    """
    rows = []
    for ident in plan_ids():
        path = Path(results_root) / 'attempts' / ident / 'outcome.json'
        if not path.is_file():
            raise ValueError('planned attempt %s has no outcome file' % ident)
        data = json.loads(path.read_text(encoding='utf-8'))
        if data.get('status') != 'passed':
            raise ValueError('attempt %s did not pass' % ident)
        rows.append(data)
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', required=True)
    parser.add_argument('--model-dir')
    parser.add_argument('--bench')
    parser.add_argument('--worker')
    parser.add_argument('--plan', action='store_true')
    parser.add_argument('--reduce', action='store_true')
    args = parser.parse_args(argv)
    root = Path(args.root)
    if args.plan:
        missing = [name for name in ('model_dir', 'bench', 'worker') if not getattr(args, name)]
        if missing:
            parser.error('--plan needs %s' % ', '.join('--' + name.replace('_', '-') for name in missing))
        jobs = build_jobs(args.model_dir, args.bench, args.worker, root / 'results')
        (root / 'specs').mkdir(parents=True, exist_ok=True)
        (root / 'specs' / 'plan.json').write_text(
            json.dumps(jobs, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({'jobs': len(jobs)}, ensure_ascii=False))
        return 0
    if args.reduce:
        summary = reduce_rows(load_measured(root / 'results'))
        (root / 'results' / 'reduction.json').write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({'arms': len(summary['arms']), 'candidates': len(summary['candidates'])},
                         ensure_ascii=False))
        return 0
    parser.error('select --plan or --reduce')
    return 2


if __name__ == '__main__':
    sys.exit(main())

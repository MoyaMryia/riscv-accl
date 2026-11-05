#!/usr/bin/env python3
"""Run one frozen arm and write its outcome file.

The worker stops on its own error.  The controller keeps the failure and
continues with the remaining independent arms.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import placement


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--outcome', required=True)
    parser.add_argument('--model-record', required=True)
    parser.add_argument('--arm', required=True)
    parser.add_argument('--threads', type=int, required=True)
    parser.add_argument('--prompt', type=int, required=True)
    parser.add_argument('--generation', type=int, required=True)
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command and args.command[0] == '--' else args.command
    if not command:
        raise SystemExit('missing benchmark command')
    outcome_path = Path(args.outcome)
    outcome_path.parent.mkdir(parents=True, exist_ok=True)
    record = {'model': args.model_record, 'arm': args.arm, 'threads': args.threads}
    budget = placement.TIMEOUT_S - placement.WORKER_TIMEOUT_MARGIN_S
    try:
        run = subprocess.run(command, capture_output=True, text=True, check=False, timeout=budget)
        (outcome_path.parent / 'command.json').write_text(
            json.dumps(command, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        (outcome_path.parent / 'stdout.log').write_text(run.stdout, encoding='utf-8')
        (outcome_path.parent / 'stderr.log').write_text(run.stderr, encoding='utf-8')
        if run.returncode != 0:
            raise ValueError('benchmark exit status %d' % run.returncode)
        prompt_row, generation_row = placement.parse_records(run.stdout)
        pp_ts = placement.validate_record(prompt_row, args.threads, 'prompt')
        tg_ts = placement.validate_record(generation_row, args.threads, 'generation')
        if prompt_row['n_prompt'] != args.prompt or generation_row['n_gen'] != args.generation:
            raise ValueError('requested shape mismatch')
        record.update(status='passed', reason='passed', pp_ts=pp_ts, tg_ts=tg_ts,
                      seconds_prompt=prompt_row['avg_ns'] / 1e9,
                      seconds_generation=generation_row['avg_ns'] / 1e9)
    except (subprocess.TimeoutExpired, OSError, ValueError) as error:
        record.update(status='failed', reason='%s: %s' % (type(error).__name__, error))
    outcome_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return 0 if record['status'] == 'passed' else 1


if __name__ == '__main__':
    sys.exit(main())

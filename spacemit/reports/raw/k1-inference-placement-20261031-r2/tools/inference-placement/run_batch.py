#!/usr/bin/env python3
"""Run the frozen placement plan through the shared batch controller."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'mtp-r3'))
import batch_controller


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        raise SystemExit('usage: run_batch.py <plan.json> <results-root>')
    plan_path, results_root = Path(argv[0]), Path(argv[1])
    jobs = json.loads(plan_path.read_text(encoding='utf-8'))
    summary = batch_controller.run(jobs, results_root)
    print(json.dumps({'planned': summary['planned'], 'counts': summary['counts'],
                      'batch_success': summary['batch_success']}, ensure_ascii=False))
    return batch_controller.exit_code(summary)


if __name__ == '__main__':
    sys.exit(main())

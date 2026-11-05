#!/usr/bin/env python3
"""Run the frozen placement plan through the shared batch controller."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'mtp-r3'))
import batch_controller
import placement


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--plan', required=True)
    parser.add_argument('--results', required=True)
    args = parser.parse_args(argv)
    jobs = json.loads(Path(args.plan).read_text(encoding='utf-8'))
    if len(jobs) != placement.EXPECTED_JOBS:
        print('plan holds %d jobs, the frozen count is %d' % (len(jobs), placement.EXPECTED_JOBS),
              file=sys.stderr)
        return 2
    summary = batch_controller.run(jobs, args.results)
    counts = summary['counts']
    settled = sum(counts.values())
    if summary['planned'] != placement.EXPECTED_JOBS or settled != placement.EXPECTED_JOBS:
        print('planned %d, settled %d, frozen count %d'
              % (summary['planned'], settled, placement.EXPECTED_JOBS), file=sys.stderr)
        return 2
    print(json.dumps({'planned': summary['planned'], 'counts': counts,
                      'batch_success': summary['batch_success']}, ensure_ascii=False))
    return batch_controller.exit_code(summary)


if __name__ == '__main__':
    sys.exit(main())

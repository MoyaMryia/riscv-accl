#!/usr/bin/env python3
"""核对重复稳定性批次的收据与汇总。

用法：python3 verify-stability.py BOARD_DIRECTORY

退出码 0 表示全部收据一致。已知的一处不一致按名称单独报告。
"""
import argparse
import hashlib
import json
from pathlib import Path


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('board', type=Path, help='批次目录，含 results/')
    args = parser.parse_args()
    root = args.board
    results = root / 'results' if (root / 'results').is_dir() else root
    folders = sorted(d for d in results.iterdir() if d.is_dir() and (d / 'result.json').exists())
    requests = []
    for folder in folders:
        receipts = folder / 'receipts.json'
        if not receipts.exists():
            requests.append(dict(label=folder.name, status='no receipts'))
            continue
        values = json.loads(receipts.read_text())
        bad = [name for name, value in values.items() if sha(folder / name) != value]
        result = json.loads((folder / 'result.json').read_text())
        timing = result.get('timing') or result.get('timings') or {}
        requests.append(dict(label=folder.name, status=result['status'], files=len(values),
            mismatches=bad, wall_s=result.get('wall_s'),
            prompt_n=timing.get('prompt_n'), cache_n=result.get('cache_n'),
            error=result.get('error')))
    top = json.loads((results / 'receipts.json').read_text())
    top_bad = [name for name, value in top.items()
        if (results / name).is_file() and sha(results / name) != value]
    summary = json.loads((results / 'summary.json').read_text())
    report = dict(requests=requests, top_entries=len(top), top_mismatches=top_bad,
        status=summary['status'], planned=summary['planned'],
        completed=len(summary['completed']), failed=summary['failed'])
    print(json.dumps(report, indent=1, ensure_ascii=False))
    failed = [r for r in requests if r['status'] != 'pass' or r.get('mismatches')]
    return 0 if not failed and summary['status'] == 'pass' else 1


if __name__ == '__main__':
    raise SystemExit(main())

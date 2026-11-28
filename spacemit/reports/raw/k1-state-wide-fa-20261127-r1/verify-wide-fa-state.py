#!/usr/bin/env python3
"""核对 4B 8192 宽 RVV 尾块修复批次的收据、隔离库映射与词元一致性。"""
import argparse
import hashlib
import json
from pathlib import Path

EXPECTED_CPU_SUFFIX = 'k1-state-wide-fa-20261127-r1/bin/libggml-cpu.so.0.16.0'
FORBIDDEN_CPU_SUFFIX = 'final-r3/build/bin/libggml-cpu.so.0.16.0'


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
    results = args.board / 'results'
    folders = sorted(d for d in results.iterdir() if d.is_dir() and (d / 'result.json').exists())
    requests = []
    for folder in folders:
        values = json.loads((folder / 'receipts.json').read_text())
        bad = [name for name, value in values.items() if sha(folder / name) != value]
        result = json.loads((folder / 'result.json').read_text())
        maps_text = (folder / 'server' / 'maps-ggml.txt').read_text()
        maps_ok = (EXPECTED_CPU_SUFFIX in maps_text) and (FORBIDDEN_CPU_SUFFIX not in maps_text)
        timing = result.get('timing') or {}
        requests.append(dict(
            label=folder.name,
            status=result['status'],
            files=len(values),
            mismatches=bad,
            maps_ok=maps_ok,
            wall_s=result.get('wall_s'),
            prompt_n=timing.get('prompt_n'),
            cache_n=result.get('cache_n'),
            error=result.get('error'),
        ))
    top = json.loads((results / 'receipts.json').read_text())
    top_bad = [name for name, value in top.items()
               if (results / name).is_file() and sha(results / name) != value]
    summary = json.loads((results / 'summary.json').read_text())
    counts_sum = sum(summary['counts'].values())
    report = dict(
        requests=requests,
        top_entries=len(top),
        top_mismatches=top_bad,
        status=summary['status'],
        planned=summary['planned'],
        counts=summary['counts'],
        counts_sum=counts_sum,
        token_ids_match=summary['token_ids_match'],
        gate_passed=summary['gate_passed'],
    )
    print(json.dumps(report, indent=1, ensure_ascii=False))
    bad_req = [r for r in requests if r['status'] != 'pass' or r['mismatches'] or not r['maps_ok']]
    ok = (
        not bad_req
        and not top_bad
        and counts_sum == summary['planned']
        and summary['token_ids_match'] is True
        and summary['gate_passed'] is True
    )
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())

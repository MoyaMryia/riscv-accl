#!/usr/bin/env python3
"""从冻结协议独立核对岭强度、开发集安全选择和采用门禁。"""
import argparse
import importlib.util
import json
import math
from pathlib import Path
import re
import statistics

import numpy as np


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location('gain_reference', Path(__file__).with_name('verify-results.py'))
    reference = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reference)
    board, training = args.root / 'board/bert-gain-20261107-r3', args.root / 'training'
    protocol = (board / '2026-11-07-bert-gain.md').read_text()
    fixed = re.search(r'正则系数.*固定为 ([0-9.]+)', protocol)
    assert fixed is not None, 'protocol ridge absent'
    alpha = float(fixed.group(1))
    head, report = reference.load(training / 'candidate-head.json'), reference.load(training / 'report.json')
    assert head['ridge'] == alpha, 'protocol ridge differs'
    rows = reference.lines(training / 'rows.jsonl')
    fit_rows = [row for row in rows if row['split'] == 'train' and row['direct_quality'] and row['mtp_quality']]
    fit = np.asarray([reference.reference_features(row) for row in fit_rows])
    z = (fit - head['standardization']['mean']) / head['standardization']['scale']
    y = np.asarray([[row['direct_ms'], row['direct_ms'] - row['mtp_ms']] for row in fit_rows])
    a = np.vstack([z, math.sqrt(alpha) * np.eye(z.shape[1])])
    b = np.vstack([y - y.mean(axis=0), np.zeros((z.shape[1], 2))])
    weights = np.linalg.lstsq(a, b, rcond=None)[0]
    weight_error = reference.close(weights,
        np.asarray([head['weights']['direct_ms'], head['weights']['saving_ms']]).T, 'protocol ridge weights')
    calibration_rows = [row for row in rows if row['split'] in ('train', 'dev')]
    assert len(calibration_rows) == report['classifier_calibration']['rows'], 'calibration count differs'
    calibration = statistics.median(row['classifier_ms'] for row in calibration_rows)
    reference.close(calibration, head['classifier_ms'], 'calibration cost')
    matrix = np.asarray([reference.reference_features(row) for row in rows])
    prediction = (matrix - head['standardization']['mean']) / head['standardization']['scale'] @ weights + y.mean(axis=0)
    costs = np.asarray([max(calibration, row['classifier_ms']) for row in rows])
    dev = [i for i, row in enumerate(rows) if row['split'] == 'dev']
    boundaries = {0.0, *(float(prediction[i, 1] - costs[i]) for i in dev if prediction[i, 1] > costs[i])}
    boundaries.add(max(boundaries) + 1.0)
    candidates = []
    for margin in sorted(boundaries):
        selected = [i for i in dev if prediction[i, 0] > 0 and prediction[i, 1] > costs[i] + margin]
        unsafe = [rows[i]['id'] for i in selected if not rows[i]['direct_quality'] or not rows[i]['mtp_quality']
                  or rows[i]['direct_ms'] - rows[i]['mtp_ms'] <= costs[i]]
        net = math.fsum((rows[i]['direct_ms'] - rows[i]['mtp_ms'] if i in selected else 0) - costs[i] for i in dev)
        candidates.append({'margin_ms': margin, 'selected_mtp': len(selected), 'unsafe': unsafe,
                           'net_gain_ms': net})
    selected_by_split = {}
    for split in ('train', 'dev', 'test'):
        selected_by_split[split] = [rows[i]['id'] for i, row in enumerate(rows) if row['split'] == split
            and prediction[i, 0] > 0 and prediction[i, 1] > costs[i] + head['margin_ms']]
    selected = set(selected_by_split['test'])
    test = [row for row in rows if row['split'] == 'test']
    unsafe_test = [row['id'] for row in test if row['id'] in selected and
        (not row['direct_quality'] or not row['mtp_quality']
         or row['direct_ms'] - row['mtp_ms'] <= max(row['classifier_ms'], calibration))]
    net_test = math.fsum((row['direct_ms'] - row['mtp_ms'] if row['id'] in selected else 0)
                        - max(row['classifier_ms'], calibration) for row in test)
    plan = reference.lines(board / 'plan/plan.jsonl')
    expected_test = {row['pair_id'] for row in plan if row['split'] == 'test'}
    test_ready = ({row['id'] for row in test} == expected_test and bool(test)
                  and all(row['direct_quality'] and row['mtp_quality'] for row in test)
                  and not unsafe_test and net_test > 0)
    assert test_ready == report['evaluations']['test']['recommends_adopt'], 'test readiness differs'
    unsafe_by_split = {}
    for split in ('train', 'dev', 'test'):
        chosen = set(selected_by_split[split])
        unsafe_by_split[split] = [row['id'] for row in rows if row['split'] == split and row['id'] in chosen
            and (not row['direct_quality'] or not row['mtp_quality']
                 or row['direct_ms'] - row['mtp_ms'] <= max(row['classifier_ms'], calibration))]
        assert len(unsafe_by_split[split]) == report['evaluations'][split]['unsafe_selections'], split
    complete = {row['id'] for row in rows} == {row['pair_id'] for row in plan}
    all_passed = all(reference.load(board / 'plan/batch/attempts' / row['id'] / 'status.json')['status'] == 'passed'
                     for row in plan)
    adopt = complete and all_passed and test_ready
    assert adopt == report['recommendation']['adopt'], 'global adoption differs'
    result = {'protocol_ridge': alpha, 'weight_max_abs_error': weight_error,
        'calibration_rows': len(calibration_rows), 'calibration_ms': calibration,
        'development_candidates': candidates, 'selected_by_split': selected_by_split,
        'unsafe_by_split': unsafe_by_split, 'test_ready': test_ready, 'adopt': adopt}
    with args.output.open('x') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=1, allow_nan=False)
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()

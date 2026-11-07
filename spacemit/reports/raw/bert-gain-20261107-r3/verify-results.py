#!/usr/bin/env python3
"""独立复算本批记录、岭回归、选路成本和采用结论。"""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import statistics

import numpy as np

EPS_MS = 1e-6


def load(path):
    return json.loads(path.read_text())


def lines(path):
    return [json.loads(row) for row in path.read_text().splitlines() if row.strip()]


def close(actual, expected, label):
    error = float(np.max(np.abs(np.asarray(actual) - np.asarray(expected))))
    assert error <= EPS_MS, (label, error)
    return error


def reference_features(row):
    # 冻结题集使用代码围栏表示代码签名变体。
    chinese = any('\u3400' <= char <= '\u9fff' or '\uf900' <= char <= '\ufaff' for char in row['text'])
    return row['embedding'] + [len(row['text']), int('```' in row['text']), int(chinese),
                                row['output_tokens'], int(row['model'] == '4B')]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    board = args.root / 'board/bert-gain-20261107-r3'
    plan_dir, training = board / 'plan', args.root / 'training'
    plan = lines(plan_dir / 'plan.jsonl')
    protocol, batch = load(plan_dir / 'protocol.json'), load(plan_dir / 'batch/report.json')
    identity = load(plan_dir / 'identity.json')
    tools = load(plan_dir / 'tools.json')
    for name, expected in tools.items():
        source = board / 'tools' / Path(identity['tools'][name]['path']).name
        assert hashlib.sha256(source.read_bytes()).hexdigest() == expected, name
    counts, records = Counter(), {}
    by_pair = {}
    for row in plan:
        folder = plan_dir / 'batch/attempts' / row['id']
        status, exit_status = load(folder / 'status.json'), load(folder / 'exit-status.json')
        record, answer = load(folder / 'record.json'), load(folder / 'answer.json')
        counts[status['status']] += 1
        assert exit_status['returncode'] == {'passed': 0, 'failed': 2, 'incomplete': 3}[status['status']], row['id']
        assert b'data: [DONE]' in (folder / 'response.sse').read_bytes(), row['id']
        if status['status'] == 'incomplete':
            assert status['reason'] == 'output_limit' and not record['complete'], row['id']
            assert answer['usage']['completion_tokens'] == protocol['output_tokens'], row['id']
        else:
            assert record['complete'] and record['quality']['passed'] == (status['status'] == 'passed'), row['id']
        records[row['id']] = record
        by_pair.setdefault(row['pair_id'], {})[row['arm']] = row
    assert len(plan) == protocol['planned_attempts'] == batch['planned_attempts'] == sum(counts.values())
    assert dict(counts) == {key: count for key, count in batch['counts'].items() if count}, counts
    assert batch['batch_success'] == (counts['passed'] == len(plan))
    rows = lines(training / 'rows.jsonl')
    pairs = {row['id']: row for row in lines(plan_dir / 'batch/pairs.jsonl')}
    assert set(pairs) == {row['id'] for row in rows}
    assert len(pairs) == batch['pairs']['exported']
    for row in rows:
        pair = pairs[row['id']]
        for key, value in pair.items():
            assert row[key] == value, (row['id'], key)
        for arm, time_key, quality_key in [('direct', 'direct_ms', 'direct_quality'), ('mtp', 'mtp_ms', 'mtp_quality')]:
            spec = by_pair[row['id']][arm]
            source = records[spec['id']]
            assert (row['text'], row['model'], row['group'], row['split']) == tuple(spec[k] for k in ('text', 'model', 'group', 'split'))
            close(row[time_key], source['wall_s'] * 1000, row['id'])
            assert row[quality_key] == source['quality']['passed']
    head, report = load(training / 'candidate-head.json'), load(training / 'report.json')
    assert head['adopted'] is False and not (training / 'gain-head.json').exists()
    assert hashlib.sha256((training / 'encoder-head.json').read_bytes()).hexdigest() == head['encoder']['sha256']
    fit_rows = [row for row in rows if row['split'] == 'train' and row['direct_quality'] and row['mtp_quality']]
    matrix = np.asarray([reference_features(row) for row in rows], dtype=float)
    fit_matrix = [reference_features(row) for row in fit_rows]
    means = [math.fsum(column) / len(column) for column in zip(*fit_matrix)]
    scales = [math.sqrt(math.fsum((value - mean) ** 2 for value in column) / len(column))
              for mean, column in zip(means, zip(*fit_matrix))]
    scales = [value if value else 1.0 for value in scales]
    close(means, head['standardization']['mean'], 'feature means')
    close(scales, head['standardization']['scale'], 'feature scales')
    normalized_fit = (np.asarray(fit_matrix) - means) / scales
    target = np.asarray([[row['direct_ms'], row['direct_ms'] - row['mtp_ms']] for row in fit_rows])
    center = target.mean(axis=0)
    # 增广矩阵的 SVD 最小二乘独立对照训练器的正规方程。
    augmented = np.vstack([normalized_fit, math.sqrt(head['ridge']) * np.eye(matrix.shape[1])])
    right = np.vstack([target - center, np.zeros((matrix.shape[1], 2))])
    weights = np.linalg.lstsq(augmented, right, rcond=None)[0]
    exported = np.asarray([head['weights']['direct_ms'], head['weights']['saving_ms']]).T
    weight_error = close(weights, exported, 'ridge weights')
    close(center, [head['bias']['direct_ms'], head['bias']['saving_ms']], 'ridge bias')
    predictions = (matrix - means) / scales @ exported + center
    calibration = statistics.median(row['classifier_ms'] for row in rows if row['split'] in ('train', 'dev'))
    close(calibration, head['classifier_ms'], 'classifier calibration')
    costs = np.asarray([max(row['classifier_ms'], calibration) for row in rows])
    dev = [i for i, row in enumerate(rows) if row['split'] == 'dev']
    thresholds = {0.0, *(float(predictions[i, 1] - costs[i]) for i in dev if predictions[i, 1] > costs[i])}
    all_direct = max(thresholds) + 1.0
    thresholds.add(all_direct)
    safe = []
    for margin in thresholds:
        net, valid = 0.0, True
        for i in dev:
            row = rows[i]
            selected = predictions[i, 0] > 0 and predictions[i, 1] > costs[i] + margin
            gap = row['direct_ms'] - row['mtp_ms']
            if selected and (not row['direct_quality'] or not row['mtp_quality'] or gap <= costs[i]):
                valid = False
            net += gap - costs[i] if selected else -costs[i]
        if valid:
            safe.append((net, margin))
    best = max(safe)
    margin = best[1] if best[0] > 0 else all_direct
    close(margin, head['margin_ms'], 'development margin')
    summaries, selected_cases = {}, []
    for split in ('train', 'dev', 'test'):
        indices = [i for i, row in enumerate(rows) if row['split'] == split]
        direct = routed = cost_total = 0.0
        selected_n = quality_fail = unsafe = 0
        for i in indices:
            row = rows[i]
            selected = predictions[i, 0] > 0 and predictions[i, 1] > costs[i] + margin
            selected_n += int(selected)
            quality_fail += int(not row['direct_quality'] or not row['mtp_quality'])
            unsafe += int(selected and (not row['direct_quality'] or not row['mtp_quality'] or row['direct_ms'] - row['mtp_ms'] <= costs[i]))
            direct += row['direct_ms']
            routed += (row['mtp_ms'] if selected else row['direct_ms']) + costs[i]
            cost_total += costs[i]
            if selected and split == 'test':
                selected_cases.append({'id': row['id'], 'direct_ms': row['direct_ms'], 'mtp_ms': row['mtp_ms'],
                    'predicted_saving_ms': float(predictions[i, 1]), 'cost_ms': float(costs[i])})
        expected = report['evaluations'][split]
        for key, value in [('all_direct_ms', direct), ('routed_ms', routed), ('classifier_cost_ms', cost_total), ('net_gain_ms', direct - routed)]:
            close(value, expected[key], split + ':' + key)
        assert (selected_n, quality_fail, unsafe) == (expected['selected_mtp'], expected['quality_fail'], expected['unsafe_selections'])
        summaries[split] = {'rows': len(indices), 'quality_fail': quality_fail, 'selected_mtp': selected_n,
            'unsafe': unsafe, 'all_direct_ms': direct, 'routed_ms': routed, 'classifier_cost_ms': cost_total,
            'net_gain_ms': direct - routed}
    test_rows = [row for row in rows if row['split'] == 'test']
    all_mtp = math.fsum(row['mtp_ms'] for row in test_rows)
    baseline = summaries['test']['all_direct_ms']
    assert report['recommendation']['adopt'] is False
    assert int((training / 'train-exit-status').read_text()) == 2
    result = {'evidence_consistency': 'pass', 'batch_success': batch['batch_success'], 'counts': dict(counts),
        'tools_checked': len(tools), 'planned_pairs': len(by_pair), 'complete_pairs': len(pairs),
        'fit_rows': len(fit_rows), 'weight_max_abs_error': weight_error, 'margin_ms': margin,
        'classifier_ms': calibration, 'splits': summaries, 'selected_test_cases': selected_cases,
        'test_all_mtp_ms': all_mtp, 'test_all_mtp_net_gain_ms': baseline - all_mtp,
        'test_all_mtp_net_gain_pct': 100 * (baseline - all_mtp) / baseline, 'adopt': False}
    with args.output.open('x') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=1, allow_nan=False)
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()

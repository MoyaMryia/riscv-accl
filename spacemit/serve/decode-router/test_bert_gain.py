"""核对收益头的数值回归、冻结计划门禁、净收益和风险门禁。"""
import copy
import contextlib
import hashlib
import io
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import bert_gain

ZERO = [0.0] * bert_gain.EMBEDDING_SIZE
ENCODER_BYTES = b'encoder-head-test-bytes'
ENCODER_SHA = hashlib.sha256(ENCODER_BYTES).hexdigest()
ENCODER = {'name': 'bert-router-v1', 'hidden_size': bert_gain.EMBEDDING_SIZE,
           'sha256': ENCODER_SHA}


def make_row(identifier, group, split, text, model='2B', output_tokens=64,
             embedding=None, direct_ms=100.0, mtp_ms=80.0, classifier_ms=5.0,
             direct_quality=True, mtp_quality=True):
    """构造一条已含 CLS 向量的数据行。"""
    return {
        'id': identifier,
        'group': group,
        'split': split,
        'text': text,
        'model': model,
        'output_tokens': output_tokens,
        'embedding': list(ZERO if embedding is None else embedding),
        'direct_ms': direct_ms,
        'mtp_ms': mtp_ms,
        'classifier_ms': classifier_ms,
        'direct_quality': direct_quality,
        'mtp_quality': mtp_quality,
    }


def constant_head(direct_ms, saving_ms, classifier_ms, margin_ms):
    """构造权重为零、预测为常数的头。"""
    return {
        'format': bert_gain.FORMAT,
        'kind': bert_gain.KIND,
        'name': bert_gain.NAME,
        'encoder': dict(ENCODER),
        'features': bert_gain.feature_metadata(),
        'standardization': {
            'mean': [0.0] * bert_gain.DIMENSIONS,
            'scale': [1.0] * bert_gain.DIMENSIONS,
        },
        'weights': {
            'direct_ms': [0.0] * bert_gain.DIMENSIONS,
            'saving_ms': [0.0] * bert_gain.DIMENSIONS,
        },
        'bias': {'direct_ms': direct_ms, 'saving_ms': saving_ms},
        'ridge': bert_gain.RIDGE_ALPHA,
        'classifier_ms': classifier_ms,
        'margin_ms': margin_ms,
        'training': {'rows': 1},
        'adopted': False,
    }


def expected_pairs(rows):
    """返回与数据行一致的期望配对集合。"""
    return {row['id']: {'group': row['group'], 'split': row['split'],
                        'text': row['text'], 'model': row['model'],
                        'output_tokens': row['output_tokens']} for row in rows}


def plan_rows(rows):
    """按采集工具的冻结计划结构生成两个臂的尝试。"""
    plan = []
    for row in rows:
        for arm in ('direct', 'mtp'):
            plan.append({
                'id': row['id'] + '.' + arm,
                'pair_id': row['id'],
                'case_id': row['id'],
                'group': row['group'],
                'split': row['split'],
                'variant': 'v1',
                'model': row['model'],
                'arm': arm,
                'text': row['text'],
                'functions': [],
                'tests': [],
            })
    return plan


def write_plan(path, rows):
    """写入 plan.jsonl。"""
    path.write_text(''.join(json.dumps(row) + '\n' for row in plan_rows(rows)),
                    encoding='utf-8')
    return path


def write_report(path, rows, *, batch_success=True, exported=None,
                 split_pairs=True, pairs_planned=None, attempts=None):
    """写入与行集合关联的采集报告。"""
    plan = plan_rows(rows)
    split_counts = {split: sum(1 for row in rows if row['split'] == split)
                    for split in bert_gain.SPLITS}
    report = {
        'planned_attempts': len(plan),
        'settled_attempts': len(plan),
        'counts': {'passed': len(plan)},
        'batch_success': batch_success,
        'statuses': ['passed', 'failed', 'incomplete', 'blocked', 'unattempted'],
        'pairs': {
            'planned': len(rows) if pairs_planned is None else pairs_planned,
            'exported': len(rows) if exported is None else exported,
            'quality_false': 0,
            'excluded': [],
        },
        'protocol': {'output_tokens': 64},
        'attempts': attempts if attempts is not None else [
            {'id': row['id'], 'status': 'passed'} for row in plan],
    }
    if split_pairs:
        report['split_pairs'] = split_counts
    path.write_text(json.dumps(report), encoding='utf-8')
    return path


def write_encoder(path):
    """写入固定的编码器头文件。"""
    path.write_bytes(ENCODER_BYTES)
    return path


def train_arguments(source, output, folder, rows, *, plan=True, report=True):
    """组装训练命令行参数。"""
    arguments = ['--rows', str(source), '--output', str(output),
                 '--encoder-head', str(write_encoder(Path(folder) / 'encoder.bin'))]
    if plan:
        arguments += ['--plan', str(write_plan(Path(folder) / 'plan.jsonl', rows))]
    if report:
        arguments += ['--collection-report',
                      str(write_report(Path(folder) / 'report.json', rows))]
    return arguments


class FeatureTests(unittest.TestCase):
    def test_feature_layout_uses_cls_then_request_scalars(self):
        embedding = [float(index) for index in range(bert_gain.EMBEDDING_SIZE)]
        vector = bert_gain.feature_vector('abcd', '2B', 64, embedding)
        self.assertEqual(len(vector), bert_gain.DIMENSIONS)
        self.assertEqual(vector[:bert_gain.EMBEDDING_SIZE], embedding)
        self.assertEqual(vector[bert_gain.EMBEDDING_SIZE:], [4.0, 0.0, 0.0, 64.0, 0.0])
        self.assertEqual(bert_gain.feature_vector('中文', '4B', 32, ZERO)[-5:],
                         [2.0, 0.0, 1.0, 32.0, 1.0])
        self.assertEqual(bert_gain.feature_vector('```python', '2B', 8, ZERO)[-5:],
                         [9.0, 1.0, 0.0, 8.0, 0.0])


class FitTests(unittest.TestCase):
    def test_fit_and_predict_match_hand_ridge_reference(self):
        first = list(ZERO)
        second = list(ZERO)
        second[0] = 2.0
        rows = [
            make_row('t1', 'g1', 'train', 'aaaa', embedding=first,
                     direct_ms=10.0, mtp_ms=5.0),
            make_row('t2', 'g1', 'train', 'bbbb', embedding=second,
                     direct_ms=20.0, mtp_ms=8.0),
        ]
        head = bert_gain.fit(rows, ENCODER)
        self.assertEqual(head['ridge'], bert_gain.RIDGE_ALPHA)
        self.assertEqual(head['encoder'], ENCODER)
        self.assertAlmostEqual(head['standardization']['mean'][0], 1.0, places=14)
        self.assertAlmostEqual(head['standardization']['scale'][0], 1.0, places=14)
        self.assertEqual(head['standardization']['scale'][1], 1.0)
        direct_weight = 10.0 / (2.0 + bert_gain.RIDGE_ALPHA)
        saving_weight = 7.0 / (2.0 + bert_gain.RIDGE_ALPHA)
        self.assertAlmostEqual(head['weights']['direct_ms'][0], direct_weight, places=13)
        self.assertAlmostEqual(head['weights']['saving_ms'][0], saving_weight, places=13)
        self.assertAlmostEqual(head['bias']['direct_ms'], 15.0, places=13)
        self.assertAlmostEqual(head['bias']['saving_ms'], 8.5, places=13)
        self.assertTrue(all(abs(value) < 1e-12
                            for value in head['weights']['direct_ms'][1:]))
        query = list(ZERO)
        query[0] = 3.0
        prediction = bert_gain.predict(
            head, bert_gain.feature_vector('cccc', '2B', 64, query))
        self.assertAlmostEqual(prediction['direct_ms'],
                               15.0 + 2.0 * direct_weight, places=12)
        self.assertAlmostEqual(prediction['saving_ms'],
                               8.5 + 2.0 * saving_weight, places=12)

    def test_fit_stops_on_numeric_overflow(self):
        first = list(ZERO)
        second = list(ZERO)
        first[0] = 1e308
        second[0] = -1e308
        rows = [
            make_row('t1', 'g1', 'train', 'aaaa', embedding=first,
                     direct_ms=10.0, mtp_ms=5.0),
            make_row('t2', 'g1', 'train', 'bbbb', embedding=second,
                     direct_ms=20.0, mtp_ms=8.0),
        ]
        with self.assertRaisesRegex(ValueError, '溢出'):
            bert_gain.fit(rows, ENCODER)


class DecideTests(unittest.TestCase):
    def test_decide_uses_larger_of_elapsed_and_calibrated_cost(self):
        head = constant_head(100.0, 10.0, 4.0, 1.0)
        prediction = {'direct_ms': 100.0, 'saving_ms': 10.0}
        self.assertEqual(bert_gain.decide(head, prediction, 3.0)['route'], 'mtp')
        self.assertEqual(bert_gain.decide(head, prediction, 3.0)['cost_ms'], 4.0)
        self.assertEqual(bert_gain.decide(head, prediction, 9.0)['route'], 'direct')
        self.assertEqual(bert_gain.decide(head, prediction, 9.0)['cost_ms'], 9.0)
        self.assertEqual(bert_gain.decide(head, prediction, 9.0)['reason'],
                         'saving_below_cost')
        self.assertEqual(bert_gain.decide(head, {'direct_ms': 0.0, 'saving_ms': 50.0},
                                          0.0)['reason'], 'direct_nonpositive')

    def test_margin_is_applied_as_strict_inequality(self):
        head = constant_head(100.0, 10.0, 4.0, 1.0)
        threshold = {'direct_ms': 100.0, 'saving_ms': 5.0}
        self.assertEqual(bert_gain.decide(head, threshold, 0.0)['route'], 'direct')
        above = {'direct_ms': 100.0, 'saving_ms': 5.1}
        self.assertEqual(bert_gain.decide(head, above, 0.0)['route'], 'mtp')


class MarginTests(unittest.TestCase):
    def test_select_margin_uses_dev_predictions_and_safety(self):
        head = constant_head(1000.0, 0.0, 1.0, 0.0)
        head['weights']['saving_ms'][0] = 1.0
        safe = list(ZERO)
        safe[0] = 20.0
        unsafe = list(ZERO)
        unsafe[0] = 10.0
        rows = [
            make_row('d1', 'g1', 'dev', 'aaaa', embedding=safe,
                     direct_ms=1000.0, mtp_ms=980.0, classifier_ms=1.0),
            make_row('d2', 'g2', 'dev', 'bbbb', embedding=unsafe,
                     direct_ms=1000.0, mtp_ms=999.0, classifier_ms=1.0),
        ]
        result = bert_gain.select_margin(head, rows)
        self.assertEqual(result['margin_ms'], 9.0)
        self.assertAlmostEqual(result['net_gain_ms'], 18.0, places=13)
        self.assertEqual(result['selected_mtp'], 1)
        self.assertEqual(result['unsafe'], 0)
        self.assertEqual(result['candidates'], 4)
        self.assertEqual(result['candidate_ms'], [0.0, 9.0, 19.0, 20.0])
        self.assertEqual(result['dev_rows'], 2)
        self.assertEqual(result['dev_quality_fail'], 0)

    def test_select_margin_falls_back_to_all_direct(self):
        head = constant_head(100.0, 10.0, 4.0, 0.0)
        rows = [make_row('d1', 'g1', 'dev', 'aaaa',
                         direct_ms=100.0, mtp_ms=99.0, classifier_ms=9.0)]
        result = bert_gain.select_margin(head, rows)
        self.assertEqual(result['selected_mtp'], 0)
        self.assertAlmostEqual(result['margin_ms'], 2.0, places=13)
        self.assertAlmostEqual(result['net_gain_ms'], -9.0, places=13)

    def test_quality_failed_dev_row_is_retained_and_mtp_is_unsafe(self):
        head = constant_head(1000.0, 0.0, 1.0, 0.0)
        head['weights']['saving_ms'][0] = 1.0
        good = list(ZERO)
        good[0] = 20.0
        bad = list(ZERO)
        bad[0] = 30.0
        rows = [
            make_row('d1', 'g1', 'dev', 'aaaa', embedding=good,
                     direct_ms=1000.0, mtp_ms=980.0, classifier_ms=1.0),
            make_row('d2', 'g2', 'dev', 'bbbb', embedding=bad,
                     direct_ms=1000.0, mtp_ms=970.0, classifier_ms=1.0,
                     mtp_quality=False),
        ]
        result = bert_gain.select_margin(head, rows)
        self.assertEqual(result['dev_rows'], 2)
        self.assertEqual(result['dev_quality_fail'], 1)
        self.assertEqual(result['selected_mtp'], 0)
        self.assertEqual(result['unsafe'], 0)


class EvaluateTests(unittest.TestCase):
    def test_evaluate_deducts_classifier_cost_on_both_routes(self):
        head = constant_head(100.0, 10.0, 4.0, 1.0)
        rows = [
            make_row('t1', 'g1', 'test', 'aaaa',
                     direct_ms=100.0, mtp_ms=80.0, classifier_ms=3.0),
            make_row('t2', 'g2', 'test', 'bbbb',
                     direct_ms=90.0, mtp_ms=50.0, classifier_ms=9.0),
        ]
        result = bert_gain.evaluate(head, rows, expected_pairs(rows))
        self.assertEqual(result['planned'], 2)
        self.assertEqual(result['evaluated'], 2)
        self.assertTrue(result['complete'])
        self.assertEqual(result['pairs'], 2)
        self.assertEqual(result['quality_fail'], 0)
        self.assertEqual(result['selected_mtp'], 1)
        self.assertEqual(result['selected_direct'], 1)
        self.assertAlmostEqual(result['classifier_cost_ms'], 13.0, places=13)
        self.assertAlmostEqual(result['all_direct_ms'], 190.0, places=13)
        self.assertAlmostEqual(result['routed_ms'], 183.0, places=13)
        self.assertAlmostEqual(result['net_gain_ms'], 7.0, places=13)
        self.assertAlmostEqual(result['useful_net_gain_ms'], 7.0, places=13)
        self.assertTrue(result['recommends_adopt'])

    def test_failed_mtp_keeps_actual_time_and_does_not_claim_gain(self):
        head = constant_head(100.0, 10.0, 1.0, 0.0)
        rows = [make_row('t1', 'g1', 'test', 'aaaa',
                         direct_ms=100.0, mtp_ms=1.0, classifier_ms=1.0,
                         mtp_quality=False)]
        result = bert_gain.evaluate(head, rows, expected_pairs(rows))
        self.assertEqual(result['selected_mtp'], 1)
        self.assertEqual(result['mtp_error_selected'], 1)
        self.assertEqual(result['quality_fail'], 1)
        self.assertEqual(result['unsafe_selections'], 1)
        self.assertAlmostEqual(result['routed_ms'], 2.0, places=13)
        self.assertAlmostEqual(result['net_gain_ms'], 98.0, places=13)
        self.assertAlmostEqual(result['useful_net_gain_ms'], -1.0, places=13)
        self.assertFalse(result['recommends_adopt'])
        self.assertIn('quality_fail', result['reasons'])
        self.assertIn('useful_net_gain_not_positive', result['reasons'])

    def test_failed_direct_quality_keeps_mtp_time_and_does_not_claim_gain(self):
        head = constant_head(100.0, 10.0, 1.0, 0.0)
        rows = [make_row('t1', 'g1', 'test', 'aaaa',
                         direct_ms=100.0, mtp_ms=1.0, classifier_ms=1.0,
                         direct_quality=False)]
        result = bert_gain.evaluate(head, rows, expected_pairs(rows))
        self.assertEqual(result['selected_mtp'], 1)
        self.assertEqual(result['mtp_error_selected'], 0)
        self.assertEqual(result['direct_quality_fail'], 1)
        self.assertEqual(result['quality_fail'], 1)
        self.assertEqual(result['unsafe_selections'], 1)
        self.assertAlmostEqual(result['routed_ms'], 2.0, places=13)
        self.assertAlmostEqual(result['net_gain_ms'], 98.0, places=13)
        self.assertAlmostEqual(result['useful_net_gain_ms'], -1.0, places=13)
        self.assertFalse(result['recommends_adopt'])
        self.assertIn('quality_fail', result['reasons'])
        self.assertIn('useful_net_gain_not_positive', result['reasons'])

    def test_missing_pair_is_incomplete_and_cannot_adopt(self):
        head = constant_head(100.0, 10.0, 1.0, 0.0)
        rows = [make_row('t1', 'g1', 'test', 'aaaa',
                         direct_ms=100.0, mtp_ms=70.0, classifier_ms=1.0)]
        expected = expected_pairs(rows)
        expected['t2'] = {'group': 'g2', 'split': 'test', 'text': 'bbbb',
                          'model': '2B', 'output_tokens': 64}
        result = bert_gain.evaluate(head, rows, expected)
        self.assertEqual(result['planned'], 2)
        self.assertEqual(result['evaluated'], 1)
        self.assertFalse(result['complete'])
        self.assertEqual(result['missing'], ['t2'])
        self.assertIn('incomplete_coverage', result['reasons'])
        self.assertFalse(result['recommends_adopt'])

    def test_extra_row_is_incomplete_and_cannot_adopt(self):
        head = constant_head(100.0, 10.0, 1.0, 0.0)
        first = make_row('t1', 'g1', 'test', 'aaaa',
                         direct_ms=100.0, mtp_ms=70.0, classifier_ms=1.0)
        second = make_row('t2', 'g2', 'test', 'bbbb',
                          direct_ms=100.0, mtp_ms=70.0, classifier_ms=1.0)
        result = bert_gain.evaluate(head, [first, second], expected_pairs([first]))
        self.assertFalse(result['complete'])
        self.assertEqual(result['extra'], ['t2'])
        self.assertIn('incomplete_coverage', result['reasons'])
        self.assertFalse(result['recommends_adopt'])

    def test_empty_rows_cannot_recommend_adoption(self):
        result = bert_gain.evaluate(constant_head(100.0, 10.0, 4.0, 1.0), [])
        self.assertEqual(result['planned'], 0)
        self.assertFalse(result['complete'])
        self.assertIn('no_frozen_plan', result['reasons'])
        self.assertFalse(result['recommends_adopt'])

    def test_evaluate_stops_on_numeric_overflow(self):
        head = constant_head(100.0, 10.0, 1.0, 0.0)
        rows = [
            make_row('t1', 'g1', 'test', 'aaaa', direct_ms=1e308, mtp_ms=1.0),
            make_row('t2', 'g2', 'test', 'bbbb', direct_ms=1e308, mtp_ms=1.0),
        ]
        with self.assertRaisesRegex(ValueError, '溢出'):
            bert_gain.evaluate(head, rows, expected_pairs(rows))


class PredictionMetricTests(unittest.TestCase):
    def test_constant_target_r2_is_none(self):
        head = constant_head(100.0, 10.0, 0.0, 0.0)
        rows = [
            make_row('d1', 'g1', 'dev', 'aaaa', direct_ms=100.0, mtp_ms=90.0),
            make_row('d2', 'g2', 'dev', 'bbbb', direct_ms=100.0, mtp_ms=90.0),
        ]
        metrics = bert_gain.prediction_metrics(head, rows)
        self.assertIsNone(metrics['outputs']['direct_ms']['r2'])
        self.assertIsNone(metrics['outputs']['saving_ms']['r2'])

    def test_variable_target_r2_is_computed(self):
        head = constant_head(0.0, 0.0, 0.0, 0.0)
        head['weights']['direct_ms'][0] = 1.0
        first = list(ZERO)
        first[0] = 1.0
        second = list(ZERO)
        second[0] = 2.0
        rows = [
            make_row('d1', 'g1', 'dev', 'aaaa', embedding=first,
                     direct_ms=1.0, mtp_ms=0.5),
            make_row('d2', 'g2', 'dev', 'bbbb', embedding=second,
                     direct_ms=2.0, mtp_ms=1.0),
        ]
        metrics = bert_gain.prediction_metrics(head, rows)
        self.assertAlmostEqual(metrics['outputs']['direct_ms']['r2'], 1.0, places=13)
        self.assertAlmostEqual(metrics['outputs']['direct_ms']['mae_ms'], 0.0, places=13)


class RowTests(unittest.TestCase):
    def test_group_and_text_cannot_cross_splits(self):
        first = make_row('a', 'shared', 'train', '文本甲')
        second = make_row('b', 'shared', 'test', '文本乙')
        with self.assertRaisesRegex(ValueError, 'group'):
            bert_gain.validate_rows([first, second])
        third = make_row('c', 'other-one', 'train', '相同文本')
        fourth = make_row('d', 'other-two', 'test', ' 相同文本 ')
        with self.assertRaisesRegex(ValueError, 'text'):
            bert_gain.validate_rows([third, fourth])
        fifth = make_row('e', 'other-three', 'train', 'ＡＢＣ')
        sixth = make_row('f', 'other-four', 'test', 'ABC')
        with self.assertRaisesRegex(ValueError, 'text'):
            bert_gain.validate_rows([fifth, sixth])

    def test_same_text_can_repeat_for_models_in_one_split(self):
        first = make_row('a', 'g1', 'train', '相同文本', model='2B')
        second = make_row('b', 'g2', 'train', '相同文本', model='4B')
        self.assertEqual(bert_gain.validate_rows([first, second]), [first, second])

    def test_same_text_and_model_cannot_repeat_in_one_split(self):
        first = make_row('a', 'g1', 'train', '相同文本', model='2B')
        second = make_row('b', 'g2', 'train', ' 相同文本 ', model='2B')
        with self.assertRaisesRegex(ValueError, '重复'):
            bert_gain.validate_rows([first, second])

    def test_rows_reject_nonfinite_measurements_and_bad_fields(self):
        row = make_row('a', 'g1', 'train', '请求')
        broken = copy.deepcopy(row)
        broken['direct_ms'] = math.inf
        with self.assertRaisesRegex(ValueError, 'direct_ms'):
            bert_gain.validate_rows([broken])
        broken = copy.deepcopy(row)
        broken['mtp_quality'] = 1
        with self.assertRaisesRegex(ValueError, 'mtp_quality'):
            bert_gain.validate_rows([broken])
        broken = copy.deepcopy(row)
        broken['embedding'][0] = math.nan
        with self.assertRaisesRegex(ValueError, 'embedding'):
            bert_gain.validate_rows([broken])

    def test_rows_reject_bad_request_values_at_the_data_entry(self):
        row = make_row('a', 'g1', 'train', '请求')
        cases = (('text', '', 'text'), ('model', '7B', 'model'),
                 ('output_tokens', True, 'output_tokens'),
                 ('embedding', [0.0] * (bert_gain.EMBEDDING_SIZE - 1),
                  'embedding'))
        for key, value, message in cases:
            broken = copy.deepcopy(row)
            broken[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, message):
                bert_gain.validate_rows([broken])


class HeadTests(unittest.TestCase):
    def test_load_head_round_trip_and_single_check_rejections(self):
        head = constant_head(100.0, 10.0, 4.0, 1.0)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'head.json'
            path.write_text(json.dumps(head), encoding='utf-8')
            self.assertEqual(bert_gain.load_head(path), head)
            cases = []
            bad = copy.deepcopy(head)
            bad['weights']['direct_ms'][0] = math.nan
            cases.append((bad, '有限数'))
            bad = copy.deepcopy(head)
            bad['bias']['saving_ms'] = math.inf
            cases.append((bad, '有限数'))
            bad = copy.deepcopy(head)
            bad['standardization']['scale'][0] = 0.0
            cases.append((bad, '必须大于'))
            bad = copy.deepcopy(head)
            bad['features']['dimensions'] = bert_gain.DIMENSIONS - 1
            cases.append((bad, 'dimensions'))
            bad = copy.deepcopy(head)
            bad['format'] = True
            cases.append((bad, 'format'))
            bad = copy.deepcopy(head)
            bad['ridge'] = 1.0
            cases.append((bad, 'ridge'))
            bad = copy.deepcopy(head)
            bad['encoder']['sha256'] = 'bad'
            cases.append((bad, 'sha256'))
            bad = copy.deepcopy(head)
            del bad['margin_ms']
            cases.append((bad, '字段集合'))
            bad = copy.deepcopy(head)
            del bad['adopted']
            cases.append((bad, '字段集合'))
            bad = copy.deepcopy(head)
            bad['adopted'] = 0
            cases.append((bad, 'adopted'))
            for bad, message in cases:
                path.write_text(json.dumps(bad), encoding='utf-8')
                with self.assertRaisesRegex(ValueError, message):
                    bert_gain.load_head(path)


class RuntimeTests(unittest.TestCase):
    def test_import_does_not_load_numpy(self):
        source = "import sys, bert_gain; print('numpy' in sys.modules)"
        result = subprocess.run(
            [sys.executable, '-c', source],
            cwd=Path(bert_gain.__file__).resolve().parent,
            capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), 'False')


class TrainTests(unittest.TestCase):
    def write_rows(self, path, rows):
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows) + '\n',
                        encoding='utf-8')

    def base_rows(self):
        embedding = list(ZERO)
        embedding[0] = 2.0
        return [
            make_row('t1', 'gt1', 'train', '训练一', embedding=embedding,
                     direct_ms=100.0, mtp_ms=80.0, classifier_ms=5.0),
            make_row('t2', 'gt2', 'train', '训练二', embedding=ZERO,
                     direct_ms=120.0, mtp_ms=90.0, classifier_ms=6.0),
            make_row('d1', 'gd1', 'dev', '开发一', embedding=embedding,
                     direct_ms=110.0, mtp_ms=85.0, classifier_ms=5.0),
            make_row('d2', 'gd2', 'dev', '开发二',
                     direct_ms=95.0, mtp_ms=60.0, classifier_ms=3.0),
        ]

    def test_train_writes_candidate_but_not_adoptable_head_on_test_failure(self):
        rows = self.base_rows() + [
            make_row('e1', 'ge1', 'test', '测试一', embedding=list(ZERO),
                     direct_ms=100.0, mtp_ms=70.0, classifier_ms=4.0),
            make_row('e2', 'ge2', 'test', '测试二',
                     direct_ms=80.0, mtp_ms=60.0, classifier_ms=4.0),
            make_row('e3', 'ge3', 'test', '测试三',
                     direct_ms=70.0, mtp_ms=1.0, classifier_ms=4.0,
                     mtp_quality=False),
        ]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'rows.jsonl'
            output = Path(folder) / 'run'
            self.write_rows(source, rows)
            arguments = train_arguments(source, output, folder, rows)
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bert_gain.main(arguments), 2)
            self.assertTrue((output / bert_gain.CANDIDATE_FILE).is_file())
            self.assertFalse((output / bert_gain.HEAD_FILE).exists())
            candidate = bert_gain.load_head(output / bert_gain.CANDIDATE_FILE)
            self.assertFalse(candidate['adopted'])
            report = json.loads((output / bert_gain.REPORT_FILE).read_text(encoding='utf-8'))
            self.assertEqual(candidate['margin_ms'], report['margin']['margin_ms'])
            self.assertEqual(candidate['encoder']['sha256'], ENCODER_SHA)
            self.assertAlmostEqual(candidate['classifier_ms'], 5.0, places=13)
            self.assertEqual(report['rows'], 7)
            self.assertEqual(report['splits'], {'train': 2, 'dev': 2, 'test': 3})
            self.assertEqual(report['fit_rows'], 2)
            self.assertEqual(report['dev_qualified'], 2)
            self.assertTrue(report['coverage']['complete'])
            self.assertNotIn('test_used_for_selection', report)
            self.assertTrue(report['evaluations']['train']['in_sample'])
            self.assertFalse(report['evaluations']['dev']['in_sample'])
            self.assertFalse(report['evaluations']['test']['in_sample'])
            self.assertEqual(report['evaluations']['test']['planned'], 3)
            self.assertEqual(report['evaluations']['test']['quality_fail'], 1)
            self.assertEqual(report['evaluations']['test']['mtp_error_selected'], 1)
            self.assertIn('heldout', report)
            self.assertIn('dev', report['heldout'])
            self.assertIn('test', report['heldout'])
            self.assertFalse(report['recommendation']['adopt'])
            self.assertIn('quality_fail', report['recommendation']['reasons'])
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bert_gain.main(arguments), 2)

    def test_complete_independent_test_adopts(self):
        rows = self.base_rows() + [
            make_row('e1', 'ge1', 'test', '测试一', embedding=list(ZERO),
                     direct_ms=100.0, mtp_ms=70.0, classifier_ms=4.0),
            make_row('e2', 'ge2', 'test', '测试二',
                     direct_ms=80.0, mtp_ms=60.0, classifier_ms=4.0),
        ]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'rows.jsonl'
            output = Path(folder) / 'run'
            self.write_rows(source, rows)
            arguments = train_arguments(source, output, folder, rows)
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bert_gain.main(arguments), 0)
            candidate = bert_gain.load_head(output / bert_gain.CANDIDATE_FILE)
            adopted = bert_gain.load_head(output / bert_gain.HEAD_FILE)
            self.assertFalse(candidate['adopted'])
            self.assertTrue(adopted['adopted'])
            report = json.loads((output / bert_gain.REPORT_FILE).read_text(encoding='utf-8'))
            self.assertTrue(report['recommendation']['adopt'])
            self.assertTrue(report['collection']['collection_ok'])

    def test_missing_row_cannot_adopt_even_without_heldout_quality_failure(self):
        rows = self.base_rows() + [
            make_row('e1', 'ge1', 'test', '测试一',
                     direct_ms=100.0, mtp_ms=70.0, classifier_ms=4.0),
            make_row('e2', 'ge2', 'test', '测试二',
                     direct_ms=80.0, mtp_ms=60.0, classifier_ms=4.0),
        ]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'rows.jsonl'
            output = Path(folder) / 'run'
            present = [row for row in rows if row['id'] != 'e2']
            self.write_rows(source, present)
            arguments = train_arguments(source, output, folder, rows)
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bert_gain.main(arguments), 2)
            self.assertFalse((output / bert_gain.HEAD_FILE).exists())
            self.assertTrue((output / bert_gain.CANDIDATE_FILE).is_file())
            report = json.loads((output / bert_gain.REPORT_FILE).read_text(encoding='utf-8'))
            self.assertFalse(report['coverage']['complete'])
            self.assertEqual(report['coverage']['missing'], ['e2'])
            self.assertFalse(report['recommendation']['adopt'])
            self.assertIn('incomplete_coverage', report['recommendation']['reasons'])

    def test_no_frozen_plan_is_exploration_only(self):
        rows = self.base_rows() + [
            make_row('e1', 'ge1', 'test', '测试一',
                     direct_ms=100.0, mtp_ms=70.0, classifier_ms=4.0),
        ]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'rows.jsonl'
            output = Path(folder) / 'run'
            self.write_rows(source, rows)
            arguments = ['--rows', str(source), '--output', str(output),
                         '--encoder-head',
                         str(write_encoder(Path(folder) / 'encoder.bin'))]
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bert_gain.main(arguments), 2)
            self.assertFalse((output / bert_gain.HEAD_FILE).exists())
            self.assertTrue((output / bert_gain.CANDIDATE_FILE).is_file())
            report = json.loads((output / bert_gain.REPORT_FILE).read_text(encoding='utf-8'))
            self.assertFalse(report['coverage']['complete'])
            self.assertFalse(report['recommendation']['adopt'])
            self.assertIn('no_frozen_plan', report['recommendation']['reasons'])

    def test_bare_expectation_collection_cannot_enable_adoption(self):
        rows = self.base_rows() + [
            make_row('e1', 'ge1', 'test', '测试一',
                     direct_ms=100.0, mtp_ms=70.0, classifier_ms=4.0),
            make_row('e2', 'ge2', 'test', '测试二',
                     direct_ms=80.0, mtp_ms=60.0, classifier_ms=4.0),
        ]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'rows.jsonl'
            output = Path(folder) / 'run'
            encoder = write_encoder(Path(folder) / 'encoder.bin')
            self.write_rows(source, rows)
            for expectations in ({row['id']: {} for row in rows},
                                 {row['id'] for row in rows}):
                with self.subTest(expectations=type(expectations).__name__), \
                        self.assertRaisesRegex(ValueError, 'load_expectations'):
                    bert_gain.train(source, output, encoder,
                                    expectations=expectations)
            self.assertFalse(output.exists())

    def test_report_without_split_counts_uses_plan(self):
        rows = self.base_rows() + [
            make_row('e1', 'ge1', 'test', '测试一',
                     direct_ms=100.0, mtp_ms=70.0, classifier_ms=4.0),
            make_row('e2', 'ge2', 'test', '测试二',
                     direct_ms=80.0, mtp_ms=60.0, classifier_ms=4.0),
        ]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'rows.jsonl'
            output = Path(folder) / 'run'
            self.write_rows(source, rows)
            plan = write_plan(Path(folder) / 'plan.jsonl', rows)
            report_path = write_report(Path(folder) / 'report.json', rows,
                                       split_pairs=False)
            arguments = ['--rows', str(source), '--output', str(output),
                         '--encoder-head',
                         str(write_encoder(Path(folder) / 'encoder.bin')),
                         '--plan', str(plan), '--collection-report', str(report_path)]
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bert_gain.main(arguments), 0)
            self.assertTrue((output / bert_gain.HEAD_FILE).is_file())

    def test_batch_failure_cannot_adopt(self):
        rows = self.base_rows() + [
            make_row('e1', 'ge1', 'test', '测试一',
                     direct_ms=100.0, mtp_ms=70.0, classifier_ms=4.0),
            make_row('e2', 'ge2', 'test', '测试二',
                     direct_ms=80.0, mtp_ms=60.0, classifier_ms=4.0),
        ]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'rows.jsonl'
            output = Path(folder) / 'run'
            self.write_rows(source, rows)
            plan = write_plan(Path(folder) / 'plan.jsonl', rows)
            report_path = write_report(Path(folder) / 'report.json', rows,
                                       batch_success=False)
            arguments = ['--rows', str(source), '--output', str(output),
                         '--encoder-head',
                         str(write_encoder(Path(folder) / 'encoder.bin')),
                         '--plan', str(plan), '--collection-report', str(report_path)]
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bert_gain.main(arguments), 2)
            self.assertFalse((output / bert_gain.HEAD_FILE).exists())
            report = json.loads((output / bert_gain.REPORT_FILE).read_text(encoding='utf-8'))
            self.assertFalse(report['recommendation']['adopt'])
            self.assertIn('collection_not_successful',
                          report['recommendation']['reasons'])

    def test_report_pair_count_mismatch_stops_before_output(self):
        rows = self.base_rows() + [
            make_row('e1', 'ge1', 'test', '测试一',
                     direct_ms=100.0, mtp_ms=70.0, classifier_ms=4.0),
        ]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'rows.jsonl'
            output = Path(folder) / 'run'
            self.write_rows(source, rows)
            plan = write_plan(Path(folder) / 'plan.jsonl', rows)
            report_path = write_report(Path(folder) / 'report.json', rows,
                                       pairs_planned=len(rows) + 1)
            arguments = ['--rows', str(source), '--output', str(output),
                         '--encoder-head',
                         str(write_encoder(Path(folder) / 'encoder.bin')),
                         '--plan', str(plan), '--collection-report', str(report_path)]
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bert_gain.main(arguments), 2)
            self.assertFalse(output.exists())

    def test_plan_and_report_must_be_given_together(self):
        rows = self.base_rows()
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'rows.jsonl'
            output = Path(folder) / 'run'
            self.write_rows(source, rows)
            arguments = ['--rows', str(source), '--output', str(output),
                         '--encoder-head',
                         str(write_encoder(Path(folder) / 'encoder.bin')),
                         '--plan', str(write_plan(Path(folder) / 'plan.jsonl', rows))]
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bert_gain.main(arguments), 2)
            self.assertFalse(output.exists())

    def test_classifier_calibration_includes_all_train_and_dev_rows(self):
        rows = [
            make_row('t1', 'gt1', 'train', '训练一', classifier_ms=5.0),
            make_row('t2', 'gt2', 'train', '训练二', classifier_ms=6.0),
            make_row('d1', 'gd1', 'dev', '开发一', classifier_ms=100.0,
                     mtp_quality=False),
            make_row('e1', 'ge1', 'test', '测试一', classifier_ms=1.0),
        ]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'rows.jsonl'
            output = Path(folder) / 'run'
            self.write_rows(source, rows)
            arguments = train_arguments(source, output, folder, rows)
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                bert_gain.main(arguments)
            candidate = bert_gain.load_head(output / bert_gain.CANDIDATE_FILE)
            report = json.loads((output / bert_gain.REPORT_FILE).read_text(encoding='utf-8'))
            self.assertAlmostEqual(candidate['classifier_ms'], 6.0, places=13)
            self.assertEqual(report['classifier_calibration']['rows'], 3)
            self.assertEqual(report['margin']['dev_rows'], 1)
            self.assertEqual(report['margin']['dev_quality_fail'], 1)

    def test_test_rows_do_not_change_candidate_head_or_margin(self):
        embedding = list(ZERO)
        embedding[0] = 2.0
        common = [
            make_row('t1', 'gt1', 'train', '训练一', embedding=embedding,
                     direct_ms=100.0, mtp_ms=80.0, classifier_ms=5.0),
            make_row('t2', 'gt2', 'train', '训练二', embedding=ZERO,
                     direct_ms=120.0, mtp_ms=90.0, classifier_ms=6.0),
            make_row('d1', 'gd1', 'dev', '开发一', embedding=embedding,
                     direct_ms=110.0, mtp_ms=85.0, classifier_ms=5.0),
            make_row('d2', 'gd2', 'dev', '开发二',
                     direct_ms=95.0, mtp_ms=60.0, classifier_ms=3.0),
        ]
        first_test = [
            make_row('e1', 'ge1', 'test', '测试一', embedding=embedding,
                     direct_ms=100.0, mtp_ms=70.0, classifier_ms=4.0),
            make_row('e2', 'ge2', 'test', '测试二',
                     direct_ms=80.0, mtp_ms=60.0, classifier_ms=4.0),
        ]
        second_test = [
            make_row('e1', 'ge1', 'test', '测试一', embedding=embedding,
                     direct_ms=900.0, mtp_ms=10.0, classifier_ms=4.0),
            make_row('e2', 'ge2', 'test', '测试二',
                     direct_ms=20.0, mtp_ms=19.0, classifier_ms=4.0),
            make_row('e3', 'ge3', 'test', '测试三',
                     direct_ms=50.0, mtp_ms=40.0, classifier_ms=4.0),
        ]
        with tempfile.TemporaryDirectory() as folder:
            heads = []
            reports = []
            for name, test_rows in (('first', first_test), ('second', second_test)):
                rows = common + test_rows
                source = Path(folder) / f'{name}.jsonl'
                output = Path(folder) / name
                self.write_rows(source, rows)
                arguments = train_arguments(source, output, folder, rows)
                with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                    bert_gain.main(arguments)
                heads.append(bert_gain.load_head(output / bert_gain.CANDIDATE_FILE))
                reports.append(json.loads(
                    (output / bert_gain.REPORT_FILE).read_text(encoding='utf-8')))
            self.assertEqual(heads[0], heads[1])
            self.assertEqual(reports[0]['margin'], reports[1]['margin'])
            self.assertNotEqual(reports[0]['evaluations']['test']['net_gain_ms'],
                                reports[1]['evaluations']['test']['net_gain_ms'])

    def test_train_rejects_missing_dev_before_output(self):
        rows = [
            make_row('t1', 'gt1', 'train', '训练一'),
            make_row('e1', 'ge1', 'test', '测试一'),
        ]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'rows.jsonl'
            output = Path(folder) / 'run'
            self.write_rows(source, rows)
            arguments = train_arguments(source, output, folder, rows)
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bert_gain.main(arguments), 2)
            self.assertFalse(output.exists())

    def test_train_rejects_missing_train_qualified_before_output(self):
        rows = [
            make_row('t1', 'gt1', 'train', '训练一', direct_quality=False),
            make_row('d1', 'gd1', 'dev', '开发一'),
        ]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'rows.jsonl'
            output = Path(folder) / 'run'
            self.write_rows(source, rows)
            arguments = train_arguments(source, output, folder, rows)
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bert_gain.main(arguments), 2)
            self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()

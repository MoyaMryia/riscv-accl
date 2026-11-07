"""核对收益运行时的头绑定、单次预测和选路算术。"""
import hashlib
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import bert_common
import bert_gain
import gain_runtime


def encoder_head(hidden_size=256):
    """生成 v1 编码器头；权重只使用前两维。"""
    weights = []
    for index in range(len(bert_common.LABELS)):
        row = [0.0] * hidden_size
        if index < 2:
            row[index] = 1.0
        weights.append(row)
    return {
        'format': 1,
        'labels': list(bert_common.LABELS),
        'max_tokens': bert_common.DEFAULTS['max_tokens'],
        'hidden_size': hidden_size,
        'vocab_size': 256,
        'cls_token_id': 101,
        'sep_token_id': 102,
        'pad_token_id': 0,
        'weights': weights,
        'bias': [0.0] * len(bert_common.LABELS),
        'min_score': bert_common.DEFAULT_MIN_SCORE,
    }


def gain_head(digest, classifier_ms=20.0, margin_ms=5.0, adopted=False):
    """生成 256 维收益头，权重与偏置用于独立手算。"""
    direct = [0.0] * bert_gain.DIMENSIONS
    direct[bert_gain.EMBEDDING_SIZE + 3] = 2.0
    saving = [0.0] * bert_gain.DIMENSIONS
    saving[bert_gain.EMBEDDING_SIZE] = 1.0
    saving[bert_gain.EMBEDDING_SIZE + 4] = 30.0
    return {
        'format': bert_gain.FORMAT,
        'kind': bert_gain.KIND,
        'name': 'gain-test-v1',
        'encoder': {'name': 'bert-router-v1', 'hidden_size': 256, 'sha256': digest},
        'features': bert_gain.feature_metadata(),
        'standardization': {'mean': [0.0] * bert_gain.DIMENSIONS,
                            'scale': [1.0] * bert_gain.DIMENSIONS},
        'weights': {'direct_ms': direct, 'saving_ms': saving},
        'bias': {'direct_ms': 100.0, 'saving_ms': 0.0},
        'ridge': bert_gain.RIDGE_ALPHA,
        'classifier_ms': classifier_ms,
        'margin_ms': margin_ms,
        'training': {'rows': 1},
        'adopted': adopted,
    }


class GainRuntimeTests(unittest.TestCase):
    def write_inputs(self, directory, hidden_size=256, adopted=True,
                     digest=None, name='head.json'):
        """写入编码器头和收益头，返回收益头路径和编码器头路径。"""
        encoder = Path(directory) / 'bert-head.json'
        encoder.write_text(json.dumps(encoder_head(hidden_size)))
        actual = hashlib.sha256(encoder.read_bytes()).hexdigest()
        path = Path(directory) / name
        path.write_text(json.dumps(
            gain_head(digest if digest is not None else actual, adopted=adopted)))
        return path, encoder

    def test_one_prediction_returns_intent_and_hand_computed_gain(self):
        with tempfile.TemporaryDirectory() as folder:
            path, encoder = self.write_inputs(folder)
            client = gain_runtime.Client(path, encoder, 'http://127.0.0.1:18120', 2, '2B')
            with mock.patch.object(client, 'post', side_effect=[
                    {'tokens': [3, 4, 5]},
                    {'data': [{'embedding': [2.0] + [0.0] * 255}]}]) as fetch:
                result = client.predict('abc', 7)
                self.assertEqual(fetch.call_count, 2)
                self.assertEqual(fetch.call_args.args[1],
                                 {'input': [101, 3, 4, 5, 102], 'embd_normalize': -1})
            self.assertEqual(result['category'], 'code')
            expected = math.exp(2.0) / (math.exp(2.0) + 3.0)
            self.assertAlmostEqual(result['score'], expected, places=14)
            # direct_ms = 100 + 2 * 7; saving_ms = 1 * 3 + 30 * 0
            self.assertEqual(result['direct_ms'], 114.0)
            self.assertEqual(result['saving_ms'], 3.0)
            self.assertEqual(result['selected_token_ids'], [101, 3, 4, 5, 102])

    def test_route_crosses_threshold_and_elapsed_time_changes_route(self):
        with tempfile.TemporaryDirectory() as folder:
            path, encoder = self.write_inputs(folder)
            client = gain_runtime.Client(path, encoder, 'http://127.0.0.1:18120', 2, '2B')
            # cost = max(elapsed, 20), margin = 5, saving = len(text)
            for length, elapsed, route in ((25, 5.0, 'direct'), (26, 5.0, 'prefix'),
                                           (26, 21.0, 'direct')):
                prediction = {'direct_ms': 114.0, 'saving_ms': float(length)}
                decision = client.decide(prediction, elapsed)
                self.assertEqual(decision['route'], route)
                self.assertEqual(decision['margin_ms'], 5.0)
                self.assertEqual(decision['cost_ms'], max(elapsed, 20.0))
        with tempfile.TemporaryDirectory() as folder:
            path, encoder = self.write_inputs(folder)
            client = gain_runtime.Client(path, encoder, 'http://127.0.0.1:18120', 2, '4B')
            prediction = {'direct_ms': 114.0, 'saving_ms': 33.0}
            self.assertEqual(client.decide(prediction, 5.0)['route'], 'prefix')
            self.assertEqual(client.decide(prediction, 50.0)['route'], 'direct')

    def test_encoder_digest_and_hidden_size_are_checked_at_startup(self):
        with tempfile.TemporaryDirectory() as folder:
            path, encoder = self.write_inputs(folder, digest='0' * 64)
            with self.assertRaisesRegex(ValueError, 'digest'):
                gain_runtime.Client(path, encoder, 'http://127.0.0.1:18120', 2, '2B')
        with tempfile.TemporaryDirectory() as folder:
            path, encoder = self.write_inputs(folder, hidden_size=2)
            with self.assertRaisesRegex(ValueError, 'hidden size'):
                gain_runtime.Client(path, encoder, 'http://127.0.0.1:18120', 2, '2B')

    def test_candidate_marker_needs_explicit_experiment_flag(self):
        with tempfile.TemporaryDirectory() as folder:
            path, encoder = self.write_inputs(folder, adopted=False,
                                              name='gain-head.json')
            with self.assertRaisesRegex(ValueError, 'candidate'):
                gain_runtime.Client(path, encoder, 'http://127.0.0.1:18120', 2, '2B')
            client = gain_runtime.Client(path, encoder, 'http://127.0.0.1:18120', 2, '2B',
                                         experimental=True)
            self.assertTrue(client.candidate)
            self.assertEqual(client.name, 'gain-test-v1')
        with tempfile.TemporaryDirectory() as folder:
            path, encoder = self.write_inputs(folder, adopted=True,
                                              name='candidate-head.json')
            client = gain_runtime.Client(path, encoder, 'http://127.0.0.1:18120', 2, '2B')
            self.assertFalse(client.candidate)
        with tempfile.TemporaryDirectory() as folder:
            path, encoder = self.write_inputs(folder, adopted=True,
                                              name='any-name.json')
            client = gain_runtime.Client(path, encoder, 'http://127.0.0.1:18120', 2, '2B')
            self.assertFalse(client.candidate)

    def test_missing_adopted_marker_and_bad_model_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            encoder = Path(folder) / 'bert-head.json'
            encoder.write_text(json.dumps(encoder_head()))
            digest = hashlib.sha256(encoder.read_bytes()).hexdigest()
            raw = gain_head(digest)
            del raw['adopted']
            path = Path(folder) / 'gain-head.json'
            path.write_text(json.dumps(raw))
            with self.assertRaisesRegex(ValueError, '字段集合'):
                gain_runtime.Client(path, encoder, 'http://127.0.0.1:18120', 2, '2B')
            path, encoder = self.write_inputs(folder, adopted=True)
            with self.assertRaisesRegex(ValueError, '2B or 4B'):
                gain_runtime.Client(path, encoder, 'http://127.0.0.1:18120', 2, '8B')


if __name__ == '__main__':
    unittest.main()

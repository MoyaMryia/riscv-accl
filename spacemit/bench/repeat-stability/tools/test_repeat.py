"""重复批次控制器测试：注入失败、验证隔离与门禁。

测试不启动服务器，也不访问板端。
"""
import ast
import json
from pathlib import Path
import tempfile
import unittest

import repeat

def repository_root():
    """从本文件向上寻找 Git 根目录。副本放在仓库外时返回 None。"""
    for parent in Path(__file__).resolve().parents:
        if (parent / '.git').exists():
            return parent
    return None


ROOT = repository_root()
FROZEN_TOOLS = (ROOT / 'spacemit/reports/raw/k1-ultralong-20261016-r1/board/'
    'k1-ultralong-20261014-r1/tools') if ROOT else Path('/nonexistent')


class Handler:
    """记录调用顺序；指定标签抛出指定异常。"""

    def __init__(self, failures):
        self.failures = failures
        self.ran = []

    def __call__(self, job, folder):
        label = repeat.label_for(job)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'output.partial').write_text('partial output\n', encoding='utf-8')
        if label in self.failures:
            raise self.failures[label]
        self.ran.append(label)
        (folder / 'result.json').write_text(json.dumps(dict(job, status='pass')), encoding='utf-8')


PLAN = [dict(model='2B', input_tokens=8192, repeat=1),
    dict(model='2B', input_tokens=8192, repeat=2),
    dict(model='4B', input_tokens=8192, repeat=1),
    dict(model='4B', input_tokens=8192, repeat=2),
    dict(model='2B', input_tokens=16384, repeat=2),
    dict(model='4B', input_tokens=16384, repeat=2)]

FAILURES = {
    '2B-p8192-r1': RuntimeError('output truncated'),
    '4B-p8192-r1': TimeoutError('request timed out'),
    '2B-p16384-r2': RuntimeError('worker crashed'),
    '4B-p16384-r2': RuntimeError('decode history differs'),
}


class BatchTests(unittest.TestCase):
    def run_batch(self, failures):
        root = Path(self.tmp.name) / 'results'
        batch = repeat.Batch(PLAN, root)
        handler = Handler(failures)
        status = batch.run(handler)
        return root, batch.summary, status, handler

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_injected_failures_keep_the_next_request_running(self):
        root, summary, status, handler = self.run_batch(FAILURES)
        self.assertEqual(status, 1)
        self.assertEqual(summary['status'], 'complete-with-failures')
        self.assertEqual(sorted(summary['failed']), sorted(FAILURES))
        self.assertEqual(len(summary['completed']), len(PLAN))
        self.assertEqual(handler.ran, ['2B-p8192-r2', '4B-p8192-r2'])
        for label, error in FAILURES.items():
            folder = root / label
            self.assertTrue((folder / 'output.partial').exists())
            self.assertIn(type(error).__name__, (folder / 'traceback.txt').read_text())
            result = json.loads((folder / 'result.json').read_text())
            self.assertEqual(result['status'], 'failed')
            self.assertIn(str(error), result['error'])

    def test_every_planned_request_has_its_own_receipts(self):
        root, summary, status, _ = self.run_batch(FAILURES)
        for job in PLAN:
            folder = root / repeat.label_for(job)
            receipts = json.loads((folder / 'receipts.json').read_text())
            self.assertIn('result.json', receipts)
            self.assertNotIn('receipts.json', receipts)
            for name, value in receipts.items():
                self.assertEqual(repeat.common.sha(folder / name), value, name)
        self.assertEqual(summary['planned'], len(PLAN))

    def test_clean_plan_passes_the_gate(self):
        root, summary, status, handler = self.run_batch({})
        self.assertEqual(status, 0)
        self.assertEqual(summary['status'], 'pass')
        self.assertEqual(summary['failed'], [])
        self.assertEqual(len(handler.ran), len(PLAN))

    def test_a_single_failure_keeps_the_gate_false(self):
        root, summary, status, _ = self.run_batch({'2B-p8192-r2': RuntimeError('output truncated')})
        self.assertEqual(status, 1)
        self.assertEqual(summary['status'], 'complete-with-failures')
        self.assertEqual(summary['failed'], ['2B-p8192-r2'])


    def test_internal_error_stops_the_batch(self):
        """内部错误不属于请求级失败：不得写成记录字段后继续。"""
        ran = []

        def handler(job, folder):
            label = repeat.label_for(job)
            ran.append(label)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'result.json').write_text(json.dumps(dict(job, status='pass')), encoding='utf-8')
            if label == '2B-p8192-r2':
                raise AttributeError('controller bug')

        root = Path(self.tmp.name) / 'internal'
        batch = repeat.Batch(PLAN, root)
        with self.assertRaises(AttributeError):
            batch.run(handler)
        self.assertEqual(ran, ['2B-p8192-r1', '2B-p8192-r2'])
        summary = json.loads((root / 'summary.json').read_text())
        self.assertEqual(summary['status'], 'failed')
        self.assertIn('AttributeError', summary['error'])
        self.assertEqual(summary['failed'], [])

    def test_disk_error_is_not_a_request_failure(self):
        """OSError 不属于请求级失败，批次必须停止。"""
        def handler(job, folder):
            folder.mkdir(parents=True, exist_ok=True)
            raise OSError(28, 'No space left on device')

        root = Path(self.tmp.name) / 'disk'
        with self.assertRaises(OSError):
            repeat.Batch(PLAN, root).run(handler)
        summary = json.loads((root / 'summary.json').read_text())
        self.assertEqual(summary['status'], 'failed')
        self.assertEqual(summary['failed'], [])

    def test_duplicate_labels_stop_the_batch(self):
        root = Path(self.tmp.name) / 'duplicate'
        plan = [PLAN[0], dict(PLAN[0])]
        with self.assertRaises(ValueError):
            repeat.Batch(plan, root).run(Handler({}))
        summary = json.loads((root / 'summary.json').read_text())
        self.assertEqual(summary['status'], 'failed')

    def test_skipped_record_must_match_its_receipts(self):
        root = Path(self.tmp.name) / 'resume'
        batch = repeat.Batch([PLAN[0]], root)
        self.assertEqual(batch.run(Handler({})), 0)
        # 已有通过记录：第二次运行跳过，收据一致。
        self.assertEqual(batch.run(Handler({})), 0)
        summary = json.loads((root / 'summary.json').read_text())
        self.assertEqual(summary['skipped'], ['2B-p8192-r1'])
        # 改写结果文件但保留旧收据：跳过必须失败。
        folder = root / '2B-p8192-r1'
        result = json.loads((folder / 'result.json').read_text())
        result['rss_kib'] = {'max': 1}
        (folder / 'result.json').write_text(json.dumps(result), encoding='utf-8')
        with self.assertRaises(ValueError):
            repeat.Batch([PLAN[0]], root).run(Handler({}))


class VerdictTests(unittest.TestCase):
    """内存守护未运行时，请求不得记为通过。"""

    def test_full_record_with_samples_passes(self):
        self.assertEqual(repeat.verdict(dict(status='pass'), [dict(rss_kib=1)], None), {})

    def test_missing_samples_fail_the_request(self):
        change = repeat.verdict(dict(status='pass'), [], None)
        self.assertEqual(change['status'], 'failed')
        self.assertEqual(change['error'], 'memory samples are empty')

    def test_monitor_failure_fails_the_request(self):
        change = repeat.verdict(dict(status='pass'), [dict(rss_kib=1)], 'monitor failure: OSError')
        self.assertEqual(change['status'], 'failed')
        self.assertIn('monitor failure', change['error'])

    def test_failed_request_stays_failed_with_its_reason(self):
        self.assertEqual(repeat.verdict(dict(status='failed', error='output count differs'), [], None), {})


class PlanTests(unittest.TestCase):
    # 已有最终臂记录，作为 rep 0 与 rep 1 计入每形状 3 次重复。
    # 8192 见 2026-10-14 对照；16384 与 32768 见 2026-10-16 容量报告。
    EXISTING = {(8192, '2B'): {0}, (8192, '4B'): {0},
        (16384, '2B'): {0, 1}, (16384, '4B'): {0, 1},
        (32768, '2B'): {0}, (32768, '4B'): {0}}

    def test_plan_completes_three_repetitions_per_shape(self):
        for (length, model), existing in self.EXISTING.items():
            planned = {job['repeat'] for job in repeat.PLAN
                if job['model'] == model and job['input_tokens'] == length}
            self.assertEqual(planned & existing, set(), f'{model} {length} repeats a recorded request')
            self.assertEqual(existing | planned, {0, 1, 2}, f'{model} {length}')

    def test_plan_covers_every_planned_shape_only(self):
        shapes = {(job['model'], job['input_tokens']) for job in repeat.PLAN}
        self.assertEqual(shapes, {(model, length) for length, model in self.EXISTING})

    def test_labels_are_unique(self):
        labels = [repeat.label_for(job) for job in repeat.PLAN]
        self.assertEqual(len(labels), len(set(labels)))

    def test_plan_is_two_ascending_passes(self):
        lengths = [job['input_tokens'] for job in repeat.PLAN]
        drops = [i for i in range(1, len(lengths)) if lengths[i] < lengths[i - 1]]
        self.assertEqual(len(drops), 1, 'the second pass must start one time')
        for part in (lengths[:drops[0]], lengths[drops[0]:]):
            self.assertEqual(part, sorted(part))
        self.assertEqual(lengths[-1], 32768, 'the longest request runs last')

    def test_every_shape_has_a_deadline_and_a_capacity(self):
        for job in repeat.PLAN:
            limits = repeat.LIMITS[job['input_tokens']]
            self.assertGreater(limits['timeout_s'], 0)
            self.assertGreaterEqual(limits['context'], job['input_tokens'] + 4096)


class CopiedToolTests(unittest.TestCase):
    """副本必须与容量批次的源文件一致。"""

    def functions(self, path, names):
        text = Path(path).read_text()
        return {node.name: ast.get_source_segment(text, node)
            for node in ast.walk(ast.parse(text))
            if isinstance(node, ast.FunctionDef) and node.name in names}

    @unittest.skipUnless(FROZEN_TOOLS.exists(), 'frozen controller copy is absent')
    def test_copied_functions_match_the_frozen_controller(self):
        names = ('sha', 'digest', 'require', 'environment', 'stream')
        here = self.functions(Path(repeat.__file__).parent / 'harness.py', names)
        there = self.functions(FROZEN_TOOLS / 'experiment.py', names)
        self.assertEqual(sorted(here), sorted(names))
        for name in names:
            self.assertEqual(here[name], there[name], name)

    @unittest.skipUnless(FROZEN_TOOLS.exists(), 'frozen controller copy is absent')
    def test_copied_lifecycle_matches_the_frozen_controller(self):
        self.assertEqual((Path(repeat.__file__).parent / 'lifecycle.py').read_bytes(),
            (FROZEN_TOOLS / 'lifecycle.py').read_bytes())


if __name__ == '__main__':
    unittest.main()

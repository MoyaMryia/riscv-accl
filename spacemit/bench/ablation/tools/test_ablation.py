"""逐路径关闭控制器测试：注入失败、验证隔离与门禁。

测试不启动服务器，也不访问板端。
"""
import json
from pathlib import Path
import tempfile
import unittest

import ablation


class FakeRun(ablation.AblationRun):
    def __init__(self, root, failures, jobs=None):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.jobs = jobs if jobs is not None else ablation.plan(('2B',))
        self.summary = dict(status='running', planned=len(self.jobs), completed=[], failed=[], skipped=[])
        self.failures = failures
        self.ran = []

    def identity(self):
        pass

    def snapshot_tools(self):
        pass

    def run_job(self, job, folder):
        name = ablation.label(job)
        folder.mkdir(parents=True, exist_ok=True)
        self.ran.append(name)
        if name in self.failures:
            raise self.failures[name]
        self.save(dict(job, status='pass', token_ids=[7] * 65, wall_s=100.0), 'result', folder)


class PlanTests(unittest.TestCase):
    def test_arms_cover_the_adopted_paths_one_at_a_time(self):
        arms = dict(ablation.ARMS)
        self.assertEqual(arms['default'], {})
        self.assertEqual(arms['no-wide-rvv'], {'SPINE_FA_WIDE_TILE': '0'})
        self.assertEqual(arms['route-0'], {'SPINE_K1_GEMM_ROUTE': '0'})
        self.assertEqual(arms['no-b1r2'], {'SPINE_K1_FA_GQA': '0'})
        self.assertEqual(arms['no-c1'], {'SPINE_K1_SSM_CONV': '0'})
        for name, env in ablation.ARMS:
            if name != 'default':
                self.assertEqual(len(env), 1, name)

    def test_plan_pairs_every_arm_with_every_model(self):
        jobs = ablation.plan(('2B', '4B'))
        self.assertEqual(len(jobs), 2 * len(ablation.ARMS))
        labels = [ablation.label(job) for job in jobs]
        self.assertEqual(len(labels), len(set(labels)))
        for model in ('2B', '4B'):
            self.assertEqual({job['arm'] for job in jobs if job['model'] == model},
                {name for name, _ in ablation.ARMS})

    def test_request_shape_is_shared(self):
        self.assertEqual(ablation.INPUT_TOKENS, 8192)
        self.assertEqual(ablation.OUTPUT_TOKENS, 65)
        self.assertGreaterEqual(ablation.CONTEXT, ablation.INPUT_TOKENS + 4096)


class GateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'results'

    def tearDown(self):
        self.tmp.cleanup()

    def test_clean_plan_passes(self):
        run = FakeRun(self.root, {})
        self.assertEqual(run.run(), 0)
        summary = json.loads((self.root / 'summary.json').read_text())
        self.assertEqual(summary['status'], 'pass')
        self.assertEqual(len(summary['completed']), len(run.jobs))

    def test_one_failed_arm_keeps_the_gate_false_and_the_rest_runs(self):
        run = FakeRun(self.root, {'2B-no-c1': RuntimeError('request does not complete')})
        self.assertEqual(run.run(), 1)
        summary = json.loads((self.root / 'summary.json').read_text())
        self.assertEqual(summary['failed'], ['2B-no-c1'])
        self.assertIn('2B-route-0', run.ran)
        self.assertTrue((self.root / '2B-no-c1' / 'traceback.txt').exists())

    def test_internal_error_stops_the_batch(self):
        run = FakeRun(self.root, {'2B-no-wide-rvv': AttributeError('controller bug')})
        with self.assertRaises(AttributeError):
            run.run()
        summary = json.loads((self.root / 'summary.json').read_text())
        self.assertEqual(summary['status'], 'failed')
        self.assertNotIn('2B-route-0', run.ran)

    def test_existing_record_is_not_rerun(self):
        run = FakeRun(self.root, {})
        self.assertEqual(run.run(), 0)
        again = FakeRun(self.root, {})
        self.assertEqual(again.run(), 0)
        self.assertEqual(again.ran, [])
        summary = json.loads((self.root / 'summary.json').read_text())
        self.assertEqual(len(summary['skipped']), len(again.jobs))


if __name__ == '__main__':
    unittest.main()

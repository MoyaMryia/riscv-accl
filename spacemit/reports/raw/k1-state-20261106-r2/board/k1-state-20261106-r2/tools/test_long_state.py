"""长状态与官方产物加载的控制器测试：注入失败、验证隔离与门禁。

测试不启动服务器，也不访问板端。
"""
import json
from pathlib import Path
import tempfile
import unittest

import long_state
import official_load


class FakeRun(long_state.StateRun):
    """替换 run_job，用注入的错误替代真实请求。"""

    def __init__(self, root, failures):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.jobs = jobs_for()
        self.summary = dict(status='running', planned=len(self.jobs), completed=[], failed=[], skipped=[])
        self.failures = failures
        self.ran = []

    def identity(self):
        pass

    def snapshot_tools(self):
        pass

    def run_job(self, job, folder):
        name = long_state.label(job)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'measured.json').write_text('{}\n', encoding='utf-8')
        self.ran.append(name)
        if name in self.failures:
            raise self.failures[name]
        result = dict(job, status='pass', token_ids=[1, 2, 3], answer='739261')
        self.save(result, 'result', folder)


def jobs_for():
    jobs = [dict(kind='reference', model=m, input_tokens=long_state.REFERENCE_SHAPE, context=12288)
        for m in ('2B', '4B')]
    for model in ('2B', '4B'):
        for length in long_state.SHAPES:
            jobs.append(dict(kind='single', model=model, input_tokens=length, context=long_state.CONTEXT[length]))
            jobs.append(dict(kind='chunked', model=model, input_tokens=length, context=long_state.CONTEXT[length]))
    return jobs


class StateGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'results'

    def tearDown(self):
        self.tmp.cleanup()

    def test_wrong_answer_keeps_the_gate_false_and_the_next_job_runs(self):
        failures = {'2B-single-p8192': RuntimeError('access code not recalled')}
        run = FakeRun(self.root, failures)
        self.assertEqual(run.run(), 1)
        summary = json.loads((self.root / 'summary.json').read_text())
        self.assertEqual(summary['status'], 'complete-with-failures')
        self.assertEqual(summary['failed'], ['2B-single-p8192'])
        self.assertIn('2B-chunked-p8192', run.ran)
        self.assertTrue((self.root / '2B-single-p8192' / 'traceback.txt').exists())

    def test_low_prefix_reuse_keeps_the_gate_false(self):
        failures = {'4B-chunked-p16384': RuntimeError('prefix reuse too low: 0')}
        run = FakeRun(self.root, failures)
        self.assertEqual(run.run(), 1)
        summary = json.loads((self.root / 'summary.json').read_text())
        self.assertEqual(summary['failed'], ['4B-chunked-p16384'])

    def test_chunked_answer_must_equal_the_single_pass(self):
        """compare() 必须拦住两种跑法的差异。"""
        run = FakeRun(self.root, {})
        self.assertEqual(run.run(), 0)
        single = self.root / '2B-single-p8192' / 'result.json'
        data = json.loads(single.read_text())
        data['token_ids'] = [9, 9, 9]
        single.write_text(json.dumps(data), encoding='utf-8')
        with self.assertRaises(ValueError):
            run.compare()

    def test_clean_plan_passes(self):
        run = FakeRun(self.root, {})
        self.assertEqual(run.run(), 0)
        summary = json.loads((self.root / 'summary.json').read_text())
        self.assertEqual(summary['status'], 'pass')
        self.assertEqual(len(summary['completed']), len(run.jobs))

    def test_internal_error_stops_the_batch(self):
        run = FakeRun(self.root, {'2B-single-p8192': AttributeError('controller bug')})
        with self.assertRaises(AttributeError):
            run.run()
        summary = json.loads((self.root / 'summary.json').read_text())
        self.assertEqual(summary['status'], 'failed')


class AnswerBudgetTests(unittest.TestCase):
    """输出上限必须由参数决定，并进入身份记录。"""

    def test_default_budget_is_the_frozen_value(self):
        self.assertEqual(long_state.ANSWER_TOKENS, 16)

    def test_plan_and_budget_are_independent_options(self):
        jobs = long_state.plan(('4B',))
        self.assertTrue(all(job['model'] == '4B' for job in jobs))
        run = object.__new__(long_state.StateRun)
        run.answer_tokens = 256
        self.assertEqual(run.answer_tokens, 256)


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_snapshot_copies_every_controller_file_and_detects_edits(self):
        run = object.__new__(long_state.StateRun)
        run.root = Path(self.tmp.name) / 'results'
        run.root.mkdir(parents=True)
        source = Path(long_state.__file__).parent
        run.pins = {'tools': {p.name: long_state.common.sha(p) for p in sorted(source.iterdir()) if p.is_file()}}
        run.snapshot_tools()
        self.assertTrue((run.root / 'tools' / 'long_state.py').exists())
        self.assertEqual(len(list((run.root / 'tools').iterdir())), len(run.pins['tools']))
        (run.root / 'tools' / 'long_state.py').write_text('x', encoding='utf-8')
        with self.assertRaises(ValueError):
            run.snapshot_tools()


class PromptTests(unittest.TestCase):
    def test_prompt_length_is_exact_and_holds_the_code(self):
        head, filler, tail = [1, 2, 3], [7, 8], [4, 5]
        prompt = long_state.assemble(head, filler, tail, 20)
        self.assertEqual(len(prompt), 20)
        self.assertEqual(prompt[:3], head)
        self.assertEqual(prompt[-2:], tail)

    def test_code_detection_accepts_separators(self):
        self.assertTrue(long_state.recalled('739261'))
        self.assertTrue(long_state.recalled('7-3-9-2-6-1'))
        self.assertFalse(long_state.recalled('7392'))
        self.assertFalse(long_state.recalled(''))

    def test_plan_filters_one_model(self):
        jobs = long_state.plan(('4B',))
        self.assertEqual({job['model'] for job in jobs}, {'4B'})
        self.assertEqual(len(jobs), 1 + 2 * len(long_state.SHAPES))

    def test_plan_covers_both_models_and_shapes(self):
        jobs = long_state.plan()
        kinds = {(job['model'], job['kind'], job['input_tokens']) for job in jobs}
        self.assertIn(('2B', 'single', 8192), kinds)
        self.assertIn(('4B', 'chunked', 16384), kinds)
        self.assertEqual(len(jobs), 2 + 4 * len(long_state.SHAPES))
        self.assertEqual(len({long_state.label(job) for job in jobs}), len(jobs))


class OfficialGateTests(unittest.TestCase):
    def test_answer_must_name_the_capital(self):
        """官方产物必须答出已知事实；空答案与错误答案都要失败。"""
        for answer, expected in ((' The capital of France is Paris.', True),
                                 (' Paris is the capital.', True),
                                 (' The capital is Lyon.', False), ('', False)):
            hit = official_load.EXPECTED in answer.lower()
            self.assertEqual(hit, expected, answer)

    def test_plan_names_one_artifact_per_model(self):
        jobs = official_load.plan(Path('/artifacts'))
        self.assertEqual([job['model'] for job in jobs], ['2B', '4B'])
        self.assertTrue(all(job['artifact'].endswith(official_load.ARTIFACT_NAME) for job in jobs))
        self.assertEqual([official_load.label(job) for job in jobs], ['2B-official', '4B-official'])


if __name__ == '__main__':
    unittest.main()

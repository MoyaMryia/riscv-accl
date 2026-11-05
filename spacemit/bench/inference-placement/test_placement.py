#!/usr/bin/env python3
"""Checks for the frozen placement plan, the reducer, and failure isolation."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'mtp-r3'))
import batch_controller
import placement

FAILING_WORKER = r'''
import json, sys, time
outcome, mode = sys.argv[1], sys.argv[2]
if mode == "crash":
    raise SystemExit(3)
if mode == "timeout":
    time.sleep(30)
if mode == "assert":
    json.dump({"status": "failed", "reason": "assertion"}, open(outcome, "w"))
    raise SystemExit(0)
json.dump({"status": "passed", "reason": "passed", "model": "2B",
           "arm": "x", "pp_ts": 1.0, "tg_ts": 1.0}, open(outcome, "w"))
'''

TRUNCATED = ('import json, sys\n'
             'print(json.dumps([{"n_prompt":512,"n_gen":0,"n_threads":4,"avg_ts":25.0}]))\n')

MISSING_FIELD = ('import json\n'
                 'print(json.dumps([{"n_prompt":512,"n_gen":0,"avg_ts":25.0},'
                 '{"n_prompt":0,"n_gen":32,"n_threads":4,"avg_ts":4.5}]))\n')


def record(prompt, generation, threads=4, ts=1.0):
    return {"n_prompt": prompt, "n_gen": generation, "n_threads": threads, "avg_ts": ts, "avg_ns": 1e9}


def full_rows(overrides=None):
    """One passing row for every planned arm and repeat."""
    overrides = overrides or {}
    rows = []
    for model, arms in placement.PLAN_ARMS.items():
        for arm in arms:
            for repeat in range(placement.REPEATS):
                pp, tg = overrides.get((model, arm), (100.0, 10.0))
                rows.append({"model": model, "arm": arm, "pp_ts": pp, "tg_ts": tg})
    return rows


class ParseRecordsTest(unittest.TestCase):
    def test_accepts_one_prompt_and_one_generation_record(self):
        text = json.dumps([record(512, 0, ts=25.0), record(0, 32, ts=4.5)])
        prompt, generation = placement.parse_records(text)
        self.assertEqual(prompt["avg_ts"], 25.0)
        self.assertEqual(generation["avg_ts"], 4.5)

    def test_rejects_missing_generation_record(self):
        with self.assertRaises(ValueError):
            placement.parse_records(json.dumps([record(512, 0)]))

    def test_rejects_unfinished_generation_length(self):
        with self.assertRaises(ValueError):
            placement.parse_records(json.dumps([record(512, 0), record(0, 31)]))

    def test_rejects_thread_count_mismatch(self):
        prompt, generation = placement.parse_records(
            json.dumps([record(512, 0, threads=8), record(0, 32)]))
        with self.assertRaises(ValueError):
            placement.validate_record(prompt, 4, "prompt")
        self.assertEqual(placement.validate_record(generation, 4, "generation"), 1.0)

    def test_rejects_zero_and_missing_rate(self):
        for value in (0.0, -1.0, float("nan")):
            with self.assertRaises(ValueError):
                placement.validate_record({"n_threads": 4, "avg_ts": value}, 4, "prompt")
        with self.assertRaises(ValueError):
            placement.validate_record({"n_threads": 4}, 4, "prompt")

    def test_rejects_a_missing_thread_count_field(self):
        with self.assertRaises(ValueError):
            placement.validate_record({"avg_ts": 1.0}, 4, "prompt")


class ReduceTest(unittest.TestCase):
    def test_arm_above_the_gate_on_both_rates_is_a_candidate(self):
        summary = placement.reduce_rows(full_rows({('2B', 'cl1'): (104.0, 10.4)}))
        self.assertEqual(summary["candidates"], [{"model": "2B", "arm": "cl1"}])

    def test_arm_above_the_gate_on_one_rate_only_is_not_a_candidate(self):
        summary = placement.reduce_rows(full_rows({('2B', 'cl1'): (104.0, 10.0)}))
        self.assertEqual(summary["candidates"], [])
        entry = [item for item in summary["arms"] if item["arm"] == "cl1"
                 and item["model"] == "2B"][0]
        self.assertGreater(entry["pp_ratio"], placement.GATE_RATIO)
        self.assertAlmostEqual(entry["tg_ratio"], 1.0)

    def test_a_missing_arm_sample_fails(self):
        rows = [row for row in full_rows() if not (row["model"] == "4B" and row["arm"] == "t8")]
        with self.assertRaises(ValueError):
            placement.reduce_rows(rows)

    def test_an_extra_arm_sample_fails(self):
        rows = full_rows()
        rows.append({"model": "2B", "arm": "cl1", "pp_ts": 1.0, "tg_ts": 1.0})
        with self.assertRaises(ValueError):
            placement.reduce_rows(rows)

    def test_a_missing_model_fails(self):
        rows = [row for row in full_rows() if row["model"] != "4B"]
        with self.assertRaises(ValueError):
            placement.reduce_rows(rows)

    def test_median_is_used_across_repeats(self):
        rows = full_rows()
        selected = [row for row in rows if row["model"] == "2B" and row["arm"] == "cl1"]
        self.assertEqual(len(selected), placement.REPEATS)
        selected[0]["pp_ts"] = 130.0
        selected[1]["pp_ts"] = 170.0
        summary = placement.reduce_rows(rows)
        entry = [item for item in summary["arms"] if item["arm"] == "cl1"
                 and item["model"] == "2B"][0]
        self.assertAlmostEqual(entry["pp_ts"], 150.0)


class LoadMeasuredTest(unittest.TestCase):
    def test_a_planned_attempt_without_an_outcome_file_fails(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for ident in placement.plan_ids()[:-1]:
                folder = root / "results" / "attempts" / ident
                folder.mkdir(parents=True)
                (folder / "outcome.json").write_text(
                    json.dumps({"status": "passed", "model": "2B", "arm": "base",
                                "pp_ts": 1.0, "tg_ts": 1.0}), encoding="utf-8")
            with self.assertRaises(ValueError):
                placement.load_measured(root / "results")

    def test_a_failed_attempt_fails_the_reduction(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for index, ident in enumerate(placement.plan_ids()):
                folder = root / "results" / "attempts" / ident
                folder.mkdir(parents=True)
                status = "failed" if index == 3 else "passed"
                (folder / "outcome.json").write_text(
                    json.dumps({"status": status, "model": "2B", "arm": "base",
                                "pp_ts": 1.0, "tg_ts": 1.0}), encoding="utf-8")
            with self.assertRaises(ValueError):
                placement.load_measured(root / "results")


class PlanTest(unittest.TestCase):
    def test_each_arm_has_one_job_per_repeat_and_the_default_arm_has_no_taskset(self):
        jobs = placement.build_jobs('/models', '/bench/llama-bench', '/tools/worker.py', '/results')
        self.assertEqual(len(jobs), placement.EXPECTED_JOBS)
        self.assertEqual(len(jobs), 20)
        self.assertEqual([job['id'] for job in jobs], placement.plan_ids())
        self.assertTrue(all(job['dependency'] == 'independent' for job in jobs))
        base = [job for job in jobs if '-base-' in job['id']]
        self.assertTrue(base)
        self.assertNotIn('taskset', base[0]['argv'])
        pinned = [job for job in jobs if '-cl1-' in job['id']]
        self.assertIn('taskset', pinned[0]['argv'])

    def test_plan_uses_the_delivered_batch_and_ubatch_size(self):
        jobs = placement.build_jobs('/models', '/bench/llama-bench', '/tools/worker.py', '/results')
        argv = jobs[0]['argv']
        self.assertEqual(argv[argv.index('-b') + 1], '32')
        self.assertEqual(argv[argv.index('-ub') + 1], '32')


class WorkerTest(unittest.TestCase):
    def run_worker(self, script):
        with tempfile.TemporaryDirectory() as work:
            work = Path(work)
            fake = work / 'fake-bench.py'
            fake.write_text(script, encoding='utf-8')
            outcome = work / 'outcome.json'
            run = subprocess.run([sys.executable, str(HERE / 'worker.py'),
                                  '--outcome', str(outcome), '--model-record', '2B',
                                  '--arm', 'base', '--threads', '4', '--prompt', '512',
                                  '--generation', '32', '--',
                                  sys.executable, str(fake)],
                                 capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 1)
            return json.loads(outcome.read_text(encoding='utf-8'))

    def test_the_worker_rejects_truncated_benchmark_output(self):
        data = self.run_worker(TRUNCATED)
        self.assertEqual(data['status'], 'failed')
        self.assertIn('record count mismatch', data['reason'])

    def test_the_worker_reports_a_missing_thread_count_field(self):
        data = self.run_worker(MISSING_FIELD)
        self.assertEqual(data['status'], 'failed')
        self.assertIn('n_threads', data['reason'])


class FailureIsolationTest(unittest.TestCase):
    def test_a_failed_arm_keeps_the_next_arm_running_and_fails_the_batch(self):
        with tempfile.TemporaryDirectory() as work:
            work = Path(work)
            worker = work / 'worker.py'
            worker.write_text(FAILING_WORKER, encoding='utf-8')
            jobs = []
            for mode in ('crash', 'timeout', 'assert', 'good'):
                outcome = work / 'results' / 'attempts' / mode / 'outcome.json'
                jobs.append({'id': mode, 'timeout_s': 2,
                             'argv': [sys.executable, str(worker), str(outcome), mode],
                             'dependency': 'independent'})
            summary = batch_controller.run(jobs, work / 'results')
            statuses = {item['id']: item['status'] for item in summary['attempts']}
            self.assertEqual(statuses['good'], 'passed')
            self.assertEqual(statuses['crash'], 'failed')
            self.assertEqual(statuses['timeout'], 'incomplete')
            self.assertEqual(statuses['assert'], 'failed')
            self.assertFalse(summary['batch_success'])
            self.assertEqual(summary['counts']['passed'], 1)
            self.assertEqual(summary['planned'], 4)


if __name__ == '__main__':
    unittest.main()

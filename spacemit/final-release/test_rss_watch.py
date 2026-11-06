"""检查 RSS 记录工具：零样本、峰值与信号退出。

测试用临时 /proc 结构，不依赖真实进程。
"""
import importlib.util
import json
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

spec = importlib.util.spec_from_file_location('rss_watch', Path(__file__).with_name('rss-watch.py'))
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)


class ReadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.proc = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def add_process(self, pid, comm, rss_kib):
        folder = self.proc / pid
        folder.mkdir()
        (folder / 'comm').write_text(comm + '\n')
        (folder / 'status').write_text(f'Name:\t{comm}\nVmRSS:\t{rss_kib} kB\n')

    def test_sums_only_the_server(self):
        self.add_process('10', 'llama-server', 1000)
        self.add_process('11', 'llama-server', 2500)
        self.add_process('12', 'bash', 9999)
        self.assertEqual(watch.read_rss(self.proc), (3500, 2))

    def test_absent_server_is_zero_not_an_error(self):
        self.add_process('12', 'bash', 9999)
        self.assertEqual(watch.read_rss(self.proc), (0, 0))

    def test_missing_status_is_skipped(self):
        folder = self.proc / '13'
        folder.mkdir()
        (folder / 'comm').write_text('llama-server\n')
        self.assertEqual(watch.read_rss(self.proc), (0, 0))


class SummaryTests(unittest.TestCase):
    def test_peak_and_minimum(self):
        rows = [dict(elapsed_s=0, rss_kib=0, processes=0, available_kib=9000),
                dict(elapsed_s=5, rss_kib=4000, processes=1, available_kib=5000),
                dict(elapsed_s=9, rss_kib=3000, processes=1, available_kib=6000)]
        summary = watch.summarize(rows, 5, 'a', 'b')
        self.assertEqual(summary['samples'], 3)
        self.assertEqual(summary['peak_rss_kib'], 4000)
        self.assertEqual(summary['peak_at_s'], 5)
        self.assertEqual(summary['min_available_kib'], 5000)
        self.assertTrue(summary['servers_seen'])

    def test_empty_sample_set_reports_no_peak(self):
        summary = watch.summarize([], 5, 'a', 'b')
        self.assertEqual(summary['samples'], 0)
        self.assertIsNone(summary['peak_rss_kib'])
        self.assertIsNone(summary['min_available_kib'])
        self.assertFalse(summary['servers_seen'])

    def test_all_zero_samples_keep_no_peak(self):
        rows = [dict(elapsed_s=0, rss_kib=0, processes=0, available_kib=9000)]
        summary = watch.summarize(rows, 5, 'a', 'b')
        self.assertIsNone(summary['peak_rss_kib'])


class RunTests(unittest.TestCase):
    def test_writes_jsonl_and_summary_and_stops_on_sigterm(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / 'run'
            proc = subprocess.Popen([sys.executable, str(Path(watch.__file__).with_name('rss-watch.py')),
                '--directory', str(target), '--interval', '0.2'])
            time.sleep(0.7)
            proc.send_signal(signal.SIGTERM)
            self.assertEqual(proc.wait(timeout=10), 0)
            rows = [json.loads(line) for line in (target / 'rss.jsonl').read_text().splitlines() if line.strip()]
            self.assertGreaterEqual(len(rows), 1)
            for row in rows:
                self.assertEqual(set(row), {'elapsed_s', 'rss_kib', 'processes', 'available_kib'})
            summary = json.loads((target / 'rss-summary.json').read_text())
            self.assertEqual(summary['samples'], len(rows))
            self.assertGreaterEqual(summary['min_available_kib'], 0)

    def test_rejects_nonpositive_interval(self):
        result = subprocess.run([sys.executable, str(Path(watch.__file__).with_name('rss-watch.py')),
            '--directory', '/tmp/unused-rss', '--interval', '0'], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)


if __name__ == '__main__':
    unittest.main()

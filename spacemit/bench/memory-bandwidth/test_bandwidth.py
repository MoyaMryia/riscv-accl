import copy
import json
from pathlib import Path
import tempfile
import unittest

import bandwidth


class BandwidthTests(unittest.TestCase):
    def setUp(self):
        self.spec = {'mib': 256, 'cpus': '0,1,2,3'}
        self.read = [{'round': index, 'buffer_bytes': 268435456, 'cpus': '0,1,2,3',
                      'passes': 4, 'seconds': 0.25, 'read_bytes': 1073741824,
                      'GB_per_s': 4.294967296, 'validated': True, 'kernel': 'rvv_full_read'}
                     for index in range(5)]
        self.stream = '''Array size = 33554432 (elements), Offset = 0 (elements)
Each kernel will be executed 11 times.
Number of Threads requested = 4
Number of Threads counted = 4
Copy: 4295.0 0.250000 0.125000 0.500000
Scale: 4295.0 0.250000 0.125000 0.500000
Add: 6442.5 0.250000 0.125000 0.500000
Triad: 6442.5 0.250000 0.125000 0.500000
Solution Validates: avg error less than 1.000000e-13 on all three arrays
'''

    def read_text(self, rows):
        return '\n'.join(json.dumps(row) for row in rows)

    def test_read_numbers_match_independent_byte_arithmetic(self):
        rows = bandwidth.parse_read(self.read_text(self.read), self.spec)
        self.assertEqual(sum(row['read_bytes'] for row in rows), 5368709120)
        self.assertAlmostEqual(rows[0]['GB_per_s'], 4.294967296)

    def test_each_read_error_fails(self):
        errors = {'round': 9, 'buffer_bytes': 1, 'cpus': '4', 'validated': False,
                  'kernel': 'host_full_read', 'passes': 0, 'seconds': float('nan'),
                  'read_bytes': 1, 'GB_per_s': 9}
        for field, value in errors.items():
            with self.subTest(field=field):
                rows = copy.deepcopy(self.read)
                rows[0][field] = value
                with self.assertRaises(ValueError):
                    bandwidth.parse_read(self.read_text(rows), self.spec)
        with self.assertRaises(ValueError):
            bandwidth.parse_read(self.read_text(self.read[:-1]), self.spec)

    def test_stream_payload_and_average_rates(self):
        rows = bandwidth.parse_stream(self.stream, self.spec)
        self.assertEqual(rows['Copy']['payload_bytes'], 536870912)
        self.assertEqual(rows['Triad']['payload_bytes'], 805306368)
        self.assertAlmostEqual(rows['Copy']['average_GB_per_s'], 2.147483648)
        self.assertAlmostEqual(rows['Triad']['average_GB_per_s'], 3.221225472)
        self.assertAlmostEqual(rows['Copy']['best_GB_per_s'], 4.295)

    def test_each_stream_error_fails(self):
        substitutions = [('33554432', '1'), ('11 times', '10 times'),
                         ('requested = 4', 'requested = 40'), ('counted = 4', 'counted = 40'),
                         ('Solution Validates:', 'Failed Validation:'),
                         ('Copy: 4295.0', 'Copy: 10'), ('Copy: 4295.0', 'Copy: nan'),
                         ('0.250000', '0.050000'), ('Triad:', 'Missing:')]
        for old, new in substitutions:
            with self.subTest(old=old), self.assertRaises(ValueError):
                bandwidth.parse_stream(self.stream.replace(old, new), self.spec)
        with self.assertRaises(ValueError):
            bandwidth.parse_stream(self.stream + 'Copy: 4295.0 0.250000 0.125000 0.500000\n', self.spec)

    def test_affinity_uses_each_requested_cpu(self):
        text = '\n'.join(f'level 1 thread 0x{cpu} affinity {cpu}' for cpu in (0, 1, 2, 3))
        bandwidth.parse_affinity(text, '0,1,2,3')
        bandwidth.parse_affinity('', '0')
        for bad in ('', text.replace('affinity 3', 'affinity 4'),
                    text.replace('affinity 3', 'affinity 0-7')):
            with self.assertRaises(ValueError):
                bandwidth.parse_affinity(bad, '0,1,2,3')

    def test_worker_applies_environment_and_preserves_native_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / 'native'
            script = ('#!/usr/bin/env python3\nimport os, sys\n'
                      'assert os.environ["OMP_NUM_THREADS"] == "4"\n'
                      'assert os.environ["OMP_PLACES"] == "{0},{1},{2},{3}"\n'
                      'assert os.environ["OMP_PROC_BIND"] == "TRUE"\n'
                      'assert sorted(os.sched_getaffinity(0)) == [0, 1, 2, 3]\n'
                      f'print({self.stream!r})\n'
                      'for cpu in range(4):\n'
                      '    print(f"level 1 thread 0x{cpu} affinity {cpu}", file=sys.stderr)\n')
            binary.write_text(script)
            binary.chmod(0o755)
            (root / 'build-stream-256.exit').write_text('0\n')
            spec = dict(self.spec, kind='stream', binary=str(binary))
            bandwidth.save(root / 'spec.json', spec)
            output = root / 'output'
            output.mkdir()
            bandwidth.worker(root / 'spec.json', output)
            self.assertEqual(json.loads((output / 'native-exit.json').read_text())['returncode'], 0)
            self.assertEqual(json.loads((output / 'outcome.json').read_text())['status'], 'passed')
            self.assertIn('Copy:', (output / 'native.log').read_text())
            (root / 'build-stream-256.exit').write_text('1\n')
            failed = root / 'failed'
            failed.mkdir()
            with self.assertRaisesRegex(ValueError, 'dependency'):
                bandwidth.worker(root / 'spec.json', failed)

    def test_plan_keeps_both_orders_and_all_cases(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bandwidth.prepare(root)
            plan = json.loads((root / 'plan.json').read_text())
            self.assertEqual(len(plan['jobs']), 54)
            self.assertEqual(plan['retries'], 0)
            first = [row['id'][3:] for row in plan['jobs'][:27]]
            second = [row['id'][3:] for row in plan['jobs'][27:]]
            self.assertEqual(first, list(reversed(second)))
            with self.assertRaises(FileExistsError):
                bandwidth.prepare(root)

    def test_stream_plan_has_twelve_required_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bandwidth.prepare(root, stream_only=True)
            plan = json.loads((root / 'plan.json').read_text())
            self.assertEqual(len(plan['jobs']), 12)
            self.assertTrue(all('-stream-' in job['id'] for job in plan['jobs']))


if __name__ == '__main__':
    unittest.main()

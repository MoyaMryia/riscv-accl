import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('long_prefill', Path(__file__).with_name('profile.py'))
profile = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(profile)


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.final = {'error': None, 'stop_type': 'limit', 'tokens_predicted': 1,
                      'timings': {'prompt_n': 8192, 'cache_n': 0, 'prompt_ms': 409600}}

    def test_token_rate_uses_independent_arithmetic(self):
        row = profile.validate_completion(self.final, [9], 8192)
        self.assertEqual(row['prompt_tokens_per_second'], 20)
        self.assertEqual(row['prompt_ms'], 409600)

    def test_incomplete_and_invalid_requests_fail(self):
        cases = [None, dict(self.final, error='failed'), dict(self.final, stop_type='stop'),
                 dict(self.final, tokens_predicted=2)]
        for field, value in (('prompt_n', 8191), ('cache_n', 1), ('prompt_ms', 0),
                             ('prompt_ms', float('nan')), ('prompt_ms', True)):
            row = copy.deepcopy(self.final)
            row['timings'][field] = value
            cases.append(row)
        for row in cases:
            with self.subTest(row=row), self.assertRaises(ValueError):
                profile.validate_completion(row, [9], 8192)
        with self.assertRaises(ValueError):
            profile.validate_completion(self.final, [], 8192)

    def test_weighted_profile_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'stacks.txt'
            first = 'llama 1 1.0: 2000000 cpu-clock:u:\n    ab flash_attn (libcpu.so)\n'
            second = 'llama 1 2.0: 1000000 cpu-clock:u:\n    cd compute (libcpu.so)\n'
            path.write_text((first + second) * 50)
            result = profile.analyse(path)
            self.assertEqual(result['samples'], 100)
            self.assertAlmostEqual(result['sampled_cpu_s'], .15)
            self.assertAlmostEqual(result['cpu_share_pct']['attention_visible_stack'], 200 / 3)
            self.assertNotIn('limitations', result)
            with self.assertRaisesRegex(ValueError, 'lost'):
                profile.analyse(path, 'PERF_RECORD_LOST')
            path.write_text(path.read_text() + 'PERF_RECORD_LOST\n')
            with self.assertRaisesRegex(ValueError, 'lost'):
                profile.analyse(path)
            path.write_text(first)
            with self.assertRaises(ValueError):
                profile.analyse(path)

    def test_frozen_matrix_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'manifest.json').write_text(json.dumps({'models': {
                '2B': {'filename': '2.gguf'}, '4B': {'filename': '4.gguf'}}}))
            profile.prepare(root, Path('/bin/server'), Path('/models'))
            plan = json.loads((root / 'plan.json').read_text())
            self.assertEqual([j['id'] for j in plan['jobs']],
                             ['2B-8192', '4B-8192', '2B-16384', '4B-16384'])
            self.assertEqual(plan['retries'], 0)
            self.assertEqual([j['timeout_s'] for j in plan['jobs']], [2460, 4260, 4260, 7860])
            with self.assertRaises(FileExistsError):
                profile.prepare(root, Path('/bin/server'), Path('/models'))

    def test_absolute_request_deadline(self):
        with patch.object(profile, 'receive', side_effect=lambda *args: time.sleep(5)):
            start = time.monotonic()
            with self.assertRaisesRegex(TimeoutError, 'deadline'):
                profile.request('unused', {}, .05, Path('unused'))
            self.assertLess(time.monotonic() - start, 1)

    def test_stream_keeps_partial_line_on_timeout(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(profile.urllib.request, 'urlopen') as opened:
            part = b'data: {"tokens": [9'
            pieces = [part]
            def read(size):
                if pieces:
                    return pieces.pop()
                time.sleep(5)
            opened.return_value.__enter__.return_value.read1.side_effect = read
            output = Path(directory) / 'response.sse'
            with self.assertRaises(TimeoutError):
                profile.request('http://localhost', {'prompt': [1]}, .05, output)
            self.assertEqual(output.read_bytes(), part)

    def test_stream_reads_complete_response(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(profile.urllib.request, 'urlopen') as opened:
            final = dict(self.final, stop=True)
            raw = b'data: {"tokens": [9]}\n\n' + ('data: ' + json.dumps(final) + '\n\n').encode()
            opened.return_value.__enter__.return_value.read1.side_effect = [raw, b'']
            output = Path(directory) / 'response.sse'
            result = profile.request('http://localhost', {'prompt': [1] * 8192}, 1, output)
            self.assertEqual(result['output_ids'], [9])
            self.assertEqual(result['prompt_tokens_per_second'], 20)
            self.assertEqual(output.read_bytes(), raw)

    def test_release_identity_matches_independent_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / 'release/build/bin/llama-server'
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b'abc')
            expected = 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'
            (root / 'manifest.json').write_text(json.dumps({'files_sha256': {}, 'models': {}}))
            (root / 'build-receipt.json').write_text(json.dumps({
                'binaries': {'llama-server': expected}, 'dependencies': {}}))
            with patch.object(profile.subprocess, 'run'):
                profile.verify_identity(root, binary, root)
            self.assertEqual(json.loads((root / 'identity.json').read_text()), {str(binary): expected})
            binary.write_bytes(b'abd')
            with self.assertRaisesRegex(ValueError, 'identity mismatch'):
                profile.verify_identity(root, binary, root)


if __name__ == '__main__':
    unittest.main()

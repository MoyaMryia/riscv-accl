"""检查 BERT gain 采集工具：冻结计划、独立功能判定、批次门禁与配对导出。"""
import argparse
from collections import Counter
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location('bert_gain_under_test', HERE / 'collect.py')
collect = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(collect)
CASES = HERE / 'cases.json'


# 独立参考实现：按题集的行为描述重写，不复制判定脚本，也不读取 gold 值。
def ref_chunk(items, size):
    if type(size) is not int or size <= 0:
        raise ValueError('size')
    return [list(items[start:start + size]) for start in range(0, len(items), size)]


def ref_dedupe_last(items):
    result = []
    for index in range(len(items) - 1, -1, -1):
        if items[index] not in result:
            result.append(items[index])
    return result[::-1]


def ref_prefix_sums(values):
    result, total = [], 0
    for value in values:
        total += value
        result.append(total)
    return result


def ref_pad_longest(left, right, fill):
    width = max(len(left), len(right))
    return [(left[index] if index < len(left) else fill,
             right[index] if index < len(right) else fill) for index in range(width)]


def ref_split_total(total, parts):
    if type(parts) is not int or parts <= 0 or type(total) is not int or total < 0:
        raise ValueError('argument')
    base, extra = divmod(total, parts)
    return [base + 1] * extra + [base] * (parts - extra)


def ref_normalize_words(text):
    return ' '.join(text.split()).lower()


def ref_count_letter(text, letter):
    if len(letter) != 1:
        raise ValueError('letter')
    return sum(1 for character in text if character == letter)


def ref_parse_records(lines):
    result = []
    for line in lines:
        if not line.strip():
            continue
        if '=' not in line:
            raise ValueError('line')
        key, value = line.split('=', 1)
        if not key:
            raise ValueError('key')
        result.append((key, value))
    return result


def ref_transpose(matrix):
    if not matrix:
        return []
    width = len(matrix[0])
    if any(len(row) != width for row in matrix):
        raise ValueError('ragged')
    return [tuple(row[column] for row in matrix) for column in range(width)]


def ref_join_paths(parts):
    kept = [part.strip('/') for part in parts]
    return '/'.join(part for part in kept if part not in ('', '.'))


def ref_wrap_words(text, width):
    if type(width) is not int or width <= 0:
        raise ValueError('width')
    lines, line = [], ''
    for word in text.split():
        if not line:
            line = word
        elif len(line) + 1 + len(word) <= width:
            line = line + ' ' + word
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def ref_counts_sorted(values):
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return sorted([value, count] for value, count in counts.items())


def ref_rotate_left(values, shift):
    if not values:
        return []
    offset = shift % len(values)
    return list(values[offset:]) + list(values[:offset])


def ref_adjacent_sums(values):
    return [values[index] + values[index + 1] for index in range(len(values) - 1)]


def ref_flatten(nested):
    result = []
    for item in nested:
        if isinstance(item, list):
            result.extend(ref_flatten(item))
        else:
            result.append(item)
    return result


def ref_extract_digits(text):
    return [int(character) for character in text if character in '0123456789']


REFERENCE = {'g01_chunk': ref_chunk, 'g02_dedupe_last': ref_dedupe_last,
             'g03_prefix_sums': ref_prefix_sums, 'g04_pad_longest': ref_pad_longest,
             'g05_split_total': ref_split_total, 'g06_normalize_words': ref_normalize_words,
             'g07_count_letter': ref_count_letter, 'g08_parse_records': ref_parse_records,
             'g09_transpose': ref_transpose, 'g10_join_paths': ref_join_paths,
             'g11_wrap_words': ref_wrap_words, 'g12_counts_sorted': ref_counts_sorted,
             'g13_rotate_left': ref_rotate_left, 'g14_adjacent_sums': ref_adjacent_sums,
             'g15_flatten': ref_flatten, 'g16_extract_digits': ref_extract_digits}

GOOD_CHUNK = '''def chunk(items, size):
    """把列表切成固定长度的子列表。"""
    if type(size) is not int or size <= 0:
        raise ValueError('size')
    result = []
    for start in range(0, len(items), size):
        result.append(list(items[start:start + size]))
    return result
'''

WRONG_CHUNK = '''def chunk(items, size):
    return []
'''

RUNAWAY_CHUNK = '''def chunk(items, size):
    while True:
        pass
'''


def cases():
    return collect.read_cases(CASES)


def case_group(name):
    for group in cases()['groups']:
        if group['group'] == name:
            return group
    raise KeyError(name)


def make_row(index, arm='direct', model='2B', quality=None):
    case_id = f'case{index}.zh_plain'
    return {'id': f'{case_id}.{model}.{arm}', 'pair_id': f'{case_id}.{model}',
            'case_id': case_id, 'group': f'case{index}', 'split': 'train',
            'variant': 'zh_plain', 'model': model, 'arm': arm, 'text': f'请求 {index}。',
            'functions': ['chunk'],
            'tests': [{'call': ['chunk', [1, 2], 2], 'expect': [[1, 2]]}]}


def fake_worker(root, bodies):
    """建立外部 worker 脚本。脚本按配置中的 row id 选择注入行为。"""
    path = Path(root) / 'fake_worker.py'
    script = '\n'.join([
        'import json',
        'import pathlib',
        'import sys',
        'BODIES = json.loads(' + repr(json.dumps(bodies)) + ')',
        'config = json.loads(pathlib.Path(sys.argv[sys.argv.index("--config") + 1])'
        '.read_text(encoding="utf-8"))',
        'folder = pathlib.Path(config["attempt"])',
        'exec(BODIES[config["row"]["id"]], {"folder": folder})',
        ''])
    path.write_text(script, encoding='utf-8')
    return path


def write_attempt(batch, row, status, reason, complete=None, quality=None):
    folder = Path(batch) / 'attempts' / row['id']
    folder.mkdir(parents=True, exist_ok=True)
    collect.save(folder / 'status.json', {'id': row['id'], 'status': status, 'reason': reason})
    if complete is None:
        return folder
    record = {'complete': complete, 'wall_s': 0.25}
    if quality is not None:
        record['quality'] = {'passed': quality, 'checks': 2, 'reason': 'functional'}
    collect.save(folder / 'record.json', record)
    return folder


def tiny_protocol(job_timeout_s, worker='/collect.py'):
    return {'job_timeout_s': job_timeout_s, 'request_deadline_s': 1, 'output_tokens': 256,
            'context': 12288, 'port': 18140, 'log_verbosity': 4, 'draft_max': 3, 'retries': 0,
            'system_message': '只输出源码。', 'model_files': {'2B': 'a.gguf', '4B': 'b.gguf'},
            'worker': str(worker),
            'paths': {'chat': '/chat.py', 'effective': '/effective.py'}}


class FreezeTests(unittest.TestCase):
    def test_case_file_keeps_planned_shape(self):
        data = cases()
        self.assertEqual(len(data['groups']), 16)
        self.assertEqual(data['variants'], ['zh_plain', 'code_mixed', 'docstring'])
        counts = {}
        texts = []
        for group in data['groups']:
            counts[group['split']] = counts.get(group['split'], 0) + 1
            self.assertEqual(len(group['variants']), collect.VARIANT_COUNT)
            texts.extend(group['variants'].values())
            for test in group['tests']:
                self.assertIn('call' if 'call' in test else 'raises', test)
        self.assertEqual(counts, {'train': 8, 'dev': 4, 'test': 4})
        self.assertEqual(len(texts), 48)
        self.assertEqual(len(set(texts)), 48)

    def test_gold_values_match_the_independent_reference(self):
        for group in cases()['groups']:
            reference = REFERENCE[group['group']]
            for test in group['tests']:
                if 'call' in test:
                    name, *args = test['call']
                    self.assertEqual(name, reference.__name__.replace('ref_', ''))
                    with self.subTest(group=group['group'], call=test['call']):
                        self.assertEqual(clean(reference(*args)), clean(test['expect']))
                else:
                    name, *args = test['raises']
                    with self.subTest(group=group['group'], raises=test['raises']):
                        with self.assertRaises(ValueError):
                            reference(*args)

    def test_plan_links_each_pair_across_models_and_arms(self):
        rows = collect.build_plan(cases())
        self.assertEqual(len(rows), 192)
        self.assertEqual(len({row['id'] for row in rows}), 192)
        self.assertEqual(len({row['pair_id'] for row in rows}), 96)
        self.assertEqual({row['arm'] for row in rows}, {'direct', 'mtp'})
        self.assertEqual({row['model'] for row in rows}, {'2B', '4B'})
        splits = {}
        for row in rows:
            splits[row['split']] = splits.get(row['split'], 0) + 1
        self.assertEqual(splits, {'train': 96, 'dev': 48, 'test': 48})
        grouped = {}
        for row in rows:
            grouped.setdefault(row['pair_id'], []).append(row)
        self.assertEqual(len(grouped), 96)
        first_arms = 0
        patterns = {model: Counter() for model in ('2B', '4B')}
        for members in grouped.values():
            self.assertEqual(len(members), 2)
            self.assertEqual(len({member['case_id'] for member in members}), 1)
            self.assertEqual(len({member['model'] for member in members}), 1)
            self.assertEqual(len({member['text'] for member in members}), 1)
            first_arms += members[0]['arm'] == 'direct'
            patterns[members[0]['model']][members[0]['arm']] += 1
        self.assertEqual(first_arms, 48)
        self.assertEqual(patterns, {'2B': Counter({'direct': 24, 'mtp': 24}),
                                    '4B': Counter({'direct': 24, 'mtp': 24})})


class QualityTests(unittest.TestCase):
    def assess(self, source):
        with tempfile.TemporaryDirectory() as temp:
            return collect.assess(case_group('g01_chunk'), source, Path(temp))

    def test_reference_source_passes_every_gold_check(self):
        result = self.assess(GOOD_CHUNK)
        self.assertTrue(result['passed'], result)
        self.assertEqual(result['checks'], len(case_group('g01_chunk')['tests']))
        self.assertEqual(result['exit'], 0)
        self.assertEqual(result['stdout'], '')
        self.assertEqual(result['stderr'], '')

    def test_wrong_function_fails_the_gate(self):
        result = self.assess(WRONG_CHUNK)
        self.assertFalse(result['passed'])
        self.assertEqual(result['checks'], 0)
        self.assertEqual(result['exit'], 1)
        self.assertIn('AssertionError', result['reason'])

    def test_runaway_source_stops_at_the_time_limit(self):
        result = self.assess(RUNAWAY_CHUNK)
        self.assertFalse(result['passed'])
        self.assertIn('resource limit', result['reason'])

    def test_correct_values_with_input_mutation_fail(self):
        source = '''def chunk(items, size):
    if not isinstance(size, int) or size <= 0:
        raise ValueError('size')
    result = [items[i:i + size] for i in range(0, len(items), size)]
    items[:] = []
    return result
'''
        result = self.assess(source)
        self.assertFalse(result['passed'])
        self.assertIn('修改了输入', result['reason'])

    def test_harness_failure_is_not_a_quality_verdict(self):
        original = collect.HARNESS
        collect.HARNESS = 'raise SystemExit(1)\n'
        try:
            with self.assertRaises(RuntimeError):
                self.assess(GOOD_CHUNK)
        finally:
            collect.HARNESS = original

    def test_judge_internal_error_stops_without_model_verdict(self):
        faulty = collect.HARNESS.replace("    key = 'call' if 'call' in test else 'raises'",
                                        "    raise TypeError('injected judge fault')")
        with mock.patch.object(collect, 'HARNESS', faulty):
            with self.assertRaisesRegex(RuntimeError, 'result'):
                self.assess(GOOD_CHUNK)

    def test_quality_result_protocol_is_checked(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            with self.assertRaises(RuntimeError):
                collect.read_quality_result(folder, 1)
            (folder / 'result.json').write_text('{', encoding='utf-8')
            with self.assertRaises(RuntimeError):
                collect.read_quality_result(folder, 1)
            collect.save(folder / 'result.json',
                         {'stage': 'harness', 'passed': True, 'checks': 1})
            with self.assertRaises(RuntimeError):
                collect.read_quality_result(folder, 0)
            collect.save(folder / 'result.json',
                         {'stage': 'model', 'passed': True, 'checks': 1})
            with self.assertRaises(RuntimeError):
                collect.read_quality_result(folder, 2)
            self.assertEqual(collect.read_quality_result(folder, 0),
                             {'stage': 'model', 'passed': True, 'checks': 1})

    def test_two_code_blocks_are_rejected(self):
        with self.assertRaises(ValueError):
            collect.extract_source('```python\ndef f():\n    return 1\n```\n```python\ndef g():\n    return 2\n```')


def clean(value):
    if isinstance(value, (list, tuple)):
        return [clean(item) for item in value]
    return value


class ProtocolTests(unittest.TestCase):
    def test_payload_must_disable_thinking(self):
        payload = {'chat_template_kwargs': {'enable_thinking': False},
                   'cache_prompt': False, 'stream': True}
        self.assertEqual(collect.require_payload(dict(payload)), payload)
        for mutation in ({'chat_template_kwargs': {'enable_thinking': True}},
                         {'chat_template_kwargs': {}},
                         {'stream': False}):
            with self.subTest(mutation=mutation):
                with self.assertRaises(ValueError):
                    collect.require_payload(dict(payload, **mutation))

    def test_speculation_arguments_match_the_existing_launcher(self):
        self.assertEqual(collect.spec_args('direct', 3), [])
        self.assertEqual(collect.spec_args('mtp', 3),
                         ['--spec-type', 'draft-mtp', '--spec-draft-n-max', '3',
                          '--spec-draft-p-min', '0.0'])

    def test_draft_counts_are_gated_per_arm(self):
        def response(generated):
            return {'usage': {'prompt_tokens': 8, 'completion_tokens': 4,
                              'prompt_tokens_details': {'cached_tokens': 0}},
                    'timings': {'prompt_n': 8, 'predicted_n': 4, 'prompt_ms': 1.0,
                                'predicted_ms': 1.0, 'draft_n': generated,
                                'draft_n_accepted': 0},
                    'ttft_s': 0.1, 'wall_s': 0.2, 'server_slot': 0}
        collect.verify_metrics(response(0), 8, 256, 'direct')
        collect.verify_metrics(response(2), 8, 256, 'mtp')
        with self.assertRaises(ValueError):
            collect.verify_metrics(response(1), 8, 256, 'direct')
        with self.assertRaises(ValueError):
            collect.verify_metrics(response(0), 8, 256, 'mtp')

    def test_direct_arm_environment_disables_drafting(self):
        diagnostic = collect.load_tool('diagnostic')
        direct = collect.arm_environment(diagnostic, '/libs', 'direct')
        mtp = collect.arm_environment(diagnostic, '/libs', 'mtp')
        self.assertEqual(direct['SPINE_SPEC_MAX_ACTIVE'], '0')
        self.assertEqual(mtp['SPINE_SPEC_MAX_ACTIVE'], '1')
        self.assertEqual(direct['SPINE_SPEC_LOWACC'], '0')


class TruncationTests(unittest.TestCase):
    def test_capped_and_cut_answers_are_incomplete(self):
        self.assertEqual(collect.classify_response(
            {'finish_reason': 'length', 'usage': {'completion_tokens': 256}, 'answer': 'x'}, 256),
            (False, 'output_limit'))
        self.assertEqual(collect.classify_response(
            {'finish_reason': 'stop', 'usage': {'completion_tokens': 256}, 'answer': 'x'}, 256),
            (False, 'output_limit'))
        self.assertEqual(collect.classify_response(
            {'finish_reason': 'stop', 'usage': {'completion_tokens': 12}, 'answer': 'x',
             'reasoning_text': '思考'}, 256), (False, 'reasoning_text'))
        self.assertEqual(collect.classify_response(
            {'finish_reason': 'stop', 'usage': {'completion_tokens': 12}, 'answer': 'x',
             'reasoning_text': ''}, 256), (True, 'stop'))


class TimingTests(unittest.TestCase):
    def test_duration_mapping_is_independent_milliseconds(self):
        self.assertEqual(collect.duration_ms(0.375), 375.0)
        self.assertEqual(collect.duration_ms(2), 2000.0)
        self.assertEqual(collect.duration_ms(1.5) / collect.MS_PER_S, 1.5)
        for value in (True, 0, -1, 0.0, float('nan'), float('inf'), None, '1'):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    collect.duration_ms(value)

    def test_pair_times_use_the_millisecond_mapping(self):
        rows = [make_row(1, 'direct'), make_row(1, 'mtp')]
        with tempfile.TemporaryDirectory() as temp:
            write_attempt(temp, rows[0], 'passed', 'complete', True, True)
            write_attempt(temp, rows[1], 'failed', 'quality', True, False)
            entries = collect.collect_attempts(rows, temp)
            pairs, excluded = collect.build_pairs(entries, 256)
        self.assertEqual(excluded, [])
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]['id'], rows[0]['pair_id'])
        self.assertEqual(pairs[0]['direct_ms'], 250.0)
        self.assertEqual(pairs[0]['mtp_ms'], 250.0)
        self.assertTrue(pairs[0]['direct_quality'])
        self.assertFalse(pairs[0]['mtp_quality'])
        self.assertEqual(pairs[0]['output_tokens'], 256)


class BatchTests(unittest.TestCase):
    def test_injected_failures_keep_the_next_attempt_and_the_gate_false(self):
        rows = [make_row(1, 'direct'), make_row(1, 'mtp'),
                make_row(2, 'direct'), make_row(2, 'mtp'),
                make_row(3, 'direct'), make_row(3, 'mtp')]
        bodies = {
            rows[0]['id']: "import json\n(folder/'record.json').write_text(json.dumps({'complete': False}))\n"
                           "(folder/'outcome.json').write_text(json.dumps({'status': 'incomplete', 'reason': 'output_limit'}))\n",
            rows[1]['id']: 'import time\ntime.sleep(20)\n',
            rows[2]['id']: 'import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n',
            rows[3]['id']: "raise AssertionError('worker assertion')\n",
            rows[4]['id']: "import json\n(folder/'record.json').write_text(json.dumps("
                           "{'complete': True, 'wall_s': 0.25, "
                           "'quality': {'passed': False}}))\n"
                           "(folder/'outcome.json').write_text(json.dumps({'status': 'failed', 'reason': 'quality'}))\n"
                           "raise SystemExit(2)\n",
            rows[5]['id']: "import json\n(folder/'record.json').write_text(json.dumps("
                           "{'complete': True, 'wall_s': 0.25, "
                           "'quality': {'passed': True}}))\n"
                           "(folder/'outcome.json').write_text(json.dumps({'status': 'passed', 'reason': 'complete'}))\n"
                           "print('done')\n",
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            batch = root / 'batch'
            protocol = tiny_protocol(0.6, fake_worker(root, bodies))
            summary = collect.execute(rows, protocol, batch, pass_fds=())
            self.assertEqual([entry['status'] for entry in summary['attempts']],
                             ['incomplete', 'incomplete', 'failed', 'failed', 'failed', 'passed'])
            self.assertFalse(summary['batch_success'])
            self.assertEqual(summary['counts'],
                             {'passed': 1, 'failed': 3, 'incomplete': 2, 'blocked': 0,
                              'unattempted': 0})
            self.assertEqual(sum(summary['counts'].values()), len(rows))
            progress = json.loads((batch / 'progress.json').read_text())
            self.assertEqual(progress['settled'], 6)
            self.assertTrue((batch / 'attempts' / rows[0]['id'] / 'stdout.log').is_file())
            exit_status = json.loads(
                (batch / 'attempts' / rows[1]['id'] / 'exit-status.json').read_text())
            self.assertTrue(exit_status['timed_out'])
            self.assertEqual(json.loads((batch / 'attempts' / rows[2]['id']
                                         / 'exit-status.json').read_text())['returncode'], -9)

    def test_next_independent_attempt_runs_after_a_failure(self):
        rows = [make_row(1, 'direct'), make_row(1, 'mtp')]
        bodies = {rows[0]['id']: "raise AssertionError('boom')\n",
                  rows[1]['id']: "import json\n(folder/'record.json').write_text(json.dumps("
                                 "{'complete': True, 'wall_s': 0.25, "
                                 "'quality': {'passed': True}}))\n"
                                 "(folder/'outcome.json').write_text(json.dumps("
                                 "{'status': 'passed', 'reason': 'complete'}))\n"}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            batch = root / 'batch'
            protocol = tiny_protocol(5, fake_worker(root, bodies))
            summary = collect.execute(rows, protocol, batch, pass_fds=())
            self.assertEqual([entry['status'] for entry in summary['attempts']],
                             ['failed', 'passed'])
            self.assertFalse(summary['batch_success'])

    def test_evidence_must_match_the_reported_status(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            collect.save(folder / 'outcome.json', {'status': 'passed', 'reason': 'complete'})
            collect.save(folder / 'record.json',
                         {'complete': True, 'wall_s': 0.5,
                          'quality': {'passed': True}})
            self.assertIsNone(collect.evidence_problem(folder, 'passed'))
            collect.save(folder / 'outcome.json', {'status': 'failed', 'reason': 'quality'})
            self.assertEqual(collect.evidence_problem(folder, 'passed'),
                             {'status': 'failed', 'reason': 'outcome_differs'})
            collect.save(folder / 'outcome.json', {'status': 'passed', 'reason': 'complete'})
            collect.save(folder / 'record.json',
                         {'complete': False, 'wall_s': 0.5,
                          'quality': {'passed': True}})
            self.assertEqual(collect.evidence_problem(folder, 'passed'),
                             {'status': 'failed', 'reason': 'record_incomplete'})
            collect.save(folder / 'record.json',
                         {'complete': True, 'wall_s': 0.5,
                          'quality': {'passed': False}})
            self.assertEqual(collect.evidence_problem(folder, 'passed'),
                             {'status': 'failed', 'reason': 'quality_status_differs'})
            collect.save(folder / 'record.json',
                         {'complete': True, 'wall_s': 0, 'quality': {'passed': True}})
            self.assertEqual(collect.evidence_problem(folder, 'passed'),
                             {'status': 'failed', 'reason': 'timing_invalid'})
            (folder / 'record.json').unlink()
            self.assertEqual(collect.evidence_problem(folder, 'passed'),
                             {'status': 'failed', 'reason': 'record_absent'})
            collect.save(folder / 'record.json',
                         {'complete': True, 'wall_s': 0.5,
                          'quality': {'passed': True}})
            self.assertEqual(collect.evidence_problem(folder, 'failed'),
                             {'status': 'failed', 'reason': 'outcome_differs'})
            collect.save(folder / 'outcome.json', {'status': 'failed', 'reason': 'quality'})
            collect.save(folder / 'record.json',
                         {'complete': True, 'wall_s': 0.5,
                          'quality': {'passed': False}})
            self.assertIsNone(collect.evidence_problem(folder, 'failed'))
            (folder / 'record.json').unlink()
            collect.save(folder / 'outcome.json', {'status': 'incomplete', 'reason': 'timeout'})
            self.assertIsNone(collect.evidence_problem(folder, 'incomplete'))
            (folder / 'outcome.json').unlink()
            self.assertIsNone(collect.evidence_problem(folder, 'incomplete'))

    def test_pairs_exclude_incomplete_arms_and_report_counts_them(self):
        rows = [make_row(1, 'direct'), make_row(1, 'mtp'),
                make_row(2, 'direct'), make_row(2, 'mtp')]
        rows[2]['pair_id'] = rows[3]['pair_id']
        with tempfile.TemporaryDirectory() as temp:
            batch = Path(temp)
            write_attempt(batch, rows[0], 'failed', 'quality', True, False)
            write_attempt(batch, rows[1], 'failed', 'quality', True, False)
            write_attempt(batch, rows[2], 'incomplete', 'output_limit', False)
            write_attempt(batch, rows[3], 'passed', 'complete', True, True)
            entries = collect.collect_attempts(rows, batch)
            pairs, excluded = collect.build_pairs(entries, 256)
            self.assertEqual(len(pairs), 1)
            self.assertEqual(pairs[0]['direct_quality'], False)
            self.assertEqual(pairs[0]['mtp_quality'], False)
            self.assertEqual(excluded, [{'id': rows[2]['pair_id'],
                                         'reason': 'attempt_incomplete:output_limit'}])
            protocol = {'planned_attempts': 4, 'planned_pairs': 2, 'output_tokens': 256,
                        'models': ['2B'], 'arms': ['direct', 'mtp'], 'variants': ['zh_plain'],
                        'request_deadline_s': 1, 'job_timeout_s': 2, 'retries': 0,
                        'context': 12288, 'port': 18140, 'split_group_counts': {'train': 8},
                        'timing': 'wall_s'}
            summary = {'planned': 4, 'settled': 4, 'batch_success': False,
                       'counts': {'passed': 2, 'failed': 1, 'incomplete': 1, 'blocked': 0,
                                  'unattempted': 0}}
            report = collect.build_report(protocol, summary, pairs, excluded, entries)
            self.assertEqual(report['planned_attempts'], 4)
            self.assertEqual(report['pairs']['exported'], 1)
            self.assertEqual(report['pairs']['quality_false'], 1)
            self.assertEqual(sum(report['counts'].values()), report['planned_attempts'])
            manifest = collect.build_manifest(entries)
            self.assertEqual([row['id'] for row in manifest], [row['id'] for row in rows])
            self.assertIn('status.json', manifest[0]['files'])
            self.assertIn('record.json', manifest[0]['files'])
            self.assertEqual(manifest[2]['status'], 'incomplete')
            self.assertIn('status.json', manifest[3]['files'])

    def test_report_rejects_a_count_mismatch(self):
        protocol = {'planned_attempts': 4, 'planned_pairs': 2, 'output_tokens': 256,
                    'models': ['2B'], 'arms': ['direct'], 'variants': ['zh_plain'],
                    'request_deadline_s': 1, 'job_timeout_s': 2, 'retries': 0,
                    'context': 12288, 'port': 18140, 'split_group_counts': {'train': 8},
                    'timing': 'wall_s'}
        summary = {'planned': 4, 'settled': 3, 'batch_success': False,
                   'counts': {'passed': 1, 'failed': 1, 'incomplete': 1, 'blocked': 0,
                              'unattempted': 0}}
        with self.assertRaises(ValueError):
            collect.build_report(protocol, summary, [], [], [])


class PrepareTests(unittest.TestCase):
    def fixture(self, root):
        (root / 'models').mkdir()
        (root / 'spert').mkdir()
        (root / 'tcm').mkdir()
        for name in ('llama-server', 'chat.py', 'effective.py', 'build-receipt.json'):
            (root / name).write_text('x\n')
        (root / 'manifest.json').write_text(json.dumps({'models': {
            name: {'filename': name + '.gguf', 'sha256': '0' * 64} for name in ('2B', '4B')}}))

    def arguments(self, root, output):
        return argparse.Namespace(
            output=str(output), cases=str(CASES), server=str(root / 'llama-server'),
            models=str(root / 'models'), spert=str(root / 'spert'), tcm=str(root / 'tcm'),
            manifest=str(root / 'manifest.json'),
            build_receipt=str(root / 'build-receipt.json'), chat=str(root / 'chat.py'),
            effective=str(root / 'effective.py'))

    def test_prepare_freezes_plan_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.fixture(root)
            output = root / 'job'
            self.assertEqual(collect.prepare(self.arguments(root, output)), 0)
            protocol = json.loads((output / 'protocol.json').read_text())
            rows = collect.read_lines(output / 'plan.jsonl')
            tools = json.loads((output / 'tools.json').read_text())
            self.assertEqual(protocol['retries'], 0)
            self.assertEqual(protocol['planned_attempts'], 192)
            self.assertEqual(protocol['planned_pairs'], 96)
            self.assertEqual(protocol['output_tokens'], 256)
            self.assertEqual(protocol['worker'], str(Path(collect.__file__).resolve()))
            self.assertEqual(len(rows), 192)
            self.assertEqual(collect.plan_digest(rows), protocol['plan_sha256'])
            self.assertEqual(collect.tools_digest(tools), protocol['tools_sha256'])
            paths = {name: Path(value) for name, value in protocol['paths'].items()}
            self.assertEqual(collect.tool_hashes(paths), tools)
            self.assertEqual(set(tools), {'diagnostic', 'batch_controller', 'quality', 'chat',
                                          'effective', 'cases'})
            self.assertEqual(protocol['model_files'],
                             {'2B': '2B.gguf', '4B': '4B.gguf'})
            with self.assertRaises(ValueError):
                collect.prepare(self.arguments(root, output))

    def test_frozen_plan_exports_96_pairs_and_keeps_every_attempt(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.fixture(root)
            output = root / 'job'
            self.assertEqual(collect.prepare(self.arguments(root, output)), 0)
            protocol = json.loads((output / 'protocol.json').read_text())
            rows = collect.read_lines(output / 'plan.jsonl')
            batch = root / 'batch'
            for row in rows:
                folder = batch / 'attempts' / row['id']
                folder.mkdir(parents=True)
                status = {'id': row['id'], 'status': 'passed', 'reason': 'complete'}
                record = {'complete': True, 'wall_s': 0.5, 'completion_tokens': 12,
                          'draft_n': 0 if row['arm'] == 'direct' else 2,
                          'draft_n_accepted': 0 if row['arm'] == 'direct' else 1,
                          'quality': {'passed': True}}
                if row['case_id'] == rows[0]['case_id'] and row['model'] == '2B' \
                        and row['arm'] == 'direct':
                    status = {'id': row['id'], 'status': 'incomplete', 'reason': 'output_limit'}
                    record = {'complete': False, 'quality': None}
                collect.save(folder / 'status.json', status)
                collect.save(folder / 'record.json', record)
            entries = collect.collect_attempts(rows, batch)
            pairs, excluded = collect.build_pairs(entries, protocol['output_tokens'])
            collect.save_lines(batch / 'pairs.jsonl', pairs)
            exported = collect.read_lines(batch / 'pairs.jsonl')
            self.assertEqual(len(exported), 95)
            self.assertEqual(excluded, [{'id': rows[0]['pair_id'],
                                         'reason': 'attempt_incomplete:output_limit'}])
            self.assertEqual(set(exported[0]), {'id', 'group', 'split', 'text', 'model',
                'output_tokens', 'direct_ms', 'mtp_ms', 'direct_quality', 'mtp_quality'})
            self.assertEqual(exported[0]['direct_ms'], 500.0)
            self.assertEqual(exported[0]['output_tokens'], 256)
            self.assertTrue(all(pair['split'] in ('train', 'dev', 'test') for pair in exported))
            summary = {'planned': 192, 'settled': 192, 'batch_success': False,
                       'counts': {'passed': 191, 'failed': 0, 'incomplete': 1, 'blocked': 0,
                                  'unattempted': 0}}
            report = collect.build_report(protocol, summary, pairs, excluded, entries)
            self.assertEqual(report['planned_attempts'], 192)
            self.assertEqual(sum(report['counts'].values()), 192)
            self.assertEqual(report['pairs']['exported'], 95)
            self.assertEqual(sum(report['split_pairs'].values()), 95)
            self.assertEqual(report['split_attempts']['train'],
                             {'passed': 95, 'incomplete': 1})
            metadata = collect.build_pair_metadata(pairs, entries)
            self.assertEqual(len(metadata), 95)
            self.assertEqual(metadata[0]['direct']['completion_tokens'], 12)
            self.assertEqual(metadata[0]['mtp']['draft_n'], 2)
            self.assertEqual(metadata[0]['mtp']['draft_n_accepted'], 1)
            evidence = batch / 'attempts' / rows[1]['id']
            (evidence / 'props.json').write_text('{}', encoding='utf-8')
            (evidence / 'quality').mkdir()
            (evidence / 'quality' / 'result.json').write_text('{}', encoding='utf-8')
            manifest = collect.build_manifest(entries)
            self.assertEqual(len(manifest), 192)
            self.assertIn('props.json', manifest[1]['files'])
            self.assertIn('quality/result.json', manifest[1]['files'])

    def test_prepare_rejects_a_case_file_with_another_shape(self):
        with tempfile.TemporaryDirectory() as temp:
            broken = Path(temp) / 'cases.json'
            data = json.loads(CASES.read_text())
            data['groups'][0]['split'] = 'holdout'
            broken.write_text(json.dumps(data, ensure_ascii=False))
            with self.assertRaises(ValueError):
                collect.read_cases(broken)


if __name__ == '__main__':
    unittest.main()

"""检查一键演示的参数冻结、判定、失败隔离、进程归属与实时输出。"""
import argparse
import fcntl
import importlib.util
import io
import json
import os
from pathlib import Path
import select
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from contextlib import redirect_stdout

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DEMO = HERE / 'demo.py'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


demo = load('demo_under_test', DEMO)
batch = load('batch_under_test', REPO / 'spacemit/bench/mtp-r3/batch_controller.py')


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


class Fixture:
    """按交付包结构创建临时 bundle、lib、模型目录与 kit。"""

    def __init__(self, base):
        self.base = Path(base)
        self.bundle = self.base / 'code-and-scripts'
        self.lib = self.base / 'lib'
        self.models = self.base / 'models'
        self.kit = self.base / 'kit'
        self.runs = self.base / 'runs'
        package = self.bundle / 'runtime/package'
        build = self.bundle / 'runtime/build'
        for folder in (package, build / 'bin', self.lib, self.models, self.kit):
            folder.mkdir(parents=True)
        shutil.copy2(HERE / 'deploy.py', self.bundle / 'deploy.py')
        shutil.copy2(HERE / 'rss-watch.py', self.bundle / 'rss-watch.py')
        (self.bundle / 'deploy.sh').write_text(
            '#!/usr/bin/env bash\nexec python3 "$(dirname "$0")/deploy.py" "$@"\n')
        (package / 'with-lock.sh').write_text('#!/usr/bin/env bash\nexec "$@"\n')
        (package / 'start.py').write_text('# fixture\n')
        (build / 'build-receipt.json').write_text('{}\n')
        (build / 'bin/llama-server').write_text('# fixture\n')
        self.binary = build / 'bin/llama-server'
        self.policy = {'version': 'test', 'config': {'mask': 3, 'threads': 4, 'ubatch': 32},
                       'context': 12288}
        (package / 'default-policy.json').write_text(json.dumps(self.policy) + '\n')
        self.files = {'2B': 'model-2b.gguf', '4B': 'model-4b.gguf'}
        self.shas = {'2B': '1' * 64, '4B': '2' * 64}
        (package / 'manifest.json').write_text(json.dumps({'version': 'test', 'models': {
            name: {'filename': self.files[name], 'sha256': self.shas[name]}
            for name in self.files}}) + '\n')
        for name in self.files:
            (self.models / self.files[name]).write_text('weights\n')
        (self.kit / 'report-page-6.txt').write_text(
            '历史性能报告\n2B: TTFT 0.42 s, decode 18.5 tok/s\n4B: TTFT 0.61 s, decode 9.7 tok/s\n')
        for name, source in (('batch_controller.py', REPO / 'spacemit/bench/mtp-r3/batch_controller.py'),
                             ('effective.py', REPO / 'spacemit/bench/final-default/effective.py'),
                             ('chat.py', REPO / 'spacemit/serve/cached-document-chat.py')):
            os.symlink(source, self.lib / name)

    def args(self, *extra):
        return ['--bundle', str(self.bundle), '--models', str(self.models),
                '--lib-dir', str(self.lib), '--kit', str(self.kit),
                '--runs', str(self.runs), *extra]

    def namespace(self):
        return argparse.Namespace(bundle=self.bundle, models=self.models, lib_dir=self.lib,
                                  kit=self.kit, runs=self.runs)

    def snapshot(self):
        rows = []
        for path in sorted(self.base.rglob('*')):
            if path.is_file():
                info = path.stat()
                rows.append((str(path.relative_to(self.base)), info.st_size, info.st_mtime_ns))
        return rows


class DemoCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.fixture = Fixture(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def run_demo(self, *arguments):
        return subprocess.run([sys.executable, str(DEMO), *arguments],
                              capture_output=True, text=True, timeout=180)


class CheckTests(DemoCase):
    def test_check_is_read_only_and_starts_no_model(self):
        before = self.fixture.snapshot()
        result = self.run_demo(*self.fixture.args('--check'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('检查通过', result.stdout)
        self.assertFalse(self.fixture.runs.exists(), '--check 创建了运行目录')
        self.assertEqual(self.fixture.snapshot(), before, '--check 改写了文件')
        servers = [pid for pid, (_, argv) in demo.process_table().items()
                   if argv[:1] == [str(self.fixture.binary)]]
        self.assertEqual(servers, [], '--check 启动了服务器进程')

    def test_check_names_each_missing_file(self):
        (self.fixture.kit / 'report-page-6.txt').unlink()
        (self.fixture.lib / 'chat.py').unlink()
        result = self.run_demo(*self.fixture.args('--check'))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('report-page-6.txt', result.stderr)
        self.assertIn('chat.py', result.stderr)

    def test_check_rejects_lib_without_stream_path(self):
        (self.fixture.lib / 'chat.py').unlink()
        (self.fixture.lib / 'chat.py').write_text(
            'def complete(url, payload, timeout, display=True):\n    return {}\n')
        result = self.run_demo(*self.fixture.args('--check'))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('stream_path', result.stderr)

    def test_check_rejects_bad_policy_and_manifest(self):
        package = self.fixture.bundle / 'runtime/package'
        (package / 'default-policy.json').write_text(json.dumps(
            {'config': {'mask': 3, 'threads': 'four', 'ubatch': 32}, 'context': 12288}))
        result = self.run_demo(*self.fixture.args('--check'))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('必须是整数', result.stderr)
        fixture = self.fixture
        (package / 'default-policy.json').write_text(json.dumps(fixture.policy))
        (package / 'manifest.json').write_text(json.dumps({'models': {
            '2B': {'filename': fixture.files['2B'], 'sha256': '00'}}}))
        result = self.run_demo(*self.fixture.args('--check'))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('模型项无效', result.stderr)


class PlanTests(DemoCase):
    def test_frozen_parameters_have_one_definition(self):
        self.assertEqual(demo.PLAN, {
            'models': ['2B', '4B'], 'startup_s': 240, 'request_s': 180, 'job_s': 600,
            'cleanup_s': 30, 'max_tokens': 96, 'retries': 0, 'port': 18080,
            'progress_s': 10, 'report_lines': 18, 'report_pause_s': 3})

    def test_specs_come_from_policy_and_manifest(self):
        engine = demo.prepare(self.fixture.namespace())
        run_dir = self.fixture.runs / 'demo-20260101_000000'
        specs = demo.build_specs(engine, run_dir, '20260101_000000', 9)
        self.assertEqual([spec['model'] for spec in specs], ['2B', '4B'])
        for spec, name in zip(specs, ('2B', '4B')):
            self.assertEqual(spec['model_path'],
                             str(self.fixture.models / self.fixture.files[name]))
            self.assertEqual(spec['model_sha256'], self.fixture.shas[name])
            self.assertEqual(spec['max_tokens'], 96)
            self.assertEqual(spec['port'], 18080)
            self.assertEqual((spec['startup_s'], spec['request_s'], spec['cleanup_s'],
                              spec['job_s'], spec['retries']), (240, 180, 30, 600, 0))
            self.assertTrue(spec['session'].startswith('k1demo_' + name.lower() + '_'))
        jobs = demo.build_jobs(specs)
        self.assertEqual([job['id'] for job in jobs], ['2B', '4B'])
        self.assertEqual([job['timeout_s'] for job in jobs], [600, 600])
        for job, spec in zip(jobs, specs):
            self.assertEqual(job['argv'][:3], [sys.executable, str(DEMO), '--worker'])
            self.assertEqual(json.loads(job['argv'][3]), spec, '冻结参数与作业不一致')


    def test_one_missing_model_does_not_remove_the_other_job(self):
        (self.fixture.models / self.fixture.files['2B']).unlink()
        engine = demo.prepare(self.fixture.namespace())
        specs = demo.build_specs(engine, self.fixture.runs / 'missing', 'missing', 1)
        self.assertEqual([row['model'] for row in specs], ['2B', '4B'])
        self.assertFalse(Path(specs[0]['model_path']).exists())
        self.assertTrue(Path(specs[1]['model_path']).is_file())

    def test_freezes_before_first_job_and_finalizes_interruption(self):
        engine = demo.prepare(self.fixture.namespace())
        def interrupted_run(jobs, output, *, before, after, pass_fds):
            output.mkdir(parents=True)
            (output / 'attempts' / '2B').mkdir(parents=True)
            before(jobs[0])
            frozen = json.loads((output / 'params.json').read_text())
            request = json.loads((output / 'attempts/2B/request.json').read_text())
            self.assertEqual(frozen['plan']['max_tokens'], 96)
            self.assertEqual(frozen['gold']['capital'], ['paris'])
            self.assertIs(request['cache_prompt'], False)
            (output / 'attempts/2B/response.sse').write_bytes(b'data: partial\n')
            raise KeyboardInterrupt
        with mock.patch.object(demo, 'prepare', return_value=engine), \
             mock.patch.object(demo, 'before', return_value=None), \
             mock.patch.object(engine['batch'], 'run', side_effect=interrupted_run), \
             mock.patch.object(demo.signal, 'signal'), \
             mock.patch.dict(os.environ, {'TMUX': 'test'}), redirect_stdout(io.StringIO()):
            self.assertEqual(demo.main(self.fixture.args()), 130)
        run = next(self.fixture.runs.glob('demo-*'))
        summary = json.loads((run / 'summary.json').read_text())
        self.assertFalse(summary['batch_success'])
        self.assertEqual(summary['counts'], {'passed': 0, 'failed': 0, 'incomplete': 1,
                                             'blocked': 0, 'unattempted': 1})
        self.assertEqual(sum(summary['counts'].values()), 2)
        self.assertEqual((run / 'exit-status.txt').read_text().strip(), '130')
        self.assertEqual((run / 'attempts/2B/response.sse').read_bytes(), b'data: partial\n')


class GradeTests(unittest.TestCase):
    def test_accepts_independent_gold(self):
        for answer in ('{"capital": "Paris", "country": "France", "landmark": "Eiffel Tower"}',
                       '{"landmark": "Tour Eiffel", "country": "france", "capital": " paris "}',
                       '{"capital": "PARIS", "country": "  France  ", "landmark": "tour eiffel"}'):
            self.assertEqual(demo.grade(answer, 'stop'), ('passed', 'passed'), answer)

    def test_rejects_wrong_quality(self):
        self.assertEqual(demo.grade(
            '{"capital": "Lyon", "country": "France", "landmark": "Eiffel Tower"}', 'stop'),
            ('failed', 'answer_value_capital'))
        self.assertEqual(demo.grade(
            '{"capital": "Paris", "country": "France", "landmark": "Eiffel Tower", "x": "y"}',
            'stop'), ('failed', 'answer_keys'))
        self.assertEqual(demo.grade(
            '{"capital": 1, "country": "France", "landmark": "Eiffel Tower"}', 'stop'),
            ('failed', 'answer_types'))
        self.assertEqual(demo.grade('{"capital": "Paris"}', 'stop'), ('failed', 'answer_keys'))

    def test_rejects_truncation(self):
        self.assertEqual(demo.grade('{"capital": "Paris", "country": "Fra', 'stop'),
                         ('failed', 'answer_not_json'))
        self.assertEqual(demo.grade(
            '{"capital": "Paris", "country": "France", "landmark": "Eiffel Tower"}', 'length'),
            ('incomplete', 'finish_reason=length'))
        self.assertEqual(demo.grade(
            '{"capital": "Paris", "country": "France", "landmark": "Eiffel Tower"}', None),
            ('incomplete', 'finish_reason=None'))

    def test_request_body_contract(self):
        spec = {'max_tokens': 96, 'model_path': '/models/model-2b.gguf'}
        payload = demo.request_body(spec, 'local')
        self.assertEqual(payload, {
            'model': 'local',
            'messages': [{'role': 'system',
                          'content': 'Return one JSON object in English. Do not include other text.'},
                         {'role': 'user', 'content':
                          'Give the capital of France and its country. Use exactly the keys '
                          'capital, country, and landmark. Set landmark to the name of the '
                          'Eiffel Tower.'}],
            'response_format': {'type': 'json_object'}, 'temperature': 0, 'seed': 42,
            'max_tokens': 96, 'cache_prompt': False, 'stream': True,
            'stream_options': {'include_usage': True}, 'verbose': True,
            'chat_template_kwargs': {'enable_thinking': False}})

    def test_actual_metrics_and_invalid_values(self):
        good = {'ttft_s': .25, 'wall_s': 2.25,
                'timings': {'predicted_per_second': 4.0}}
        self.assertEqual(demo.validate_metrics(good), 4.0)
        for value in (None, 0, -1, float('nan'), float('inf'), True):
            row = {**good, 'timings': {'predicted_per_second': value}}
            with self.assertRaises(ValueError):
                demo.validate_metrics(row)
        with self.assertRaises(KeyError):
            demo.validate_metrics({**good, 'timings': {}})
        with self.assertRaises(ValueError):
            demo.validate_metrics({**good, 'ttft_s': 3})

    def test_health_requires_ok_body(self):
        for body, expected in ((b'{"status":"error"}', None),
                               (b'{}', None), (b'{"status":"ok"}', {'status': 'ok'})):
            response = io.BytesIO(body)
            response.status = 200
            with mock.patch.object(demo.urllib.request, 'urlopen', return_value=response):
                self.assertEqual(demo.healthy('http://127.0.0.1:18080'), expected)

    def test_request_has_absolute_deadline_and_keeps_partial_output(self):
        class Slow:
            @staticmethod
            def complete(url, payload, timeout, *, display, stream_path):
                with stream_path.open('xb') as stream:
                    while True:
                        stream.write(b'data: partial\n')
                        stream.flush()
                        time.sleep(.02)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'response.sse'
            started = time.monotonic()
            with self.assertRaises(TimeoutError):
                demo.request_once(Slow, 'http://127.0.0.1', {}, .15, output)
            self.assertLess(time.monotonic() - started, 1)
            self.assertTrue(output.read_bytes().startswith(b'data: partial'))

    def test_report_is_shown_verbatim(self):
        path = Path('/kit/report-page-6.txt')
        text = '第一行\n2B: TTFT 0.42 s\n末行'
        stream = io.StringIO()
        with redirect_stdout(stream):
            demo.print_report(path, text)
        self.assertIn(text + '\n', stream.getvalue())
        self.assertIn(str(path), stream.getvalue())


class ControllerTests(unittest.TestCase):
    """真实子进程注入失败，检查隔离、计数合计与总门禁。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / 'batch'

    def tearDown(self):
        self.temp.cleanup()

    def job(self, name, code, timeout=60):
        return {'id': name, 'argv': [sys.executable, '-c', code, str(self.root / 'attempts' / name)],
                'timeout_s': timeout, 'dependency': ''}

    def test_failures_do_not_stop_independent_jobs(self):
        truncate = ('import sys\n'
                    'open(sys.argv[1] + "/outcome.json", "w").write(\'{"status": "pas\')')
        jobs = [
            self.job('crash', 'import os\nos._exit(3)'),
            self.job('timeout', 'import time\ntime.sleep(30)', timeout=1),
            self.job('assert', 'raise AssertionError("injected")'),
            self.job('truncate', truncate),
            self.job('passed', 'import json, sys\n'
                      'open(sys.argv[1] + "/outcome.json", "w").write(json.dumps({"status": "passed", "reason": "ok"}))'),
        ]
        summary = batch.run(jobs, self.root)
        statuses = {item['id']: item['status'] for item in summary['attempts']}
        self.assertEqual(statuses, {'crash': 'failed', 'timeout': 'incomplete',
                                    'assert': 'failed', 'truncate': 'failed',
                                    'passed': 'passed'})
        self.assertEqual(summary['counts'], {'passed': 1, 'failed': 3, 'incomplete': 1,
                                             'blocked': 0, 'unattempted': 0})
        self.assertEqual(sum(summary['counts'].values()), summary['planned'])
        self.assertFalse(summary['batch_success'])
        self.assertNotEqual(batch.exit_code(summary), 0)
        progress = json.loads((self.root / 'progress.json').read_text())
        self.assertEqual(progress['settled'], 5)
        self.assertEqual(progress['planned'], 5)
        for name in ('crash', 'timeout', 'assert', 'truncate'):
            self.assertTrue((self.root / 'attempts' / name / 'status.json').is_file(), name)

    def test_blocked_job_keeps_evidence_and_gate(self):
        jobs = [self.job('blocked', 'import sys\nsys.exit(99)'),
                self.job('passed', 'import json, sys\n'
                         'open(sys.argv[1] + "/outcome.json", "w").write(json.dumps({"status": "passed", "reason": "ok"}))')]

        def before(job):
            return {'status': 'blocked', 'reason': 'shared_lock_held',
                    'evidence': {'lock': '/tmp/shared.lock'}} if job['id'] == 'blocked' else None

        summary = batch.run(jobs, self.root, before=before)
        blocked = summary['attempts'][0]
        self.assertEqual((blocked['status'], blocked['reason']), ('blocked', 'shared_lock_held'))
        self.assertEqual(blocked['evidence'], {'lock': '/tmp/shared.lock'})
        self.assertEqual(summary['attempts'][1]['status'], 'passed')
        self.assertEqual(summary['counts']['blocked'], 1)
        self.assertFalse(summary['batch_success'])


class MirrorTests(unittest.TestCase):
    """检查 pass_fds 实时镜像：日志与终端 fd 同时收到输出。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / 'batch'

    def tearDown(self):
        self.temp.cleanup()

    def test_output_arrives_while_the_job_runs(self):
        code = ('import sys, time\n'
                'sys.path.insert(0, %r)\n'
                'import demo\n'
                'demo.mirror(int(sys.argv[1]))\n'
                'print("FIRST-LINE", flush=True)\n'
                'time.sleep(1.5)\n'
                'print("SECOND-LINE", flush=True)\n'
                'sys.stderr.write("ERR-LINE\\n")\n') % str(HERE)
        read_fd, write_fd = os.pipe()
        job = {'id': 'mirror', 'argv': [sys.executable, '-c', code, str(write_fd)],
               'timeout_s': 60, 'dependency': ''}
        box = {}

        def run():
            box['summary'] = batch.run([job], self.root, pass_fds=(write_fd,))

        thread = threading.Thread(target=run)
        thread.start()
        data, seen_alive = b'', None
        try:
            while True:
                ready, _, _ = select.select([read_fd], [], [], 0.1)
                if ready:
                    chunk = os.read(read_fd, 65536)
                    if not chunk:
                        break
                    data += chunk
                    if seen_alive is None and b'FIRST-LINE' in data:
                        seen_alive = thread.is_alive()
                elif not thread.is_alive():
                    break
        finally:
            thread.join(timeout=60)
            os.close(read_fd)
            os.close(write_fd)
        self.assertIs(seen_alive, True, '首行输出在作业结束之后才到达')
        self.assertIn(b'SECOND-LINE', data)
        self.assertIn(b'ERR-LINE', data)
        attempt = self.root / 'attempts/mirror'
        self.assertIn('FIRST-LINE', (attempt / 'stdout.log').read_text())
        self.assertIn('SECOND-LINE', (attempt / 'stdout.log').read_text())
        self.assertIn('ERR-LINE', (attempt / 'stderr.log').read_text())
        self.assertEqual(box['summary']['attempts'][0]['status'], 'failed')


class LaunchRecordTests(unittest.TestCase):
    def spec(self):
        return {'model': '2B', 'model_path': '/m/model-2b.gguf', 'model_sha256': '1' * 64,
                'bundle': '/bundle', 'port': 18080}

    def record(self):
        return {'model': '2B', 'model_sha256': '1' * 64,
                'argv': ['/bundle/runtime/build/bin/llama-server', '-m', '/m/model-2b.gguf',
                         '--alias', 'local', '--port', '18080']}

    def test_accepts_own_record(self):
        self.assertIsNone(demo.launch_problem(self.record(), self.spec()))

    def test_rejects_other_model_or_port(self):
        spec = self.spec()
        wrong = self.record()
        wrong['model_sha256'] = '2' * 64
        self.assertEqual(demo.launch_problem(wrong, spec), 'launch_model_mismatch')
        wrong = self.record()
        wrong['argv'][-1] = '18081'
        self.assertEqual(demo.launch_problem(wrong, spec), 'launch_argv_mismatch')
        self.assertEqual(demo.launch_problem('text', spec), 'launch_record_invalid')


@unittest.skipUnless(shutil.which('tmux') and shutil.which('ss'), '需要 tmux 与 ss')
class OwnershipTests(DemoCase):
    """检查共用锁、端口探测与只结束本次启动的进程。"""

    def setUp(self):
        super().setUp()
        self.session = 'demo_test_%d' % os.getpid()
        self.port = str(free_port())
        self.sessions = []

    def tearDown(self):
        for session in self.sessions:
            subprocess.run(['tmux', 'kill-session', '-t', '=' + session],
                           capture_output=True)
        super().tearDown()

    def spec(self, model='2B'):
        engine = demo.prepare(self.fixture.namespace())
        spec = demo.build_specs(engine, self.fixture.runs / 'demo-x', 'x', 1)[0 if model == '2B' else 1]
        spec.update(session=self.session, deploy_dir=str(self.fixture.runs), port=int(self.port),
                    lock=str(self.fixture.base / 'shared.lock'))
        return spec

    def start_fake(self, spec, deployment=True, session=None):
        session = session or spec['session']
        run = Path(spec['deploy_dir']) / session
        run.mkdir(parents=True, exist_ok=True)
        if deployment:
            (run / 'deployment.json').write_text(json.dumps(
                {'bundle': spec['bundle'], 'model': spec['model_path'], 'session': session,
                 'run': str(run)}))
        if subprocess.run(['tmux', 'has-session', '-t', '=' + session],
                          capture_output=True).returncode == 0:
            subprocess.run(['tmux', 'kill-session', '-t', '=' + session], check=True)
        script = self.fixture.base / (session + '.sh')
        script.write_text(
            '#!/usr/bin/env bash\n'
            '( echo $BASHPID > "$4/pid"; exec -a "$1" python3 -c "import time; time.sleep(120)" '
            '"$2" --port "$3" )\n'
            'printf "0\\n" > "$4/exit-status"\n'
            'printf "{}\\n" > "$4/rss-summary.json"\n')
        subprocess.run(['tmux', 'new-session', '-d', '-s', session, '-c', str(self.fixture.base),
                        'bash %s %s %s %s %s' % (shlex.quote(str(script)),
                                                  shlex.quote(str(self.fixture.binary)),
                                                  shlex.quote(spec['model_path']), self.port,
                                                  shlex.quote(str(run)))], check=True)
        self.sessions.append(session)
        for _ in range(100):
            pid_file = run / 'pid'
            if pid_file.is_file() and pid_file.read_text().strip():
                return int(pid_file.read_text().strip())
            time.sleep(0.05)
        self.fail('模拟服务器没有启动')

    def test_stops_only_its_own_server(self):
        spec = self.spec()
        own = self.start_fake(spec)
        other_session = self.session + '_other'
        other = self.start_fake(dict(spec, session=other_session), deployment=False,
                                session=other_session)
        self.assertTrue(Path('/proc', str(own)).is_dir())
        self.assertIsNone(demo.stop_owned(spec))
        self.assertFalse(Path('/proc', str(own)).is_dir(), '本次启动的服务器没有被结束')
        self.assertTrue(Path('/proc', str(other)).is_dir(), '结束了其他会话的进程')
        self.assertIsNotNone(demo.pane_pid(other_session), '其他 tmux 会话被关闭了')

    def test_cleanup_finds_server_after_an_empty_initial_scan(self):
        spec = self.spec()
        self.start_fake(spec)
        original = demo.owned_pids
        calls = []
        def delayed(*args):
            calls.append(True)
            return [] if len(calls) == 1 else original(*args)
        with mock.patch.object(demo, 'owned_pids', side_effect=delayed):
            self.assertIsNone(demo.stop_owned(spec))
        self.assertGreaterEqual(len(calls), 2)

    def test_missing_rss_summary_does_not_fail_cleanup(self):
        spec = self.spec()
        self.start_fake(spec)
        original = Path.is_file
        def missing_rss(path):
            return False if path.name == 'rss-summary.json' else original(path)
        with mock.patch.object(Path, 'is_file', missing_rss):
            self.assertIsNone(demo.stop_owned(spec))

    def test_refuses_cleanup_without_deployment_record(self):
        spec = self.spec()
        own = self.start_fake(spec, deployment=False)
        self.assertIsNone(demo.stop_owned(spec))
        self.assertTrue(Path('/proc', str(own)).is_dir(), '没有部署记录时结束了进程')

    def test_refuses_cleanup_with_foreign_record(self):
        spec = self.spec()
        own = self.start_fake(spec, deployment=False)
        run = Path(spec['deploy_dir']) / spec['session']
        (run / 'deployment.json').write_text(json.dumps(
            {'bundle': '/other', 'model': spec['model_path'], 'session': spec['session'],
             'run': str(run)}))
        self.assertEqual(demo.stop_owned(spec)['reason'], 'cleanup_ownership_mismatch')
        self.assertTrue(Path('/proc', str(own)).is_dir(), '部署记录不匹配时结束了进程')

    def test_signal_requires_matching_cmdline_after_pidfd(self):
        process = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)',
                                    self.fixture.models / self.fixture.files['2B'],
                                    '--port', self.port])
        try:
            spec = self.spec()
            self.assertFalse(demo.signal_matching(process.pid, lambda argv: False))
            self.assertIsNone(process.poll(), '命令行不匹配时结束了进程')
            self.assertFalse(demo.signal_owned(process.pid, spec))
            self.assertIsNone(process.poll(), 'python3 不是本次服务器，却被结束')
        finally:
            process.terminate()
            process.wait(timeout=10)

    def test_before_blocks_on_shared_lock_and_port(self):
        spec = self.spec()
        lock = Path(spec['lock'])
        handle = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            blocked = demo.before(spec)
        finally:
            os.close(handle)
        self.assertEqual((blocked['status'], blocked['reason']), ('blocked', 'shared_lock_held'))
        self.assertEqual(blocked['evidence'], {'lock': str(lock)})
        self.assertIsNone(demo.before(spec))
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', int(self.port)))
            listener.listen(1)
            blocked = demo.before(spec)
        self.assertEqual((blocked['status'], blocked['reason']), ('blocked', 'port_in_use'))
        self.assertEqual(blocked['evidence']['port'], int(self.port))

    def test_before_reports_stray_server_of_this_bundle(self):
        spec = self.spec()
        script = self.fixture.base / 'stray.sh'
        script.write_text('#!/usr/bin/env bash\nexec -a "$1" sleep 60\n')
        process = subprocess.Popen(['bash', str(script), str(self.fixture.binary)])
        try:
            time.sleep(0.2)
            blocked = demo.before(spec)
        finally:
            process.terminate()
            process.wait(timeout=10)
        self.assertEqual(blocked['reason'], 'llama_server_running')
        self.assertEqual(blocked['evidence']['binary'], str(self.fixture.binary))


class WrapperTests(DemoCase):
    def test_attach_status_is_not_the_demo_status(self):
        binary = self.fixture.base / 'bin'
        binary.mkdir()
        fake = binary / 'tmux'
        fake.write_text('#!/usr/bin/env bash\n'
                        'case "$1" in\n'
                        'list-sessions) echo k1-demo;;\n'
                        'show-options) if [ "${!#}" = @riscv_demo_root ]; then '
                        'echo "$DEMO_TEST_OWNER"; else echo "$DEMO_TEST_STATE"; fi;;\n'
                        'attach-session) exit 0;;\n'
                        '*) exit 9;;\nesac\n')
        fake.chmod(0o755)
        marker = self.fixture.base / 'status'
        env = {**os.environ, 'PATH': str(binary) + os.pathsep + os.environ['PATH'],
               'DEMO_TEST_OWNER': str(HERE), 'DEMO_TEST_STATE': str(marker)}
        env.pop('TMUX', None)
        for content, expected in (('2\n', 2), ('0\n', 0), (None, 3)):
            if content is None:
                marker.unlink()
            else:
                marker.write_text(content)
            result = subprocess.run(['bash', str(HERE / 'run-demo.sh')],
                                    env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, expected, result.stderr)
        env['DEMO_TEST_OWNER'] = '/other/task'
        result = subprocess.run(['bash', str(HERE / 'run-demo.sh')],
                                env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertIn('同名会话属于其他任务', result.stderr)

    def test_tmux_rpc_obeys_absolute_deadline(self):
        binary = self.fixture.base / 'bin'
        binary.mkdir()
        fake = binary / 'tmux'
        fake.write_text('#!/bin/sh\nexec sleep 2\n')
        fake.chmod(0o755)
        started = time.monotonic()
        with mock.patch.dict(os.environ, {'PATH': str(binary) + os.pathsep + os.environ['PATH']}):
            with self.assertRaises(subprocess.TimeoutExpired):
                demo.pane_pid('not-used', deadline=started + .1)
        self.assertLess(time.monotonic() - started, 1)


class StopWorkerTests(DemoCase):
    def test_stops_orphan_creator_but_keeps_other_session(self):
        engine = demo.prepare(self.fixture.namespace())
        spec = demo.build_specs(engine, self.fixture.runs / 'orphan', 'orphan', 1)[0]
        deploy = self.fixture.bundle / 'deploy.py'
        deploy.write_text('import time\ntime.sleep(120)\n')
        own = subprocess.Popen([sys.executable, str(deploy), spec['model_path'],
                                '--session', spec['session']])
        other = subprocess.Popen([sys.executable, str(deploy), spec['model_path'],
                                  '--session', spec['session'] + '_other'])
        try:
            demo.stop_workers([spec], 1)
            self.assertIsNotNone(own.poll())
            self.assertIsNone(other.poll())
        finally:
            for process in (own, other):
                if process.poll() is None:
                    process.terminate()
                process.wait(timeout=10)

    def test_stops_only_own_worker_children(self):
        # 让 worker 停在 deploy.sh 中。本程序只结束这个自己启动的 worker。
        engine = demo.prepare(self.fixture.namespace())
        spec = demo.build_specs(engine, self.fixture.runs / 'demo-x', 'x', 1)[0]
        deploy = self.fixture.bundle / 'deploy.py'
        deploy.write_text('import os,time\nfrom pathlib import Path\n'
                          'Path(__file__).with_name("deploy.pid").write_text(str(os.getpid()))\n'
                          'time.sleep(120)\n')
        own = subprocess.Popen([sys.executable, str(DEMO), '--worker', json.dumps(spec)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        other = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)',
                                  str(DEMO), '--worker', '{}'])
        sleeper = None
        try:
            for _ in range(200):
                if (self.fixture.bundle / 'deploy.pid').is_file():
                    break
                time.sleep(0.05)
            sleeper = int((self.fixture.bundle / 'deploy.pid').read_text().strip())
            demo.stop_workers([spec], 1)
            for _ in range(200):
                if own.poll() is not None:
                    break
                time.sleep(0.05)
            self.assertIsNotNone(own.poll(), 'worker 子进程没有被结束')
            self.assertIsNone(other.poll(), '结束了不是自己启动的进程')
            self.assertFalse(demo.read_cmdline(sleeper), '部署创建进程仍在运行')
        finally:
            for process in (own, other):
                if process.poll() is None:
                    process.terminate()
                process.wait(timeout=10)
            if sleeper is not None and Path('/proc', str(sleeper)).is_dir():
                demo.signal_matching(sleeper, lambda argv: str(deploy) in argv)


if __name__ == '__main__':
    unittest.main(verbosity=2)

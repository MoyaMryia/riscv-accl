#!/usr/bin/env python3
"""一键终端演示：在同一个 tmux 画面里启动交付包、提问、清理并显示历史报告。

本程序调用交付包的 deploy.sh，并复用 lib 中的 batch_controller、chat、effective。
每次运行创建新目录 <runs>/demo-<时间戳>。已有记录不改写。失败不自动重试。
"""
import argparse
import fcntl
import importlib.util
import io
import inspect
import json
import math
import os
from pathlib import Path
import platform
import re
import select
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

sys.dont_write_bytecode = True  # 只读检查不改写交付目录。

HERE = Path(__file__).resolve().parent
LIB_FILES = ('chat.py', 'batch_controller.py', 'effective.py')
BUNDLE_FILES = ('deploy.sh', 'deploy.py', 'runtime/package/default-policy.json',
                'runtime/package/manifest.json')
REPORT = 'report-page-6.txt'
# worker 进程的命令行前缀。构建作业与识别自有 worker 都读本元组。
WORKER_ARGV = (sys.executable, str(HERE / 'demo.py'), '--worker')
SHA = re.compile(r'^[0-9a-f]{64}$')
# 本节是全部运行参数的唯一定义。其他代码只读本字典。
PLAN = {'models': ['2B', '4B'], 'startup_s': 240, 'request_s': 180, 'job_s': 600,
        'cleanup_s': 30, 'max_tokens': 96, 'retries': 0, 'port': 18080,
        'progress_s': 10, 'report_lines': 18, 'report_pause_s': 3}
SYSTEM = 'Return one JSON object in English. Do not include other text.'
USER = ('Give the capital of France and its country. Use exactly the keys capital, '
        'country, and landmark. Set landmark to the name of the Eiffel Tower.')
# 独立答案。每项的允许值只在这里定义。
GOLD = {'capital': ('paris',), 'country': ('france',),
        'landmark': ('eiffel tower', 'tour eiffel')}

def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ValueError('无法加载模块：' + str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def dump(path, value):
    """写入新 JSON 文件。文件已存在时报错，已有记录不改写。"""
    with path.open('x', encoding='utf-8') as stream:
        stream.write(json.dumps(value, ensure_ascii=False, indent=2) + '\n')

def read_json(path):
    """读取 JSON 文件。文件缺失或正在写入时返回 None。"""
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (FileNotFoundError, json.JSONDecodeError):
        return None

def read_policy(bundle):
    policy = json.loads((bundle / 'runtime/package/default-policy.json').read_text(encoding='utf-8'))
    config = policy['config']
    values = [config.get(key) for key in ('mask', 'threads', 'ubatch')] + [policy.get('context')]
    if not all(isinstance(value, int) for value in values):
        raise ValueError('default-policy.json 的 mask/threads/ubatch/context 必须是整数。')
    return policy

def read_models(bundle):
    table = json.loads((bundle / 'runtime/package/manifest.json').read_text(encoding='utf-8'))['models']
    for name in PLAN['models']:
        item = table.get(name) if isinstance(table, dict) else None
        if (not isinstance(item, dict) or set(item) != {'filename', 'sha256'}
                or Path(str(item['filename'])).name != item['filename']
                or not SHA.fullmatch(str(item['sha256']))):
            raise ValueError('manifest.json 的模型项无效：' + name)
    return {name: table[name] for name in PLAN['models']}

def prepare(args):
    bundle, lib_dir = args.bundle.resolve(), args.lib_dir.resolve()
    return dict(bundle=bundle, lib_dir=lib_dir, kit=args.kit.resolve(),
                models_dir=args.models.resolve(), runs=args.runs.resolve(),
                policy=read_policy(bundle), models=read_models(bundle),
                deploy=load_module('demo_deploy', bundle / 'deploy.py'),
                chat=load_module('demo_chat', lib_dir / 'chat.py'),
                batch=load_module('demo_batch', lib_dir / 'batch_controller.py'),
                effective=load_module('demo_effective', lib_dir / 'effective.py'))

def check(args):
    """只检查依赖、文件与配置。不启动模型，也不创建运行目录。"""
    bundle, lib_dir = args.bundle.resolve(), args.lib_dir.resolve()
    missing = ['缺少命令：' + tool for tool in ('bash', 'tmux', 'flock', 'ss')
               if shutil.which(tool) is None]
    if not (hasattr(os, 'pidfd_open') and hasattr(signal, 'pidfd_send_signal')):
        missing.append('缺少 os.pidfd_open 或 signal.pidfd_send_signal。')
    missing += ['缺少文件：' + str(path) for path in
                [bundle / name for name in BUNDLE_FILES]
                + [lib_dir / name for name in LIB_FILES]
                + [args.kit.resolve() / REPORT] if not path.is_file()]
    try:
        engine = prepare(args)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        print('\n'.join(missing + ['配置或模块加载失败：' + str(error)]), file=sys.stderr)
        return 1
    models = [(name, engine['models_dir'] / item['filename'])
              for name, item in engine['models'].items()]
    for module, function, required in (('chat', 'complete', ('display', 'stream_path')),
                                       ('batch', 'run', ('before', 'after', 'pass_fds')),
                                       ('effective', 'verify', ('context',)),
                                       ('deploy', 'plan', ('port',))):
        handle = getattr(engine[module], function, None)
        if handle is None:
            missing.append('%s 缺少函数 %s' % (module, function))
            continue
        parameters = inspect.signature(handle).parameters
        absent = [name for name in required if name not in parameters]
        if absent:
            missing.append('%s.%s 缺少参数：%s' % (module, function, ', '.join(absent)))
    missing += ['缺少模型文件：' + str(path) for _, path in models if not path.is_file()]
    records = []
    if not missing:
        try:
            records = [engine['deploy'].plan(engine['bundle'], path, 'check_' + name.lower(),
                                             engine['runs'], port=PLAN['port'])
                       for name, path in models]
        except (OSError, ValueError) as error:
            missing.append('交付包运行文件不足：' + str(error))
    if missing:
        print('\n'.join(missing), file=sys.stderr)
        return 1
    config = engine['policy']['config']
    print('交付包：%s；模型目录：%s' % (bundle, engine['models_dir']))
    print('配置：threads=%d mask=%d ubatch=%d context=%d（default-policy.json）' % (
        config['threads'], config['mask'], config['ubatch'], engine['policy']['context']))
    print('预算：startup %d s / request %d s / job %d s / cleanup %d s；max_tokens %d；重试 %d'
          % (PLAN['startup_s'], PLAN['request_s'], PLAN['job_s'], PLAN['cleanup_s'],
             PLAN['max_tokens'], PLAN['retries']))
    print('端口 %d（仅 loopback）；共用锁：%s' % (PLAN['port'], records[0]['lock']))
    print('检查通过：依赖、文件与配置齐全，未启动模型。')
    return 0

def build_specs(engine, run_dir, stamp, mirror_fd):
    deploy_dir = run_dir / 'deployments'
    specs = []
    locator = engine['deploy'].plan(engine['bundle'],
                                    engine['bundle'] / 'runtime/build/build-receipt.json',
                                    'demo_location', deploy_dir, port=PLAN['port'])
    for name in PLAN['models']:
        item = engine['models'][name]
        model = (engine['models_dir'] / item['filename']).resolve()
        session = 'k1demo_' + name.lower() + '_' + stamp
        specs.append({
            'model': name, 'model_path': str(model), 'model_sha256': item['sha256'],
            'bundle': str(engine['bundle']), 'lib_dir': str(engine['lib_dir']),
            'deploy_dir': str(deploy_dir.resolve()), 'session': session,
            'run_dir': str(run_dir.resolve()), 'attempt': str((run_dir / 'attempts' / name).resolve()),
            'lock': locator['lock'], 'port': PLAN['port'], 'startup_s': PLAN['startup_s'],
            'request_s': PLAN['request_s'], 'cleanup_s': PLAN['cleanup_s'],
            'job_s': PLAN['job_s'], 'max_tokens': PLAN['max_tokens'],
            'retries': PLAN['retries'], 'mirror_fd': mirror_fd,
            'policy': engine['policy'], 'gold': {key: list(values) for key, values in GOLD.items()},
            'progress_s': PLAN['progress_s']})
    return specs

def build_jobs(specs):
    """每个模型一个独立作业。作业之间不共享结果，也不自动重试。"""
    return [{'id': spec['model'],
             'argv': [*WORKER_ARGV, json.dumps(spec, sort_keys=True)],
             'timeout_s': spec['job_s'], 'dependency': ''} for spec in specs]

class Tee(io.TextIOBase):
    """把写入同时送到几个流。"""

    def __init__(self, sinks):
        self.sinks = tuple(sinks)

    def write(self, text):
        for sink in self.sinks:
            sink.write(text)
        return len(text)

    def flush(self):
        for sink in self.sinks:
            sink.flush()

def mirror(fd):
    """让本进程的 stdout 与 stderr 同时写入控制器日志与终端 fd。"""
    stream = os.fdopen(fd, 'w', encoding='utf-8', buffering=1)
    sys.stdout = Tee([sys.stdout, stream])
    sys.stderr = Tee([sys.stderr, stream])
    return True

def read_cmdline(pid):
    try:
        raw = Path('/proc', str(pid), 'cmdline').read_bytes()
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return None
    return [part.decode('utf-8', 'surrogateescape') for part in raw.split(b'\0') if part]

def process_table():
    """返回 pid -> (父进程号, 命令行)。"""
    table = {}
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        try:
            fields = (entry / 'stat').read_text()
            raw = (entry / 'cmdline').read_bytes()
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        argv = [part.decode('utf-8', 'surrogateescape') for part in raw.split(b'\0') if part]
        table[int(entry.name)] = (int(fields[fields.rfind(')') + 2:].split()[1]), argv)
    return table

def pane_pid(session, deadline=None):
    """返回会话唯一面板的进程号。两个 RPC 共用一个绝对期限。"""
    if deadline is None:
        deadline = time.monotonic() + PLAN['cleanup_s']
    names = subprocess.run(['tmux', 'list-sessions', '-F', '#{session_name}'],
                           capture_output=True, text=True,
                           timeout=max(0, deadline - time.monotonic()))
    # tmux 在 =名称 失配时会回退到前缀匹配。先核对会话名完全一致。
    if names.returncode != 0 or session not in names.stdout.split():
        return None
    result = subprocess.run(['tmux', 'list-panes', '-t', '=' + session, '-F', '#{pane_pid}'],
                            capture_output=True, text=True,
                            timeout=max(0, deadline - time.monotonic()))
    if result.returncode != 0:
        return None
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    return int(lines[0]) if len(lines) == 1 and lines[0].isdigit() else None

def binary_path(spec):
    return str(Path(spec['bundle']) / 'runtime/build/bin/llama-server')

def target_match(argv, spec):
    """判定命令行是本次 llama-server，或启动阶段的 start.py。"""
    if not argv or spec['model_path'] not in argv:
        return False
    if argv[0] == binary_path(spec):
        if '--port' not in argv:
            return False
        at = argv.index('--port')
        return at + 1 < len(argv) and argv[at + 1] == str(spec['port'])
    return str(Path(spec['bundle']) / 'runtime/package/start.py') in argv

def owned_pids(spec, pane, table=None):
    """从 tmux 面板的祖先关系识别本次会话启动的进程。"""
    table = process_table() if table is None else table
    children = {}
    for pid, (parent, _) in table.items():
        children.setdefault(parent, []).append(pid)
    found, queue = [], [pane]
    while queue:
        for pid in children.get(queue.pop(), ()):
            if pid not in found:
                found.append(pid)
                queue.append(pid)
    return [pid for pid in found if target_match(table[pid][1], spec)]

def signal_matching(pid, match):
    """先绑定 pidfd，再核对命令行，避免结束复用进程号的无关进程。"""
    try:
        handle = os.pidfd_open(pid)
    except ProcessLookupError:
        return False
    try:
        if not match(read_cmdline(pid) or []):
            return False
        try:
            signal.pidfd_send_signal(handle, signal.SIGTERM)
        except ProcessLookupError:
            return False
        return True
    finally:
        os.close(handle)

def signal_owned(pid, spec):
    return signal_matching(pid, lambda argv: target_match(argv, spec))

def listener_pid(port):
    result = subprocess.run(['ss', '-H', '-ltnp', 'sport = :' + str(port)],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError('ss 执行失败：' + result.stderr.strip())
    pids = sorted({int(value) for value in re.findall(r'pid=(\d+)', result.stdout)})
    if len(pids) > 1:
        raise RuntimeError('端口有多个监听进程：' + repr(pids))
    if result.stdout.strip() and not pids:
        raise RuntimeError('端口已被占用，但当前用户无法识别监听进程。')
    return pids[0] if pids else None

def healthy(url):
    try:
        with urllib.request.urlopen(url + '/health', timeout=5) as response:
            body = json.load(response)
            if response.status == 200 and isinstance(body, dict) and body.get('status') == 'ok':
                return body
            return None
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        return None

def stop_owned(spec):
    """结束本次启动的服务。没有本次部署记录时不动任何进程。"""
    run = Path(spec['deploy_dir']) / spec['session']
    if not (run / 'deployment.json').is_file():
        return None
    record = read_json(run / 'deployment.json')
    if not isinstance(record, dict):
        return {'status': 'failed', 'reason': 'cleanup_record_invalid'}
    if (record.get('bundle') != spec['bundle'] or record.get('model') != spec['model_path']
            or record.get('session') != spec['session']
            or Path(str(record.get('run'))).resolve() != run.resolve()):
        return {'status': 'failed', 'reason': 'cleanup_ownership_mismatch'}
    deadline = time.monotonic() + spec['cleanup_s']
    signaled = set()
    while time.monotonic() < deadline:
        pane = pane_pid(spec['session'], deadline=deadline)
        if pane is not None:
            for pid in owned_pids(spec, pane):
                if pid not in signaled and signal_owned(pid, spec):
                    print('已发送 SIGTERM：pid %d（%s）' % (pid, spec['session']), flush=True)
                    signaled.add(pid)
        elif (run / 'exit-status').is_file():
            return None
        time.sleep(0.2)
    return {'status': 'incomplete', 'reason': 'cleanup_timeout'}

def stop_workers(specs, grace):
    """先冻结自有创建进程树，再结束进程，防止取消期间又创建服务。"""
    def creator(argv):
        return any(spec['session'] in argv and spec['model_path'] in argv and
                   any(str(Path(spec['bundle']) / name) in argv for name in ('deploy.sh', 'deploy.py'))
                   for spec in specs)
    def roots(table):
        return {pid for pid, (parent, argv) in table.items()
                if (parent == os.getpid() and tuple(argv[:3]) == WORKER_ARGV) or creator(argv)}
    handles, seen = [], set()
    deadline = time.monotonic() + grace
    try:
        queue = list(roots(process_table()))
        while queue:
            pid = queue.pop()
            if pid in seen:
                continue
            seen.add(pid)
            try:
                fd = os.pidfd_open(pid)
            except ProcessLookupError:
                continue
            table = process_table()
            entry = table.get(pid)
            if entry is None or not (pid in roots(table) or entry[0] in seen):
                os.close(fd)
                continue
            handles.append(fd)
            try:
                signal.pidfd_send_signal(fd, signal.SIGSTOP)
            except ProcessLookupError:
                continue
            while not select.select([fd], [], [], 0)[0]:
                try:
                    stat = Path('/proc', str(pid), 'stat').read_text()
                except FileNotFoundError:
                    break
                if stat[stat.rfind(')') + 2:].split()[0] in ('T', 't', 'Z'):
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError('自有创建进程不能暂停；必须保留现场。')
                time.sleep(.01)
            table = process_table()
            queue += [child for child, (parent, _) in table.items() if parent == pid and child not in seen]
            queue += list(roots(table) - seen)
    finally:
        try:
            for fd in handles:
                try:
                    signal.pidfd_send_signal(fd, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            pending = list(handles)
            deadline = time.monotonic() + grace
            while pending and time.monotonic() < deadline:
                done, _, _ = select.select(pending, [], [], max(0, deadline - time.monotonic()))
                pending = [fd for fd in pending if fd not in done]
            if pending:
                raise TimeoutError('自有创建进程尚未退出；必须保留现场。')
        finally:
            for fd in handles:
                os.close(fd)

def before(spec):
    """探测共用锁、端口与遗留服务器。命中时保留证据，不结束别人的进程。"""
    lock = Path(spec['lock'])
    lock.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {'status': 'blocked', 'reason': 'shared_lock_held',
                    'evidence': {'lock': str(lock)}}
        fcntl.flock(handle, fcntl.LOCK_UN)
    finally:
        os.close(handle)
    listener = listener_pid(spec['port'])
    if listener is not None:
        return {'status': 'blocked', 'reason': 'port_in_use',
                'evidence': {'port': spec['port'], 'pid': listener}}
    running = sorted(pid for pid, (_, argv) in process_table().items()
                     if argv and Path(argv[0]).name == 'llama-server')
    if running:
        return {'status': 'blocked', 'reason': 'llama_server_running',
                'evidence': {'pids': running, 'binary': binary_path(spec)}}
    return None

def grade(answer, finish_reason, gold=GOLD):
    """按独立答案判定。预算用尽判 incomplete，错误答案判 failed。"""
    if finish_reason != 'stop':
        return 'incomplete', 'finish_reason=' + str(finish_reason)
    try:
        data = json.loads(answer)
    except json.JSONDecodeError:
        return 'failed', 'answer_not_json'
    if not isinstance(data, dict) or set(data) != set(gold):
        return 'failed', 'answer_keys'
    if not all(isinstance(value, str) for value in data.values()):
        return 'failed', 'answer_types'
    for key, allowed in gold.items():
        if data[key].strip().casefold() not in allowed:
            return 'failed', 'answer_value_' + key
    return 'passed', 'passed'

def request_body(spec, alias):
    return {'model': alias, 'temperature': 0, 'seed': 42, 'cache_prompt': False,
            'max_tokens': spec['max_tokens'], 'response_format': {'type': 'json_object'},
            'messages': [{'role': 'system', 'content': SYSTEM},
                         {'role': 'user', 'content': USER}],
            'stream': True, 'stream_options': {'include_usage': True}, 'verbose': True,
            'chat_template_kwargs': {'enable_thinking': False}}

def finish(spec, status, reason):
    dump(Path(spec['attempt']) / 'outcome.json', {'status': status, 'reason': reason})
    return 0 if status == 'passed' else 2

def validate_metrics(result):
    """检查服务响应中的实际计时，不用缺省值替代缺失指标。"""
    timing = result['timings']
    rate = timing['predicted_per_second']
    ttft, wall = result['ttft_s'], result['wall_s']
    for value in (rate, ttft, wall):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError('响应计时必须是有限数值。')
    if rate <= 0 or not 0 <= ttft <= wall or wall <= 0:
        raise ValueError('响应计时无效。')
    return rate

def launch_problem(record, spec):
    if not isinstance(record, dict):
        return 'launch_record_invalid'
    if record.get('model') != spec['model'] or record.get('model_sha256') != spec['model_sha256']:
        return 'launch_model_mismatch'
    if not isinstance(record.get('argv'), list) or not target_match(record['argv'], spec):
        return 'launch_argv_mismatch'
    return None

def request_once(chat, url, payload, timeout, stream_path):
    """用绝对期限保护一个请求。持续到达的片段不延长该期限。"""
    def expired(signum, frame):
        raise TimeoutError('请求达到冻结期限。')
    previous = signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, timeout)
    try:
        return chat.complete(url, payload, timeout, display=True, stream_path=stream_path)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)

def worker(spec):
    """一次模型作业：启动交付包、等就绪、提问、判定。"""
    mirror(spec['mirror_fd'])
    head = '[' + spec['model'] + '] '
    urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))
    bundle, attempt = Path(spec['bundle']), Path(spec['attempt'])
    chat = load_module('demo_chat', Path(spec['lib_dir']) / 'chat.py')
    effective = load_module('demo_effective', Path(spec['lib_dir']) / 'effective.py')
    policy, run = spec['policy'], Path(spec['deploy_dir']) / spec['session']
    url = 'http://127.0.0.1:%d' % spec['port']
    print(head + '启动交付包：bash deploy.sh --port %d' % spec['port'], flush=True)
    launched = subprocess.run(['bash', str(bundle / 'deploy.sh'), spec['model_path'],
                               '--bundle-root', str(bundle), '--session', spec['session'],
                               '--runs', spec['deploy_dir'], '--port', str(spec['port'])],
                              capture_output=True, text=True)
    (attempt / 'deploy.log').write_text(launched.stdout + launched.stderr, encoding='utf-8')
    if launched.returncode != 0:
        print(head + 'deploy.sh 失败，退出码 %d' % launched.returncode, flush=True)
        return finish(spec, 'failed', 'deploy_failed')
    # 先核对本次 launch.json、本次会话的后代进程与监听端口，然后才探测 health。
    started = time.monotonic()
    deadline, launch_path = started + spec['startup_s'], run / 'launch.json'
    last_progress = -1
    while True:
        tick = int((time.monotonic() - started) / spec['progress_s'])
        if tick != last_progress:
            print(head + '身份核对与加载：已等待 %d s' % (time.monotonic() - started), flush=True)
            last_progress = tick
        if time.monotonic() > deadline:
            return finish(spec, 'incomplete', 'startup_timeout')
        if (run / 'exit-status').is_file():
            return finish(spec, 'failed', 'server_exited_early')
        record = read_json(launch_path)
        if record is not None:
            problem = launch_problem(record, spec)
            if problem is not None:
                print(head + '启动记录不符：' + problem, flush=True)
                return finish(spec, 'failed', problem)
            pane = pane_pid(spec['session'])
            if pane is None:
                return finish(spec, 'failed', 'session_gone')
            pids = owned_pids(spec, pane)
            listener = listener_pid(spec['port']) if pids else None
            if pids and listener is not None and listener not in pids:
                print(head + '端口由其他进程监听：pid %d' % listener, flush=True)
                return finish(spec, 'incomplete', 'port_owned_by_other')
            if listener in pids:
                health = healthy(url)
                if health is not None:
                    dump(attempt / 'health.json', health)
                    print(head + '/health: ' + json.dumps(health, ensure_ascii=False), flush=True)
                    break
        time.sleep(0.5)
    log = (run / 'server.log').read_text(encoding='utf-8', errors='replace')
    try:
        effective.verify(log, policy['config'], context=policy['context'])
    except ValueError as error:
        print(head + '生效配置核对失败：' + str(error), flush=True)
        (attempt / 'server-effective.log').write_text(log, encoding='utf-8')
        return finish(spec, 'failed', 'effective_defaults')
    config = policy['config']
    print(head + '服务就绪，生效配置核对通过：threads=%d mask=%d ubatch=%d context=%d'
          % (config['threads'], config['mask'], config['ubatch'], policy['context']), flush=True)
    payload = json.loads((attempt / 'request.json').read_text())
    alias = record['argv'][record['argv'].index('--alias') + 1]
    if alias != payload['model']:
        raise ValueError('服务别名与冻结请求不一致。')
    print(head + '提问：' + payload['messages'][-1]['content'], flush=True)
    try:
        result = request_once(chat, url, payload, spec['request_s'], attempt / 'response.sse')
    except TimeoutError as error:
        print(head + '请求超时：' + str(error), flush=True)
        return finish(spec, 'incomplete', 'request_timeout')
    except urllib.error.URLError as error:
        print(head + '请求失败：' + str(error), flush=True)
        return finish(spec, 'failed', 'request_error')
    dump(attempt / 'result.json', result)
    rate = validate_metrics(result)
    timings = result['timings']
    print(head + 'TTFT %.3f s；服务端解码 %.3f tok/s（timings.predicted_per_second）'
          % (result['ttft_s'], rate), flush=True)
    status, reason = grade(result['answer'], result['finish_reason'], spec['gold'])
    draft = timings.get('draft_n')
    if status == 'passed' and draft is not None and draft != 0:
        status, reason = 'failed', 'draft_tokens'
    print(head + '判定：%s（%s）' % (status, reason), flush=True)
    return finish(spec, status, reason)

def header(engine, specs, run_dir):
    config = engine['policy']['config']
    model = Path('/proc/device-tree/model')
    lines = ['K1 一键终端演示 ' + time.strftime('%Y-%m-%d %H:%M:%S')]
    if model.is_file():
        lines.append('设备：' + model.read_text(errors='replace').rstrip('\0'))
    lines += ['系统：%s %s %s；Python %s' % (platform.system(), platform.release(),
                                           platform.machine(), platform.python_version()),
              '交付包：' + str(engine['bundle']),
              '生产配置：threads=%d mask=%d ubatch=%d context=%d（default-policy.json）'
              % (config['threads'], config['mask'], config['ubatch'],
                 engine['policy']['context'])]
    lines += ['模型 %s：%s（sha256 %s）' % (spec['model'], Path(spec['model_path']).name,
                                         spec['model_sha256']) for spec in specs]
    memory = next(line for line in Path('/proc/meminfo').read_text().splitlines()
                  if line.startswith('MemTotal:'))
    lines.append('内存：' + memory)
    lines += ['端口 %d（仅 loopback）；预算 startup %d s / request %d s / job %d s / '
              'cleanup %d s；重试 %d；max_tokens %d'
              % (PLAN['port'], PLAN['startup_s'], PLAN['request_s'], PLAN['job_s'],
                 PLAN['cleanup_s'], PLAN['retries'], PLAN['max_tokens']),
              '记录目录：' + str(run_dir)]
    text = '\n'.join(['=' * 72] + lines + ['=' * 72])
    print(text, flush=True)
    return text

def print_report(path, text):
    """显示 kit 中历史性能报告的原文。"""
    print('=' * 72 + '\nkit 中的历史性能报告原文：' + str(path) + '\n' + '=' * 72, flush=True)
    lines = text.splitlines(keepends=True)
    width = PLAN['report_lines']
    for start in range(0, len(lines), width):
        print(''.join(lines[start:start + width]), end='', flush=True)
        time.sleep(PLAN['report_pause_s'])
    if not text.endswith('\n'):
        print(flush=True)
    print('=' * 72, flush=True)

def interrupted_matrix(run_dir, specs, statuses, reason):
    """控制器停止后补齐矩阵，保留已经完成的记录。"""
    attempts = []
    for spec in specs:
        folder = Path(spec['attempt'])
        record = read_json(folder / 'status.json')
        if not isinstance(record, dict) or record.get('status') not in statuses:
            state = 'incomplete' if folder.exists() else 'unattempted'
            record = {'id': spec['model'], 'status': state, 'reason': reason,
                      'attempt': str(folder)}
            folder.mkdir(parents=True, exist_ok=True)
            if not (folder / 'status.json').exists():
                dump(folder / 'status.json', record)
            if not (folder / 'exit-status.json').exists():
                dump(folder / 'exit-status.json', {'returncode': None, 'reason': reason})
        attempts.append(record)
    counts = {name: sum(row['status'] == name for row in attempts) for name in statuses}
    result = {'planned': len(specs), 'settled': len(specs), 'counts': counts,
              'batch_success': False, 'reason': reason, 'attempts': attempts}
    dump(run_dir / 'controller-stop.json', result)
    if not (run_dir / 'summary.json').exists():
        dump(run_dir / 'summary.json', result)
    return result

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', type=Path, default=HERE / 'code-and-scripts')
    parser.add_argument('--models', type=Path,
                        default=Path.home() / 'Projects/spacemit-llama/models')
    parser.add_argument('--lib-dir', type=Path, default=HERE / 'lib')
    parser.add_argument('--kit', type=Path, default=HERE / 'kit')
    parser.add_argument('--runs', type=Path, default=Path.home() / 'Projects/k1-demo-runs')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--worker', metavar='JSON')
    args = parser.parse_args(argv)
    if args.worker is not None:
        return worker(json.loads(args.worker))
    if args.check:
        return check(args)
    # 演示可直接在当前终端运行；启动的服务仍由独立的部署会话托管。
    def interrupted(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    engine = prepare(args)
    report = (engine['kit'] / REPORT).read_text(encoding='utf-8')
    stamp = time.strftime('%Y%m%d_%H%M%S') + '_' + str(time.time_ns())
    run_dir = engine['runs'] / ('demo-' + stamp)
    mirror_fd = os.dup(1)
    specs = build_specs(engine, run_dir, stamp, mirror_fd)
    by_id = {spec['model']: spec for spec in specs}
    hardware_header = header(engine, specs, run_dir)
    code, owned_run, fault = 2, False, None
    def after(job, folder, status):
        spec = by_id[job['id']]
        stop_workers([spec], engine['batch'].TERMINATE_GRACE_S)
        return stop_owned(spec)
    def start(job):
        nonlocal owned_run
        owned_run = True
        if job['id'] == specs[0]['model']:
            with (run_dir / 'hardware.txt').open('x', encoding='utf-8') as stream:
                stream.write(hardware_header + '\n')
            dump(run_dir / 'params.json', {
                'plan': PLAN, 'policy': engine['policy'], 'models': engine['models'],
                'bundle': str(engine['bundle']), 'lib_dir': str(engine['lib_dir']),
                'kit': str(engine['kit']), 'models_dir': str(engine['models_dir']),
                'sessions': [spec['session'] for spec in specs], 'system': SYSTEM,
                'user': USER, 'gold': GOLD, 'command': sys.argv})
        dump(Path(by_id[job['id']]['attempt']) / 'request.json', request_body(by_id[job['id']], 'local'))
        return before(by_id[job['id']])
    try:
        summary = engine['batch'].run(
            build_jobs(specs), run_dir,
            before=start,
            after=after,
            pass_fds=(mirror_fd,))
        code = engine['batch'].exit_code(summary)
        counts = summary['counts']
        print('汇总：planned=%d passed=%d failed=%d incomplete=%d blocked=%d unattempted=%d'
              % (summary['planned'], counts['passed'], counts['failed'],
                 counts['incomplete'], counts['blocked'], counts['unattempted']), flush=True)
        print('总门禁：' + ('通过' if summary['batch_success'] else '未通过'), flush=True)
        print_report(engine['kit'] / REPORT, report)
    except KeyboardInterrupt:
        print('收到中断，停止本次启动的服务。', flush=True)
        code, fault = 130, {'reason': 'user_interrupted'}
    except Exception as error:
        code = 2
        fault = {'reason': 'controller_fault', 'type': type(error).__name__, 'message': str(error)}
        raise
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        os.close(mirror_fd)
        try:
            stop_workers(specs, engine['batch'].TERMINATE_GRACE_S)
        except TimeoutError as error:
            code = 2
            fault = {'reason': 'creator_cleanup_timeout', 'message': str(error)}
        for spec in specs:
            try:
                cleanup = stop_owned(spec)
            except subprocess.TimeoutExpired as error:
                cleanup = {'status': 'incomplete', 'reason': 'cleanup_tmux_timeout'}
                fault = {'reason': 'cleanup_tmux_timeout', 'message': str(error)}
            if cleanup is not None:
                print('清理失败：%s %s' % (spec['model'], cleanup['reason']), flush=True)
                if code == 0:
                    code = 2
        if owned_run:
            if fault is not None:
                dump(run_dir / 'controller-fault.json', fault)
                interrupted_matrix(run_dir, specs, engine['batch'].STATUSES, fault['reason'])
            dump(run_dir / 'exit-status.txt', code)
            (engine['runs'] / 'last-run').write_text(str(run_dir) + '\n', encoding='utf-8')
    final_summary = read_json(run_dir / 'summary.json')
    if final_summary is not None:
        print('最终状态计数：' + json.dumps(final_summary['counts'], ensure_ascii=False), flush=True)
    print('最终演示门禁：' + ('通过' if code == 0 else '未通过'), flush=True)
    print('退出码：%d；记录目录：%s' % (code, run_dir), flush=True)
    return code

if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        print('演示失败：' + str(error), file=sys.stderr)
        sys.exit(2)

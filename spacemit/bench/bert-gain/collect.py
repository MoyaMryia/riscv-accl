#!/usr/bin/env python3
"""BERT gain 采集工具：冻结配对计划，测量直接解码与 Prefix MTP 的完整时长。

本工具使用 48 条新请求。每条请求在 2B 与 4B 上各运行 direct 与 prefix MTP 两种臂。
计划共 192 个尝试。每个尝试在独立进程中运行，并写入原始请求、可用输出、状态、退出码与日志。
功能质量用固定输入和 gold 输出判定。判定不与另一臂比较。
生成的代码按本机可信环境处理。判定在尝试目录的 quality 子目录中运行，并受超时与资源上限约束。

子命令：
  prepare  校验题集，冻结计划、协议、路径与工具摘要。
  run      核对服务器、依赖与模型收据，顺序运行全部尝试，导出 pairs.jsonl 与报告。
  worker   运行一个尝试。该子命令只由 run 启动。
"""
import argparse
from collections import Counter
import hashlib
import http.client
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
import urllib.error
import urllib.request


HERE = Path(__file__).resolve().parent
NAME_PATTERN = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
GROUP_PATTERN = re.compile(r'^[a-z][a-z0-9_]*$')
DIGEST_PATTERN = re.compile(r'^[0-9a-f]{64}$')

# 计划规模：16 个任务族，每族 3 个变体，共 48 条请求；每条请求 2 个模型乘 2 个臂。
SPLIT_GROUP_COUNTS = {'train': 8, 'dev': 4, 'test': 4}
GROUP_FIELDS = {'group', 'split', 'functions', 'tests', 'variants'}
MODELS = ('2B', '4B')
ARMS = ('direct', 'mtp')
VARIANT_COUNT = 3

# 输出预算取 256 个词元。
OUTPUT_TOKENS = 256

# 时限：启动上限与 spacemit/bench/mtp-r3/diagnostic.py 的 HEALTH_TIMEOUT_S 相同。
STARTUP_ALLOWANCE_S = 240
REQUEST_DEADLINE_S = 600
JOB_TIMEOUT_S = 900
TERMINATE_GRACE_S = 15
PORT_FREE_WAIT_S = 30
QUALITY_TIMEOUT_S = 10
RETRIES = 0
PORT = 18140
MS_PER_S = 1000.0

# 判定脚本在独立进程中运行。它读取同目录的 tests.json 与 answer.py，
# 并把判定结果写入 result.json。结果文件是判定进程与主控制器之间的协议。
HARNESS = '''"""比对生成函数与冻结的 gold 输出。"""
import json
import resource
import signal
from pathlib import Path

resource.setrlimit(resource.RLIMIT_CPU, (2, 4))
resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024, 256 * 1024 * 1024))
resource.setrlimit(resource.RLIMIT_FSIZE, (1024 * 1024, 1024 * 1024))


def stop(signum, frame):
    """把资源限制信号转为普通异常。"""
    raise RuntimeError('quality resource limit')


signal.signal(signal.SIGALRM, stop)
signal.signal(signal.SIGXCPU, stop)
signal.alarm(3)


def normalize(value):
    """把元组和列表视为同一种序列。"""
    if isinstance(value, (list, tuple)):
        return [normalize(item) for item in value]
    if isinstance(value, dict):
        return {str(key): normalize(item) for key, item in value.items()}
    return value


class ModelFailure(Exception):
    """生成代码的错误或与独立参考不符的结果。"""


def execute_model(source, namespace):
    try:
        exec(compile(source, 'answer.py', 'exec'), namespace)
    except Exception as error:
        raise ModelFailure(type(error).__name__ + ': ' + str(error)[:160]) from error


def call_model(function, args):
    try:
        return function(*args)
    except Exception as error:
        raise ModelFailure(type(error).__name__ + ': ' + str(error)[:160]) from error


def apply(test, namespace, number):
    """执行一项 gold 检查。装置错误直接终止判定进程。"""
    key = 'call' if 'call' in test else 'raises'
    name, *args = test[key]
    function = namespace.get(name)
    if not callable(function):
        raise ModelFailure('AssertionError: 函数缺失：' + name)
    if key == 'call':
        before = json.dumps(args, ensure_ascii=False, sort_keys=True)
        actual = call_model(function, args)
        after = json.dumps(args, ensure_ascii=False, sort_keys=True)
        value = normalize(actual)
        if after != before:
            raise ModelFailure('AssertionError: 第 ' + str(number) + ' 项修改了输入')
        if value != normalize(test['expect']):
            raise ModelFailure('AssertionError: 第 ' + str(number) + ' 项输出不同')
        return
    try:
        function(*args)
    except ValueError:
        return
    except Exception as error:
        raise ModelFailure(type(error).__name__ + ': ' + str(error)[:160]) from error
    raise ModelFailure('AssertionError: 第 ' + str(number) + ' 项没有抛出 ValueError')


def main():
    """运行全部检查，并把判定结果写入独立结果文件。"""
    tests = json.loads(Path('tests.json').read_text(encoding='utf-8'))
    source = Path('answer.py').read_text(encoding='utf-8')
    namespace = {'__name__': 'answer', '__file__': 'answer.py'}
    checks = 0
    # 只把生成代码的错误转成质量结果。判定装置的内部错误直接退出。
    try:
        execute_model(source, namespace)
        for number, test in enumerate(tests, 1):
            apply(test, namespace, number)
            checks = number
    except ModelFailure as error:
        result = {'stage': 'model', 'passed': False, 'checks': checks,
                  'reason': type(error).__name__ + ': ' + str(error)[:160]}
        Path('result.json').write_text(json.dumps(result), encoding='utf-8')
        return 1
    result = {'stage': 'model', 'passed': True, 'checks': checks}
    Path('result.json').write_text(json.dumps(result), encoding='utf-8')
    return 0


raise SystemExit(main())
'''

_CACHE = {}


class Incomplete(Exception):
    """本尝试不能给出完整回答。证据保留，批次继续。"""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def save(path, value):
    path = Path(path)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    temp.replace(path)


def save_lines(path, rows):
    path = Path(path)
    temp = path.with_name(path.name + '.tmp')
    with temp.open('w', encoding='utf-8') as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')
    temp.replace(path)


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def read_lines(path):
    with Path(path).open(encoding='utf-8') as stream:
        return [json.loads(line) for line in stream if line.strip()]


def plan_digest(rows):
    payload = ''.join(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n' for row in rows)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def tools_digest(tools):
    return hashlib.sha256(json.dumps(tools, sort_keys=True).encode('utf-8')).hexdigest()


def tool_path(name):
    """在部署目录或仓库内的 mtp-r3 目录查找工具模块。"""
    for base in (HERE, HERE.parent / 'mtp-r3'):
        path = base / (name + '.py')
        if path.is_file():
            return path
    raise FileNotFoundError('tool module is absent: ' + name)


def load_file(name, path):
    path = Path(path)
    spec = importlib.util.spec_from_file_location('bert_gain_' + name, path)
    require(spec is not None and spec.loader is not None, 'tool module is not loadable: ' + str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_tool(name):
    if name not in _CACHE:
        _CACHE[name] = load_file(name, tool_path(name))
    return _CACHE[name]


def read_cases(path):
    """校验题集结构。任何偏差都停止运行。"""
    data = read_json(path)
    require(isinstance(data, dict), 'cases must be an object')
    require(data.get('schema') == 1, 'cases schema differs')
    require(isinstance(data.get('domain'), str) and data['domain'].strip(), 'cases domain is absent')
    system = data.get('system_message')
    require(isinstance(system, str) and system.strip() and len(system) <= 2000, 'system message is invalid')
    variants = data.get('variants')
    require(isinstance(variants, list) and len(variants) == VARIANT_COUNT, 'variant count differs')
    require(len(set(variants)) == VARIANT_COUNT, 'variant names are not unique')
    require(all(isinstance(name, str) and NAME_PATTERN.fullmatch(name) for name in variants),
            'variant names are invalid')
    groups = data.get('groups')
    require(isinstance(groups, list) and groups, 'groups must be a non-empty list')
    counts = Counter()
    names, texts = set(), set()
    for group in groups:
        require(isinstance(group, dict) and set(group) == GROUP_FIELDS, 'group fields differ')
        name = group['group']
        require(isinstance(name, str) and GROUP_PATTERN.fullmatch(name) is not None, 'group name is invalid')
        require(name not in names, 'group names are not unique: ' + name)
        names.add(name)
        split = group['split']
        require(split in SPLIT_GROUP_COUNTS, 'unknown split: ' + str(split))
        counts[split] += 1
        functions = group['functions']
        require(isinstance(functions, list) and functions, 'group omits functions: ' + name)
        require(len(set(functions)) == len(functions), 'group functions are not unique: ' + name)
        require(all(isinstance(value, str) and NAME_PATTERN.fullmatch(value) for value in functions),
                'group function name is invalid: ' + name)
        tests = group['tests']
        require(isinstance(tests, list) and tests, 'group omits tests: ' + name)
        covered = set()
        for test in tests:
            covered.add(read_test(test, functions, name))
        require(set(functions) <= covered, 'a function has no test: ' + name)
        variant_texts = group['variants']
        require(isinstance(variant_texts, dict) and set(variant_texts) == set(variants),
                'group variants differ: ' + name)
        for variant in variants:
            text = variant_texts[variant]
            require(isinstance(text, str) and text.strip() and len(text) <= 2000,
                    'case text is invalid: ' + name + '.' + variant)
            require(text not in texts, 'case texts are not unique: ' + name + '.' + variant)
            texts.add(text)
            require(all(value in text for value in functions), 'case text omits a function: ' + name + '.' + variant)
    require(dict(counts) == SPLIT_GROUP_COUNTS, 'split group counts differ')
    return data


def read_test(test, functions, group_name):
    """校验一项 gold 测试，返回被调用的函数名。"""
    require(isinstance(test, dict), 'test must be an object: ' + group_name)
    if 'call' in test:
        require(set(test) == {'call', 'expect'}, 'call test fields differ: ' + group_name)
        target = test['call']
    else:
        require(set(test) == {'raises'}, 'raises test fields differ: ' + group_name)
        target = test['raises']
    require(isinstance(target, list) and target, 'test call is invalid: ' + group_name)
    require(target[0] in functions, 'test target differs: ' + group_name)
    json.dumps(target)
    return target[0]


def build_plan(cases):
    """生成冻结的尝试计划。同一题的臂顺序按题号交替，两个模型共享该顺序。"""
    rows = []
    index = 0
    for group in cases['groups']:
        for variant in cases['variants']:
            case_id = group['group'] + '.' + variant
            text = group['variants'][variant]
            order = ARMS if index % 2 == 0 else tuple(reversed(ARMS))
            for model in MODELS:
                for arm in order:
                    rows.append({
                        'id': case_id + '.' + model + '.' + arm,
                        'pair_id': case_id + '.' + model,
                        'case_id': case_id, 'group': group['group'], 'split': group['split'],
                        'variant': variant, 'model': model, 'arm': arm, 'text': text,
                        'functions': list(group['functions']), 'tests': group['tests']})
            index += 1
    return rows


def tool_hashes(paths):
    """计算执行前固定的工具摘要。键集合与 diagnostic.verify_inputs 相同。"""
    return {'diagnostic': sha256(tool_path('diagnostic')),
            'batch_controller': sha256(tool_path('batch_controller')),
            'quality': sha256(Path(__file__).resolve()),
            'chat': sha256(paths['chat']),
            'effective': sha256(paths['effective']),
            'cases': sha256(paths['cases'])}


def spec_args(arm, draft_max):
    """返回该臂的启动参数。

    取值来自 spacemit/bench/mtp-r3/diagnostic.py:259-260 的 run_one：direct 不加参数；
    prefix MTP 使用 --spec-type draft-mtp、--spec-draft-n-max 与 --spec-draft-p-min 0.0。
    """
    if arm == 'direct':
        return []
    return ['--spec-type', 'draft-mtp', '--spec-draft-n-max', str(draft_max), '--spec-draft-p-min', '0.0']


def arm_environment(base, libraries, arm):
    """复用环境构造函数。direct 关闭草稿线程，mtp 开启草稿线程。"""
    return base.clean_environment(os.environ, libraries, False, drafting=arm != 'direct')


def extract_source(answer):
    """从回答中取出源码。多个代码块视为判定失败。"""
    blocks = re.findall(r'```(?:python|py)?\s*\n(.*?)```', answer, re.S)
    if len(blocks) > 1:
        raise ValueError('multiple code blocks')
    source = (blocks[0] if blocks else answer).strip()
    if not source:
        raise ValueError('empty source')
    if len(source) > 20000:
        raise ValueError('source too large')
    return source


def text_of(value):
    """把捕获的输出转为文本。超时异常可能返回字节串。"""
    if value is None:
        return ''
    if isinstance(value, bytes):
        return value.decode('utf-8', 'replace')
    return value


def read_quality_result(folder, returncode):
    """读取判定进程的结果文件。协议偏差表示判定装置故障。"""
    path = Path(folder) / 'result.json'
    try:
        result = read_json(path)
    except FileNotFoundError:
        raise RuntimeError('quality harness wrote no result.json')
    except ValueError:
        raise RuntimeError('quality harness wrote an invalid result.json')
    if not isinstance(result, dict) or result.get('stage') != 'model':
        raise RuntimeError('quality harness result stage differs')
    checks = result.get('checks')
    if type(checks) is not int or checks < 0:
        raise RuntimeError('quality harness check count is invalid')
    passed = result.get('passed')
    if not isinstance(passed, bool):
        raise RuntimeError('quality harness verdict is invalid')
    if passed and returncode != 0:
        raise RuntimeError('quality harness exit status differs')
    return result


def assess(row, answer, attempt):
    """在子进程内对固定输入比对 gold 输出。返回质量记录。

    判定进程把结果写入 result.json。结果文件缺失或损坏表示判定装置故障，
    此时抛出异常，worker 以非零状态退出。生成代码的异常由判定进程记录为质量失败。
    """
    try:
        source = extract_source(answer)
    except ValueError as error:
        return {'passed': False, 'checks': 0, 'reason': 'source: ' + str(error),
                'exit': None, 'stdout': '', 'stderr': ''}
    folder = Path(attempt) / 'quality'
    folder.mkdir()
    (folder / 'answer.py').write_text(source, encoding='utf-8')
    (folder / 'check.py').write_text(HARNESS, encoding='utf-8')
    save(folder / 'tests.json', row['tests'])
    try:
        completed = subprocess.run([sys.executable, '-I', '-B', str(folder / 'check.py')],
                                   cwd=str(folder), capture_output=True, text=True,
                                   timeout=QUALITY_TIMEOUT_S)
    except subprocess.TimeoutExpired as error:
        stdout, stderr = text_of(error.stdout), text_of(error.stderr)
        (folder / 'stdout.log').write_text(stdout, encoding='utf-8')
        (folder / 'stderr.log').write_text(stderr, encoding='utf-8')
        return {'passed': False, 'checks': 0, 'reason': 'quality_timeout',
                'exit': None, 'stdout': stdout, 'stderr': stderr}
    (folder / 'stdout.log').write_text(completed.stdout, encoding='utf-8')
    (folder / 'stderr.log').write_text(completed.stderr, encoding='utf-8')
    result = read_quality_result(folder, completed.returncode)
    record = {'checks': result['checks'], 'exit': completed.returncode,
              'stdout': completed.stdout, 'stderr': completed.stderr}
    if not result['passed']:
        record.update(passed=False, reason=str(result.get('reason') or 'quality_failed')[:200])
        return record
    record.update(passed=True, reason='functional')
    return record


def require_payload(payload):
    """核对请求体固定项：关闭思考、关闭前缀缓存、流式返回。

    现有聊天模块在 spacemit/serve/cached-document-chat.py:46 与
    spacemit/release-candidate/tests/chat.py:44 设置 enable_thinking=false。
    """
    options = payload.get('chat_template_kwargs')
    require(isinstance(options, dict) and options.get('enable_thinking') is False,
            'chat template must disable thinking')
    require(payload.get('stream') is True, 'the request must stream')
    return payload


def verify_metrics(response, prompt_count, output_tokens, arm):
    """核对用量与时间字段。协议偏差停止本尝试。"""
    usage = response.get('usage') or {}
    timing = response.get('timings') or {}
    details = usage.get('prompt_tokens_details') or {}
    require(details.get('cached_tokens') == 0, 'prompt cache reuse differs')
    prompt_n = usage.get('prompt_tokens')
    completion_n = usage.get('completion_tokens')
    require(type(prompt_n) is int and prompt_n == prompt_count and timing.get('prompt_n') == prompt_n,
            'prompt token counts differ')
    require(type(completion_n) is int and 0 < completion_n <= output_tokens
            and timing.get('predicted_n') == completion_n, 'completion token counts differ')
    base = load_tool('diagnostic')
    for key in ('prompt_ms', 'predicted_ms'):
        base.finite_positive(timing.get(key), key)
    for key in ('ttft_s', 'wall_s'):
        base.finite_positive(response.get(key), key)
    require(response.get('server_slot') == 0, 'server slot differs')
    generated = timing.get('draft_n', 0)
    accepted = timing.get('draft_n_accepted', 0)
    require(type(generated) is int and type(accepted) is int and 0 <= accepted <= generated,
            'draft counts are invalid')
    # direct 臂关闭草稿线程，因此草稿计数为零。mtp 臂必须出现草稿。
    # 该门禁复用 diagnostic.validate_response 的 direct 与 mtp 分支。
    if arm == 'direct':
        require(generated == 0, 'direct arm reports drafts')
    else:
        require(generated > 0, 'MTP arm reports no drafts')


def classify_response(response, output_tokens):
    """判断回答是否完整。返回 (complete, reason)。"""
    finish = response.get('finish_reason')
    completion = (response.get('usage') or {}).get('completion_tokens')
    answer = response.get('answer') or ''
    if finish != 'stop':
        if finish == 'length' or completion == output_tokens:
            return False, 'output_limit'
        return False, 'finish_reason'
    if completion == output_tokens:
        return False, 'output_limit'
    if response.get('reasoning_text') or ' thinking' in answer:
        return False, 'reasoning_text'
    return True, 'stop'


def base_record(row):
    """建立尝试记录骨架。字段在采集过程中补齐。"""
    return {'case_id': row['case_id'], 'pair_id': row['pair_id'], 'group': row['group'],
            'split': row['split'], 'variant': row['variant'], 'model': row['model'],
            'arm': row['arm'], 'text': row['text'], 'complete': False, 'answer': None,
            'answer_sha256': None, 'prompt_tokens': None, 'completion_tokens': None,
            'wall_s': None, 'ttft_s': None, 'prompt_ms': None, 'predicted_ms': None,
            'draft_n': None, 'draft_n_accepted': None, 'finish_reason': None,
            'stop_reason': None, 'quality': None, 'startup_s': None}


def wait_port_free(port, seconds):
    """等待端口空闲。上一个服务器收尾需要短暂时间。"""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        with socket.socket() as sock:
            if sock.connect_ex(('127.0.0.1', port)) != 0:
                return
        time.sleep(0.5)
    raise Incomplete('port_busy')


def stop_server(process, folder):
    """停止服务器并写入退出码。"""
    terminated = process.poll() is None
    if terminated:
        process.terminate()
        try:
            process.wait(timeout=TERMINATE_GRACE_S)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    save(Path(folder) / 'exit.json',
         {'returncode': process.returncode, 'terminated_by_harness': terminated})


def attempt_once(config, attempt, record):
    """运行一个尝试。完整记录在收尾前写入。"""
    row = config['row']
    paths = {name: Path(value) for name, value in config['paths'].items()}
    base = load_tool('diagnostic')
    chat = load_file('chat', paths['chat'])
    effective = load_file('effective', paths['effective'])
    url = 'http://127.0.0.1:' + str(config['port'])
    wait_port_free(config['port'], PORT_FREE_WAIT_S)
    argv = list(map(str, [paths['server'], '-m', paths['models'] / config['model_files'][row['model']],
                          '--alias', 'local', '--host', '127.0.0.1', '--port', config['port'],
                          '--log-verbosity', config['log_verbosity'],
                          *spec_args(row['arm'], config['draft_max'])]))
    libraries = f'{paths["server"].parent}:{paths["tcm"]}:{paths["spert"] / "lib"}'
    environment = arm_environment(base, libraries, row['arm'])
    save(attempt / 'launch.json', {'argv': argv, 'environment': environment})
    process = None
    with (attempt / 'server.log').open('w') as log:
        try:
            started = time.monotonic()
            process = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT, env=environment)
            base.wait_ready(process, url)
            record['startup_s'] = time.monotonic() - started
            text = (attempt / 'server.log').read_text()
            defaults = effective.verify(text, base.CONFIG, context=config['context'])
            speculation = base.verify_speculation(text, row['arm'])
            with urllib.request.urlopen(url + '/props', timeout=30) as response:
                properties = json.load(response)
            require(properties['total_slots'] == 1, 'slot count differs')
            require(properties['default_generation_settings']['n_ctx'] == config['context'],
                    'context differs')
            save(attempt / 'props.json', {'defaults': defaults, 'speculation': speculation,
                                          'properties': properties})
            payload = chat.request_body(
                [{'role': 'system', 'content': config['system_message']},
                 {'role': 'user', 'content': row['text']}], 'local', 0, config['output_tokens'])
            payload.update(cache_prompt=False, stream_options={'include_usage': True}, verbose=True)
            require_payload(payload)
            save(attempt / 'request.json', payload)
            old_handler = signal.signal(signal.SIGALRM, base.deadline_handler)
            signal.setitimer(signal.ITIMER_REAL, config['request_deadline_s'])
            try:
                try:
                    prompt_count = chat.count_prompt_tokens(url, payload,
                                                            config['request_deadline_s'])
                    require(prompt_count + config['output_tokens'] <= config['context'],
                            'input and output do not fit')
                    response = chat.complete(url, payload, config['request_deadline_s'],
                                             display=False, stream_path=attempt / 'response.sse')
                except TimeoutError:
                    raise Incomplete('request_timeout')
                except (urllib.error.URLError, http.client.HTTPException):
                    raise Incomplete('request_transport')
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, old_handler)
            save(attempt / 'answer.json', response)
            (attempt / 'answer.txt').write_text(response['answer'], encoding='utf-8')
            verify_metrics(response, prompt_count, config['output_tokens'], row['arm'])
            record.update(answer=response['answer'], answer_sha256=response['answer_sha256'],
                          prompt_tokens=prompt_count,
                          completion_tokens=response['usage']['completion_tokens'],
                          wall_s=response['wall_s'], ttft_s=response['ttft_s'],
                          prompt_ms=response['timings']['prompt_ms'],
                          predicted_ms=response['timings']['predicted_ms'],
                          draft_n=response['timings'].get('draft_n', 0),
                          draft_n_accepted=response['timings'].get('draft_n_accepted', 0),
                          finish_reason=response['finish_reason'])
            complete, reason = classify_response(response, config['output_tokens'])
            record['stop_reason'] = reason
            if not complete:
                raise Incomplete(reason)
            record['quality'] = assess(row, response['answer'], attempt)
            record['startup_s'] = round(record['startup_s'], 3)
            record['complete'] = True
            save(attempt / 'record.json', record)
        finally:
            if process is not None:
                stop_server(process, attempt)
    if process.returncode not in (0, -signal.SIGTERM):
        raise RuntimeError('server exited abnormally: ' + str(process.returncode))
    return record


def worker(config_path):
    """执行一个尝试，写入记录与状态。"""
    config = read_json(config_path)
    attempt = Path(config['attempt'])
    require(attempt.is_dir(), 'attempt directory is absent')
    record = base_record(config['row'])
    try:
        attempt_once(config, attempt, record)
    except Incomplete as error:
        record['complete'] = False
        save(attempt / 'record.json', record)
        save(attempt / 'outcome.json', {'status': 'incomplete', 'reason': error.reason})
        print('incomplete: ' + error.reason, file=sys.stderr)
        return 3
    passed = record['quality']['passed']
    save(attempt / 'outcome.json',
         {'status': 'passed' if passed else 'failed',
          'reason': 'complete' if passed else 'quality'})
    return 0 if passed else 2


def read_outcome(folder):
    """读取 worker 的 outcome。缺失或格式错误返回 None。"""
    path = Path(folder) / 'outcome.json'
    try:
        outcome = read_json(path)
    except (FileNotFoundError, ValueError):
        return None
    if not isinstance(outcome, dict) or outcome.get('status') not in ('passed', 'failed', 'incomplete'):
        return None
    return outcome


def read_record(folder):
    """读取尝试记录。缺失或格式错误返回 None。"""
    path = Path(folder) / 'record.json'
    try:
        record = read_json(path)
    except (FileNotFoundError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def evidence_problem(folder, status):
    """比较 controller 状态与 worker 证据。返回 None 或降级结果。

    passed 必须同时有 passed 的 outcome、完整记录、通过的质量与有效时长。
    质量失败必须同时有完整记录与未通过的质量。其他状态不重复核对记录。
    """
    folder = Path(folder)
    outcome = read_outcome(folder)
    if outcome is None:
        if status == 'passed':
            return {'status': 'failed', 'reason': 'outcome_absent'}
    elif outcome.get('status') != status:
        return {'status': 'failed', 'reason': 'outcome_differs'}
    if status != 'passed' and not (status == 'failed' and outcome
                                   and outcome.get('reason') == 'quality'):
        return None
    record = read_record(folder)
    if record is None:
        return {'status': 'failed', 'reason': 'record_absent'}
    if record.get('complete') is not True:
        return {'status': 'failed', 'reason': 'record_incomplete'}
    quality = record.get('quality')
    if not isinstance(quality, dict) or not isinstance(quality.get('passed'), bool):
        return {'status': 'failed', 'reason': 'quality_absent'}
    if quality['passed'] is not (status == 'passed'):
        return {'status': 'failed', 'reason': 'quality_status_differs'}
    try:
        duration_ms(record.get('wall_s'))
    except ValueError:
        return {'status': 'failed', 'reason': 'timing_invalid'}
    return None


def execute(rows, protocol, batch_root, *, pass_fds=()):
    """按计划顺序运行全部尝试。一个失败不阻止其他独立尝试。"""
    controller = load_tool('batch_controller')
    batch_root = Path(batch_root)
    require(not batch_root.exists(), 'batch directory must be new: ' + str(batch_root))
    require(len({row['id'] for row in rows}) == len(rows), 'attempt ids are not unique')
    worker = protocol['worker']
    by_id = {row['id']: row for row in rows}

    def attempt_dir(row):
        return batch_root / 'attempts' / row['id']

    def build_command(row):
        return [sys.executable, '-B', worker, 'worker',
                '--config', str(attempt_dir(row) / 'config.json')]

    jobs = []
    for row in rows:
        jobs.append({'id': row['id'], 'argv': build_command(row),
                     'timeout_s': protocol['job_timeout_s'], 'dependency': 'llama-server'})

    def before(job):
        row = by_id[job['id']]
        folder = attempt_dir(row)
        save(folder / 'config.json', {
            'attempt': str(folder), 'row': row, 'paths': protocol['paths'],
            'system_message': protocol['system_message'],
            'output_tokens': protocol['output_tokens'],
            'request_deadline_s': protocol['request_deadline_s'],
            'context': protocol['context'], 'port': protocol['port'],
            'log_verbosity': protocol['log_verbosity'], 'draft_max': protocol['draft_max'],
            'model_files': protocol['model_files'], 'retries': protocol['retries']})
        return None

    def after(job, folder, status):
        return evidence_problem(folder, status)

    return controller.run(jobs, batch_root, before=before, after=after, pass_fds=pass_fds)


def duration_ms(wall_s):
    """完整请求时长到毫秒。秒值必须有限且为正。"""
    if isinstance(wall_s, bool) or not isinstance(wall_s, (int, float)):
        raise ValueError('wall_s must be a number')
    if not math.isfinite(wall_s) or wall_s <= 0:
        raise ValueError('wall_s must be finite and positive')
    return MS_PER_S * wall_s


def collect_attempts(rows, batch_root):
    """读取每个尝试的状态与记录。控制器为每个尝试写入状态。"""
    entries = []
    for row in rows:
        folder = Path(batch_root) / 'attempts' / row['id']
        require((folder / 'status.json').is_file(), 'attempt status is absent: ' + row['id'])
        record = read_json(folder / 'record.json') if (folder / 'record.json').is_file() else None
        entries.append({'row': row, 'folder': folder,
                        'status': read_json(folder / 'status.json'), 'record': record})
    return entries


def pair_measurement(entry):
    """返回 (原因, 毫秒, 质量)。原因完整时为 None，其余值有效。

    evidence_problem 已核对 passed 与质量失败记录。这里只读 controller 状态。
    """
    status = entry['status']
    code, reason = status.get('status'), status.get('reason')
    if code == 'passed':
        quality = True
    elif code == 'failed' and reason == 'quality':
        quality = False
    else:
        return 'attempt_' + str(code) + ':' + str(reason), None, None
    return None, MS_PER_S * entry['record']['wall_s'], quality


def build_pairs(entries, output_tokens):
    """生成完整时长配对。质量失败的配对保留 false。"""
    order, grouped = [], {}
    for entry in entries:
        pair_id = entry['row']['pair_id']
        if pair_id not in grouped:
            grouped[pair_id] = {}
            order.append(pair_id)
        grouped[pair_id][entry['row']['arm']] = entry
    pairs, excluded = [], []
    for pair_id in order:
        members = grouped[pair_id]
        direct, mtp = members.get('direct'), members.get('mtp')
        if direct is None or mtp is None:
            excluded.append({'id': pair_id, 'reason': 'arm_absent'})
            continue
        problem, direct_ms, direct_quality = pair_measurement(direct)
        if problem is None:
            problem, mtp_ms, mtp_quality = pair_measurement(mtp)
        if problem is not None:
            excluded.append({'id': pair_id, 'reason': problem})
            continue
        pairs.append({
            'id': pair_id, 'group': direct['row']['group'], 'split': direct['row']['split'],
            'text': direct['row']['text'], 'model': direct['row']['model'],
            'output_tokens': output_tokens, 'direct_ms': direct_ms, 'mtp_ms': mtp_ms,
            'direct_quality': direct_quality, 'mtp_quality': mtp_quality})
    return pairs, excluded


def build_pair_metadata(pairs, entries):
    """导出每个配对的两臂词元数与草稿计数。该文件不改变 pairs.jsonl 的训练行。"""
    grouped = {}
    for entry in entries:
        grouped.setdefault(entry['row']['pair_id'], {})[entry['row']['arm']] = entry
    rows = []
    for pair in pairs:
        members = grouped[pair['id']]
        row = {'id': pair['id']}
        for arm in ARMS:
            record = members[arm].get('record') or {}
            row[arm] = {'completion_tokens': record.get('completion_tokens'),
                        'draft_n': record.get('draft_n'),
                        'draft_n_accepted': record.get('draft_n_accepted')}
        rows.append(row)
    return rows


def split_status_counts(entries):
    """按 split 统计尝试状态。"""
    counts = {}
    for entry in entries:
        split = entry['row']['split']
        counts.setdefault(split, Counter())
        counts[split][entry['status']['status']] += 1
    return {split: dict(counts[split]) for split in counts}


def build_report(protocol, summary, pairs, excluded, entries):
    """汇总计划数、状态数、配对数和证据目录。"""
    counts = summary['counts']
    require(sum(counts.values()) == protocol['planned_attempts'],
            'attempt count differs from the frozen plan')
    total_pairs = len(pairs) + len(excluded)
    require(total_pairs == protocol['planned_pairs'], 'pair count differs from the frozen plan')
    return {
        'planned_attempts': protocol['planned_attempts'],
        'settled_attempts': summary['settled'],
        'counts': counts,
        'batch_success': summary['batch_success'],
        'statuses': list(load_tool('batch_controller').STATUSES),
        'pairs': {'planned': protocol['planned_pairs'], 'exported': len(pairs),
                  'quality_false': sum(1 for pair in pairs if pair['direct_quality'] is False
                                       or pair['mtp_quality'] is False),
                  'excluded': excluded},
        'split_attempts': split_status_counts(entries),
        'split_pairs': {split: sum(1 for pair in pairs if pair['split'] == split)
                        for split in SPLIT_GROUP_COUNTS},
        'protocol': {key: protocol[key] for key in
                     ('models', 'arms', 'variants', 'output_tokens', 'request_deadline_s',
                      'job_timeout_s', 'retries', 'context', 'port', 'split_group_counts',
                      'timing')},
        'attempts': [{'id': entry['row']['id'], 'status': entry['status']['status'],
                      'reason': entry['status'].get('reason'),
                      'directory': str(entry['folder'])} for entry in entries]}


def build_manifest(entries):
    """记录每个尝试的证据文件。"""
    names = ('config.json', 'launch.json', 'props.json', 'request.json', 'answer.txt',
             'answer.json', 'response.sse', 'record.json', 'outcome.json', 'status.json', 'server.log',
             'exit.json', 'quality/answer.py', 'quality/check.py', 'quality/tests.json',
             'quality/result.json', 'quality/stdout.log', 'quality/stderr.log')
    rows = []
    for entry in entries:
        folder = Path(entry['folder'])
        row = entry['row']
        status = entry['status']
        rows.append({'id': row['id'], 'pair_id': row['pair_id'], 'case_id': row['case_id'],
                     'group': row['group'], 'split': row['split'], 'variant': row['variant'],
                     'model': row['model'], 'arm': row['arm'],
                     'status': status.get('status'), 'reason': status.get('reason'),
                     'directory': str(folder),
                     'files': {name: str(folder / name) for name in names
                               if (folder / name).is_file()}})
    return rows


def prepare(arguments, *, smoke=False):
    """校验题集与输入路径，冻结计划、协议和工具摘要。"""
    output = Path(arguments.output)
    require(not output.exists(), 'output must be a new directory: ' + str(output))
    names = ('server', 'models', 'spert', 'tcm', 'manifest', 'build_receipt', 'chat',
             'effective', 'cases')
    paths = {name: Path(getattr(arguments, name)).resolve() for name in names}
    for name in ('server', 'manifest', 'build_receipt', 'chat', 'effective', 'cases'):
        require(paths[name].is_file(), name + ' is not a file: ' + str(paths[name]))
    for name in ('models', 'spert', 'tcm'):
        require(paths[name].is_dir(), name + ' is not a directory: ' + str(paths[name]))
    cases = read_cases(paths['cases'])
    rows = build_plan(cases)
    if smoke:
        rows = rows[:len(MODELS) * len(ARMS)]
    planned_attempts = len(rows)
    planned_pairs = len({row['pair_id'] for row in rows})
    require(JOB_TIMEOUT_S >= REQUEST_DEADLINE_S + STARTUP_ALLOWANCE_S + TERMINATE_GRACE_S,
            'job deadline is too small')
    base = load_tool('diagnostic')
    require(tuple(base.MODELS) == MODELS, 'model names differ from the diagnostic harness')
    require(STARTUP_ALLOWANCE_S == base.HEALTH_TIMEOUT_S, 'startup allowance differs from the harness')
    manifest = read_json(paths['manifest'])
    model_files = {}
    for name in MODELS:
        item = (manifest.get('models') or {}).get(name)
        require(isinstance(item, dict), 'manifest omits model ' + name)
        filename, digest = item.get('filename'), item.get('sha256')
        require(isinstance(filename, str) and filename and '/' not in filename,
                'manifest filename is invalid: ' + name)
        require(isinstance(digest, str) and DIGEST_PATTERN.fullmatch(digest) is not None,
                'manifest digest is invalid: ' + name)
        model_files[name] = filename
    tools = tool_hashes(paths)
    protocol = {
        'schema': 1, 'purpose': 'smoke' if smoke else 'gain-training',
        'domain': cases['domain'], 'system_message': cases['system_message'],
        'variants': list(cases['variants']),
        'split_group_counts': dict(SPLIT_GROUP_COUNTS),
        'models': list(MODELS), 'model_files': model_files, 'arms': list(ARMS),
        'planned_attempts': planned_attempts, 'planned_pairs': planned_pairs,
        'output_tokens': OUTPUT_TOKENS,
        'request_deadline_s': REQUEST_DEADLINE_S, 'job_timeout_s': JOB_TIMEOUT_S,
        'retries': RETRIES, 'context': base.CONTEXT, 'log_verbosity': base.LOG_VERBOSITY,
        'draft_max': base.DRAFT_MAX, 'port': PORT, 'worker': str(Path(__file__).resolve()),
        'timing': 'one chat completion request from before the POST is sent to the last stream event; ms = 1000 * wall_s',
        'cases_sha256': tools['cases'],
        'paths': {name: str(path) for name, path in paths.items()},
        'plan_sha256': plan_digest(rows), 'tools_sha256': tools_digest(tools)}
    output.mkdir(parents=True)
    save(output / 'protocol.json', protocol)
    save_lines(output / 'plan.jsonl', rows)
    save(output / 'tools.json', tools)
    print(json.dumps({'planned_attempts': planned_attempts,
                      'planned_pairs': planned_pairs,
                      'split_group_counts': SPLIT_GROUP_COUNTS, 'retries': RETRIES,
                      'output_tokens': OUTPUT_TOKENS,
                      'protocol': str(output / 'protocol.json')}), flush=True)
    return 0


def harness_arguments(paths, protocol, root):
    """为 diagnostic.verify_inputs 组装参数。判定模块是 collect.py 自身。"""
    return SimpleNamespace(
        server=paths['server'], models=paths['models'], spert=paths['spert'],
        tcm=paths['tcm'], manifest=paths['manifest'], build_receipt=paths['build_receipt'],
        chat=paths['chat'], quality=Path(__file__).resolve(),
        effective=paths['effective'], tool_receipt=Path(root) / 'tools.json',
        port=protocol['port'])


def run(arguments):
    """核对收据后运行全部尝试，导出配对与报告。"""
    require(os.environ.get('TMUX'), 'run inside tmux so that an SSH disconnect keeps the batch alive')
    root = Path(arguments.plan).resolve()
    protocol = read_json(root / 'protocol.json')
    rows = read_lines(root / 'plan.jsonl')
    tools = read_json(root / 'tools.json')
    require(rows and len(rows) == protocol['planned_attempts'], 'plan size differs')
    require(len({row['pair_id'] for row in rows}) == protocol['planned_pairs'],
            'plan pair count differs')
    require(plan_digest(rows) == protocol['plan_sha256'], 'plan differs from the frozen digest')
    require(tools_digest(tools) == protocol['tools_sha256'],
            'tool receipt differs from the frozen digest')
    paths = {name: Path(value) for name, value in protocol['paths'].items()}
    require(tool_hashes(paths) == tools, 'tool hashes changed after prepare')
    batch = root / 'batch'
    require(not batch.exists(), 'batch directory must be new: ' + str(batch))
    base = load_tool('diagnostic')
    models, identity = base.verify_inputs(
        harness_arguments(paths, protocol, root), model_names=tuple(protocol['models']),
        extra_tools={'cases': paths['cases'],
                     'batch_controller': tool_path('batch_controller')})
    identity['model_paths'] = {name: str(path) for name, path in models.items()}
    save(root / 'identity.json', identity)
    summary = execute(rows, protocol, batch)
    entries = collect_attempts(rows, batch)
    pairs, excluded = build_pairs(entries, protocol['output_tokens'])
    save_lines(batch / 'pairs.jsonl', pairs)
    save_lines(batch / 'pair_metadata.jsonl', build_pair_metadata(pairs, entries))
    save(batch / 'manifest.json', build_manifest(entries))
    report = build_report(protocol, summary, pairs, excluded, entries)
    save(batch / 'report.json', report)
    print(json.dumps({'planned': report['planned_attempts'], 'counts': report['counts'],
                      'pairs': report['pairs']['exported'], 'batch_success': report['batch_success'],
                      'report': str(batch / 'report.json')}), flush=True)
    return 0 if summary['batch_success'] else 2


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    prepare_parser = commands.add_parser('prepare', help='冻结计划、协议与工具摘要')
    prepare_parser.add_argument('--output', type=Path, required=True)
    prepare_parser.add_argument('--smoke', action='store_true', help='单独冻结首题的四次检查，不用于训练')
    prepare_parser.add_argument('--cases', type=Path, required=True)
    for name in ('server', 'models', 'spert', 'tcm', 'manifest', 'build-receipt', 'chat', 'effective'):
        prepare_parser.add_argument('--' + name, type=Path, required=True)
    run_parser = commands.add_parser('run', help='运行冻结计划并导出报告')
    run_parser.add_argument('--plan', type=Path, required=True)
    worker_parser = commands.add_parser('worker', help='运行一个尝试')
    worker_parser.add_argument('--config', type=Path, required=True)
    arguments = parser.parse_args(argv)
    if arguments.command == 'prepare':
        return prepare(arguments, smoke=arguments.smoke)
    if arguments.command == 'run':
        return run(arguments)
    return worker(arguments.config)


if __name__ == '__main__':
    sys.exit(main())

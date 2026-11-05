"""在 K1 板端重复执行最终臂的固定长输入请求，补足每形状 3 次重复。

控制器复用已核验的 long-context 工具（tools/harness.py、tools/lifecycle.py）。
本脚本只运行最终臂，不启动起点臂。
请求级失败只终止本次请求，保留证据，并继续其他不同请求。
内部错误与磁盘写入失败会停止批次。
"""
import argparse
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import threading
import time
import traceback
import urllib.error
import urllib.request

import harness as common

GIB_KIB = 1024 * 1024
# 能处理的请求级失败：功能错误、断言失败、超时、连接错误与服务器输出无法解析。
# 其他异常（含磁盘写入失败）属于环境或控制器内部错误，必须停止批次。
REQUEST_ERRORS = (RuntimeError, ValueError, TimeoutError, ConnectionError,
                  urllib.error.URLError, json.JSONDecodeError)
FINAL_SERVER_SHA256 = 'f254f174919c0a97ef34366f116705f6d22574cab4c2bfc39928c0d315b5bfbd'
OUTPUT_TOKENS = 65

# 顺序：先短后长，第二轮按相反顺序推进。
# rep 0 为已有最终臂记录：8192 见 2026-10-14 对照，16384 与 32768 见 2026-10-16 容量报告。
PLAN = [
    dict(model='2B', input_tokens=8192, repeat=1),
    dict(model='4B', input_tokens=8192, repeat=1),
    dict(model='2B', input_tokens=16384, repeat=2),
    dict(model='4B', input_tokens=16384, repeat=2),
    dict(model='2B', input_tokens=32768, repeat=1),
    dict(model='4B', input_tokens=32768, repeat=1),
    dict(model='4B', input_tokens=8192, repeat=2),
    dict(model='2B', input_tokens=8192, repeat=2),
    dict(model='2B', input_tokens=32768, repeat=2),
    dict(model='4B', input_tokens=32768, repeat=2),
]

LIMITS = {1024: dict(context=12288, timeout_s=1800),
    8192: dict(context=12288, timeout_s=4 * 3600),
    16384: dict(context=20480, timeout_s=8 * 3600),
    32768: dict(context=36864, timeout_s=24 * 3600)}

# 冒烟计划：单独目录执行，不计入正式矩阵。
PLAN_SMOKE = [
    dict(model='2B', input_tokens=1024, repeat=1),
    dict(model='4B', input_tokens=1024, repeat=1),
]


def save(path, data):
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(data, indent=2) + '\n')
    temp.replace(path)


def mem_available():
    for line in Path('/proc/meminfo').read_text().splitlines():
        if line.startswith('MemAvailable:'):
            return int(line.split()[1])
    raise RuntimeError('MemAvailable is absent')


def label_for(job):
    return f"{job['model']}-p{job['input_tokens']}-r{job['repeat']}"


def verdict(result, samples, violation):
    """按最终采样判定请求结果。内存守护未运行时不得记为通过。"""
    if result.get('status') != 'pass':
        return {}
    if not samples:
        return dict(status='failed', error='memory samples are empty')
    if violation:
        return dict(status='failed', error='memory guard detected: ' + str(violation))
    return {}


def recorded(folder):
    """核对已存在记录的收据并返回结果。没有收据或结果时返回 None。"""
    receipts = folder / 'receipts.json'
    result = folder / 'result.json'
    if not receipts.exists() or not result.exists():
        return None
    for name, value in json.loads(receipts.read_text()).items():
        common.require(common.sha(folder / name) == value, 'existing receipt differs: ' + name)
    return json.loads(result.read_text())


def effective(text, context):
    lines = re.findall(r'^K1_EFFECTIVE_DEFAULTS (.+)$', text, re.MULTILINE)
    common.require(len(lines) == 1, 'effective defaults record differs')
    actual = dict(item.split('=', 1) for item in lines[0].split())
    expected = dict(threads='4', batch_threads='4', batch='32', ubatch='32', context=str(context),
        slots='1', flash='1', gpu='0', key='f16', value='f16', mask='3')
    common.require(actual == expected, 'capacity extension changes optimization defaults')
    return actual


class Batch:
    """按计划逐个请求；每个请求的成功或失败都写入自己的目录。"""

    def __init__(self, plan, root):
        self.plan = plan
        self.root = root
        self.summary = dict(status='running', planned=len(plan), completed=[], failed=[])

    def phase(self, label):
        print(label, flush=True)
        (self.root / 'phase').write_text(label + '\n')
        save(self.root / 'summary.json', self.summary)

    def run(self, handler):
        self.root.mkdir(parents=True, exist_ok=True)
        self.summary.update(skipped=[])
        try:
            labels = [label_for(job) for job in self.plan]
            common.require(len(labels) == len(set(labels)), 'plan has duplicate labels')
            for job in self.plan:
                label = label_for(job)
                folder = self.root / label
                self.phase(label)
                prior = recorded(folder)
                if prior is not None:
                    if label not in self.summary['completed']:
                        self.summary['completed'].append(label)
                    self.summary['last_status'] = prior.get('status')
                    if prior.get('status') == 'pass':
                        self.summary['skipped'].append(label)
                        save(self.root / 'summary.json', self.summary)
                        continue
                    self.summary['failed'].append(label)
                    print(json.dumps(dict(label=label, status='failed', error='recorded failure kept')), flush=True)
                    save(self.root / 'summary.json', self.summary)
                    continue
                try:
                    handler(job, folder)
                    status = 'pass'
                except REQUEST_ERRORS as exc:
                    status = 'failed'
                    folder.mkdir(parents=True, exist_ok=True)
                    (folder / 'traceback.txt').write_text(traceback.format_exc())
                    record = json.loads((folder / 'result.json').read_text()) \
                        if (folder / 'result.json').exists() else dict(job)
                    record.update(status='failed', error=f'{type(exc).__name__}: {exc}')
                    save(folder / 'result.json', record)
                    print(json.dumps(dict(label=label, status=status, error=str(exc))), flush=True)
                    self.summary['failed'].append(label)
                save(folder / 'receipts.json', {p.name: common.sha(p)
                    for p in sorted(folder.iterdir()) if p.is_file() and p.name != 'receipts.json'})
                if label not in self.summary['completed']:
                    self.summary['completed'].append(label)
                self.summary['last_status'] = status
                save(self.root / 'summary.json', self.summary)
            self.summary['status'] = 'pass' if not self.summary['failed'] else 'complete-with-failures'
        except Exception as exc:
            self.summary.update(status='failed', error=f'{type(exc).__name__}: {exc}')
            traceback.print_exc()
            raise
        finally:
            self.phase(self.summary['status'])
        return 0 if self.summary['status'] == 'pass' else 1


class Run:
    def __init__(self, args, plan=PLAN):
        self.a = args
        self.plan = plan
        self.root = args.output
        self.root.mkdir(parents=True, exist_ok=args.resume)
        self.batch = Batch(plan, self.root)
        self.url = 'http://127.0.0.1:' + str(args.port)
        self.models = {n: args.models / item[0] for n, item in common.MODELS.items()}
        self.build = args.original / 'final-r3/build'
        self.prompts = {}

    def identity(self):
        self.batch.phase('identity')
        common.require(os.environ.get('TMUX') and os.environ.get('K1_PACKAGE_LOCK_FD') == '9', 'use common lock in tmux')
        os.fstat(9)
        common.require(subprocess.run(['pgrep', '-x', 'llama-server'], stdout=subprocess.DEVNULL).returncode == 1,
            'another server is active')
        with socket.socket() as sock:
            common.require(sock.connect_ex(('127.0.0.1', self.a.port)) != 0, 'port occupied')
        record = json.loads((self.build / 'build-receipt.json').read_text())
        binaries = {p.name: common.sha(p) for p in sorted((self.build / 'bin').iterdir()) if p.is_file()}
        common.require(binaries == record['binaries'], 'binary identity differs')
        common.require(binaries['llama-server'] == FINAL_SERVER_SHA256, 'final server differs')
        for name, value in record['dependencies'].items():
            common.require(common.sha(name) == value, 'runtime differs')
        models = {}
        for model, path in self.models.items():
            common.require(common.sha(path) == common.MODELS[model][1], 'model identity differs')
            models[model] = dict(path=str(path), sha256=common.MODELS[model][1],
                stat=[path.stat().st_size, path.stat().st_mtime_ns])
        self.pins = dict(build=dict(path=str(self.build), binaries=binaries,
                receipt_sha256=common.sha(self.build / 'build-receipt.json')),
            models=models,
            tools={p.name: common.sha(p) for p in sorted(Path(__file__).parent.iterdir()) if p.is_file()},
            protocol_sha256=common.sha(Path(__file__).parent.parent / 'PROTOCOL.md'),
            plan=self.plan, limits={str(k): v for k, v in LIMITS.items()})
        pinfile = self.root / 'identity.json'
        if pinfile.exists():
            common.require(json.loads(pinfile.read_text())['inputs'] == json.loads(json.dumps(self.pins)),
                'resume identity differs')
        else:
            save(pinfile, dict(inputs=self.pins, hardware=dict(
                uname=subprocess.check_output(['uname', '-a'], text=True),
                meminfo=Path('/proc/meminfo').read_text(), cpuinfo=Path('/proc/cpuinfo').read_text(),
                uid=os.getuid(),
                frequency={str(p): p.read_text() for p in Path('/sys/devices/system/cpu').glob('cpu*/cpufreq/scaling_cur_freq')},
                governor={str(p): p.read_text() for p in Path('/sys/devices/system/cpu').glob('cpu*/cpufreq/scaling_governor')})))
        prompts = self.root / 'prompts.json'
        if prompts.exists():
            self.prompts = json.loads(prompts.read_text())

    def snapshot_tools(self):
        '''把执行时的控制器副本写入批次目录。'''
        target = self.root / 'tools'
        if not target.exists():
            target.mkdir()
            for name in self.pins['tools']:
                (target / name).write_bytes((Path(__file__).parent / name).read_bytes())
        actual = {p.name: common.sha(p) for p in sorted(target.iterdir()) if p.is_file()}
        common.require(actual == self.pins['tools'], 'controller snapshot differs')

    def request(self, job, folder):
        model, length, repeat = job['model'], job['input_tokens'], job['repeat']
        label = label_for(job)
        limits = LIMITS[length]
        parameters = dict(context=limits['context'], timeout_s=limits['timeout_s'])
        record = dict(job, output_tokens=OUTPUT_TOKENS, context=parameters['context'],
            timeout_s=parameters['timeout_s'], identity=common.digest(self.pins))
        common.require(subprocess.run(['pgrep', '-x', 'llama-server'], stdout=subprocess.DEVNULL).returncode == 1,
            'another server is active')
        for n, path in self.models.items():
            common.require([path.stat().st_size, path.stat().st_mtime_ns] == self.pins['models'][n]['stat'],
                'model file changes')
        if folder.exists():
            common.require(not (folder / 'result.json').exists(), 'request record exists: ' + label)
            folder.rename(self.root / (label + '.interrupted-' + str(time.time_ns())))
        folder.mkdir()
        save(folder / 'job.json', record)
        proc = None
        stopped = threading.Event()
        samples = []
        control = dict(deadline=None, violation=None)
        monitor = None
        result = dict(record)
        try:
            common.require(mem_available() >= 8 * GIB_KIB, 'less than 8 GiB available before launch')
            env = common.environment(self.build / 'bin', self.a.spert, self.a.tcm)
            argv = [str(self.build / 'bin/llama-server'), '-m', str(self.models[model]), '--alias', 'local',
                '--host', '127.0.0.1', '--port', str(self.a.port), '-c', str(parameters['context'])]
            save(folder / 'launch.json', dict(argv=argv,
                environment={'LD_LIBRARY_PATH': env['LD_LIBRARY_PATH']}, optimization_environment='absent',
                capacity_override=parameters['context']))
            with (folder / 'server.log').open('w') as log:
                proc = subprocess.Popen(argv, env=env, stdout=log, stderr=subprocess.STDOUT, pass_fds=(9,))
                loaded_at = time.monotonic()

                def sample():
                    try:
                        while not stopped.wait(1):
                            if proc.poll() is not None:
                                break
                            rss = common.life.vmrss_kib(proc.pid)
                            available = mem_available()
                            row = dict(elapsed_s=time.monotonic() - loaded_at, rss_kib=rss,
                                mem_available_kib=available)
                            samples.append(row)
                            reason = None
                            if available < GIB_KIB:
                                reason = 'available memory below 1 GiB'
                            elif rss is None:
                                reason = 'server RSS is unavailable'
                            elif rss > 12 * GIB_KIB:
                                reason = 'server RSS above 12 GiB'
                            elif control['deadline'] and time.monotonic() > control['deadline']:
                                reason = 'request wall-time limit'
                            if reason:
                                control['violation'] = reason
                                proc.terminate()
                                break
                            if len(samples) % 30 == 0:
                                save(self.root / 'progress.json', dict(label=label, pid=proc.pid, **row))
                    except Exception as exc:
                        # 监控停止后，内存守护失效。终止本次请求，记录原因，并上抛。
                        control['violation'] = f'monitor failure: {type(exc).__name__}: {exc}'
                        if proc.poll() is None:
                            proc.terminate()
                        raise

                monitor = threading.Thread(target=sample, daemon=True)
                monitor.start()
                common.life.wait_healthy(proc, self.url, 300)
                with urllib.request.urlopen(self.url + '/props', timeout=30) as response:
                    props = json.load(response)
                save(folder / 'properties.json', props)
                common.require(props['default_generation_settings']['n_ctx'] == parameters['context']
                    and props['total_slots'] == 1, 'actual capacity or slots differ')
                common.require(props['default_generation_settings']['params']['speculative.types'] == 'none',
                    'draft decode enabled')
                save(folder / 'effective-defaults.json', effective((folder / 'server.log').read_text(),
                    parameters['context']))
                if model not in self.prompts:
                    tokens = common.life.make_prompt(self.url, 32768)
                    ids = common.life.post_json(self.url + '/tokenize',
                        dict(content=' a', add_special=False))['tokens']
                    common.require(len(tokens) == 32768 and len(ids) == 1, 'prompt or forced token differs')
                    self.prompts[model] = dict(tokens=tokens, forced_token=ids[0])
                    save(self.root / 'prompts.json', self.prompts)
                common.require(common.life.make_prompt(self.url, 32) == self.prompts[model]['tokens'][:32],
                    'tokenizer differs')
                prompt = self.prompts[model]['tokens'][:length]
                forced = self.prompts[model]['forced_token']
                payload = dict(prompt=prompt, n_predict=OUTPUT_TOKENS, temperature=0, seed=42,
                    cache_prompt=False, stream=True, ignore_eos=True, return_tokens=True, id_slot=0,
                    logit_bias=[[forced, 1000.0]])
                save(folder / 'request.json', payload)
                control['deadline'] = time.monotonic() + parameters['timeout_s']
                measured = common.stream(self.url, payload, parameters['timeout_s'] + 60)
                common.life.verify_cold(measured, length)
                common.require(measured['tokens_predicted'] == measured['timings']['predicted_n'] == OUTPUT_TOKENS,
                    'output count differs')
                common.require(measured['token_ids'] == [forced] * OUTPUT_TOKENS, 'decode history differs')
                common.require(measured['stop_type'] == 'limit' and measured['error'] is None,
                    'request does not complete')
                result.update(measured, prompt_sha256=common.digest(prompt), status='pass')
        finally:
            stopped.set()
            if monitor:
                monitor.join(timeout=3)
            if proc:
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                (folder / 'server-exit-status').write_text(str(proc.returncode) + '\n')
            save(folder / 'memory-samples.json', samples)
            rss = [s['rss_kib'] for s in samples if s['rss_kib'] is not None]
            result.update(rss_kib=common.life.stats(rss),
                min_available_kib=min((s['mem_available_kib'] for s in samples), default=None),
                monitor_violation=control['violation'])
            result.update(verdict(result, samples, control['violation']))
            result.setdefault('status', 'failed')
            save(folder / 'result.json', result)
        common.require(result['status'] == 'pass', result.get('error') or 'request did not pass')

    def run(self):
        try:
            self.identity()
            self.snapshot_tools()
            status = self.batch.run(self.request)
            self.batch.phase('final identity')
            for model, path in self.models.items():
                common.require(common.sha(path) == self.pins['models'][model]['sha256'], 'model identity changes')
            common.require({p.name: common.sha(p) for p in sorted((self.build / 'bin').iterdir()) if p.is_file()}
                == self.pins['build']['binaries'], 'binary identity changes')
            common.require({p.name: common.sha(p) for p in sorted(Path(__file__).parent.iterdir()) if p.is_file()}
                == self.pins['tools'], 'controller changes')
            self.batch.phase('final identity checked')
        except Exception as exc:
            self.batch.summary.update(status='failed', error=f'{type(exc).__name__}: {exc}')
            save(self.root / 'summary.json', self.batch.summary)
            traceback.print_exc()
            raise
        finally:
            save(self.root / 'receipts.json', {str(p.relative_to(self.root)): common.sha(p)
                for p in sorted(self.root.rglob('*')) if p.is_file() and p != self.root / 'receipts.json'})
        return status


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('original', 'output', 'models', 'spert', 'tcm'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--port', type=int, default=18443)
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--smoke', action='store_true', help='运行 2 次 1024 词元冒烟请求')
    args = parser.parse_args()
    for name in ('original', 'output', 'models', 'spert', 'tcm'):
        setattr(args, name, getattr(args, name).resolve())
    raise SystemExit(Run(args, PLAN_SMOKE if args.smoke else PLAN).run())

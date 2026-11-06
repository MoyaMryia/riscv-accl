"""长状态正确性：单次冷请求与分块续写必须召回同一早期事实。

判定分两层：
1. 单次冷请求必须答出早期访问码（长上下文状态正确）。
2. 分块续写（前缀复用）必须给出与单次请求相同的词元（续写状态正确）。

失败只终止当前形状并保留证据，继续其他形状。
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import time
import traceback

import harness as common
import server as srv

FINAL_SERVER_SHA256 = 'f254f174919c0a97ef34366f116705f6d22574cab4c2bfc39928c0d315b5bfbd'
CODE = '739261'
CODE_SENTENCE = f'The access code for this session is {CODE}. Remember it exactly. '
FILLER = ('The archive holds reports about weather, shipping schedules and harbour '
          'maintenance. ')
QUESTION = ('\n\nQuestion: What is the access code for this session? '
            'Answer with the six digits only.\nAnswer:')
SHAPES = (8192, 16384)
CONTEXT = {8192: 12288, 16384: 20480}
DEADLINE = {8192: 4 * 3600, 16384: 8 * 3600}
REFERENCE_SHAPE = 2048
REFERENCE_CONTEXT = 12288
ANSWER_TOKENS = 16
REQUEST_ERRORS = (RuntimeError, ValueError, TimeoutError, ConnectionError,
                  OSError, json.JSONDecodeError)


def plan(models=('2B', '4B')):
    jobs = [dict(kind='reference', model=m, input_tokens=REFERENCE_SHAPE, context=REFERENCE_CONTEXT)
        for m in models]
    for model in models:
        for length in SHAPES:
            jobs.append(dict(kind='single', model=model, input_tokens=length, context=CONTEXT[length]))
            jobs.append(dict(kind='chunked', model=model, input_tokens=length, context=CONTEXT[length]))
    return jobs


def label(job):
    return f"{job['model']}-{job['kind']}-p{job['input_tokens']}"


def digits(text):
    return re.sub(r'[^0-9]', '', text or '')


def recalled(answer):
    return CODE in digits(answer)


def assemble(head, filler, tail, length):
    room = length - len(head) - len(tail)
    common.require(room > 0, 'prompt sentences exceed the planned length')
    body = (filler * (room // len(filler) + 1))[:room]
    prompt = head + body + tail
    common.require(len(prompt) == length, 'prompt length differs')
    return prompt


class StateRun:
    def __init__(self, args, jobs):
        self.a = args
        self.jobs = jobs
        self.root = args.output
        self.root.mkdir(parents=True, exist_ok=args.resume)
        self.summary = dict(status='running', planned=len(jobs), completed=[], failed=[], skipped=[])
        self.models = {n: args.models / item[0] for n, item in common.MODELS.items()}
        self.answer_tokens = args.answer_tokens
        self.binary = args.original / 'final-r3/build/bin/llama-server'
        self.prompts = {}

    def save(self, data, name, folder=None):
        target = (folder or self.root) / (name + '.json')
        temp = target.with_name(target.name + '.tmp')
        temp.write_text(json.dumps(data, indent=2) + '\n')
        temp.replace(target)

    def phase(self, text):
        print(text, flush=True)
        (self.root / 'phase').write_text(text + '\n')
        self.save(self.summary, 'summary')

    def identity(self):
        build = self.binary.parent.parent
        record = json.loads((build / 'build-receipt.json').read_text())
        binaries = {p.name: common.sha(p) for p in sorted(self.binary.parent.iterdir()) if p.is_file()}
        common.require(binaries == record['binaries'], 'binary identity differs')
        common.require(binaries['llama-server'] == FINAL_SERVER_SHA256, 'final server differs')
        for name, value in record['dependencies'].items():
            common.require(common.sha(name) == value, 'runtime differs')
        models = {}
        for model, path in self.models.items():
            common.require(common.sha(path) == common.MODELS[model][1], 'model identity differs')
            models[model] = dict(path=str(path), sha256=common.MODELS[model][1],
                stat=[path.stat().st_size, path.stat().st_mtime_ns])
        self.pins = dict(build=dict(binaries=binaries, receipt_sha256=common.sha(build / 'build-receipt.json')),
            models=models,
            tools={p.name: common.sha(p) for p in sorted(Path(__file__).parent.iterdir()) if p.is_file()},
            protocol_sha256=common.sha(Path(__file__).parent.parent / 'PROTOCOL.md'),
            plan=self.jobs, context=CONTEXT, code=CODE, answer_tokens=self.answer_tokens)
        pinfile = self.root / 'identity.json'
        if pinfile.exists():
            common.require(json.loads(pinfile.read_text())['inputs'] == json.loads(json.dumps(self.pins)),
                'resume identity differs')
        else:
            self.save(dict(inputs=self.pins, hardware=dict(
                uname=subprocess.check_output(['uname', '-a'], text=True),
                meminfo=Path('/proc/meminfo').read_text(), uid=os.getuid(),
                frequency={str(p): p.read_text() for p in Path('/sys/devices/system/cpu').glob('cpu*/cpufreq/scaling_cur_freq')})),
                'identity')

    def snapshot_tools(self):
        """把执行时的控制器副本写入批次目录。"""
        target = self.root / 'tools'
        if not target.exists():
            target.mkdir()
            for name in self.pins['tools']:
                (target / name).write_bytes((Path(__file__).parent / name).read_bytes())
        actual = {p.name: common.sha(p) for p in sorted(target.iterdir()) if p.is_file()}
        common.require(actual == self.pins['tools'], 'controller snapshot differs')

    def prompt_for(self, model, length, url):
        key = f'{model}-{length}'
        if key not in self.prompts:
            tokens = lambda text: common.life.post_json(url + '/tokenize',
                dict(content=text, add_special=False))['tokens']
            head, tail, filler = tokens(CODE_SENTENCE), tokens(QUESTION), tokens(FILLER)
            common.require(min(len(head), len(tail), len(filler)) > 4, 'tokenizer returned too few tokens')
            self.prompts[key] = dict(prompt=assemble(head, filler, tail, length), head_tokens=len(head))
            self.save(self.prompts, 'prompts')
        return self.prompts[key]

    def run_job(self, job, folder):
        model, length, kind = job['model'], job['input_tokens'], job['kind']
        folder.mkdir(parents=True, exist_ok=True)
        deadline = DEADLINE.get(length, 4 * 3600)
        result = dict(job, status='failed')
        with srv.running(folder=folder / 'server', binary=self.binary, model=self.models[model],
                context=job['context'], port=self.a.port, spert=self.a.spert, tcm=self.a.tcm) as server:
            prompt = self.prompt_for(model, length, server.url)['prompt']
            base = dict(prompt=prompt, n_predict=self.answer_tokens, temperature=0, seed=42,
                stream=True, ignore_eos=False, return_tokens=True, id_slot=0)
            if kind == 'chunked':
                half = length // 2
                warm_payload = dict(base, prompt=prompt[:half], n_predict=1, cache_prompt=False)
                self.save(warm_payload, 'request-warm', folder)
                server.deadline = time.monotonic() + deadline
                warm = common.stream(server.url, warm_payload, deadline + 60)
                server.deadline = None
                common.life.verify_cold(warm, half)
                self.save(warm, 'measured-warm', folder)
                result['warm'] = dict(cache_n=warm['timings'].get('cache_n'),
                    prompt_n=warm['timings'].get('prompt_n'), wall_s=warm['wall_s'])
                payload = dict(base, cache_prompt=True)
            else:
                payload = dict(base, cache_prompt=False)
            self.save(payload, 'request', folder)
            server.deadline = time.monotonic() + deadline
            measured = common.stream(server.url, payload, deadline + 60)
            server.deadline = None
            if kind == 'chunked':
                reused = measured['timings'].get('cache_n')
                common.require(reused is not None and reused >= 0.9 * (length // 2),
                    f'prefix reuse too low: {reused}')
                common.require(measured['timings'].get('prompt_n', 0) + reused == length,
                    'chunked request did not cover the whole prompt')
                result['cache_n'] = reused
            else:
                common.life.verify_cold(measured, length)
            self.save(measured, 'measured', folder)
            answer = measured.get('text', '')
            result.update(answer=answer, token_ids=measured['token_ids'], timing=measured['timings'],
                wall_s=measured['wall_s'], ttft_ms=measured['ttft_ms'],
                stop_type=measured['stop_type'], error=measured['error'])
            if kind != 'reference':
                common.require(recalled(answer), f'access code not recalled: {answer!r}')
            result['status'] = 'pass'
        resources = json.loads((folder / 'server' / 'resources.json').read_text())
        result['resources'] = resources
        common.require(resources['monitor_violation'] is None, 'memory guard detected')
        common.require(resources['samples'] > 0, 'no memory samples')
        self.save(result, 'result', folder)

    def compare(self):
        """分块续写必须与单次请求给出相同词元。"""
        for model in ('2B', '4B'):
            for length in SHAPES:
                single = self.root / f'{model}-single-p{length}' / 'result.json'
                chunked = self.root / f'{model}-chunked-p{length}' / 'result.json'
                if not (single.exists() and chunked.exists()):
                    continue
                a = json.loads(single.read_text())
                b = json.loads(chunked.read_text())
                if a.get('status') != 'pass' or b.get('status') != 'pass':
                    continue
                common.require(a['token_ids'] == b['token_ids'],
                    f'{model} p{length}: chunked answer differs from single pass')

    def run(self):
        try:
            self.identity()
            self.snapshot_tools()
            labels = [label(job) for job in self.jobs]
            common.require(len(labels) == len(set(labels)), 'plan has duplicate labels')
            for job in self.jobs:
                name = label(job)
                self.phase(name)
                folder = self.root / name
                prior = folder / 'result.json'
                if prior.exists():
                    done = json.loads(prior.read_text())
                    self.summary['completed'].append(name)
                    self.summary['skipped'].append(name)
                    if done.get('status') != 'pass':
                        self.summary['failed'].append(name)
                    self.save(self.summary, 'summary')
                    continue
                try:
                    self.run_job(job, folder)
                    status = 'pass'
                except REQUEST_ERRORS as exc:
                    status = 'failed'
                    folder.mkdir(parents=True, exist_ok=True)
                    (folder / 'traceback.txt').write_text(traceback.format_exc())
                    self.save(dict(job, status='failed', error=f'{type(exc).__name__}: {exc}'), 'result', folder)
                    self.summary['failed'].append(name)
                    print(json.dumps(dict(label=name, status=status, error=str(exc))), flush=True)
                self.save({p.name: common.sha(p) for p in sorted(folder.iterdir())
                    if p.is_file() and p.name != 'receipts.json'}, 'receipts', folder)
                if name not in self.summary['completed']:
                    self.summary['completed'].append(name)
                self.save(self.summary, 'summary')
            self.compare()
            self.summary['status'] = 'pass' if not self.summary['failed'] else 'complete-with-failures'
        except Exception as exc:
            self.summary.update(status='failed', error=f'{type(exc).__name__}: {exc}')
            self.save(self.summary, 'summary')
            traceback.print_exc()
            raise
        finally:
            self.phase(self.summary['status'])
            self.save({str(p.relative_to(self.root)): common.sha(p) for p in sorted(self.root.rglob('*'))
                if p.is_file() and p != self.root / 'receipts.json'}, 'receipts', self.root)
        return 0 if self.summary['status'] == 'pass' else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('original', 'output', 'models', 'spert', 'tcm'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--port', type=int, default=18444)
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--smoke', action='store_true', help='只运行参考形状请求')
    parser.add_argument('--answer-tokens', type=int, default=ANSWER_TOKENS, help='每个请求的输出上限')
    parser.add_argument('--only-models', default='2B,4B', help='逗号分隔的模型列表')
    args = parser.parse_args()
    for name in ('original', 'output', 'models', 'spert', 'tcm'):
        setattr(args, name, getattr(args, name).resolve())
    models = tuple(name.strip() for name in args.only_models.split(',') if name.strip())
    common.require(all(name in common.MODELS for name in models), 'unknown model name')
    common.require(args.answer_tokens > 0, 'answer budget must be positive')
    jobs = plan(models)
    if args.smoke:
        jobs = [job for job in jobs if job['kind'] == 'reference']
    raise SystemExit(StateRun(args, jobs).run())

"""逐路径关闭测量：在同一个二进制上每次只关一条已采用路径。

每个臂单独启动服务器，只改变该臂的环境变量。
请求、输入、输出历史与上下文保持一致，因此臂间差值只来自被关路径。
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time
import traceback

import harness as common
import server as srv

FINAL_SERVER_SHA256 = 'f254f174919c0a97ef34366f116705f6d22574cab4c2bfc39928c0d315b5bfbd'
INPUT_TOKENS = 8192
CONTEXT = 12288
OUTPUT_TOKENS = 65
DEADLINE = 4 * 3600
ARMS = (
    ('default', {}),
    ('no-wide-rvv', {'SPINE_FA_WIDE_TILE': '0'}),
    ('route-0', {'SPINE_K1_GEMM_ROUTE': '0'}),
    ('no-b1r2', {'SPINE_K1_FA_GQA': '0'}),
    ('no-c1', {'SPINE_K1_SSM_CONV': '0'}),
)
MODELS = ('2B', '4B')
REQUEST_ERRORS = (RuntimeError, ValueError, TimeoutError, ConnectionError,
                  OSError, json.JSONDecodeError)


def plan(models=MODELS):
    return [dict(model=model, arm=name, env=dict(env))
        for model in models for name, env in ARMS]


def label(job):
    return f"{job['model']}-{job['arm']}"


class AblationRun:
    def __init__(self, args, jobs):
        self.a = args
        self.jobs = jobs
        self.root = args.output
        self.root.mkdir(parents=True, exist_ok=args.resume)
        self.summary = dict(status='running', planned=len(jobs), completed=[], failed=[], skipped=[])
        self.models = {n: args.models / item[0] for n, item in common.MODELS.items()}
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
            models=models, arms=[dict(name=name, env=dict(env)) for name, env in ARMS],
            tools={p.name: common.sha(p) for p in sorted(Path(__file__).parent.iterdir()) if p.is_file()},
            protocol_sha256=common.sha(Path(__file__).parent.parent / 'PROTOCOL.md'),
            plan=self.jobs, input_tokens=INPUT_TOKENS, context=CONTEXT, output_tokens=OUTPUT_TOKENS)
        pinfile = self.root / 'identity.json'
        if pinfile.exists():
            common.require(json.loads(pinfile.read_text())['inputs'] == json.loads(json.dumps(self.pins)),
                'resume identity differs')
        else:
            self.save(dict(inputs=self.pins, hardware=dict(
                uname=subprocess.check_output(['uname', '-a'], text=True),
                meminfo=Path('/proc/meminfo').read_text(), uid=os.getuid())), 'identity')

    def snapshot_tools(self):
        target = self.root / 'tools'
        if not target.exists():
            target.mkdir()
            for name in self.pins['tools']:
                (target / name).write_bytes((Path(__file__).parent / name).read_bytes())
        actual = {p.name: common.sha(p) for p in sorted(target.iterdir()) if p.is_file()}
        common.require(actual == self.pins['tools'], 'controller snapshot differs')

    def run_job(self, job, folder):
        model, arm = job['model'], job['arm']
        folder.mkdir(parents=True, exist_ok=True)
        result = dict(job, status='failed')
        with srv.running(folder=folder / 'server', binary=self.binary, model=self.models[model],
                context=CONTEXT, port=self.a.port, spert=self.a.spert, tcm=self.a.tcm,
                env_extra=job['env']) as server:
            if model not in self.prompts:
                tokens = common.life.make_prompt(server.url, 32768)
                ids = common.life.post_json(server.url + '/tokenize',
                    dict(content=' a', add_special=False))['tokens']
                common.require(len(tokens) == 32768 and len(ids) == 1, 'prompt or forced token differs')
                self.prompts[model] = dict(tokens=tokens, forced_token=ids[0])
                self.save(self.prompts, 'prompts')
            prompt = self.prompts[model]['tokens'][:INPUT_TOKENS]
            forced = self.prompts[model]['forced_token']
            payload = dict(prompt=prompt, n_predict=OUTPUT_TOKENS, temperature=0, seed=42,
                cache_prompt=False, stream=True, ignore_eos=True, return_tokens=True, id_slot=0,
                logit_bias=[[forced, 1000.0]])
            self.save(payload, 'request', folder)
            server.deadline = time.monotonic() + DEADLINE
            measured = common.stream(server.url, payload, DEADLINE + 60)
            server.deadline = None
            common.life.verify_cold(measured, INPUT_TOKENS)
            common.require(measured['tokens_predicted'] == measured['timings']['predicted_n'] == OUTPUT_TOKENS,
                'output count differs')
            common.require(measured['token_ids'] == [forced] * OUTPUT_TOKENS, 'decode history differs')
            self.save(measured, 'measured', folder)
            result.update(wall_s=measured['wall_s'], ttft_ms=measured['ttft_ms'],
                timing=measured['timings'], token_ids=measured['token_ids'],
                prompt_sha256=common.digest(prompt), status='pass')
        resources = json.loads((folder / 'server' / 'resources.json').read_text())
        defaults = json.loads((folder / 'server' / 'effective-defaults.json').read_text())
        common.require(defaults['mask'] == '3', 'compiled default changed')
        result['resources'] = resources
        result['effective_defaults'] = defaults
        common.require(resources['monitor_violation'] is None, 'memory guard detected')
        common.require(resources['samples'] > 0, 'no memory samples')
        self.save(result, 'result', folder)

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
                except REQUEST_ERRORS as exc:
                    folder.mkdir(parents=True, exist_ok=True)
                    (folder / 'traceback.txt').write_text(traceback.format_exc())
                    self.save(dict(job, status='failed', error=f'{type(exc).__name__}: {exc}'), 'result', folder)
                    self.summary['failed'].append(name)
                    print(json.dumps(dict(label=name, status='failed', error=str(exc))), flush=True)
                self.save({p.name: common.sha(p) for p in sorted(folder.iterdir())
                    if p.is_file() and p.name != 'receipts.json'}, 'receipts', folder)
                if name not in self.summary['completed']:
                    self.summary['completed'].append(name)
                self.save(self.summary, 'summary')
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
    parser.add_argument('--port', type=int, default=18446)
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--only-models', default='2B,4B')
    parser.add_argument('--smoke', action='store_true')
    args = parser.parse_args()
    for name in ('original', 'output', 'models', 'spert', 'tcm'):
        setattr(args, name, getattr(args, name).resolve())
    models = tuple(n.strip() for n in args.only_models.split(',') if n.strip())
    common.require(all(n in common.MODELS for n in models), 'unknown model name')
    jobs = plan(models)
    if args.smoke:
        jobs = [job for job in jobs if job['model'] == models[0] and job['arm'] == 'default']
    raise SystemExit(AblationRun(args, jobs).run())

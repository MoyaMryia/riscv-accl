"""在新产物上执行短请求：确认官方检查点加工产物能在 K1 上加载并正确回答。

判定：每个模型必须冷启动完成、处理输入、自然停止，并答出已知事实。
失败只终止当前模型并保留证据，继续其他模型。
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

MODELS = ('2B', '4B')
ARTIFACT_NAME = 'official-Q4_0-embQ4_0-dv64k.gguf'
PROMPT = 'The capital of France is'
EXPECTED = 'paris'
ANSWER_TOKENS = 16
CONTEXT = 12288
DEADLINE = 4 * 3600
REQUEST_ERRORS = (RuntimeError, ValueError, TimeoutError, ConnectionError,
                  OSError, json.JSONDecodeError)


def plan(artifacts):
    return [dict(model=model, artifact=str(artifacts / model / ARTIFACT_NAME)) for model in MODELS]


def label(job):
    return f"{job['model']}-official"


class OfficialRun:
    def __init__(self, args, jobs):
        self.a = args
        self.jobs = jobs
        self.root = args.output
        self.root.mkdir(parents=True, exist_ok=args.resume)
        self.summary = dict(status='running', planned=len(jobs), completed=[], failed=[], skipped=[])
        self.binary = args.original / 'final-r3/build/bin/llama-server'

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
        artifacts = {}
        for job in self.jobs:
            path = Path(job['artifact'])
            common.require(path.exists(), 'artifact is absent: ' + str(path))
            artifacts[job['model']] = dict(path=str(path), sha256=common.sha(path),
                bytes=path.stat().st_size, stat=[path.stat().st_size, path.stat().st_mtime_ns])
        self.pins = dict(build=dict(binaries=binaries, receipt_sha256=common.sha(build / 'build-receipt.json')),
            artifacts=artifacts,
            tools={p.name: common.sha(p) for p in sorted(Path(__file__).parent.iterdir()) if p.is_file()},
            protocol_sha256=common.sha(Path(__file__).parent.parent / 'PROTOCOL-OFFICIAL.md'),
            plan=self.jobs, prompt=PROMPT, expected=EXPECTED)
        pinfile = self.root / 'identity.json'
        if pinfile.exists():
            common.require(json.loads(pinfile.read_text())['inputs'] == json.loads(json.dumps(self.pins)),
                'resume identity differs')
        else:
            self.save(dict(inputs=self.pins, hardware=dict(
                uname=subprocess.check_output(['uname', '-a'], text=True),
                meminfo=Path('/proc/meminfo').read_text(), uid=os.getuid())), 'identity')

    def snapshot_tools(self):
        """把执行时的控制器副本写入批次目录。"""
        target = self.root / 'tools'
        if not target.exists():
            target.mkdir()
            for name in self.pins['tools']:
                (target / name).write_bytes((Path(__file__).parent / name).read_bytes())
        actual = {p.name: common.sha(p) for p in sorted(target.iterdir()) if p.is_file()}
        common.require(actual == self.pins['tools'], 'controller snapshot differs')

    def run_job(self, job, folder):
        folder.mkdir(parents=True, exist_ok=True)
        result = dict(job, status='failed')
        with srv.running(folder=folder / 'server', binary=self.binary, model=Path(job['artifact']),
                context=CONTEXT, port=self.a.port, spert=self.a.spert, tcm=self.a.tcm) as server:
            prompt = common.life.post_json(server.url + '/tokenize',
                dict(content=PROMPT, add_special=True))['tokens']
            payload = dict(prompt=prompt, n_predict=ANSWER_TOKENS, temperature=0, seed=42,
                stream=True, ignore_eos=False, return_tokens=True, id_slot=0, cache_prompt=False)
            self.save(payload, 'request', folder)
            server.deadline = time.monotonic() + DEADLINE
            measured = common.stream(server.url, payload, DEADLINE + 60)
            server.deadline = None
            common.life.verify_cold(measured, len(prompt))
            self.save(measured, 'measured', folder)
            answer = measured.get('text', '')
            result.update(answer=answer, token_ids=measured['token_ids'], timing=measured['timings'],
                wall_s=measured['wall_s'], ttft_ms=measured['ttft_ms'],
                stop_type=measured['stop_type'], error=measured['error'])
            common.require(EXPECTED in answer.lower(), f'answer does not contain {EXPECTED}: {answer!r}')
            result['status'] = 'pass'
        resources = json.loads((folder / 'server' / 'resources.json').read_text())
        result['resources'] = resources
        common.require(resources['monitor_violation'] is None, 'memory guard detected')
        common.require(resources['samples'] > 0, 'no memory samples')
        self.save(result, 'result', folder)

    def run(self):
        try:
            self.identity()
            self.snapshot_tools()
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
    for name in ('original', 'output', 'models', 'spert', 'tcm', 'artifacts'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--port', type=int, default=18445)
    parser.add_argument('--resume', action='store_true')
    args = parser.parse_args()
    for name in ('original', 'output', 'models', 'spert', 'tcm', 'artifacts'):
        setattr(args, name, getattr(args, name).resolve())
    raise SystemExit(OfficialRun(args, plan(args.artifacts)).run())

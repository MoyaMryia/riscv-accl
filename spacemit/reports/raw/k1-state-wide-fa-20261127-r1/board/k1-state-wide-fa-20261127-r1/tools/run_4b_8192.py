"""4B 8192 single vs chunked verification with wide-FA tail patch."""
import argparse
import json
import os
import re
import subprocess
import tempfile
import traceback
from pathlib import Path
import time

import harness as common
import server as srv

FINAL_SERVER_SHA256 = 'f254f174919c0a97ef34366f116705f6d22574cab4c2bfc39928c0d315b5bfbd'
PATCHED_GGML_CPU_SHA256 = '86314df2900cc0707529548ec4cc9567b32df79df867955ae6b739ac5dcf56e7'
CODE = '739261'
CODE_SENTENCE = f'The access code for this session is {CODE}. Remember it exactly. '
FILLER = ('The archive holds reports about weather, shipping schedules and harbour '
          'maintenance. ')
QUESTION = ('\n\nQuestion: What is the access code for this session? '
            'Answer with the six digits only.\nAnswer:')
LENGTH = 8192
CONTEXT = 12288
DEADLINE = 4 * 3600
ANSWER_TOKENS = 256
REQUEST_ERRORS = (RuntimeError, ValueError, TimeoutError, ConnectionError,
                  OSError, json.JSONDecodeError)


def planned_jobs():
    return [
        dict(kind='single', model='4B', input_tokens=LENGTH, context=CONTEXT, retries=0, deadline_s=DEADLINE),
        dict(kind='chunked', model='4B', input_tokens=LENGTH, context=CONTEXT, retries=0, deadline_s=DEADLINE),
    ]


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


class Run4B8192:
    def __init__(self, batch_root, original_r3, output, models_dir, spert, tcm, port=18444, answer_tokens=ANSWER_TOKENS):
        self.batch_root = Path(batch_root).resolve()
        self.original_r3 = Path(original_r3).resolve()
        self.root = Path(output).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.models = {'4B': Path(models_dir).resolve() / common.MODELS['4B'][0]}
        self.spert = Path(spert).resolve()
        self.tcm = Path(tcm).resolve()
        self.port = port
        self.answer_tokens = answer_tokens
        self.binary = self.batch_root / 'bin' / 'llama-server'
        self.patched_cpu = self.batch_root / 'bin' / 'libggml-cpu.so.0.16.0'
        self.jobs = planned_jobs()
        self.prompts = {}
        self.statuses = {label(j): 'unattempted' for j in self.jobs}
        self.summary = self._build_summary(status='running')

    def _counts(self):
        c = {k: 0 for k in ('passed', 'failed', 'incomplete', 'blocked', 'unattempted')}
        for st in self.statuses.values():
            c[st] += 1
        return c

    def _build_summary(self, status, token_ids_match=None, first_mismatch=None):
        counts = self._counts()
        gate_passed = (status == 'pass' and counts['passed'] == len(self.jobs) and token_ids_match is True)
        return dict(
            status=status,
            planned=len(self.jobs),
            counts=counts,
            statuses=dict(self.statuses),
            token_ids_match=token_ids_match,
            first_mismatch=first_mismatch,
            gate_passed=gate_passed,
        )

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
        build = self.original_r3 / 'build'
        record = json.loads((build / 'build-receipt.json').read_text())
        common.require(common.sha(self.binary) == FINAL_SERVER_SHA256, 'llama-server sha differs from r3')
        common.require(common.sha(self.patched_cpu) == PATCHED_GGML_CPU_SHA256, 'patched libggml-cpu sha differs')
        for name, value in record['dependencies'].items():
            common.require(common.sha(name) == value, f'runtime differs: {name}')
        model_path = self.models['4B']
        common.require(common.sha(model_path) == common.MODELS['4B'][1], '4B model identity differs')
        self.pins = dict(
            batch_root=str(self.batch_root),
            llama_server_sha256=FINAL_SERVER_SHA256,
            patched_libggml_cpu_sha256=PATCHED_GGML_CPU_SHA256,
            patch_sha256=common.sha(self.batch_root / 'wide-fa-tail.patch'),
            model=dict(path=str(model_path), sha256=common.MODELS['4B'][1]),
            tools={p.name: common.sha(p) for p in sorted(Path(__file__).parent.iterdir()) if p.is_file()},
            plan=self.jobs,
            context=CONTEXT,
            code=CODE,
            answer_tokens=self.answer_tokens,
        )
        self.save(dict(inputs=self.pins, hardware=dict(
            uname=subprocess.check_output(['uname', '-a'], text=True),
            meminfo=Path('/proc/meminfo').read_text(),
            uid=os.getuid(),
            frequency={str(p): p.read_text() for p in Path('/sys/devices/system/cpu').glob('cpu*/cpufreq/scaling_cur_freq')},
        )), 'identity')

    def prompt_for(self, url):
        key = f'4B-{LENGTH}'
        if key not in self.prompts:
            tokens = lambda text: common.life.post_json(url + '/tokenize', dict(content=text, add_special=False))['tokens']
            head, tail, filler = tokens(CODE_SENTENCE), tokens(QUESTION), tokens(FILLER)
            common.require(min(len(head), len(tail), len(filler)) > 4, 'tokenizer returned too few tokens')
            self.prompts[key] = dict(prompt=assemble(head, filler, tail, LENGTH), head_tokens=len(head))
            self.save(self.prompts, 'prompts')
        return self.prompts[key]

    def _verify_proc_maps(self, server):
        maps_text = Path(f'/proc/{server.proc.pid}/maps').read_text()
        libs = sorted({line.split()[-1] for line in maps_text.splitlines() if any(k in line for k in ('ggml', 'spert', 'tcm'))})
        (server.folder / 'maps-ggml.txt').write_text('\n'.join(libs) + '\n')
        expected_cpu = str(self.patched_cpu.resolve())
        prod_cpu = str((self.original_r3 / 'build/bin/libggml-cpu.so.0.16.0').resolve())
        common.require(expected_cpu in libs, f'patched libggml-cpu not mapped: {libs}')
        common.require(prod_cpu not in libs, f'production libggml-cpu unexpectedly mapped: {libs}')

    def run_job(self, job, folder):
        kind = job['kind']
        folder.mkdir(parents=True, exist_ok=True)
        result = dict(job, status='failed')
        with srv.running(folder=folder / 'server', binary=self.binary, model=self.models['4B'],
                         context=job['context'], port=self.port, spert=self.spert, tcm=self.tcm) as server:
            self._verify_proc_maps(server)
            prompt = self.prompt_for(server.url)['prompt']
            base = dict(prompt=prompt, n_predict=self.answer_tokens, temperature=0, seed=42,
                        stream=True, ignore_eos=False, return_tokens=True, id_slot=0)
            if kind == 'chunked':
                half = LENGTH // 2
                warm_payload = dict(base, prompt=prompt[:half], n_predict=1, cache_prompt=False)
                self.save(warm_payload, 'request-warm', folder)
                server.deadline = time.monotonic() + job['deadline_s']
                warm = common.stream(server.url, warm_payload, job['deadline_s'] + 60)
                server.deadline = None
                common.life.verify_cold(warm, half)
                self.save(warm, 'measured-warm', folder)
                result['warm'] = dict(cache_n=warm['timings'].get('cache_n'),
                                      prompt_n=warm['timings'].get('prompt_n'), wall_s=warm['wall_s'])
                payload = dict(base, cache_prompt=True)
            else:
                payload = dict(base, cache_prompt=False)
            self.save(payload, 'request', folder)
            server.deadline = time.monotonic() + job['deadline_s']
            measured = common.stream(server.url, payload, job['deadline_s'] + 60)
            server.deadline = None
            if kind == 'chunked':
                reused = measured['timings'].get('cache_n')
                common.require(reused is not None and reused >= 0.9 * (LENGTH // 2), f'prefix reuse too low: {reused}')
                common.require(measured['timings'].get('prompt_n', 0) + reused == LENGTH, 'chunked did not cover prompt')
                result['cache_n'] = reused
            else:
                common.life.verify_cold(measured, LENGTH)
            self.save(measured, 'measured', folder)
            answer = measured.get('text', '')
            result.update(answer=answer, token_ids=measured['token_ids'], timing=measured['timings'],
                          wall_s=measured['wall_s'], ttft_ms=measured['ttft_ms'],
                          stop_type=measured['stop_type'], error=measured['error'])
            common.require(recalled(answer), f'access code not recalled: {answer!r}')
            result['status'] = 'pass'
        resources = json.loads((folder / 'server' / 'resources.json').read_text())
        result['resources'] = resources
        common.require(resources['monitor_violation'] is None, 'memory guard detected')
        common.require(resources['samples'] > 0, 'no memory samples')
        self.save(result, 'result', folder)

    def compare(self):
        single = self.root / '4B-single-p8192' / 'result.json'
        chunked = self.root / '4B-chunked-p8192' / 'result.json'
        if not (single.exists() and chunked.exists()):
            return None, None
        a = json.loads(single.read_text())
        b = json.loads(chunked.read_text())
        if a.get('status') != 'pass' or b.get('status') != 'pass':
            return None, None
        ta, tb = a['token_ids'], b['token_ids']
        if ta == tb:
            return True, None
        for idx, (xa, xb) in enumerate(zip(ta, tb)):
            if xa != xb:
                return False, dict(index=idx, single_id=xa, chunked_id=xb)
        return False, dict(index=min(len(ta), len(tb)), single_len=len(ta), chunked_len=len(tb))

    def run(self, skip_identity=False):
        if not skip_identity:
            self.identity()
        for job in self.jobs:
            name = label(job)
            self.phase(name)
            folder = self.root / name
            try:
                self.run_job(job, folder)
                self.statuses[name] = 'passed'
            except REQUEST_ERRORS as exc:
                self.statuses[name] = 'failed'
                folder.mkdir(parents=True, exist_ok=True)
                (folder / 'traceback.txt').write_text(traceback.format_exc())
                self.save(dict(job, status='failed', error=f'{type(exc).__name__}: {exc}'), 'result', folder)
                print(json.dumps(dict(label=name, status='failed', error=str(exc))), flush=True)
            self.save({p.name: common.sha(p) for p in sorted(folder.iterdir())
                       if p.is_file() and p.name != 'receipts.json'}, 'receipts', folder)
            self.summary = self._build_summary(status='running')
            self.save(self.summary, 'summary')

        match, mismatch = self.compare()
        counts = self._counts()
        all_ok = (counts['passed'] == len(self.jobs) and match is True)
        final_status = 'pass' if all_ok else 'failed'
        self.summary = self._build_summary(status=final_status, token_ids_match=match, first_mismatch=mismatch)
        self.phase(final_status)
        self.save({str(p.relative_to(self.root)): common.sha(p) for p in sorted(self.root.rglob('*'))
                   if p.is_file() and p != self.root / 'receipts.json'}, 'receipts', self.root)
        return 0 if self.summary['gate_passed'] else 1


def self_test():
    with tempfile.TemporaryDirectory(prefix='k1-state-selftest-') as td:
        td_path = Path(td)
        # 1. Inject failure on single; verify chunked still runs and gate stays False
        r1 = Run4B8192(td_path, td_path, td_path / 'out1', td_path, td_path, td_path)
        ran = []
        def mock_fail_first(job, folder):
            ran.append(job['kind'])
            if job['kind'] == 'single':
                raise RuntimeError('injected single failure')
            folder.mkdir(parents=True, exist_ok=True)
            r1.save(dict(job, status='pass', token_ids=[1, 2, 3]), 'result', folder)
        r1.run_job = mock_fail_first
        rc1 = r1.run(skip_identity=True)
        assert rc1 == 1 and ran == ['single', 'chunked']
        assert r1.summary['counts'] == {'passed': 1, 'failed': 1, 'incomplete': 0, 'blocked': 0, 'unattempted': 0}
        assert sum(r1.summary['counts'].values()) == 2
        assert r1.summary['gate_passed'] is False

        # 2. Both pass individually but token_ids diverge -> gate stays False
        r2 = Run4B8192(td_path, td_path, td_path / 'out2', td_path, td_path, td_path)
        def mock_mismatch(job, folder):
            folder.mkdir(parents=True, exist_ok=True)
            toks = [1, 2, 3] if job['kind'] == 'single' else [1, 9, 3]
            r2.save(dict(job, status='pass', token_ids=toks), 'result', folder)
        r2.run_job = mock_mismatch
        rc2 = r2.run(skip_identity=True)
        assert rc2 == 1 and r2.summary['token_ids_match'] is False
        assert r2.summary['first_mismatch'] == {'index': 1, 'single_id': 2, 'chunked_id': 9}
        assert r2.summary['gate_passed'] is False

        # 3. Both pass and match -> exit 0
        r3 = Run4B8192(td_path, td_path, td_path / 'out3', td_path, td_path, td_path)
        def mock_ok(job, folder):
            folder.mkdir(parents=True, exist_ok=True)
            r3.save(dict(job, status='pass', token_ids=[1, 2, 3]), 'result', folder)
        r3.run_job = mock_ok
        rc3 = r3.run(skip_identity=True)
        assert rc3 == 0 and r3.summary['gate_passed'] is True
    print('SELF_TEST_PASS')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--batch-root', type=Path)
    parser.add_argument('--original-r3', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--models', type=Path)
    parser.add_argument('--spert', type=Path)
    parser.add_argument('--tcm', type=Path)
    parser.add_argument('--port', type=int, default=18444)
    args = parser.parse_args()
    if args.self_test:
        self_test()
        raise SystemExit(0)
    for req_name in ('batch_root', 'original_r3', 'output', 'models', 'spert', 'tcm'):
        common.require(getattr(args, req_name) is not None, f'missing --{req_name}')
    runner = Run4B8192(args.batch_root, args.original_r3, args.output, args.models, args.spert, args.tcm, port=args.port)
    raise SystemExit(runner.run())

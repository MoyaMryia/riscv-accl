#!/usr/bin/env python3
"""采集原 r3 长输入请求的 CPU 热点。"""
import argparse
import datetime
import importlib.util
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.request

HERE = Path(__file__).resolve().parent
BENCH = HERE.parent
CASES = (('2B', 8192, 1800), ('4B', 8192, 3600),
         ('2B', 16384, 3600), ('4B', 16384, 7200))
SMOKE_CASE = ('2B', 128, 120)
STARTUP_S = 300
ANALYSIS_S = 300
PORT = 18089
FREQUENCY_HZ = 99


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


life = module('long_prefill_life', BENCH / 'bench-lifecycle.py')
old = module('long_prefill_parser', BENCH / 'profile-k1-prefill.py')
controller = module('long_prefill_controller', BENCH / 'mtp-r3/batch_controller.py')


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')


def stop(process, sig=signal.SIGTERM):
    if process is None or process.poll() is not None:
        return
    process.send_signal(sig)
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def validate_completion(final, ids, expected):
    if final is None:
        raise ValueError('completion stream has no final event')
    timing = final.get('timings', {})
    if final.get('error') or final.get('stop_type') != 'limit':
        raise ValueError('completion error or unexpected stop')
    if final.get('tokens_predicted') != 1 or len(ids) != 1:
        raise ValueError('completion token count differs from one')
    if timing.get('prompt_n') != expected or timing.get('cache_n') != 0:
        raise ValueError('cold prompt count mismatch')
    elapsed = timing.get('prompt_ms')
    if isinstance(elapsed, bool) or not isinstance(elapsed, (int, float)) or not math.isfinite(elapsed) or elapsed <= 0:
        raise ValueError('prompt time is not finite and positive')
    return {'prompt_tokens': expected, 'prompt_ms': elapsed,
            'prompt_tokens_per_second': expected * 1000 / elapsed,
            'output_ids': ids}


def response_lines(response, log):
    pending = b''
    while True:
        chunk = response.read1(65536)
        if not chunk:
            if pending:
                yield pending
            return
        log.write(chunk)
        log.flush()
        pending += chunk
        while b'\n' in pending:
            line, pending = pending.split(b'\n', 1)
            yield line


def receive(url, payload, timeout, output):
    call = urllib.request.Request(url + '/completion', json.dumps(payload).encode(),
                                  {'Content-Type': 'application/json'})
    final, ids, first = None, [], None
    start = time.monotonic()
    with output.open('wb') as log, urllib.request.urlopen(call, timeout=timeout) as response:
        for raw in response_lines(response, log):
            if not raw.startswith(b'data: ') or raw[6:].strip() == b'[DONE]':
                continue
            event = json.loads(raw[6:])
            if event.get('stop'):
                final = event
                break
            tokens = event.get('tokens', [])
            if not isinstance(tokens, list) or any(type(token) is not int for token in tokens):
                raise ValueError('stream token IDs are invalid')
            if tokens and first is None:
                first = time.monotonic()
            ids.extend(tokens)
    result = validate_completion(final, ids, len(payload['prompt']))
    result.update(wall_s=time.monotonic() - start, ttft_ms=(first - start) * 1000,
                  final_event=final)
    return result


def request(url, payload, timeout, output):
    def expired(signum, frame):
        raise TimeoutError('request deadline expired')
    previous = signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, timeout)
    try:
        return receive(url, payload, timeout, output)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def analyse(path, errors=''):
    text = path.read_text()
    if 'PERF_RECORD_LOST' in text or 'PERF_RECORD_LOST' in errors:
        raise ValueError('perf lost samples')
    result = old.summarize(text)
    result.pop('limitations')
    return result


def verify_identity(root, server, models):
    manifest = json.loads((root / 'manifest.json').read_text())
    receipt = json.loads((root / 'build-receipt.json').read_text())
    source = server.parents[2] / 'source'
    expected = {source / key: value for key, value in manifest['files_sha256'].items()}
    expected.update({server.parent / key: value for key, value in receipt['binaries'].items()})
    expected.update({Path(key): value for key, value in receipt['dependencies'].items()})
    expected.update({models / row['filename']: row['sha256'] for row in manifest['models'].values()})
    checked = {}
    for path, digest in expected.items():
        actual_path = path.resolve()
        if actual_path not in checked:
            checked[actual_path] = old.fast.digest(actual_path)
        if checked[actual_path] != digest:
            raise ValueError('release identity mismatch: ' + str(path))
    save(root / 'identity.json', {str(path): value for path, value in checked.items()})
    with (root / 'dependencies.txt').open('w') as output:
        subprocess.run(['ldd', str(server)], stdout=output, stderr=subprocess.STDOUT,
                       check=True, timeout=30)


def worker(spec_path, output):
    spec = json.loads(spec_path.read_text())
    if (set(spec) != {'model', 'tokens', 'request_timeout_s', 'server', 'model_path'}
            or (spec['model'], spec['tokens'], spec['request_timeout_s']) not in (*CASES, SMOKE_CASE)
            or not all(Path(spec[key]).is_absolute() for key in ('server', 'model_path'))):
        raise ValueError('worker spec does not match the frozen matrix')
    temporary = output / 'worker.pid.tmp'
    temporary.write_text(str(os.getpid()))
    temporary.replace(output / 'worker.pid')
    save(output / 'spec.json', spec)
    context = max(12288, spec['tokens'] + 4096)
    command = [spec['server'], '-m', spec['model_path'], '-t', '4', '-tb', '4',
               '-b', '32', '-ub', '32', '-c', str(context), '--parallel', '1',
               '-ctk', 'f16', '-ctv', 'f16', '-fa', 'on', '-ngl', '0',
               '--host', '127.0.0.1', '--port', str(PORT), '--no-context-shift']
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(('SPINE_', 'SPACEMIT_', 'LLAMA_'))}
    env['LD_LIBRARY_PATH'] = str(Path(spec['server']).parent)
    url = f'http://127.0.0.1:{PORT}'
    server = perf = None
    fds = []
    save(output / 'command.json', command)
    (output / 'started-at').write_text(datetime.datetime.now(datetime.timezone.utc).isoformat())
    with (output / 'server.log').open('w') as log, (output / 'perf.log').open('w') as plog:
        try:
            server = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT)
            life.wait_healthy(server, url, STARTUP_S)
            prompt = life.make_prompt(url, spec['tokens'])
            payload = {'prompt': prompt, 'n_predict': 1, 'temperature': 0, 'seed': 42,
                       'cache_prompt': False, 'stream': True, 'ignore_eos': True,
                       'return_tokens': True, 'id_slot': 0}
            save(output / 'request.json', payload)
            ctl_r, ctl_w = os.pipe()
            ack_r, ack_w = os.pipe()
            fds = [ctl_r, ctl_w, ack_r, ack_w]
            perf_command = ['perf', 'record', '-e', 'cpu-clock:u', '-F', str(FREQUENCY_HZ),
                            '--call-graph', 'fp', '-D', '-1', '--control', f'fd:{ctl_r},{ack_w}',
                            '-p', str(server.pid), '-o', str(output / 'perf.data')]
            save(output / 'perf-command.json', perf_command)
            perf = subprocess.Popen(perf_command, pass_fds=(ctl_r, ack_w), stdout=plog,
                                    stderr=subprocess.STDOUT)
            old.control(perf, ctl_w, ack_r, 'enable')
            result = request(url, payload, spec['request_timeout_s'], output / 'response.sse')
            save(output / 'request-result.json', result)
            old.control(perf, ctl_w, ack_r, 'disable')
            stop(perf, signal.SIGINT)
            if perf.returncode not in (0, -signal.SIGINT):
                raise RuntimeError('perf record failed')
        finally:
            stop(perf, signal.SIGINT)
            stop(server)
            for fd in fds:
                os.close(fd)
    with (output / 'stacks.txt').open('w') as out, (output / 'decode.err').open('w') as err:
        subprocess.run(['perf', 'script', '-i', str(output / 'perf.data'), '--show-lost-events',
                        '-F', 'comm,pid,tid,time,event,ip,sym,dso,period'],
                       stdout=out, stderr=err, check=True, timeout=ANALYSIS_S)
    save(output / 'profile.json', analyse(output / 'stacks.txt', (output / 'decode.err').read_text()))
    (output / 'finished-at').write_text(datetime.datetime.now(datetime.timezone.utc).isoformat())
    save(output / 'outcome.json', {'status': 'passed', 'reason': 'cold_request_and_profile_complete'})


def prepare(root, server, models, smoke=False):
    specs = root / 'specs'
    specs.mkdir()
    cases = (SMOKE_CASE,) if smoke else CASES
    jobs = []
    manifest = json.loads((root / 'manifest.json').read_text())
    for model, tokens, deadline in cases:
        ident = f'{model}-{tokens}'
        spec = {'model': model, 'tokens': tokens, 'request_timeout_s': deadline,
                'server': str(server), 'model_path': str(models / manifest['models'][model]['filename'])}
        target = specs / (ident + '.json')
        save(target, spec)
        jobs.append({'id': ident, 'argv': [sys.executable, str(Path(__file__).resolve()),
                     'worker', str(target), str(root / 'results/attempts' / ident)],
                     'timeout_s': deadline + STARTUP_S + ANALYSIS_S + 60, 'dependency': model})
    save(root / 'plan.json', {'jobs': jobs, 'retries': 0, 'frequency_hz': FREQUENCY_HZ})


def cleanup(job, folder, status):
    pid_path = folder / 'worker.pid'
    if pid_path.exists():
        try:
            os.killpg(int(pid_path.read_text()), signal.SIGKILL)
        except ProcessLookupError:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='mode', required=True)
    prep = commands.add_parser('prepare')
    prep.add_argument('root', type=Path)
    prep.add_argument('server', type=Path)
    prep.add_argument('models', type=Path)
    prep.add_argument('--smoke', action='store_true')
    identity = commands.add_parser('verify')
    identity.add_argument('root', type=Path)
    identity.add_argument('server', type=Path)
    identity.add_argument('models', type=Path)
    run = commands.add_parser('run')
    run.add_argument('root', type=Path)
    work = commands.add_parser('worker')
    work.add_argument('spec', type=Path)
    work.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.mode == 'prepare':
        prepare(args.root.resolve(), args.server.resolve(), args.models.resolve(), args.smoke)
    elif args.mode == 'verify':
        verify_identity(args.root, args.server, args.models)
    elif args.mode == 'worker':
        worker(args.spec, args.output)
    else:
        plan = json.loads((args.root / 'plan.json').read_text())
        summary = controller.run(plan['jobs'], args.root / 'results', after=cleanup)
        return controller.exit_code(summary)
    return 0


if __name__ == '__main__':
    sys.exit(main())

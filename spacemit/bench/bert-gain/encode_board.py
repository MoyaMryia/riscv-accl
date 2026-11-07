#!/usr/bin/env python3
"""在共用锁内启动原生编码器，并执行独立编码核对。"""
import argparse
import json
import os
import signal
from pathlib import Path
import subprocess
import sys

import collect
import encode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('server', 'spert', 'tcm', 'model', 'head', 'reference', 'receipt', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--port', type=int, default=18141)
    args = parser.parse_args()
    if not os.environ.get('TMUX') or os.environ.get('K1_PACKAGE_LOCK_FD') != '9':
        parser.error('必须在 tmux 内持有 FD 9 共用锁')
    os.fstat(9)
    if not 0 < args.port < 65536:
        parser.error('端口必须在 1 至 65535 内')
    base = collect.load_tool('diagnostic')
    active = subprocess.run(['pgrep', '-x', 'llama-server'], capture_output=True)
    if active.returncode != 1:
        raise RuntimeError('已有推理进程，或无法查询进程')
    expected = json.loads(args.receipt.read_text())
    for name in ('model', 'head'):
        if collect.sha256(getattr(args, name)) != expected[name]:
            raise ValueError('编码器产物与收据不同：' + name)
    for path, digest in ((args.server, base.SERVER_SHA),
                         (args.spert / 'lib/libspert.so', base.SPERT_SHA),
                         (args.tcm / 'libspine_tcm.so', base.TCM_SHA)):
        if collect.sha256(path) != digest:
            raise ValueError('原生运行库与收据不同：' + str(path))
    args.output.mkdir(parents=True, exist_ok=False)
    head = encode.bert_runtime.load_head(args.head)
    argv = [str(args.server), '-m', str(args.model), '--host', '127.0.0.1', '--port', str(args.port),
            '--alias', 'router-bert', '--embedding', '--pooling', 'cls', '--embd-normalize', '-1',
            '--ctx-size', str(head['max_tokens']), '--batch-size', str(head['max_tokens']),
            '--ubatch-size', str(head['max_tokens']), '--parallel', '1', '--threads', '4',
            '--threads-batch', '4', '--flash-attn', 'off', '--log-verbosity', '4']
    environment = base.clean_environment(os.environ,
        f'{args.server.parent}:{args.tcm}:{args.spert / "lib"}', lowacc=False)
    collect.save(args.output / 'launch.json', {'argv': argv, 'environment': environment})
    url = f'http://127.0.0.1:{args.port}'
    collect.wait_port_free(args.port, collect.PORT_FREE_WAIT_S)
    with (args.output / 'server.log').open('w') as log:
        process = subprocess.Popen(argv, env=environment, stdout=log, stderr=subprocess.STDOUT)
        try:
            base.wait_ready(process, url)
            result = subprocess.run([sys.executable, str(Path(encode.__file__).resolve()), 'native',
                '--reference', str(args.reference), '--head', str(args.head), '--url', url,
                '--output', str(args.output / 'vectors')])
        finally:
            collect.stop_server(process, args.output)
    if process.returncode not in (0, -signal.SIGTERM):
        raise RuntimeError('编码器异常退出：' + str(process.returncode))
    return result.returncode


if __name__ == '__main__':
    raise SystemExit(main())

"""重复批次用的最小工具集。

sha、digest、require、environment、stream 复制自 2026-10-16 容量批次的
tools/experiment.py。lifecycle 直接复用该批次的 tools/lifecycle.py。
test_repeat.py 逐函数核对这些副本与该批次源文件一致。
只复制本批次使用的函数，不复制含内部错误记录的批次控制器。
"""
import hashlib
import json
import math
import os
import re
import time
import urllib.request
from pathlib import Path

import lifecycle as life


MODELS = {
    '2B': ('Qwen3.5-2B-MTP-Q4_0-embQ4_0-dv64k.gguf', '56f0ddd90dfa0e2456af6cb4718ece419678d21a75d65e27353319b5e431a2fa'),
    '4B': ('Qwen3.5-4B-MTP-Q4_0-embQ4_0-dv64k.gguf', '0adf6cce5df53921606033c39a13fae2054543b78af0e7ff98860e86f078ac0f'),
}


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def environment(binary_dir, spert, tcm, config=None):
    env = {k: v for k, v in os.environ.items()
        if not k.startswith(('SPINE_', 'SPACEMIT_', 'GGML_', 'LLAMA_', 'OMP_', 'GOMP_', 'KMP_'))
        and k not in ('LD_LIBRARY_PATH', 'LD_PRELOAD', 'LD_AUDIT')}
    env['LD_LIBRARY_PATH'] = ':'.join(str(p.resolve()) for p in (binary_dir, tcm, spert / 'lib'))
    if config is not None:
        mask = config['mask']
        env.update(SPINE_FA_WIDE_TILE='1', SPINE_FA_K1_LAYOUT='0', SPINE_K1_GEMM_ROUTE='3',
            SPINE_K1_SSM_CONV='3' if mask & 2 else '0',
            SPINE_GDN_PREFILL='1' if mask & 4 else '0',
            SPINE_K1_GDN_REVISION='1' if mask & 4 else '0',
            SPINE_K1_FA_GQA='1' if mask & 1 else '0', SPINE_K1_FA_DECODE='0',
            SPINE_K1_CONV_SILU='0', SPINE_IME_SCALAR_SCHEDULE='0', SPINE_K1_TRACE='0')
    return env


def effective(text, context):
    """核对编译默认值记录：除容量外不得出现其他改动。"""
    lines = re.findall(r'^K1_EFFECTIVE_DEFAULTS (.+)$', text, re.MULTILINE)
    require(len(lines) == 1, 'effective defaults record differs')
    actual = dict(item.split('=', 1) for item in lines[0].split())
    expected = dict(threads='4', batch_threads='4', batch='32', ubatch='32', context=str(context),
        slots='1', flash='1', gpu='0', key='f16', value='f16', mask='3')
    require(actual == expected, 'capacity extension changes optimization defaults')
    return actual


def stream(url, payload, timeout):
    request = urllib.request.Request(url + '/completion', json.dumps(payload).encode(),
        {'Content-Type': 'application/json'})
    started = time.monotonic()
    first = None
    tokens = []
    text = []
    final = None
    with urllib.request.urlopen(request, timeout=timeout) as response:
        for raw in response:
            if not raw.startswith(b'data: '):
                continue
            body = raw[6:].strip()
            if body == b'[DONE]':
                continue
            item = json.loads(body)
            if item.get('error'):
                raise RuntimeError('completion error: ' + str(item['error']))
            if item.get('stop'):
                final = item
                break
            if item.get('tokens') or item.get('content'):
                if first is None:
                    first = time.monotonic()
                tokens.extend(item.get('tokens') or [])
                text.append(item.get('content', ''))
    finished = time.monotonic()
    require(final is not None and first is not None, 'incomplete response')
    timings = final.get('timings', {})
    require(all(math.isfinite(timings.get(n, float('nan'))) and timings[n] > 0
        for n in ('prompt_ms', 'predicted_ms')), 'nonfinite or empty timing')
    return dict(wall_s=finished - started, ttft_ms=(first - started) * 1000,
        decode_ms=timings['predicted_ms'], timings=timings, token_ids=tokens,
        text=''.join(text), text_sha256=hashlib.sha256(''.join(text).encode()).hexdigest(),
        tokens_predicted=final.get('tokens_predicted'), stop_type=final.get('stop_type'),
        error=final.get('error'))

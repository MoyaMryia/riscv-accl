#!/usr/bin/env python3
"""生成独立编码参考，采集原生向量，并合并完整配对数据。"""
import argparse
import json
import math
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
ROUTER = HERE.parents[1] / 'serve' / 'decode-router'
sys.path.insert(0, str(ROUTER if ROUTER.is_dir() else HERE / 'router'))
import bert_common
import bert_gain
import bert_runtime

# 原生 F32 与 PyTorch 的逐分量绝对误差门槛。
ENCODER_ERROR_LIMIT = 0.02
ENCODE_DEADLINE_S = 45


def read_rows(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def save(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=1) + '\n')


def unique_cases(plan):
    result = {}
    for row in plan:
        result.setdefault(row['case_id'], {'id': row['case_id'], 'text': row['text']})
    return list(result.values())


def reference(args):
    import torch
    from transformers import AutoTokenizer, BertModel
    head = bert_runtime.load_head(args.head)
    tokenizer = AutoTokenizer.from_pretrained(args.encoder, local_files_only=True)
    encoder = BertModel.from_pretrained(args.encoder, local_files_only=True, add_pooling_layer=False).eval()
    torch.set_num_threads(4)
    rows = unique_cases(read_rows(args.plan))
    with torch.no_grad():
        for row in rows:
            tokens = tokenizer.encode(row['text'], add_special_tokens=False)
            selected = bert_common.add_special(tokens, head)
            values = encoder(input_ids=torch.tensor([selected]),
                             attention_mask=torch.ones((1, len(selected)), dtype=torch.long))
            embedding = values.last_hidden_state[0, 0].tolist()
            row.update(selected_token_ids=selected, cls_embedding=embedding)
    with Path(args.output).open('x') as stream:
        json.dump(rows, stream, ensure_ascii=False, allow_nan=False, indent=1)
    return 0


def verify(actual, expected):
    if actual['selected_token_ids'] != expected['selected_token_ids']:
        raise ValueError('原生分词与 PyTorch 参考不同')
    errors = [abs(a - b) for a, b in zip(actual['cls_embedding'], expected['cls_embedding'], strict=True)]
    if max(errors) > ENCODER_ERROR_LIMIT:
        raise ValueError('原生 CLS 与 PyTorch 参考不同')
    return max(errors)


def worker(args):
    row = json.loads(Path(args.request).read_text())
    client = bert_runtime.Client(args.head, args.url, ENCODE_DEADLINE_S)
    begin = time.perf_counter()
    prediction = client.predict(row['text'])
    elapsed = (time.perf_counter() - begin) * 1000
    save(args.output, {'id': row['id'], 'text': row['text'],
                       'prediction': prediction, 'classifier_ms': elapsed})
    verify(prediction, row)
    save(Path(args.output).parent / 'outcome.json', {'status': 'passed', 'reason': 'reference_match'})
    return 0


def native(args):
    import collect
    controller = collect.load_tool('batch_controller')
    rows = json.loads(Path(args.reference).read_text())
    root = Path(args.output)
    root.mkdir(parents=True, exist_ok=False)
    jobs = []
    by_id = {}
    for row in rows:
        # 标识来自冻结计划，只用于新目录内的文件名。
        if not isinstance(row['id'], str) or not controller.ID_PATTERN.fullmatch(row['id']):
            raise ValueError('编码请求标识无效')
        if row['id'] in by_id:
            raise ValueError('编码请求标识重复')
        if not isinstance(row.get('text'), str) or not row['text'].strip():
            raise ValueError('编码文本无效')
        embedding = row.get('cls_embedding')
        if not isinstance(embedding, list) or len(embedding) != bert_gain.EMBEDDING_SIZE or any(
                type(v) not in (int, float) or not math.isfinite(v) for v in embedding):
            raise ValueError(f'参考 CLS 必须包含 {bert_gain.EMBEDDING_SIZE} 个有限数')
        tokens = row.get('selected_token_ids')
        if not isinstance(tokens, list) or len(tokens) < 2 or any(type(v) is not int or v < 0 for v in tokens):
            raise ValueError('参考分词无效')
        by_id[row['id']] = row
        request = root / (row['id'] + '.json')
        save(request, row)
        jobs.append({'id': row['id'], 'timeout_s': ENCODE_DEADLINE_S,
                     'dependency': 'encoder', 'argv': [sys.executable, str(Path(__file__).resolve()),
                         'worker', '--request', str(request), '--head', str(args.head),
                         '--url', args.url, '--output', str(root / 'batch' / 'attempts' / row['id'] / 'vector.json')]})

    summary = controller.run(jobs, root / 'batch')
    save(root / 'summary.json', summary)
    return 0 if summary['batch_success'] else 2


def join(args):
    pairs = read_rows(args.pairs)
    native_root = Path(args.native)
    summary = json.loads((native_root / 'summary.json').read_text())
    if not summary['batch_success']:
        raise ValueError('编码批次未全部通过')
    vectors = {}
    for folder in (native_root / 'batch' / 'attempts').iterdir():
        row = json.loads((folder / 'vector.json').read_text())
        vectors[row['text']] = row
    result = []
    for pair in pairs:
        try:
            source = vectors[pair['text']]
        except KeyError as error:
            raise ValueError(f"配对 {pair['id']} 缺少原生向量") from error
        result.append({**pair, 'embedding': source['prediction']['cls_embedding'],
                       'classifier_ms': source['classifier_ms']})
    with Path(args.output).open('x') as stream:
        for row in result:
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n')
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    ref = modes.add_parser('reference')
    for key in ('plan', 'encoder', 'head', 'output'):
        ref.add_argument('--' + key, type=Path, required=True)
    nat = modes.add_parser('native')
    for key in ('reference', 'head', 'output'):
        nat.add_argument('--' + key, type=Path, required=True)
    nat.add_argument('--url', required=True)
    work = modes.add_parser('worker')
    for key in ('request', 'head', 'output'):
        work.add_argument('--' + key, type=Path, required=True)
    work.add_argument('--url', required=True)
    merge = modes.add_parser('join')
    for key in ('pairs', 'native', 'output'):
        merge.add_argument('--' + key, type=Path, required=True)
    args = parser.parse_args()
    return globals()[args.mode](args)


if __name__ == '__main__':
    raise SystemExit(main())

#!/usr/bin/env python3
"""核对实际上传压缩包，并写出机器可读的验收收据。

本脚本只读取压缩包与成果包收据，不生成也不改写压缩包。
每个门禁在失败时以非零状态退出，并打印失败的槽位与原因。
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

import portal_context

MAX_BYTES = portal_context.MAX_UPLOAD_BYTES
# 词表夹具位于两个源码树的 models/ 目录，文件名前缀固定。其余 .gguf 拒绝。
VOCABULARY = re.compile(r'(^|/)(converter-source|runtime/source)/models/ggml-vocab-[^/]*\.gguf$')
VOCABULARY_MAX_BYTES = 20 * 1000 * 1000
VIDEO_SUFFIXES = ('.mp4', '.mov', '.mkv', '.webm', '.avi')
# 技术文档槽位只放三份 PDF。
TECHNICAL_DOCS = ('01-model-conversion-and-deployment.pdf',
                  '02-performance-report.pdf', '03-design.pdf')
# 每个槽位必须出现的入口文件。
SLOT_FILES = {
    'code-and-scripts': ('README.md', 'SUBMISSION-CHECKLIST.md', 'deploy.sh',
                         'deploy.py', 'rss-watch.py', 'runtime/build/bin/llama-server'),
    'technical-docs': TECHNICAL_DOCS,
    'evidence': ('README.md', 'SUBMISSION-CHECKLIST.md', 'manifest.json',
                 'evidence/report-receipt.json'),
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pdf_pages(path):
    result = subprocess.run(['pdfinfo', str(path)], capture_output=True, text=True)
    if result.returncode:
        raise SystemExit('无法读取 PDF 页数：' + str(path))
    return int(re.search(r'^Pages:\s+(\d+)$', result.stdout, re.M).group(1))


def inspect(archive, receipt, reference, docs):
    """解压一个压缩包，逐项核对文件、链接、报告与权重。"""
    result = {'archive': archive.name, 'bytes': archive.stat().st_size}
    if result['bytes'] > MAX_BYTES:
        raise SystemExit(f'{archive.name} 超过上限：{result["bytes"]} 字节')
    result.update(portal_context.check_archive(archive))
    with tempfile.TemporaryDirectory(prefix='k1-portal-audit-') as directory:
        root = Path(directory)
        files = 0
        with zipfile.ZipFile(archive) as stream:
            names = [member.filename for member in stream.infolist()]
            for member in stream.infolist():
                name = PurePosixPath(member.filename)
                if name.is_absolute() or '..' in name.parts or not name.parts:
                    raise SystemExit('压缩包路径无效：' + member.filename)
                if member.is_dir() or stat.S_ISLNK(member.external_attr >> 16):
                    continue
                files += 1
                target = root.joinpath(*name.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with stream.open(member) as source, target.open('xb') as output:
                    shutil.copyfileobj(source, output)
        slot = root / PurePosixPath(names[0]).parts[0]
        result['files'] = files
        result['required'] = check_required(slot)
        if slot.name == 'technical-docs':
            result['technical_docs'] = check_docs(slot, docs)
        if (slot / 'reports').is_dir():
            result['reports'] = check_reports(slot, receipt, reference)
            result['pdf_pages'] = check_pages(slot, receipt)
        result['model_weights'] = check_weights(slot)
    return result


def check_required(slot):
    """每个槽位必须包含其固定入口文件；技术文档槽位必须等于报告源。"""
    names = SLOT_FILES.get(slot.name)
    if names is None:
        raise SystemExit('未知槽位：' + slot.name)
    missing = [name for name in names if not (slot / name).is_file()]
    if missing:
        raise SystemExit(f'{slot.name} 缺少文件：{missing[:3]}')
    return len(names)


def check_docs(slot, docs):
    """技术文档槽位的三份 PDF 必须与报告源逐字节相同。"""
    for name in TECHNICAL_DOCS:
        if digest(slot / name) != digest(docs / name):
            raise SystemExit(f'{slot.name} 的技术文档与报告源不同：{name}')
    return len(TECHNICAL_DOCS)


def check_reports(slot, receipt, reference):
    """包内 reports/ 必须与收据一致；PDF 与 TeX 必须与报告源一致。"""
    reports = slot / 'reports'
    if not reports.is_dir():
        raise SystemExit(f'{slot.name} 缺少 reports/ 目录')
    expected = receipt['files']
    # reports/README.md 是目录索引，收据只登记报告文件。
    actual = sorted(str(path.relative_to(reports)) for path in reports.rglob('*')
                    if path.is_file() and path.name != 'README.md')
    if actual != sorted(expected):
        raise SystemExit(f'{slot.name} 的报告集合与收据不同')
    for name in ('SUBMISSION-REPORT.pdf', 'SUBMISSION-ZH.pdf'):
        if name not in expected:
            raise SystemExit('收据缺少报告：' + name)
    for name, meta in expected.items():
        path = reports / name
        if digest(path) != meta['sha256'] or path.stat().st_size != meta['bytes']:
            raise SystemExit(f'{slot.name} 的报告身份不同：{name}')
    for name in ('SUBMISSION-REPORT.pdf', 'SUBMISSION-REPORT.tex',
                 'SUBMISSION-ZH.pdf', 'SUBMISSION-ZH.tex'):
        if digest(reports / name) != digest(reference / name):
            raise SystemExit(f'{slot.name} 的报告与报告源不同：{name}')
    return len(expected)


def check_pages(slot, receipt):
    """PDF 页数必须与收据记录一致。"""
    pages = {}
    for name, key in (('SUBMISSION-REPORT.pdf', 'SUBMISSION-REPORT'),
                      ('SUBMISSION-ZH.pdf', 'SUBMISSION-ZH')):
        path = slot / 'reports' / name
        if not path.is_file():
            raise SystemExit(f'{slot.name} 缺少报告：{name}')
        pages[name] = pdf_pages(path)
        if pages[name] != receipt['pdf_pages'][key]:
            raise SystemExit(f'{slot.name} 的 {name} 页数为 {pages[name]}，'
                             f'收据记录 {receipt["pdf_pages"][key]}')
    return pages


def check_video(archive):
    """核对演示视频压缩包的大小与内容。"""
    if not archive.is_file():
        raise SystemExit('缺少演示视频压缩包：' + str(archive))
    result = {'archive': archive.name, 'bytes': archive.stat().st_size}
    if result['bytes'] > MAX_BYTES:
        raise SystemExit(f'{archive.name} 超过上限：{result["bytes"]} 字节')
    with zipfile.ZipFile(archive) as stream:
        names = [PurePosixPath(member.filename) for member in stream.infolist()]
    roots = {name.parts[0] for name in names if name.parts}
    if len(roots) != 1:
        raise SystemExit('视频压缩包必须包含一个根目录')
    videos = [str(name) for name in names
              if name.suffix.lower() in VIDEO_SUFFIXES and len(name.parts) >= 2]
    if not videos:
        raise SystemExit('视频压缩包根目录中没有视频文件')
    result['videos'] = videos
    return result


def check_weights(slot):
    """拒绝模型权重。词表夹具必须小于上限。"""
    weights, vocabulary = [], 0
    for path in slot.rglob('*.gguf'):
        relative = str(path.relative_to(slot))
        if VOCABULARY.search(relative):
            if path.stat().st_size > VOCABULARY_MAX_BYTES:
                raise SystemExit(f'{slot.name} 的词表夹具超过上限：{relative}')
            vocabulary += 1
            continue
        weights.append(relative)
    if weights:
        raise SystemExit(f'{slot.name} 包含模型文件：{weights[:3]}')
    return {'vocabulary_files': vocabulary, 'model_files': 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', type=Path, required=True)
    parser.add_argument('--archives', type=Path, required=True)
    parser.add_argument('--video', type=Path)
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--docs', type=Path, required=True)
    parser.add_argument('--json', type=Path)
    args = parser.parse_args()
    receipt_path = args.package / 'evidence/report-receipt.json'
    if not receipt_path.is_file():
        raise SystemExit('缺少报告收据：' + str(receipt_path))
    receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
    video = args.video.resolve() if args.video is not None else None
    archive = [item for item in sorted(args.archives.glob('*.zip'))
               if item.resolve() != video]
    if not archive:
        raise SystemExit('没有压缩包：' + str(args.archives))
    result = {'archives': [inspect(item, receipt, args.reference, args.docs)
                           for item in archive]}
    result['video'] = check_video(video) if video is not None else None
    result['final_submission_ready'] = video is not None
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.json is not None:
        args.json.write_text(text + '\n', encoding='utf-8')
    print(text)
    if result['video'] is None:
        print('缺少提交页要求的演示视频压缩包。', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

#!/usr/bin/env python3
"""把当前报告、入口页与清单同步到已组装的成果包目录。

用法：python3 spacemit/final-release/update-package.py [--package DIR]
成果包目录必须已存在并含 manifest.json、project/ 与 reports/。
脚本不复制模型权重，不改写 evidence/ 中的原始归档。
"""
import argparse
import json
import os
import shutil
import subprocess

from report_files import REPORTS, sha
from portal_context import LINK, check_manifest_reports, entry_points, local, prepare_source
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = Path(__file__).resolve().parent
SUBMISSION = TEMPLATES / 'submission'
ENTRY_PAGES = {
    'README.md': 'README.md',
    'SUBMISSION-CHECKLIST.md': 'SUBMISSION-CHECKLIST.md',
    'docs/DEPENDENCIES.md': 'DEPENDENCIES.md',
    'docs/DEPLOYMENT.md': 'DEPLOYMENT.md',
    'docs/DESIGN.md': 'DESIGN.md',
    'docs/MODEL-CONVERSION.md': 'MODEL-CONVERSION.md',
}
NOT_IN_SUMS = {'SHA256SUMS', 'evidence/report-refresh-receipt.json'}
# 上传包输出目录不进入成果包清单，避免压缩包引用自身。
NOT_IN_SUMS_DIRS = ('portal-upload',)
# 部署入口与软内存记录器随包更新。
TOP_FILES = ('deploy.sh', 'deploy.py', 'rss-watch.py')


def package_text(text, destination):
    prefix = '' if destination in ('README.md', 'SUBMISSION-CHECKLIST.md') else '../'
    # 原始记录与运行材料只存在于 project/ 与 runtime/。
    text = text.replace('(../../reports/raw/', f'({prefix}project/spacemit/reports/raw/')
    text = text.replace('(../../reports/', f'({prefix}reports/')

    text = text.replace('(../../tcm/README.md)', f'({prefix}tcm/README.md)'
                        if prefix else '(tools/tcm/README.md)')
    if destination == 'README.md':
        for name in ('DEPENDENCIES', 'DEPLOYMENT', 'DESIGN', 'MODEL-CONVERSION'):
            text = text.replace(f']({name}.md)', f'](docs/{name}.md)')
    return text


def copy_entry_pages(package):
    for destination, name in ENTRY_PAGES.items():
        text = (SUBMISSION / name).read_text(encoding='utf-8')
        (package / destination).write_text(
            package_text(text, destination), encoding='utf-8')


def copy_reports(repo, package):
    project = package / 'project'
    reports = package / 'reports'
    queue = [repo / 'spacemit/reports' / name for name in REPORTS]
    seen = set()
    tracked = subprocess.run(['git', '-C', str(repo), 'ls-files', '-z'],
                             check=True, capture_output=True, text=True).stdout.split('\0')
    while queue:
        source = queue.pop().resolve()
        if source in seen or not source.is_relative_to(repo):
            continue
        seen.add(source)
        if not source.exists():
            raise SystemExit('缺少报告引用来源：' + str(source.relative_to(repo)))
        relative = source.relative_to(repo)
        destination = project / relative
        if source.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
            if relative.parts[0] == 'lab':
                records = [path for path in source.rglob('*') if path.is_file() and path.suffix in
                           ('.json', '.jsonl', '.md', '.txt', '.log', '.csv', '.py', '.sh', '.sha256')]
            else:
                prefix = relative.as_posix() + '/'
                records = [repo / name for name in tracked if name.startswith(prefix)]
            for record in records:
                output = project / record.relative_to(repo)
                output.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(record, output)
            if (source / 'README.md').exists():
                queue.append(source / 'README.md')
            continue
        if source.suffix in ('.gguf', '.safetensors'):
            raise SystemExit('成果包不得包含模型权重：' + str(source))
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        if source.suffix == '.md' and 'raw' not in source.parts and 'snapshots' not in source.parts:
            queue += [source.parent / target.partition('#')[0]
                      for _, target in LINK.findall(source.read_text(encoding='utf-8'))
                      if local(target)]
    for name in REPORTS:
        source = repo / 'spacemit/reports' / name
        destination = reports / name
        if source.suffix != '.md':
            shutil.copy2(source, destination)
            continue

        def link(match):
            label, target = match.groups()
            if not local(target):
                return match.group(0)
            path, separator, fragment = target.partition('#')
            mapped = project / (source.parent / path).resolve().relative_to(repo)
            target = os.path.relpath(mapped, reports)
            return f'[{label}]({target}{separator}{fragment})'

        destination.write_text(LINK.sub(link, source.read_text(encoding='utf-8')),
                               encoding='utf-8')
    return seen


def update_manifest(package, receipt):
    path = package / 'manifest.json'
    manifest = json.loads(path.read_text(encoding='utf-8'))
    manifest.update(
        status='verified-limited',
        official_conversion_completed=True,
        converter_commit=receipt['commit'],
        reports=dict(canonical='project/spacemit/reports/SUBMISSION-REPORT.pdf',
                     portable='reports/SUBMISSION-REPORT.pdf',
                     canonical_zh='project/spacemit/reports/SUBMISSION-ZH.pdf',
                     portable_zh='reports/SUBMISSION-ZH.pdf'),
        validation_reports=['reports/' + name for name in REPORTS])
    manifest.pop('limits', None)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def check_links(package):
    check_manifest_reports(package)
    checked = 0
    for path in entry_points(package):
        for _, target in LINK.findall(path.read_text(encoding='utf-8')):
            if not local(target):
                continue
            resolved = (path.parent / target.partition('#')[0]).resolve()
            if not resolved.is_relative_to(package) or not resolved.exists():
                raise SystemExit(f'成果包链接失效：{path} -> {target}')
            checked += 1
    return checked


def write_sums(package):
    lines = []
    for path in sorted(package.rglob('*')):
        relative = path.relative_to(package)
        if relative.parts[0] in NOT_IN_SUMS_DIRS:
            continue
        if path.is_file() and not path.is_symlink() and relative.as_posix() not in NOT_IN_SUMS:
            lines.append(f'{sha(path)}  {path.relative_to(package).as_posix()}\n')
    (package / 'SHA256SUMS').write_text(''.join(lines), encoding='utf-8')
    return len(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository', type=Path, default=ROOT)
    parser.add_argument('--package', type=Path, default=ROOT / 'final-release')
    args = parser.parse_args()
    repo = args.repository.resolve()
    package = args.package.resolve()
    for name in ('manifest.json', 'project', 'reports', 'evidence'):
        if not (package / name).exists():
            raise SystemExit('成果包缺少：' + name)
    source_receipt = json.loads(
        (repo / 'lab/final-default-20261013/release/k1-final-20261013-r3/'
         'model-materials/metadata/converter-source-receipt.json').read_text())
    production_archive = (repo / 'lab/final-default-20261013/release/'
                          'k1-final-20261013-r3.tar.gz')
    if not production_archive.exists():
        raise SystemExit('缺少原生产归档：' + str(production_archive))
    for name in TOP_FILES:
        shutil.copy2(TEMPLATES / name, package / name)
    copy_entry_pages(package)
    seen = copy_reports(repo, package)
    update_manifest(package, source_receipt)
    prepare_source(package)
    checked = check_links(package)
    files = write_sums(package)
    receipt = {
        'status': 'pass',
        'package': str(package),
        'files': files,
        'package_links_checked': checked,
        'project_paths': len(seen),
        'production_archive_sha256': sha(production_archive),
        'source_commit': source_receipt['commit'],
        'not_in_sum': sorted(NOT_IN_SUMS | {name + '/' for name in NOT_IN_SUMS_DIRS}),
    }
    (package / 'evidence/report-refresh-receipt.json').write_text(
        json.dumps(receipt, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(json.dumps(receipt, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()

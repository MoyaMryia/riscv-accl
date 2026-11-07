#!/usr/bin/env python3
"""补齐分槽压缩包的文档上下文，并检查实际交付路径。"""
import argparse
import json
from pathlib import Path, PurePosixPath
import os
import re
import shutil
import shlex
import stat
import subprocess
import sys
import tempfile
import zipfile

LINK = re.compile(r'\[([^\]]+)\]\(([^\s)]+)\)')
# 已记录的历史归档为 2,680,764,089 字节，上传包保留其外附散列收据。
HISTORICAL_ARCHIVE = Path('project/lab/integrated-20261013/release/k1-unified-20261013-rc1.tar.gz')
HISTORICAL_REPORT = Path('project/spacemit/reports/2026-10-13-unified-release-candidate.md')
CONTEXT_DIRS = ('docs', 'reports', 'project', 'tools/tcm')
CONTEXT_FILES = ('README.md', 'SUBMISSION-CHECKLIST.md')
WRITING_SOURCE = 'https://github.com/MoyaMryia/Project-Mozart/blob/main/docs/WRITING.md'
UPLOAD_GUIDE = Path('project/spacemit/final-release/submission/PORTAL-UPLOAD.md')
UPLOAD_SOURCE = 'https://github.com/MoyaMryia/riscv-accl/blob/main/spacemit/final-release/submission/PORTAL-UPLOAD.md'


def local(target):
    return '://' not in target and not target.startswith(('#', '/', 'mailto:', 'app:'))


def prepare_source(package):
    """在派生报告中把历史大归档链接改为既有散列收据。"""
    path = package / HISTORICAL_REPORT
    text = path.read_text(encoding='utf-8')

    def receipt_link(match):
        label, target = match.groups()
        if local(target) and (path.parent / target).resolve() == package / HISTORICAL_ARCHIVE:
            receipt = target + '.sha256'
            if not (path.parent / receipt).is_file():
                raise SystemExit('缺少历史归档散列收据：' + receipt)
            return f'{label}（身份见 SHA-256 收据）'
        return match.group(0)

    path.write_text(LINK.sub(receipt_link, text), encoding='utf-8')
    for page in (package / 'project').rglob('*.md'):
        if page == package / UPLOAD_GUIDE or {'raw', 'snapshots'} & set(page.relative_to(package).parts):
            continue
        original = page.read_text(encoding='utf-8')
        rewritten = original.replace('(../../../Project-Mozart/docs/WRITING.md)',
                                     '(' + WRITING_SOURCE + ')')

        def upload_link(match):
            label, target = match.groups()
            if local(target) and (page.parent / target).resolve() == package / UPLOAD_GUIDE:
                return f'[{label}]({UPLOAD_SOURCE})'
            return match.group(0)

        rewritten = LINK.sub(upload_link, rewritten)
        if rewritten != original:
            page.write_text(rewritten, encoding='utf-8')
    # 上传指南记录最终压缩包大小，保留在包外以消除自引用。
    (package / UPLOAD_GUIDE).unlink(missing_ok=True)


def copy_context(package, destination):
    """复制派生文档、源码上下文与收据，跳过已记录的大归档。"""
    def ignored(directory, names):
        return [name for name in names
                if Path(directory) / name == package / HISTORICAL_ARCHIVE]

    for name in CONTEXT_DIRS:
        shutil.copytree(package / name, destination / name,
                        symlinks=True, dirs_exist_ok=True, ignore=ignored)
    for name in CONTEXT_FILES:
        shutil.copy2(package / name, destination / name)


def check_manifest_reports(package):
    manifest = json.loads((package / 'manifest.json').read_text(encoding='utf-8'))
    if 'validation_reports' not in manifest:
        raise SystemExit('成果包清单缺少 validation_reports')
    for target in manifest['validation_reports']:
        resolved = (package / target).resolve()
        if not resolved.is_relative_to(package) or not resolved.is_file():
            raise SystemExit('成果包报告引用失效：' + target)


def check_context(package):
    """从交付入口逐层检查文档链接，不改写原始记录。"""
    if (package / 'manifest.json').exists():
        check_manifest_reports(package)
    queue = [package / name for name in CONTEXT_FILES]
    queue += list((package / 'docs').glob('*.md'))
    queue += list((package / 'reports').glob('*.md'))
    queue += [package / 'model-materials/README.md', package / 'model-materials/tools/README.md']
    seen = set()
    links = 0
    for path in queue:
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        for _, target in LINK.findall(path.read_text(encoding='utf-8')):
            if not local(target):
                continue
            resolved = (path.parent / target.partition('#')[0]).resolve()
            if not resolved.is_relative_to(package) or not resolved.exists():
                raise SystemExit(f'上传包文档链接失效：{path.relative_to(package)} -> {target}')
            links += 1
            relative = resolved.relative_to(package)
            if resolved.is_file() and resolved.suffix == '.md' and not {'raw', 'snapshots'} & set(relative.parts):
                queue.append(resolved)
    return {'documents': len(seen), 'links': links}


def check_archive(archive):
    """检查实际压缩包的文件、符号链接、文档与部署入口。"""
    with tempfile.TemporaryDirectory(prefix='k1-portal-check-') as directory:
        temporary = Path(directory)
        roots, links = set(), []
        with zipfile.ZipFile(archive) as stream:
            for member in stream.infolist():
                name = PurePosixPath(member.filename)
                if name.is_absolute() or '..' in name.parts or not name.parts:
                    raise SystemExit('压缩包路径无效：' + member.filename)
                roots.add(name.parts[0])
                path = temporary.joinpath(*name.parts)
                if member.is_dir():
                    path.mkdir(parents=True, exist_ok=True)
                elif stat.S_ISLNK(member.external_attr >> 16):
                    links.append((path, stream.read(member).decode('utf-8')))
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with stream.open(member) as source, path.open('xb') as target:
                        shutil.copyfileobj(source, target)
        if len(roots) != 1:
            raise SystemExit('压缩包必须包含一个槽位根目录')
        root = temporary / roots.pop()
        for path, target in links:
            if Path(target).is_absolute():
                raise SystemExit('压缩包符号链接必须使用相对路径：' + str(path))
            path.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(target, path)
        if any(not path.resolve().is_relative_to(root) for path, _ in links):
            raise SystemExit('压缩包符号链接越过槽位目录')
        hashes = subprocess.run(['sha256sum', '-c', '--quiet', 'SHA256SUMS'],
                                cwd=root, capture_output=True, text=True)
        if hashes.returncode:
            raise SystemExit('上传包文件身份核对失败：' + hashes.stderr.strip())
        actual = sorted(str(path.relative_to(root)) + ' -> ' + target for path, target in links)
        if actual != (root / 'SYMLINKS').read_text().splitlines():
            raise SystemExit('上传包符号链接记录不同')
        result = check_context(root)
        if (root / 'deploy.py').exists():
            model = root / 'runtime/build/build-receipt.json'
            runs, session, port = temporary / 'runs', 'portal_entry', '18149'
            described = subprocess.run([sys.executable, str(root / 'deploy.py'), str(model),
                '--bundle-root', str(root), '--runs', str(runs), '--session', session,
                '--port', port, '--describe'], capture_output=True, text=True)
            if described.returncode:
                raise SystemExit('上传包部署入口核对失败：' + described.stderr.strip())
            plan = json.loads(described.stdout)
            expected = ['bash', str(root / 'runtime/package/with-lock.sh'), sys.executable,
                        str(root / 'runtime/package/start.py'), '--model', str(model),
                        '--port', port, '--receipt', str(runs / session / 'launch.json')]
            if (plan.get('argv') != expected or plan.get('bundle') != str(root)
                    or plan.get('model') != str(model) or plan.get('rss_watch') != str(root / 'rss-watch.py')
                    or shlex.join(expected) not in plan.get('shell', '')):
                raise SystemExit('上传包部署计划与指定输入不同')
            result['deploy_plan'] = 'pass'
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', type=Path)
    parser.add_argument('--destination', type=Path)
    parser.add_argument('--archive', type=Path)
    args = parser.parse_args()
    if args.archive is not None:
        if args.package is not None or args.destination is not None:
            parser.error('--archive 必须单独使用')
        print(json.dumps({'archive': str(args.archive), **check_archive(args.archive)}, ensure_ascii=False))
        return
    if args.package is None or args.destination is None:
        parser.error('必须提供 --package 与 --destination')
    source = args.package.resolve()
    destination = args.destination.resolve()
    copy_context(source, destination)
    result = check_context(destination)
    print(json.dumps({'directory': str(destination), **result}, ensure_ascii=False))


if __name__ == '__main__':
    main()

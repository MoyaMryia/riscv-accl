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
# 提交页单个压缩包的上限。打包脚本与门禁脚本读取该值。
MAX_UPLOAD_BYTES = 500 * 1000 * 1000
# 已记录的历史归档为 2,680,764,089 字节，上传包保留其外附散列收据。
HISTORICAL_ARCHIVE = Path('project/lab/integrated-20261013/release/k1-unified-20261013-rc1.tar.gz')
HISTORICAL_REPORT = Path('project/spacemit/reports/2026-10-13-unified-release-candidate.md')
# 成果包自身的文档目录整目录复制。历史快照 project/ 只按文档引用补文件。
CONTEXT_DIRS = ('docs', 'tools/tcm')
# 每个槽位都带清单、入口页与成果包清单文件。
CONTEXT_FILES = ('README.md', 'SUBMISSION-CHECKLIST.md', 'manifest.json')
# 引用检查与上下文补齐的文档入口。
ENTRY_FILES = ('README.md', 'SUBMISSION-CHECKLIST.md')
# 被引用目录的复制上限。超过上限时只建目录，其中被直接引用的文件仍单独复制。
DIRECTORY_LIMIT = {'bytes': 4000000, 'files': 50}
# 引用检查的入口。copy_references 与 check_context 使用同一列表。
def followed(relative):
    """原始记录与快照目录只保留被直接引用的文件，不继续展开链接。"""
    return not {'raw', 'snapshots'} & set(relative.parts)


def entry_points(root):
    return ([root / name for name in ENTRY_FILES]
            + sorted((root / 'docs').glob('*.md'))
            + sorted((root / 'reports').glob('*.md'))
            + [root / 'model-materials/README.md', root / 'model-materials/tools/README.md'])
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
        if page == package / UPLOAD_GUIDE or not followed(page.relative_to(package)):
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
    """复制包内文档，再按链接补齐被引用的历史文件。"""
    def ignored(directory, names):
        return [name for name in names
                if Path(directory) / name == package / HISTORICAL_ARCHIVE]

    for name in CONTEXT_DIRS:
        shutil.copytree(package / name, destination / name,
                        symlinks=True, dirs_exist_ok=True, ignore=ignored)
    for name in CONTEXT_FILES:
        shutil.copy2(package / name, destination / name)
    return copy_references(package, destination)


def copy_references(package, destination):
    """只复制文档链接可达的文件。没有被引用的历史记录不进入压缩包。"""
    destination = destination.resolve()
    queue = entry_points(destination)
    seen, seen_dirs = set(), set()
    copied, copied_bytes, pruned = 0, 0, []
    while queue:
        path = queue.pop()
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        for _, target in LINK.findall(path.read_text(encoding='utf-8')):
            if not local(target):
                continue
            resolved = (path.parent / target.partition('#')[0]).resolve()
            if not resolved.is_relative_to(destination):
                raise SystemExit(f'上下文链接越界：{path.relative_to(destination)} -> {target}')
            source = package / resolved.relative_to(destination)
            if resolved in seen_dirs:
                continue
            if resolved.is_dir() or source.is_dir():
                seen_dirs.add(resolved)
                resolved.mkdir(parents=True, exist_ok=True)
                members = [item for item in source.rglob('*')
                           if item.is_file() and not item.is_symlink()]
                total = sum(item.stat().st_size for item in members)
                if len(members) > DIRECTORY_LIMIT['files'] or total > DIRECTORY_LIMIT['bytes']:
                    pruned.append(str(resolved.relative_to(destination)))
                    continue
                for item in members:
                    relative = item.relative_to(source)
                    (resolved / relative).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, resolved / relative)
                    copied += 1
                    copied_bytes += item.stat().st_size
                    if item.suffix == '.md' and followed(item.relative_to(package)):
                        queue.append(resolved / relative)
                continue
            if not resolved.exists():
                if source.is_symlink():
                    raise SystemExit(f'上下文引用不得使用符号链接：{resolved.relative_to(destination)}')
                if not source.is_file():
                    continue
                resolved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, resolved, follow_symlinks=False)
                copied += 1
                copied_bytes += resolved.stat().st_size
            if resolved.suffix == '.md' and followed(resolved.relative_to(destination)):
                queue.append(resolved)
    return {'referenced_files': copied, 'referenced_bytes': copied_bytes,
            'pruned_directories': sorted(pruned)}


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
    # 清单的报告引用只在携带 reports/ 的槽位核对。
    if (package / 'manifest.json').exists() and (package / 'reports').is_dir():
        check_manifest_reports(package)
    for name in ENTRY_FILES:
        if not (package / name).is_file():
            raise SystemExit('成果包缺少入口文档：' + name)
    queue = entry_points(package)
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
            if resolved.is_file() and resolved.suffix == '.md' and followed(relative):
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
        # 只带 PDF 的技术文档槽位没有入口页，跳过文档链接检查。
        result = check_context(root) if (root / 'README.md').exists() else {
            'documents': 0, 'links': 0}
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
    copied = copy_context(source, destination)
    result = check_context(destination)
    print(json.dumps({'directory': str(destination), **copied, **result}, ensure_ascii=False))


if __name__ == '__main__':
    main()

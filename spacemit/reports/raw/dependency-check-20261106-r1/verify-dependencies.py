#!/usr/bin/env python3
"""核对公开下载包与包内运行库的散列。

用法：
  python3 verify-dependencies.py --check ARCHIVE_DIR
  python3 verify-dependencies.py --record BUILD_RECEIPT.json

`--check` 校验 ARCHIVE_DIR 中两个发布包的散列与包内成员散列。
`--record` 把本记录的期望值与构建收据中的依赖散列对照。

期望值只在本目录的 expected.json 中定义一次。
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
EXPECTED = HERE / 'expected.json'


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def members(archive):
    """返回包内成员的散列；deb 通过 dpkg-deb 解包。"""
    archive = Path(archive)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        if archive.name.endswith('.tar.gz'):
            with tarfile.open(archive) as tar:
                tar.extractall(root, filter='data')
        else:
            subprocess.run(['dpkg-deb', '-x', str(archive), str(root)], check=True)
        return {str(path.relative_to(root)): sha(path)
            for path in sorted(root.rglob('*')) if path.is_file()}


def check(directory):
    expected = json.loads(EXPECTED.read_text())
    failures = []
    rows = []
    for entry in expected['archives']:
        path = Path(directory) / entry['name']
        if not path.is_file():
            failures.append('缺少文件：' + entry['name'])
            continue
        actual = sha(path)
        rows.append(dict(name=entry['name'], bytes=path.stat().st_size,
            sha256=actual, matches_archive=actual == entry['sha256']))
        found = members(path)
        for member in entry['members']:
            got = found.get(member['path'])
            rows.append(dict(name=member['path'], sha256=got,
                matches_member=got == member['sha256']))
            if got != member['sha256']:
                failures.append('成员散列不同：' + member['path'])
    print(json.dumps(dict(rows=rows, failures=failures), indent=1, ensure_ascii=False))
    return 0 if not failures else 1


def record(receipt):
    expected = json.loads(EXPECTED.read_text())
    dependencies = json.loads(Path(receipt).read_text())['dependencies']
    wanted = {member['sha256'] for entry in expected['archives'] for member in entry['members']}
    used = {value for value in dependencies.values()}
    missing = sorted(wanted - used)
    print(json.dumps(dict(build_receipt=str(receipt), dependencies=len(dependencies),
        published_members=len(wanted), matched=len(wanted & used), missing=missing),
        indent=1, ensure_ascii=False))
    return 0 if not missing else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--check', type=Path, metavar='ARCHIVE_DIR')
    group.add_argument('--record', type=Path, metavar='BUILD_RECEIPT.json')
    args = parser.parse_args()
    return check(args.check) if args.check else record(args.record)


if __name__ == '__main__':
    sys.exit(main())

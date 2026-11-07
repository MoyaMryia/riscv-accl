"""检查分槽包的实际引用、历史收据与故障门禁。"""
from pathlib import Path
import hashlib
import json
import os
import shutil
import stat
import zipfile
import tempfile
import unittest

import portal_context as context


class ContextTests(unittest.TestCase):
    def fixture(self, root):
        for name in context.CONTEXT_DIRS + ('reports',):
            (root / name).mkdir(parents=True, exist_ok=True)
        (root / 'README.md').write_text('[部署](docs/guide.md)\n')
        (root / 'SUBMISSION-CHECKLIST.md').write_text('已完成测量。\n')
        (root / 'manifest.json').write_text(
            json.dumps({'validation_reports': ['reports/current.md']}))
        (root / 'docs/guide.md').write_text('[结果](../reports/current.md)\n')
        (root / 'reports/current.md').write_text(
            '[历史](../project/spacemit/reports/2026-10-13-unified-release-candidate.md)\n')
        archive = root / context.HISTORICAL_ARCHIVE
        archive.parent.mkdir(parents=True)
        archive.write_bytes(b'historical archive bytes')
        archive.with_name(archive.name + '.sha256').write_text('independent recorded digest\n')
        report = root / context.HISTORICAL_REPORT
        report.parent.mkdir(parents=True)
        report.write_text('[归档](../../lab/integrated-20261013/release/k1-unified-20261013-rc1.tar.gz)\n'
                          '[外附收据](../../lab/integrated-20261013/release/k1-unified-20261013-rc1.tar.gz.sha256)\n')

    def test_context_keeps_receipt_and_all_four_reachable_links(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / 'package', root / 'slot'
            self.fixture(source)
            context.prepare_source(source)
            self.assertEqual((source / context.HISTORICAL_ARCHIVE).read_bytes(),
                             b'historical archive bytes')
            context.copy_context(source, target)
            self.assertFalse((target / context.HISTORICAL_ARCHIVE).exists())
            self.assertTrue((target / (str(context.HISTORICAL_ARCHIVE) + '.sha256')).is_file())
            report = (target / context.HISTORICAL_REPORT).read_text()
            self.assertIn('归档（身份见 SHA-256 收据）', report)
            self.assertIn('.tar.gz.sha256)', report)
            self.assertEqual(context.check_context(target), {'documents': 5, 'links': 4})
            (target / 'reports/current.md').unlink()
            with self.assertRaisesRegex(SystemExit, 'reports/current.md'):
                context.check_context(target)

    def test_unreferenced_history_files_stay_out_of_the_slot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / 'package', root / 'slot'
            self.fixture(source)
            context.prepare_source(source)
            (source / 'project/spacemit/reports/raw').mkdir(parents=True)
            (source / 'project/spacemit/reports/raw/big.log').write_text('x' * 4096)
            stats = context.copy_context(source, target)
            self.assertTrue((target / context.HISTORICAL_REPORT).is_file())
            self.assertFalse((target / 'project/spacemit/reports/raw/big.log').exists())
            self.assertEqual(stats['referenced_files'], 3)

    def test_small_linked_directory_is_copied_and_a_large_one_is_not(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / 'package', root / 'slot'
            self.fixture(source)
            context.prepare_source(source)
            small = source / 'project/spacemit/reports/raw/small'
            small.mkdir(parents=True)
            (small / 'verify.log').write_text('five bytes\n')
            large = source / 'project/spacemit/reports/raw/large'
            large.mkdir(parents=True)
            for index in range(context.DIRECTORY_LIMIT['files'] + 1):
                (large / f'{index}.log').write_text('x\n')
            (source / 'reports/current.md').write_text(
                '[小目录](../project/spacemit/reports/raw/small/)\n'
                '[大目录](../project/spacemit/reports/raw/large/)\n')
            stats = context.copy_context(source, target)
            self.assertEqual((target / 'project/spacemit/reports/raw/small/verify.log').read_text(),
                             'five bytes\n')
            self.assertTrue((target / 'project/spacemit/reports/raw/large').is_dir())
            self.assertFalse((target / 'project/spacemit/reports/raw/large/0.log').exists())
            self.assertEqual(stats['pruned_directories'], ['project/spacemit/reports/raw/large'])

    def test_linked_empty_directory_is_created(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / 'package', root / 'slot'
            self.fixture(source)
            context.prepare_source(source)
            (source / 'project/spacemit/reports/empty').mkdir(parents=True)
            (source / 'reports/current.md').write_text(
                '[空目录](../project/spacemit/reports/empty/)\n')
            context.copy_context(source, target)
            self.assertTrue((target / 'project/spacemit/reports/empty').is_dir())
            context.check_context(target)

    def test_directory_byte_limit_prunes_a_single_large_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / 'package', root / 'slot'
            self.fixture(source)
            context.prepare_source(source)
            large = source / 'project/spacemit/reports/large'
            large.mkdir(parents=True)
            with (large / 'samples.jsonl').open('wb') as stream:
                stream.seek(context.DIRECTORY_LIMIT['bytes'])
                stream.write(b'x')
            (source / 'reports/current.md').write_text(
                '[大文件目录](../project/spacemit/reports/large/)\n')
            stats = context.copy_context(source, target)
            self.assertTrue((target / 'project/spacemit/reports/large').is_dir())
            self.assertFalse((target / 'project/spacemit/reports/large/samples.jsonl').exists())
            self.assertEqual(stats['pruned_directories'],
                             ['project/spacemit/reports/large'])

    def test_context_link_outside_the_slot_stops_the_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / 'package', root / 'slot'
            self.fixture(source)
            context.prepare_source(source)
            (root / 'outside.md').write_text('outside\n')
            (source / 'reports/current.md').write_text('[外部](../../../outside.md)\n')
            with self.assertRaisesRegex(SystemExit, '上下文链接越界'):
                context.copy_context(source, target)

    def test_symbolic_link_context_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / 'package', root / 'slot'
            self.fixture(source)
            context.prepare_source(source)
            (source / 'project/spacemit/reports/inside.md').write_text('inside\n')
            (source / 'project/spacemit/reports/alias.md').symlink_to('inside.md')
            (source / 'reports/current.md').write_text(
                '[别名](../project/spacemit/reports/alias.md)\n')
            with self.assertRaisesRegex(SystemExit, '符号链接'):
                context.copy_context(source, target)

    def test_missing_entry_document_stops_the_check(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.fixture(root)
            (root / 'README.md').unlink()
            with self.assertRaisesRegex(SystemExit, '入口文档'):
                context.check_context(root)

    def test_external_writing_reference_uses_the_public_source(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            self.fixture(source)
            page = source / 'project/spacemit/experiments/design.md'
            page.parent.mkdir(parents=True)
            page.write_text('[规范](../../../Project-Mozart/docs/WRITING.md)')
            context.prepare_source(source)
            self.assertEqual(page.read_text(),
                '[规范](https://github.com/MoyaMryia/Project-Mozart/blob/main/docs/WRITING.md)')

    def test_upload_size_guide_stays_outside_its_own_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            self.fixture(source)
            guide = source / context.UPLOAD_GUIDE
            guide.parent.mkdir(parents=True)
            guide.write_text('Final archive size: 999 bytes\n')
            entry = source / 'project/spacemit/final-release/README.md'
            entry.write_text('[上传指南](submission/PORTAL-UPLOAD.md)')
            context.prepare_source(source)
            self.assertFalse(guide.exists())
            self.assertEqual(entry.read_text(),
                '[上传指南](https://github.com/MoyaMryia/riscv-accl/blob/main/spacemit/final-release/submission/PORTAL-UPLOAD.md)')

    def archive(self, source, output, *, directories=True):
        links = sorted(str(p.relative_to(source)) + ' -> ' + str(p.readlink())
                       for p in source.rglob('*') if p.is_symlink())
        (source / 'SYMLINKS').write_text(''.join(line + '\n' for line in links))
        rows = [hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + str(p.relative_to(source))
                for p in sorted(source.rglob('*')) if p.is_file() and not p.is_symlink()
                and p != source / 'SHA256SUMS']
        (source / 'SHA256SUMS').write_text('\n'.join(rows) + '\n')
        with zipfile.ZipFile(output, 'w') as stream:
            for path in sorted(source.rglob('*')):
                name = 'slot/' + str(path.relative_to(source))
                if path.is_symlink():
                    item = zipfile.ZipInfo(name)
                    item.create_system = 3
                    item.external_attr = (stat.S_IFLNK | 0o777) << 16
                    stream.writestr(item, str(path.readlink()))
                elif path.is_file() or directories:
                    stream.write(path, name)

    def test_actual_archive_keeps_empty_directories_and_rejects_their_loss(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / 'package'
            self.fixture(source)
            context.prepare_source(source)
            (source / 'empty').mkdir()
            (source / 'README.md').write_text('[记录](empty/)\n[部署](docs/guide.md)\n')
            (source / 'alias.md').symlink_to('reports/current.md')
            self.archive(source, base / 'complete.zip')
            self.assertEqual(context.check_archive(base / 'complete.zip'), {'documents': 5, 'links': 5})
            self.archive(source, base / 'missing-directories.zip', directories=False)
            with self.assertRaisesRegex(SystemExit, 'empty/'):
                context.check_archive(base / 'missing-directories.zip')

    def test_actual_archive_requires_the_rss_monitor_for_deployment(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / 'package'
            self.fixture(source)
            context.prepare_source(source)
            shutil.copy2(Path(__file__).with_name('deploy.py'), source / 'deploy.py')
            for name in ('package/with-lock.sh', 'package/start.py',
                         'build/build-receipt.json', 'build/bin/llama-server'):
                path = source / 'runtime' / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('{}')
            self.archive(source, base / 'missing-watcher.zip')
            with self.assertRaisesRegex(SystemExit, 'rss-watch.py'):
                context.check_archive(base / 'missing-watcher.zip')
            (source / 'rss-watch.py').write_text('record RSS\n')
            self.archive(source, base / 'complete-deployment.zip')
            self.assertEqual(context.check_archive(base / 'complete-deployment.zip')['deploy_plan'], 'pass')
            (source / 'deploy.py').write_text("print('{}')\n")
            self.archive(source, base / 'wrong-plan.zip')
            with self.assertRaisesRegex(SystemExit, '计划与指定输入不同'):
                context.check_archive(base / 'wrong-plan.zip')

    def test_manifest_gate_runs_in_the_published_evidence_slot(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            self.fixture(source)
            context.prepare_source(source)
            (source / 'manifest.json').write_text(json.dumps({'validation_reports': ['reports/current.md']}))
            context.check_context(source)
            (source / 'reports/current.md').unlink()
            with self.assertRaisesRegex(SystemExit, 'reports/current.md'):
                context.check_context(source)
            (source / 'manifest.json').write_text('{}')
            with self.assertRaisesRegex(SystemExit, 'validation_reports'):
                context.check_context(source)

    def test_missing_historical_receipt_stops_source_preparation(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            self.fixture(source)
            (source / (str(context.HISTORICAL_ARCHIVE) + '.sha256')).unlink()
            with self.assertRaisesRegex(SystemExit, '散列收据'):
                context.prepare_source(source)

    def test_directory_escape_fails_even_when_external_file_exists(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'package'
            self.fixture(source)
            context.prepare_source(source)
            (root / 'outside.md').write_text('external file\n')
            (source / 'README.md').write_text('[错误](../outside.md)\n')
            with self.assertRaisesRegex(SystemExit, 'outside.md'):
                context.check_context(source)


if __name__ == '__main__':
    unittest.main()

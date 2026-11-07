"""检查成果包清单的报告引用和历史字段迁移。"""
import importlib.util
import json
from pathlib import Path
import tempfile
import subprocess
from unittest import mock
import unittest

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location('update_package', HERE / 'update-package.py')
package_tools = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(package_tools)


class ManifestTests(unittest.TestCase):
    def test_manifest_replaces_old_scope_and_keeps_measured_values(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'manifest.json'
            original = {'version': 'k1-final-20261013-r3',
                        'limits': ['historical acceptance text'],
                        'models': {'2B': {'filename': '2B.gguf', 'bytes': 123}}}
            path.write_text(json.dumps(original))
            package_tools.update_manifest(root, {'commit': 'converter-revision'})
            actual = json.loads(path.read_text())
            self.assertNotIn('limits', actual)
            self.assertEqual(actual['version'], 'k1-final-20261013-r3')
            self.assertEqual(actual['models'], {'2B': {'filename': '2B.gguf', 'bytes': 123}})
            self.assertEqual(actual['status'], 'verified-limited')
            self.assertIs(actual['official_conversion_completed'], True)
            self.assertEqual(actual['converter_commit'], 'converter-revision')
            targets = actual['validation_reports']
            # 固定的独立目标用于发现错误映射，不读取生成器的文件名常量。
            self.assertIn('reports/2026-11-06-long-state-results.md', targets)
            self.assertIn('reports/2026-11-07-ablation-results.md', targets)
            self.assertIn('reports/SUBMISSION-ZH.pdf', targets)
            self.assertEqual(len(targets), len(set(targets)))
            self.assertTrue(all((HERE.parent / target).is_file() for target in targets))
            self.assertEqual(actual['reports']['canonical_zh'],
                             'project/spacemit/reports/SUBMISSION-ZH.pdf')
            package_tools.update_manifest(root, {'commit': 'converter-revision-2'})
            updated = json.loads(path.read_text())
            self.assertNotIn('limits', updated)
            self.assertEqual(updated['converter_commit'], 'converter-revision-2')

    def test_package_sums_include_nested_receipts_and_skip_only_current_self_references(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'reports').mkdir()
            (root / 'evidence').mkdir()
            (root / 'reports/SHA256SUMS').write_bytes(b'abc')
            (root / 'source.txt').write_bytes(b'hello')
            (root / 'SHA256SUMS').write_text('previous list')
            (root / 'evidence/report-refresh-receipt.json').write_text('{}')
            (root / 'portal-upload').mkdir()
            (root / 'portal-upload/code-and-scripts.zip').write_bytes(b'archive')
            self.assertEqual(package_tools.write_sums(root), 2)
            self.assertEqual((root / 'SHA256SUMS').read_text().splitlines(), [
                'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad  reports/SHA256SUMS',
                '2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824  source.txt',
            ])

    def test_directory_reference_copies_its_tracked_records(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            repo, package = base / 'repo', base / 'package'
            raw = repo / 'spacemit/reports/raw/sample'
            raw.mkdir(parents=True)
            (raw / 'event.log').write_text('original event\n')
            (repo / 'spacemit/reports/report.md').write_text('[记录](raw/sample/)\n')
            subprocess.run(['git', 'init', '-q', str(repo)], check=True)
            subprocess.run(['git', '-C', str(repo), 'add', '-f', 'spacemit/reports'], check=True)
            (package / 'project').mkdir(parents=True)
            (package / 'reports').mkdir()
            with mock.patch.object(package_tools, 'REPORTS', ('report.md',)):
                package_tools.copy_reports(repo, package)
            copied = package / 'project/spacemit/reports/raw/sample/event.log'
            self.assertEqual(copied.read_text(), 'original event\n')
            (repo / 'spacemit/reports/report.md').write_text('[缺失](absent.json)\n')
            with mock.patch.object(package_tools, 'REPORTS', ('report.md',)):
                with self.assertRaisesRegex(SystemExit, 'absent.json'):
                    package_tools.copy_reports(repo, package)

    def test_report_reference_gate_checks_files_and_package_boundary(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / 'package'
            (package / 'reports').mkdir(parents=True)
            report = package / 'reports/result.md'
            report.write_text('measured result\n')
            manifest = package / 'manifest.json'
            manifest.write_text(json.dumps({'validation_reports': ['reports/result.md']}))
            package_tools.check_manifest_reports(package)
            report.unlink()
            with self.assertRaisesRegex(SystemExit, 'reports/result.md'):
                package_tools.check_manifest_reports(package)
            with self.assertRaisesRegex(SystemExit, 'reports/result.md'):
                package_tools.check_links(package)
            (root / 'outside.md').write_text('external result\n')
            manifest.write_text(json.dumps({'validation_reports': ['../outside.md']}))
            with self.assertRaisesRegex(SystemExit, 'outside.md'):
                package_tools.check_manifest_reports(package)


if __name__ == '__main__':
    unittest.main()

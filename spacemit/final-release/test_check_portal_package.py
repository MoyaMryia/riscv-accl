"""检查上传包门禁：演示视频、模型权重与报告收据。"""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import hashlib
import os
import tempfile
import unittest
import zipfile

spec = spec_from_file_location(
    'package_check', Path(__file__).with_name('check-portal-package.py'))
assert spec is not None and spec.loader is not None
check = module_from_spec(spec)
spec.loader.exec_module(check)


def write(path, text='x'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


class PackageTests(unittest.TestCase):
    def video_zip(self, path, names):
        with zipfile.ZipFile(path, 'w') as stream:
            for name in names:
                stream.writestr(name, b'video')
        return path

    def test_slot_root_video_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = self.video_zip(Path(directory) / 'video.zip',
                                     ['demo/demo.mp4'])
            self.assertEqual(check.check_video(archive)['videos'], ['demo/demo.mp4'])

    def test_video_in_a_nested_directory_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = self.video_zip(
                Path(directory) / 'video.zip',
                ['slot/media/videos/demo.mp4'])
            self.assertEqual(check.check_video(archive)['videos'],
                             ['slot/media/videos/demo.mp4'])

    def test_video_archive_requires_one_root_and_the_size_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            two_roots = self.video_zip(Path(directory) / 'two.zip',
                                       ['a/demo.mp4', 'b/other.mp4'])
            with self.assertRaisesRegex(SystemExit, '一个根目录'):
                check.check_video(two_roots)
            large = Path(directory) / 'large.zip'
            large.write_bytes(b'')
            os.truncate(large, check.MAX_BYTES + 1)
            with self.assertRaisesRegex(SystemExit, '超过上限'):
                check.check_video(large)

    def test_model_weight_is_rejected_and_vocabulary_fixture_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            slot = Path(directory)
            write(slot / 'runtime/source/models/ggml-vocab-qwen2.gguf')
            self.assertEqual(check.check_weights(slot),
                             {'vocabulary_files': 1, 'model_files': 0})
            write(slot / 'runtime/source/models/Qwen3.5-2B.gguf')
            with self.assertRaisesRegex(SystemExit, '模型文件'):
                check.check_weights(slot)

    def receipt(self, slot):
        files = {}
        for name in ('SUBMISSION-REPORT.pdf', 'SUBMISSION-ZH.pdf', 'SUBMISSION-ZH.md'):
            path = write(slot / 'reports' / name, name + '\n')
            files[name] = {'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                           'bytes': path.stat().st_size}
        return {'files': files, 'pdf_pages': {'SUBMISSION-REPORT': 11,
                                              'SUBMISSION-ZH': 9}}

    def reference(self, base, pages=None):
        directory = base / 'reference'
        for name in ('SUBMISSION-REPORT.pdf', 'SUBMISSION-REPORT.tex',
                     'SUBMISSION-ZH.pdf', 'SUBMISSION-ZH.tex'):
            write(directory / name, name + '\n')
        return directory

    def test_report_receipt_gate_fails_on_one_changed_byte(self):
        with tempfile.TemporaryDirectory() as directory:
            slot = Path(directory) / 'slot'
            receipt = self.receipt(slot)
            reference = self.reference(Path(directory))
            for name in ('SUBMISSION-REPORT.pdf', 'SUBMISSION-REPORT.tex',
                         'SUBMISSION-ZH.pdf', 'SUBMISSION-ZH.tex'):
                write(slot / 'reports' / name, name + '\n')
                receipt['files'][name] = {
                    'sha256': hashlib.sha256((slot / 'reports' / name).read_bytes()).hexdigest(),
                    'bytes': (slot / 'reports' / name).stat().st_size}
            self.assertEqual(check.check_reports(slot, receipt, reference), 5)
            write(slot / 'reports/SUBMISSION-ZH.md', 'changed\n')
            with self.assertRaisesRegex(SystemExit, 'SUBMISSION-ZH.md'):
                check.check_reports(slot, receipt, reference)

    def test_report_gate_fails_when_the_pdf_differs_from_the_report_source(self):
        with tempfile.TemporaryDirectory() as directory:
            slot = Path(directory) / 'slot'
            receipt = self.receipt(slot)
            reference = self.reference(Path(directory))
            for name in ('SUBMISSION-REPORT.pdf', 'SUBMISSION-REPORT.tex',
                         'SUBMISSION-ZH.pdf', 'SUBMISSION-ZH.tex'):
                write(slot / 'reports' / name, name + '\n')
                receipt['files'][name] = {
                    'sha256': hashlib.sha256((slot / 'reports' / name).read_bytes()).hexdigest(),
                    'bytes': (slot / 'reports' / name).stat().st_size}
            check.check_reports(slot, receipt, reference)
            write(reference / 'SUBMISSION-ZH.pdf', 'rebuilt\n')
            with self.assertRaisesRegex(SystemExit, '报告与报告源不同'):
                check.check_reports(slot, receipt, reference)

    def test_report_gate_requires_the_reports_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            slot = Path(directory) / 'slot'
            slot.mkdir()
            receipt = {'files': {}, 'pdf_pages': {}}
            with self.assertRaisesRegex(SystemExit, 'reports/'):
                check.check_reports(slot, receipt, Path(directory))

    def test_report_receipt_gate_fails_on_an_extra_report(self):
        with tempfile.TemporaryDirectory() as directory:
            slot = Path(directory) / 'slot'
            receipt = self.receipt(slot)
            reference = self.reference(Path(directory))
            for name in ('SUBMISSION-REPORT.pdf', 'SUBMISSION-REPORT.tex',
                         'SUBMISSION-ZH.pdf', 'SUBMISSION-ZH.tex'):
                write(slot / 'reports' / name, name + '\n')
                receipt['files'][name] = {
                    'sha256': hashlib.sha256((slot / 'reports' / name).read_bytes()).hexdigest(),
                    'bytes': (slot / 'reports' / name).stat().st_size}
            write(slot / 'reports/README.md', 'index\n')
            check.check_reports(slot, receipt, reference)
            write(slot / 'reports/extra.md')
            with self.assertRaisesRegex(SystemExit, '报告集合'):
                check.check_reports(slot, receipt, reference)

    def test_page_gate_fails_on_a_wrong_count(self):
        with tempfile.TemporaryDirectory() as directory:
            slot = Path(directory)
            receipt = {'files': {}, 'pdf_pages': {'SUBMISSION-REPORT': 11,
                                                  'SUBMISSION-ZH': 9}}
            write(slot / 'reports/SUBMISSION-REPORT.pdf', 'x')
            write(slot / 'reports/SUBMISSION-ZH.pdf', 'x')
            original = check.pdf_pages
            check.pdf_pages = lambda path: 9 if path.name == 'SUBMISSION-REPORT.pdf' else 9
            try:
                with self.assertRaisesRegex(SystemExit, '页数'):
                    check.check_pages(slot, receipt)
            finally:
                check.pdf_pages = original

    def test_video_archive_requires_one_root_and_the_size_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            two_roots = self.video_zip(Path(directory) / 'two.zip',
                                       ['a/demo.mp4', 'b/other.mp4'])
            with self.assertRaisesRegex(SystemExit, '一个根目录'):
                check.check_video(two_roots)
            missing = Path(directory) / 'none.zip'
            with self.assertRaisesRegex(SystemExit, '缺少演示视频压缩包'):
                check.check_video(missing)
            large = Path(directory) / 'large.zip'
            large.write_bytes(b'')
            os.truncate(large, check.MAX_BYTES + 1)
            with self.assertRaisesRegex(SystemExit, '超过上限'):
                check.check_video(large)


if __name__ == '__main__':
    unittest.main()

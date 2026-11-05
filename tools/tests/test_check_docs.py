#!/usr/bin/env python3
"""原始记录冻结检查：修改已提交文件必须失败，新增文件必须放行。"""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('check_docs', ROOT / 'tools/check-docs.py')
check_docs = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_docs)


class FrozenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.git('init', '-q')
        self.git('config', 'user.email', 'test@example.com')
        self.git('config', 'user.name', 'Test')
        self.tree = self.repo / 'spacemit/reports/raw/batch-1'
        self.tree.mkdir(parents=True)
        self.file = self.tree / 'result.json'
        self.file.write_text('{"value": 1}\n', encoding='utf-8')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'record')
        self.original = check_docs.ROOT
        check_docs.ROOT = self.repo

    def tearDown(self):
        check_docs.ROOT = self.original
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), *args], check=True,
            capture_output=True, text=True).stdout

    def test_modifying_committed_evidence_fails(self):
        self.file.write_text('{"value": 2}\n', encoding='utf-8')
        self.git('add', '-A')
        result = check_docs.check_frozen(None, True)
        self.assertEqual(result['changed_paths'], ['spacemit/reports/raw/batch-1/result.json'])
        self.assertEqual(result['additions'], [])

    def test_deleting_committed_evidence_fails(self):
        self.file.unlink()
        self.git('add', '-A')
        result = check_docs.check_frozen(None, True)
        self.assertEqual(result['changed_paths'], ['spacemit/reports/raw/batch-1/result.json'])

    def test_new_evidence_is_an_addition(self):
        (self.tree / 'summary.json').write_text('{"ok": true}\n', encoding='utf-8')
        self.git('add', '-A')
        result = check_docs.check_frozen(None, True)
        self.assertEqual(result['changed_paths'], [])
        self.assertEqual(result['additions'], ['spacemit/reports/raw/batch-1/summary.json'])

    def test_worktree_mode_separates_additions_and_edits(self):
        (self.tree / 'new.json').write_text('{}\n', encoding='utf-8')
        result = check_docs.check_frozen(None, False)
        self.assertEqual(result['changed_paths'], [])
        self.assertEqual(result['additions'], ['spacemit/reports/raw/batch-1/new.json'])
        self.file.write_text('{"value": 3}\n', encoding='utf-8')
        result = check_docs.check_frozen(None, False)
        self.assertEqual(result['changed_paths'], ['spacemit/reports/raw/batch-1/result.json'])

    def test_worktree_mode_accepts_staged_additions(self):
        """同一份新证据不得因 git add 与否得到相反结论。"""
        (self.tree / 'batch-2').mkdir()
        (self.tree / 'batch-2' / 'result.json').write_text('{}\n', encoding='utf-8')
        self.git('add', '-A')
        result = check_docs.check_frozen(None, False)
        self.assertEqual(result['changed_paths'], [])
        self.assertEqual(result['additions'], ['spacemit/reports/raw/batch-1/batch-2/result.json'])

    def test_worktree_mode_lists_each_new_file(self):
        (self.tree / 'batch-3').mkdir()
        (self.tree / 'batch-3' / 'a.json').write_text('{}\n', encoding='utf-8')
        (self.tree / 'batch-3' / 'b.json').write_text('{}\n', encoding='utf-8')
        result = check_docs.check_frozen(None, False)
        self.assertEqual(result['additions'], ['spacemit/reports/raw/batch-1/batch-3/a.json',
            'spacemit/reports/raw/batch-1/batch-3/b.json'])

    def test_worktree_mode_sees_staged_changes(self):
        """CI 走工作区模式：已暂存的修改必须仍然失败。"""
        self.file.write_text('{"value": 4}\n', encoding='utf-8')
        self.git('add', '-A')
        result = check_docs.check_frozen(None, False)
        self.assertEqual(result['changed_paths'], ['spacemit/reports/raw/batch-1/result.json'])
        self.assertEqual(result['additions'], [])

    def test_worktree_mode_sees_staged_deletion(self):
        self.file.unlink()
        self.git('add', '-A')
        result = check_docs.check_frozen(None, False)
        self.assertEqual(result['changed_paths'], ['spacemit/reports/raw/batch-1/result.json'])

    def test_manifest_still_catches_rewritten_evidence(self):
        manifest = self.repo / 'before.json'
        manifest.write_text(json.dumps({'files': {'spacemit/reports/raw/batch-1/result.json': '0' * 64}}),
            encoding='utf-8')
        result = check_docs.check_frozen(manifest, False)
        self.assertEqual(result['changed_or_missing'], ['spacemit/reports/raw/batch-1/result.json'])


class RepositoryGateTests(unittest.TestCase):
    def test_repository_passes_its_own_gate(self):
        """门禁必须由 main 调用；本仓库当前状态应通过。"""
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(check_docs.main([]), 0)


class GateTests(unittest.TestCase):
    """门禁必须由冻结检查的失败驱动。"""

    BASE = dict(new=[], fixed=[], grown=[], stale=[], guides=[],
        topics=dict(missing=[], duplicated=[], unknown=[]),
        required=dict(absent=[], lab_readme_tracked=True))

    def gate(self, frozen):
        return check_docs.blocked(self.BASE['new'], self.BASE['fixed'], self.BASE['grown'],
            self.BASE['topics'], self.BASE['stale'], frozen, self.BASE['required'], self.BASE['guides'])

    def test_clean_state_passes(self):
        self.assertFalse(self.gate(dict(changed_paths=[], additions=['a'], addition_count=1)))

    def test_changed_evidence_blocks_the_gate(self):
        self.assertTrue(self.gate(dict(changed_paths=['spacemit/reports/raw/x/result.json'])))

    def test_manifest_mismatch_blocks_the_gate(self):
        self.assertTrue(self.gate(dict(changed_paths=[], changed_or_missing=['spacemit/reports/raw/x/result.json'])))


if __name__ == '__main__':
    unittest.main()

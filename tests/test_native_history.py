"""Only successful main evidence may update an atomic opaque history snapshot."""
import base64
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('native_history', Path(__file__).resolve().parents[1] / 'scripts/publish-native-history.py')
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
NAME = 'metrics/css-wallace-history.json'
LABEL = 'css-wallace-monthly'


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = b'{"opaque":"<!DOCTYPE malicious>"}'

    def fixture(self, number=5, **changes):
        directory = self.root / 'repo-41' / str(number)
        path = directory / LABEL / NAME
        path.parent.mkdir(parents=True)
        path.write_bytes(self.data)
        index = {'repo': 41, 'forge': 1, 'pipeline': number, 'revision': 'a' * 40,
                 'complete': True, 'status': 'success', 'event': 'cron', 'ref': 'refs/heads/main',
                 'workflows': [{'name': LABEL, 'files': {NAME: hashlib.sha256(self.data).hexdigest()}}]}
        index.update(changes)
        (directory / 'native-report-index.json').write_text(json.dumps(index))
        return directory, path

    def candidate(self):
        return MODULE.candidate(self.root, 41, 1, LABEL, [NAME])

    def test_newest_verified_main_data_stays_opaque(self):
        self.fixture(5)
        self.fixture(6)
        source, files = self.candidate()
        self.assertEqual(source['pipeline'], 6)
        self.assertEqual(files[NAME], self.data)

    def test_pr_failure_partial_wrong_forge_and_feature_manual_are_excluded(self):
        for number, changes in enumerate([{'event': 'pull_request'}, {'status': 'failure'},
                {'complete': False}, {'forge': 2}, {'event': 'manual', 'ref': 'refs/heads/feature'}], 1):
            self.fixture(number, **changes)
        self.assertIsNone(self.candidate())

    def test_modified_and_symlinked_data_fail_closed(self):
        _, path = self.fixture()
        path.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.candidate()
        path.unlink()
        path.symlink_to('/etc/passwd')
        with self.assertRaises(ValueError):
            self.candidate()

    def test_publication_creates_data_only_atomic_tree_and_never_forces(self):
        self.fixture()
        source, files = self.candidate()
        calls = []
        def api(method, path, body=None, missing=False):
            calls.append((method, path, body))
            if path.startswith('git/ref/'):
                return None
            return {'sha': 'b' * 40}
        with patch.object(MODULE, 'api', api):
            self.assertTrue(MODULE.publish(source, files, 'native-history/asking-css'))
        tree = next(body for _, path, body in calls if path == 'git/trees')
        self.assertEqual({entry['path'] for entry in tree['tree']}, {NAME, 'native-source.json'})
        commit = next(body for _, path, body in calls if path == 'git/commits')
        self.assertEqual(commit['parents'], [])
        self.assertEqual(calls[-1], ('POST', 'git/refs', {
            'ref': 'refs/heads/native-history/asking-css', 'sha': 'b' * 40}))

    def test_existing_newer_generation_is_not_rolled_back(self):
        self.fixture()
        source, files = self.candidate()
        previous = dict(source, pipeline=6)
        def api(method, path, body=None, missing=False):
            self.assertEqual(method, 'GET')
            if path.startswith('git/ref/'):
                return {'object': {'sha': 'b' * 40}}
            return {'size': 100, 'content': base64.b64encode(json.dumps(previous).encode()).decode()}
        with patch.object(MODULE, 'api', api):
            self.assertFalse(MODULE.publish(source, files, 'native-history/asking-css'))

    def test_update_has_parent_and_non_forced_ref_change(self):
        self.fixture()
        source, files = self.candidate()
        previous = dict(source, pipeline=4)
        calls = []
        def api(method, path, body=None, missing=False):
            calls.append((method, path, body))
            if path.startswith('git/ref/'):
                return {'object': {'sha': 'c' * 40}}
            if path.startswith('contents/'):
                return {'size': 100, 'content': base64.b64encode(json.dumps(previous).encode()).decode()}
            return {'sha': 'b' * 40}
        with patch.object(MODULE, 'api', api):
            self.assertTrue(MODULE.publish(source, files, 'native-history/asking-css'))
        commit = next(body for _, path, body in calls if path == 'git/commits')
        self.assertEqual(commit['parents'], ['c' * 40])
        self.assertEqual(calls[-1][2], {'sha': 'b' * 40, 'force': False})

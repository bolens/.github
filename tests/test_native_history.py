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
        return MODULE.candidates(self.root, 41, 1, LABEL, [NAME])

    def test_overlapping_histories_both_stay_opaque_and_preserved(self):
        self.fixture(5)
        first = self.data
        self.data = b'{"another":"distinct new period"}'
        self.fixture(6)
        selected = self.candidate()
        self.assertEqual([source['pipeline'] for source, _ in selected], [5, 6])
        self.assertEqual(selected[0][1][NAME], first)
        self.assertEqual(selected[1][1][NAME], self.data)

    def test_pr_failure_partial_wrong_forge_and_feature_manual_are_excluded(self):
        for number, changes in enumerate([{'event': 'pull_request'}, {'status': 'failure'},
                {'complete': False}, {'forge': 2}, {'event': 'manual', 'ref': 'refs/heads/feature'}], 1):
            self.fixture(number, **changes)
        self.assertEqual(self.candidate(), [])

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
        source, files = self.candidate()[0]
        calls = []
        def api(method, path, body=None, missing=False):
            calls.append((method, path, body))
            if path.startswith('git/ref/'):
                return None
            return {'sha': 'b' * 40}
        with patch.object(MODULE, 'api', api):
            self.assertTrue(MODULE.publish([(source, files)], 'native-history/asking-css'))
        tree = next(body for _, path, body in calls if path == 'git/trees')
        self.assertEqual({entry['path'] for entry in tree['tree']}, {f"snapshots/5-{'a' * 40}/{NAME}", 'native-source.json'})
        commit = next(body for _, path, body in calls if path == 'git/commits')
        self.assertEqual(commit['parents'], [])
        self.assertEqual(calls[-1], ('POST', 'git/refs', {
            'ref': 'refs/heads/native-history/asking-css', 'sha': 'b' * 40}))

    def test_existing_identical_generation_is_not_republished(self):
        self.fixture()
        source, files = self.candidate()[0]
        previous = dict(source)
        def api(method, path, body=None, missing=False):
            self.assertEqual(method, 'GET')
            if path.startswith('git/ref/'):
                return {'object': {'sha': 'b' * 40}}
            if path.startswith('git/commits/'):
                return {'tree': {'sha': 'd' * 40}}
            manifest = {'version': 1, 'repo': 41, 'forge': 1, 'label': LABEL, 'generations': [previous]}
            return {'size': 100, 'content': base64.b64encode(json.dumps(manifest).encode()).decode()}
        with patch.object(MODULE, 'api', api):
            self.assertFalse(MODULE.publish([(source, files)], 'native-history/asking-css'))

    def test_update_has_parent_and_non_forced_ref_change(self):
        self.fixture()
        source, files = self.candidate()[0]
        previous = dict(source, pipeline=4)
        calls = []
        def api(method, path, body=None, missing=False):
            calls.append((method, path, body))
            if path.startswith('git/ref/'):
                return {'object': {'sha': 'c' * 40}}
            if path.startswith('git/commits/'):
                return {'tree': {'sha': 'd' * 40}}
            if path.startswith('contents/'):
                manifest = {'version': 1, 'repo': 41, 'forge': 1, 'label': LABEL, 'generations': [previous]}
                return {'size': 100, 'content': base64.b64encode(json.dumps(manifest).encode()).decode()}
            return {'sha': 'b' * 40}
        with patch.object(MODULE, 'api', api):
            self.assertTrue(MODULE.publish([(source, files)], 'native-history/asking-css'))
        commit = next(body for _, path, body in calls if path == 'git/commits')
        self.assertEqual(commit['parents'], ['c' * 40])
        tree = next(body for _, path, body in calls if path == 'git/trees')
        self.assertEqual(tree['base_tree'], 'd' * 40)
        manifests = [json.loads(base64.b64decode(body['content'])) for _, path, body in calls
                     if path == 'git/blobs' and 'generations' in base64.b64decode(body['content']).decode()]
        self.assertEqual([g['pipeline'] for g in manifests[0]['generations']], [4, 5])
        self.assertEqual(calls[-1][2], {'sha': 'b' * 40, 'force': False})

    def test_publication_keeps_both_overlapping_candidate_payloads(self):
        self.fixture(5)
        self.data = b'distinct opaque data from an overlapping run'
        self.fixture(6)
        calls = []
        def api(method, path, body=None, missing=False):
            calls.append((method, path, body))
            return None if path.startswith('git/ref/') else {'sha': 'b' * 40}
        with patch.object(MODULE, 'api', api):
            self.assertTrue(MODULE.publish(self.candidate(), 'native-history/asking-css'))
        tree = next(body for _, path, body in calls if path == 'git/trees')
        self.assertEqual({entry['path'] for entry in tree['tree']}, {
            f"snapshots/5-{'a' * 40}/{NAME}", f"snapshots/6-{'a' * 40}/{NAME}", 'native-source.json'})
        payloads = [base64.b64decode(body['content']) for _, path, body in calls if path == 'git/blobs']
        manifest = next(json.loads(data) for data in payloads if b'generations' in data)
        self.assertEqual([source['pipeline'] for source in manifest['generations']], [5, 6])
        self.assertIn(self.data, payloads)

    def test_trusted_collection_root_may_have_a_platform_symlink_parent(self):
        self.fixture()
        alias = self.root.with_name(self.root.name + '-alias')
        alias.symlink_to(self.root, target_is_directory=True)
        self.addCleanup(alias.unlink)
        selected = MODULE.candidates(alias, 41, 1, LABEL, [NAME])
        self.assertEqual(selected[0][1][NAME], self.data)

    def test_workflow_directory_symlink_inside_artifact_is_rejected(self):
        directory, _ = self.fixture()
        original = directory / LABEL
        renamed = directory / 'renamed'
        original.rename(renamed)
        original.symlink_to(renamed, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.candidate()

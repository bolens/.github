"""Source binding, bounded decoding and collection state for native reports."""
import base64
import datetime as dt
import gzip
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('native_reports', Path(__file__).resolve().parents[1] / 'scripts/native-reports.py')
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
REVISION = 'a' * 40
SOURCE = MODULE.identity(39, 93, REVISION, 'pester-linux-01')


class PacketTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'results.xml').write_bytes(b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><x>&e;</x>')
        (self.root / 'summary.json').write_text('{"failed":1}')
        self.lines = MODULE.pack(self.root, **{k: SOURCE[k] for k in ('repo', 'pipeline', 'revision', 'label')})

    def changed(self, mutate):
        packets = [json.loads(line[len(MODULE.PREFIX):]) for line in self.lines]
        for packet in packets:
            mutate(packet)
        return [MODULE.PREFIX + json.dumps(p) for p in packets]

    def test_round_trip_keeps_xml_opaque_and_failed_test_data(self):
        result = MODULE.unpack(list(reversed(self.lines)), SOURCE)
        self.assertEqual(result['results.xml'], (self.root / 'results.xml').read_bytes())
        self.assertEqual(result['summary.json'], b'{"failed":1}')

    def test_trace_archives_and_markdown_stay_opaque(self):
        (self.root / 'trace.zip').write_bytes(b'PK\x03\x04opaque untrusted trace bytes')
        (self.root / 'error-context.md').write_text('Failure context only.\n')
        lines = MODULE.pack(self.root, 39, 93, REVISION, SOURCE['label'])
        files = MODULE.unpack(lines, SOURCE)
        self.assertEqual(files['trace.zip'], b'PK\x03\x04opaque untrusted trace bytes')
        self.assertEqual(files['error-context.md'], b'Failure context only.\n')

    def test_source_spoofing_and_boolean_identities_fail(self):
        for field, value in [('repo', 41), ('pipeline', 94), ('revision', 'b' * 40), ('label', 'other')]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                MODULE.unpack(self.changed(lambda p: p['source'].update({field: value})), SOURCE)
        with self.assertRaises(ValueError):
            MODULE.identity(39, True, REVISION, 'job')

    def test_missing_duplicate_and_mixed_parts_fail(self):
        with self.assertRaises(ValueError):
            MODULE.unpack(self.lines + self.lines, SOURCE)
        with self.assertRaises(ValueError):
            MODULE.unpack(self.changed(lambda p: p.update(parts=p['parts'] + 1)), SOURCE)
        with self.assertRaises(ValueError):
            MODULE.unpack(self.changed(lambda p: p.update(data='!')), SOURCE)

    def test_checksums_and_decompression_budget_fail_closed(self):
        with self.assertRaises(ValueError):
            MODULE.unpack(self.changed(lambda p: p.update(raw_sha256='0' * 64)), SOURCE)
        with patch.object(MODULE, 'MAX_RAW', 10), self.assertRaises(ValueError):
            MODULE.unpack(self.lines, SOURCE)

    def test_trailing_gzip_members_are_rejected(self):
        packet = json.loads(self.lines[0][len(MODULE.PREFIX):])
        raw = base64.b64decode(packet['data']) + gzip.compress(b'junk')
        packet.update(data=base64.b64encode(raw).decode(), size=len(raw), sha256=MODULE.sha(raw))
        with self.assertRaises(ValueError):
            MODULE.unpack([MODULE.PREFIX + json.dumps(packet)], SOURCE)

    def test_path_traversal_drive_unc_and_control_paths_fail(self):
        for name in ['../a.xml', '/a.xml', 'C:/a.xml', '\\\\server\\a.xml', 'a\\b.xml', 'a//b.xml', 'a\x00.xml', 'run.sh', '.hidden.xml', 'nested/.hidden.json', 'a?.xml', 'CON.txt', 'dir./r.xml']:
            with self.subTest(name=name), self.assertRaises(ValueError):
                MODULE.safe_path(name)

    def test_symlinks_are_never_packed(self):
        (self.root / 'link.xml').symlink_to(self.root / 'results.xml')
        with self.assertRaises(ValueError):
            MODULE.pack(self.root, 39, 93, REVISION, 'job')

    def test_duplicate_and_case_colliding_paths_fail(self):
        packet = json.loads(self.lines[0][len(MODULE.PREFIX):])
        manifest = json.loads(gzip.decompress(base64.b64decode(packet['data'])))
        first = manifest['files'][0]
        manifest['files'].append(dict(first, path=first['path'].upper()))
        raw = json.dumps(manifest).encode()
        compressed = gzip.compress(raw)
        packet.update(data=base64.b64encode(compressed).decode(), size=len(compressed), raw_size=len(raw),
                      sha256=MODULE.sha(compressed), raw_sha256=MODULE.sha(raw))
        with self.assertRaises(ValueError):
            MODULE.unpack([MODULE.PREFIX + json.dumps(packet)], SOURCE)


class CollectionTests(unittest.TestCase):
    def setUp(self):
        PacketTests.setUp(self)

    def fixture(self):
        packets = self.lines
        stamp = int(dt.datetime.now(dt.timezone.utc).timestamp())
        summary = dict(number=93, commit=REVISION, created=stamp - 120, finished=stamp - 180, status='failure')
        detail = dict(summary, ref='refs/pull/7/head', event='pull_request', workflows=[
            {'name': SOURCE['label'], 'children': [{'id': 12}]}])
        logs = [{'step_id': 12, 'line': i, 'data': base64.b64encode((line + '\n').encode()).decode()}
                for i, line in enumerate(packets)]
        responses = {'/api/repos/39': {'id': 39, 'forge_id': 2, 'full_name': 'bolens/ps-profile', 'visibility': 'public'},
                     '/api/repos/39/pipelines?page=1&perPage=50': [summary],
                     '/api/repos/39/pipelines/93': detail, '/api/repos/39/logs/93/12': logs}
        class Client:
            def get(self, path):
                return responses[path]
        return Client(), responses

    def test_failed_pipeline_collected_without_being_declared_success(self):
        client, _ = self.fixture()
        state = {}
        rows = MODULE.collect(39, self.root / 'output', state, client)
        self.assertEqual(rows[0]['status'], 'failure')
        self.assertTrue(rows[0]['complete'])
        self.assertEqual(state['39']['processed'], ['93:' + REVISION])
        # A failed artifact upload can discard next-state and retry the same run.
        retry = MODULE.collect(39, self.root / 'retry', {}, client)
        self.assertEqual(len(retry), 1)
        self.assertEqual(MODULE.collect(39, self.root / 'skipped', state, client), [])

    def test_selected_workflow_never_downloads_unselected_logs(self):
        client, responses = self.fixture()
        responses['/api/repos/39/pipelines/93']['workflows'].append(
            {'name': 'unselected', 'children': [{'id': 999}]})
        responses['/api/repos/39/pipelines/93']['workflows'][0]['state'] = 'failure'
        state = {}
        rows = MODULE.collect(39, self.root / 'selected', state, client, labels=[SOURCE['label']])
        self.assertTrue(rows[0]['complete'])
        self.assertEqual([w['name'] for w in rows[0]['workflows']], [SOURCE['label']])
        self.assertEqual(rows[0]['workflows'][0]['status'], 'failure')
        self.assertEqual(state['39']['labels'], [SOURCE['label']])
        self.assertEqual(rows[0]['selected_labels'], [SOURCE['label']])
        # Scope changes cannot silently reuse checkpoints and lose evidence.
        with self.assertRaises(ValueError):
            MODULE.collect(39, self.root / 'unfiltered-state', state, client)
        with self.assertRaises(ValueError):
            MODULE.collect(39, self.root / 'changed-selection', state, client, labels=['different'])

    def test_canceled_pipeline_preserves_its_terminal_status_and_reports(self):
        client, responses = self.fixture()
        responses['/api/repos/39/pipelines?page=1&perPage=50'][0]['status'] = 'canceled'
        responses['/api/repos/39/pipelines/93']['status'] = 'canceled'
        state = {}
        rows = MODULE.collect(39, self.root / 'canceled', state, client)
        self.assertEqual(rows[0]['status'], 'canceled')
        self.assertTrue(rows[0]['complete'])
        self.assertEqual(state['39']['processed'], ['93:' + REVISION])
        self.assertEqual(MODULE.collect(39, self.root / 'again', state, client), [])

    def test_empty_selection_preserves_explicit_incomplete_metadata_without_logs(self):
        client, _ = self.fixture()
        rows = MODULE.collect(39, self.root / 'not-selected', {}, client, labels=['absent'])
        self.assertFalse(rows[0]['complete'])
        self.assertEqual(rows[0]['workflows'], [])
        for labels in ([], '../escape', ['../escape']):
            with self.subTest(labels=labels), self.assertRaises(ValueError):
                MODULE.collect(39, self.root / 'bad-selection', {}, client, labels=labels)

    def test_wrong_forge_and_step_ids_are_rejected(self):
        client, responses = self.fixture()
        responses['/api/repos/39']['forge_id'] = 1
        with self.assertRaises(ValueError):
            MODULE.collect(39, self.root / 'forge', {}, client)
        responses['/api/repos/39']['forge_id'] = 2
        responses['/api/repos/39/logs/93/12'][0]['step_id'] = 99
        with self.assertRaises(ValueError):
            MODULE.collect(39, self.root / 'step', {}, client)

    def test_missing_reports_remain_explicit(self):
        client, responses = self.fixture()
        responses['/api/repos/39/logs/93/12'] = None
        rows = MODULE.collect(39, self.root / 'output', {}, client)
        self.assertFalse(rows[0]['complete'])
        self.assertEqual(rows[0]['workflows'], [])

    def test_pipeline_identity_change_fails(self):
        client, responses = self.fixture()
        responses['/api/repos/39/pipelines/93']['commit'] = 'b' * 40
        with self.assertRaises(ValueError):
            MODULE.collect(39, self.root / 'output', {}, client)

    def test_recent_completion_waits_for_logs(self):
        client, responses = self.fixture()
        responses['/api/repos/39/pipelines?page=1&perPage=50'][0]['finished'] = int(dt.datetime.now(dt.timezone.utc).timestamp())
        state = {}
        self.assertEqual(MODULE.collect(39, self.root / 'waiting', state, client), [])
        self.assertEqual(state['39']['processed'], [])

    def test_ordinary_log_commands_are_ignored(self):
        client, responses = self.fixture()
        responses['/api/repos/39/logs/93/12'].append({'step_id': 12, 'line': 899, 'data': None})
        responses['/api/repos/39/logs/93/12'].append({'step_id': 12, 'line': 900,
            'data': base64.b64encode(b'::error::spoof\n$(touch /tmp/untrusted)\n').decode()})
        self.assertTrue(MODULE.collect(39, self.root / 'output', {}, client)[0]['complete'])

    def test_html_200_is_rejected(self):
        class Headers:
            def get_content_type(self):
                return 'text/html'
        class Response:
            headers = Headers()
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def read(self, count):
                raise AssertionError('HTML must not be consumed as API data')
        client = MODULE.Client()
        with patch.object(client.opener, 'open', return_value=Response()), self.assertRaises(ValueError):
            client.get('/api/repos/39')

    def test_large_old_history_continues_then_wraps(self):
        client, responses = self.fixture()
        old = int(dt.datetime.now(dt.timezone.utc).timestamp()) - 15 * 86400
        for page in range(1, 11):
            responses[f'/api/repos/39/pipelines?page={page}&perPage=50'] = [
                dict(number=1000 - page * 50 - i, commit=REVISION, created=old, finished=old)
                for i in range(50)]
        state = {}
        self.assertEqual(MODULE.collect(39, self.root / 'old', state, client), [])
        self.assertEqual(state['39']['page'], 11)
        responses['/api/repos/39/pipelines?page=11&perPage=50'] = []
        self.assertEqual(MODULE.collect(39, self.root / 'wrap', state, client), [])
        self.assertEqual(state['39']['page'], 1)

    def test_exact_batch_limit_saves_current_page(self):
        client, _ = self.fixture()
        state = {}
        with patch.object(MODULE, 'MAX_PIPELINES', 1):
            self.assertEqual(len(MODULE.collect(39, self.root / 'batch', state, client)), 1)
        self.assertEqual(state['39']['page'], 1)
        self.assertEqual(MODULE.collect(39, self.root / 'next', state, client), [])

    def test_budget_boundary_preserves_completed_progress_only(self):
        client, responses = self.fixture()
        summary = dict(responses['/api/repos/39/pipelines?page=1&perPage=50'][0], number=92)
        responses['/api/repos/39/pipelines?page=1&perPage=50'].append(summary)
        responses['/api/repos/39/pipelines/92'] = dict(summary, workflows=[
            {'name': 'older', 'children': [{'id': 13}]}])
        class Limited:
            def get(self, path):
                if path == '/api/repos/39/logs/92/13':
                    raise MODULE.BudgetExhausted('fixture limit')
                return client.get(path)
        state = {}
        rows = MODULE.collect(39, self.root / 'budget', state, Limited())
        self.assertEqual(len(rows), 1)
        self.assertEqual(state['39']['processed'], ['93:' + REVISION])
        self.assertFalse((self.root / 'budget' / 'repo-39' / ('92-' + REVISION)).exists())

    def test_truncated_packet_is_quarantined_without_blocking_collection(self):
        client, responses = self.fixture()
        packet = json.loads(self.lines[0][len(MODULE.PREFIX):])
        packet['parts'] += 1
        responses['/api/repos/39/logs/93/12'][0]['data'] = base64.b64encode(
            (MODULE.PREFIX + json.dumps(packet)).encode()).decode()
        state = {}
        rows = MODULE.collect(39, self.root / 'quarantine', state, client)
        self.assertFalse(rows[0]['complete'])
        self.assertEqual(rows[0]['invalid_packets'], [{'workflow': SOURCE['label'], 'step': 12}])
        self.assertEqual(state['39']['processed'], ['93:' + REVISION])

    def test_late_old_pipeline_is_kept_when_state_is_full(self):
        client, _ = self.fixture()
        state = {'39': {'processed': [str(n) + ':' + REVISION for n in range(1000, 6000)], 'page': 1}}
        MODULE.collect(39, self.root / 'late', state, client)
        self.assertEqual(len(state['39']['processed']), 5000)
        self.assertEqual(state['39']['processed'][-1], '93:' + REVISION)

    def test_oversized_pipeline_is_quarantined_and_checkpointed(self):
        client, responses = self.fixture()
        responses['/api/repos/39/pipelines/93']['workflows'] = [
            {'name': f'flow-{n}', 'children': [{'id': i + 1} for i in range(64)]} for n in range(4)]
        state = {}
        rows = MODULE.collect(39, self.root / 'oversized', state, client)
        self.assertFalse(rows[0]['complete'])
        self.assertIn('quarantine', rows[0])
        self.assertEqual(state['39']['processed'], ['93:' + REVISION])

    def test_output_budget_and_empty_workflows_remain_incomplete(self):
        client, responses = self.fixture()
        with patch.object(MODULE, 'MAX_OUTPUT_BYTES', 1):
            rows = MODULE.collect(39, self.root / 'output-limit', {}, client)
        self.assertFalse(rows[0]['complete'])
        self.assertEqual(rows[0]['workflows'], [])
        responses['/api/repos/39/pipelines/93']['workflows'] = []
        self.assertFalse(MODULE.collect(39, self.root / 'empty', {}, client)[0]['complete'])

    def test_single_oversized_log_is_quarantined(self):
        client, _ = self.fixture()
        class TooLarge:
            def get(self, path):
                if '/logs/' in path:
                    raise MODULE.OversizedResponse('fixture')
                return client.get(path)
        rows = MODULE.collect(39, self.root / 'log-limit', {}, TooLarge())
        self.assertFalse(rows[0]['complete'])
        self.assertIn('quarantine', rows[0])

    def test_file_directory_collision_is_quarantined(self):
        for reverse in (False, True):
            client, responses = self.fixture()
            packet = json.loads(self.lines[0][len(MODULE.PREFIX):])
            manifest = json.loads(gzip.decompress(base64.b64decode(packet['data'])))
            entry = manifest['files'][0]
            manifest['files'] = [dict(entry, path='a.xml'), dict(entry, path='a.xml/b.xml')]
            if reverse:
                manifest['files'].reverse()
            raw = json.dumps(manifest).encode()
            compressed = gzip.compress(raw)
            packet.update(data=base64.b64encode(compressed).decode(), size=len(compressed), raw_size=len(raw),
                          sha256=MODULE.sha(compressed), raw_sha256=MODULE.sha(raw))
            line = MODULE.PREFIX + json.dumps(packet)
            with self.assertRaises(ValueError):
                MODULE.unpack([line], SOURCE)
            responses['/api/repos/39/logs/93/12'][0]['data'] = base64.b64encode(line.encode()).decode()
            state = {}
            rows = MODULE.collect(39, self.root / str(reverse), state, client)
            self.assertFalse(rows[0]['complete'])
            self.assertEqual(state['39']['processed'], ['93:' + REVISION])

    def test_oversized_responses_are_charged_to_transfer_budget(self):
        class Headers:
            def get_content_type(self):
                return 'application/json'
        class Response:
            headers = Headers()
            reads = []
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def read(self, count):
                self.reads.append(count)
                return b'x' * count
        client = MODULE.Client()
        with patch.object(client.opener, 'open', return_value=Response()), \
                patch.object(MODULE, 'MAX_API_RESPONSE', 16), patch.object(MODULE, 'MAX_API_TRANSFER', 24):
            with self.assertRaises(MODULE.OversizedResponse):
                client.get('/api/repos/39/logs/93/12')
            self.assertEqual(client.bytes, 17)
            with self.assertRaises(MODULE.BudgetExhausted):
                client.get('/api/repos/39/logs/93/13')
            self.assertEqual(client.bytes, 25)
            self.assertEqual(Response.reads, [17, 8])

    def test_no_redirects(self):
        with self.assertRaises(ValueError):
            MODULE.NoRedirect().redirect_request(None, None, 302, '', {}, 'https://evil.invalid')


if __name__ == '__main__':
    unittest.main()

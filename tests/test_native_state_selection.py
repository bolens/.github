"""Publisher checkpoints cannot be inherited from an untrusted PR named main."""
import json
from pathlib import Path
import re
import subprocess
import unittest


class TrustedStateTests(unittest.TestCase):
    def selectors(self):
        root = Path(__file__).resolve().parents[1]
        for name in ('native-reports.yml', 'native-codeql-publication.yml'):
            source = (root / '.github/workflows' / name).read_text()
            command = next(line for line in source.splitlines() if 'gh run list --workflow' in line)
            self.assertIn('--branch main --event "$event" --status success --limit 1', command)
            self.assertIn('|| exit 1', command)
            expression = next(line for line in source.splitlines() if "jq -sr '" in line)
            yield name, re.search(r"jq -sr '([^']+)'", expression)[1]

    def select(self, expression, rows):
        return subprocess.run(['jq', '-sr', expression], input='\n'.join(json.dumps(batch) for batch in rows), text=True,
                              capture_output=True, check=True, timeout=10).stdout.strip()

    def test_pr_fork_named_main_and_other_events_cannot_supply_state(self):
        rows = [{'createdAt': '2026-12-13T13:00:00Z', 'databaseId': 999, 'event': 'pull_request', 'headBranch': 'main'},
                {'createdAt': '2026-12-13T13:00:00Z', 'databaseId': 998, 'event': 'repository_dispatch', 'headBranch': 'main'},
                {'createdAt': '2026-12-13T13:00:00Z', 'databaseId': 997, 'event': 'workflow_dispatch', 'headBranch': 'feature'},
                {'createdAt': '2026-12-13T11:00:00Z', 'databaseId': 996, 'event': 'workflow_dispatch', 'headBranch': 'main'},
                {'createdAt': '2026-12-13T12:00:00Z', 'databaseId': 995, 'event': 'schedule', 'headBranch': 'main'}]
        for name, expression in self.selectors():
            with self.subTest(workflow=name):
                self.assertEqual(self.select(expression, [rows]), '995')
                self.assertEqual(self.select(expression, [rows[:3]]), '')
                self.assertEqual(self.select(expression, [rows[4:]]), '995')
                self.assertEqual(self.select(expression, [[], []]), '')


if __name__ == '__main__':
    unittest.main()

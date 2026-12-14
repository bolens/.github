#!/usr/bin/env python3
"""Refresh or verify the immutable native CodeQL helper bundle manifest."""
import argparse
import hashlib
import json
from pathlib import Path

FILES = ('scripts/ci/run-native-codeql.sh', 'scripts/ci/run-native-command.py',
         'scripts/ci/native_process.py', 'scripts/ci/archive-reports.py', 'scripts/native-reports.py')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    contents = json.dumps({'version': 1, 'files': {
        name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in FILES}}, indent=2) + '\n'
    destination = root / 'scripts/native-codeql-tools.json'
    if args.check:
        if not destination.is_file() or destination.read_text() != contents:
            raise ValueError('Native CodeQL helper manifest is stale; run scripts/update-native-codeql-manifest.py')
    else:
        destination.write_text(contents)


if __name__ == '__main__':
    main()

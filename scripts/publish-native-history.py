#!/usr/bin/env python3
"""Publish selected opaque native history as an atomic data-only Git snapshot."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess

REPOSITORY = 'bolens/.github'
LIMIT = 1024 * 1024


def read_file(root, relative):
    root = root.resolve()
    path = root / relative
    if (not path.resolve().is_relative_to(root)
            or any(p.is_symlink() for p in [path, *path.parents] if p != root and p.is_relative_to(root))):
        raise ValueError('History path escapes its collection')
    if not path.is_file() or path.stat().st_size > LIMIT:
        raise ValueError('Missing or oversized history file')
    return path.read_bytes()


def candidates(root, repo, forge, label, names):
    selected = []
    for path in (root / f'repo-{repo}').glob('*/native-report-index.json'):
        index = json.loads(read_file(root, str(path.relative_to(root))))
        if (index.get('repo') != repo or index.get('forge') != forge
                or index.get('complete') is not True or index.get('status') != 'success'
                or index.get('event') not in {'cron', 'manual'} or index.get('ref') != 'refs/heads/main'):
            continue
        number, revision = index.get('pipeline'), index.get('revision')
        if type(number) is not int or number < 1 or not re.fullmatch('[0-9a-f]{40}', revision or ''):
            raise ValueError('Invalid history source identity')
        workflows = [w for w in index['workflows'] if w['name'] == label]
        if not workflows:
            continue
        if len(workflows) != 1:
            raise ValueError('Ambiguous history workflow')
        files = {}
        for name in names:
            data = read_file(root, str((path.parent / label / name).relative_to(root)))
            if hashlib.sha256(data).hexdigest() != workflows[0]['files'].get(name):
                raise ValueError('History checksum mismatch')
            files[name] = data
        source = {k: index[k] for k in ('repo', 'forge', 'pipeline', 'revision', 'event', 'ref')}
        source['label'] = label
        source['files'] = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
        selected.append((source, files))
    return sorted(selected, key=lambda item: item[0]['pipeline'])


def api(method, path, body=None, missing=False):
    command = ['gh', 'api', '--method', method, f'repos/{REPOSITORY}/' + path]
    if body is not None:
        command += ['--input', '-']
    result = subprocess.run(command, input=json.dumps(body) if body is not None else None,
                            capture_output=True, text=True, timeout=45, check=False)
    if result.returncode:
        if missing and 'HTTP 404' in result.stderr:
            return None
        raise RuntimeError('GitHub history API failed; response withheld')
    return json.loads(result.stdout)


def publish(selected, branch):
    ref = api('GET', 'git/ref/heads/' + branch, missing=True)
    parent = ref['object']['sha'] if ref else None
    identity = {k: selected[0][0][k] for k in ('repo', 'forge', 'label')}
    manifest = dict(identity, version=1, generations=[])
    base = None
    if parent:
        previous = api('GET', 'contents/native-source.json?ref=' + parent)
        if previous.get('size', LIMIT + 1) > LIMIT:
            raise ValueError('Invalid previous history manifest')
        manifest = json.loads(base64.b64decode(previous['content']))
        if (manifest.get('version') != 1 or any(manifest.get(k) != v for k, v in identity.items())
                or not isinstance(manifest.get('generations'), list) or len(manifest['generations']) > 500):
            raise ValueError('Previous history identity differs')
        base = api('GET', 'git/commits/' + parent)['tree']['sha']
    existing = {}
    for source in manifest['generations']:
        if (type(source.get('pipeline')) is not int or source['pipeline'] < 1
                or not re.fullmatch('[0-9a-f]{40}', source.get('revision', ''))):
            raise ValueError('Invalid previous history generation')
        if source['pipeline'] in existing:
            raise ValueError('Duplicate previous history generation')
        existing[source['pipeline']] = source
    payload = {}
    for source, files in selected:
        number = source['pipeline']
        if number in existing:
            if existing[number] != source:
                raise ValueError('History generation changed; refusing replacement')
            continue
        existing[number] = source
        for name, data in files.items():
            payload[f"snapshots/{number}-{source['revision']}/{name}"] = data
    if not payload:
        return False
    if len(existing) > 500:
        raise ValueError('History catalog needs explicit compaction; no generations discarded')
    manifest['generations'] = [existing[number] for number in sorted(existing)]
    payload['native-source.json'] = (json.dumps(manifest, indent=2) + '\n').encode()
    if len(payload['native-source.json']) > LIMIT:
        raise ValueError('History catalog exceeds budget')
    tree = []
    for name, data in payload.items():
        blob = api('POST', 'git/blobs', {'content': base64.b64encode(data).decode(), 'encoding': 'base64'})
        tree.append({'path': name, 'mode': '100644', 'type': 'blob', 'sha': blob['sha']})
    tree_body = {'tree': tree}
    if base:
        tree_body['base_tree'] = base
    tree = api('POST', 'git/trees', tree_body)
    commit = api('POST', 'git/commits', {
        'message': f"chore(metrics): retain native history through pipeline {max(existing)}",
        'tree': tree['sha'], 'parents': [parent] if parent else []})
    if parent:
        api('PATCH', 'git/refs/heads/' + branch, {'sha': commit['sha'], 'force': False})
    else:
        api('POST', 'git/refs', {'ref': 'refs/heads/' + branch, 'sha': commit['sha']})
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--repo', type=int, required=True)
    parser.add_argument('--forge', type=int, required=True)
    parser.add_argument('--label', required=True)
    parser.add_argument('--branch', required=True)
    parser.add_argument('--file', action='append', required=True)
    args = parser.parse_args()
    if not re.fullmatch('native-history/[a-z0-9-]+', args.branch) or not re.fullmatch('[a-z0-9-]+', args.label):
        parser.error('Expected a dedicated history branch and workflow label')
    if (len(set(args.file)) != len(args.file) or len(args.file) > 8
            or any(not re.fullmatch(r'metrics/[a-z0-9-]+\.(json|md)', name) for name in args.file)):
        parser.error('Expected unique, bounded metric report paths')
    selected = candidates(args.root, args.repo, args.forge, args.label, args.file)
    if selected:
        print('Native history published' if publish(selected, args.branch) else 'Native history already current')
    else:
        print('No successful main history report in this collection')


if __name__ == '__main__':
    main()

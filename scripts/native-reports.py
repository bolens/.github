#!/usr/bin/env python3
"""Bounded native report packets and a trusted collector for public fleet CI."""
import argparse
import base64
import binascii
import datetime as dt
import gzip
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import shutil
import tempfile
import sys
import time
import urllib.parse
import urllib.request
import zlib

PREFIX = 'NATIVE_REPORT_V1 '
HOST = 'https://woodpecker.bolens.dev'
REPOS = {27: (2, 'bolens/asking-ng'), 31: (2, 'bolens/.github'), 39: (2, 'bolens/ps-profile'), 41: (1, 'bolens/asking-ng')}
MAX_COMPRESSED = 32 * 1024 * 1024
MAX_RAW = 96 * 1024 * 1024
MAX_FILES = 512
MAX_PIPELINES = 10
MAX_OUTPUT_BYTES = 128 * 1024 * 1024
MAX_OUTPUT_FILES = 4096
MAX_API_RESPONSE = 64 * 1024 * 1024
MAX_API_TRANSFER = 256 * 1024 * 1024
MAX_FILE = 32 * 1024 * 1024
CHUNK = 24000
SUFFIXES = {'.xml', '.json', '.txt', '.log', '.png', '.html', '.md', '.zip'}
SHA = re.compile(r'^[0-9a-f]{40}$')
DIGEST = re.compile(r'^[0-9a-f]{64}$')
LABEL = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}$')


def sha(value):
    return hashlib.sha256(value).hexdigest()


def integer(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def safe_path(name):
    if not isinstance(name, str) or not name or len(name) > 240:
        raise ValueError('Invalid report path')
    path = PurePosixPath(name)
    if (path.is_absolute() or path.as_posix() != name or any(p in {'.', '..'} for p in path.parts)
            or any(p.startswith('.') or p.endswith(('.', ' ')) or re.fullmatch(r'(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', p, re.I) for p in path.parts)
            or any(c in name for c in '\\:<>\"|?*') or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in name)
            or path.suffix.lower() not in SUFFIXES):
        raise ValueError('Unsafe report path')
    return name


def identity(repo, pipeline, revision, label):
    if repo not in REPOS or not integer(pipeline) or not SHA.fullmatch(revision) or not LABEL.fullmatch(label):
        raise ValueError('Invalid source identity')
    if not isinstance(repo, int) or isinstance(repo, bool):
        raise ValueError('Invalid repository identity')
    return {'repo': repo, 'pipeline': pipeline, 'revision': revision, 'label': label}


def pack(root, repo, pipeline, revision, label):
    source = identity(repo, pipeline, revision, label)
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('Missing regular report directory')
    files, total = [], 0
    for path in sorted(root.rglob('*')):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        if not stat.S_ISREG(info.st_mode):
            raise ValueError('Non-regular report file')
        if path.suffix.lower() not in SUFFIXES:
            continue
        name = safe_path(path.relative_to(root).as_posix())
        if len(files) >= MAX_FILES or info.st_size > MAX_FILE or total + info.st_size > MAX_RAW // 2:
            raise ValueError('Report input budget exceeded')
        data = path.read_bytes()
        if len(data) != info.st_size:
            raise ValueError('Report changed during collection')
        files.append({'path': name, 'size': len(data), 'sha256': sha(data),
                      'data': base64.b64encode(data).decode('ascii')})
        total += len(data)
    if not files:
        raise ValueError('No report files found')
    raw = json.dumps({'version': 1, 'source': source, 'files': files}, separators=(',', ':')).encode()
    if len(raw) > MAX_RAW:
        raise ValueError('Report manifest budget exceeded')
    compressed = gzip.compress(raw, mtime=0)
    if len(compressed) > MAX_COMPRESSED:
        raise ValueError('Compressed report budget exceeded')
    encoded = base64.b64encode(compressed).decode('ascii')
    parts = [encoded[i:i + CHUNK] for i in range(0, len(encoded), CHUNK)]
    header = {'version': 1, 'source': source, 'sha256': sha(compressed), 'raw_sha256': sha(raw),
              'size': len(compressed), 'raw_size': len(raw), 'parts': len(parts)}
    return [PREFIX + json.dumps(dict(header, part=i, data=data), separators=(',', ':'))
            for i, data in enumerate(parts)]


def unpack(lines, expected):
    chunks, header = {}, None
    for line in lines:
        if not line.startswith(PREFIX):
            continue
        if len(line) > CHUNK + 2000:
            raise ValueError('Oversized report line')
        packet = json.loads(line[len(PREFIX):])
        if not isinstance(packet, dict) or set(packet) != {
                'version', 'source', 'sha256', 'raw_sha256', 'size', 'raw_size', 'parts', 'part', 'data'}:
            raise ValueError('Invalid packet schema')
        source = packet['source']
        if (not isinstance(source, dict) or set(source) != {'repo', 'pipeline', 'revision', 'label'}
                or identity(source['repo'], source['pipeline'], source['revision'], source['label']) != expected
                or type(packet['version']) is not int or packet['version'] != 1):
            raise ValueError('Report source mismatch')
        if (not integer(packet['parts']) or packet['parts'] > MAX_COMPRESSED * 2 // CHUNK + 2
                or not isinstance(packet['part'], int) or isinstance(packet['part'], bool)
                or not 0 <= packet['part'] < packet['parts'] or not isinstance(packet['data'], str)
                or len(packet['data']) > CHUNK or not integer(packet['size'])
                or packet['size'] > MAX_COMPRESSED or not integer(packet['raw_size'])
                or packet['raw_size'] > MAX_RAW or not DIGEST.fullmatch(packet['sha256'])
                or not DIGEST.fullmatch(packet['raw_sha256'])):
            raise ValueError('Invalid packet bounds')
        common = {k: v for k, v in packet.items() if k not in {'part', 'data'}}
        if header is not None and common != header:
            raise ValueError('Mixed report packets')
        header = common
        if packet['part'] in chunks:
            raise ValueError('Duplicate report part')
        chunks[packet['part']] = packet['data']
    if header is None:
        return None
    if set(chunks) != set(range(header['parts'])):
        raise ValueError('Incomplete report packet')
    compressed = base64.b64decode(''.join(chunks[i] for i in range(header['parts'])), validate=True)
    if len(compressed) != header['size'] or sha(compressed) != header['sha256']:
        raise ValueError('Compressed report integrity failure')
    decoder = zlib.decompressobj(31)
    raw = decoder.decompress(compressed, MAX_RAW + 1)
    if (len(raw) > MAX_RAW or decoder.unconsumed_tail or decoder.unused_data or not decoder.eof
            or len(raw) != header['raw_size'] or sha(raw) != header['raw_sha256']):
        raise ValueError('Invalid or unbounded compressed report')
    manifest = json.loads(raw)
    if (not isinstance(manifest, dict) or set(manifest) != {'version', 'source', 'files'}
            or manifest['version'] != 1 or manifest['source'] != expected
            or not isinstance(manifest['files'], list) or not 0 < len(manifest['files']) <= MAX_FILES):
        raise ValueError('Invalid report manifest')
    result, seen, prefixes, total = {}, set(), {}, 0
    for entry in manifest['files']:
        if not isinstance(entry, dict) or set(entry) != {'path', 'size', 'sha256', 'data'}:
            raise ValueError('Invalid report file schema')
        name = safe_path(entry['path'])
        if name.casefold() in seen or not isinstance(entry['data'], str):
            raise ValueError('Duplicate report path')
        seen.add(name.casefold())
        for depth in range(1, len(PurePosixPath(name).parts) + 1):
            prefix = '/'.join(PurePosixPath(name).parts[:depth])
            old = prefixes.setdefault(prefix.casefold(), prefix)
            if old != prefix:
                raise ValueError('Case-colliding report directory')
        if (not isinstance(entry['size'], int) or isinstance(entry['size'], bool)
                or not 0 <= entry['size'] <= MAX_FILE or not DIGEST.fullmatch(entry['sha256'])):
            raise ValueError('Invalid report file bounds')
        data = base64.b64decode(entry['data'], validate=True)
        total += len(data)
        if len(data) != entry['size'] or total > MAX_RAW // 2 or sha(data) != entry['sha256']:
            raise ValueError('Report file integrity failure')
        result[name] = data
    for name in result:
        if any(parent.as_posix().casefold() in seen for parent in PurePosixPath(name).parents if parent.as_posix() != '.'):
            raise ValueError('Report file/directory path collision')
    return result


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('Report API redirect refused')


class OversizedResponse(ValueError):
    pass


class BudgetExhausted(ValueError):
    pass


class Client:
    def __init__(self):
        self.calls = 0
        self.bytes = 0
        self.deadline = time.monotonic() + 300
        self.opener = urllib.request.build_opener(NoRedirect())

    def get(self, path):
        self.calls += 1
        if self.calls > 250 or time.monotonic() > self.deadline:
            raise BudgetExhausted('Report API request budget exceeded')
        if not path.startswith('/api/') or '..' in path or '://' in path:
            raise ValueError('Invalid report API path')
        remaining = MAX_API_TRANSFER - self.bytes
        if remaining <= 0:
            raise BudgetExhausted('Report API response budget exceeded')
        request = urllib.request.Request(HOST + path, headers={
            'User-Agent': 'woodpecker-report-collector/1', 'Accept': 'application/json'})
        with self.opener.open(request, timeout=30) as response:
            if response.headers.get_content_type() != 'application/json':
                raise ValueError('Report API returned non-JSON content')
            raw = response.read(min(MAX_API_RESPONSE, remaining) + 1)
        self.bytes += len(raw)
        if self.bytes > MAX_API_TRANSFER:
            raise BudgetExhausted('Report API response budget exceeded')
        if len(raw) > MAX_API_RESPONSE:
            raise OversizedResponse('Single report API response exceeds limit')
        return json.loads(raw)


def collect(repo, output, state, client=None, now=None, output_budget=None, labels=None):
    if labels is not None:
        if (not isinstance(labels, (list, tuple, set)) or not 0 < len(labels) <= 64
                or any(not isinstance(label, str) or not LABEL.fullmatch(label) for label in labels)):
            raise ValueError('Invalid selected workflow labels')
        labels = sorted(set(labels))
    client = client or Client()
    output_budget = output_budget if output_budget is not None else {"bytes": 0, "files": 0}
    now = now or dt.datetime.now(dt.timezone.utc)
    forge, full_name = REPOS[repo]
    metadata = client.get(f'/api/repos/{repo}')
    if (metadata.get('id'), metadata.get('forge_id'), metadata.get('full_name'), metadata.get('visibility')) != (
            repo, forge, full_name, 'public'):
        raise ValueError('Repository allowlist/visibility mismatch')
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    initial = {'processed': [], 'page': 1}
    if labels is not None:
        initial['labels'] = labels
    checkpoint = state.get(str(repo), initial)
    if (not isinstance(checkpoint, dict) or set(checkpoint) != set(initial)
            or (labels is not None and checkpoint.get('labels') != labels)
            or not isinstance(checkpoint['processed'], list) or not integer(checkpoint['page'])):
        raise ValueError('Invalid collection checkpoint')
    collected_order = checkpoint['processed'][:]
    processed = set(collected_order)
    page = checkpoint['page']
    def save(next_page):
        state[str(repo)] = {'processed': collected_order[-5000:], 'page': next_page}
        if labels is not None:
            state[str(repo)]['labels'] = labels
    if len(processed) > 5000 or any(not isinstance(k, str) or not re.fullmatch(r'\d+:[a-f0-9]{40}', k) for k in processed):
        raise ValueError('Invalid collection state')
    records = []
    cutoff = int((now - dt.timedelta(days=14)).timestamp())
    for _ in range(10):
        pipelines = client.get(f'/api/repos/{repo}/pipelines?page={page}&perPage=50')
        if not isinstance(pipelines, list) or len(pipelines) > 50:
            raise ValueError('Invalid pipeline list')
        if not pipelines:
            page = 1
            break
        for summary in pipelines:
            number, revision = summary.get('number'), summary.get('commit')
            if not integer(number) or not isinstance(revision, str) or not SHA.fullmatch(revision):
                raise ValueError('Invalid pipeline identity')
            created = summary.get('created')
            if not integer(created):
                raise ValueError('Invalid pipeline timestamp')
            key = f'{number}:{revision}'
            finished = summary.get('finished')
            if not isinstance(finished, int) or isinstance(finished, bool):
                raise ValueError('Invalid pipeline completion timestamp')
            # Let public logs settle before committing collection state.
            if finished < cutoff or finished > int(now.timestamp()) - 120 or key in processed:
                continue
            if len(records) >= MAX_PIPELINES:
                save(page)
                return records
            detail = client.get(f'/api/repos/{repo}/pipelines/{number}')
            if detail.get('number') != number or detail.get('commit') != revision or detail.get('finished') != finished or detail.get('status') not in {'success', 'failure', 'error', 'killed', 'canceled', 'declined', 'skipped'}:
                raise ValueError('Pipeline changed during collection')
            budget_start = output_budget.copy()
            try:
                with tempfile.TemporaryDirectory(prefix='native-reports-') as scratch:
                    directory = Path(scratch)
                    record = {'repo': repo, 'forge': forge, 'pipeline': number, 'revision': revision,
                              'status': detail.get('status'), 'event': detail.get('event'), 'ref': detail.get('ref'),
                              'workflows': [], 'complete': bool(detail.get('workflows'))}
                    workflows = detail.get('workflows')
                    if not isinstance(workflows, list) or len(workflows) > 64:
                        raise ValueError('Invalid workflow inventory')
                    if labels is not None:
                        if any(not isinstance(w, dict) or not isinstance(w.get('name'), str)
                               or not LABEL.fullmatch(w['name']) for w in workflows):
                            raise ValueError('Invalid workflow identity')
                        workflows = [w for w in workflows if w['name'] in labels]
                        record['complete'] = bool(workflows)
                        record['selected_labels'] = labels
                    pipeline_bytes = getattr(client, 'bytes', 0)
                    oversized = sum(len(w.get('children', [])) for w in workflows) > 192
                    if oversized:
                        record['complete'] = False
                        record['quarantine'] = 'pipeline step budget exceeded'
                    for workflow in workflows:
                        label = workflow.get('name')
                        if not isinstance(label, str) or not LABEL.fullmatch(label):
                            raise ValueError('Invalid workflow identity')
                        children = workflow.get('children')
                        if not isinstance(children, list) or len(children) > 64:
                            raise ValueError('Invalid step inventory')
                        found = False
                        for step in children:
                            step_id = step.get('id')
                            if not integer(step_id):
                                raise ValueError('Invalid step identity')
                            if oversized or getattr(client, 'bytes', 0) - pipeline_bytes >= 64 * 1024 * 1024:
                                record['complete'] = False
                                record['quarantine'] = 'pipeline log budget exceeded'
                                continue
                            try:
                                logs = client.get(f'/api/repos/{repo}/logs/{number}/{step_id}')
                            except OversizedResponse:
                                oversized = True
                                record['complete'] = False
                                record['quarantine'] = 'single log response exceeds limit'
                                continue
                            if logs is None:
                                logs = []  # Go's nil log slice for a skipped step.
                            if not isinstance(logs, list) or len(logs) > 100000:
                                raise ValueError('Invalid log schema')
                            lines, positions = [], set()
                            for entry in sorted(logs, key=lambda e: e.get('line', -1)):
                                position = entry.get('line')
                                if (entry.get('step_id') != step_id or not isinstance(position, int)
                                        or isinstance(position, bool) or position in positions or (entry.get('data') is not None and not isinstance(entry.get('data'), str))):
                                    raise ValueError('Log source/order mismatch')
                                positions.add(position)
                                if entry.get('data') is None:
                                    continue  # Go's nil []byte encodes an empty log line as JSON null.
                                raw = base64.b64decode(entry['data'], validate=True)
                                # Ignore ordinary log data; it is never printed or executed.
                                for line in raw.decode('utf-8', errors='replace').splitlines():
                                    if line.startswith(PREFIX):
                                        lines.append(line)
                            try:
                                files = unpack(lines, identity(repo, number, revision, label))
                            except (ValueError, KeyError, TypeError, AttributeError, binascii.Error, zlib.error):
                                record['complete'] = False
                                record.setdefault('invalid_packets', []).append({'workflow': label, 'step': step_id})
                                continue
                            if files is None:
                                continue
                            if found:
                                raise ValueError('Multiple report packets for one workflow')
                            found = True
                            size = sum(len(data) for data in files.values())
                            if output_budget['bytes'] + size > MAX_OUTPUT_BYTES or output_budget['files'] + len(files) > MAX_OUTPUT_FILES:
                                if (output_budget['bytes'] - budget_start['bytes'] + size <= MAX_OUTPUT_BYTES
                                        and output_budget['files'] - budget_start['files'] + len(files) <= MAX_OUTPUT_FILES):
                                    raise BudgetExhausted('Decoded output batch boundary')
                                record['complete'] = False
                                record['quarantine'] = 'decoded output budget exceeded'
                                continue
                            output_budget['bytes'] += size
                            output_budget['files'] += len(files)
                            for name, data in files.items():
                                target = directory / label / name
                                target.parent.mkdir(parents=True, exist_ok=True)
                                with target.open('xb') as stream:
                                    stream.write(data)
                            record['workflows'].append({'name': label, 'step': step_id,
                                'status': workflow.get('state'),
                                'files': {name: sha(data) for name, data in files.items()}})
                        if not found:
                            record['complete'] = False
                    (directory / 'native-report-index.json').write_text(json.dumps(record, indent=2) + '\n')
                    target = output / f'repo-{repo}' / f'{number}-{revision}'
                    target.parent.mkdir(parents=True, exist_ok=True)
                    # Staging and output may be on different filesystems.
                    shutil.copytree(directory, target)
            except BudgetExhausted:
                output_budget.update(budget_start)
                save(page)
                return records
            records.append(record)
            # Metadata-only legacy/canceled runs remain explicit. Successful upload
            # of this output is required before the caller persists this state.
            processed.add(key)
            collected_order.append(key)
            save(page)
            if len(records) >= MAX_PIPELINES:
                save(page)
                return records
        if len(pipelines) < 50:
            page = 1
            break
        page += 1
    save(page)
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    producer = actions.add_parser('pack')
    producer.add_argument('root', type=Path)
    producer.add_argument('--repo', type=int, choices=REPOS, required=True)
    producer.add_argument('--pipeline', type=int, required=True)
    producer.add_argument('--revision', required=True)
    producer.add_argument('--label', required=True)
    collector = actions.add_parser('collect')
    collector.add_argument('--repo', type=int, choices=REPOS, action='append', required=True)
    collector.add_argument('--output', type=Path, required=True)
    collector.add_argument('--state', type=Path, required=True)
    collector.add_argument('--next-state', type=Path, required=True)
    collector.add_argument('--label', action='append', help='Select workflows; uses a separately bound checkpoint')
    args = parser.parse_args()
    try:
        if args.action == 'pack':
            for line in pack(args.root, args.repo, args.pipeline, args.revision, args.label):
                print(line)
        else:
            state = json.loads(args.state.read_text()) if args.state.exists() else {}
            if not isinstance(state, dict) or set(state) - {str(k) for k in REPOS}:
                raise ValueError('Invalid collection state')
            client, records = Client(), []
            output_budget = {"bytes": 0, "files": 0}
            for repo in args.repo:
                try:
                    records.extend(collect(repo, args.output, state, client, output_budget=output_budget, labels=args.label))
                except BudgetExhausted:
                    break
            (args.output / 'collection-summary.json').write_text(json.dumps({'records': records}, indent=2) + '\n')
            args.next_state.write_text(json.dumps(state, indent=2) + '\n')
            print(json.dumps({'collected': len(records), 'complete': sum(r['complete'] for r in records)}))
    except (OSError, ValueError, KeyError, TypeError, binascii.Error, zlib.error) as error:
        print(f'native-reports: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

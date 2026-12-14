#!/usr/bin/env python3
"""Run one CI command with bounded lifetime, output and owned descendants."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

import native_process

MAX_LOG = 8 * 1024 * 1024


def run(command, timeout, log):
    group = native_process.ProcessGroup()
    started = time.monotonic()
    limited = False
    with log.open('wb') as stream:
        try:
            process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT, **group.options)
        except BaseException:
            if group.job:
                group.job.close()
            raise
        try:
            group.attach(process)
            while process.poll() is None:
                if time.monotonic() - started > timeout or log.stat().st_size > MAX_LOG:
                    limited = True
                    break
                try:
                    process.wait(timeout=0.25)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            limited = group.close(process) or limited
    if log.stat().st_size > MAX_LOG:
        limited = True
        with log.open('r+b') as stream:
            stream.truncate(MAX_LOG)
    status = 124 if limited else process.returncode
    print(json.dumps({'exitCode': status, 'limited': limited, 'durationSeconds': round(time.monotonic() - started, 3)}))
    return status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--name', required=True, choices=['version', 'create', 'analyze'])
    parser.add_argument('--timeout', required=True, type=int)
    parser.add_argument('--logs', required=True, type=Path)
    args = sys.argv[1:]
    separator = args.index('--') if '--' in args else len(args)
    options = parser.parse_args(args[:separator])
    command = args[separator + 1:]
    root = Path(subprocess.check_output(['git', 'rev-parse', '--show-toplevel'], text=True).strip()).resolve()
    if not command or not 0 < options.timeout <= 1800 or not options.logs.resolve().is_relative_to(root):
        raise ValueError('Expected a bounded command and workspace log directory')
    options.logs.mkdir(parents=True, exist_ok=True)
    return run(command, options.timeout, options.logs / (options.name + '.log'))


if __name__ == '__main__':
    raise SystemExit(main())

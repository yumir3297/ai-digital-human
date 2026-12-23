#!/usr/bin/env python3
"""Copy a finalized experiment batch to a private, local evidence store."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile


def read_run(source):
    metadata = source / 'run.json'
    if not stat.S_ISREG(metadata.lstat().st_mode):
        raise ValueError('run.json must be a regular file')
    run = json.loads(metadata.read_text(encoding='utf-8'))
    if not isinstance(run, dict):
        raise ValueError('run.json must be an object')
    for key in ('run_id', 'area', 'source_sha', 'runner', 'finished_at', 'status', 'summary', 'limits'):
        if not isinstance(run.get(key), str) or not run[key].strip():
            raise ValueError(f'run.json requires nonempty {key}')
    if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,95}', run['run_id']):
        raise ValueError('Invalid run_id')
    if not re.fullmatch(r'[0-9a-f]{40}', run['source_sha']):
        raise ValueError('source_sha must be the full Git commit ID')
    if run['status'] not in {'passed', 'failed', 'partial', 'blocked'}:
        raise ValueError('Invalid status')
    if type(run.get('exit_code')) is not int and not (
        run.get('exit_code') is None and run['status'] == 'blocked'
    ):
        raise ValueError('exit_code must be an integer, or null for a blocked run')
    if 'exit_code' not in run or (run['status'] == 'passed' and run['exit_code'] != 0):
        raise ValueError('A passing run requires exit_code 0')
    for key in ('environment', 'inputs', 'negative_results'):
        if not isinstance(run.get(key), list):
            raise ValueError(f'run.json requires a list for {key}')
    return run


def inventory(source, copy_to=None):
    files = {}
    for path in sorted(source.rglob('*')):
        relative_path = path.relative_to(source)
        relative = relative_path.as_posix()
        mode = path.lstat().st_mode
        if '.git' in relative_path.parts:
            raise ValueError(f'Git metadata is not a batch artifact: {relative}')
        if stat.S_ISDIR(mode):
            continue
        if not stat.S_ISREG(mode):
            raise ValueError(f'Unsupported artifact: {relative}')
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise ValueError(f'Unsupported artifact: {relative}')
            if copy_to is None:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            else:
                output = copy_to / relative
                output.parent.mkdir(parents=True, exist_ok=True)
                with output.open('wb') as target:
                    shutil.copyfileobj(stream, target)
                with output.open('rb') as target:
                    digest = hashlib.file_digest(target, 'sha256').hexdigest()
            after = path.lstat()
            if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
                after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns
            ):
                raise ValueError(f'Artifact changed during read: {relative}')
        files[relative] = {'sha256': digest, 'bytes': before.st_size}
    return files


def read_snapshot(directory):
    manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
    artifacts = directory / 'artifacts'
    if read_run(artifacts) != manifest['run'] or inventory(artifacts) != manifest['files']:
        raise ValueError(f'Snapshot failed integrity check: {directory.name}')
    if manifest['run']['run_id'] != directory.name:
        raise ValueError(f'Snapshot ID mismatch: {directory.name}')
    return manifest


def archive(source, store):
    if source == store or source in store.parents or store in source.parents:
        raise ValueError('Incoming batch and archive must be in separate directories')
    if not source.is_dir():
        raise ValueError('Incoming batch needs its own directory and regular run.json')
    run = read_run(source)
    destination = store / run['run_id']
    with tempfile.TemporaryDirectory(prefix='.incoming-', dir=store) as temporary:
        staged = Path(temporary) / 'snapshot'
        staged.mkdir()
        files = inventory(source, staged / 'artifacts')
        if files != inventory(source) or run != read_run(staged / 'artifacts'):
            raise ValueError('Batch changed during archiving; close the run and retry')
        manifest = {'schema_version': 1, 'run': run, 'files': files}
        (staged / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        try:
            if not os.path.lexists(destination):
                staged.rename(destination)
                return destination.name
        except OSError:
            if not destination.is_dir() or destination.is_symlink():
                raise
        if destination.is_symlink() or read_snapshot(destination) != manifest:
            raise ValueError('run_id already archived with different contents; use a new revision ID')
    return destination.name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--store', type=Path, required=True, help='existing private directory outside Git')
    actions = parser.add_subparsers(dest='action', required=True)
    add = actions.add_parser('add')
    add.add_argument('source', type=Path, help='closed batch with run.json and original artifacts')
    index = actions.add_parser('index')
    index.add_argument('--area')
    index.add_argument('--status', choices=['passed', 'failed', 'partial', 'blocked'])
    args = parser.parse_args()
    os.umask(0o077)
    store = args.store.resolve()
    try:
        metadata = store.stat()
        if not store.is_dir() or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
            raise ValueError('Archive must be a directory owned by you with mode 0700')
        if any(os.path.lexists(path / '.git') for path in (store, *store.parents)):
            raise ValueError('Archive cannot be inside a Git checkout')
        if args.action == 'add':
            print(archive(args.source.resolve(), store))
            return
        runs = []
        for directory in sorted(store.iterdir()):
            if directory.name.startswith('.'):
                continue
            if directory.is_symlink() or not directory.is_dir():
                raise ValueError(f'Unexpected archive entry: {directory.name}')
            run = read_snapshot(directory)['run']
            if (args.area is None or args.area == run['area']) and (
                args.status is None or args.status == run['status']
            ):
                runs.append(run)
        print(json.dumps(runs, ensure_ascii=False, indent=2))
    except (OSError, KeyError, ValueError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()

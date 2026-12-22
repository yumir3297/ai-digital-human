"""V6 offline checks. Run from the private archive using its private parent as argv[1]."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

root = Path(sys.argv[1]).resolve()
repo = root / 'src'
packs = root / 'packs'
test = root / 'release-verification'
test.mkdir()
lock = test / 'deploy.lock'
backend = test / 'backend.synthetic.json'
apps = ('tourist', 'admin')
sha = (root / 'sha').read_text().strip()


def read_json(p):
    return json.loads(p.read_text())


def manifest(d):
    return read_json(d / 'release.json')


def tree(path):
    return {p.relative_to(path).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(path.rglob('*')) if p.is_file()}


def call(script, flags, rc=0, message=None):
    run = subprocess.run([str(repo / script), *map(str, flags)], cwd=repo, text=True, capture_output=True)
    assert run.returncode == rc, (script, flags, run.returncode, run.stderr)
    if message:
        assert message in run.stderr, run.stderr
    if rc:
        print('reject', rc, run.stderr.strip().splitlines()[-1].replace(str(root), '<PRIVATE>'))
    return run


def switch(action, app, web, operand, message=None):
    return call(f'deploy/scripts/{action}-static.sh', [
        '--app', app, '--web-root', web, '--backend-release', backend, '--lock-file', lock,
        '--release-dir' if action == 'publish' else '--release-id', operand,
    ], 2 if message else 0, message)


def verify(path, source, rewrite_id=False):
    files = tree(path)
    del files['release.json']
    actual, source_meta = manifest(path), manifest(source)
    assert files == actual['files'] == source_meta['files']
    assert actual['source_sha'] == sha and actual['build_mode'] == 'licensed-showcase'
    if rewrite_id:
        assert actual['release_id'].startswith('rollback-')
        actual['release_id'] = source_meta['release_id']
    assert actual == source_meta


backend.write_text(json.dumps({
    'image_digest': 'sha256:' + 'a' * 64, 'source_sha': sha, 'schema_head': 'synthetic',
    'capabilities': sorted({c for a in apps for c in manifest(packs / f'{a}-v6-default')['required_backend_capabilities']}),
}))
for app in apps:
    first, second = [packs / f'{app}-v6-{mode}' for mode in ('default', 'explicit')]
    web = test / app
    clone = test / f'{app}-integrity-fixture'
    source_default = root / 'dist-default' / app
    source_files = tree(source_default)
    packaged_files = manifest(first)['files']
    # A pack may omit the build-only module inventory and add staged notice files.
    assert set(source_files) - set(packaged_files) <= {'.vite/module-inventory.json'}
    assert all(packaged_files[name] == source_files[name] for name in source_files.keys() & packaged_files.keys())
    assert all(name.startswith('licenses/') for name in set(packaged_files) - set(source_files))
    verify(first, first)
    verify(second, second)
    d1, d2 = manifest(first)['files'], manifest(second)['files']
    assert d1.keys() == d2.keys()
    delta = sorted(f for f in d1 if d1[f] != d2[f])
    assert set(delta) <= {'sw.js', 'offline-precache-manifest.json'}
    if app == 'tourist':
        m1, m2 = [read_json(p / 'offline-precache-manifest.json') for p in (first, second)]
        assert all(f.lstrip('/') in d1 for f in m1['urls'])
        for m in (m1, m2):
            del m['generatedAt']
        assert m1 == m2
    print(app, 'default and explicit files=', len(d1), 'hash deltas=', delta)

    shutil.copytree(first, clone)
    (clone / 'extra-note.txt').write_text('synthetic unmanifested')
    switch('publish', app, web, clone, 'unmanifested or missing files')
    (clone / 'extra-note.txt').unlink()
    data = (clone / 'index.html').read_bytes()
    (clone / 'index.html').write_bytes(data + b'\n')
    switch('publish', app, web, clone, 'hash mismatch')
    (clone / 'index.html').unlink()
    switch('publish', app, web, clone, 'missing or hash mismatch')
    shutil.rmtree(clone)

    internal = repo / 'frontend' / 'dist' / app
    internal_manifest = internal / 'internal-manifest.json'
    assert internal_manifest.is_file() and not (internal / '.vite/manifest.json').is_file()
    print(app, 'internal dist files=', sum(p.is_file() for p in internal.rglob('*')),
          'internal model files=', sum(p.is_file() for p in (internal / 'models').rglob('*')))
    switch('publish', app, web, internal, 'invalid release manifest')
    legacy = test / f'{app}-legacy-package'
    shutil.copytree(first, legacy)
    info = manifest(legacy)
    info.pop('build_mode')
    info.pop('showcase_verified')
    info['release_id'] = 'legacy-package'
    (legacy / 'release.json').write_text(json.dumps(info))
    switch('publish', app, web, legacy, 'only a verified licensed-showcase package')
    assert not (web / 'current').exists()

    (web / 'current').mkdir(parents=True)
    (web / 'current/old-note.txt').write_text('synthetic legacy current')
    tree_before = tree(web)
    switch('publish', app, web, first, 'legacy current directory')
    switch('rollback', app, web, 'legacy-package', 'legacy current directory')
    assert tree(web) == tree_before and not (web / 'current').is_symlink()
    (web / 'current').rename(test / f'{app}-isolated-old-current')
    (web / 'current').write_text('synthetic old regular file')
    switch('publish', app, web, first, 'legacy current directory')
    assert (web / 'current').read_text() == 'synthetic old regular file'
    (web / 'current').unlink()
    shutil.copytree(legacy, web / 'releases/legacy-package')
    (web / 'current').symlink_to('releases/legacy-package')
    switch('publish', app, web, first, 'only a verified licensed-showcase package')
    assert os.readlink(web / 'current') == 'releases/legacy-package'
    (web / 'current').unlink()

    switch('publish', app, web, first)
    verify(web / 'current', first)
    switch('publish', app, web, second)
    verify(web / 'current', second)
    verify(web / 'previous', first)
    switch('rollback', app, web, 'legacy-package', 'only a verified licensed-showcase package')
    original = web / 'releases' / manifest(first)['release_id']
    (original / 'extra-note.txt').write_text('synthetic unmanifested')
    switch('rollback', app, web, original.name, 'unmanifested or missing files')
    verify(web / 'current', second)
    (original / 'extra-note.txt').unlink()
    previous = os.readlink(web / 'previous')
    (original / 'assets/release.json').write_text('{}\n')
    switch('rollback', app, web, original.name, 'unmanifested or missing files')
    verify(web / 'current', second)
    assert os.readlink(web / 'previous') == previous
    (original / 'assets/release.json').unlink()
    switch('rollback', app, web, original.name)
    verify(web / 'current', first, rewrite_id=True)
    verify(web / 'previous', second)
    print(app, 'publish x2 + rollback: manifest/path/hash equality, previous and old current preserved: PASS')

    # An unexpected nested metadata file should be treated like any other extra file.
    shutil.copytree(first, clone)
    nested = clone / 'assets' / 'release.json'
    nested.write_text('{}\n')
    info = manifest(clone)
    info['release_id'] = f'{app}-nested-metadata-probe'
    (clone / 'release.json').write_text(json.dumps(info))
    switch('publish', app, web, clone, 'unmanifested or missing files')
    verify(web / 'current', first, rewrite_id=True)
    verify(web / 'previous', second)
    print(app, 'unlisted assets/release.json rejected by publish and rollback: PASS')

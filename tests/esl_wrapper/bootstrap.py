#!/usr/bin/env python3
"""Download pinned public header dependencies into ignored artifacts only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path, PurePosixPath
import tarfile
import urllib.request

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def fetch(name, spec, record):
    cache = REPO / 'artifacts/esl_wrapper/deps'
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / (name + '-' + spec['version'] + '.tar')
    if not spec['sha256'] and not record:
        raise RuntimeError('Missing pinned digest: ' + name)
    if not archive.exists():
        print('Downloading ' + name + ' ' + spec['version'], flush=True)
        request = urllib.request.Request(spec['url'], headers={'User-Agent': 'esl-wrapper-bootstrap'})
        temporary = archive.with_suffix('.partial')
        with urllib.request.urlopen(request, timeout=180) as response, temporary.open('wb') as out:
            while True:
                block = response.read(1024 * 1024)
                if not block:
                    break
                out.write(block)
        temporary.rename(archive)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if spec['sha256'] and digest != spec['sha256']:
        raise RuntimeError('Archive SHA-256 mismatch: ' + name)
    destination = cache / name
    marker = destination / '.source_sha256'
    if not marker.exists():
        destination.mkdir(exist_ok=True)
        with tarfile.open(archive) as tar:
            for entry in tar:
                path = PurePosixPath(entry.name)
                if path.is_absolute() or '..' in path.parts:
                    raise RuntimeError('Unsafe archive member')
                parts = path.parts[1:]
                if not parts or not entry.isfile():
                    continue
                keep = parts[0] in ('boost', 'include', 'toml', 'toml.hpp', 'LICENSE', 'LICENSE_1_0.txt')
                if not keep:
                    continue
                target = destination.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(entry) as source, target.open('wb') as output:
                    output.write(source.read())
        marker.write_text(digest + '\n')
    elif marker.read_text().strip() != digest:
        raise RuntimeError('Extracted dependency version mismatch: ' + name)
    print('Ready: ' + name + ' ' + digest, flush=True)
    return name, digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--record-hashes', action='store_true', help='Initial maintainer-only pinning of missing digests')
    args = parser.parse_args()
    lock_path = HERE / 'dependencies.json'
    lock = json.loads(lock_path.read_text())
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(fetch, name, spec, args.record_hashes) for name, spec in lock.items()]
        for future in futures:
            name, digest = future.result()
            lock[name]['sha256'] = digest
    if args.record_hashes:
        lock_path.write_text(json.dumps(lock, indent=2) + '\n')


if __name__ == '__main__':
    main()

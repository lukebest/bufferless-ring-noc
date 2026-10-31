#!/usr/bin/env python3
"""Build unchanged ESL sources with an external transport testbench and run bounded cases."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
from prepare_boost import prepare

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ARTIFACTS = REPO / 'artifacts/esl_wrapper'
CASES = ('S0', 'S1', 'S2', 'S3', 'S4', 'S5_off', 'S5_on')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_originals():
    manifest = json.loads((REPO / 'provenance/esl-2026-09-15.json').read_text())
    hashes = {item['path']: sha(REPO / item['path']) for item in manifest['files']}
    patched = {}
    for name in ('provenance/esl-2026-09-22-tagext.json', 'provenance/esl-2026-10-20-innerswitch.json', 'provenance/esl-2026-10-20-endpoint.json', 'provenance/esl-2026-10-21-routehint.json'):
        patch_path = REPO / name
        if patch_path.exists():
            patch = json.loads(patch_path.read_text())
            patched.update({item['path']: item['sha256'] for item in patch['files']})
    bad = []
    for item in manifest['files']:
        got = hashes[item['path']]
        if item['path'] in patched:
            if got != patched[item['path']]:
                bad.append(item['path'] + ' tagext')
        elif got != item['sha256']:
            bad.append(item['path'])
    if bad:
        raise RuntimeError('Original source differs from ZIP baseline: ' + ', '.join(bad))
    return hashes


def bounded(command, cwd, log_path, timeout=120, env=None):
    with log_path.open('w') as log:
        process = subprocess.Popen(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                   env=env, start_new_session=True)
        try:
            return process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            log.write('\nWrapper wall-clock timeout.\n')
            return 124


def build(sanitize, jobs, original_boost=False):
    originals = verify_originals()
    lock = json.loads((HERE / 'dependencies.json').read_text())
    for name, entry in lock.items():
        marker = ARTIFACTS / 'deps' / name / '.source_sha256'
        if not marker.exists() or marker.read_text().strip() != entry['sha256']:
            raise RuntimeError('Dependency missing/mismatched; run python3 tests/esl_wrapper/bootstrap.py: ' + name)
    compiler = shutil.which('clang++')
    if not compiler:
        raise RuntimeError('clang++ is required by the current sanitizer build profile')
    version = subprocess.check_output([compiler, '--version'], text=True).strip()
    overlay, boost_profile = prepare()
    if original_boost:
        boost_profile = {'mode': 'original-1.60.0', 'original_dependency_unchanged': True}
    flags = ['-std=c++17', '-O1', '-g', '-fno-omit-frame-pointer', '-ferror-limit=8',
             '-Wno-deprecated-declarations', '-Wno-reorder', '-DFMT_HEADER_ONLY=1',
             '-D_LIBCPP_ENABLE_CXX17_REMOVED_UNARY_BINARY_FUNCTION',
             '-DOSCI', '-DRING_PERF', '-DRING_DEBUG', '-DCONNECT_KISDON_TILE=0',
             '-DENHANCE_RING_1=0', '-DENHANCE_RING_2=0',
             '-I' + str(HERE / 'compat'), '-I' + str(REPO / 'include')]
    if not original_boost:
        flags += ['-isystem', str(overlay)]
    flags += [
             '-isystem', str(ARTIFACTS / 'deps/boost'),
             '-isystem', str(ARTIFACTS / 'deps/spdlog/include'),
             '-isystem', str(ARTIFACTS / 'deps/toml11'),
             '-include', str(HERE / 'compat/prelude.h')]
    if sanitize:
        flags += ['-fsanitize=address,undefined', '-fno-sanitize-recover=all']
    wrapper_hashes = {str(p.relative_to(REPO)): sha(p) for p in sorted(HERE.rglob('*'))
                      if p.is_file() and '__pycache__' not in p.parts}
    compiled_wrapper_hashes = {name: digest for name, digest in wrapper_hashes.items()
                               if Path(name).suffix in ('.cpp', '.h', '.hpp', '.h++')}
    signature = hashlib.sha256(json.dumps([originals, compiled_wrapper_hashes, lock, boost_profile, version, flags], sort_keys=True).encode()).hexdigest()
    build_dir = ARTIFACTS / 'build' / signature[:16]
    build_dir.mkdir(parents=True, exist_ok=True)
    executable = build_dir / 'esl_wrapper'
    sources = sorted((REPO / 'src').glob('*.cpp')) + [HERE / 'harness.cpp']
    commands = []
    for source in sources:
        obj = build_dir / (source.stem + '.o')
        commands.append((source, obj, [compiler] + flags + ['-c', str(source), '-o', str(obj)]))
    def compile_one(item):
        source, obj, command = item
        if obj.exists():
            return source.name, 0
        log = build_dir / (source.stem + '.compile.log')
        code = bounded(command, REPO, log, timeout=180)
        print(('Built ' if code == 0 else 'FAILED ') + source.name, flush=True)
        return source.name, code
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(compile_one, commands))
    record = {'compiler': compiler, 'compiler_version': version, 'flags': flags,
              'source_hashes': originals, 'wrapper_hashes': wrapper_hashes, 'dependencies': lock,
              'boost_profile': boost_profile,
              'signature': signature, 'original_translation_units': len(sources) - 1,
              'compile_results': dict(results), 'compile_commands': [item[2] for item in commands]}
    (build_dir / 'build.json').write_text(json.dumps(record, indent=2) + '\n')
    failures = [name for name, code in results if code]
    if failures:
        raise RuntimeError('Compilation failed: ' + ', '.join(failures) + '; logs: ' + str(build_dir))
    if not executable.exists():
        command = [compiler] + flags + [str(item[1]) for item in commands] + ['-o', str(executable)]
        if bounded(command, REPO, build_dir / 'link.log', timeout=120):
            raise RuntimeError('Link failed: ' + str(build_dir / 'link.log'))
    contract_source = HERE / 'runtime_contract.cpp'
    if not contract_source.exists():
        raise RuntimeError('Missing independent runtime_contract.cpp')
    contract = build_dir / 'runtime_contract'
    if not contract.exists():
        command = [compiler] + flags + [str(contract_source), '-o', str(contract)]
        if bounded(command, REPO, build_dir / 'contract.compile.log', timeout=120):
            raise RuntimeError('Runtime contract compilation failed: ' + str(build_dir))
    dependency_contract = build_dir / 'dependency_contract'
    if not dependency_contract.exists():
        command = [compiler] + flags + [str(HERE / 'dependency_contract.cpp'), '-o', str(dependency_contract)]
        if bounded(command, REPO, build_dir / 'dependency-contract.compile.log', timeout=120):
            raise RuntimeError('Dependency contract compilation failed: ' + str(build_dir))
    verify_originals()
    if any(sha(REPO / name) != digest for name, digest in compiled_wrapper_hashes.items()):
        raise RuntimeError('Wrapper inputs changed during compilation; rerun with stable inputs')
    record['executable_sha256'] = sha(executable)
    record['runtime_contract_sha256'] = sha(contract)
    record['dependency_contract_sha256'] = sha(dependency_contract)
    (build_dir / 'build.json').write_text(json.dumps(record, indent=2) + '\n')
    return executable, contract, dependency_contract, build_dir


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-only', action='store_true')
    parser.add_argument('--cases', nargs='+', choices=CASES, default=list(CASES))
    parser.add_argument('--output', type=Path)
    parser.add_argument('--jobs', type=int, default=2)
    parser.add_argument('--no-sanitize', action='store_true', help='Separate diagnostic profile; sanitizer checks are default')
    parser.add_argument('--initialization', choices=('raw', 'explicit'), default='raw',
                        help='explicit sets only NI.m_injectFailByFc=false after connection; raw preserves original object initialization')
    parser.add_argument('--original-boost', action='store_true',
                        help='Reproduce old Boost wraparound undefined behavior; dependency contract is expected to fail')
    args = parser.parse_args()
    if args.jobs < 1 or args.jobs > 4:
        parser.error('--jobs must be 1..4')
    executable, contract, dependency_contract, build_dir = build(not args.no_sanitize, args.jobs, args.original_boost)
    env = dict(os.environ)
    env['ASAN_OPTIONS'] = 'detect_leaks=0:halt_on_error=1'
    env['UBSAN_OPTIONS'] = 'halt_on_error=1:print_stacktrace=1'
    code = bounded([str(contract)], REPO, build_dir / 'contract.log', env=env)
    if code:
        raise RuntimeError('Runtime contract checks failed: ' + str(build_dir / 'contract.log'))
    print('Runtime data/credit contract passed.', flush=True)
    code = bounded([str(dependency_contract)], REPO, build_dir / 'dependency-contract.log', env=env)
    if code:
        raise RuntimeError('Dependency contract checks failed: ' + str(build_dir / 'dependency-contract.log'))
    print('Dependency circular-buffer contract passed.', flush=True)
    if args.build_only:
        print('Build ready: ' + str(executable))
        return 0
    now = datetime.datetime.now(datetime.timezone.utc)
    output = (args.output or ARTIFACTS / 'runs' / now.strftime('%Y%m%dT%H%M%S%fZ')).resolve()
    output.mkdir(parents=True, exist_ok=False)
    # Each subprocess reads one captured input tree, never concurrently edited fixtures.
    inputs = output / 'inputs'
    inputs.mkdir()
    input_hashes = {str(p.relative_to(HERE)): sha(p)
                    for folder in ('fixtures', 'stimuli') for p in sorted((HERE / folder).rglob('*')) if p.is_file()}
    for folder in ('fixtures', 'stimuli'):
        shutil.copytree(HERE / folder, inputs / folder)
    if any(sha(HERE / name) != digest or sha(inputs / name) != digest for name, digest in input_hashes.items()):
        raise RuntimeError('Fixture/stimulus changed while snapshotting inputs; rerun with stable inputs')
    (inputs / 'manifest.json').write_text(json.dumps(input_hashes, indent=2) + '\n')
    results = []
    for case in args.cases:
        case_dir = output / case
        case_dir.mkdir()
        command = [str(executable), '--case', case, '--fixtures', str(inputs / 'fixtures'), '--output', str(case_dir),
                   '--initialization', args.initialization]
        code = bounded(command, case_dir, case_dir / 'console.log', timeout=60, env=env)
        result_file = case_dir / 'result.json'
        result = json.loads(result_file.read_text()) if result_file.exists() else None
        passed = code == 0 and result is not None and result.get('status') == 'pass'
        failure = None
        if not passed:
            console = (case_dir / 'console.log').read_text(errors='replace')
            diagnostics = [line for line in console.splitlines()
                           if 'runtime error:' in line or 'ERROR: AddressSanitizer:' in line]
            failure = {'kind': 'sanitizer' if diagnostics else 'timeout' if code == 124 else 'case-or-process-failure',
                       'diagnostic': diagnostics[0] if diagnostics else (result or {}).get('errors', []),
                       'console': case + '/console.log'}
        results.append({'case': case, 'returncode': code, 'passed': passed, 'result': result, 'failure': failure})
        print(case + ': ' + ('PASS' if passed else 'FAIL') + ' (' + str(case_dir) + ')', flush=True)
    original_hashes = verify_originals()
    if any(sha(inputs / name) != digest for name, digest in input_hashes.items()):
        raise RuntimeError('Captured simulation inputs changed during execution')
    summary = {'recorded_at': now.isoformat(), 'status': 'passed' if all(r['passed'] for r in results) else 'failed',
               'scope': 'Unmodified original NoC with external same-die REQ transport adapters; not calibrated production ESL performance',
               'build_record': str(build_dir / 'build.json'), 'source_hashes': original_hashes,
               'original_files_unchanged': True, 'sanitizers': not args.no_sanitize,
               'initialization': args.initialization,
               'invocation': sys.argv,
               'input_manifest': 'inputs/manifest.json', 'input_hashes': input_hashes,
               'leak_check_enabled': False, 'platform': platform.platform(), 'cases': results}
    (output / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    shutil.copyfile(build_dir / 'build.json', output / 'build.json')
    shutil.copyfile(build_dir / 'contract.log', output / 'runtime-contract.log')
    shutil.copyfile(build_dir / 'dependency-contract.log', output / 'dependency-contract.log')
    print('Evidence: ' + str(output), flush=True)
    return 0 if summary['status'] == 'passed' else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)

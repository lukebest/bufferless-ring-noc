#!/usr/bin/env python3
"""Inspect three H/V HalfRing constructors and REQ route tables without sending traffic."""
import argparse
import datetime
import json
import os
from pathlib import Path
import shutil
import sys

import run as transport

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ARTIFACTS = REPO / 'artifacts/esl_wrapper'
CASES = {'1H1V': (1, 1), '2H1V': (2, 1), '2H2V': (2, 2)}
SCOPE = 'Constructor and REQ route-table inspection only; no traffic, work/xfer scheduling, or performance measurement.'


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def inspect_case(name, executable, output, fixture_inputs, env):
    h, v = CASES[name]
    case_dir = output / name
    configs = case_dir / 'ring_cfg'
    configs.mkdir(parents=True)
    ports = case_dir / 'ports.toml'
    ports.write_bytes(fixture_inputs['ports.toml'])
    common = fixture_inputs['base/ring_cfg/Network_parameter_common.csv'].decode()
    if common.count('Topology FullRing') != 1:
        raise RuntimeError('Expected exactly one FullRing topology declaration in the source fixture')
    (configs / 'Network_parameter_common.csv').write_text(common.replace('Topology FullRing', 'Topology HalfRing'))
    for ring in range(h + v):
        (configs / f'Network_parameter{ring}.csv').write_text('\n')
    lines = [f'ring_cnt {h + v}', f'Hring_cnt {h}',
             'sub_channel_cnt req 1 rsp 1 snp 1 dat 1',
             'dmt_swap_tgt01_optimization 0', 'dmt_split_at_ringBridge_optimization 0']
    for row in range(h):
        for col in range(v):
            lines.append(f'ConnectPoint {row} {col + 1} DOWN {h + col} {row + 1} DOWN {ports} {ports}')
    for ring in range(h + v):
        lines.append(f'ConnectDev NORMAL {16 + ring} ' + ' '.join([f'{ring} 0 UP'] * 4) + f' {ports}')
    (case_dir / 'topology.csv').write_text('\n'.join(lines) + '\n')
    inputs = {str(path.relative_to(case_dir)): transport.sha(path)
              for path in [ports, case_dir / 'topology.csv', *sorted(configs.glob('*'))]}
    command = [str(executable), str(case_dir)]
    code = transport.bounded(command, case_dir, case_dir / 'console.log', timeout=60, env=env)
    console = (case_dir / 'console.log').read_text(errors='replace')
    routes = []
    for line in console.splitlines():
        if line.startswith('REQ_ROUTE '):
            _, src, dst, reachable, count = line.split()
            routes.append({'src': int(src), 'dst': int(dst), 'reachable': bool(int(reachable)),
                           'path_count': int(count)})
    diagnostics = [line for line in console.splitlines()
                   if 'runtime error:' in line or 'ERROR: AddressSanitizer:' in line or 'SUMMARY:' in line]
    constructed = 'CONSTRUCTION_SUCCESS' in console
    if name == '2H2V':
        known_oob = any('TMultiRing.cpp:1125:' in line and 'index ' in line and 'out of bounds' in line
                        for line in diagnostics)
        matched = code != 0 and code != 124 and not constructed and known_oob
        expected = 'Constructor fails under UBSan at the fixed V-ring group index in TMultiRing.cpp:1125.'
        status = 'known_constructor_failure' if matched else 'unexpected_observation'
    else:
        pairs = {(row['src'], row['dst']): row for row in routes}
        expected_pairs = {(src, dst) for src in range(16, 16 + h + v) for dst in range(16, 16 + h + v)}
        missing = {(16, 17), (17, 16)} if name == '2H1V' else set()
        matched = (code == 0 and constructed and not diagnostics and len(routes) == len(expected_pairs)
                   and set(pairs) == expected_pairs
                   and all(row['reachable'] == (pair not in missing)
                           and (row['path_count'] > 0) == (pair not in missing)
                           for pair, row in pairs.items()))
        expected = ('Constructor succeeds; all four REQ endpoint pairs are reachable.' if name == '1H1V'
                    else 'Constructor succeeds; the two H endpoints cannot reach each other; other REQ pairs are reachable.')
        status = ('reachable' if not missing else 'known_route_gap') if matched else 'unexpected_observation'
    if any(transport.sha(case_dir / path) != digest for path, digest in inputs.items()):
        raise RuntimeError('Generated probe input changed during execution: ' + name)
    result = {'case': name, 'scope': SCOPE, 'h_rings': h, 'v_rings': v, 'cs_per_ring': 4,
              'topology': 'HalfRing', 'endpoint_type': 'NORMAL', 'command': command,
              'returncode': code, 'timed_out': code == 124, 'construction_success': constructed,
              'status': status, 'expected_observation': expected, 'expectation_matched': matched,
              'req_routes': routes, 'diagnostics': diagnostics, 'input_hashes': inputs,
              'console': 'console.log'}
    save(case_dir / 'result.json', result)
    print(f'{name}: {status} (expectation matched: {matched})', flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cases', nargs='+', choices=tuple(CASES), default=list(CASES))
    parser.add_argument('--jobs', type=int, default=2)
    parser.add_argument('--output', type=Path, help='New output directory inside this repository\'s artifacts/')
    args = parser.parse_args()
    if args.jobs < 1 or args.jobs > 4:
        parser.error('--jobs must be 1..4')
    if len(set(args.cases)) != len(args.cases):
        parser.error('--cases must not contain duplicates')
    now = datetime.datetime.now(datetime.timezone.utc)
    output = (args.output or ARTIFACTS / 'route-runs' / now.strftime('%Y%m%dT%H%M%S%fZ')).resolve()
    if not output.is_relative_to((REPO / 'artifacts').resolve()):
        parser.error('--output must remain inside this repository\'s ignored artifacts/ directory')
    output.mkdir(parents=True, exist_ok=False)
    _, contract, dependency_contract, build_dir = transport.build(sanitize=True, jobs=args.jobs)
    env = dict(os.environ, ASAN_OPTIONS='detect_leaks=0:halt_on_error=1',
               UBSAN_OPTIONS='halt_on_error=1:print_stacktrace=1')
    for name, executable in [('runtime-contract', contract), ('dependency-contract', dependency_contract)]:
        if transport.bounded([str(executable)], output, output / f'{name}.log', env=env):
            raise RuntimeError(f'{name} failed; see {output / (name + ".log")}')
    build = json.loads((build_dir / 'build.json').read_text())
    objects = [build_dir / (path.stem + '.o') for path in sorted((REPO / 'src').glob('*.cpp'))]
    if len(objects) != build['original_translation_units'] or any(not path.is_file() for path in objects):
        raise RuntimeError('Current build does not contain the complete original NoC object set')
    probe_source = HERE / 'route_probe.cpp'
    probe_source_sha = transport.sha(probe_source)
    object_hashes = {str(path.relative_to(REPO)): transport.sha(path) for path in objects}
    executable = output / 'route_probe'
    command = [build['compiler'], *build['flags'], str(probe_source), *map(str, objects), '-o', str(executable)]
    save(output / 'compile-command.json', command)
    if transport.bounded(command, output, output / 'compile.log', timeout=120):
        raise RuntimeError('Route probe compilation failed: ' + str(output / 'compile.log'))
    if transport.sha(probe_source) != probe_source_sha:
        raise RuntimeError('Probe source changed during compilation')
    fixture_inputs = {name: (HERE / 'fixtures' / name).read_bytes()
                      for name in ('ports.toml', 'base/ring_cfg/Network_parameter_common.csv')}
    results = [inspect_case(name, executable, output, fixture_inputs, env) for name in args.cases]
    originals = transport.verify_originals()
    if any(transport.sha(REPO / path) != digest for path, digest in object_hashes.items()):
        raise RuntimeError('NoC objects changed during inspection')
    matched = all(row['expectation_matched'] for row in results)
    limitations = any(row['status'] != 'reachable' for row in results)
    summary = {'recorded_at': now.isoformat(), 'scope': SCOPE, 'execution_status': 'completed',
               'status': 'unexpected_observation' if not matched else 'known_model_limitations' if limitations else 'reachable',
               'all_expectations_matched': matched, 'source_hashes': originals,
               'original_sources_unchanged': True, 'probe_source_sha256': probe_source_sha,
               'probe_executable_sha256': transport.sha(executable), 'object_hashes': object_hashes,
               'build_signature': build['signature'], 'build_record': 'build.json',
               'sanitizers': True, 'leak_check_enabled': False,
               'initialization': 'Original constructor behavior; no NI initial-state override and no ticks.',
               'cases': results}
    save(output / 'summary.json', summary)
    shutil.copyfile(build_dir / 'build.json', output / 'build.json')
    print('Evidence: ' + str(output), flush=True)
    # A reproduced model limitation remains nonzero; matching a known fault is not a mesh pass.
    return 2 if not matched else 1 if limitations else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(2)

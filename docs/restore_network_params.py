#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
restore_network_params.py — inverse of condense_network_params.py.

Restores the 84 files Network_parameter<N>.csv{,_Req,_Snp} (N = 0..27) from
Network_parameter_all.condensed.txt, byte-for-byte.

Run:  python3 restore_network_params.py [output_dir]
Default output_dir: the directory of this script.
"""

import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
IN_NAME = 'Network_parameter_all.condensed.txt'
SUFFIX = {'BASE': '', 'REQ': '_Req', 'SNP': '_Snp'}


def parse(path):
    with open(path, 'rb') as f:
        lines = f.read().decode('latin-1').split('\n')
    b = lines.index('[BEGIN DATA]') + 1
    rings, i, cur = {}, b, None
    while lines[i] != '[END DATA]':
        ln = lines[i]
        if ln.startswith('[RING '):
            cur = int(ln[6:-1])
            rings[cur] = {}
            i += 1
        else:
            tag, cnt = ln[1:-1].split()
            cnt = int(cnt)
            rings[cur][tag] = lines[i + 1:i + 1 + cnt]
            i += 1 + cnt
    return rings


def main():
    out_dir = sys.argv[1] if len(sys.argv) > 1 else BASE_DIR
    os.makedirs(out_dir, exist_ok=True)
    rings = parse(os.path.join(BASE_DIR, IN_NAME))
    assert sorted(rings) == list(range(28)), 'expected rings 0..27'
    n_files = 0
    for n, r in rings.items():
        for tag, suf in SUFFIX.items():
            lines = r['HEADER'] + r[tag] + r['TAIL']
            data = ('\n'.join(lines) + '\n').encode('latin-1')
            with open(os.path.join(out_dir, 'Network_parameter%d.csv%s' % (n, suf)), 'wb') as f:
                f.write(data)
            n_files += 1
    print('restored %d files into %s' % (n_files, out_dir))


if __name__ == '__main__':
    main()

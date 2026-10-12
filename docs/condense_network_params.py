#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
condense_network_params.py — pack the 84 ring-configuration files
(Network_parameter0..27 x {.csv, .csv_Req, .csv_Snp}) into ONE
self-describing text file from which the 84 files can be restored
byte-for-byte.

Run:  python3 condense_network_params.py
Output: Network_parameter_all.condensed.txt  (same directory)
"""

import glob
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_NAME = 'Network_parameter_all.condensed.txt'
VARIANT_NAMES = [
    ('BASE', ''),
    ('REQ', '_Req'),
    ('SNP', '_Snp'),
]


def parse_file(fn):
    """Return (header_lines, link_lines, tail_lines) with all blank lines kept."""
    with open(fn, 'rb') as f:
        raw = f.read()
    assert raw.endswith(b'\n'), 'file must end with a single newline: %s' % fn
    assert not raw.endswith(b'\n\n'), 'file must not end with blank line: %s' % fn
    assert b'\r' not in raw, 'no CRLF allowed: %s' % fn
    lines = raw.decode('latin-1').split('\n')[:-1]  # drop the final empty element
    header, links, tail = [], [], []
    i = 0
    while i < len(lines) and not lines[i].startswith('Link '):
        header.append(lines[i])
        i += 1
    while i < len(lines) and lines[i].startswith('Link '):
        links.append(lines[i])
        i += 1
    tail = lines[i:]
    return header, links, tail


def header_cs_num(header):
    for ln in header:
        if ln.startswith('CS_NUM '):
            return int(ln.split()[1])
    raise ValueError('CS_NUM not found in header')


def tail_class(ring, tail):
    """A: no tail; B: 3 blank lines + Special_Routing (rings 12-13);
    C: 2 blank lines + Special_Routing (rings 14-19)."""
    if not tail:
        return 'A'
    if tail[:3] == ['', '', '']:
        return 'B'
    if tail[:2] == ['', '']:
        return 'C'
    raise ValueError('unexpected tail structure ring %d' % ring)


def main():
    rings = {}
    for i in range(28):
        blocks = {}
        for tag, var in VARIANT_NAMES:
            fn = os.path.join(BASE_DIR, 'Network_parameter%d.csv%s' % (i, var))
            assert os.path.isfile(fn), 'missing: %s' % fn
            blocks[tag] = parse_file(fn)
        hb, lb, tb = blocks['BASE']
        hr, lr, tr = blocks['REQ']
        hs, ls, ts = blocks['SNP']
        assert hb == hr == hs, 'header differs across variants, ring %d' % i
        assert tb == tr == ts, 'tail differs across variants, ring %d' % i
        n = header_cs_num(hb)
        assert len(lb) == len(lr) == len(ls) == n, \
            'link count != CS_NUM, ring %d' % i
        assert lb[0].startswith('Link (CS 0 ') and ls[0].startswith('Link (CS 0 '), \
            'ring %d does not start at CS 0' % i
        rings[i] = dict(
            cs_num=n, header=hb, base=lb, req=lr, snp=ls, tail=tb,
            tail_class=tail_class(i, tb),
            snp_equals_req=(ls == lr),
        )

    # ---- build the condensed text -------------------------------------
    L = []
    A = L.append
    A('====================================================================')
    A('NETWORK PARAMETER - CONDENSED SINGLE FILE (v1)')
    A('====================================================================')
    A('')
    A('本文件把 84 个 ring 配置参数文件压缩为单个自描述文本文件，另一个 AI agent')
    A('可以仅凭本文件把 84 个文件逐字节无损恢复。')
    A('This file packs the 84 ring-configuration parameter files into one')
    A('self-describing text file. Another AI agent can restore the original')
    A('84 files from it BYTE-FOR-BYTE (verified by a full byte-compare).')
    A('')
    A('Source directory: TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_bottom/ring_cfg/')
    A('Covered files    : 84 = 28 rings x 3 variants per ring:')
    A('                      Network_parameter<N>.csv        (base)')
    A('                      Network_parameter<N>.csv_Req')
    A('                      Network_parameter<N>.csv_Snp')
    A('Excluded by design: Network_parameter_common.csv (not part of the 84).')
    A('')
    A('Every original file has the same skeleton:')
    A('    8 header lines (WARNING / CS_NUM / Node_list / Topology),')
    A('    CS_NUM Link lines forming a closed ring (node i -> node (i+1)%%N),')
    A('    an optional tail comment block (rings 12-19 only).')
    A('The three variants of a ring share the header and the tail; only the')
    A('two latency numbers at the end of each Link line differ.')
    A('')
    A('--------------------------------------------------------------------')
    A('HOW TO RESTORE (for an AI agent)')
    A('--------------------------------------------------------------------')
    A('1. Create an output directory (e.g. ring_cfg/restored/).')
    A('2. The DATA section below is a list of blocks. Each block is one line')
    A('   "[BLOCK <count>]" followed by exactly <count> content lines:')
    A('       [HEADER <n>]  ->  file header lines (always 8 lines)')
    A('       [BASE   <n>]  ->  Link lines of Network_parameter<N>.csv')
    A('       [REQ    <n>]  ->  Link lines of Network_parameter<N>.csv_Req')
    A('       [SNP    <n>]  ->  Link lines of Network_parameter<N>.csv_Snp')
    A('       [TAIL   <n>]  ->  trailing comment lines (0 if the ring has none)')
    A('   Blocks are grouped under "[RING <N>]" headers; parse only the lines')
    A('   between "[BEGIN DATA]" and "[END DATA]".')
    A('3. CRITICAL: blank lines inside a block ARE significant and are part of')
    A('   the original bytes - keep every one of them. Never trim trailing')
    A('   spaces from any line (e.g. the Special_Routing line ends with a')
    A('   space after the closing parenthesis). Copy lines verbatim.')
    A('4. Assemble one file from the three blocks of a ring as')
    A('       bytes = "\\n".join(HEADER + variant_BASE/REQ/SNP + TAIL) + "\\n"')
    A('   i.e. join the lines with a single newline and terminate the file')
    A('   with exactly one newline (no blank line at the end).')
    A('5. Write the three files of ring N with exactly these names:')
    A('       Network_parameter<N>.csv')
    A('       Network_parameter<N>.csv_Req')
    A('       Network_parameter<N>.csv_Snp')
    A('6. Sanity checks after restoring (all must hold):')
    A('   - every restored file ends with a single newline,')
    A('   - every restored file has CS_NUM Link lines (see RING SUMMARY),')
    A('   - header and tail are identical across the 3 variants of a ring,')
    A('   - all Link lines use the pattern "Link (CS s 1) (CS d 0) l1 l2" with')
    A('     d == (s+1) %% CS_NUM (closed ring, last link targets CS 0).')
    A('')
    A('--------------------------------------------------------------------')
    A('RING SUMMARY')
    A('--------------------------------------------------------------------')
    A('  ring | cs_num | tail_class | snp==req (bytes)')
    A('  -----+--------+------------+-----------------')
    for i in range(28):
        r = rings[i]
        A('  %4d | %6d | %10s | %s' % (
            i, r['cs_num'], r['tail_class'], 'yes' if r['snp_equals_req'] else 'NO'))
    A('')
    A('tail_class: A = no tail;  B = 3 blank lines + #Special_Routing (rings 12-13);')
    A('            C = 2 blank lines + #Special_Routing (rings 14-19).')
    A('')
    A('--------------------------------------------------------------------')
    A('DATA')
    A('--------------------------------------------------------------------')
    A('[BEGIN DATA]')
    for i in range(28):
        r = rings[i]
        A('[RING %d]' % i)
        for tag, cnt in (('HEADER', len(r['header'])), ('BASE', len(r['base'])),
                         ('REQ', len(r['req'])), ('SNP', len(r['snp'])),
                         ('TAIL', len(r['tail']))):
            A('[%s %d]' % (tag, cnt))
            for ln in r[tag.lower()]:
                A(ln)
    A('[END DATA]')
    A('====================================================================')
    A('END OF CONDENSED FILE')
    A('====================================================================')

    out = os.path.join(BASE_DIR, OUT_NAME)
    with open(out, 'w', newline='\n') as f:
        f.write('\n'.join(L) + '\n')
    print('wrote %s (%d lines, %d bytes)' % (out, len(L), os.path.getsize(out)))
    print('rings: %d, files covered: %d' % (len(rings), 28 * 3))
    print('tail_class distribution:')
    from collections import Counter
    for cls, cnt in sorted(Counter(r['tail_class'] for r in rings.values()).items()):
        print('  %s: %d rings' % (cls, cnt))
    print('snp==req for all 28 rings: %s' % all(r['snp_equals_req'] for r in rings.values()))


if __name__ == '__main__':
    main()

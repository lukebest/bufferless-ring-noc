"""Generate a separately audited, two-line Boost pointer-arithmetic overlay."""
import difflib
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEPS = HERE.parents[1] / 'artifacts/esl_wrapper/deps'
ORIGINAL_SHA256 = '1798a6aec5dadd3b9eeaeec262152ff8ee224b73a83ac73e90877a57fd7d7e86'
PATCHED_SHA256 = 'd4ba62ae12eabac99a4c34542555d7c52629c8b42c7a87f0f5b994919c17c32b'
UPSTREAM = 'https://raw.githubusercontent.com/boostorg/circular_buffer/boost-1.85.0/include/boost/circular_buffer/base.hpp'


def prepare():
    original = DEPS / 'boost/boost/circular_buffer/base.hpp'
    data = original.read_bytes()
    if hashlib.sha256(data).hexdigest() != ORIGINAL_SHA256:
        raise RuntimeError('Boost 1.60 base.hpp differs from audited source')
    if data.count(b'n - capacity()') != 2:
        raise RuntimeError('Unexpected Boost pointer-arithmetic patch sites')
    patched = data.replace(b'n - capacity()', b'n - (m_end - m_buff)')
    if hashlib.sha256(patched).hexdigest() != PATCHED_SHA256:
        raise RuntimeError('Boost overlay differs from audited two-line change')
    overlay = DEPS / 'boost-pointer-safe'
    target = overlay / 'boost/circular_buffer/base.hpp'
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists() or target.read_bytes() != patched:
        target.write_bytes(patched)
    record = {'dependency': 'Boost 1.60.0 circular_buffer', 'mode': 'signed-pointer-offset-overlay',
              'upstream_reference': UPSTREAM, 'original_sha256': ORIGINAL_SHA256,
              'overlay_sha256': PATCHED_SHA256, 'replacement_count': 2,
              'original_dependency_unchanged': True,
              'reason': 'Preserve signed difference_type for valid circular-buffer wraparound; no capacity or model changes.'}
    (overlay / 'provenance.json').write_text(json.dumps(record, indent=2) + '\n')
    (overlay / 'change.patch').write_text(''.join(difflib.unified_diff(
        data.decode().splitlines(True), patched.decode().splitlines(True),
        fromfile='boost-1.60.0/boost/circular_buffer/base.hpp',
        tofile='boost-pointer-safe/boost/circular_buffer/base.hpp')))
    return overlay, record


if __name__ == '__main__':
    print(prepare()[0])

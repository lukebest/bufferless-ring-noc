#!/usr/bin/env python3
"""Area of the hybrid arbiter relative to the doc's packet storage.

Technology numbers are assumptions, kept as parameters:
  7nm-class library, 0.5 um^2 per gate-equivalent, 1.5 GE per SRAM bit,
  8 GE per arithmetic/compare cell. They are not from the handoff doc.
"""
import argparse
import json
from pathlib import Path

# Handoff doc section 9: DATA plane fixed packet entries, 64 B = 512 bits.
PACKET_ENTRIES = 4604
PACKET_BITS = 512
BASE_BITS = PACKET_ENTRIES * PACKET_BITS

CORES = 48
RINGS = 14
ROWS = 6
COLS = 8
CROSSINGS = ROWS * COLS
PLANES = 2  # REQ + DATA

# i-tag: one age counter and one owner id per source FIFO (4 taps x 48 AIC x 2 planes)
ITAG_FIFOS = CORES * 4 * PLANES
ITAG_BITS = ITAG_FIFOS * (16 + 8)  # age + owner

# e-tag: reservation state per ejector input. InnerSwitch has 2 inputs x 2 sides,
# plus the AIC receive side. Count the switch inputs and the 48 AIC NIs per plane.
ETAG_PORTS = (CROSSINGS * 2 * 2 + CORES) * PLANES
ETAG_BITS = ETAG_PORTS * (8 + 16)  # slot count + timestamp

# Hybrid adds turn-reservation credits and the central table.
TOKEN_BITS = CORES * RINGS * 8 * PLANES
CREDIT_BITS = CROSSINGS * 8 * PLANES
DEMAND_BITS = CORES * RINGS * 8  # one arbiter view, shared registration
ALLOC_GE = CORES * COLS * 8      # comparator cells in the max-min loop
SIDEBAND_WIRES = (CORES * RINGS + CROSSINGS) * PLANES  # one wire each, counted as GE not bits

GE_PER_BIT = 1.5
UM2_PER_GE = 0.5


def report():
    base_ge = BASE_BITS * GE_PER_BIT
    dist_bits = ITAG_BITS + ETAG_BITS
    hybrid_bits = dist_bits + TOKEN_BITS + CREDIT_BITS + DEMAND_BITS
    hybrid_ge = hybrid_bits * GE_PER_BIT + ALLOC_GE + SIDEBAND_WIRES
    dist_ge = dist_bits * GE_PER_BIT
    return {
        "assumptions": {
            "ge_per_bit": GE_PER_BIT,
            "um2_per_ge": UM2_PER_GE,
            "packet_entries_per_plane": PACKET_ENTRIES,
            "packet_bits": PACKET_BITS,
        },
        "baseline_storage_bits": BASE_BITS,
        "baseline_ge": base_ge,
        "baseline_mm2": base_ge * UM2_PER_GE / 1e6,
        "distributed": {
            "bits": dist_bits,
            "ge": dist_ge,
            "mm2": dist_ge * UM2_PER_GE / 1e6,
            "fraction_of_storage": dist_bits / BASE_BITS,
        },
        "hybrid": {
            "bits": hybrid_bits,
            "ge": hybrid_ge,
            "mm2": hybrid_ge * UM2_PER_GE / 1e6,
            "fraction_of_storage": hybrid_bits / BASE_BITS,
            "extra_bits_over_distributed": hybrid_bits - dist_bits,
            "extra_fraction": (hybrid_bits - dist_bits) / BASE_BITS,
        },
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    data = report()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n")
    h = data["hybrid"]
    d = data["distributed"]
    print(f"distributed {d['fraction_of_storage']*100:.3f}% of packet storage, {d['mm2']:.4f} mm2")
    print(f"hybrid extra {h['extra_fraction']*100:.3f}% of packet storage, total {h['mm2']:.4f} mm2")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Verify the NoC SimCity layout without running the simulator.

Prints per-die CS counts, the per-top-die transform and TSV offsets, the top-die plate
overlap check and the ring-path self-checks. Optionally asserts that recorded
viz_topology.json files match the drawings (the same assertions viz_export.py runs).

  python3 tests/soc_sim/viz_layout_check.py [--topology out/viz_demos/hotspot/C/out/viz_topology.json ...]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import viz_layout as L  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bottom-svg", type=Path, default=None)
    ap.add_argument("--top-svg", type=Path, default=None)
    ap.add_argument("--topology", type=Path, action="append", default=None,
                    help="viz_topology.json to validate against the drawings (default: every out/viz_demos/*/C recording)")
    args = ap.parse_args()
    ok = True
    try:
        lay = L.Layout(args.bottom_svg, args.top_svg)
    except L.LayoutError as err:
        print("FAIL layout: %s" % err)
        return 1
    b, t = lay.bottom, lay.top
    print("sources:", ", ".join(L.rel(p) for p in lay.paths.values()))
    print("bottom figure: extent px %s -> %.2f x %.2f world (S_B=%g); bottom 7 at x=%.2f" % (
        tuple(round(v, 1) for v in b.ext), lay.fig_w, lay.fig_h, L.S_B, lay.bottom_x[7]))

    print("\n== CS per die ==")
    print("bottom die (0 and 7, same drawing): %d rings, %d CS, %d RBRG, %d devices" % (
        len(b.rings), sum(r.n for r in b.rings.values()), len(b.rbrg), len(b.devs)))
    print("top die (1-6, 8-13, same drawing):  %d rings, %d CS (%s), %d AIC/COC, 8 dio links, %d reserved" % (
        len(t.rings), sum(r.n for r in t.rings.values()), "+".join(str(r.n) for r in t.rings.values()), len(t.devs), len(t.reserved)))

    print("\n== top die transforms (world = s * M @ svg_px + t; TSV = |top diamond g - bottom 3DIO midpoint g|) ==")
    print("%4s %6s %-30s %9s %9s %9s %8s %8s %-5s" % ("top", "on", "matrix [a b c d]", "scale", "s_LS", "s_fit", "tsv_mean", "tsv_max", "block"))
    for did, p in sorted(lay.placements.items()):
        e = p.extent_world
        blk = p.block
        inb = e[0] >= blk[0] - 1e-6 and e[1] >= blk[1] - 1e-6 and e[2] <= blk[2] + 1e-6 and e[3] <= blk[3] + 1e-6
        m = tuple(int(v) for v in p.frame.m)
        print("%4d  B%-4d %-30s %9.5f %9.5f %9.5f %8.2f %8.2f %-5s" % (
            did, p.bottom, "%s %s" % (list(m), L.MATRIX_NAMES[m]), p.frame.s, p.s_ls, p.s_fit,
            sum(p.tsv) / len(p.tsv), max(p.tsv), "in" if inb else "OUT"))
    expect = {k: (1, 0, 0, -1) if k < 3 else (-1, 0, 0, 1) for k in range(6)}
    for did, p in lay.placements.items():
        if tuple(int(v) for v in p.frame.m) != expect[p.k]:
            print("NOTE top %d matrix differs from the expected mirror" % did)

    print("\n== plate overlap between top dies ==")
    for bid in sorted(lay.bottom_x):
        ids = [d for d, p in lay.placements.items() if p.bottom == bid]
        bad = lay.plate_overlaps(ids)
        print("bottom %d: %d top plates, overlaps: %s" % (bid, len(ids), bad or "none"))
        ok &= not bad
    bad_all = lay.plate_overlaps()
    print("all 12 top plates: overlaps: %s" % (bad_all or "none"))
    ok &= not bad_all

    print("\n== ring path self-check (cs+via closed, via on racetrack within 1e-6 world, non-self-intersecting) ==")
    for did, label, fig in ((0, "bottom 0", b), (7, "bottom 7", b), (1, "top 1", t), (8, "top 8", t)):
        reps = [lay.ring_path_report(did, rid) for rid in sorted(fig.rings)]
        good = sum(1 for r in reps if r["ok"])
        print("%-9s %2d/%2d rings ok, via pts %d, max via off-track %.2e, max cs off-lane %.2e, self-intersections %d, lane crossings/ring %s" % (
            label, good, len(reps), sum(r["via"] for r in reps), max(r["maxViaOffTrack"] for r in reps),
            max(r["maxCsOffLane"] for r in reps), sum(r["selfIntersections"] for r in reps), sorted({r["crossHops"] for r in reps})))
        ok &= good == len(reps)
    for did in lay.placements:
        for rid in sorted(t.rings):
            ok &= lay.ring_path_report(did, rid)["ok"]

    tops = args.topology
    if tops is None:
        tops = sorted(L.ROOT.glob("out/viz_demos/*/C/out/viz_topology.json"))
    if tops:
        print("\n== simulator topology vs drawings ==")
    for path in tops:
        topo = json.loads(Path(path).read_text())
        try:
            L.validate_topology(lay, topo)
            geo = L.build_geometry(lay, topo)
            print("PASS %s (dies %s; %d devices, %d connects, %d tsv links, %d tsvAnchors)" % (
                path, [d["id"] for d in topo["dies"]], len(geo["devices"]), len(geo["connects"]), len(geo["links"]), len(geo["tsvAnchor"])))
        except L.LayoutError as err:
            print("FAIL %s: %s" % (path, err))
            ok = False
    print("\nRESULT:", "all checks passed" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

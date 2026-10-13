#!/usr/bin/env python3
"""Pack a soc_sim --viz trace into the bundle the visualizer loads.

Reads <stage>/out/viz_topology.json, viz_segments.bin, viz_heat.bin plus
events.csv, cycles.csv and summary.json. Writes NAME.json and NAME.bin.

The 3D layout (schema v2) comes from the two topology drawings in docs/
through viz_layout.py; the exporter fails if they disagree with the simulator.
"""
import argparse
import csv
import json
import math
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import viz_layout  # noqa: E402

SEG = struct.Struct("<5I4H8s")  # 36 bytes
TSV = struct.Struct("<5I4H4s")  # 32 bytes


def load_segments(path):
    blob = path.read_bytes()
    if blob[:8] != b"NOCSEG01":
        raise SystemExit("bad segment magic in " + str(path))
    nseg, ntsv, truncated, rec = struct.unpack_from("<4I", blob, 8)
    if rec != 36:
        raise SystemExit("unexpected segment stride %s" % rec)
    off = 24
    need = off + nseg * 36 + ntsv * 32
    if len(blob) < need:
        raise SystemExit("truncated segment file")
    segs = []
    raw_seg = blob[off:off + nseg * 36]
    for i in range(nseg):
        t0, t1, txn, src, tgt, cs0, cs1, hops, ring, tail = SEG.unpack_from(blob, off + i * 36)
        segs.append({
            "t0": t0, "t1": t1, "txn": txn, "src": src, "tgt": tgt,
            "cs0": cs0, "cs1": cs1, "hops": hops, "ring": ring,
            "die": tail[0], "ch": tail[1], "sub": tail[2], "dir": tail[3], "flags": tail[4],
        })
    off += nseg * 36
    tsvs = []
    raw_tsv = blob[off:off + ntsv * 32]
    for i in range(ntsv):
        t0, t1, txn, src, tgt, sr, sc, dr, dc, tail = TSV.unpack_from(blob, off + i * 32)
        tsvs.append({
            "t0": t0, "t1": t1, "txn": txn, "src": src, "tgt": tgt,
            "src_ring": sr, "src_cs": sc, "dst_ring": dr, "dst_cs": dc,
            "src_die": tail[0], "dst_die": tail[1], "ch": tail[2], "flags": tail[3],
        })
    return segs, tsvs, raw_seg, raw_tsv, bool(truncated)


def load_heat(path):
    blob = path.read_bytes()
    if blob[:8] != b"NOCHEAT1":
        raise SystemExit("bad heat magic in " + str(path))
    buckets, stations, stride, _tick0 = struct.unpack_from("<4I", blob, 8)
    n = buckets * stations
    off = 24
    occ = blob[off:off + n]
    off += n
    fail = blob[off:off + n * 2]
    off += n * 2
    ni = blob[off:off + n]
    off += n
    tag = blob[off:off + n]
    if len(occ) != n or len(fail) != n * 2 or len(ni) != n or len(tag) != n:
        raise SystemExit("heat file is short")
    return buckets, stations, stride, occ, fail, ni, tag


def pack_heat(buckets, stations, stride, occ, fail, ni, tag, max_buckets=400):
    """Keep the whole run, but at most max_buckets frames so a long tail stays small."""
    if buckets > max_buckets:
        step = math.ceil(buckets / max_buckets)
        keep = range(0, buckets, step)

        def take(buf, width):
            out = bytearray()
            for b in keep:
                a = b * stations * width
                out += buf[a:a + stations * width]
            return bytes(out)

        occ, fail, ni, tag = take(occ, 1), take(fail, 2), take(ni, 1), take(tag, 1)
        buckets = len(keep)
        stride *= step
    return buckets, stride, occ + fail + ni + tag


def read_series(path):
    ticks, accepted, live, highway, inject = [], [], [], [], []
    if not path.exists():
        return {"tick": ticks, "accepted": accepted, "live": live, "highway": highway, "injectFail": inject}
    with path.open() as fh:
        for row in csv.DictReader(fh):
            ticks.append(int(row["cycle"]))
            accepted.append(int(row["accepted"]))
            live.append(int(row["live"]))
            highway.append(int(float(row["highway_occ"])))
            inject.append(int(float(row["ni_inject_fail"])))
    return {"tick": ticks, "accepted": accepted, "live": live, "highway": highway, "injectFail": inject}


def read_txns(path, stride):
    acc = {}
    done = {}
    if not path.exists():
        return {"id": [], "srcDie": [], "dstDie": [], "accept": [], "done": [], "lat": []}
    with path.open() as fh:
        for row in csv.DictReader(fh):
            tid = int(row["id"])
            if stride > 1 and tid % stride:
                continue
            if row["event"] == "accepted":
                acc[tid] = row
            elif row["event"] in ("dat", "rsp"):
                done[tid] = int(row["cycle"])
    ids = sorted(acc)
    out = {"id": [], "srcDie": [], "dstDie": [], "accept": [], "done": [], "lat": []}
    for tid in ids:
        row = acc[tid]
        accept = int(row["accepted"] or row["cycle"])
        end = done.get(tid, 0)
        out["id"].append(tid)
        out["srcDie"].append(int(row["src_die"]))
        out["dstDie"].append(int(row["dst_die"]))
        out["accept"].append(accept)
        out["done"].append(end)
        out["lat"].append(end - accept if end else 0)
    return out


def check(segs, topo, txns, summary):
    rings = {}
    for die in topo["dies"]:
        for ring in die["rings"]:
            rings[(die["id"], ring["id"])] = ring
    bad = 0
    for seg in segs:
        ring = rings.get((seg["die"], seg["ring"]))
        if ring is None:
            bad += 1
            continue
        nxt = ring["cc"] if seg["dir"] == 0 else ring["cw"]
        cs = seg["cs0"]
        ok = True
        for _ in range(seg["hops"]):
            if cs >= len(nxt):
                ok = False
                break
            cs = nxt[cs]
        if not ok or cs != seg["cs1"]:
            bad += 1
    if bad:
        raise SystemExit("hop self-check failed for %d / %d segments" % (bad, len(segs)))
    w0 = topo.get("window_start_tick", 0)
    w1 = topo.get("window_end_tick", 0)
    if not w1:
        w1 = 1 << 62
    op = (summary or {}).get("op", "read")
    want_dat = op != "write"
    present = {}
    for seg in segs:
        present.setdefault(seg["txn"], set()).add(seg["ch"])
    checked = 0
    missing = 0
    for i, tid in enumerate(txns["id"]):
        accept = txns["accept"][i]
        end = txns["done"][i]
        if not end or accept < w0 or end > w1:
            continue
        checked += 1
        chans = present.get(tid, set())
        if 0 not in chans or (want_dat and 3 not in chans):
            missing += 1
    if checked and missing == checked:
        raise SystemExit("no in-window transaction has both a Req path and a DAT path (%d checked)" % checked)
    if checked and missing > checked * 0.5:
        raise SystemExit("hop coverage is low: %d / %d in-window transactions lack Req/DAT" % (missing, checked))
    return {"segments_checked": len(segs), "txns_in_window": checked, "txns_missing_path": missing}


def thin(segs, tsvs, raw_seg, raw_tsv, stride):
    if stride <= 1:
        return segs, tsvs, raw_seg, raw_tsv
    keep_seg = [i for i, s in enumerate(segs) if s["txn"] % stride == 0]
    keep_tsv = [i for i, s in enumerate(tsvs) if s["txn"] % stride == 0]
    segs = [segs[i] for i in keep_seg]
    tsvs = [tsvs[i] for i in keep_tsv]
    raw_seg = b"".join(raw_seg[i * 36:(i + 1) * 36] for i in keep_seg)
    raw_tsv = b"".join(raw_tsv[i * 32:(i + 1) * 32] for i in keep_tsv)
    return segs, tsvs, raw_seg, raw_tsv


def export(stage_dir: Path, name: str, out_dir: Path, thin_stride=1,
           bottom_svg=None, top_svg=None, bottom_facts=None, top_facts=None, label=None):
    stage_dir = stage_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    topo_path = stage_dir / "out" / "viz_topology.json"
    if not topo_path.exists():
        raise SystemExit("missing " + str(topo_path) + " (run with --viz)")
    topo = json.loads(topo_path.read_text())
    segs, tsvs, raw_seg, raw_tsv, truncated = load_segments(stage_dir / "out" / "viz_segments.bin")
    recorded = int(topo.get("txn_stride") or 1)
    if thin_stride > recorded:
        segs, tsvs, raw_seg, raw_tsv = thin(segs, tsvs, raw_seg, raw_tsv, thin_stride)
        topo["txn_stride"] = thin_stride
    buckets, stations, bucket_ticks, occ, fail, ni, tag = load_heat(stage_dir / "out" / "viz_heat.bin")
    buckets, bucket_ticks, heat = pack_heat(buckets, stations, bucket_ticks, occ, fail, ni, tag)
    if stations != len(topo.get("stations", [])):
        raise SystemExit("heat station count %d != topology %d" % (stations, len(topo.get("stations", []))))
    summary_path = stage_dir / "summary.json"
    summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}
    txns = read_txns(stage_dir / "out" / "events.csv", int(topo.get("txn_stride") or 1))
    report = check(segs, topo, txns, summary)

    try:
        layout = viz_layout.Layout(bottom_svg, top_svg, bottom_facts, top_facts)
        geo = viz_layout.build_geometry(layout, topo)
    except viz_layout.LayoutError as err:
        raise SystemExit("layout check failed: %s" % err)
    report["layout"] = geo["checkLayout"]

    w0 = topo.get("window_start_tick", 0)
    w1 = topo.get("window_end_tick", 0)
    meta = {
        "name": name,
        "tickNs": topo["tick_ns"],
        "topPeriodNs": topo["top_period_ns"],
        "bottomPeriodNs": topo["bottom_period_ns"],
        "muxPeriodNs": topo["mux_period_ns"],
        "ticks": summary.get("ticks", 0),
        "timeNs": summary.get("g_soc_time", 0),
        "window": [w0, w1 or summary.get("ticks", 0)],
        "windowOpen": not bool(w1),
        "op": summary.get("op", ""),
        "pattern": summary.get("traffic_pattern", ""),
        "flow": summary.get("flow_control", ""),
        "hotspot": summary.get("hotspot_frac", 0),
        "topDies": len([d for d in topo["dies"] if d["type"] == "top"]),
        "txnStride": topo.get("txn_stride", 1),
        "truncated": truncated,
        "accepted": (summary.get("traffic") or {}).get("accepted", 0),
        "done": (summary.get("traffic") or {}).get("done", summary.get("traffic", {}).get("completed_txns", 0) if isinstance(summary.get("traffic"), dict) else 0),
        "schema": 2,
        "layout": geo["layout"],
        "bounds": geo["bounds"],
        "check": report,
    }
    # summary traffic uses different keys; pull the ones dump_artifacts writes.
    traffic = summary.get("traffic") if isinstance(summary.get("traffic"), dict) else {}
    meta["accepted"] = traffic.get("accepted", meta["accepted"])
    meta["done"] = traffic.get("done", traffic.get("completed", meta["done"]))

    bundle = {
        "meta": meta,
        "series": read_series(stage_dir / "out" / "cycles.csv"),
        "dies": geo["dies"],
        "devices": geo["devices"],
        "links": geo["links"],
        "connects": geo["connects"],
        "tags": geo["tags"],
        "tsvAnchor": geo["tsvAnchor"],
        "stations": topo["stations"],
        "txns": txns,
        "bin": {
            "segments": len(segs),
            "tsv": len(tsvs),
            "segStride": 36,
            "tsvStride": 32,
            "segOff": 0,
            "tsvOff": len(raw_seg),
            "heatOff": len(raw_seg) + len(raw_tsv),
            "heatBuckets": buckets,
            "heatStations": stations,
            "bucketTicks": bucket_ticks,
        },
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / (name + ".json")).write_text(json.dumps(bundle))
    (out_dir / (name + ".bin")).write_bytes(raw_seg + raw_tsv + heat)
    index_path = out_dir / "index.json"
    index = {"demos": []}
    if index_path.exists():
        try:
            index = json.loads(index_path.read_text())
        except json.JSONDecodeError:
            index = {"demos": []}
    label = label or "%s · %s · flow %s" % (meta["pattern"] or name, meta["op"] or "trace", meta["flow"] or "?")
    demos = [d for d in index.get("demos", []) if d.get("id") != name]
    demos.append({"id": name, "label": label})
    demos.sort(key=lambda d: d["id"])
    index["demos"] = demos
    index_path.write_text(json.dumps(index, indent=2) + "\n")
    mb = (out_dir / (name + ".bin")).stat().st_size / 1e6
    lay = report["layout"]
    tops = lay["topDies"].values()
    print("wrote %s (%d segments, %d tsv, %.1f MB) check=hops:%d/%d txns:%d/%d layout:rings_ok=%s plate_overlaps=%d tsv_max=%.2f" % (
        out_dir / name, len(segs), len(tsvs), mb, report["segments_checked"], len(segs),
        report["txns_in_window"] - report["txns_missing_path"], report["txns_in_window"],
        lay["ringPaths"]["allOk"], len(lay["plateOverlaps"]), max([t["tsvMax"] for t in tops] or [0.0])))
    if mb > 20:
        print("warning: bundle exceeds the 20 MB target", file=sys.stderr)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage-dir", type=Path, required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--thin-stride", type=int, default=1,
                        help="keep only transactions whose id is a multiple of this")
    parser.add_argument("--bottom-svg", type=Path, default=None,
                        help="bottom die topology drawing (default docs/bottom_die_topology/bottom_die_noc_topology.svg)")
    parser.add_argument("--top-svg", type=Path, default=None,
                        help="top die topology drawing (default docs/top_die_topology/top_die_noc_topology.svg)")
    parser.add_argument("--label", default=None, help="label shown in index.json (default derived from the run)")
    args = parser.parse_args()
    return export(args.stage_dir, args.name, args.out, args.thin_stride, args.bottom_svg, args.top_svg, label=args.label)


if __name__ == "__main__":
    raise SystemExit(main())

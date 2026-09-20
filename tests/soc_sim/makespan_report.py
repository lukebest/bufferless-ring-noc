#!/usr/bin/env python3
"""Build a self-contained HTML makespan report from one or four soc_sim runs."""
import argparse
import base64
import csv
import hashlib
import io
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fig_to_b64(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def load_csv(path: Path):
    if not path.exists():
        return []
    with path.open() as f:
        return list(csv.DictReader(f))


def stage_csv(run: Path, filename: str, stage=None):
    stages = [stage] if stage else ("C", "B", "A")
    for name in stages:
        for path in (run / name / "out" / filename, run / name / filename):
            rows = load_csv(path)
            if rows or path.exists():
                return rows, name
    return [], ""


def load_run(run: Path):
    meta = json.loads((run / "run.json").read_text()) if (run / "run.json").exists() else {}
    assumptions = json.loads((run / "assumptions.json").read_text()) if (run / "assumptions.json").exists() else {}
    progress, stage = stage_csv(run, "group_progress.csv")
    summary, _ = stage_csv(run, "group_summary.csv", stage or None)
    dio, _ = stage_csv(run, "dio_counts.csv", stage or None)
    occ, _ = stage_csv(run, "ring_occ.csv", stage or None)
    ret, _ = stage_csv(run, "return_routes.csv", stage or None)
    cycles, _ = stage_csv(run, "cycles.csv", stage or None)
    stage_sum = {}
    if stage and (run / stage / "summary.json").exists():
        stage_sum = json.loads((run / stage / "summary.json").read_text())
    return {
        "path": run,
        "meta": meta,
        "assumptions": assumptions,
        "progress": progress,
        "summary": summary,
        "dio": dio,
        "occ": occ,
        "return_routes": ret,
        "cycles": cycles,
        "stage": stage,
        "stage_sum": stage_sum,
        "op": meta.get("op") or stage_sum.get("op") or "read",
        "flow": meta.get("flow_control") or stage_sum.get("flow_control") or "off",
    }


def return_frac(rows):
    if not rows:
        return 0.0, 0, 0
    arrived = sum(1 for r in rows if r.get("arrived") in ("1", "true", "True"))
    return 100.0 * arrived / len(rows), arrived, len(rows)


def dio_totals(rows):
    rx = tx = 0
    for r in rows:
        rx += int(r.get("rx_req") or 0) + int(r.get("rx_rsp") or 0) + int(r.get("rx_dat") or 0)
        tx += int(r.get("tx_req") or 0) + int(r.get("tx_rsp") or 0) + int(r.get("tx_dat") or 0)
    return rx, tx


def occ_total(rows):
    return sum(int(r.get("highway") or 0) for r in rows)


def inject_fail(rows):
    if not rows:
        return 0
    return int(rows[-1].get("ni_inject_fail") or 0)


def global_makespan(summary_rows):
    firsts, lasts = [], []
    for r in summary_rows:
        firsts.append(float(r.get("first_issue_ns") or 0))
        lasts.append(float(r.get("last_done_ns") or 0))
    if not firsts or not lasts:
        return 0.0
    return max(lasts) - min(firsts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", nargs="?", type=Path)
    parser.add_argument("--read-off", type=Path)
    parser.add_argument("--read-on", type=Path)
    parser.add_argument("--write-off", type=Path)
    parser.add_argument("--write-on", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    labeled = []
    if args.run_dir:
        labeled.append((None, load_run(args.run_dir.resolve())))
    for key, path in (("read_off", args.read_off), ("read_on", args.read_on),
                      ("write_off", args.write_off), ("write_on", args.write_on)):
        if path:
            labeled.append((key, load_run(path.resolve())))
    if not labeled:
        parser.error("need a run_dir or --read-off/--read-on/--write-off/--write-on")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    manifest = json.loads((REPO / "provenance/esl-2026-09-15.json").read_text())
    hashes = {item["path"]: sha(REPO / item["path"]) for item in manifest["files"]}
    hash_ok = all(hashes[item["path"]] == item["sha256"] for item in manifest["files"])

    figures = []

    def add_fig(title, fig):
        figures.append((title, fig_to_b64(fig)))
        plt.close(fig)

    by_op = {"read": {}, "write": {}}
    for key, data in labeled:
        op = data["op"]
        flow = data["flow"]
        by_op.setdefault(op, {})[flow] = data

    def die_finish(bundle, g):
        if not bundle:
            return 0.0
        for r in bundle["summary"]:
            if int(r["group"]) == g:
                return float(r.get("last_done_ns") or 0)
        return 0.0

    fig, ax = plt.subplots(figsize=(7.2, 4))
    labels, values = [], []
    for op in ("read", "write"):
        for flow in ("off", "on"):
            data = (by_op.get(op) or {}).get(flow)
            if not data:
                continue
            labels.append(f"{op}\nFC {flow}")
            values.append(global_makespan(data["summary"]))
    if values:
        ax.bar(labels, values, color=["#277da1", "#4d908e", "#f8961e", "#f3722c"][:len(values)])
        ax.set_ylabel("makespan (ns)")
        ax.set_title("Makespan: all 120 cores on 12 top dies finished")
        for i, v in enumerate(values):
            ax.text(i, v, f"{v:.1f}", ha="center", va="bottom", fontsize=8)
        add_fig("makespan (all cores)", fig)
    else:
        plt.close(fig)

    for op in ("read", "write"):
        flows = by_op.get(op) or {}
        if not flows:
            continue
        fig, ax = plt.subplots(figsize=(10, 5.5))
        colors = plt.cm.tab20.colors
        for flow, data in flows.items():
            style = "-" if flow == "off" else "--"
            rows = data["progress"]
            groups = {}
            for r in rows:
                groups.setdefault(int(r["group"]), []).append(r)
            for g, series in sorted(groups.items()):
                xs = [float(r["time_ns"]) for r in series]
                ys = [int(r["bytes_done"]) for r in series]
                label = f"T{g} FC {flow}"
                ax.plot(xs, ys, style, color=colors[g % len(colors)], label=label, lw=1.4)
        ax.set_xlabel("time (ns)")
        ax.set_ylabel("bytes transferred")
        ax.set_title(f"{op} completion by top-die group")
        ax.legend(ncol=4, fontsize=7)
        add_fig(f"{op} group completion", fig)

        fig, ax = plt.subplots(figsize=(9, 4))
        labels, off_v, on_v = [], [], []
        off = flows.get("off")
        on = flows.get("on")
        groups = set()
        if off:
            groups.update(int(r["group"]) for r in off["summary"])
        if on:
            groups.update(int(r["group"]) for r in on["summary"])
        for g in sorted(groups):
            labels.append(f"T{g}")
            off_v.append(die_finish(off, g))
            on_v.append(die_finish(on, g))
        x = range(len(labels))
        if off:
            ax.bar([i - 0.18 for i in x[:len(off_v)]], off_v, 0.36, label="FC off")
        if on:
            ax.bar([i + 0.18 for i in x[:len(on_v)]], on_v, 0.36, label="FC on")
        ax.set_xticks(list(x))
        ax.set_xticklabels(labels)
        ax.set_ylabel("last core done (ns)")
        ax.set_title(f"{op}: when each top die's 10 cores finished")
        ax.legend()
        add_fig(f"{op} per-die finish", fig)

    fig, axes = plt.subplots(1, max(1, len(labeled)), figsize=(4.2 * max(1, len(labeled)), 3.6))
    if len(labeled) == 1:
        axes = [axes]
    for ax, (key, data) in zip(axes, labeled):
        rx, tx = dio_totals(data["dio"])
        hw = occ_total(data["occ"])
        inj = inject_fail(data["cycles"])
        ax.bar(["3DIO rx", "3DIO tx", "ring leftover", "NI inject fail"],
               [rx, tx, hw, inj], color=["#277da1", "#43aa8b", "#f94144", "#f8961e"])
        ax.set_title((key or f"{data['op']}_{data['flow']}"))
        ax.tick_params(axis="x", rotation=20)
    add_fig("3DIO vs ring leftovers", fig)

    first_meta = labeled[0][1]["meta"]
    first_sum = labeled[0][1]["stage_sum"]
    os_n = first_meta.get("outstanding", first_sum.get("traffic", {}).get("outstanding", 512))
    bpt = first_meta.get("bytes_per_txn", first_sum.get("traffic", {}).get("bytes_per_txn", 512))
    mux = first_sum.get("mux", {})
    html = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Makespan report</title>",
        "<style>body{font-family:sans-serif;max-width:1100px;margin:24px auto;color:#133}",
        "table{border-collapse:collapse;width:100%}td,th{border:1px solid #9aa;padding:6px}",
        "th{background:#edf2f4}.bad{background:#f8d7da}.ok{background:#d8f3dc}",
        "img{max-width:100%;border:1px solid #ccc;margin:8px 0}</style></head><body>",
        "<h1>12 top die × 10 AI core HA makespan</h1>",
        "<p>Makespan is the end-to-end time until <b>every core on every top die</b> "
        "has finished the read (or the write): "
        "max(last_done) − min(first_issue) across all 12 dies × 10 cores. "
        "Per-die last_done is only when that die's 10 cores finished, not makespan. "
        "Outstanding = {}. Bytes/txn = {} ({} beats at 64B). "
        "Mux occupancy = pipe {} + AFIFO {} + 2×rx/tx {}. "
        "HA scope = home bottom die 96 ports. Return path uses real NoC DAT/RSP "
        "(top-facing 3DIO remounted as V-ring DOWN on HA CS). Sanitizers off "
        "(TBridge.cpp:393). Original src/ hashes {}.</p>".format(
            os_n, bpt, max(1, int(bpt) // 64),
            mux.get("pipe", 20), mux.get("afifo_depth", 15), mux.get("rx_tx_buffer", 5),
            "match" if hash_ok else "CHANGED"),
    ]

    html.append("<h2>Makespan</h2><p>All 12 top dies × 10 cores done.</p>"
                "<table><tr><th>op</th><th>FC off (ns)</th><th>FC on (ns)</th><th>delta %</th></tr>")
    for op in ("read", "write"):
        flows = by_op.get(op) or {}
        if not flows:
            continue
        goff = global_makespan(flows["off"]["summary"]) if "off" in flows else None
        gon = global_makespan(flows["on"]["summary"]) if "on" in flows else None
        gdelta = ""
        if goff and gon is not None:
            gdelta = "{:.1f}".format(100.0 * (gon - goff) / goff)
        html.append(f"<tr><td>{op}</td><td>{goff if goff is not None else ''}</td>"
                    f"<td>{gon if gon is not None else ''}</td><td>{gdelta}</td></tr>")
    html.append("</table>")

    html.append("<h2>Runs</h2><table><tr><th>label</th><th>op</th><th>FC</th><th>stage</th>"
                "<th>accepted</th><th>done</th><th>bytes</th><th>ticks</th>"
                "<th>makespan ns</th><th>abort</th></tr>")
    for key, data in labeled:
        t = data["stage_sum"].get("traffic", {})
        html.append(
            "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td>"
            "<td>{}</td><td>{:.1f}</td><td>{}</td></tr>".format(
                key or data["path"].name, data["op"], data["flow"], data["stage"],
                t.get("accepted"), t.get("done"), t.get("bytes"),
                data["stage_sum"].get("ticks"), global_makespan(data["summary"]),
                data["stage_sum"].get("abort_note", "")))
    html.append("</table>")

    html.append("<h2>When each top die finished</h2>")
    for op in ("read", "write"):
        flows = by_op.get(op) or {}
        if not flows:
            continue
        html.append(f"<h3>{op}</h3><table><tr><th>top die</th><th>FC off last_done (ns)</th>"
                    "<th>FC on last_done (ns)</th><th>delta %</th></tr>")
        groups = set()
        for data in flows.values():
            groups.update(int(r["group"]) for r in data["summary"])
        for g in sorted(groups):
            off = die_finish(flows.get("off"), g) if "off" in flows else None
            on = die_finish(flows.get("on"), g) if "on" in flows else None
            if not flows.get("off"):
                off = None
            if not flows.get("on"):
                on = None
            delta = ""
            if off not in (None, 0) and on is not None:
                delta = "{:.1f}".format(100.0 * (on - off) / off)
            html.append(f"<tr><td>T{g}</td><td>{off if off is not None else ''}</td>"
                        f"<td>{on if on is not None else ''}</td><td>{delta}</td></tr>")
        html.append("</table>")

    html.append("<h2>Return-route probe</h2><table><tr><th>run</th><th>arrived %</th><th>arrived/pairs</th></tr>")
    for key, data in labeled:
        frac, ok, n = return_frac(data["return_routes"])
        html.append(f"<tr><td>{key or data['path'].name}</td><td>{frac:.1f}</td><td>{ok}/{n}</td></tr>")
    html.append("</table>")

    html.append("<h2>Bottleneck note</h2><p>Each top die has 5 3DIO links. Mux3dio is a "
                "fully pipelined pipe=20 plus AFIFO depth=15 / latency=6 and rx/tx bounce=5 "
                "(occupancy pipe+AFIFO+2×bounce, hop delay pipe+AFIFO latency). Compare 3DIO "
                "activity with leftover highway occupancy before reading makespan as a ring "
                "result. Source-side flow control is enabled on top and all 28 bottom Req "
                "overlays when FC=on. If FC on and off curves overlap, inject-fail counts "
                "stayed below flowCtrlLevel and the limiter is the 3DIO/mux path, not "
                "source-side token buckets. Identical numbers are reported as-is; they are "
                "not a claim that flow control improved performance.</p>")

    html.append("<h2>Provenance</h2><table><tr><th>Original file</th><th>SHA-256</th></tr>")
    for item in manifest["files"]:
        ok = hashes[item["path"]] == item["sha256"]
        html.append(f"<tr class='{'ok' if ok else 'bad'}'><td>{item['path']}</td>"
                    f"<td>{'unchanged' if ok else 'CHANGED'}</td></tr>")
    html.append("</table>")

    html.append("<h2>Figures</h2>")
    for title, b64 in figures:
        html.append(f"<h3>{title}</h3><img src='data:image/png;base64,{b64}' alt='{title}'>")
    html.append("</body></html>")

    if args.output:
        out = args.output
    elif args.run_dir:
        out = args.run_dir.resolve() / "report.html"
    else:
        out = Path("makespan_report.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(html))
    print("Report: " + str(out), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

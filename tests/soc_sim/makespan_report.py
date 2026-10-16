#!/usr/bin/env python3
"""Build an HTML makespan report with external PNG figures."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

AIC_R0 = {0: 0x0, 2: 0x2, 4: 0x4, 6: 0x6, 8: 0x8, 11: 0xa, 13: 0xc, 15: 0xe, 17: 0x10, 19: 0x12}
COC_R0 = {1: 0x40, 3: 0x42, 5: 0x44, 7: 0x46, 12: 0x48, 14: 0x4a, 16: 0x4c, 18: 0x4e}
EMPTY = {9: "RBIST", 10: "MN", 20: "DISP"}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_csv(path: Path):
    if not path.exists():
        return []
    try:
        with path.open() as f:
            return list(csv.DictReader(f))
    except (OSError, csv.Error, UnicodeError):
        return []


def load_json(path: Path):
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}


def stage_csv(run: Path, filename: str, stage=None):
    stages = [stage] if stage else ("T", "C", "B", "A")
    for name in stages:
        for path in (run / name / "out" / filename, run / name / filename):
            rows = load_csv(path)
            if rows or path.exists():
                return rows, name
    return [], ""


def load_run(run: Path):
    meta = load_json(run / "run.json")
    assumptions = load_json(run / "assumptions.json")
    progress, stage = stage_csv(run, "group_progress.csv")
    summary, _ = stage_csv(run, "group_summary.csv", stage or None)
    ring, _ = stage_csv(run, "core_ring_summary.csv", stage or None)
    ring_detail, _ = stage_csv(run, "core_ring_counts.csv", stage or None)
    routes, _ = stage_csv(run, "top_routes.csv", stage or None)
    cycles, _ = stage_csv(run, "cycles.csv", stage or None)
    cc_stats, _ = stage_csv(run, "cc_stats.csv", stage or None)
    dbid_stats, _ = stage_csv(run, "dbid_stats.csv", stage or None)
    die_ring, _ = stage_csv(run, "die_ring_summary.csv", stage or None)
    rank_summary, _ = stage_csv(run, "rank_summary.csv", stage or None)
    phase_summary, _ = stage_csv(run, "phase_summary.csv", stage or None)
    stage_sum = {}
    if stage and (run / stage / "summary.json").exists():
        stage_sum = load_json(run / stage / "summary.json")
    flow = meta.get("flow_control") or stage_sum.get("flow_control") or "off"
    heartbeat = {}
    for stage_name in (stage, "C", "T", "B", "A"):
        if not stage_name:
            continue
        heartbeat_path = run / stage_name / "out" / "heartbeat.txt"
        if not heartbeat_path.exists():
            continue
        try:
            fields = heartbeat_path.read_text().split()
            heartbeat = {
                "ticks": int(fields[0]), "accepted": int(fields[1]),
                "done": int(fields[2]), "phase": int(fields[3]),
            }
        except (IndexError, TypeError, ValueError):
            heartbeat = {}
        break
    return {
        "path": run,
        "meta": meta,
        "assumptions": assumptions,
        "progress": progress,
        "summary": summary,
        "ring": ring,
        "ring_detail": ring_detail,
        "routes": routes,
        "cycles": cycles,
        "stage": stage,
        "stage_sum": stage_sum,
        "op": meta.get("op") or stage_sum.get("op") or "read",
        "flow": flow,
        "target": meta.get("target") or stage_sum.get("target") or "ha",
        "label": meta.get("label") or run.name,
        "fc": ({} if flow == "off" else (meta["fc"] if "fc" in meta else assumptions.get("flowCtrl") or {})),
        "cc_stats": cc_stats,
        "dbid_stats": dbid_stats,
        "die_ring": die_ring,
        "rank_summary": rank_summary,
        "phase_summary": phase_summary,
        "heartbeat": heartbeat,
        "cc_scheme": meta.get("cc_scheme") or stage_sum.get("cc_scheme") or "none",
        "dbid_depth": meta.get("dbid_depth", stage_sum.get("dbid_depth")),
        "dbid_read_depth": meta.get("dbid_read_depth", stage_sum.get("dbid_read_depth")),
        "dbid_policy": meta.get("dbid_policy") or stage_sum.get("dbid_policy") or "",
        "deficit_side": meta.get("deficit_side") or stage_sum.get("deficit_side") or "",
        "deficit_law": meta.get("deficit_law") or stage_sum.get("deficit_law") or "",
        "deficit_window": meta.get("deficit_window", stage_sum.get("deficit_window")),
        "deficit_delay": meta.get("deficit_delay", stage_sum.get("deficit_delay")),
        "deficit_bits": meta.get("deficit_bits", stage_sum.get("deficit_bits")),
    }


def global_makespan(summary_rows):
    firsts, lasts = [], []
    for r in summary_rows:
        try:
            firsts.append(float(r.get("first_issue_ns") or 0))
            lasts.append(float(r.get("last_done_ns") or 0))
        except (TypeError, ValueError):
            continue
    if not firsts or not lasts:
        return 0.0
    return max(lasts) - min(firsts)


def core_finish(bundle, g):
    if not bundle:
        return 0.0
    for r in bundle["summary"]:
        if int(r["group"]) == g:
            return float(r.get("last_done_ns") or 0)
    return 0.0


def core_last_dones(bundle):
    out = []
    for r in bundle.get("summary") or []:
        if int(r["group"]) <= 9:
            out.append(float(r.get("last_done_ns") or 0))
    return out


def finish_spread(bundle):
    ys = core_last_dones(bundle)
    return (max(ys) - min(ys)) if ys else 0.0


def fc_blocked_total(bundle):
    return sum(int(r.get("fc_blocked") or 0) for r in bundle.get("ring") or [])


def config_label(data):
    fc = data.get("fc") or {}
    flow = data.get("flow") or "off"
    if flow == "off" or not fc:
        if data.get("label") in (None, "write_off") or flow == "off":
            return "FC off"
    rate = fc.get("rate")
    credit = fc.get("credit")
    spread = fc.get("spread")
    window = fc.get("window")
    timeout = fc.get("timeout")
    if rate is None:
        return data.get("label") or flow
    name = f"r{rate} c{credit} s{spread}"
    if window is not None or timeout is not None:
        name += f" w{window} t{timeout}"
    if data.get("label", "").startswith("write_cur"):
        return "current " + name
    return name


def draw_topology(fig_path: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    fig, axes = plt.subplots(1, 2, figsize=(11.2, 5.4))
    for ax, title, odd in ((axes[0], "Ring 0 (even ports)", False),
                           (axes[1], "Ring 1 (odd ports)", True)):
        n = 21
        xs, ys = [], []
        for i in range(n):
            ang = 2 * math.pi * i / n - math.pi / 2
            xs.append(math.cos(ang))
            ys.append(math.sin(ang))
        ax.plot(xs + [xs[0]], ys + [ys[0]], color="#9aa0a6", lw=1.1, zorder=1)
        for i in range(n):
            if i in AIC_R0:
                port = AIC_R0[i] + (1 if odd else 0)
                color, marker, label = "#277da1", "o", f"CS{i}\nAIC 0x{port:x}"
            elif i in COC_R0:
                port = COC_R0[i] + (1 if odd else 0)
                color, marker, label = "#f3722c", "s", f"CS{i}\nCOC 0x{port:x}"
            else:
                color, marker, label = "#8d99ae", "D", f"CS{i}\n{EMPTY[i]}"
            ax.scatter([xs[i]], [ys[i]], s=90, c=color, marker=marker, zorder=3, edgecolors="white")
            ax.annotate(label, (xs[i], ys[i]), textcoords="offset points",
                        xytext=(0, 8 if ys[i] >= 0 else -16), ha="center", fontsize=6)
        ax.set_aspect("equal")
        ax.axis("off")
        ax.set_title(title)
        ax.set_xlim(-1.45, 1.45)
        ax.set_ylim(-1.45, 1.45)
    axes[0].legend(handles=[
        Line2D([0], [0], marker="o", color="w", markerfacecolor="#277da1", markersize=8, label="AIC"),
        Line2D([0], [0], marker="s", color="w", markerfacecolor="#f3722c", markersize=8, label="COC L1.5"),
        Line2D([0], [0], marker="D", color="w", markerfacecolor="#8d99ae", markersize=8, label="empty CS"),
    ], loc="lower center", ncol=3, fontsize=8, frameon=False)
    fig.suptitle("Top die: 2 independent 21-CS HRings (no ConnectPoint)")
    fig.tight_layout()
    fig.savefig(fig_path, dpi=120, bbox_inches="tight")
    plt.close(fig)


def save_fig(fig, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=120, bbox_inches="tight")


def html_escape(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def emit_write_grid_report(labeled, out: Path, hash_ok, hashes, manifest):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figs = out.parent / "report_figs"
    figs.mkdir(parents=True, exist_ok=True)
    figures = []

    def add_fig(title, fig, name):
        save_fig(fig, figs / name)
        plt.close(fig)
        figures.append((title, f"report_figs/{name}"))

    draw_topology(figs / "topology.png")
    figures.append(("Top die ring topology", "report_figs/topology.png"))

    rows = []
    for key, data in labeled:
        lasts = core_last_dones(data)
        rows.append({
            "key": key or data.get("label") or data["path"].name,
            "name": config_label(data),
            "data": data,
            "makespan": global_makespan(data["summary"]),
            "spread": finish_spread(data),
            "first": min(lasts) if lasts else 0.0,
            "last": max(lasts) if lasts else 0.0,
            "fc_blocked": fc_blocked_total(data),
            "fc": data.get("fc") or {},
            "flow": data.get("flow") or "off",
        })

    off = next((r for r in rows if r["flow"] == "off"), None)
    cur = next((r for r in rows if str(r["key"]).startswith("write_cur")), None)
    best_m = min((r["makespan"] for r in rows if r["makespan"]), default=None)
    best_s = min((r["spread"] for r in rows if r["spread"]), default=None)

    colors = plt.cm.tab10.colors
    fig, ax = plt.subplots(figsize=(max(8.0, 0.55 * len(rows) + 2), 4.4))
    names = [r["name"] for r in rows]
    vals = [r["makespan"] for r in rows]
    bar_c = ["#90be6d" if r["makespan"] == best_m else "#277da1" for r in rows]
    ax.bar(range(len(rows)), vals, color=bar_c)
    ax.set_xticks(range(len(rows)))
    ax.set_xticklabels(names, rotation=35, ha="right", fontsize=7)
    ax.set_ylabel("makespan (ns)")
    ax.set_title("Write makespan across FC parameter grid")
    for i, v in enumerate(vals):
        ax.text(i, v, f"{v:.0f}", ha="center", va="bottom", fontsize=6)
    add_fig("write makespan grid", fig, "write_grid_makespan.png")

    fig, ax = plt.subplots(figsize=(max(8.0, 0.55 * len(rows) + 2), 4.4))
    spreads = [r["spread"] for r in rows]
    bar_c = ["#90be6d" if r["spread"] == best_s else "#f3722c" for r in rows]
    ax.bar(range(len(rows)), spreads, color=bar_c)
    ax.set_xticks(range(len(rows)))
    ax.set_xticklabels(names, rotation=35, ha="right", fontsize=7)
    ax.set_ylabel("max last_done − min last_done (ns)")
    ax.set_title("Write per-core finish spread (lower is more uniform)")
    for i, v in enumerate(spreads):
        ax.text(i, v, f"{v:.0f}", ha="center", va="bottom", fontsize=6)
    add_fig("write finish spread", fig, "write_grid_spread.png")

    xmax, ymax = 0.0, 0
    for r in rows:
        for rec in r["data"]["progress"]:
            if int(rec["group"]) <= 9:
                xmax = max(xmax, float(rec["time_ns"]))
                ymax = max(ymax, int(rec["bytes_done"]))

    n = len(rows)
    cols = 4
    grid_rows = max(1, (n + cols - 1) // cols)
    fig, axes = plt.subplots(grid_rows, cols, figsize=(4.2 * cols, 3.2 * grid_rows), squeeze=False)
    for i, r in enumerate(rows):
        ax = axes[i // cols][i % cols]
        groups = {}
        for rec in r["data"]["progress"]:
            groups.setdefault(int(rec["group"]), []).append(rec)
        for g, series in sorted(groups.items()):
            if g > 9:
                continue
            ax.plot([float(p["time_ns"]) for p in series],
                    [int(p["bytes_done"]) for p in series],
                    "-", color=colors[g % len(colors)], lw=1.1)
        ax.set_title(r["name"], fontsize=8)
        ax.set_xlim(0, xmax * 1.02 if xmax else 1)
        ax.set_ylim(0, ymax * 1.05 if ymax else 1)
        ax.tick_params(labelsize=7)
        if i // cols == grid_rows - 1:
            ax.set_xlabel("time (ns)", fontsize=7)
        if i % cols == 0:
            ax.set_ylabel("bytes", fontsize=7)
    for j in range(n, grid_rows * cols):
        axes[j // cols][j % cols].axis("off")
    fig.suptitle("Write: 10 AI cores, cumulative completed bytes (shared axes)")
    fig.tight_layout()
    add_fig("write completion small multiples", fig, "write_grid_completion_overview.png")

    for r in rows:
        fig, ax = plt.subplots(figsize=(10, 5.4))
        groups = {}
        for rec in r["data"]["progress"]:
            groups.setdefault(int(rec["group"]), []).append(rec)
        for g, series in sorted(groups.items()):
            if g > 9:
                continue
            ax.plot([float(p["time_ns"]) for p in series],
                    [int(p["bytes_done"]) for p in series],
                    "-", color=colors[g % len(colors)], label=f"C{g}", lw=1.4)
        ax.set_xlabel("time (ns)")
        ax.set_ylabel("bytes transferred")
        ax.set_title(f"write {r['name']}: 10 AI cores, cumulative completed bytes")
        if xmax:
            ax.set_xlim(0, xmax * 1.02)
        if ymax:
            ax.set_ylim(0, ymax * 1.05)
        ax.legend(ncol=5, fontsize=8)
        add_fig(f"write {r['name']} completion", fig, f"{r['key']}_completion.png")

        fig, ax = plt.subplots(figsize=(9.2, 4.2))
        cores = sorted(int(rec["group"]) for rec in r["data"]["summary"] if int(rec["group"]) <= 9)
        ys = [core_finish(r["data"], g) for g in cores]
        ax.bar([f"C{g}" for g in cores], ys, color="#277da1")
        ax.set_ylabel("last txn done (ns)")
        ax.set_title(f"write {r['name']}: when each AI core finished")
        for i, v in enumerate(ys):
            ax.text(i, v, f"{v:.0f}", ha="center", va="bottom", fontsize=7)
        add_fig(f"write {r['name']} finish", fig, f"{r['key']}_finish.png")

    first_meta = labeled[0][1]["meta"]
    first_sum = labeled[0][1]["stage_sum"]
    os_n = first_meta.get("outstanding", first_sum.get("traffic", {}).get("outstanding", 64))
    bpt = first_meta.get("bytes_per_txn", first_sum.get("traffic", {}).get("bytes_per_txn", 512))

    def delta(base, value):
        if not base:
            return ""
        return "{:+.1f}%".format(100.0 * (value - base) / base)

    html = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Write FC parameter grid</title>",
        "<style>body{font-family:sans-serif;max-width:1180px;margin:24px auto;color:#133}",
        "table{border-collapse:collapse;width:100%;margin:12px 0}td,th{border:1px solid #9aa;padding:6px}",
        "th{background:#edf2f4}.bad{background:#f8d7da}.ok{background:#d8f3dc}",
        "img{max-width:100%;border:1px solid #ccc;margin:8px 0}",
        "code{background:#f4f1ea;padding:1px 4px}</style></head><body>",
        "<h1>Uniform write: source-side FC parameter grid</h1>",
        "<p>Single top die, 10 AI cores, writes hit COC L1.5 on the same HRing. "
        "Makespan is <b>max(last_done) − min(first_issue)</b>. "
        "Spread is <b>max(last_done) − min(last_done)</b> across the 10 cores. "
        "Outstanding = {}, bytes/txn = {} ({} beats). "
        "FC is <b>Dat-only</b> except the off baseline. Grid points use window 16 / timeout 64; "
        "the current point keeps hardware-like window 64 / timeout 128 / rate 72 / credit 4 / spread 8. "
        "Shared-axis completion curves are below; each config also has its own 10-core figure. "
        "Original src/ hashes {}.</p>".format(
            os_n, bpt, max(1, int(bpt) // 64), "match" if hash_ok else "CHANGED"),
        "<h2>1. Top die hardware setup</h2>",
        "<p>2 independent 21-CS HRings. Write path: AIC REQ + 8 DAT → COC, COC returns 1 RSP. "
        "Token refill = rate/128 flit/cycle per Dat NI when FC binds. Static_CS = all CS.</p>",
        "<img src='report_figs/topology.png' alt='top die topology'>",
        "<h2>2. Makespan and finish spread</h2>",
        "<img src='report_figs/write_grid_makespan.png' alt='makespan'>",
        "<img src='report_figs/write_grid_spread.png' alt='spread'>",
        "<table><tr><th>config</th><th>channel</th><th>rate</th><th>credit</th><th>spread</th>"
        "<th>window</th><th>timeout</th><th>makespan ns</th><th>vs off</th><th>vs current</th>"
        "<th>finish spread ns</th><th>C first</th><th>C last</th><th>fc_blocked</th></tr>",
    ]
    off_m = off["makespan"] if off else None
    cur_m = cur["makespan"] if cur else None
    for r in rows:
        fc = r["fc"]
        cls = []
        if r["makespan"] == best_m:
            cls.append("ok")
        if r["makespan"] and off_m and r["makespan"] > off_m * 1.05:
            cls.append("bad")
        html.append(
            "<tr class='{cls}'><td>{name}</td><td>{ch}</td><td>{rate}</td><td>{credit}</td>"
            "<td>{spread}</td><td>{window}</td><td>{timeout}</td><td>{ms:.1f}</td>"
            "<td>{d_off}</td><td>{d_cur}</td><td>{sp:.1f}</td><td>{first:.1f}</td>"
            "<td>{last:.1f}</td><td>{fcb}</td></tr>".format(
                cls=" ".join(cls), name=html_escape(r["name"]),
                ch=r["flow"], rate=fc.get("rate", ""), credit=fc.get("credit", ""),
                spread=fc.get("spread", ""), window=fc.get("window", ""),
                timeout=fc.get("timeout", ""), ms=r["makespan"],
                d_off=delta(off_m, r["makespan"]), d_cur=delta(cur_m, r["makespan"]),
                sp=r["spread"], first=r["first"], last=r["last"], fcb=r["fc_blocked"]))
    html.append("</table>")

    html.append("<h2>Findings</h2><ul>")
    if off:
        html.append(f"<li>FC off: makespan {off['makespan']:.1f} ns, finish spread {off['spread']:.1f} ns "
                    f"(first core {off['first']:.1f}, last {off['last']:.1f}).</li>")
    if cur:
        html.append(f"<li>Current Dat FC (rate 72, credit 4, spread 8, window 64): "
                    f"makespan {cur['makespan']:.1f} ns ({delta(off_m, cur['makespan'])} vs off), "
                    f"spread {cur['spread']:.1f} ns, fc_blocked={cur['fc_blocked']}.</li>")
    if best_m is not None:
        winners = [r["name"] for r in rows if r["makespan"] == best_m]
        html.append(f"<li>Shortest makespan: {html_escape(', '.join(winners))} at {best_m:.1f} ns.</li>")
    if best_s is not None:
        winners = [r["name"] for r in rows if r["spread"] == best_s]
        html.append(f"<li>Smallest finish spread: {html_escape(', '.join(winners))} at {best_s:.1f} ns.</li>")
    if off:
        better = [r for r in rows if r["flow"] != "off"
                  and r["makespan"] <= off["makespan"] and r["spread"] < off["spread"]]
        if better:
            html.append("<li>Both shorter makespan and more uniform than FC off: "
                        + ", ".join(html_escape(r["name"]) for r in better) + ".</li>")
        else:
            html.append("<li>No grid point beat FC off on both makespan and finish spread. "
                        "Softer rate / local spread still trades the two metrics.</li>")
    html.append("</ul>")

    html.append("<h2>3. Runs</h2><table><tr><th>label</th><th>accepted</th><th>done</th>"
                "<th>bytes</th><th>ticks</th><th>makespan ns</th><th>abort</th></tr>")
    for r in rows:
        t = r["data"]["stage_sum"].get("traffic", {})
        html.append(
            "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{:.1f}</td><td>{}</td></tr>".format(
                html_escape(r["key"]), t.get("accepted"), t.get("done"), t.get("bytes"),
                r["data"]["stage_sum"].get("ticks"), r["makespan"],
                html_escape(r["data"]["stage_sum"].get("abort_note", ""))))
    html.append("</table>")

    html.append("<h2>4. Per-core finish (ns)</h2><table><tr><th>core</th>")
    for r in rows:
        html.append(f"<th>{html_escape(r['name'])}</th>")
    html.append("</tr>")
    for g in range(10):
        html.append(f"<tr><td>C{g}</td>")
        for r in rows:
            html.append("<td>{:.1f}</td>".format(core_finish(r["data"], g)))
        html.append("</tr>")
    html.append("</table>")

    html.append("<h2>5. Completion curves</h2>")
    html.append("<p>Overview uses the same time and byte axes. Individual figures follow.</p>")
    html.append("<img src='report_figs/write_grid_completion_overview.png' alt='overview'>")
    for r in rows:
        html.append(f"<h3>{html_escape(r['name'])}</h3>")
        html.append(f"<img src='report_figs/{html_escape(r['key'])}_completion.png' "
                    f"alt='{html_escape(r['name'])} completion'>")
        html.append(f"<img src='report_figs/{html_escape(r['key'])}_finish.png' "
                    f"alt='{html_escape(r['name'])} finish'>")

    html.append("<h2>6. On-ring / off-ring counts</h2>")
    html.append("<p><code>fc_blocked</code> is inject-fail attributed to the token bucket.</p>")
    for r in rows:
        if not r["data"]["ring"]:
            continue
        html.append(f"<h3>{html_escape(r['name'])}</h3>")
        html.append("<table><tr><th>core</th><th>inject succ</th><th>inject fail</th>"
                    "<th>fc blocked</th><th>eject succ</th><th>eject fail</th></tr>")
        for rec in r["data"]["ring"]:
            html.append(
                "<tr><td>C{core}</td><td>{inject_succ}</td><td>{inject_fail}</td>"
                "<td>{fc_blocked}</td><td>{eject_succ}</td><td>{eject_fail}</td></tr>".format(
                    **{k: rec.get(k, "") for k in
                       ("core", "inject_succ", "inject_fail", "fc_blocked",
                        "eject_succ", "eject_fail")}))
        html.append("</table>")

    html.append("<h2>7. Provenance</h2><table><tr><th>Original file</th><th>SHA-256</th></tr>")
    for item in manifest["files"]:
        ok = hashes[item["path"]] == item["sha256"]
        html.append(f"<tr class='{'ok' if ok else 'bad'}'><td>{item['path']}</td>"
                    f"<td>{'unchanged' if ok else 'CHANGED'}</td></tr>")
    html.append("</table>")
    html.append("<h2>8. All figures</h2>")
    for title, rel in figures:
        html.append(f"<h3>{html_escape(title)}</h3><img src='{rel}' alt='{html_escape(title)}'>")
    html.append("</body></html>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(html))
    print("Report: " + str(out), flush=True)
    return 0


SCHEME_COLOR = {
    "none": "#8d99ae",
    "off": "#8d99ae",
    "srcfc": "#277da1",
    "dbid": "#f3722c",
    "deficit": "#90be6d",
}


def cc_label(data):
    scheme = data.get("cc_scheme") or "none"
    key = data.get("label") or ""
    if scheme == "dbid":
        return f"DBID d{data.get('dbid_depth')} {data.get('dbid_policy')}"
    if scheme == "deficit":
        name = f"def {data.get('deficit_law')} w{data.get('deficit_window')}"
        delay = data.get("deficit_delay")
        if delay not in (None, "", 3) or "dly" in key:
            name += f" dly{delay}"
        return name
    if scheme == "srcfc":
        return "srcfc r112 c2 s3"
    if key == "write_off" or scheme in ("none", "off"):
        return "FC off"
    return key or scheme


def dbid_avg_wait(data):
    waits = {}
    for rec in data.get("dbid_stats") or []:
        key = rec.get("raw") or rec.get("coc_raw")
        if key in waits:
            continue
        issued = int(rec.get("grants_issued") or 0)
        wait = float(rec.get("wait_sum") or 0)
        waits[key] = (wait / issued) if issued else 0.0
    if not waits:
        return 0.0
    return sum(waits.values()) / len(waits)


def dbid_grants_total(data):
    seen = {}
    for rec in data.get("dbid_stats") or []:
        key = rec.get("raw") or rec.get("coc_raw")
        if key in seen:
            continue
        seen[key] = int(rec.get("grants_issued") or 0)
    return sum(seen.values())


def aic_rx_rsp(data):
    die_rows = [r for r in (data.get("die_ring") or []) if r.get("role") == "aic"]
    if die_rows:
        return sum(int(r.get("rx_rsp") or 0) for r in die_rows)
    return sum(int(r.get("rx_rsp") or 0) for r in data.get("ring") or [])


def emit_cc_report(labeled, out: Path, hash_ok, hashes, manifest):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figs = out.parent / "report_figs"
    figs.mkdir(parents=True, exist_ok=True)
    figures = []

    def add_fig(title, fig, name):
        save_fig(fig, figs / name)
        plt.close(fig)
        figures.append((title, f"report_figs/{name}"))

    draw_topology(figs / "topology.png")
    figures.append(("Top die ring topology", "report_figs/topology.png"))

    rows = []
    for key, data in labeled:
        lasts = core_last_dones(data)
        traffic = data["stage_sum"].get("traffic", {})
        bytes_done = float(traffic.get("bytes") or 0)
        ms = global_makespan(data["summary"])
        rows.append({
            "key": key or data.get("label") or data["path"].name,
            "name": cc_label(data),
            "data": data,
            "scheme": data.get("cc_scheme") or "none",
            "makespan": ms,
            "spread": finish_spread(data),
            "first": min(lasts) if lasts else 0.0,
            "last": max(lasts) if lasts else 0.0,
            "fc_blocked": fc_blocked_total(data),
            "gbps": (bytes_done / ms) if ms else 0.0,
            "done": traffic.get("done"),
            "accepted": traffic.get("accepted"),
            "rsp": traffic.get("rsp"),
            "rx_rsp": aic_rx_rsp(data),
            "dbid_wait": dbid_avg_wait(data),
            "dbid_grants": dbid_grants_total(data),
            "abort": data["stage_sum"].get("abort_note", ""),
        })

    best_m = min((r["makespan"] for r in rows if r["makespan"]), default=None)
    best_s = min((r["spread"] for r in rows if r["spread"]), default=None)

    fig, ax = plt.subplots(figsize=(max(9.0, 0.42 * len(rows) + 2), 4.6))
    ax.bar(range(len(rows)), [r["makespan"] for r in rows],
           color=[SCHEME_COLOR.get(r["scheme"], "#277da1") for r in rows])
    ax.set_xticks(range(len(rows)))
    ax.set_xticklabels([r["name"] for r in rows], rotation=40, ha="right", fontsize=6)
    ax.set_ylabel("makespan (ns)")
    ax.set_title("Makespan by congestion-control scheme")
    add_fig("makespan by scheme", fig, "cc_makespan.png")

    fig, ax = plt.subplots(figsize=(max(9.0, 0.42 * len(rows) + 2), 4.6))
    ax.bar(range(len(rows)), [r["spread"] for r in rows],
           color=[SCHEME_COLOR.get(r["scheme"], "#f3722c") for r in rows])
    ax.set_xticks(range(len(rows)))
    ax.set_xticklabels([r["name"] for r in rows], rotation=40, ha="right", fontsize=6)
    ax.set_ylabel("max last_done − min last_done (ns)")
    ax.set_title("Finish spread by congestion-control scheme")
    add_fig("finish spread by scheme", fig, "cc_spread.png")

    xmax, ymax = 0.0, 0
    for r in rows:
        for rec in r["data"]["progress"]:
            if int(rec["group"]) <= 9:
                xmax = max(xmax, float(rec["time_ns"]))
                ymax = max(ymax, int(rec["bytes_done"]))

    def draw_curves(ax, data, title, share=True):
        groups = {}
        for rec in data["progress"]:
            g = int(rec["group"])
            if g <= 9:
                groups.setdefault(g, []).append(rec)
        for g, recs in sorted(groups.items()):
            ax.plot([float(x["time_ns"]) for x in recs],
                    [int(x["bytes_done"]) for x in recs],
                    lw=1.1, label=f"C{g}")
        ax.set_title(title, fontsize=8)
        if share:
            ax.set_xlim(0, xmax * 1.02 if xmax else 1)
            ax.set_ylim(0, ymax * 1.05 if ymax else 1)
        ax.set_xlabel("time (ns)", fontsize=7)
        ax.set_ylabel("bytes done", fontsize=7)
        ax.tick_params(labelsize=6)
        ax.grid(True, alpha=0.25)

    n = len(rows)
    cols = 4
    grid_rows = max(1, (n + cols - 1) // cols)
    fig, axes = plt.subplots(grid_rows, cols, figsize=(4.1 * cols, 3.0 * grid_rows), squeeze=False)
    for i, r in enumerate(rows):
        draw_curves(axes[i // cols][i % cols], r["data"], r["name"])
    for j in range(n, grid_rows * cols):
        axes[j // cols][j % cols].axis("off")
    fig.suptitle("10-core completion curves (shared axes)")
    fig.tight_layout()
    add_fig("completion overview", fig, "cc_completion_overview.png")

    by_scheme = {}
    for r in rows:
        by_scheme.setdefault(r["scheme"], []).append(r)
    for scheme, items in by_scheme.items():
        cols_s = min(4, max(1, len(items)))
        rr = max(1, (len(items) + cols_s - 1) // cols_s)
        fig, axes = plt.subplots(rr, cols_s, figsize=(4.1 * cols_s, 3.0 * rr), squeeze=False)
        for i, r in enumerate(items):
            draw_curves(axes[i // cols_s][i % cols_s], r["data"], r["name"])
        for j in range(len(items), rr * cols_s):
            axes[j // cols_s][j % cols_s].axis("off")
        fig.suptitle(f"{scheme}: 10-core completion")
        fig.tight_layout()
        add_fig(f"{scheme} completion overview", fig, f"cc_{scheme}_overview.png")

    for r in rows:
        fig, ax = plt.subplots(figsize=(7.2, 4.0))
        draw_curves(ax, r["data"], r["name"])
        ax.legend(ncol=5, fontsize=6, loc="lower right")
        add_fig(f"{r['name']} completion", fig, f"{r['key']}_completion.png")
        fig, ax = plt.subplots(figsize=(6.4, 3.4))
        ys = [core_finish(r["data"], g) for g in range(10)]
        ax.bar(range(10), ys, color=SCHEME_COLOR.get(r["scheme"], "#277da1"))
        ax.set_xticks(range(10))
        ax.set_xticklabels([f"C{g}" for g in range(10)])
        ax.set_ylabel("last_done (ns)")
        ax.set_title(f"{r['name']}: per-core finish")
        add_fig(f"{r['name']} finish", fig, f"{r['key']}_finish.png")

    fig, ax = plt.subplots(figsize=(7.6, 4.4))
    for scheme, items in by_scheme.items():
        best = min(items, key=lambda r: r["makespan"] or 1e18)
        groups = {}
        for rec in best["data"]["progress"]:
            g = int(rec["group"])
            if g <= 9:
                groups.setdefault(g, []).append(rec)
        for g, recs in sorted(groups.items()):
            ax.plot([float(x["time_ns"]) for x in recs],
                    [int(x["bytes_done"]) for x in recs],
                    color=SCHEME_COLOR.get(scheme, "#333"),
                    alpha=0.35 if g else 0.9, lw=1.0,
                    label=best["name"] if g == 0 else None)
    ax.set_xlabel("time (ns)")
    ax.set_ylabel("bytes done")
    ax.set_title("Best-of-scheme completion overlay (C0 bold, others faded)")
    ax.legend(fontsize=8)
    add_fig("best-of-scheme overlay", fig, "cc_best_overlay.png")

    dbid_rows = [r for r in rows if r["scheme"] == "dbid"]
    if dbid_rows:
        policies = ["fcfs", "rr", "maxdef", "far"]
        depths = [4, 8, 16, 32]
        heat_m = [[float("nan")] * len(policies) for _ in depths]
        heat_s = [[float("nan")] * len(policies) for _ in depths]
        for r in dbid_rows:
            d = int(r["data"].get("dbid_depth") or 0)
            p = r["data"].get("dbid_policy")
            if d in depths and p in policies:
                heat_m[depths.index(d)][policies.index(p)] = r["makespan"]
                heat_s[depths.index(d)][policies.index(p)] = r["spread"]
        for title, heat, name, cmap in (
            ("DBID makespan heatmap", heat_m, "cc_dbid_makespan_heat.png", "viridis"),
            ("DBID finish-spread heatmap", heat_s, "cc_dbid_spread_heat.png", "magma"),
        ):
            fig, ax = plt.subplots(figsize=(6.2, 4.2))
            im = ax.imshow(heat, cmap=cmap)
            ax.set_xticks(range(len(policies)))
            ax.set_xticklabels(policies)
            ax.set_yticks(range(len(depths)))
            ax.set_yticklabels([str(d) for d in depths])
            ax.set_xlabel("policy")
            ax.set_ylabel("dbid_depth")
            ax.set_title(title)
            for i in range(len(depths)):
                for j in range(len(policies)):
                    if heat[i][j] == heat[i][j]:
                        ax.text(j, i, f"{heat[i][j]:.0f}", ha="center", va="center",
                                color="white", fontsize=8)
            fig.colorbar(im, ax=ax, shrink=0.8)
            add_fig(title, fig, name)

        grant_src = [0] * 10
        for r in dbid_rows:
            for rec in r["data"].get("dbid_stats") or []:
                src = int(rec.get("src_core") or 0)
                if 0 <= src < 10:
                    grant_src[src] += int(rec.get("grants") or 0)
        fig, ax = plt.subplots(figsize=(6.4, 3.4))
        ax.bar(range(10), grant_src, color="#f3722c")
        ax.set_xticks(range(10))
        ax.set_xticklabels([f"C{g}" for g in range(10)])
        ax.set_ylabel("DBID grants (all depths/policies)")
        ax.set_title("DBID grants by source core")
        add_fig("DBID grants by source", fig, "cc_dbid_grants.png")

    def_rows = [r for r in rows if r["scheme"] == "deficit"]
    for r in def_rows:
        stats = r["data"].get("cc_stats") or []
        if not stats:
            continue
        fig, axes = plt.subplots(2, 1, figsize=(8.4, 6.0), sharex=True)
        for c in range(10):
            xs, ys, mean, thr = [], [], [], []
            for rec in stats:
                if int(rec.get("core") or -1) != c:
                    continue
                xs.append(float(rec.get("noc_cycle") or 0))
                ys.append(float(rec.get("inject_succ") or 0))
                mean.append(float(rec.get("mean") or 0))
                if int(rec.get("throttle") or 0):
                    thr.append(xs[-1])
            axes[0].plot(xs, ys, lw=0.9, label=f"C{c}")
            if c == 0:
                axes[0].plot(xs, mean, color="#333", lw=1.2, ls="--", label="broadcast mean")
            if thr:
                axes[1].vlines(thr, c - 0.35, c + 0.35, colors=SCHEME_COLOR["deficit"], lw=2)
        axes[0].set_ylabel("window inject_succ")
        axes[0].set_title(f"{r['name']}: inject vs broadcast mean")
        axes[0].legend(ncol=6, fontsize=6)
        axes[1].set_yticks(range(10))
        axes[1].set_yticklabels([f"C{c}" for c in range(10)])
        axes[1].set_xlabel("NoC cycle")
        axes[1].set_title("throttle windows")
        fig.tight_layout()
        add_fig(f"{r['name']} deficit timeline", fig, f"{r['key']}_deficit.png")

    first_meta = labeled[0][1]["meta"]
    first_sum = labeled[0][1]["stage_sum"]
    os_n = first_meta.get("outstanding", first_sum.get("traffic", {}).get("outstanding", 64))
    bpt = first_meta.get("bytes_per_txn", first_sum.get("traffic", {}).get("bytes_per_txn", 512))

    html = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Congestion control compare</title>",
        "<style>body{font-family:sans-serif;max-width:1180px;margin:24px auto;color:#133}",
        "table{border-collapse:collapse;width:100%;margin:12px 0}td,th{border:1px solid #9aa;padding:6px}",
        "th{background:#edf2f4}.bad{background:#f8d7da}.ok{background:#d8f3dc}",
        "img{max-width:100%;border:1px solid #ccc;margin:8px 0}",
        "code{background:#f4f1ea;padding:1px 4px}</style></head><body>",
        "<h1>Uniform write: source FC / DBID / deficit</h1>",
        "<p>Single top die, 10 AI cores → COC L1.5. "
        "Makespan is <b>max(last_done) − min(first_issue)</b>. "
        "Spread is <b>max(last_done) − min(last_done)</b>. "
        "Outstanding = {}, bytes/txn = {} ({} beats). "
        "Original <code>src/</code> hashes {}.</p>".format(
            os_n, bpt, max(1, int(bpt) // 64), "match" if hash_ok else "CHANGED"),
        "<h2>1. Hardware setup and harness boundary</h2>",
        "<p>2 isolated 21-CS HRings. Write path without DBID: AIC REQ + 8 DAT → COC Comp. "
        "With DBID: REQ → DBID RSP → 8 DAT → Comp. Uniform 512 B writes make SJF identical to FCFS.</p>",
        "<p><b>Harness-layer modeling.</b> "
        "<code>src/*.cpp</code> and <code>include/*.h</code> are provenance-locked. "
        "Neither scheme adds bits to <code>NetworkFlowCtrl</code> or changes the original token-bucket algorithm. "
        "DBID uses the opaque <code>flit_opcode</code> field. "
        "Deficit overwrites AIC Dat <code>m_tokenBucketFc[0]</code> and clears "
        "<code>m_flowCtrlSteady</code> before <code>ring-&gt;work()</code>, so the original gate still runs. "
        "The delayed/quantized deficit broadcast is a model of extra FC-bus bits, not a real flit.</p>",
        "<img src='report_figs/topology.png' alt='top die topology'>",
        "<h2>2. Summary</h2>",
        "<img src='report_figs/cc_makespan.png' alt='makespan'>",
        "<img src='report_figs/cc_spread.png' alt='spread'>",
        "<table><tr><th>label</th><th>scheme</th><th>params</th><th>done</th><th>accepted</th>"
        "<th>makespan ns</th><th>spread ns</th><th>GB/s</th><th>fc_blocked</th>"
        "<th>DBID wait</th><th>AIC rx_rsp</th><th>abort</th></tr>",
    ]
    for r in rows:
        cls = "ok" if r["makespan"] == best_m else ""
        html.append(
            "<tr class='{}'><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td>"
            "<td>{:.1f}</td><td>{:.1f}</td><td>{:.1f}</td><td>{}</td><td>{:.2f}</td>"
            "<td>{}</td><td>{}</td></tr>".format(
                cls, html_escape(r["key"]), html_escape(r["scheme"]), html_escape(r["name"]),
                r["done"], r["accepted"], r["makespan"], r["spread"], r["gbps"],
                r["fc_blocked"], r["dbid_wait"], r["rx_rsp"], html_escape(r["abort"])))
    html.append("</table>")

    html.append("<h2>3. Findings</h2><ul>")
    srcfc = next((r for r in rows if r["scheme"] == "srcfc"), None)
    off = next((r for r in rows if r["scheme"] in ("none", "off") or r["key"] == "write_off"), None)
    if srcfc:
        html.append(f"<li>Source FC baseline {html_escape(srcfc['name'])}: "
                    f"makespan {srcfc['makespan']:.1f} ns, spread {srcfc['spread']:.1f} ns "
                    f"(grid target 5297 / 3584).</li>")
    if off:
        html.append(f"<li>FC off: makespan {off['makespan']:.1f} ns, spread {off['spread']:.1f} ns.</li>")
    if dbid_rows:
        best_d = min(dbid_rows, key=lambda r: r["makespan"] or 1e18)
        html.append(f"<li>Best DBID: {html_escape(best_d['name'])} at {best_d['makespan']:.1f} ns, "
                    f"spread {best_d['spread']:.1f} ns. Uniform 8-beat writes make SJF = FCFS.</li>")
    if def_rows:
        best_f = min(def_rows, key=lambda r: r["makespan"] or 1e18)
        html.append(f"<li>Best deficit: {html_escape(best_f['name'])} at {best_f['makespan']:.1f} ns, "
                    f"spread {best_f['spread']:.1f} ns, fc_blocked={best_f['fc_blocked']}.</li>")
    html.append("</ul>")

    html.append("<h2>4. Completion curves</h2>")
    html.append("<img src='report_figs/cc_completion_overview.png' alt='overview'>")
    html.append("<img src='report_figs/cc_best_overlay.png' alt='best overlay'>")
    for r in rows:
        html.append(f"<h3>{html_escape(r['name'])}</h3>")
        html.append(f"<img src='report_figs/{html_escape(r['key'])}_completion.png' alt='completion'>")
        html.append(f"<img src='report_figs/{html_escape(r['key'])}_finish.png' alt='finish'>")

    html.append("<h2>5. Per-core finish and ring counts</h2>")
    html.append("<table><tr><th>core</th>")
    for r in rows:
        html.append(f"<th>{html_escape(r['name'])}</th>")
    html.append("</tr>")
    for g in range(10):
        html.append(f"<tr><td>C{g}</td>")
        for r in rows:
            html.append("<td>{:.1f}</td>".format(core_finish(r["data"], g)))
        html.append("</tr>")
    html.append("</table>")
    for r in rows:
        if not r["data"]["ring"]:
            continue
        html.append(f"<h3>{html_escape(r['name'])}</h3>")
        html.append("<table><tr><th>core</th><th>inject succ</th><th>inject fail</th>"
                    "<th>fc blocked</th><th>eject succ</th><th>eject fail</th>"
                    "<th>tx_req</th><th>tx_dat</th><th>rx_rsp</th></tr>")
        for rec in r["data"]["ring"]:
            html.append(
                "<tr><td>C{core}</td><td>{inject_succ}</td><td>{inject_fail}</td>"
                "<td>{fc_blocked}</td><td>{eject_succ}</td><td>{eject_fail}</td>"
                "<td>{tx_req}</td><td>{tx_dat}</td><td>{rx_rsp}</td></tr>".format(
                    **{k: rec.get(k, "") for k in
                       ("core", "inject_succ", "inject_fail", "fc_blocked",
                        "eject_succ", "eject_fail", "tx_req", "tx_dat", "rx_rsp")}))
        html.append("</table>")

    if def_rows:
        html.append("<h2>6. Deficit timelines</h2>")
        html.append("<p>Each window plots per-core <code>inject_succ</code> against the delayed, "
                    "6-bit quantized broadcast mean. Throttle marks are the cycles a core’s token "
                    "bucket was held at 0.</p>")
        for r in def_rows:
            html.append(f"<h3>{html_escape(r['name'])}</h3>")
            html.append(f"<img src='report_figs/{html_escape(r['key'])}_deficit.png' alt='deficit'>")

    if dbid_rows:
        html.append("<h2>7. DBID depth × policy</h2>")
        html.append("<p>SJF is omitted because every write is 8 beats; it would duplicate FCFS.</p>")
        html.append("<img src='report_figs/cc_dbid_makespan_heat.png' alt='dbid makespan'>")
        html.append("<img src='report_figs/cc_dbid_spread_heat.png' alt='dbid spread'>")
        html.append("<img src='report_figs/cc_dbid_grants.png' alt='dbid grants'>")

    html.append("<h2>8. Provenance</h2><table><tr><th>Original file</th><th>SHA-256</th></tr>")
    for item in manifest["files"]:
        ok = hashes[item["path"]] == item["sha256"]
        html.append(f"<tr class='{'ok' if ok else 'bad'}'><td>{item['path']}</td>"
                    f"<td>{'unchanged' if ok else 'CHANGED'}</td></tr>")
    html.append("</table>")
    html.append("<h2>9. All figures</h2>")
    for title, rel in figures:
        html.append(f"<h3>{html_escape(title)}</h3><img src='{rel}' alt='{html_escape(title)}'>")
    html.append("</body></html>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(html))
    print("Report: " + str(out), flush=True)
    return 0


H_CS = {0: 25, 1: 25, 2: 24, 3: 24, 4: 25, 5: 25, 6: 24, 7: 24, 8: 24, 9: 24, 10: 25, 11: 25}
V_CS = {12: 37, 13: 37, **{r: 33 for r in range(14, 26)}, 26: 38, 27: 38}


def soc_scheme_name(data):
    scheme = data.get("cc_scheme") or "none"
    if scheme == "deficit":
        return f"def {data.get('deficit_law') or 'drr'}"
    if scheme == "dbid":
        return "dbid"
    if scheme == "srcfc":
        return "srcfc"
    return "off"


def draw_bottom_topology(fig_path: Path):
    """Draw the architectural data path; keep indexing details in a separate figure."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch

    plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    fig, ax = plt.subplots(figsize=(14.5, 7.8))
    ax.set_xlim(0, 14)
    ax.set_ylim(0, 8)
    ax.axis("off")

    def box(x, y, w, h, text, fc, ec, size=10, weight="normal"):
        patch = FancyBboxPatch(
            (x, y), w, h, boxstyle="round,pad=0.04,rounding_size=0.08",
            facecolor=fc, edgecolor=ec, linewidth=1.4)
        ax.add_patch(patch)
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center",
                fontsize=size, weight=weight, color="#17202a")
        return patch

    def arrow(x0, y0, x1, y1, color="#475569", label=None, label_dx=0, label_dy=0):
        ax.annotate("", xy=(x1, y1), xytext=(x0, y0),
                    arrowprops=dict(arrowstyle="-|>", color=color, lw=1.5,
                                    shrinkA=2, shrinkB=2))
        if label:
            ax.text((x0 + x1) / 2 + label_dx, (y0 + y1) / 2 + label_dy,
                    label, ha="center", va="center", fontsize=8, color=color,
                    bbox=dict(fc="white", ec="none", alpha=0.88, pad=1.0))

    bottom_ranges = [(0x100 + 5 * top, 0x104 + 5 * top) for top in range(6)]
    for top, (first, last) in enumerate(bottom_ranges):
        x = 0.45 + top * 2.25
        box(x, 6.83, 1.68, 0.70,
            f"Top die T{top}\n5×3DIO → B 0x{first:03x}–0x{last:03x}",
            "#dbeafe", "#277da1", size=8.5, weight="bold")
        arrow(x + 0.84, 6.83, x + 0.84, 6.18, "#277da1")

    box(0.55, 5.57, 12.90, 0.57,
        "Mux3dio：每个 Top 的本地端口 0x100–0x104 映射到 Bottom 的连续 5 个端口",
        "#eff6ff", "#60a5fa", size=10, weight="bold")

    boundary = FancyBboxPatch(
        (0.35, 0.35), 13.30, 4.85, boxstyle="round,pad=0.06,rounding_size=0.12",
        facecolor="#fbfdff", edgecolor="#334155", linewidth=2.0)
    ax.add_patch(boundary)
    ax.text(0.56, 4.94, "Bottom die", ha="left", va="top",
            fontsize=14, weight="bold", color="#0f172a")

    box(1.00, 4.08, 12.00, 0.60,
        "30 个 top-facing 3DIO：B 0x100–0x11d（DOWN）",
        "#dcfce7", "#43aa8b", size=10.5, weight="bold")
    arrow(7.0, 5.57, 7.0, 4.68, "#277da1", "请求进入 / 返回离开", label_dx=1.05)

    box(1.00, 2.92, 12.00, 0.72,
        "V-ring 12–27（16 条）\n承载 HA 与 top-facing 3DIO，是 Top↔HA 流量的主路径",
        "#d1fae5", "#059669", size=10.5, weight="bold")
    arrow(7.0, 4.08, 7.0, 3.64, "#059669")

    box(0.92, 0.82, 3.05, 1.36,
        "96 个 HA\n0x200–0x25f\n16 组 × 每组 6 个\n每个 HA 以 1×2 连接相邻 V-ring",
        "#fff3cd", "#f3722c", size=9.5, weight="bold")
    arrow(2.45, 2.92, 2.45, 2.18, "#f3722c", "REQ 到 HA", label_dx=-0.72)
    arrow(3.05, 2.18, 3.05, 2.92, "#d97706", "RSP/DAT 返回", label_dx=0.95)

    box(5.05, 0.82, 7.95, 1.36,
        "H-ring 0–11（12 条）  ⇄  192 个 ConnectPoint  ⇄  V-ring 12–27\n"
        "ConnectPoint 负责 H/V 换环；HA 与 Top 3DIO 不直接挂在 H-ring",
        "#e8eef5", "#577590", size=10.0, weight="bold")
    arrow(9.0, 2.92, 9.0, 2.18, "#577590", "需要换环时进入 H-ring", label_dx=1.35)

    ax.text(7.0, 7.84,
            "先看数据路径：Top die → Mux3dio → Bottom 3DIO → V-ring → HA",
            ha="center", va="top", fontsize=16, weight="bold")
    ax.text(7.0, 0.16,
            "橙色是 HA；绿色是本次 Top↔HA 通信主路径；灰蓝色是 H/V 换环结构。",
            ha="center", va="center", fontsize=9, color="#475569")
    fig.subplots_adjust(left=0.02, right=0.98, bottom=0.04, top=0.96)
    fig_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(fig_path, dpi=145, bbox_inches="tight")
    plt.close(fig)


def draw_bottom_topology_detail(fig_path: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    def top_facing_slots():
        """Mirror gen_config.py::top_facing_dio_slots exactly."""
        slots = []
        seen = set()
        for i in range(30):
            top, local = i // 5, i % 5
            pair, slot = (top + local * 3) % 8, (top + local) % 4
            if (pair, slot) in seen:
                found = False
                for slot_try in range(4):
                    for pair_try in range(8):
                        if (pair_try, slot_try) not in seen:
                            pair, slot = pair_try, slot_try
                            found = True
                            break
                    if found:
                        break
            seen.add((pair, slot))
            slots.append((pair, slot))
        return slots

    fig = plt.figure(figsize=(18.0, 11.5))
    gs = fig.add_gridspec(2, 2, width_ratios=(1.05, 1.35),
                          height_ratios=(1.0, 1.12), hspace=0.26, wspace=0.16)

    # Physical ring fabric: every H ring crosses every V ring.
    ax = fig.add_subplot(gs[:, 0])
    ax.add_patch(plt.Rectangle((-1.0, -1.0), 17.0, 13.0, facecolor="#f8fafc",
                               edgecolor="#334155", lw=1.6, zorder=0))
    for h in range(12):
        ax.plot([0, 15], [h, h], color="#577590", lw=1.2, zorder=1)
        ax.text(-0.28, h, f"H{h}", va="center", ha="right", fontsize=7,
                color="#1d3557")
    for vi in range(16):
        ax.plot([vi, vi], [0, 11], color="#43aa8b", lw=1.2, zorder=1)
        ax.text(vi, 11.35, f"V{12 + vi}", va="bottom", ha="center",
                fontsize=7, rotation=45, color="#116466")
    for h in range(12):
        ax.scatter(range(16), [h] * 16, s=14, c="#8d99ae",
                   edgecolors="white", linewidths=0.25, zorder=2)
    ax.text(7.5, 5.5, "192 个 ConnectPoint\nH CS=V−12；V CS=H",
            ha="center", va="center", fontsize=12, color="#334155",
            bbox=dict(boxstyle="round,pad=0.35", fc="white", ec="#94a3b8", alpha=0.92))
    ax.text(7.5, -0.55, "96 个 HA 与 30 个 top-facing 3DIO 均挂在 V-ring；详见右侧",
            ha="center", va="center", fontsize=9, color="#7c2d12")
    ax.set_xlim(-1.15, 16.15)
    ax.set_ylim(-1.15, 12.15)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title("Bottom die 环网络总览（12 H-ring × 16 V-ring）", fontsize=13)

    # HA mapping: 16 banks × 6 HA, each bank is attached 1x2 to adjacent V rings.
    ax = fig.add_subplot(gs[0, 1])
    ax.set_xlim(0, 2)
    ax.set_ylim(0, 8.7)
    special = {0x205, 0x211, 0x21d, 0x229, 0x23b, 0x247, 0x253, 0x25f}
    for bank in range(16):
        col, row = bank // 8, 7 - bank % 8
        x, y = col + 0.03, row + 0.08
        first, last = 0x200 + 6 * bank, 0x205 + 6 * bank
        v0, v1 = 12 + bank, 12 + ((bank + 1) % 16)
        members = [p for p in range(first, last + 1) if p in special]
        ax.add_patch(plt.Rectangle((x, y), 0.92, 0.78, facecolor="#fff3cd",
                                   edgecolor="#f3722c", lw=1.0))
        ax.text(x + 0.46, y + 0.57,
                f"HA 0x{first:03x}–0x{last:03x}" + ("  ★" if members else ""),
                ha="center", va="center", fontsize=8, weight="bold")
        ax.text(x + 0.46, y + 0.25,
                f"V{v0} CS12–17  ⇄  V{v1} CS18–23",
                ha="center", va="center", fontsize=7, color="#5f370e")
    ax.text(1.0, 8.48,
            "每个 HA 同时连接两条相邻 V-ring（1×2，UP）；共 16 组 × 6 = 96 HA",
            ha="center", va="center", fontsize=10)
    ax.text(1.0, -0.08,
            "★ 特殊路由 HA：" + ", ".join(f"0x{x:03x}" for x in sorted(special)),
            ha="center", va="top", fontsize=7.5, color="#7c2d12")
    ax.axis("off")
    ax.set_title("HA 到 V-ring 的连接示意", fontsize=13)

    # Exact six-top to bottom-3DIO map used by Soc::wire_mux.
    ax = fig.add_subplot(gs[1, 1])
    slots = top_facing_slots()
    ax.set_xlim(-0.75, 5.05)
    ax.set_ylim(-0.75, 6.3)
    for top in range(6):
        y = 5 - top
        ax.add_patch(plt.Rectangle((-0.68, y - 0.34), 0.62, 0.68,
                                   facecolor="#dbeafe", edgecolor="#277da1", lw=1.2))
        ax.text(-0.37, y, f"Top T{top}", ha="center", va="center",
                fontsize=9, weight="bold", color="#1d4ed8")
        for local in range(5):
            idx = 5 * top + local
            pair, slot = slots[idx]
            v0, v1, cs = 12 + 2 * pair, 13 + 2 * pair, 12 + slot
            x = local + 0.03
            ax.annotate("", xy=(x + 0.41, y + 0.30), xytext=(-0.04, y),
                        arrowprops=dict(arrowstyle="-", color="#94a3b8", lw=0.55))
            ax.add_patch(plt.Rectangle((x, y - 0.34), 0.82, 0.68,
                                       facecolor="#dcfce7", edgecolor="#43aa8b", lw=0.9))
            ax.text(x + 0.41, y + 0.16, f"P{local} → B:0x{0x100 + idx:03x}",
                    ha="center", va="center", fontsize=7.2, weight="bold")
            ax.text(x + 0.41, y - 0.10, f"V{v0}/V{v1} · CS{cs} DOWN",
                    ha="center", va="center", fontsize=6.6, color="#14532d")
    for local in range(5):
        ax.text(local + 0.44, 5.72, f"Top 端口 0x{0x100 + local:03x}",
                ha="center", va="bottom", fontsize=8, color="#1d4ed8")
    ax.text(2.1, -0.56,
            "Mux3dio 映射：Top Tn 的本地 0x100–0x104 → Bottom 0x100+5n … 0x104+5n",
            ha="center", va="center", fontsize=9,
            bbox=dict(boxstyle="round,pad=0.25", fc="#eff6ff", ec="#93c5fd"))
    ax.axis("off")
    ax.set_title("六个 Top die 与 Bottom die 的 30 个连接点", fontsize=13)

    fig.suptitle("Bottom die、HA 与 Top die 连接拓扑（与 gen_config.py / Soc::wire_mux 一致）",
                 fontsize=16, weight="bold", y=0.995)
    fig.subplots_adjust(left=0.025, right=0.985, bottom=0.035, top=0.945,
                        hspace=0.28, wspace=0.16)
    fig_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(fig_path, dpi=140, bbox_inches="tight")
    plt.close(fig)


def emit_soc_report(labeled, out: Path, hash_ok, hashes, manifest):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figs = out.parent / "report_figs"
    figs.mkdir(parents=True, exist_ok=True)
    figures = []

    def add_fig(title, fig, name):
        save_fig(fig, figs / name)
        plt.close(fig)
        figures.append((title, f"report_figs/{name}"))

    draw_topology(figs / "topology_top.png")
    figures.append(("Top die ring topology", "report_figs/topology_top.png"))
    draw_bottom_topology(figs / "topology_bottom.png")
    figures.append(("Bottom die topology", "report_figs/topology_bottom.png"))
    draw_bottom_topology_detail(figs / "topology_bottom_detail.png")
    figures.append(("Bottom die port mapping", "report_figs/topology_bottom_detail.png"))

    rows = []
    for key, data in labeled:
        lasts = [float(r.get("last_done_ns") or 0) for r in data["summary"] if int(r.get("group") or 0) <= 11]
        firsts = [float(r.get("first_issue_ns") or 0) for r in data["summary"] if int(r.get("group") or 0) <= 11]
        traffic = data["stage_sum"].get("traffic", {})
        bytes_done = float(traffic.get("bytes") or 0)
        ms = global_makespan(data["summary"])
        fcb = 0
        for rec in data.get("die_ring") or []:
            fcb += int(rec.get("fc_blocked") or 0)
        if not fcb:
            fcb = fc_blocked_total(data)
        rows.append({
            "key": key or data.get("label") or data["path"].name,
            "name": soc_scheme_name(data),
            "data": data,
            "op": data.get("op") or "read",
            "scheme": data.get("cc_scheme") or "none",
            "makespan": ms,
            "spread": (max(lasts) - min(lasts)) if lasts else 0.0,
            "gbps": (bytes_done / ms) if ms else 0.0,
            "done": traffic.get("done"),
            "accepted": traffic.get("accepted"),
            "fc_blocked": fcb,
            "dbid_wait": dbid_avg_wait(data),
            "rx_rsp": aic_rx_rsp(data),
            "abort": data["stage_sum"].get("abort_note", ""),
            "ticks": data["stage_sum"].get("ticks"),
            "dbid_read_depth": data.get("dbid_read_depth"),
        })

    by_op = {"read": [r for r in rows if r["op"] == "read"],
             "write": [r for r in rows if r["op"] == "write"]}

    for op, items in by_op.items():
        if not items:
            continue
        fig, ax = plt.subplots(figsize=(7.4, 4.2))
        ax.bar(range(len(items)), [r["makespan"] for r in items],
               color=[SCHEME_COLOR.get(r["scheme"], "#277da1") for r in items])
        ax.set_xticks(range(len(items)))
        ax.set_xticklabels([r["name"] for r in items], rotation=20, ha="right")
        ax.set_ylabel("makespan (ns)")
        ax.set_title(f"{op} makespan, 12 top + 2 bottom")
        add_fig(f"{op} makespan", fig, f"soc_{op}_makespan.png")

        fig, ax = plt.subplots(figsize=(7.4, 4.2))
        ax.bar(range(len(items)), [r["spread"] for r in items],
               color=[SCHEME_COLOR.get(r["scheme"], "#f3722c") for r in items])
        ax.set_xticks(range(len(items)))
        ax.set_xticklabels([r["name"] for r in items], rotation=20, ha="right")
        ax.set_ylabel("max last_done − min last_done (ns)")
        ax.set_title(f"{op} finish spread across 12 top dies")
        add_fig(f"{op} die spread", fig, f"soc_{op}_spread.png")

        xmax = ymax = 0.0
        for r in items:
            for rec in r["data"]["progress"]:
                if int(rec["group"]) <= 11:
                    xmax = max(xmax, float(rec["time_ns"]))
                    ymax = max(ymax, float(rec["bytes_done"]))

        def draw_die_curves(ax, data, title):
            groups = {}
            for rec in data["progress"]:
                g = int(rec["group"])
                if g <= 11:
                    groups.setdefault(g, []).append(rec)
            for g, recs in sorted(groups.items()):
                ax.plot([float(x["time_ns"]) for x in recs],
                        [int(x["bytes_done"]) for x in recs], lw=1.1, label=f"T{g}")
            ax.set_title(title, fontsize=8)
            ax.set_xlim(0, xmax * 1.02 if xmax else 1)
            ax.set_ylim(0, ymax * 1.05 if ymax else 1)
            ax.set_xlabel("time (ns)", fontsize=7)
            ax.set_ylabel("bytes done", fontsize=7)
            ax.tick_params(labelsize=6)
            ax.grid(True, alpha=0.25)

        n = len(items)
        fig, axes = plt.subplots(1, n, figsize=(4.0 * n, 3.4), squeeze=False)
        for i, r in enumerate(items):
            draw_die_curves(axes[0][i], r["data"], r["name"])
        fig.suptitle(f"{op}: 12 top-die completion (shared axes)")
        fig.tight_layout()
        add_fig(f"{op} completion overview", fig, f"soc_{op}_overview.png")

        for r in items:
            fig, ax = plt.subplots(figsize=(7.4, 4.2))
            draw_die_curves(ax, r["data"], f"{op} {r['name']}")
            ax.legend(ncol=4, fontsize=6, loc="lower right")
            add_fig(f"{op} {r['name']} completion", fig, f"{r['key']}_completion.png")

        fig, ax = plt.subplots(figsize=(7.6, 4.4))
        best = min(items, key=lambda r: r["makespan"] or 1e18)
        for r in items:
            groups = {}
            for rec in r["data"]["progress"]:
                g = int(rec["group"])
                if g <= 11:
                    groups.setdefault(g, []).append(rec)
            for g, recs in sorted(groups.items()):
                ax.plot([float(x["time_ns"]) for x in recs],
                        [int(x["bytes_done"]) for x in recs],
                        color=SCHEME_COLOR.get(r["scheme"], "#333"),
                        alpha=0.25 if r is not best else 0.85, lw=1.0,
                        label=r["name"] if g == 0 else None)
        ax.set_xlabel("time (ns)")
        ax.set_ylabel("bytes done")
        ax.set_title(f"{op}: scheme overlay (T0 labeled)")
        ax.legend(fontsize=8)
        add_fig(f"{op} overlay", fig, f"soc_{op}_overlay.png")

        for r in items:
            if r["scheme"] != "deficit":
                continue
            stats = r["data"].get("cc_stats") or []
            if not stats:
                continue
            fig, ax = plt.subplots(figsize=(8.4, 4.2))
            dies = sorted({int(s.get("die") or 0) for s in stats})
            for die in dies[:4]:
                xs, ys, mean = [], [], []
                for rec in stats:
                    if int(rec.get("die") or -1) != die or int(rec.get("member") or 0) != 0:
                        continue
                    xs.append(float(rec.get("noc_cycle") or 0))
                    ys.append(float(rec.get("inject_succ") or 0))
                    mean.append(float(rec.get("mean") or 0))
                if xs:
                    ax.plot(xs, ys, lw=0.9, label=f"die{die} m0")
                    ax.plot(xs, mean, lw=1.0, ls="--", label=f"die{die} mean")
            ax.set_xlabel("NoC cycle")
            ax.set_ylabel("window inject_succ")
            ax.set_title(f"{op} {r['name']} deficit snapshot")
            ax.legend(fontsize=6, ncol=2)
            add_fig(f"{op} {r['name']} deficit", fig, f"{r['key']}_deficit.png")

        for r in items:
            if r["scheme"] != "dbid":
                continue
            grants = [0] * 120
            waits = {}
            for rec in r["data"].get("dbid_stats") or []:
                src = int(rec.get("src_core") or -1)
                if 0 <= src < 120:
                    grants[src] += int(rec.get("grants") or 0)
                raw = rec.get("raw")
                if raw not in waits:
                    issued = int(rec.get("grants_issued") or 0)
                    wait = float(rec.get("wait_sum") or 0)
                    waits[raw] = (wait / issued) if issued else 0.0
            heat = [[grants[d * 10 + c] for c in range(10)] for d in range(12)]
            fig, ax = plt.subplots(figsize=(7.2, 4.6))
            im = ax.imshow(heat, aspect="auto", cmap="Oranges")
            ax.set_xticks(range(10))
            ax.set_xticklabels([f"C{c}" for c in range(10)], fontsize=7)
            ax.set_yticks(range(12))
            ax.set_yticklabels([f"T{d}" for d in range(12)], fontsize=7)
            ax.set_title(f"{op} {r['name']} grants by source")
            fig.colorbar(im, ax=ax, shrink=0.8)
            add_fig(f"{op} {r['name']} DBID grants", fig, f"{r['key']}_dbid_grants.png")
            fig, ax = plt.subplots(figsize=(7.2, 3.6))
            vals = list(waits.values())
            if vals:
                ax.hist(vals, bins=min(24, max(6, len(vals) // 4)), color="#f3722c")
            ax.set_xlabel("mean grant wait (ticks)")
            ax.set_ylabel("HA count")
            ax.set_title(f"{op} {r['name']} DBID wait")
            add_fig(f"{op} {r['name']} DBID wait", fig, f"{r['key']}_dbid_wait.png")

    html = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Full SoC congestion compare</title>",
        "<style>body{font-family:sans-serif;max-width:1180px;margin:24px auto;color:#133}",
        "table{border-collapse:collapse;width:100%;margin:12px 0}td,th{border:1px solid #9aa;padding:6px}",
        "th{background:#edf2f4}.bad{background:#f8d7da}.ok{background:#d8f3dc}",
        "img{max-width:100%;border:1px solid #ccc;margin:8px 0}",
        "code{background:#f4f1ea;padding:1px 4px}</style></head><body>",
        "<h1>Full SoC: source FC / DBID / deficit on 12 top + 2 bottom</h1>",
        "<p>120 AI cores issue uniform 512 B transactions to the home bottom HA. "
        "Makespan is <b>max(last_done) − min(first_issue)</b> across the 12 top dies. "
        "Curves are one line per top die. Original <code>src/</code> hashes {}.</p>".format(
            "match" if hash_ok else "CHANGED"),
        "<h2>1. Hardware setup</h2>",
        "<table>",
        "<tr><th>item</th><th>value</th></tr>",
        "<tr><td>dies</td><td>top 0-11 (2 isolated 21-CS HRings each); bottom 12 (tops 0-5), bottom 13 (tops 6-11)</td></tr>",
        "<tr><td>bottom rings</td><td>12 H (24-25 CS) + 16 V (33-38 CS); 192 ConnectPoints, H CS = (V-12) mod H_CS, V CS = H mod V_CS</td></tr>",
        "<tr><td>ports / top</td><td>20 AIC, 16 COC, 5 3DIO (0x100-0x104, DOWN on AIC CS)</td></tr>",
        "<tr><td>ports / bottom</td><td>96 HA 1x2 (0x200-0x25f), 32 D2D, 10 D2U, 64 3DIO, STARS 0x280</td></tr>",
        "<tr><td>clocks</td><td>top 2.5 GHz / 0.4 ns; bottom 1.8 GHz; harness tick 0.2 ns</td></tr>",
        "<tr><td>3DIO + Mux3dio</td><td>5 links/top; rx_tx_buffer 5, pipe 20, afifo_latency 6, occupancy 45, hop_delay 26</td></tr>",
        "<tr><td>write path</td><td>AIC REQ+8 DAT → 3DIO → Mux → bottom → HA; HA returns Comp RSP</td></tr>",
        "<tr><td>read path</td><td>AIC REQ → HA; HA injects 8 DAT back through Mux/3DIO</td></tr>",
        "<tr><td>workload</td><td>txns_per_pair 4 × 96 HA × 120 cores = 46080 txns, 512 B, outstanding 512</td></tr>",
        "<tr><td>srcfc</td><td>Read: Dat r112/c2/s3 on top+bottom. Write: top Dat + AIC tokens "
        "held at 112/128 on the FC bus (CSV token bucket livelocks across 3DIO)</td></tr>",
        "<tr><td>DBID write</td><td>depth 8, fcfs; REQ → DBID RSP → 8 DAT → Comp</td></tr>",
        "<tr><td>DBID read</td><td>HA-local return admission (no extra flit), "
        "dbid_read_depth={} (not a CHI handshake)</td></tr>".format(
            next((r.get("dbid_read_depth") for r in rows if r["scheme"] == "dbid"), 2)),
        "<tr><td>deficit</td><td>write: 12 top-die domains × 10 cores; read: 2 bottom-die domains × 96 HA</td></tr>",
        "</table>",
        "<img src='report_figs/topology_top.png' alt='top topology'>",
        "<img src='report_figs/topology_bottom.png' alt='bottom topology'>",
        "<details><summary>展开 Bottom die 端口与 CS 映射明细</summary>"
        "<img src='report_figs/topology_bottom_detail.png' alt='bottom topology detail'></details>",
        "<h2>2. Harness-layer modeling</h2>",
        "<p><code>src/*.cpp</code> and <code>include/*.h</code> stay provenance-locked. "
        "DBID and deficit live in <code>tests/soc_sim/</code>. "
        "Read-side DBID is local HA admission, not a CHI DBID handshake. "
        "Deficit broadcast is a delayed, 6-bit model of extra FC-bus bits, not a real flit. "
        "<code>g_bottom_dat_cap_each = 96</code> is the existing livelock guard and stacks with read DBID depth. "
        "Write source-FC (CSV token bucket on AIC Dat, with or without bottom Dat overlay) "
        "stops completing after a few thousand transactions on the 3DIO path and hits the "
        "400000-tick ceiling; read source-FC completes.</p>",
        "<h2>3. Summary</h2>",
        "<table><tr><th>label</th><th>op</th><th>scheme</th><th>done</th><th>accepted</th>"
        "<th>makespan ns</th><th>die spread ns</th><th>GB/s</th><th>fc_blocked</th>"
        "<th>DBID wait</th><th>AIC rx_rsp</th><th>ticks</th><th>abort</th></tr>",
    ]
    for r in rows:
        html.append(
            "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td>"
            "<td>{:.1f}</td><td>{:.1f}</td><td>{:.1f}</td><td>{}</td><td>{:.2f}</td>"
            "<td>{}</td><td>{}</td><td>{}</td></tr>".format(
                html_escape(r["key"]), html_escape(r["op"]), html_escape(r["name"]),
                r["done"], r["accepted"], r["makespan"], r["spread"], r["gbps"],
                r["fc_blocked"], r["dbid_wait"], r["rx_rsp"], r["ticks"],
                html_escape(r["abort"])))
    html.append("</table>")
    html.append("<img src='report_figs/soc_read_makespan.png' alt='read makespan'>")
    html.append("<img src='report_figs/soc_write_makespan.png' alt='write makespan'>")
    html.append("<h2>4. Per-top-die completion</h2>")
    for op in ("read", "write"):
        if not by_op[op]:
            continue
        html.append(f"<h3>{op}</h3>")
        html.append(f"<img src='report_figs/soc_{op}_overview.png' alt='{op} overview'>")
        html.append(f"<img src='report_figs/soc_{op}_overlay.png' alt='{op} overlay'>")
        for r in by_op[op]:
            html.append(f"<h4>{html_escape(r['name'])}</h4>")
            html.append(f"<img src='report_figs/{html_escape(r['key'])}_completion.png' alt='completion'>")
        html.append("<table><tr><th>top die</th>")
        for r in by_op[op]:
            html.append(f"<th>{html_escape(r['name'])}</th>")
        html.append("</tr>")
        for g in range(12):
            html.append(f"<tr><td>T{g}</td>")
            for r in by_op[op]:
                html.append("<td>{:.1f}</td>".format(core_finish(r["data"], g)))
            html.append("</tr>")
        html.append("</table>")
    html.append("<h2>5. On-ring / off-ring by die</h2>")
    for r in rows:
        if not r["data"].get("die_ring"):
            continue
        html.append(f"<h3>{html_escape(r['key'])}</h3>")
        html.append("<table><tr><th>die</th><th>role</th><th>core</th><th>inject succ</th>"
                    "<th>fc blocked</th><th>tx_req</th><th>tx_dat</th><th>rx_rsp</th></tr>")
        for rec in r["data"]["die_ring"]:
            if rec.get("role") == "aic" or (rec.get("role") == "ha" and int(rec.get("core") or 0) % 16 == 0):
                html.append(
                    "<tr><td>{die}</td><td>{role}</td><td>{core}</td><td>{inject_succ}</td>"
                    "<td>{fc_blocked}</td><td>{tx_req}</td><td>{tx_dat}</td><td>{rx_rsp}</td></tr>".format(
                        **{k: rec.get(k, "") for k in
                           ("die", "role", "core", "inject_succ", "fc_blocked",
                            "tx_req", "tx_dat", "rx_rsp")}))
        html.append("</table>")
    html.append("<h2>6. Deficit timelines</h2>")
    for r in rows:
        if r["scheme"] == "deficit":
            html.append(f"<h3>{html_escape(r['key'])}</h3>")
            html.append(f"<img src='report_figs/{html_escape(r['key'])}_deficit.png' alt='deficit'>")
    html.append("<h2>7. DBID grants and wait</h2>")
    html.append("<p>Write DBID is a real RSP handshake (AIC rx_rsp should be 2×txns). "
                "Read DBID only reorders/limits HA return DAT; it does not emit extra flits.</p>")
    for r in rows:
        if r["scheme"] != "dbid":
            continue
        html.append(f"<h3>{html_escape(r['key'])}</h3>")
        html.append(f"<img src='report_figs/{html_escape(r['key'])}_dbid_grants.png' alt='dbid grants'>")
        html.append(f"<img src='report_figs/{html_escape(r['key'])}_dbid_wait.png' alt='dbid wait'>")
    html.append("<h2>8. Provenance</h2><table><tr><th>Original file</th><th>SHA-256</th></tr>")
    for item in manifest["files"]:
        ok = hashes[item["path"]] == item["sha256"]
        html.append(f"<tr class='{'ok' if ok else 'bad'}'><td>{item['path']}</td>"
                    f"<td>{'unchanged' if ok else 'CHANGED'}</td></tr>")
    html.append("</table>")
    html.append("<h2>9. All figures</h2>")
    for title, rel in figures:
        html.append(f"<h3>{html_escape(title)}</h3><img src='{rel}' alt='{html_escape(title)}'>")
    html.append("</body></html>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(html))
    print("Report: " + str(out), flush=True)
    return 0


SWEEP_EXPECTED_TXNS = 11520


def flatten_dict(value, prefix=""):
    out = {}
    if not isinstance(value, dict):
        return out
    for key, item in value.items():
        name = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(item, dict):
            out.update(flatten_dict(item, name))
        elif not isinstance(item, (list, tuple)):
            out[name] = item
    return out


def sweep_value(data, *names):
    flat = {}
    flat.update(flatten_dict(data.get("assumptions") or {}))
    flat.update(flatten_dict(data.get("stage_sum") or {}))
    flat.update(flatten_dict(data.get("meta") or {}))
    wanted = {str(name).lower().replace("-", "_") for name in names}
    for key, value in reversed(list(flat.items())):
        leaf = key.rsplit(".", 1)[-1].lower().replace("-", "_")
        if leaf in wanted:
            return value
    return None


def sweep_stage(label, data):
    """Classify planned and ad-hoc sweep labels without requiring one spelling."""
    explicit = sweep_value(data, "sweep_stage", "report_stage", "experiment_stage", "category")
    explicit_text = str(explicit or "").lower().replace("-", "_")
    if explicit_text.startswith("s4"):
        return "tag optimization"
    if explicit_text.startswith("s3"):
        return "deficit"
    if explicit_text.startswith("s2"):
        return "DBID"
    if explicit_text.startswith("s1"):
        return "cap sensitivity"
    text = " ".join(str(x) for x in (
        label, data.get("label"), explicit, data.get("cc_scheme"),
    ) if x is not None).lower().replace("-", "_")
    if "cap" in text or "reserve_slot" in text or "maxreserve" in text:
        return "cap sensitivity"
    if "dbid" in text:
        return "DBID"
    if "deficit" in text or "_def_" in f"_{text}_":
        return "deficit"
    if any(word in text for word in ("baseline", "base_", "_base", "off")):
        return "baseline"
    if (data.get("cc_scheme") or "none") in ("none", "off"):
        return "baseline"
    return str(explicit) if explicit else "other"


def sweep_status(data):
    traffic = data.get("stage_sum", {}).get("traffic") or {}
    done = traffic.get("done")
    try:
        done_i = int(done)
    except (TypeError, ValueError):
        done_i = None
    abort = str(data.get("stage_sum", {}).get("abort_note") or "").strip()
    result_codes = []
    for result in data.get("meta", {}).get("results") or []:
        if isinstance(result, dict) and result.get("returncode") is not None:
            try:
                result_codes.append(int(result["returncode"]))
            except (TypeError, ValueError):
                result_codes.append(1)
    reasons = []
    if not data["path"].exists():
        reasons.append("目录不存在")
    if not data.get("stage"):
        reasons.append("没有输出阶段")
    if not data.get("summary"):
        reasons.append("没有分组汇总")
    if done_i != SWEEP_EXPECTED_TXNS:
        reasons.append("完成数未知" if done_i is None
                       else f"仅完成 {done_i}/{SWEEP_EXPECTED_TXNS}")
    if abort:
        reasons.append(abort)
    if any(code != 0 for code in result_codes):
        reasons.append("进程返回码非零")
    return not reasons, done_i, "; ".join(dict.fromkeys(reasons))


def safe_figure_name(text):
    name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(text))
    return name.strip("_") or "run"


AREA_PROXY_DENOM = 100000.0
SWEEP_STAGE_CN = {
    "baseline": "基线",
    "cap sensitivity": "容量护栏敏感性",
    "DBID": "DBID 目的端调度",
    "deficit": "赤字流控",
    "tag optimization": "i-tag / e-tag / 预留槽优化",
    "other": "其他",
}
SWEEP_FAMILY_CN = {
    "FC off": "FC 关闭",
    "Source FC": "源端流控",
    "DBID": "DBID",
    "Deficit": "赤字流控",
    "Tag tuning": "Tag 参数优化",
    "DBID + tag tuning": "DBID + Tag 优化",
    "Deficit + tag tuning": "赤字流控 + Tag 优化",
}


def sweep_scheme_family(row):
    data = row["data"]
    cc = str(data.get("cc_scheme") or sweep_value(data, "cc_scheme") or "none").lower()
    tagged = row.get("stage") == "tag optimization"
    if cc == "dbid":
        return "DBID + tag tuning" if tagged else "DBID"
    if cc == "deficit":
        return "Deficit + tag tuning" if tagged else "Deficit"
    if cc == "srcfc":
        return "Source FC"
    if tagged:
        return "Tag tuning"
    return "FC off"


def sweep_area_proxy(row):
    """Weighted bit-equivalent area model; base NoC is normalized to 1.0."""
    data = row["data"]
    op = row.get("op", "read")
    cc = str(data.get("cc_scheme") or sweep_value(data, "cc_scheme") or "none").lower()
    members = 96 if op == "read" else 60
    weighted_bits = 0.0
    if cc == "srcfc":
        # Per-source token/credit state, add/compare logic, and FC payload handling.
        weighted_bits += members * (24 + 16 + 6)
    elif cc == "dbid":
        depth_name = "dbid_read_depth" if op == "read" else "dbid_depth"
        depth = max(1, int(sweep_value(data, depth_name) or 1))
        policy = str(sweep_value(data, "dbid_policy") or "fcfs").lower()
        # 96 HA-local queues. An entry represents txn/source/hop/age state.
        weighted_bits += 96 * depth * 80
        weighted_bits += 96 * (48 + max(1, depth.bit_length()) * 8)
        if policy == "rr":
            weighted_bits += 96 * 7
        elif policy == "far":
            weighted_bits += 96 * depth * 12
        elif policy == "maxdef":
            weighted_bits += 96 * (128 * 12 + depth * 16)
    elif cc == "deficit":
        bits = max(1, int(sweep_value(data, "deficit_bits") or 6))
        delay = max(0, int(sweep_value(data, "deficit_delay") or 0))
        law = str(sweep_value(data, "deficit_law") or "drr").lower()
        # Token gate + per-member counters/deficit/rate state + delayed FC payload.
        weighted_bits += members * 40
        weighted_bits += members * 120
        weighted_bits += members * bits * max(1, delay)
        weighted_bits += members * (48 if law == "prop" else 32 if law == "drr" else 16)
    # i/e-tag thresholds and reserved slots configure hardware already present in
    # this NoC setup, so tag-only parameter changes add no proxy area.
    return 1.0 + weighted_bits / AREA_PROXY_DENOM


def pareto_front(rows):
    front = []
    for row in rows:
        dominated = any(
            other["area_proxy"] <= row["area_proxy"]
            and other["makespan"] <= row["makespan"]
            and (other["area_proxy"] < row["area_proxy"]
                 or other["makespan"] < row["makespan"])
            for other in rows if other is not row
        )
        if not dominated:
            front.append(row)
    return sorted(front, key=lambda r: (r["area_proxy"], r["makespan"]))


def emit_sweep_report(labeled, out: Path, hash_ok, hashes, manifest):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    figs = out.parent / "report_figs"
    figs.mkdir(parents=True, exist_ok=True)
    figures = []

    def add_fig(title, fig, name):
        save_fig(fig, figs / name)
        plt.close(fig)
        figures.append((title, f"report_figs/{name}"))

    draw_topology(figs / "sweep_topology_top.png")
    figures.append(("Top die 拓扑", "report_figs/sweep_topology_top.png"))
    draw_bottom_topology(figs / "sweep_topology_bottom.png")
    figures.append(("Bottom die 拓扑", "report_figs/sweep_topology_bottom.png"))
    draw_bottom_topology_detail(figs / "sweep_topology_bottom_detail.png")
    figures.append(("Bottom die 端口映射明细",
                    "report_figs/sweep_topology_bottom_detail.png"))

    rows = []
    for supplied_label, data in labeled:
        label = supplied_label or data.get("label") or data["path"].name
        valid, done, failure = sweep_status(data)
        traffic = data.get("stage_sum", {}).get("traffic") or {}
        try:
            bytes_done = float(traffic.get("bytes") or 0)
        except (TypeError, ValueError):
            bytes_done = 0.0
        ms = global_makespan(data.get("summary") or [])
        rows.append({
            "label": label,
            "file_key": safe_figure_name(label),
            "data": data,
            "stage": sweep_stage(label, data),
            "op": str(data.get("op") or sweep_value(data, "op") or "read").lower(),
            "makespan": ms,
            "valid": bool(valid and ms > 0),
            "done": done,
            "failure": failure or ("makespan 为零" if not ms else ""),
            "gbps": bytes_done / ms if ms else 0.0,
        })
    for row in rows:
        row["scheme_family"] = sweep_scheme_family(row)
        row["area_proxy"] = sweep_area_proxy(row)

    stage_order = {
        "baseline": 0, "cap sensitivity": 1, "DBID": 2,
        "deficit": 3, "tag optimization": 4, "other": 5,
    }
    rows.sort(key=lambda r: (
        stage_order.get(r["stage"], 99), r["op"],
        0 if r["valid"] else 1, r["makespan"] if r["valid"] else float("inf"),
        r["label"],
    ))

    by_stage = {}
    for row in rows:
        by_stage.setdefault(row["stage"], []).append(row)

    for stage, items in by_stage.items():
        valid_items = [r for r in items if r["valid"]]
        if not valid_items:
            continue
        ordered = sorted(valid_items, key=lambda r: r["makespan"])
        fig, ax = plt.subplots(figsize=(max(7.2, 0.5 * len(ordered) + 2), 4.2))
        ax.bar(range(len(ordered)), [r["makespan"] for r in ordered],
               color=[SCHEME_COLOR.get(r["data"].get("cc_scheme"), "#277da1") for r in ordered])
        ax.set_xticks(range(len(ordered)))
        ax.set_xticklabels([r["label"] for r in ordered], rotation=35, ha="right", fontsize=7)
        ax.set_ylabel("完成时间 makespan（ns）")
        ax.set_title(f"{SWEEP_STAGE_CN.get(stage, stage)}：有效配置按完成时间排序")
        add_fig(f"{SWEEP_STAGE_CN.get(stage, stage)}完成时间",
                fig, f"sweep_{safe_figure_name(stage)}_makespan.png")

    cap_rows = by_stage.get("cap sensitivity", [])
    if cap_rows:
        fig, ax = plt.subplots(figsize=(max(7.2, 0.55 * len(cap_rows) + 2), 4.2))
        vals = [r["makespan"] if r["valid"] else 0 for r in cap_rows]
        ax.bar(range(len(cap_rows)), vals,
               color=["#277da1" if r["valid"] else "#d3d3d3" for r in cap_rows])
        ax.set_xticks(range(len(cap_rows)))
        ax.set_xticklabels([r["label"] for r in cap_rows], rotation=35, ha="right", fontsize=7)
        ax.set_ylabel("完成时间（ns；0 表示无效）")
        ax.set_title("Bottom DAT 容量护栏敏感性")
        add_fig("容量护栏敏感性", fig, "sweep_cap_sensitivity.png")

    dbid_rows = [r for r in rows if r["stage"] == "DBID" and r["valid"]]
    if dbid_rows:
        policies = sorted({str(sweep_value(r["data"], "dbid_policy") or "unspecified") for r in dbid_rows})
        fig, ax = plt.subplots(figsize=(7.4, 4.4))
        for policy in policies:
            items = [r for r in dbid_rows
                     if str(sweep_value(r["data"], "dbid_policy") or "unspecified") == policy]
            items.sort(key=lambda r: float(sweep_value(
                r["data"], "dbid_read_depth", "dbid_depth") or 0))
            ax.plot(
                [float(sweep_value(r["data"], "dbid_read_depth", "dbid_depth") or 0)
                 for r in items],
                [r["makespan"] for r in items], "o-", label=policy)
        ax.set_xlabel("DBID 深度（读操作优先显示 read_depth）")
        ax.set_ylabel("完成时间 makespan（ns）")
        ax.set_title("DBID 深度与调度策略")
        ax.legend(fontsize=8)
        ax.grid(True, alpha=0.25)
        add_fig("DBID 深度与调度策略", fig, "sweep_dbid_depth_policy.png")

    deficit_rows = [r for r in rows if r["stage"] == "deficit" and r["valid"]]
    if deficit_rows:
        ordered = sorted(deficit_rows, key=lambda r: r["makespan"])
        labels = []
        for r in ordered:
            d = r["data"]
            labels.append("{} w{} d{} b{}".format(
                sweep_value(d, "deficit_law") or "?",
                sweep_value(d, "deficit_window") or "?",
                sweep_value(d, "deficit_delay") or "?",
                sweep_value(d, "deficit_bits") or "?"))
        fig, ax = plt.subplots(figsize=(max(7.2, 0.55 * len(ordered) + 2), 4.2))
        ax.bar(range(len(ordered)), [r["makespan"] for r in ordered], color="#90be6d")
        ax.set_xticks(range(len(ordered)))
        ax.set_xticklabels(labels, rotation=35, ha="right", fontsize=7)
        ax.set_ylabel("完成时间 makespan（ns）")
        ax.set_title("赤字流控参数敏感性")
        add_fig("赤字流控参数", fig, "sweep_deficit_parameters.png")

    pareto_rows = {}
    pareto_fronts = {}
    family_colors = {
        "FC off": "#6c757d",
        "Source FC": "#f8961e",
        "DBID": "#277da1",
        "Deficit": "#90be6d",
        "Tag tuning": "#f9844a",
        "DBID + tag tuning": "#577590",
        "Deficit + tag tuning": "#43aa8b",
    }
    for op in ("read", "write"):
        representatives = []
        families = sorted({r["scheme_family"] for r in rows
                           if r["op"] == op and r["valid"]})
        for family in families:
            candidates = [r for r in rows if r["op"] == op and r["valid"]
                          and r["scheme_family"] == family]
            if candidates:
                representatives.append(min(candidates, key=lambda r: r["makespan"]))
        pareto_rows[op] = representatives
        pareto_fronts[op] = pareto_front(representatives)
        if representatives:
            fig, ax = plt.subplots(figsize=(8.0, 5.0))
            for row in representatives:
                on_front = row in pareto_fronts[op]
                ax.scatter(
                    row["area_proxy"], row["makespan"],
                    s=90 if on_front else 55,
                    marker="D" if on_front else "o",
                    color=family_colors.get(row["scheme_family"], "#277da1"),
                    edgecolor="black" if on_front else "none",
                    zorder=3)
                ax.annotate(
                    SWEEP_FAMILY_CN.get(row["scheme_family"], row["scheme_family"]),
                    (row["area_proxy"], row["makespan"]),
                    xytext=(5, 5), textcoords="offset points", fontsize=8)
            front = pareto_fronts[op]
            if len(front) > 1:
                ax.plot([r["area_proxy"] for r in front],
                        [r["makespan"] for r in front],
                        color="#d00000", lw=1.5, linestyle="--", label="Pareto 前沿")
                ax.legend(fontsize=8)
            ax.set_xlabel("归一化实现面积估算（FC 关闭 = 1.0）")
            ax.set_ylabel("完成时间 makespan（ns）")
            ax.set_title(f"{'读' if op == 'read' else '写'}：完成时间—面积 Pareto 前沿")
            ax.grid(True, alpha=0.25)
            add_fig(f"{'读' if op == 'read' else '写'}完成时间—面积 Pareto 前沿",
                    fig, f"sweep_pareto_{op}.png")

    off_by_op = {}
    for op in ("read", "write"):
        candidates = [
            r for r in rows
            if r["op"] == op and r["valid"] and r["stage"] == "cap sensitivity"
            and "off" in r["label"].lower()
        ]
        if not candidates:
            candidates = [
                r for r in rows
                if r["op"] == op and r["valid"]
                and ((r["data"].get("cc_scheme") or "none") in ("none", "off")
                     or "off" in r["label"].lower())
            ]
        if candidates:
            off_by_op[op] = min(candidates, key=lambda r: r["makespan"])

    winners = []
    for stage, items in by_stage.items():
        for op in ("read", "write"):
            candidates = [r for r in items if r["op"] == op and r["valid"]]
            if candidates:
                winners.append(min(candidates, key=lambda r: r["makespan"]))
    curve_rows = []
    seen = set()
    for row in list(off_by_op.values()) + winners:
        if row["label"] not in seen and row["data"].get("progress"):
            curve_rows.append(row)
            seen.add(row["label"])
    for row in curve_rows:
        fig, ax = plt.subplots(figsize=(7.6, 4.3))
        groups = {}
        for rec in row["data"]["progress"]:
            try:
                group = int(rec["group"])
                if 0 <= group < 6:
                    groups.setdefault(group, []).append(rec)
            except (KeyError, TypeError, ValueError):
                continue
        for group, recs in sorted(groups.items()):
            recs.sort(key=lambda rec: float(rec.get("time_ns") or 0))
            ax.plot([float(rec.get("time_ns") or 0) for rec in recs],
                    [int(rec.get("bytes_done") or 0) for rec in recs],
                    lw=1.2, label=f"T{group}")
        ax.set_xlabel("时间（ns）")
        ax.set_ylabel("已完成字节数")
        op_cn = "读" if row["op"] == "read" else "写"
        ax.set_title(f"{op_cn} {SWEEP_STAGE_CN.get(row['stage'], row['stage'])}最优：{row['label']}")
        ax.legend(ncol=3, fontsize=8)
        ax.grid(True, alpha=0.25)
        add_fig(f"{row['label']} 按 top die 分组的完成曲线", fig,
                f"sweep_{row['file_key']}_completion.png")

    def delta(base, value):
        return "" if not base else f"{100.0 * (value - base) / base:+.1f}%"

    html = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>6 Top + 1 Bottom SoC 参数扫描报告</title>",
        "<style>body{font-family:sans-serif;max-width:1180px;margin:24px auto;color:#133}",
        "table{border-collapse:collapse;width:100%;margin:12px 0}td,th{border:1px solid #9aa;padding:6px}",
        "th{background:#edf2f4}.bad{background:#f8d7da}.ok{background:#d8f3dc}",
        ".cards{display:flex;gap:12px;flex-wrap:wrap}.card{border:1px solid #9aa;padding:12px;min-width:240px}",
        "img{max-width:100%;border:1px solid #ccc;margin:8px 0}",
        "code{background:#f4f1ea;padding:1px 4px}</style></head><body>",
        "<h1>6 Top + 1 Bottom SoC 参数扫描报告</h1>",
        "<h2>1. 实验配置</h2>",
        "<p>一个 bottom die 服务六个 top die。工作负载为 "
        "<code>txns_per_pair=2</code>: 6 tops × 10 cores × 96 HA × 2 = "
        "<b>11520 笔事务</b>，完成进度按 top die T0–T5 分组。仅当 11520 笔事务全部完成、"
        "存在分组汇总、进程成功退出且 makespan 非零时，才将该次仿真判定为有效。</p>",
        "<img src='report_figs/sweep_topology_top.png' alt='top topology'>",
        "<img src='report_figs/sweep_topology_bottom.png' alt='bottom topology'>",
        "<details><summary>展开 Bottom die 端口与 CS 映射明细</summary>"
        "<img src='report_figs/sweep_topology_bottom_detail.png' "
        "alt='bottom topology detail'></details>",
        "<p><b>Bottom 拓扑核对：</b>12 条 H-ring 与 16 条 V-ring 全交叉形成 192 个 "
        "ConnectPoint。HA 0x200–0x25f 分成 16 组，每组 6 个，以 1×2 UP 端口连接相邻 "
        "V-ring。Top T0–T5 各有 5 个本地 3DIO 端口 0x100–0x104，经 "
        "<code>Soc::wire_mux</code> 映射到 bottom 端口 0x100–0x11d；图中已逐点标出 "
        "bottom 端口号、V-ring 对和 CS 编号。</p>",
        "<h2>2. 拥塞控制方案及代码对应</h2>",
        "<h3>FC 关闭 / 容量护栏</h3>",
        "<p>不使用拥塞调度器限制注入。bottom DAT 在途上限只是仿真防活锁护栏，"
        "并非硬件拥塞控制方案。对 96/192/384 的扫描表明，cap=96 会掩盖读侧策略差异，"
        "因此读比较采用 cap=384，写比较保留 cap=96。</p>",
        "<h3>源端流控（Source FC）</h3>",
        "<p>源 NI 注入前消耗令牌桶额度，并通过已有 FC 通路获得反馈；既有默认参数为 "
        "rate=112/128、credit=2、spread=3。该方案能减少无效注入尝试，但写流量的控制环"
        "距离 bottom-die 瓶颈较远。本次缩小 SoC 扫描未包含独立 Source-FC 数据点，"
        "因此只说明其机制，不将其放入 Pareto 图。</p>",
        "<h3>DBID 目的端调度</h3>",
        "<p>每个 HA 仅允许有限笔事务并发进入。写操作先获得显式 DBID RSP 授权，"
        "随后 AIC 才发送 8 个 DAT beat；读操作使用 HA 本地返回准入，不额外发送 CHI flit。"
        "depth 控制并发授权数。策略包括 FCFS、轮询、最少服务/max-deficit 和最远源优先。"
        "队列存储随 depth 线性增长，max-deficit 还需要逐源服务计数器。</p>",
        "<h3>赤字流控（Deficit）</h3>",
        "<p>写域在每个 top die 中包含 10 个 AIC 成员；读域在 bottom die 中包含 96 个 HA 成员。"
        "每个窗口结束后，量化服务计数经可配置延迟发布。DRR 会硬阻塞正赤字成员，"
        "Proportional 按赤字缩放速率，Fixed 对高于均值的成员施加 112/128 固定速率。"
        "面积随成员状态、FC 总线位宽及延迟快照数量增长。</p>",
        "<h3>i-tag、e-tag 与 change-ring 预留槽</h3>",
        "<p>i-tag 通过回收返回环槽保护长期无法注入的 NI；e-tag 为长期无法弹出的 flit "
        "预留目的端输出能力；change-ring 预留槽则让 RBRG 或 3DIO 流量优先使用空槽。"
        "这些硬件已存在于当前 NoC 模型中，因此参数调优在面积估算中不增加面积。"
        "部分激进参数会停止推进，报告将其标为无效，而不是当作普通慢点。</p>",
        "<h3>组合方案</h3>",
        "<p>Tag 参数也叠加到当轮最优 DBID/Deficit 配置上。由于没有增加新的 Tag 硬件，"
        "组合方案的面积估算与底层调度器相同。</p>",
        "<h3>方案—实现代码映射</h3>",
        "<table><tr><th>方案</th><th>模型中的核心实现</th><th>本次实验的参数接线</th></tr>",
        "<tr><td>FC 关闭 / 容量护栏</td><td><code>src/TCsHighWay.cpp::tryLocalToWay</code>；"
        "<code>tests/soc_sim/platform/Endpoint.h::bottom_dat_can_inject</code></td>"
        "<td><code>tests/soc_sim/soc.cpp::Soc::configure</code> 设置 "
        "<code>g_bottom_dat_cap_each</code></td></tr>",
        "<tr><td>源端流控</td><td><code>src/TNetworkInterfaceBase.cpp::updateFlowCtrlResult</code>、"
        "<code>updateTokenBucket</code>；<code>src/TCsHighWay.cpp::tryLocalToWay</code> "
        "执行注入门控</td><td><code>tests/soc_sim/soc.cpp::Soc::bind_control</code></td></tr>",
        "<tr><td>DBID</td><td><code>tests/soc_sim/platform/Endpoint.h::schedule_dbid</code> "
        "维护 pending/grant 队列并选择策略</td><td><code>tests/soc_sim/soc_main.cpp</code> "
        "解析 <code>--dbid-*</code>，<code>run_soc.py</code> 生成扫描点</td></tr>",
        "<tr><td>赤字流控</td><td><code>tests/soc_sim/platform/CongestionCtrl.h::apply_law_domain</code> "
        "计算 DRR/Proportional/Fixed，<code>write_tokens</code> 写回门控令牌</td>"
        "<td><code>tests/soc_sim/soc.cpp::Soc::bind_control</code> 建立成员域；"
        "<code>run_soc.py</code> 扫描 law/window/bits/delay/side/min_rate</td></tr>",
        "<tr><td>i-tag</td><td><code>src/TCsHighWay.cpp::tryItagProcess</code></td>"
        "<td><code>tests/soc_sim/gen_config.py</code> 写入 <code>itagThreshold</code></td></tr>",
        "<tr><td>e-tag</td><td><code>src/TReserveState.cpp::tryToTag</code>、"
        "<code>grantReserveSlot</code></td><td><code>tests/soc_sim/gen_config.py</code> "
        "写入 <code>etagReserveCycle</code></td></tr>",
        "<tr><td>change-ring 预留槽</td><td><code>src/TCsHighWay.cpp::tryRbrgSlotProcess</code>、"
        "<code>canUseResvervedSlot</code></td><td><code>tests/soc_sim/gen_config.py</code> 写入 "
        "<code>reservedChangeRingSlot*</code> 和槽号</td></tr></table>",
        "<p>因此，报告中的每类方案名称、扫描参数和结果，均可沿上表追溯到实际执行路径；"
        "报告脚本本身只汇总结果，不重新实现流控算法。</p>",
        "<h2>3. 归一化实现面积模型</h2>",
        "<p>这里使用的是体系结构级<b>面积估算</b>，不是综合结果。FC 关闭归一化为 1.0。"
        "每个状态位计一个加权 bit-equivalent；队列项包含事务、源、hop 和 age 状态；"
        "计数器、加法器、比较器和策略选择器按操作数位宽计入。总和除以 100,000 后加到 1.0。"
        "由于基线 NoC 已包含 Tag 与预留槽机制，调整阈值或槽位不增加面积。</p>",
        "<table><tr><th>方案</th><th>面积估算组成</th><th>主要缩放变量</th></tr>",
        "<tr><td>源端流控</td><td>令牌/额度状态、加法/比较、FC 载荷处理</td><td>受控源数量</td></tr>",
        "<tr><td>DBID</td><td>96 个 HA 队列、授权状态、策略选择器/计数器</td><td>队列深度和策略</td></tr>",
        "<tr><td>赤字流控</td><td>成员计数器、赤字/速率状态、令牌门控、延迟快照</td>"
        "<td>成员数、位宽、延迟和控制律</td></tr>",
        "<tr><td>Tag 参数优化</td><td>已有 i/e-tag 与预留槽硬件</td><td>无增量面积</td></tr></table>",
        "<h2>4. 各操作最优有效配置</h2><div class='cards'>",
    ]
    for op in ("read", "write"):
        candidates = [r for r in rows if r["op"] == op and r["valid"]]
        op_cn = "读" if op == "read" else "写"
        if not candidates:
            html.append(f"<div class='card'><h3>{op_cn}</h3><p>没有有效仿真。</p></div>")
            continue
        best = min(candidates, key=lambda r: r["makespan"])
        off = off_by_op.get(op)
        comparison = (f"相对 FC 关闭：{delta(off['makespan'], best['makespan'])}"
                      if off else "缺少 FC 关闭基线")
        html.append(
            "<div class='card'><h3>{}</h3><b>{}</b><p>{:.1f} ns<br>{}</p></div>".format(
                op_cn, html_escape(best["label"]), best["makespan"],
                comparison))
    html.append("</div>")

    html.append("<h2>5. 完成时间—面积 Pareto 前沿</h2>")
    for op in ("read", "write"):
        op_cn = "读" if op == "read" else "写"
        reps = pareto_rows.get(op, [])
        front_ids = {id(row) for row in pareto_fronts.get(op, [])}
        html.append(f"<h3>{op_cn}</h3>")
        if reps:
            html.append(f"<img src='report_figs/sweep_pareto_{op}.png' "
                        f"alt='{html_escape(op)} makespan-area Pareto'>")
            html.append("<table><tr><th>方案</th><th>代表配置</th>"
                        "<th>面积估算</th><th>makespan（ns）</th><th>Pareto 点</th></tr>")
            for row in sorted(reps, key=lambda r: (r["area_proxy"], r["makespan"])):
                html.append(
                    "<tr class='{}'><td>{}</td><td>{}</td><td>{:.4f}</td>"
                    "<td>{:.1f}</td><td>{}</td></tr>".format(
                        "ok" if id(row) in front_ids else "",
                        html_escape(SWEEP_FAMILY_CN.get(row["scheme_family"],
                                                       row["scheme_family"])),
                        html_escape(row["label"]),
                        row["area_proxy"], row["makespan"],
                        "是" if id(row) in front_ids else "否"))
            html.append("</table>")
        else:
            html.append("<p>没有有效的代表点。</p>")

    html.append("<h2>6. 分阶段扫描结果</h2>")
    for stage in sorted(by_stage, key=lambda s: stage_order.get(s, 99)):
        items = sorted(by_stage[stage], key=lambda r: (
            0 if r["valid"] else 1,
            r["makespan"] if r["valid"] else float("inf"), r["label"]))
        stage_cn = SWEEP_STAGE_CN.get(stage, stage)
        html.append(f"<h3>{html_escape(stage_cn)}</h3>")
        fig_name = f"sweep_{safe_figure_name(stage)}_makespan.png"
        if (figs / fig_name).exists():
            html.append(f"<img src='report_figs/{fig_name}' alt='{html_escape(stage)} makespan'>")
        html.append("<table><tr><th>排名</th><th>配置标签</th><th>方案</th><th>操作</th>"
                    "<th>面积估算</th><th>有效</th><th>完成事务</th><th>makespan（ns）</th>"
                    "<th>GB/s</th><th>状态</th></tr>")
        rank = 0
        for row in items:
            if row["valid"]:
                rank += 1
            html.append(
                "<tr class='{}'><td>{}</td><td>{}</td><td>{}</td><td>{}</td>"
                "<td>{:.4f}</td><td>{}</td><td>{}</td><td>{}</td>"
                "<td>{:.2f}</td><td>{}</td></tr>".format(
                    "ok" if row["valid"] and rank == 1 else ("bad" if not row["valid"] else ""),
                    rank if row["valid"] else "—", html_escape(row["label"]),
                    html_escape(SWEEP_FAMILY_CN.get(row["scheme_family"],
                                                   row["scheme_family"])),
                    "读" if row["op"] == "read" else "写",
                    row["area_proxy"], "是" if row["valid"] else "否",
                    row["done"] if row["done"] is not None else "",
                    f"{row['makespan']:.1f}" if row["makespan"] else "",
                    row["gbps"], html_escape(row["failure"] or "完成")))
        html.append("</table>")

    html.append("<h2>7. 容量护栏敏感性</h2>")
    if cap_rows:
        html.append("<img src='report_figs/sweep_cap_sensitivity.png' alt='cap sensitivity'>")
        html.append("<table><tr><th>配置标签</th><th>元数据中的容量/预留参数</th>"
                    "<th>makespan（ns）</th></tr>")
        for row in sorted(cap_rows, key=lambda r: r["makespan"] if r["valid"] else float("inf")):
            flat = {}
            flat.update(flatten_dict(row["data"].get("stage_sum") or {}))
            flat.update(flatten_dict(row["data"].get("meta") or {}))
            params = []
            for key, value in flat.items():
                leaf = key.rsplit(".", 1)[-1].lower()
                if "cap" in leaf or "reserve" in leaf:
                    params.append(f"{key.rsplit('.', 1)[-1]}={value}")
            html.append("<tr><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                html_escape(row["label"]), html_escape(", ".join(params) or "仅见于标签"),
                f"{row['makespan']:.1f}" if row["valid"] else "无效"))
        html.append("</table>")
    else:
        html.append("<p>未提供容量阶段的仿真数据。</p>")

    html.append("<h2>8. DBID 深度/策略与赤字流控参数</h2>")
    if dbid_rows:
        html.append("<img src='report_figs/sweep_dbid_depth_policy.png' alt='DBID depth and policy'>")
    else:
        html.append("<p>未提供有效的 DBID 参数数据。</p>")
    if deficit_rows:
        html.append("<img src='report_figs/sweep_deficit_parameters.png' alt='deficit parameters'>")
    else:
        html.append("<p>未提供有效的赤字流控参数数据。</p>")

    html.append("<h2>9. 已完成字节随时间变化曲线</h2>")
    if not curve_rows:
        html.append("<p>基线和各阶段最优点均无进度采样。</p>")
    for row in curve_rows:
        op_cn = "读" if row["op"] == "read" else "写"
        html.append(f"<h3>{op_cn}：{html_escape(row['label'])}</h3>")
        html.append(f"<img src='report_figs/sweep_{row['file_key']}_completion.png' "
                    f"alt='{html_escape(row['label'])} completion'>")

    html.extend([
        "<h2>10. 限制与注意事项</h2><ul>",
        "<li><code>sjf</code> 尚未实现；带 SJF 标签的数据点不能解释为一种独立调度策略。</li>",
        "<li><code>maxReserveSlots</code> 已锁定，本次未扫描。</li>",
        "<li>bottom-die 的 leaf-tag 设置在当前模型中不生效。</li>",
        "<li><code>etag</code> 曾存在未初始化问题；受影响的历史数据点必须重跑。</li>",
        "<li>标为无效的仿真或达到周期上限，或在完成计数器停止推进后被终止；"
        "这些点不会参与任何最优配置选择。</li>",
        "</ul>",
        "<h2>11. 源码来源校验</h2><p>原始源码哈希{}。</p>".format(
            "一致" if hash_ok else "已变化"),
        "<h2>12. 全部图表</h2>",
    ])
    for title, rel in figures:
        html.append(f"<h3>{html_escape(title)}</h3><img src='{rel}' alt='{html_escape(title)}'>")
    html.append("</body></html>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(html))
    print("Report: " + str(out), flush=True)
    return 0


COLLECTIVE_PATTERN_ORDER = (
    "uniform_read", "uniform_write", "broadcast", "gather",
    "reduce", "allgather", "allreduce", "alltoall",
)
COLLECTIVE_PATTERN_CN = {
    "uniform_read": "均匀读", "uniform_write": "均匀写",
    "broadcast": "广播", "gather": "聚集", "reduce": "归约",
    "allgather": "全聚集", "allreduce": "全归约", "alltoall": "全互换",
}
COLLECTIVE_FAMILY_ORDER = (
    "none", "srcfc", "deficit", "dbid", "aimd", "hat", "ecn",
    "adaptive_dbid", "age_dbid", "wdrr_dbid", "ecn_adaptive",
    "aimd_age", "tag",
)
COLLECTIVE_FAMILY_CN = {
    "none": "FC 关闭", "srcfc": "源端流控", "deficit": "赤字控制",
    "dbid": "DBID", "aimd": "AIMD", "hat": "HAT", "ecn": "ECN",
    "adaptive_dbid": "自适应 DBID", "age_dbid": "Age-DBID",
    "wdrr_dbid": "WDRR-DBID", "ecn_adaptive": "ECN + 自适应 DBID",
    "aimd_age": "AIMD + Age-DBID", "tag": "Tag 参数优化",
}
COLLECTIVE_FAMILY_COLORS = {
    "none": "#6c757d", "srcfc": "#f8961e", "deficit": "#90be6d",
    "dbid": "#277da1", "aimd": "#f94144", "hat": "#f3722c",
    "ecn": "#f9c74f", "adaptive_dbid": "#577590", "age_dbid": "#4d908e",
    "wdrr_dbid": "#43aa8b", "ecn_adaptive": "#9b5de5",
    "aimd_age": "#e76f51", "tag": "#8d99ae",
}


def as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def collective_traffic(data):
    """Return traffic counters, preferring the executed stage summary."""
    candidates = [
        (data.get("stage_sum") or {}).get("traffic"),
        (data.get("meta") or {}).get("traffic"),
        ((data.get("meta") or {}).get("summary") or {}).get("traffic"),
    ]
    for result in reversed((data.get("meta") or {}).get("results") or []):
        if isinstance(result, dict):
            candidates.append((result.get("summary") or {}).get("traffic"))
    merged = {}
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        for key, value in candidate.items():
            if key not in merged or merged[key] is None:
                merged[key] = value
    return merged


def collective_status(data):
    traffic = collective_traffic(data)
    done = as_int(traffic.get("done"))
    if done is None:
        done = as_int((data.get("heartbeat") or {}).get("done"))
    expected = as_int(traffic.get("expected_txns"))
    if expected is None:
        pattern = collective_pattern(data)
        top_dies = as_int(sweep_value(data, "top_dies")) or 6
        ranks = top_dies * 10
        if pattern in ("uniform_read", "uniform_write"):
            pairs = as_int(sweep_value(data, "txns_per_pair")) or 2
            expected = ranks * 96 * pairs
        elif pattern == "broadcast":
            expected = ranks
        elif pattern in ("gather", "reduce"):
            expected = 2 * ranks
        elif pattern == "allgather":
            expected = ranks + ranks * ranks
        elif pattern == "allreduce":
            expected = 3 * ranks
        elif pattern == "alltoall":
            expected = 2 * ranks * ranks
    abort_candidates = [
        (data.get("stage_sum") or {}).get("abort_note"),
        (data.get("meta") or {}).get("abort_note"),
    ]
    result_codes = []
    for result in (data.get("meta") or {}).get("results") or []:
        if isinstance(result, dict) and result.get("returncode") is not None:
            code = as_int(result.get("returncode"))
            result_codes.append(1 if code is None else code)
        if isinstance(result, dict):
            abort_candidates.append((result.get("summary") or {}).get("abort_note"))
    abort = next(
        (str(value).strip() for value in abort_candidates if str(value or "").strip()),
        "",
    )
    reasons = []
    if not data.get("stage"):
        reasons.append("没有输出阶段")
    if not (data.get("rank_summary") or data.get("summary")):
        reasons.append("没有 rank/group 汇总")
    if expected is None:
        reasons.append("元数据缺少 expected_txns")
    if done is None:
        reasons.append("元数据缺少 done")
    elif expected is not None and done != expected:
        reasons.append(f"仅完成 {done}/{expected}")
    if abort:
        reasons.append(abort)
    if any(code != 0 for code in result_codes):
        reasons.append("进程返回码非零")
    return not reasons, done, expected, "; ".join(dict.fromkeys(reasons))


def collective_pattern(data):
    pattern = str(sweep_value(data, "traffic_pattern") or "uniform")
    pattern = pattern.lower().replace("-", "_")
    if pattern in ("uniform_read", "uniform_write"):
        return pattern
    if pattern == "uniform":
        op = str(data.get("op") or sweep_value(data, "op") or "read").lower()
        return "uniform_write" if op == "write" else "uniform_read"
    return pattern


def collective_family(label, data):
    allowed = set(COLLECTIVE_FAMILY_ORDER)
    explicit = sweep_value(
        data, "report_family", "controller_family", "scheme_family")
    explicit = str(explicit or "").lower().replace("-", "_")
    if explicit in allowed:
        return explicit
    text = " ".join(str(value) for value in (
        label, data.get("label"), sweep_value(data, "sweep_stage", "category"),
    ) if value is not None).lower().replace("-", "_")
    if any(token in text for token in (
            "_itag", "_etag", "reserved_slot", "tag_tun", "family_tag")):
        return "tag"
    scheme = str(
        data.get("cc_scheme") or sweep_value(data, "cc_scheme") or "none"
    ).lower().replace("-", "_")
    return scheme if scheme in allowed else "none"


def collective_makespan(data):
    for records in (
            data.get("rank_summary") or [],
            data.get("summary") or [],
            data.get("phase_summary") or []):
        value = global_makespan(records)
        if value > 0:
            return value
    try:
        return float((data.get("stage_sum") or {}).get("g_soc_time") or 0) * 0.2
    except (TypeError, ValueError):
        return 0.0


def collective_param(data, name, default):
    value = sweep_value(data, name)
    return default if value is None else value


def collective_member_counts(data):
    traffic = collective_traffic(data)
    aic = as_int(traffic.get("cores"))
    if aic is None:
        ranks = {
            as_int(row.get("rank"))
            for row in data.get("rank_summary") or []
            if as_int(row.get("rank")) is not None
        }
        aic = len(ranks) if ranks else None
    if aic is None:
        top_dies = as_int(collective_param(data, "top_dies", 0)) or 0
        aic = top_dies * 10
    # This reconstructed bottom die has 0x200--0x25f, i.e. 96 HA members.
    return max(1, aic), 96


def collective_area_components(row):
    """Explicit weighted state-bit proxy; the existing FC-off NoC is 1.0."""
    data = row["data"]
    family = row["family"]
    aic_members, ha_members = collective_member_counts(data)
    pattern = row["pattern"]
    is_collective = pattern not in ("uniform_read", "uniform_write")
    bits = max(1, as_int(collective_param(data, "deficit_bits", 6)) or 6)
    delay = max(0, as_int(collective_param(data, "deficit_delay", 3)) or 0)
    write_depth = max(1, as_int(collective_param(data, "dbid_depth", 8)) or 8)
    read_depth = max(1, as_int(collective_param(data, "dbid_read_depth", 2)) or 2)
    dbid_depth = max(write_depth, read_depth)
    side = str(collective_param(data, "deficit_side", "auto")).lower()
    if side == "aic":
        rate_members = aic_members
    elif side == "ha":
        rate_members = ha_members
    elif is_collective:
        rate_members = aic_members + ha_members
    else:
        rate_members = ha_members if pattern == "uniform_read" else aic_members
    components = []

    def add(name, value):
        components.append((name, float(value)))

    def add_srcfc():
        add("每成员令牌/额度状态", aic_members * (24 + 16))
        add("每成员加法与比较器加权位", aic_members * 6)

    def add_deficit():
        add("成员服务/赤字/速率寄存器",
            rate_members * (64 + 32 + bits + 64 + 64 + 1))
        add("延迟发布快照", rate_members * bits * max(1, delay))
        add("均值、加减与门控逻辑加权位",
            rate_members * (3 * 64 + 4 * bits))

    def add_rate(kind):
        add(f"{kind} 成员采样与速率状态",
            rate_members * (2 * 64 + 2 * 32 + 4 * 64 + 1))
        add(f"{kind} EWMA/乘加/比较逻辑加权位", rate_members * 5 * 64)
        add(f"{kind} 压力信号寄存器", 3 * 64)
        if kind == "HAT":
            add("HAT heavy-hitter 均值/比值逻辑", rate_members * 2 * 64)

    def add_dbid(policy="fcfs"):
        add("96 个 HA 的 pending 队列项", ha_members * dbid_depth * 160)
        add("授权数、游标与调度统计状态", ha_members * (2 * 32 + 4 * 64))
        if policy == "age":
            add("Age 比较树加权位", ha_members * dbid_depth * 64)
        elif policy == "wdrr":
            add("128 源 WDRR deficit/active 状态",
                ha_members * 128 * (64 + 1))
            add("WDRR 加法、封顶和仲裁逻辑", ha_members * 128 * 16)
        elif policy in ("rr", "maxdef", "far"):
            add(f"{policy} 策略选择逻辑", ha_members * dbid_depth * 16)

    def add_adaptive_dbid():
        add("动态读写深度与边界寄存器", ha_members * 4 * 6)
        add("授权/等待窗口累计状态", ha_members * 6 * 64)
        add("深度调节比较与加减逻辑", ha_members * 4 * 64)

    if family in ("none", "tag"):
        pass
    elif family == "srcfc":
        add_srcfc()
    elif family == "deficit":
        add_deficit()
    elif family == "dbid":
        add_dbid(str(collective_param(data, "dbid_policy", "fcfs")).lower())
    elif family in ("aimd", "hat", "ecn"):
        add_rate(family.upper())
    elif family == "adaptive_dbid":
        add_dbid()
        add_adaptive_dbid()
    elif family == "age_dbid":
        add_dbid("age")
    elif family == "wdrr_dbid":
        add_dbid("wdrr")
    elif family == "ecn_adaptive":
        add_rate("ECN")
        add_dbid()
        add_adaptive_dbid()
    elif family == "aimd_age":
        add_rate("AIMD")
        add_dbid("age")
    return components


def collective_area_proxy(row):
    weighted_bits = sum(value for _, value in collective_area_components(row))
    return 1.0 + weighted_bits / AREA_PROXY_DENOM


def collective_parameter_summary(row):
    data = row["data"]
    family = row["family"]
    if family == "off":
        return "无"
    if family == "srcfc":
        fc = data.get("fc") or {}
        return "rate={}, credit={}, window={}".format(
            fc.get("rate", "-"), fc.get("credit", "-"), fc.get("window", "-"))
    if family == "deficit":
        return "law={}, window={}, bits={}, delay={}, side={}".format(
            collective_param(data, "deficit_law", "drr"),
            collective_param(data, "deficit_window", 16),
            collective_param(data, "deficit_bits", 6),
            collective_param(data, "deficit_delay", 3),
            collective_param(data, "deficit_side", "auto"))
    parts = []
    if family in ("aimd", "hat", "ecn", "ecn_adaptive", "aimd_age"):
        parts.append("target={}".format(collective_param(data, "cc_target", 0.2)))
        parts.append("min_rate={}".format(
            collective_param(data, "deficit_min_rate", 0.25)))
    if family in ("dbid", "adaptive_dbid", "age_dbid", "wdrr_dbid",
                  "ecn_adaptive", "aimd_age"):
        parts.extend([
            "write_depth={}".format(collective_param(data, "dbid_depth", 8)),
            "read_depth={}".format(collective_param(data, "dbid_read_depth", 2)),
        ])
    if family in ("adaptive_dbid", "ecn_adaptive"):
        parts.extend([
            "min_depth={}".format(collective_param(data, "dbid_min_depth", 1)),
            "max_depth={}".format(collective_param(data, "dbid_max_depth", 32)),
        ])
    if family in ("dbid", "age_dbid", "wdrr_dbid", "aimd_age"):
        policy = {"age_dbid": "age", "wdrr_dbid": "wdrr",
                  "aimd_age": "age"}.get(
                      family, collective_param(data, "dbid_policy", "fcfs"))
        parts.append(f"policy={policy}")
    return ", ".join(parts) or "默认"


def emit_collective_pareto_report(labeled, out: Path, hash_ok, hashes, manifest):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    figs = out.parent / "report_figs"
    figs.mkdir(parents=True, exist_ok=True)
    figures = []
    rows = []
    for supplied_label, data in labeled:
        label = supplied_label or data.get("label") or data["path"].name
        pattern = collective_pattern(data)
        valid, done, expected, failure = collective_status(data)
        makespan = collective_makespan(data)
        if makespan <= 0:
            valid = False
            failure = "; ".join(filter(None, (failure, "makespan 为零")))
        row = {
            "label": label, "data": data, "pattern": pattern,
            "family": collective_family(label, data), "valid": valid,
            "done": done, "expected": expected, "failure": failure,
            "makespan": makespan,
        }
        row["area_proxy"] = collective_area_proxy(row)
        rows.append(row)

    representatives = {}
    fronts = {}
    for pattern in COLLECTIVE_PATTERN_ORDER:
        reps = []
        for family in COLLECTIVE_FAMILY_ORDER:
            candidates = [
                row for row in rows
                if row["pattern"] == pattern and row["family"] == family and row["valid"]
            ]
            if candidates:
                reps.append(min(
                    candidates,
                    key=lambda row: (row["makespan"], row["area_proxy"], row["label"])))
        representatives[pattern] = reps
        fronts[pattern] = pareto_front(reps)

        fig, ax = plt.subplots(figsize=(8.4, 5.2))
        front_ids = {id(row) for row in fronts[pattern]}
        for row in reps:
            on_front = id(row) in front_ids
            ax.scatter(
                row["area_proxy"], row["makespan"],
                s=95 if on_front else 58, marker="D" if on_front else "o",
                color=COLLECTIVE_FAMILY_COLORS[row["family"]],
                edgecolor="black" if on_front else "none", zorder=3)
            ax.annotate(
                COLLECTIVE_FAMILY_CN[row["family"]],
                (row["area_proxy"], row["makespan"]),
                xytext=(5, 5), textcoords="offset points", fontsize=8)
        front = fronts[pattern]
        if len(front) > 1:
            ax.plot(
                [row["area_proxy"] for row in front],
                [row["makespan"] for row in front],
                "--", color="#d00000", lw=1.5, label="Pareto 前沿")
            ax.legend(fontsize=8)
        if not reps:
            ax.text(0.5, 0.5, "没有有效运行", ha="center", va="center",
                    transform=ax.transAxes, fontsize=14, color="#6c757d")
        ax.set_xlabel("归一化面积代理（FC 关闭 = 1.0）")
        ax.set_ylabel("完成时间 makespan（ns）")
        ax.set_title(f"{COLLECTIVE_PATTERN_CN[pattern]}：完成时间—面积 Pareto")
        ax.grid(True, alpha=0.25)
        name = f"collective_pareto_{pattern}.png"
        save_fig(fig, figs / name)
        plt.close(fig)
        figures.append((
            f"{COLLECTIVE_PATTERN_CN[pattern]} makespan—面积 Pareto",
            f"report_figs/{name}",
        ))

        fig, ax = plt.subplots(figsize=(8.4, 5.2))
        for row in reps:
            by_time = {}
            for sample in row["data"].get("progress") or []:
                try:
                    time_ns = float(sample.get("time_ns") or 0)
                    by_time[time_ns] = (
                        by_time.get(time_ns, 0) + int(sample.get("txns_done") or 0))
                except (TypeError, ValueError):
                    continue
            points = sorted(by_time.items())
            if not points:
                continue
            expected = max(1, row["expected"] or 1)
            times = [point[0] for point in points]
            completion = [min(100.0, 100.0 * point[1] / expected) for point in points]
            if completion[-1] < 100.0:
                times.append(max(times[-1], row["makespan"]))
                completion.append(100.0)
            ax.plot(
                times, completion, lw=1.4,
                color=COLLECTIVE_FAMILY_COLORS[row["family"]],
                label=COLLECTIVE_FAMILY_CN[row["family"]])
        ax.set_xlabel("时间（ns）")
        ax.set_ylabel("累计完成事务（%）")
        ax.set_ylim(0, 102)
        ax.set_title(f"{COLLECTIVE_PATTERN_CN[pattern]}：代表配置完成曲线")
        ax.grid(True, alpha=0.25)
        if reps:
            ax.legend(fontsize=7, ncol=2)
        completion_name = f"collective_completion_{pattern}.png"
        save_fig(fig, figs / completion_name)
        plt.close(fig)
        figures.append((
            f"{COLLECTIVE_PATTERN_CN[pattern]} 代表配置完成曲线",
            f"report_figs/{completion_name}",
        ))

    html = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<title>Uniform 与 Collective 拥塞控制 Pareto 报告</title>",
        "<style>body{font-family:sans-serif;max-width:1220px;margin:24px auto;color:#133}"
        "table{border-collapse:collapse;width:100%;margin:12px 0}"
        "td,th{border:1px solid #9aa;padding:6px;vertical-align:top}"
        "th{background:#edf2f4}.bad{background:#f8d7da}.ok{background:#d8f3dc}"
        "img{max-width:100%;border:1px solid #ccc;margin:8px 0}"
        "code{background:#f4f1ea;padding:1px 4px}</style></head><body>",
        "<h1>Uniform 与 Collective 拥塞控制 Pareto 报告</h1>",
        "<h2>1. 有效性规则与数据口径</h2>",
        "<p>报告从每次运行的 <code>summary.json</code>/<code>run.json</code> 动态读取 "
        "<code>traffic.done</code> 与 <code>traffic.expected_txns</code>；二者存在且相等、"
        "运行无 abort、返回码为零、rank/group 汇总存在且 makespan 非零时才算有效。"
        "预期事务数不使用固定常量。Collective makespan 优先由 "
        "<code>rank_summary.csv</code> 的最早发起到最晚完成计算，并读取 "
        "<code>phase_summary.csv</code> 核对阶段数。</p>",
        f"<p>本报告收录 {len(rows)} 个配置，其中 "
        f"{sum(1 for row in rows if row['valid'])} 个有效，"
        f"{sum(1 for row in rows if not row['valid'])} 个被 watchdog/完整性规则排除。"
        "被排除配置的最后 heartbeat 进度仍列在“全部运行状态”中，但不参与 Pareto。</p>",
        "<h2>2. 八类流量的最优有效代表与 Pareto 前沿</h2>",
    ]
    for pattern in COLLECTIVE_PATTERN_ORDER:
        reps = representatives[pattern]
        front_ids = {id(row) for row in fronts[pattern]}
        html.append(f"<h3>{COLLECTIVE_PATTERN_CN[pattern]}</h3>")
        html.append(
            f"<img src='report_figs/collective_pareto_{pattern}.png' "
            f"alt='{html_escape(pattern)} Pareto'>")
        html.append(
            f"<img src='report_figs/collective_completion_{pattern}.png' "
            f"alt='{html_escape(pattern)} completion'>")
        if not reps:
            html.append("<p>该流量没有有效代表配置。</p>")
            continue
        html.append(
            "<table><tr><th>控制族</th><th>最优配置标签</th><th>最优参数</th><th>面积代理</th>"
            "<th>makespan（ns）</th><th>完成/预期</th><th>rank 数</th>"
            "<th>phase 数</th><th>Pareto</th></tr>")
        for row in sorted(
                reps, key=lambda item: COLLECTIVE_FAMILY_ORDER.index(item["family"])):
            data = row["data"]
            html.append(
                "<tr class='{}'><td>{}</td><td>{}</td><td>{}</td><td>{:.4f}</td>"
                "<td>{:.1f}</td><td>{}/{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                    "ok" if id(row) in front_ids else "",
                    html_escape(COLLECTIVE_FAMILY_CN[row["family"]]),
                    html_escape(row["label"]),
                    html_escape(collective_parameter_summary(row)),
                    row["area_proxy"], row["makespan"],
                    row["done"], row["expected"], collective_member_counts(data)[0],
                    len(data.get("phase_summary") or []),
                    "是" if id(row) in front_ids else "否"))
        html.append("</table>")

    html.extend([
        "<h2>3. 信号 → 执行器</h2>",
        "<table><tr><th>控制族</th><th>观测信号</th><th>执行器</th></tr>",
        "<tr><td>FC 关闭 / Tag</td><td>无新增闭环信号；Tag 使用已有饥饿/预留状态</td>"
        "<td>无注入限速；Tag 调整 i-tag、e-tag 或 change-ring 预留阈值</td></tr>",
        "<tr><td>源端流控</td><td>令牌/credit 反馈</td><td>源 NI token bucket 注入门控</td></tr>",
        "<tr><td>赤字控制</td><td>窗口内每成员成功服务量相对均值</td>"
        "<td>成员 fairness cap 与 token bucket</td></tr>",
        "<tr><td>DBID</td><td>HA pending 队列与在途授权数</td><td>DBID grant 并发深度/选择顺序</td></tr>",
        "<tr><td>AIMD</td><td>注入失败比例 EWMA</td><td>自适应注入速率上限</td></tr>",
        "<tr><td>HAT</td><td>全局/3DIO 压力与 heavy-hitter 服务比</td>"
        "<td>heavy-hitter 的自适应注入速率上限</td></tr>",
        "<tr><td>ECN</td><td>目的端/3DIO 压力 EWMA</td><td>ECN 式乘性降速、加性恢复</td></tr>",
        "<tr><td>自适应 DBID</td><td>队列长度、平均等待和窗口授权量</td>"
        "<td>动态读/写 DBID 深度</td></tr>",
        "<tr><td>Age-DBID</td><td>请求等待年龄（hop 距离破平局）</td>"
        "<td>下一笔 DBID grant 的选择</td></tr>",
        "<tr><td>WDRR-DBID</td><td>每源 active 状态与 deficit</td>"
        "<td>按量子累加后的 grant 仲裁</td></tr>",
        "<tr><td>ECN + 自适应 DBID</td><td>ECN 压力 + DBID 队列/等待</td>"
        "<td>注入速率 + 动态授权深度</td></tr>",
        "<tr><td>AIMD + Age-DBID</td><td>注入失败 EWMA + 请求年龄</td>"
        "<td>注入速率 + 年龄优先授权</td></tr></table>",
        "<h2>4. 显式加权状态位面积模型</h2>",
        "<p>这是体系结构级代理，不是综合结果。FC 关闭固定为 1.0；各配置把下列寄存器、"
        "队列字段和按操作数位宽折算的组合逻辑相加，再除以 100,000。成员数从运行元数据/"
        "rank 汇总取得；bottom HA 数来自本模型固定的 0x200–0x25f 共 96 个端点。"
        "Tag 只改变当前模型已有硬件的参数，因此增量为零。</p>",
        "<table><tr><th>控制族</th><th>显式状态位/加权逻辑组成</th></tr>",
    ])
    fallback_area = {
        "none": "0（基线）", "tag": "0（已有 Tag/预留槽硬件）",
        "srcfc": "成员数 ×（24-bit token + 16-bit credit + 6 加权逻辑位）",
        "deficit": "成员服务计数、published、deficit、rate、延迟快照及均值/门控逻辑",
        "dbid": "96 × depth × 160-bit 队列项 + 授权/游标/统计状态",
        "aimd": "成功/失败计数、EWMA、rate/cap/acc 与乘加比较逻辑",
        "hat": "AIMD 类状态 + 压力寄存器 + heavy-hitter 比值逻辑",
        "ecn": "成功/失败计数、压力 EWMA、rate/cap/acc 与乘加比较逻辑",
        "adaptive_dbid": "DBID + 动态深度边界、等待/授权窗口状态和调节逻辑",
        "age_dbid": "DBID + 每队列项 64-bit age 比较树",
        "wdrr_dbid": "DBID + 128 源 ×（64-bit deficit + active）及仲裁逻辑",
        "ecn_adaptive": "ECN 状态位模型 + 自适应 DBID 状态位模型",
        "aimd_age": "AIMD 状态位模型 + Age-DBID 状态位模型",
    }
    for family in COLLECTIVE_FAMILY_ORDER:
        example = next((row for row in rows if row["family"] == family), None)
        parts = collective_area_components(example) if example else []
        description = (
            " + ".join(f"{name}={value:.0f}" for name, value in parts)
            if parts else fallback_area[family])
        html.append(
            f"<tr><td>{COLLECTIVE_FAMILY_CN[family]}</td>"
            f"<td>{html_escape(description)}</td></tr>")
    html.extend([
        "</table>",
        "<h2>5. 实现代码映射</h2>",
        "<table><tr><th>功能</th><th>实现位置</th></tr>",
        "<tr><td>collective 事务/phase 构造与推进</td>"
        "<td><code>tests/soc_sim/platform/TrafficGen.h::build_collective</code>、"
        "<code>advance_collective_phase</code></td></tr>",
        "<tr><td>赤字、AIMD、HAT、ECN 与源端令牌</td>"
        "<td><code>tests/soc_sim/platform/CongestionCtrl.h::apply_law_domain</code>、"
        "<code>write_tokens</code></td></tr>",
        "<tr><td>DBID、自适应深度、Age/WDRR 仲裁</td>"
        "<td><code>tests/soc_sim/platform/Endpoint.h::schedule_dbid</code>、"
        "<code>pick_dbid_index</code></td></tr>",
        "<tr><td>控制族组合与 AIC/HA 控制域接线</td>"
        "<td><code>tests/soc_sim/soc.cpp::Soc::bind_control</code></td></tr>",
        "<tr><td>summary、rank 与 phase 输出</td>"
        "<td><code>tests/soc_sim/soc.cpp::Soc::dump_artifacts</code></td></tr>",
        "<tr><td>运行标签与参数落盘</td>"
        "<td><code>tests/soc_sim/run_soc.py::run_stage</code>、"
        "<code>write_payload</code></td></tr></table>",
        "<h2>6. Collective 事务定义</h2>",
        "<p>设 rank 数为 R。每个事务传输 <code>bytes_per_txn</code> 字节；以下计数最终均以"
        "每次运行元数据中的 <code>expected_txns</code> 为准。</p>",
        "<table><tr><th>模式</th><th>phase 与事务定义</th><th>事务数</th></tr>",
        "<tr><td>uniform read/write</td><td>各 rank 对 96 个 HA 均匀发起读或写</td>"
        "<td>由 top 数、每对事务数动态给出</td></tr>",
        "<tr><td>broadcast</td><td>根写一个 cell；其余 rank 读该 cell</td><td>R</td></tr>",
        "<tr><td>gather</td><td>各 rank 写自己的 cell；根读取全部 cell</td><td>2R</td></tr>",
        "<tr><td>reduce</td><td>通信轨迹与 gather 相同，第二 phase 由根读取全部 cell</td>"
        "<td>2R</td></tr>",
        "<tr><td>allgather</td><td>各 rank 写自己的 cell；每个 rank 读取全部 cell</td>"
        "<td>R + R²</td></tr>",
        "<tr><td>allreduce</td><td>写入、根读取、根写结果、其余 rank 读取结果，共四 phase</td>"
        "<td>3R</td></tr>",
        "<tr><td>alltoall</td><td>每个 src 为每个 dst 写 cell；每个 dst 从每个 src 读 cell</td>"
        "<td>2R²</td></tr></table>",
        "<p><b>限制：</b>reduce/allreduce 的“归约”只由 harness 用地址、phase 和完成计数做"
        "账务编排；模型没有执行加法、最大值等 reduction arithmetic。因此结果衡量的是"
        "相应通信轨迹与同步阶段，不代表归约 ALU 的数值正确性或面积/延迟。</p>",
        "<h2>7. 相关经典工作</h2><ul>",
        "<li>HAT：K. K. Chang et al., “HAT: Heterogeneous Adaptive Throttling for "
        "On-Chip Networks,” SBAC-PAD 2012，DOI 10.1109/SBAC-PAD.2012.44；"
        "提供 network-load-aware 与 heavy-source throttling 参照。</li>",
        "<li>G. Nychis et al., “On-Chip Networks from a Networking Perspective: "
        "Congestion and Scalability in Many-Core Interconnects,” ACM SIGCOMM 2012，"
        "DOI 10.1145/2342356.2342436；提供 bufferless NoC source throttling 参照。"
        "本实现只借鉴控制思想，不声称逐拍复现。</li>",
        "<li>DCTCP：M. Alizadeh et al., “Data Center TCP (DCTCP),” ACM SIGCOMM 2010；"
        "DOI 10.1145/1851182.1851192；经典 ECN 标记比例反馈与乘性调节参照。</li>",
        "<li>QCN：R. Pan 等, “QCN: Quantized Congestion Notification”；以及 "
        "IEEE 802.1Qau，提供显式拥塞反馈/速率调节参照。</li>",
        "<li>DRR：M. Shreedhar and G. Varghese, “Efficient Fair Queueing Using "
        "Deficit Round Robin,” ACM SIGCOMM 1995，DOI 10.1145/217382.217453；"
        "赤字式公平仲裁与 WDRR 的基础。</li>",
        "</ul>",
        "<p><b>未实现的方案：</b>RCA/HARE 自适应路由、BLESS/CHIPPER router "
        "arbitration 与 HiRD bridge guarantee 需要修改 provenance 锁定的 "
        "<code>src/</code>/<code>include/</code>，因此不在本轮 tests-only 比较中。</p>",
        "<h2>8. 全部运行状态</h2>",
        "<table><tr><th>标签</th><th>流量</th><th>控制族</th><th>有效</th>"
        "<th>done/expected</th><th>makespan（ns）</th><th>状态</th></tr>",
    ])
    pattern_pos = {name: i for i, name in enumerate(COLLECTIVE_PATTERN_ORDER)}
    family_pos = {name: i for i, name in enumerate(COLLECTIVE_FAMILY_ORDER)}
    for row in sorted(rows, key=lambda item: (
            pattern_pos.get(item["pattern"], 99),
            family_pos.get(item["family"], 99), item["label"])):
        html.append(
            "<tr class='{}'><td>{}</td><td>{}</td><td>{}</td><td>{}</td>"
            "<td>{}/{}</td><td>{}</td><td>{}</td></tr>".format(
                "" if row["valid"] else "bad", html_escape(row["label"]),
                html_escape(COLLECTIVE_PATTERN_CN.get(row["pattern"], row["pattern"])),
                html_escape(COLLECTIVE_FAMILY_CN[row["family"]]),
                "是" if row["valid"] else "否",
                "" if row["done"] is None else row["done"],
                "" if row["expected"] is None else row["expected"],
                f"{row['makespan']:.1f}" if row["makespan"] else "",
                html_escape(row["failure"] or "完成")))
    html.extend([
        "</table>",
        "<h2>9. 来源校验</h2><p>原始源码哈希{}。</p>".format(
            "一致" if hash_ok else "已变化"),
        "<h2>10. 全部 Pareto 与完成曲线图</h2>",
    ])
    for title, rel in figures:
        html.append(f"<h3>{html_escape(title)}</h3><img src='{rel}' alt='{html_escape(title)}'>")
    html.append("</body></html>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(html))
    print("Report: " + str(out), flush=True)
    return 0


def _rank_spread(data):
    rows = data.get("rank_summary") or []
    lasts, p99 = [], []
    for row in rows:
        try:
            lasts.append(float(row.get("last_done_ns") or 0))
            p99.append(float(row.get("lat_p99") or 0))
        except (TypeError, ValueError):
            continue
    if not lasts:
        return None, None, None
    lasts.sort()
    p99.sort()
    return lasts[-1] - lasts[0], p99[len(p99) // 2], p99[-1]


BOTTOM_DIE_IDS = (0, 7)
CHANNEL_NAMES = ("Req", "Rsp", "Snp", "Dat")


def load_point_diagnostics(data):
    """End-of-run ring state for one load-curve point."""
    import re
    stage = data.get("stage_sum") or {}
    base = Path(data["path"]) / (data.get("stage") or "C") / "out"
    diag = {"circ": {}, "hold": {}, "mux_rate": None, "ha_rx_min": None, "ha_rx_max": None,
            "ha_tracked": None}
    occ_path = base / "ring_occ.csv"
    if occ_path.exists():
        with occ_path.open() as fh:
            for row in csv.DictReader(fh):
                kind = "bot" if int(row["die"]) in BOTTOM_DIE_IDS else "top"
                key = (kind, CHANNEL_NAMES[int(row["channel"])])
                flits, fails = diag["circ"].get(key, (0, 0))
                diag["circ"][key] = (flits + int(row["highway"]), fails + int(row["eject_fail"]))
    hold_path = base / "debug_hold.txt"
    if hold_path.exists():
        pattern = re.compile(r"ni (\S+) in=(\d+) out=(\d+)")
        for line in hold_path.read_text().splitlines():
            tracked = re.search(r"ha_tracked (\d+)", line)
            if tracked:
                diag["ha_tracked"] = int(tracked.group(1))
            m = pattern.match(line)
            if not m:
                continue
            name = m.group(1)
            ch = re.search(r"(Req|Rsp|Snp|Dat)", name)
            if not ch:
                continue
            key = ("bot" if name.startswith("bot") else "top", ch.group(1),
                   "rbrg" if "RBRG" in name else "dev")
            held_in, held_out = diag["hold"].get(key, (0, 0))
            diag["hold"][key] = (held_in + int(m.group(2)), held_out + int(m.group(3)))
    links = stage.get("mux_links") or []
    sim_ns = float(stage.get("g_soc_time") or 0)
    if links and sim_ns > 0:
        diag["mux_rate"] = sum(int(link.get("delivered") or 0) for link in links) / sim_ns
    ha_path = base / "ha_counts.csv"
    if ha_path.exists():
        with ha_path.open() as fh:
            reqs = [int(row["rx_req"]) for row in csv.DictReader(fh)]
        if reqs:
            diag["ha_rx_min"], diag["ha_rx_max"] = min(reqs), max(reqs)
    return diag


def circ_stats(diag, kind, channel):
    flits, fails = diag["circ"].get((kind, channel), (0, 0))
    return flits, (fails / flits if flits else 0.0)


def emit_load_root_cause(points, plt, figs):
    """Read/write divergence evidence and explanation. Returns HTML fragments."""
    points = [p for p in points if p.get("pattern", "uniform") == "uniform"]
    ops = {op: sorted([p for p in points if p["op"] == op and p.get("diag")], key=lambda r: r["offered"])
           for op in ("read", "write")}
    if not ops["read"] or not ops["write"]:
        return []

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    for op, style in (("read", "o-"), ("write", "s--")):
        rows = ops[op]
        axes[0].plot([r["offered"] for r in rows], [r["diag"]["mux_rate"] or 0 for r in rows], style, label=op)
        for kind, channel, color in (("bot", "Dat", "C0"), ("bot", "Req", "C1"), ("top", "Req", "C2"),
                                     ("top", "Dat", "C3")):
            axes[1].plot([r["offered"] for r in rows],
                         [max(circ_stats(r["diag"], kind, channel)[1], 0.01) for r in rows],
                         style, color=color, label=f"{op} {kind} {channel}")
    for ax in axes:
        ax.set_xscale("log")
        ax.set_xlabel("offered (B/ns)")
    axes[0].set_ylabel("3DIO Mux 消息 / ns（96 条链路合计）")
    axes[0].set_title("3DIO 出口实际吞吐")
    axes[0].legend(fontsize=8)
    axes[1].set_yscale("log")
    axes[1].set_ylabel("环上 flit 平均已弹出失败次数")
    axes[1].set_title("环上绕圈程度（仿真结束快照）")
    axes[1].legend(fontsize=6, ncol=2)
    fig.tight_layout()
    fig.savefig(figs / "load_curve_root_cause.png", dpi=140)
    plt.close(fig)

    def fmt(r, kind, channel):
        flits, loops = circ_stats(r["diag"], kind, channel)
        return f"{flits} / {loops:.1f}"

    def held(r, key, idx):
        return r["diag"]["hold"].get(key, (0, 0))[idx]

    table = ["<table><tr><th>op</th><th>P</th><th>offered</th><th>goodput</th><th>Mux 消息/ns</th>"
             "<th>bottom Dat 环上 flit / 平均失败</th><th>bottom Req</th><th>top Req</th><th>top Dat</th>"
             "<th>bottom Dat 设备 NI 入口积压</th><th>top Req 设备 NI 入口积压</th><th>top Dat 设备 NI 入口积压</th>"
             "<th>HA 收到 REQ 最少/最多</th></tr>"]
    for op in ("read", "write"):
        for r in ops[op]:
            d = r["diag"]
            table.append(
                f"<tr><td>{op}</td><td>{r['prob']:.4g}</td><td>{r['offered']:.0f}</td><td>{r['goodput']:.0f}</td>"
                f"<td>{(d['mux_rate'] or 0):.1f}</td><td>{fmt(r, 'bot', 'Dat')}</td><td>{fmt(r, 'bot', 'Req')}</td>"
                f"<td>{fmt(r, 'top', 'Req')}</td><td>{fmt(r, 'top', 'Dat')}</td>"
                f"<td>{held(r, ('bot', 'Dat', 'dev'), 0)}</td><td>{held(r, ('top', 'Req', 'dev'), 0)}</td>"
                f"<td>{held(r, ('top', 'Dat', 'dev'), 0)}</td>"
                f"<td>{d['ha_rx_min']}/{d['ha_rx_max']}</td></tr>")
    table.append("</table>")

    def knee_and_last(rows):
        knee = max(rows, key=lambda r: r["goodput"])
        return knee, rows[-1]

    rk, rl = knee_and_last(ops["read"])
    wk, wl = knee_and_last(ops["write"])
    rk_bd, rl_bd = circ_stats(rk["diag"], "bot", "Dat"), circ_stats(rl["diag"], "bot", "Dat")
    rl_br, rl_tr = circ_stats(rl["diag"], "bot", "Req"), circ_stats(rl["diag"], "top", "Req")
    wl_td, wl_br = circ_stats(wl["diag"], "top", "Dat"), circ_stats(wl["diag"], "bot", "Req")
    drop = (1 - rl["goodput"] / rk["goodput"]) * 100
    mux_drop = (1 - (rl["diag"]["mux_rate"] or 0) / max(rk["diag"]["mux_rate"] or 1, 1e-9)) * 100

    html = ["<h2>读写曲线差异的根因</h2>",
            "<p><b>结论：</b>两条曲线的瓶颈是同一个：3DIO 经 Mux 出本 die 的链路（96 条，每条每方向 DAT 通道 32 B/cycle @ 2.5 GHz，"
            "合计 7680 B/ns；读 DAT 走 bottom→top，写 DAT 走 top→bottom，容量相同）。两者都在 offered ≈ "
            f"{rk['offered']:.0f} B/ns 时达到峰值（读 {rk['goodput']:.0f}，写 {wk['goodput']:.0f} B/ns）。"
            "差别在于<b>超出出口能力的那部分流量存放在哪里</b>。"
            "写的多余数据停在源端 AIC 的 NI 入口缓冲里，环上只有少量绕圈。"
            "读的多余数据由 bottom die 的 HA 产生，只能停在无缓冲环上绕圈；"
            "拥塞又通过 HA 的 REQ 接收反压传到两层 die 的 Req 环。"
            "环带宽被绕圈 flit 占掉，出口反而吃不满，于是读的 goodput 崩塌，写的保持平台。</p>",
            "<img src='report_figs/load_curve_root_cause.png' alt='root cause'>",
            "<p class='small'>右图纵轴为对数，平均失败次数为 0 的点画在 0.01。</p>",
            "<h3>读：拥塞发生在远端，没有地方可以存</h3>",
            "<ol>",
            "<li><b>数据在 HA 放大 8 倍，然后才进入瓶颈。</b>一个读 REQ 到 HA 后产生 8 个 64 B 的 DAT beat。"
            "HA 按 134 B/ns 往 bottom die 的 V 环注入，192 个 HA 合计约 25.7 TB/s，"
            "远超 3DIO 出口的 7.68 TB/s。这些 DAT 的终点是 3DIO 的出向缓冲（再进 Mux），"
            "或者是 V→H 的换环 RBRG。</li>",
            "<li><b>无缓冲环把多余流量存在环上。</b>3DIO 出向缓冲满时，到达的 DAT 弹出失败，只能继续绕环。"
            f"knee 时 bottom Dat 环上有 {rk_bd[0]} 个有效 flit，平均已失败 {rk_bd[1]:.1f} 次；"
            f"P={rl['prob']:.3g} 时有 {rl_bd[0]} 个，平均已失败 {rl_bd[1]:.1f} 次。"
            "绕圈 flit 每拍都占着槽位，HA 注不进去，bottom Dat 设备 NI 入口"
            f"积压 {held(rl, ('bot', 'Dat', 'dev'), 0)} 个 flit。"
            "同时，真正能弹出的 flit 也更少按时经过 3DIO 节点，出口被饿住。</li>",
            "<li><b>跨通道耦合把拥塞传到 Req 环。</b>HA 的 DAT 发送队列（64 beat）注不出去，新 REQ 就留在 HA 内部排队。"
            "HA 只在追踪数达到 512 时停发 Req credit（Endpoint.h grant_credits）。"
            f"HA 追踪数合计从 knee 的 {rk['diag'].get('ha_tracked')} 升到 {rl['diag'].get('ha_tracked')}，"
            f"bottom Req 设备 NI 出向积压 {held(rl, ('bot', 'Req', 'dev'), 1)} 个 flit，"
            "说明一部分 HA 已到上限、不再取走 REQ。"
            "到达这些 HA 的 REQ 弹出失败，在 bottom Req 环绕圈"
            f"（{rl_br[0]} 个，平均失败 {rl_br[1]:.0f} 次）。"
            "3DIO 注不进 REQ，Mux 背压回 top die，top Req 环也开始绕圈"
            f"（{rl_tr[0]} 个，平均失败 {rl_tr[1]:.0f} 次）。"
            f"AIC Req NI 入口积压 {held(rl, ('top', 'Req', 'dev'), 0)} 个 flit"
            "（每个 NI 深 13，240 个全满时为 3120）。</li>",
            f"<li><b>结果：</b>3DIO 出口吞吐从 knee 的 {rk['diag']['mux_rate']:.1f} 消息/ns 降到"
            f" {rl['diag']['mux_rate']:.1f}（−{mux_drop:.0f}%）。goodput 从 {rk['goodput']:.0f} 降到"
            f" {rl['goodput']:.0f} B/ns（−{drop:.0f}%），平均时延从 {rk['latency']:.0f} ns 升到 {rl['latency']:.0f} ns。"
            f"HA 之间的负载也变得不均：收到 REQ 数最少/最多为 {rl['diag']['ha_rx_min']}/{rl['diag']['ha_rx_max']}，"
            f"knee 时为 {rk['diag']['ha_rx_min']}/{rk['diag']['ha_rx_max']}。</li>",
            "</ol>",
            "<h3>写：拥塞发生在源端所在的环，多余数据留在环外</h3>",
            "<ol>",
            "<li><b>数据由 AIC 在 top die 产生，瓶颈就在同一个 top Dat 环的 3DIO 出口。</b>"
            "AIC 的 DAT 只有拿到空槽才能上环，否则留在 AIC 的 Dat NI 入口缓冲，"
            f"其中积压 {held(wl, ('top', 'Dat', 'dev'), 0)} 个 flit，AIC 端被 credit 阻塞。"
            "所以多余的写流量排在环外，而不是在环上绕圈。</li>",
            f"<li><b>环上只有轻度绕圈且不随负载增长。</b>P={wl['prob']:.3g} 时 top Dat 环上有 {wl_td[0]} 个 flit，"
            f"平均已失败 {wl_td[1]:.1f} 次，与 knee 时基本一样。</li>",
            "<li><b>没有跨通道耦合。</b>写的终点 HA 消化得比 Mux 送得快（134 B/ns × 192 远大于 7680 B/ns），"
            "bottom Dat 环不出现弹出失败，HA 始终接收 REQ。"
            f"bottom Req 环平均失败 {wl_br[1]:.1f} 次，Req 通道保持干净，"
            "回程只有每笔一个 Rsp。</li>",
            f"<li><b>结果：</b>Mux 出口吞吐稳定在约 {wl['diag']['mux_rate']:.0f} 消息/ns，"
            f"goodput 平台约 {wl['goodput']:.0f} B/ns。时延上升只是源端排队（{wl['latency']:.0f} ns），"
            "不是网络崩塌。</li>",
            "</ol>",
            "<h3>写平台比读峰值略低的原因</h3>",
            "<p>两者的 Mux DAT 容量相同，差距（约 4%）来自各自注入的环。写数据走 top die 的 Dat 环。按 noc_setup 的配置，这个环在 CS 0–9 上有 5+5 个静态 leaf-tag 槽位，"
            "每个方向 42 个槽位里有 5 个只允许 COC 注入。基线流量里 COC 不发流量，这些槽位 AIC 用不了。"
            "对照实验里去掉 leaf-tag 后，12-top 均匀写的 makespan 缩短 7.7%"
            "（见 docs/noc_simulator_faq.html）。读数据在 top die 由 3DIO 注入，同样用不了这些槽位，"
            "但读的瓶颈在 bottom die，影响很小。</p>",
            "<h3>对应的改进方向</h3>",
            "<ul>",
            "<li>读方向需要按<b>出口能力</b>限制 HA 的 DAT 注入或 AIC 的 REQ 发放，"
            "让多余流量停在环外（HA 发送队列或 AIC 端）。例如源端限速、DBID 式授权、"
            "依据 3DIO 出向占用的 e-tag/ECN 反馈。</li>",
            "<li>打破 Req 与 Dat 的耦合：HA 在 DAT 发不出去时应尽早停止接收 REQ，"
            "让 REQ 留在 NI 入口而不是在环上绕圈；或者给 Req 通道预留弹出资源。</li>",
            "</ul>",
            "<h3>逐点证据</h3>",
            "<p class='small'>环上 flit 数和平均失败次数取自仿真结束时 ring_occ.csv 的快照；"
            "NI 积压取自 debug_hold.txt；Mux 消息数为 96 条链路 delivered 之和除以仿真时间。"
            "Mux 消息包含所有通道：读每笔 1 REQ + 8 DAT，写每笔 1 REQ + 8 DAT + 1 RSP，"
            "所以写的消息数略高于读并不代表写的数据更多。Mux 每个通道每个方向有独立的通道，REQ 不占 DAT 带宽。</p>"]
    html.extend(table)
    return html


def emit_load_curve_report(labeled, out: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    figs = out.parent / "report_figs"
    figs.mkdir(parents=True, exist_ok=True)
    points = []
    for key, data in labeled:
        stage = data.get("stage_sum") or {}
        if not stage.get("open_loop") and "goodput" not in stage:
            continue
        hot = float(stage.get("hotspot_frac") or (data.get("meta") or {}).get("hotspot_frac") or 0)
        points.append({
            "label": key or data.get("label"),
            "op": data.get("op") or stage.get("op"),
            "pattern": "hotspot" if hot > 0 else "uniform",
            "cap": stage.get("bottom_dat_cap"),
            "outstanding": (stage.get("traffic") or {}).get("outstanding"),
            "prob": stage.get("inject_prob"),
            "offered": float(stage.get("offered_rate") or 0),
            "goodput": float(stage.get("goodput") or 0),
            "accepted": float(stage.get("accepted_bytes") or 0) / max(float(stage.get("g_soc_time") or 1), 1e-9),
            "latency": float(stage.get("avg_latency") or 0),
            "diag": load_point_diagnostics(data),
        })
    html = ["<!DOCTYPE html><html><head><meta charset='utf-8'><title>注入率-goodput</title>",
            "<style>body{font-family:sans-serif;margin:24px} table{border-collapse:collapse} td,th{border:1px solid #ccc;padding:4px 8px}</style></head><body>",
            "<h1>当前硬件的 goodput–注入率</h1>",
            "<p>开环 Bernoulli 注入，流控关闭，outstanding 为硬件值（读 512，写 256）。"
            "goodput 与 offered rate 取仿真 20%–90% 时间窗。"
            "均匀：目的地在该 core 所属 bottom die 的 96 个 HA 上轮转。"
            "hotspot：每个请求以 0.5 的概率打到本 bottom die 的 HA 分区 0（0x200–0x205），其余仍在 96 个 HA 上轮转。"
            "knee 是该曲线 goodput 最大的点；崩塌区是 knee 之后 goodput 比峰值低至少 5% 的 offered 区间。</p>"]
    knees = []
    series_style = {"uniform": ("o-", "均匀"), "hotspot": ("s--", "hotspot")}
    for op in ("read", "write"):
        fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
        subset = [p for p in points if p["op"] == op]
        groups = {}
        for p in subset:
            groups.setdefault(p["pattern"], []).append(p)
        for pattern, rows in sorted(groups.items(), key=lambda item: 0 if item[0] == "uniform" else 1):
            rows.sort(key=lambda item: item["offered"])
            style, label = series_style.get(pattern, ("o-", pattern))
            axes[0].plot([r["offered"] for r in rows], [r["goodput"] for r in rows], style, label=label)
            axes[1].plot([r["offered"] for r in rows], [r["latency"] for r in rows], style, label=label)
            if rows:
                knee = max(rows, key=lambda item: item["goodput"])
                after = [r for r in rows if r["offered"] > knee["offered"] and r["goodput"] <= knee["goodput"] * 0.95]
                knees.append({
                    "op": op, "pattern": pattern,
                    "cap": rows[0]["cap"], "outstanding": rows[0]["outstanding"],
                    "knee_offered": knee["offered"], "knee_goodput": knee["goodput"],
                    "knee_latency": knee["latency"],
                    "collapse_from": after[0]["offered"] if after else None,
                })
        from matplotlib.ticker import LogFormatterMathtext, LogLocator
        for ax in axes:
            ax.set_xscale("log")
            ax.xaxis.set_major_locator(LogLocator(base=10))
            ax.xaxis.set_major_formatter(LogFormatterMathtext(base=10))
            ax.set_xlabel("offered (B/ns)")
        axes[0].set_ylabel("goodput (B/ns)")
        axes[0].set_title(op + " goodput")
        axes[0].legend(fontsize=7)
        axes[1].set_ylabel("avg latency (ns)")
        axes[1].set_title(op + " latency")
        axes[1].legend(fontsize=7)
        fig.tight_layout()
        name = f"load_curve_{op}.png"
        fig.savefig(figs / name, dpi=140)
        plt.close(fig)
        html.append(f"<h2>{op}</h2><img src='report_figs/{name}' alt='{op}'>")
    html.append("<h2>knee 与崩塌区</h2><table><tr><th>流量</th><th>op</th><th>cap</th><th>outstanding</th>"
                "<th>knee offered</th><th>knee goodput</th><th>knee 时延 ns</th><th>崩塌起点 offered</th></tr>")
    for row in knees:
        html.append("<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{:.4g}</td><td>{:.4g}</td><td>{:.4g}</td><td>{}</td></tr>".format(
            row["pattern"], row["op"], row["cap"], row["outstanding"],
            row["knee_offered"], row["knee_goodput"], row["knee_latency"],
            "" if row["collapse_from"] is None else f"{row['collapse_from']:.4g}"))
    html.append("</table>")
    hot = {op: sorted([p for p in points if p["op"] == op and p["pattern"] == "hotspot"],
                      key=lambda r: r["offered"]) for op in ("read", "write")}
    if hot["read"] and hot["write"]:
        def tail(rows):
            knee = max(rows, key=lambda r: r["goodput"])
            after = [r for r in rows if r["offered"] > knee["offered"]]
            if not after:
                return knee, knee["goodput"], knee["goodput"], knee["latency"], knee["latency"]
            gps = [r["goodput"] for r in after]
            lats = [r["latency"] for r in after]
            return knee, min(gps), max(gps), min(lats), max(lats)
        rk, rlo, rhi, rllo, rlhi = tail(hot["read"])
        wk, wlo, whi, wllo, wlhi = tail(hot["write"])
        html.append(
            "<h2>hotspot 曲线</h2>"
            "<p>热分区只有本 bottom die 的 6 个 HA，它们的返回数据按 daw 表只走少数几条 3DIO Mux 链路，"
            "所以 hotspot 的膝点比均匀早得多。offered 扫点是 2 倍间隔，真正的膝点在表中 knee 与下一个点之间。</p>"
            "<ul>"
            f"<li>读：offered {rk['offered']:.0f} B/ns 时 goodput {rk['goodput']:.0f} B/ns、时延 {rk['latency']:.0f} ns，"
            f"之后 goodput 掉到 {rlo:.0f}–{rhi:.0f} B/ns，时延 {rllo:.0f}–{rlhi:.0f} ns。"
            "与均匀读一样是崩塌。P=1 的结束快照里 bottom Dat 环上 flit 平均已弹出失败 7.5 次，"
            "bottom Req 环 103 次、top Req 环 455 次：热 HA 的 DAT 在环上绕圈，REQ 也被拒收后在两层 Req 环上绕圈。</li>"
            f"<li>写：offered {wk['offered']:.0f} B/ns 时 goodput {wk['goodput']:.0f} B/ns、时延 {wk['latency']:.0f} ns，"
            f"之后停在 {wlo:.0f}–{whi:.0f} B/ns 的平台，时延 {wllo:.0f}–{wlhi:.0f} ns。"
            "P=1 快照里 bottom Dat 环没有弹出失败，AIC 的 Dat NI 入口积压 1290 个 flit，top Dat 环平均失败 16 次；"
            "Req 环已经在绕圈（top 566 次、bottom 36 次），这一点和均匀写不同。"
            "多余写数据大部分停在环外，所以 goodput 保持平台，没有像读那样继续下滑。</li>"
            "</ul>"
            "<p class='small'>环上数据是仿真结束时 ring_occ.csv 的快照，只取 P=1/64 与 P=1 两点对照，不是时间平均。</p>")
    html.extend(emit_load_root_cause(points, plt, figs))
    html.append("</body></html>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(html))
    (out.parent / "knees.json").write_text(json.dumps(knees, indent=2) + "\n")
    print("Report: " + str(out), flush=True)
    return 0


def emit_collapse_report(labeled, out: Path, hash_ok):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figs = out.parent / "report_figs"
    figs.mkdir(parents=True, exist_ok=True)
    rows = []
    for key, data in labeled:
        stage = data.get("stage_sum") or {}
        traffic = stage.get("traffic") or {}
        valid, done, expected, failure = collective_status(data)
        spread, p99_med, p99_max = _rank_spread(data)
        meta = data.get("meta") or {}
        rows.append({
            "label": key or data.get("label"),
            "pattern": meta.get("traffic_pattern") or stage.get("traffic_pattern") or "",
            "baseline": meta.get("collapse_baseline") or "",
            "scheme": meta.get("collapse_scheme") or data.get("cc_scheme") or "",
            "valid": valid,
            "makespan": float(stage.get("g_soc_time") or 0) if valid else None,
            "goodput": float(stage.get("goodput") or 0),
            "spread": spread,
            "p99_med": p99_med,
            "p99_max": p99_max,
            "done": done,
            "expected": expected,
            "failure": failure,
        })
    patterns = []
    for row in rows:
        if row["pattern"] not in patterns:
            patterns.append(row["pattern"])
    html = ["<!DOCTYPE html><html><head><meta charset='utf-8'><title>崩塌区方案比较</title>",
            "<style>body{font-family:sans-serif;margin:24px} table{border-collapse:collapse} td,th{border:1px solid #ccc;padding:4px 8px} .bad{background:#f8d7da}</style></head><body>",
            "<h1>崩塌区方案比较</h1>",
            "<p>每条流量使用校准后的 bytes/outstanding。hw_only 关闭 bottom DAT cap；"
            "off_cap 保留静态 cap。未完成的点不进入 makespan 比较。</p>"]
    settings_path = Path(__file__).resolve().parent / "collapse_settings.json"
    if settings_path.exists():
        settings = json.loads(settings_path.read_text())
        html.append("<h2>校准结果</h2><table><tr><th>流量</th><th>bytes/txn</th><th>outstanding</th>"
                    "<th>进入崩塌区</th><th>说明</th></tr>")
        for name, item in settings.items():
            html.append("<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                name, item.get("bytes_per_txn"), item.get("outstanding"),
                "是" if item.get("collapsed") else "否", item.get("note") or ""))
        html.append("</table>")
    html.append("<p>来源校验：基线 {}；src 补丁 tagext-2026-09-22（默认参数不改变 i-tag/e-tag 行为）。</p>".format(
        "一致" if hash_ok else "已变化"))
    for pattern in patterns:
        subset = [r for r in rows if r["pattern"] == pattern and r["valid"] and r["makespan"]]
        if not subset:
            continue
        fig, ax = plt.subplots(figsize=(10, 4.4))
        labels = [f"{r['baseline']}:{r['scheme']}" for r in subset]
        ax.bar(range(len(subset)), [r["makespan"] for r in subset])
        ax.set_xticks(range(len(subset)))
        ax.set_xticklabels(labels, rotation=70, ha="right", fontsize=7)
        ax.set_ylabel("makespan (ns)")
        ax.set_title(pattern)
        fig.tight_layout()
        name = f"collapse_{pattern}.png"
        fig.savefig(figs / name, dpi=140)
        plt.close(fig)
        html.append(f"<h2>{pattern}</h2><img src='report_figs/{name}' alt='{pattern}'>")
    html.append("<h2>全部运行状态</h2><table><tr><th>标签</th><th>基线</th><th>方案</th><th>有效</th>"
                "<th>makespan</th><th>rank spread</th><th>p99 中位</th><th>p99 最大</th><th>goodput</th><th>状态</th></tr>")
    for row in rows:
        html.append(
            "<tr class='{}'><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{:.4g}</td><td>{}</td></tr>".format(
                "" if row["valid"] else "bad", row["label"], row["baseline"], row["scheme"],
                "是" if row["valid"] else "否",
                "" if row["makespan"] is None else f"{row['makespan']:.1f}",
                "" if row["spread"] is None else f"{row['spread']:.1f}",
                "" if row["p99_med"] is None else f"{row['p99_med']:.1f}",
                "" if row["p99_max"] is None else f"{row['p99_max']:.1f}",
                row["goodput"], row["failure"] or "完成"))
    html.append("</table></body></html>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(html))
    print("Report: " + str(out), flush=True)
    return 0


AREA_DENOM = 100000.0
PARETO_SCENES = ("uniform_read", "uniform_write", "hotspot_read", "hotspot_write")


def pareto4_components(meta, summary):
    """Weighted state bits. The unmodified NoC is 1.0. Formulas are listed in the report."""
    scheme = meta.get("scheme") or summary.get("cc_scheme") or "off"
    if scheme in ("none", "off"):
        scheme = "off"
    aic = 120  # 12 top dies x 10 cores
    ha = 96
    depth = max(1, int(summary.get("dbid_depth") or meta.get("dbid_depth") or 8))
    read_depth = max(1, int(summary.get("dbid_read_depth") or meta.get("dbid_read_depth") or 2))
    dbid_depth = max(depth, read_depth)
    bits = max(1, int(summary.get("deficit_bits") or 6))
    delay = max(0, int(summary.get("deficit_delay") or 3))
    rows = []

    def add(name, value):
        rows.append((name, float(value)))

    def add_rate(kind):
        add(f"{kind} 每成员采样与速率状态", aic * (2 * 64 + 2 * 32 + 4 * 64 + 1))
        add(f"{kind} EWMA/乘加/比较", aic * 5 * 64)

    def add_dbid(policy):
        add("HA pending 队列项", ha * dbid_depth * 160)
        add("授权数与游标", ha * (2 * 32 + 4 * 64))
        if policy == "age":
            add("Age 比较", ha * dbid_depth * 64)
        elif policy == "wdrr":
            add("128 源 WDRR deficit", ha * 128 * (64 + 1))
            add("WDRR 仲裁", ha * 128 * 16)

    dw_base = None
    if scheme.startswith("dw") or "_dw" in scheme:
        dw_base = scheme.split("_dw")[0] if "_dw" in scheme else "off"
    dly_base = None
    if scheme.startswith("dly") or "_dly" in scheme:
        dly_base = scheme.split("_dly")[0] if "_dly" in scheme else "off"
    if dly_base is not None:
        # dlywin per core: window register 10 + probe valid 1 + probe txn id 10 +
        # probe timestamp 12 + target register 12 + comparator 12 + adder/shifter 10.
        add("dlywin 每核窗口/探针/目标/比较/加移位", aic * (10 + 1 + 10 + 12 + 12 + 12 + 10))
        if dly_base == "srcfc":
            add("每核令牌与额度", aic * (24 + 16 + 6))
    elif dw_base is not None:
        # dstwin: 8 per-3DIO-link in-flight counters per core, two window registers
        # (read/write), and 8 comparators counted as 8*width bits.
        wmax = max(int(summary.get("dst_win_read") or meta.get("dst_win_read") or 0),
                   int(summary.get("dst_win_write") or meta.get("dst_win_write") or 0), 1)
        width = int(wmax).bit_length()  # ceil(log2(Wmax + 1))
        add("dstwin 每核 8 条链路在途计数", aic * 8 * width)
        add("dstwin 读/写窗口寄存器", aic * 2 * width)
        add("dstwin 比较器", aic * 8 * width)
        if dw_base == "srcfc":
            add("每核令牌与额度", aic * (24 + 16 + 6))
    elif scheme == "srcfc":
        add("每核令牌与额度", aic * (24 + 16 + 6))
    elif scheme == "deficit":
        add("赤字/速率寄存器", aic * (64 + 32 + bits + 64 + 64 + 1))
        add("延迟快照", aic * bits * max(1, delay))
    elif scheme == "dbid":
        add_dbid("fcfs")
    elif scheme in ("aimd_t20", "aimd"):
        add_rate("AIMD")
    elif scheme in ("hat_t50", "hat"):
        add_rate("HAT")
    elif scheme in ("ecn_t25", "ecn"):
        add_rate("ECN")
    elif scheme == "adbid_m32":
        add_dbid("fcfs")
        add("动态深度寄存器", ha * 4 * 6 + ha * 6 * 64)
    elif scheme == "age_d8":
        add_dbid("age")
    elif scheme == "wdrr_d4":
        add_dbid("wdrr")
    elif scheme == "ecn_adbid":
        add_rate("ECN")
        add_dbid("fcfs")
        add("动态深度寄存器", ha * 4 * 6 + ha * 6 * 64)
    elif scheme == "aimd_age":
        add_rate("AIMD")
        add_dbid("age")
    elif scheme == "tagwin":
        add_rate("tagwin/AIMD")
        add("e-tag 计数采样", aic * 64)
    elif scheme == "tagwdrr":
        add_dbid("wdrr")
        add("i-tag 计数采样", aic * 64)
    elif scheme == "itag_age":
        add("每 CS i-tag 计数，最多 itagMaxTags", 2 * 21 * 2 * 16)
        add("age 比较器", 2 * 21 * 8)
    elif scheme == "itag_deficit":
        add("每 CS 滑窗 succ/fail", 2 * 21 * 2 * 64)
        add("阈值比较器", 2 * 21 * 16)
    elif scheme == "etag_fc":
        add("每 NI e-tag 滑窗与级别比较", (120 + 96) * (64 + 16))
        add("额外 reserve 槽", (120 + 96) * 8)
    return rows


def central_area_components(meta, summary):
    """Weighted state bits for the 6 top + 1 bottom stack, same 1 + bits / 1e5 proxy.

    Returns [(term, bits)]. Central schemes share one request-queue term; the baselines use
    the pareto4_components formulas, rescaled to 6 top dies (i-tag counters live in every
    top CS, so they scale with the number of top dies).
    """
    scheme = meta.get("scheme") or summary.get("cc_scheme") or "none"
    aic, ha, links, tops = 60, 96, 48, 6
    rows = []

    def add(name, value):
        rows.append((name, float(value)))

    c = summary.get("central") or {}
    credit_l = int(c.get("link_credit") or meta.get("ca_link_credit") or 64)
    credit_h = int(c.get("ha_credit") or meta.get("ca_ha_credit") or 16)
    look = int(c.get("look") or meta.get("ca_look") or 4)
    iters = int(c.get("iters") if c.get("iters") is not None else meta.get("ca_iters", 1))
    group = bool(c.get("group_grain") or meta.get("ca_grain") == "group")
    qdepth = int(c.get("qdepth") or meta.get("ca_qdepth") or 64)
    wl, wh = credit_l.bit_length(), credit_h.bit_length()

    def common():
        add("核内请求队列 (HA 7b + 端口 1b) x qdepth", aic * qdepth * 8)

    def counters():
        add("3DIO 链路在途计数", links * wl)
        add("HA 在途计数", ha * wh)

    if scheme == "ca_credit":
        common()
        counters()
        add("FIFO 前瞻窗口请求项", aic * look * 8)
        add("前瞻窗口比较器 (链路 + HA)", aic * look * (wl + wh))
        add("核授权计数与轮转指针", aic * 2 + 6)
    elif scheme == "ca_gislip":
        common()
        counters()
        add("VOQ 位图 60 x 96", aic * ha)
        add("每 VOQ 待决计数 (3 b)", aic * ha * 3)
        ptr_ha = 3 + 4 if group else 6
        add("HA 授权指针", ha * ptr_ha)
        add("链路授权指针", links * 4)
        add("核接受指针", aic * 7)
        add("链路 / HA 每周期令牌计数", links * 6 + ha * 5)
        arb = ha * (tops + 10 if group else aic) + links * 10 + aic * ha
        add("授权/接受仲裁逻辑 (每轮)", arb * max(iters, 0))
        add("填充扫描逻辑", aic * ha)
    elif scheme == "ca_rate":
        common()
        add("每核每链路需求计数 (8 b)", aic * 8 * 8)
        add("每核每链路到达计数 (8 b)", aic * 8 * 8)
        add("每核每链路速率寄存器 (8 b)", aic * 8 * 8)
        add("每核每链路令牌桶 (8 b)", aic * 8 * 8)
        add("注水 (water-filling) 加法器/比较器", links * 10 * 16 + links * 16)
    elif scheme == "dbid":
        depth = max(1, int(summary.get("dbid_depth") or meta.get("dbid_depth") or 8))
        rd = max(1, int(summary.get("dbid_read_depth") or meta.get("dbid_read_depth") or 2))
        add("HA pending 队列项", ha * max(depth, rd) * 160)
        add("授权数与游标", ha * (2 * 32 + 4 * 64))
    elif scheme == "itag_age":
        add("每 CS i-tag 计数 (6 个 top die)", tops * 2 * 21 * 2 * 16)
        add("age 比较器 (6 个 top die)", tops * 2 * 21 * 8)
    return rows


def emit_pareto4_report(labeled, out: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    figs = out.parent / "report_figs"
    figs.mkdir(parents=True, exist_ok=True)
    rows = []
    for key, data in labeled:
        meta = data.get("meta") or {}
        summary = data.get("stage_sum") or {}
        traffic = summary.get("traffic") or {}
        scenario = meta.get("scenario") or ""
        scheme = meta.get("scheme") or summary.get("cc_scheme") or "off"
        if not scenario and key:
            for name in PARETO_SCENES:
                if str(key).startswith(name):
                    scenario = name
                    scheme = str(key)[len(name) + 1:]
                    break
        parts = pareto4_components(meta, summary)
        area = 1.0 + sum(v for _, v in parts) / AREA_DENOM
        if scheme == "adbid_m32" or area >= 2.7:
            continue
        done = traffic.get("done")
        expected = traffic.get("expected_txns")
        valid = (not summary.get("abort_note") and done is not None and expected is not None
                 and int(done) == int(expected) and int(done) > 0)
        rows.append({
            "scenario": scenario, "scheme": scheme, "label": key,
            "area": area, "parts": parts,
            "makespan": global_makespan(data.get("summary") or []) if valid else None,
            "done": done, "expected": expected,
            "abort": summary.get("abort_note") or "",
            "valid": valid,
        })

    def front(items):
        keep = []
        for row in items:
            dominated = any(
                other["area"] <= row["area"] and other["makespan"] <= row["makespan"]
                and (other["area"] < row["area"] or other["makespan"] < row["makespan"])
                for other in items if other is not row)
            if not dominated:
                keep.append(row)
        return sorted(keep, key=lambda r: r["area"])

    html = ["<!DOCTYPE html><html><head><meta charset='utf-8'><title>四场景 Pareto</title>",
            "<style>body{font-family:sans-serif;max-width:1100px;margin:24px auto}"
            "table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:4px 8px}"
            "img{max-width:100%}</style></head><body>",
            "<h1>四场景 makespan 与面积</h1>",
            "<p>热点：每个请求以 0.5 的概率打到 HA 分区 0（0x200–0x205），其余在 96 个 HA 上均匀。"
            "tagwin 用 e-tag 压力对源端注入率做 AIMD，不再使用已删除的 bottom DAT 上限。"
            "srcfc / deficit / AIMD / HAT / ECN 使用实验流控参数 112/2/3/16/64，并打开 Dat 通道，"
            "与文档里的 --flow-control on 不是同一套配置。面积 1.0 是不加这些状态的 NoC。"
            "面积代理不小于 2.7 的方案已去掉：adbid_m32、age_d8、wdrr_d4、ecn_adbid、aimd_age、tagwdrr。</p>",
            "<p><a href='../noc_load_curve_hw/report.html'>goodput–注入率曲线</a></p>"]
    for scene in PARETO_SCENES:
        items = [r for r in rows if r["scenario"] == scene and r["valid"] and r["makespan"]]
        fig, ax = plt.subplots(figsize=(8, 5))
        if items:
            ax.scatter([r["area"] for r in items], [r["makespan"] for r in items])
            for r in items:
                ax.annotate(r["scheme"], (r["area"], r["makespan"]), fontsize=7)
            edge = front(items)
            if len(edge) >= 2:
                ax.plot([r["area"] for r in edge], [r["makespan"] for r in edge], "-")
        ax.set_xlabel("面积代理（无额外状态 = 1）")
        ax.set_ylabel("makespan (ns)")
        ax.set_title(scene)
        fig.tight_layout()
        name = f"pareto_{scene}.png"
        fig.savefig(figs / name)
        plt.close(fig)
        html.append(f"<h2>{scene}</h2><img src='report_figs/{name}'>")
        html.append("<table><tr><th>方案</th><th>面积</th><th>makespan ns</th><th>完成</th><th>有效</th><th>面积分项</th></tr>")
        for r in sorted([x for x in rows if x["scenario"] == scene], key=lambda z: z["area"]):
            ms = "" if r["makespan"] is None else f"{r['makespan']:.1f}"
            parts = "; ".join(f"{n}={v:.0f}" for n, v in r["parts"]) or "无"
            html.append(
                f"<tr><td>{html_escape(str(r['scheme']))}</td><td>{r['area']:.4f}</td><td>{ms}</td>"
                f"<td>{r['done']}/{r['expected']}</td><td>{'是' if r['valid'] else '否'}</td>"
                f"<td>{html_escape(parts)}</td></tr>")
        html.append("</table>")
    html.append("</body></html>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(html))
    print("Report: " + str(out), flush=True)
    return 0


def emit_collective_list_report(labeled, out: Path):
    html = ["<!DOCTYPE html><html><head><meta charset='utf-8'><title>集合通信</title>",
            "<style>body{font-family:sans-serif;max-width:900px;margin:24px auto}"
            "table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:4px 8px}"
            "</style></head><body><h1>集合通信完成情况</h1>",
            "<p>broadcast、gather、reduce 的事务数远小于 allgather 和 alltoall，makespan 主要反映延迟。</p>",
            "<table><tr><th>运行</th><th>完成</th><th>makespan ns</th></tr>"]
    for key, data in labeled:
        summary = data.get("stage_sum") or {}
        traffic = summary.get("traffic") or {}
        done = traffic.get("done")
        expected = traffic.get("expected_txns")
        valid = (not summary.get("abort_note") and done is not None and expected is not None
                 and int(done) == int(expected) and int(done) > 0)
        ms = global_makespan(data.get("summary") or []) if valid else None
        html.append(
            f"<tr><td>{html_escape(str(key))}</td><td>{done}/{expected}</td>"
            f"<td>{'' if ms is None else f'{ms:.1f}'}</td></tr>")
    html.append("</table></body></html>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(html))
    print("Report: " + str(out), flush=True)
    return 0


RANK10_SCENES = (
    "uniform_read", "uniform_write", "hotspot_read", "hotspot_write",
    "broadcast", "gather", "reduce", "allgather", "allreduce", "alltoall",
)
LATENCY_SCENES = ("broadcast", "gather", "reduce")


def area_makespan_front(items):
    """Schemes not dominated on both area and makespan. Smaller is better on each axis."""
    keep = []
    for row in items:
        dominated = any(
            other["area"] <= row["area"] and other["makespan"] <= row["makespan"]
            and (other["area"] < row["area"] or other["makespan"] < row["makespan"])
            for other in items if other is not row)
        if not dominated:
            keep.append(row)
    return sorted(keep, key=lambda r: (r["area"], r["makespan"], r["scheme"]))


def _rank10_rows(root: Path, scenes):
    from collapse_batch import active_schemes
    allowed = {name for name, _ in active_schemes()}
    rows = []
    if not root.exists():
        return rows
    for child in sorted(p for p in root.iterdir() if p.is_dir()):
        if not (child / "run.json").exists():
            continue
        data = load_run(child)
        meta = data.get("meta") or {}
        scenario = meta.get("scenario") or ""
        scheme = meta.get("scheme") or ""
        if not scenario:
            for name in scenes:
                if child.name.startswith(name + "_"):
                    scenario = name
                    scheme = child.name[len(name) + 1:]
                    break
        if scenario not in scenes or scheme not in allowed:
            continue
        summary = data.get("stage_sum") or {}
        traffic = summary.get("traffic") or {}
        parts = pareto4_components(meta if meta.get("scheme") else {"scheme": scheme, **meta}, summary)
        area = 1.0 + sum(v for _, v in parts) / AREA_DENOM
        done = traffic.get("done")
        expected = traffic.get("expected_txns")
        valid = (not summary.get("abort_note") and done is not None and expected is not None
                 and int(done) == int(expected) and int(done) > 0)
        ms = global_makespan(data.get("summary") or []) if valid else None
        if valid and not ms:
            ms = None
            valid = False
        rows.append({
            "scenario": scenario, "scheme": scheme, "area": area,
            "makespan": ms if valid else None, "valid": valid,
            "done": done, "expected": expected,
            "abort": summary.get("abort_note") or "",
        })
    return rows


def emit_rank10_report(pareto_dir: Path, collective_dir: Path, out: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    from collapse_batch import active_schemes
    schemes = [name for name, _ in active_schemes()]
    rows = _rank10_rows(pareto_dir, RANK10_SCENES[:4])
    rows += _rank10_rows(collective_dir, RANK10_SCENES[4:])
    by = {(r["scenario"], r["scheme"]): r for r in rows}

    rank = {}
    for scene in RANK10_SCENES:
        present = []
        missing = []
        for scheme in schemes:
            row = by.get((scene, scheme))
            if row and row["valid"] and row["makespan"] is not None:
                present.append(row)
            else:
                missing.append(scheme)
        present.sort(key=lambda r: (round(r["makespan"], 1), r["scheme"]))
        for i, row in enumerate(present):
            if i == 0 or round(row["makespan"], 1) != round(present[i - 1]["makespan"], 1):
                place = i + 1
            rank[(scene, row["scheme"])] = place
        missing_rank = len(present) + 1
        for scheme in missing:
            rank[(scene, scheme)] = missing_rank

    avg = []
    for scheme in schemes:
        ranks = [rank[(scene, scheme)] for scene in RANK10_SCENES]
        avg.append({
            "scheme": scheme,
            "avg_rank": sum(ranks) / len(RANK10_SCENES),
            "ranks": {scene: rank[(scene, scheme)] for scene in RANK10_SCENES},
            "area": next((by[(s, scheme)]["area"] for s in RANK10_SCENES if (s, scheme) in by), None),
        })
    avg.sort(key=lambda r: (r["avg_rank"], r["scheme"]))
    contenders = [r for r in avg if r["scheme"] != "off"]
    place = 1
    for i, row in enumerate(contenders):
        if i > 0 and row["avg_rank"] != contenders[i - 1]["avg_rank"]:
            place = i + 1
        row["avg_place"] = place
    top = [r["scheme"] for r in contenders if r["avg_place"] <= 3]

    figs = out.parent / "report_figs"
    figs.mkdir(parents=True, exist_ok=True)
    matrix = [[rank[(scene, scheme)] for scheme in schemes] for scene in RANK10_SCENES]
    fig, ax = plt.subplots(figsize=(12, 6))
    im = ax.imshow(matrix, aspect="auto")
    ax.set_xticks(range(len(schemes)))
    ax.set_xticklabels(schemes, rotation=45, ha="right")
    ax.set_yticks(range(len(RANK10_SCENES)))
    ax.set_yticklabels(RANK10_SCENES)
    for i, scene in enumerate(RANK10_SCENES):
        for j, scheme in enumerate(schemes):
            ax.text(j, i, str(matrix[i][j]), ha="center", va="center", fontsize=8)
    ax.set_title("名次（1 最快）")
    fig.colorbar(im, ax=ax, label="rank")
    fig.tight_layout()
    fig.savefig(figs / "rank10_heatmap.png", dpi=140)
    plt.close(fig)

    colors = {scheme: plt.get_cmap("tab20")(i) for i, scheme in enumerate(schemes)}
    fronts = {}
    for scene in RANK10_SCENES:
        items = []
        for scheme in schemes:
            row = by.get((scene, scheme))
            if row and row["valid"] and row["makespan"] is not None:
                items.append(row)
        edge = area_makespan_front(items)
        fronts[scene] = [row["scheme"] for row in edge]
        front_names = set(fronts[scene])
        fig, ax = plt.subplots(figsize=(8.6, 5.4))
        line = []
        for row in edge:
            pt = (row["area"], row["makespan"])
            if pt not in line:
                line.append(pt)
        if len(line) >= 2:
            ax.plot([a for a, _ in line], [m for _, m in line],
                    "--", color="#d00000", lw=1.3, zorder=1, label="Pareto 前沿")
        for row in items:
            on = row["scheme"] in front_names
            ax.scatter(
                row["area"], row["makespan"],
                s=120 if on else 50, marker="D" if on else "o",
                color=colors[row["scheme"]],
                edgecolors="black" if on else "white",
                zorder=3, label=row["scheme"])
        makespans = [row["makespan"] for row in items]
        if len(makespans) >= 3:
            ordered_ms = sorted(makespans)
            if ordered_ms[-1] > 1.4 * ordered_ms[-2]:
                cluster = [row for row in items if row["makespan"] <= ordered_ms[-2] * 1.05]
                if len(cluster) >= 2:
                    axins = ax.inset_axes([0.42, 0.42, 0.55, 0.5])
                    if len(line) >= 2:
                        axins.plot([a for a, _ in line], [m for _, m in line],
                                   "--", color="#d00000", lw=1.0, zorder=1)
                    for row in cluster:
                        on = row["scheme"] in front_names
                        axins.scatter(
                            row["area"], row["makespan"],
                            s=70 if on else 28, marker="D" if on else "o",
                            color=colors[row["scheme"]],
                            edgecolors="black" if on else "white", zorder=3)
                    pad_x = max(0.02, (max(r["area"] for r in cluster) - min(r["area"] for r in cluster)) * 0.08)
                    pad_y = max(1.0, (max(r["makespan"] for r in cluster) - min(r["makespan"] for r in cluster)) * 0.15)
                    axins.set_xlim(min(r["area"] for r in cluster) - pad_x,
                                   max(r["area"] for r in cluster) + pad_x)
                    axins.set_ylim(min(r["makespan"] for r in cluster) - pad_y,
                                   max(r["makespan"] for r in cluster) + pad_y)
                    axins.tick_params(labelsize=7)
                    axins.set_title("去掉远端点", fontsize=8)
                    ax.indicate_inset_zoom(axins, edgecolor="#6c757d")
        ax.set_xlabel("面积代理（无额外状态 = 1）")
        ax.set_ylabel("makespan (ns)")
        ax.set_title(scene + "：makespan—面积")
        ax.grid(True, alpha=0.25)
        ax.legend(loc="center left", bbox_to_anchor=(1.02, 0.5), fontsize=8, frameon=False)
        fig.tight_layout()
        fig.savefig(figs / f"pareto10_{scene}.png", dpi=140, bbox_inches="tight")
        plt.close(fig)

    front_count = {scheme: sum(scheme in fronts[scene] for scene in RANK10_SCENES) for scheme in schemes}
    count_order = sorted(schemes, key=lambda s: (-front_count[s], s))
    fig, ax = plt.subplots(figsize=(9, 4.2))
    ax.bar(range(len(count_order)), [front_count[s] for s in count_order],
           color=[colors[s] for s in count_order])
    ax.set_xticks(range(len(count_order)))
    ax.set_xticklabels(count_order, rotation=40, ha="right")
    ax.set_ylabel("落在前沿上的场景数")
    ax.set_ylim(0, len(RANK10_SCENES) + 0.5)
    ax.set_title("十个场景的 Pareto 前沿出现次数")
    for i, scheme in enumerate(count_order):
        ax.text(i, front_count[scheme] + 0.15, str(front_count[scheme]), ha="center", fontsize=8)
    fig.tight_layout()
    fig.savefig(figs / "pareto10_counts.png", dpi=140)
    plt.close(fig)

    html = ["<!DOCTYPE html><html><head><meta charset='utf-8'><title>十场景排行</title>",
            "<style>body{font-family:sans-serif;max-width:1100px;margin:24px auto}"
            "table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:4px 8px}"
            "img{max-width:100%}</style></head><body>",
            "<h1>十场景 makespan 排行</h1>",
            "<p>每个场景按 makespan 从小到大排名。makespan 相同（精确到 0.1 ns）则名次相同，"
            "下一名次跳过并列占用的位置。未完成的并列排在所有完成者之后。"
            "broadcast、gather、reduce 事务数很少，名次主要反映延迟。"
            "平均名次最小的前 3 档是 Top3，同一档里的方案都列入；off 没有可细化的逻辑，不进入 Top3。</p>",
            f"<p>Top3：{html_escape(', '.join(top) if top else '无')}</p>",
            "<img src='report_figs/rank10_heatmap.png'>",
            "<h2>makespan–面积 Pareto</h2>",
            "<p>每个场景同时看面积和 makespan，两项都是越小越好。"
            "一个方案在前沿上，表示没有另一个方案面积不更大、makespan 不更长，并且至少有一项更优。"
            "off 的面积是 1.00，是最小的，所以它在每个场景的前沿上。"
            "菱形是前沿上的点，圆点是被支配的点。纵轴被单个远端点拉开时，图内小窗放大其余点。</p>",
            "<img src='report_figs/pareto10_counts.png'>",
            "<table><tr><th>方案</th><th>面积</th><th>前沿场景数</th>"]
    html.append("".join(f"<th>{html_escape(s)}</th>" for s in RANK10_SCENES))
    html.append("</tr>")
    area_of = {row["scheme"]: row["area"] for row in avg}
    for scheme in count_order:
        cells = "".join(
            "<td>前沿</td>" if scheme in fronts[scene] else "<td></td>"
            for scene in RANK10_SCENES)
        area = area_of.get(scheme)
        area_txt = "" if area is None else f"{area:.4f}"
        html.append(
            f"<tr><td>{html_escape(scheme)}</td><td>{area_txt}</td>"
            f"<td>{front_count[scheme]}</td>{cells}</tr>")
    html.append("</table>")
    for scene in RANK10_SCENES:
        names = "、".join(fronts[scene]) if fronts[scene] else "无"
        html.append(f"<h3>{html_escape(scene)}</h3>")
        html.append(f"<p>前沿：{html_escape(names)}</p>")
        html.append(f"<img src='report_figs/pareto10_{html_escape(scene)}.png'>")
    html.append("<h2>平均排名</h2><table><tr><th>方案</th><th>面积</th><th>平均名次</th>")
    html.append("".join(f"<th>{html_escape(s)}</th>" for s in RANK10_SCENES))
    html.append("</tr>")
    for row in avg:
        cells = "".join(f"<td>{row['ranks'][s]}</td>" for s in RANK10_SCENES)
        area = "" if row["area"] is None else f"{row['area']:.4f}"
        html.append(
            f"<tr><td>{html_escape(row['scheme'])}</td><td>{area}</td>"
            f"<td>{row['avg_rank']:.2f}</td>{cells}</tr>")
    html.append("</table>")
    for scene in RANK10_SCENES:
        note = "（事务数少，主要是延迟）" if scene in LATENCY_SCENES else ""
        html.append(f"<h2>{html_escape(scene)}{note}</h2>")
        html.append("<table><tr><th>名次</th><th>方案</th><th>makespan ns</th><th>面积</th><th>完成</th></tr>")
        ordered = sorted(schemes, key=lambda s: (rank[(scene, s)], s))
        for scheme in ordered:
            row = by.get((scene, scheme))
            ms = "" if not row or row["makespan"] is None else f"{row['makespan']:.1f}"
            area = "" if not row else f"{row['area']:.4f}"
            done = "缺" if not row else f"{row['done']}/{row['expected']}"
            html.append(
                f"<tr><td>{rank[(scene, scheme)]}</td><td>{html_escape(scheme)}</td>"
                f"<td>{ms}</td><td>{area}</td><td>{done}</td></tr>")
        html.append("</table>")
    html.append("</body></html>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(html))
    payload = {
        "top3": top,
        "average": avg,
        "pareto_front": fronts,
        "pareto_count": front_count,
    }
    (out.parent / "top3.json").write_text(json.dumps(payload, indent=2) + "\n")
    print("Report: " + str(out), flush=True)
    print("Top3: " + ", ".join(top), flush=True)
    print("Pareto:", ", ".join(f"{s}={front_count[s]}" for s in count_order), flush=True)
    for scene in RANK10_SCENES:
        print(f"  {scene}: {', '.join(fronts[scene])}", flush=True)
    return 0


def uarch_area(ideal):
    """Exact bit counts for the cycle-level designs. Replaces the ideal proxy."""
    aic, ha, cs = 120, 96, 42
    bucket = 9 + 12 + 5  # Q0.8 rate, 12-bit acc, 5-bit tokens
    ewma = 9
    deficit = 16
    tree = 7 * 16  # ceil(log2(120)) partial sums, shared per die, counted once per die below
    dies_aic, dies_ha = 12, 2
    if ideal == "srcfc":
        bits = aic * (46 + bucket)
    elif ideal == "deficit":
        bits = (aic + ha) * (bucket + deficit) + (dies_aic + dies_ha) * tree
    elif ideal in ("aimd_t20", "hat_t50", "ecn_t25", "tagwin"):
        bits = (aic + ha) * (bucket + ewma) + (dies_aic + dies_ha) * tree
    elif ideal == "dbid":
        # 8-entry table x 160-bit item, 4-deep grant pipe x 64-bit rsp, 8-bit outstanding
        bits = ha * (8 * 160 + 4 * 64 + 8)
    elif ideal == "itag_age":
        bits = cs * (16 + 8)  # 16-bit age, 8-bit live count
    elif ideal == "itag_deficit":
        bits = cs * (8 + 8 + 16)  # sat succ/fail and threshold
    elif ideal == "etag_fc":
        bits = (aic + ha) * (8 + 2)  # 8-bit window, 2-bit level
    else:
        bits = 0
    return 1.0 + bits / AREA_DENOM, bits


def emit_uarch_compare(pareto_dir, collective_dir, uarch_dir, out: Path):
    ideal_rows = _rank10_rows(pareto_dir, RANK10_SCENES[:4])
    ideal_rows += _rank10_rows(collective_dir, RANK10_SCENES[4:])
    ua_rows = _rank10_rows(uarch_dir, RANK10_SCENES)
    # ua scheme names are ideal + "_ua"; _rank10_rows filters by active_schemes, so load directly.
    from collapse_batch import UA
    allowed = set(UA)
    extra = []
    if uarch_dir.exists():
        for child in sorted(p for p in uarch_dir.iterdir() if p.is_dir() and (p / "run.json").exists()):
            data = load_run(child)
            meta = data.get("meta") or {}
            scenario = meta.get("scenario") or ""
            scheme = meta.get("scheme") or ""
            ideal = meta.get("ideal") or (scheme[:-3] if scheme.endswith("_ua") else "")
            if scenario not in RANK10_SCENES or ideal not in allowed:
                continue
            summary = data.get("stage_sum") or {}
            traffic = summary.get("traffic") or {}
            done, expected = traffic.get("done"), traffic.get("expected_txns")
            valid = (not summary.get("abort_note") and done is not None and expected is not None
                     and int(done) == int(expected) and int(done) > 0)
            ms = global_makespan(data.get("summary") or []) if valid else None
            if not ms:
                valid = False
            extra.append({"scenario": scenario, "scheme": ideal, "makespan": ms if valid else None,
                          "valid": valid, "done": done, "expected": expected})
    ua = {(r["scenario"], r["scheme"]): r for r in extra}
    ideal = {(r["scenario"], r["scheme"]): r for r in ideal_rows}
    schemes = sorted({s for _, s in ua})

    def average_rank(use_ua):
        total = {}
        for scene in RANK10_SCENES:
            items = []
            for r in ideal_rows:
                if r["scenario"] != scene:
                    continue
                ms, area = r["makespan"], r["area"]
                if use_ua and (scene, r["scheme"]) in ua:
                    b = ua[(scene, r["scheme"])]
                    ms = b["makespan"] if b["valid"] else None
                    area = uarch_area(r["scheme"])[0]
                items.append((float("inf") if ms is None else ms, area, r["scheme"]))
            items.sort()
            for i, (_, _, name) in enumerate(items, start=1):
                total[name] = total.get(name, 0) + i
        return sorted((v / len(RANK10_SCENES), n) for n, v in total.items())
    html = ["<!DOCTYPE html><html><head><meta charset='utf-8'><title>微架构对比</title>",
            "<style>body{font-family:sans-serif;max-width:1000px;margin:24px auto}"
            "table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:4px 8px}"
            "</style></head><body><h1>理想化与周期级微架构</h1>",
            "<p>细化方案默认关闭。面积按 docs/uarch_top3.md 的位宽计算，替换理想化面积代理。"
            "Q0.8 把 0.20 舍入成 51/256，把 0.05 舍入成 13/256，这两处是推断。"
            "归约树每级 1 拍、令牌桶深 16、DBID 授权流水 4 拍 HA 时钟，也是推断。</p>"]
    before, after = average_rank(False), average_rank(True)
    html.append("<h2>平均排名变化</h2><table><tr><th>名次</th><th>理想化</th><th>细化后</th></tr>")
    for i in range(len(before)):
        html.append(
            f"<tr><td>{i + 1}</td><td>{html_escape(before[i][1])} {before[i][0]:.2f}</td>"
            f"<td>{html_escape(after[i][1])} {after[i][0]:.2f}</td></tr>")
    html.append("</table>")
    for scheme in schemes:
        area, bits = uarch_area(scheme)
        ideal_area = next((ideal[(s, scheme)]["area"] for s in RANK10_SCENES if (s, scheme) in ideal), None)
        html.append(f"<h2>{html_escape(scheme)}</h2>")
        html.append(f"<p>理想化面积 {'' if ideal_area is None else f'{ideal_area:.4f}'}，"
                    f"微架构面积 {area:.4f}（{bits:.0f} bit）。</p>")
        html.append("<table><tr><th>场景</th><th>理想化 ns</th><th>微架构 ns</th><th>差</th><th>完成</th></tr>")
        for scene in RANK10_SCENES:
            a = ideal.get((scene, scheme))
            b = ua.get((scene, scheme))
            am = None if not a or not a["valid"] else a["makespan"]
            bm = None if not b or not b["valid"] else b["makespan"]
            delta = "" if am is None or bm is None else f"{bm - am:.1f}"
            done = "缺" if not b else f"{b['done']}/{b['expected']}"
            html.append(
                f"<tr><td>{html_escape(scene)}</td>"
                f"<td>{'' if am is None else f'{am:.1f}'}</td>"
                f"<td>{'' if bm is None else f'{bm:.1f}'}</td>"
                f"<td>{delta}</td><td>{done}</td></tr>")
        html.append("</table>")
    html.append("</body></html>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(html))
    print("Report: " + str(out), flush=True)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", nargs="?", type=Path)
    parser.add_argument("--read-off", type=Path)
    parser.add_argument("--read-on", type=Path)
    parser.add_argument("--read-req", type=Path)
    parser.add_argument("--read-req-dat", type=Path)
    parser.add_argument("--write-off", type=Path)
    parser.add_argument("--write-on", type=Path)
    parser.add_argument("--write-req", type=Path)
    parser.add_argument("--write-req-dat", type=Path)
    parser.add_argument("--run", action="append", default=[],
                        help="labeled run LABEL=DIR; repeat for comparison reports")
    parser.add_argument("--grid", action="store_true",
                        help="write-only FC parameter-grid report")
    parser.add_argument("--cc", action="store_true",
                        help="write-only congestion-control comparison report")
    parser.add_argument("--soc", action="store_true",
                        help="full 12-top + 2-bottom congestion-control report")
    parser.add_argument("--sweep", action="store_true",
                        help="6-top + 1-bottom staged parameter-sweep report")
    parser.add_argument("--collective-pareto", action="store_true",
                        help="uniform/collective congestion-control Pareto report")
    parser.add_argument("--load-curve", action="store_true",
                        help="open-loop offered-load goodput curves")
    parser.add_argument("--pareto4", action="store_true",
                        help="four-scenario makespan/area Pareto")
    parser.add_argument("--collective-list", action="store_true",
                        help="completion table for a collective batch")
    parser.add_argument("--uarch-list", action="store_true",
                        help="completion table for a microarchitecture batch")
    parser.add_argument("--uarch-compare", action="store_true")
    parser.add_argument("--uarch-dir", type=Path)
    parser.add_argument("--rank10", action="store_true",
                        help="rank 4 reused scenarios plus 6 collectives")
    parser.add_argument("--pareto-dir", type=Path)
    parser.add_argument("--collective-dir", type=Path)
    parser.add_argument("--collapse-pareto", action="store_true",
                        help="collapse-region scheme comparison")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    labeled = []
    if args.run_dir and not args.run:
        labeled.append((None, load_run(args.run_dir.resolve())))
    for spec in args.run:
        if "=" not in spec:
            parser.error("--run needs LABEL=DIR")
        key, path = spec.split("=", 1)
        labeled.append((key, load_run(Path(path).resolve())))
    for key, path in (
        ("read_off", args.read_off or args.read_on),
        ("read_req", args.read_req),
        ("read_req_dat", args.read_req_dat),
        ("write_off", args.write_off),
        ("write_req", args.write_req or args.write_on),
        ("write_req_dat", args.write_req_dat),
    ):
        if path:
            labeled.append((key, load_run(path.resolve())))
    if args.rank10:
        pareto_dir = (args.pareto_dir or (REPO / "out/noc_pareto4")).resolve()
        collective_dir = (args.collective_dir or (REPO / "out/noc_collective11")).resolve()
        if args.output:
            out = args.output
        else:
            out = collective_dir / "rank10.html"
        return emit_rank10_report(pareto_dir, collective_dir, out)
    if args.uarch_compare:
        pareto_dir = (args.pareto_dir or (REPO / "out/noc_pareto4")).resolve()
        collective_dir = (args.collective_dir or (REPO / "out/noc_collective11")).resolve()
        uarch_dir = (args.uarch_dir or (REPO / "out/noc_uarch_top3")).resolve()
        out = args.output or (uarch_dir / "compare.html")
        return emit_uarch_compare(pareto_dir, collective_dir, uarch_dir, out)
    if not labeled:
        parser.error("need a run_dir or labeled --read-off/--read-req/... or --run")

    if args.collective_list or args.uarch_list:
        if args.output:
            out = args.output
        elif args.run_dir:
            out = args.run_dir.resolve() / "report.html"
        else:
            out = Path("report.html")
        return emit_collective_list_report(labeled, out)
    if args.pareto4:
        if args.output:
            out = args.output
        elif args.run_dir:
            out = args.run_dir.resolve() / "report.html"
        else:
            out = Path("report.html")
        return emit_pareto4_report(labeled, out)
    if args.load_curve:
        if args.output:
            out = args.output
        elif args.run_dir:
            out = args.run_dir.resolve() / "report.html"
        else:
            out = Path("report.html")
        return emit_load_curve_report(labeled, out)
    if args.collapse_pareto:
        if args.output:
            out = args.output
        elif args.run_dir:
            out = args.run_dir.resolve() / "report.html"
        else:
            out = Path("report.html")
        manifest = json.loads((REPO / "provenance/esl-2026-09-15.json").read_text())
        hashes = {item["path"]: sha(REPO / item["path"]) for item in manifest["files"]}
        hash_ok = all(hashes[item["path"]] == item["sha256"] for item in manifest["files"])
        return emit_collapse_report(labeled, out, hash_ok)
    if args.grid or args.cc or args.soc or args.sweep or args.collective_pareto or args.collapse_pareto:
        print("congestion-control comparison reports were removed; "
              "use the default makespan report or --load-curve", flush=True)
        return 2
    if False and (args.grid or args.cc or args.soc or args.sweep or args.collective_pareto):
        if args.output:
            out = args.output
        elif args.run_dir:
            out = args.run_dir.resolve() / "report.html"
        else:
            out = Path("report.html")
        manifest = json.loads((REPO / "provenance/esl-2026-09-15.json").read_text())
        hashes = {item["path"]: sha(REPO / item["path"]) for item in manifest["files"]}
        hash_ok = all(hashes[item["path"]] == item["sha256"] for item in manifest["files"])
        if args.collective_pareto:
            return emit_collective_pareto_report(
                labeled, out, hash_ok, hashes, manifest)
        if args.sweep:
            return emit_sweep_report(labeled, out, hash_ok, hashes, manifest)
        if args.soc:
            return emit_soc_report(labeled, out, hash_ok, hashes, manifest)
        if args.cc:
            return emit_cc_report(labeled, out, hash_ok, hashes, manifest)
        return emit_write_grid_report(labeled, out, hash_ok, hashes, manifest)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    if args.output:
        out = args.output
    elif args.run_dir:
        out = args.run_dir.resolve() / "report.html"
    else:
        out = Path("report.html")
    figs = out.parent / "report_figs"
    figs.mkdir(parents=True, exist_ok=True)

    manifest = json.loads((REPO / "provenance/esl-2026-09-15.json").read_text())
    hashes = {item["path"]: sha(REPO / item["path"]) for item in manifest["files"]}
    hash_ok = all(hashes[item["path"]] == item["sha256"] for item in manifest["files"])

    figures = []

    def add_fig(title, fig, name):
        path = figs / name
        save_fig(fig, path)
        plt.close(fig)
        figures.append((title, f"report_figs/{name}"))

    draw_topology(figs / "topology.png")
    figures.append(("Top die ring topology", "report_figs/topology.png"))

    by_op = {"read": {}, "write": {}}
    for key, data in labeled:
        by_op.setdefault(data["op"], {})[data["flow"]] = data

    flows_order = ("off", "on", "req", "req_dat")
    flow_label = {"off": "FC off", "on": "FC on (top Req)", "req": "FC on (Req)",
                  "req_dat": "FC on (Req+Dat)"}
    colors = plt.cm.tab10.colors

    fig, ax = plt.subplots(figsize=(7.6, 4.2))
    labels, values, bar_colors = [], [], []
    palette = ["#277da1", "#4d908e", "#90be6d", "#f8961e", "#f3722c", "#f94144"]
    i = 0
    for op in ("read", "write"):
        for flow in flows_order:
            data = (by_op.get(op) or {}).get(flow)
            if not data:
                continue
            labels.append(f"{op}\n{flow_label[flow]}")
            values.append(global_makespan(data["summary"]))
            bar_colors.append(palette[i % len(palette)])
            i += 1
    if values:
        ax.bar(labels, values, color=bar_colors)
        ax.set_ylabel("makespan (ns)")
        ax.set_title("Makespan: all 10 AI cores finished")
        for i, v in enumerate(values):
            ax.text(i, v, f"{v:.1f}", ha="center", va="bottom", fontsize=8)
        add_fig("makespan (10 AI cores)", fig, "makespan.png")
    else:
        plt.close(fig)

    xmax = {}
    ymax = {}
    for op, flows in by_op.items():
        xs, ys = [0.0], [0]
        for data in flows.values():
            for r in data["progress"]:
                xs.append(float(r["time_ns"]))
                ys.append(int(r["bytes_done"]))
        xmax[op] = max(xs)
        ymax[op] = max(ys)

    for op in ("read", "write"):
        flows = by_op.get(op) or {}
        if not flows:
            continue
        for flow in flows_order:
            data = flows.get(flow)
            if not data:
                continue
            fig, ax = plt.subplots(figsize=(10, 5.4))
            groups = {}
            for r in data["progress"]:
                groups.setdefault(int(r["group"]), []).append(r)
            for g, series in sorted(groups.items()):
                xs = [float(r["time_ns"]) for r in series]
                ys = [int(r["bytes_done"]) for r in series]
                ax.plot(xs, ys, "-", color=colors[g % len(colors)], label=f"C{g}", lw=1.4)
            ax.set_xlabel("time (ns)")
            ax.set_ylabel("bytes transferred")
            ax.set_title(f"{op} {flow_label[flow]}: 10 AI cores, cumulative completed bytes")
            if xmax.get(op):
                ax.set_xlim(0, xmax[op] * 1.02)
            if ymax.get(op):
                ax.set_ylim(0, ymax[op] * 1.05)
            ax.legend(ncol=5, fontsize=8)
            add_fig(f"{op} {flow_label[flow]} completion", fig, f"{op}_{flow}_completion.png")

            fig, ax = plt.subplots(figsize=(9.2, 4.2))
            cores = sorted(int(r["group"]) for r in data["summary"])
            ys = [core_finish(data, g) for g in cores]
            ax.bar([f"C{g}" for g in cores], ys, color="#277da1")
            ax.set_ylabel("last txn done (ns)")
            ax.set_title(f"{op} {flow_label[flow]}: when each AI core finished")
            for i, v in enumerate(ys):
                ax.text(i, v, f"{v:.0f}", ha="center", va="bottom", fontsize=7)
            add_fig(f"{op} {flow_label[flow]} per-core finish", fig, f"{op}_{flow}_finish.png")

            fig, ax = plt.subplots(figsize=(10, 4.4))
            metrics = ("inject_succ", "inject_fail", "eject_succ", "eject_fail")
            metric_colors = ["#277da1", "#f94144", "#43aa8b", "#f8961e"]
            rows = {int(r["core"]): r for r in data["ring"]}
            core_ids = [c for c in range(10) if c in rows]
            x = range(len(core_ids))
            width = 0.18
            for i, metric in enumerate(metrics):
                vals = [int(rows[c].get(metric) or 0) for c in core_ids]
                ax.bar([xi + (i - 1.5) * width for xi in x], vals, width,
                       label=metric, color=metric_colors[i])
            ax.set_xticks(list(x))
            ax.set_xticklabels([f"C{c}" for c in core_ids])
            ax.set_ylabel("count")
            ax.set_title(f"{op} {flow_label[flow]}: on-ring / off-ring (success=flits, fail=cycle events)")
            ax.legend(fontsize=8)
            add_fig(f"{op} {flow_label[flow]} ring counters", fig, f"{op}_{flow}_ring.png")

    first_meta = labeled[0][1]["meta"]
    first_sum = labeled[0][1]["stage_sum"]
    os_n = first_meta.get("outstanding", first_sum.get("traffic", {}).get("outstanding", 512))
    bpt = first_meta.get("bytes_per_txn", first_sum.get("traffic", {}).get("bytes_per_txn", 512))
    target = labeled[0][1]["target"]

    html = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>DV200 NoC makespan</title>",
        "<style>body{font-family:sans-serif;max-width:1100px;margin:24px auto;color:#133}",
        "table{border-collapse:collapse;width:100%;margin:12px 0}td,th{border:1px solid #9aa;padding:6px}",
        "th{background:#edf2f4}.bad{background:#f8d7da}.ok{background:#d8f3dc}",
        "img{max-width:100%;border:1px solid #ccc;margin:8px 0}",
        "code{background:#f4f1ea;padding:1px 4px}</style></head><body>",
        "<h1>DV200 NoC makespan</h1>",
        "<p>Traffic is uniform AIC to the 96 HAs on the home bottom die. Makespan is "
        "<b>max(last_done) − min(first_issue)</b> across every core that ran. "
        "Outstanding = {} (0 means hardware_setup read 512 / write 256). "
        "Bytes/txn = {} ({} beats at 64 B). "
        "Original src/ hashes {}.</p>".format(
            os_n, bpt, max(1, int(bpt) // 64), "match" if hash_ok else "CHANGED"),
        "<h2>1. Documented setup used by the model</h2>",
        "<table><tr><th>item</th><th>value</th><th>source</th></tr>",
        "<tr><td>dies</td><td>tops 1-6 on bottom 0, tops 8-13 on bottom 7</td><td>topology.md 1.1</td></tr>",
        "<tr><td>3DIO</td><td>8 ports 0x50-0x57 per top, 48 ports 0x100-0x12f per bottom, 1:1 links</td><td>topology.md 2.3, 3.3, 4.2</td></tr>",
        "<tr><td>clocks</td><td>top NoC 2.5 GHz, bottom NoC and HA 1.8 GHz, AIC 1.5 GHz, mux 2.5 GHz</td><td>noc_setup.md 9, mux3dio p_frequency</td></tr>",
        "<tr><td>HA</td><td>RX 10/13/10/13, TX 17/16/16/20, ring latency 9/2/7/2 cycles, 512 trackers, 134 GB/s</td><td>hardware_setup.md 2.6-2.8, 2.2</td></tr>",
        "<tr><td>HBM latency</td><td>0 ns</td><td>not in the documents</td></tr>",
        "<tr><td>AIC</td><td>read outstanding 512, write 256, 512 B request, 600 GB/s per port</td><td>hardware_setup.md 1.3</td></tr>",
        "<tr><td>mux</td><td>rx/tx 5, pipe 20, AFIFO 6/15 each side, 32 B per 2.5 GHz cycle</td><td>noc_setup.md mux3dio, Afifo.cfg, topology.md 4.1</td></tr>",
        "<tr><td>source FC</td><td>top Req only, 72/4/0x55555 0/8..56/64/128/8</td><td>flowcontrol_setup.md 6.1</td></tr>",
        "<tr><td>write handshake</td><td>REQ then DAT, no DBIDResp</td><td>not described in the documents</td></tr>",
        "</table>",
        "<h3>Topology</h3>",
        "<img src='report_figs/topology.png' alt='top die topology'>",
        "<h2>2. Makespan</h2>",
        "<p>Target = {}. FC on enables only the documented top-die Req flow control.</p>".format(html_escape(target)),
        "<table><tr><th>op</th><th>FC off (ns)</th><th>FC on (ns)</th><th>on vs off %</th></tr>",
    ]

    for op in ("read", "write"):
        flows = by_op.get(op) or {}
        if not flows:
            continue
        vals = {f: global_makespan(flows[f]["summary"]) if f in flows else None for f in flows_order}
        def delta(a, b):
            if a in (None, 0) or b is None:
                return ""
            return "{:.1f}".format(100.0 * (b - a) / a)
        on_key = "on" if "on" in flows else ("req" if "req" in flows else None)
        html.append("<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
            op,
            "" if vals.get("off") is None else "{:.1f}".format(vals["off"]),
            "" if on_key is None or vals.get(on_key) is None else "{:.1f}".format(vals[on_key]),
            delta(vals.get("off"), vals.get(on_key) if on_key else None)))
    html.append("</table>")

    html.append("<h2>Findings</h2><ul>")
    for op in ("read", "write"):
        flows = by_op.get(op) or {}
        if "off" not in flows:
            continue
        off_m = global_makespan(flows["off"]["summary"])
        fcb = {}
        for flow, data in flows.items():
            fcb[flow] = sum(int(r.get("fc_blocked") or 0) for r in data["ring"])
        if "req" in flows:
            req_m = global_makespan(flows["req"]["summary"])
            if abs(req_m - off_m) < 1e-6 and fcb.get("req", 0) == 0:
                html.append(f"<li>{op}: FC on (Req) matches FC off. Token-bucket blocks = 0. "
                            "REQ inject stays below 0.5625 flit/cycle (one REQ per 512 B transaction), "
                            "so source FC on Req never binds.</li>")
            else:
                html.append(f"<li>{op}: FC on (Req) makespan {req_m:.1f} ns vs off {off_m:.1f} ns; "
                            f"fc_blocked={fcb.get('req', 0)}.</li>")
        if "req_dat" in flows:
            dat_m = global_makespan(flows["req_dat"]["summary"])
            coc_fcb = 0
            for r in flows["req_dat"]["ring_detail"]:
                if r.get("role") == "coc":
                    coc_fcb += int(r.get("fc_blocked") or 0)
            html.append(f"<li>{op}: FC on (Req+Dat) makespan {dat_m:.1f} ns vs off {off_m:.1f} ns "
                        f"({0 if not off_m else 100.0*(dat_m-off_m)/off_m:.1f}%). "
                        f"AIC fc_blocked={fcb.get('req_dat', 0)}, COC fc_blocked={coc_fcb}. "
                        + ("AIC Dat token buckets bound (write data inject)." if fcb.get("req_dat", 0) else
                           "COC Dat token buckets bound (read data return)." if coc_fcb else
                           "Dat FC did not record token-bucket blocks.")
                        + "</li>")
    html.append("</ul>")

    html.append("<h2>3. Runs</h2><table><tr><th>label</th><th>op</th><th>FC</th><th>accepted</th>"
                "<th>done</th><th>bytes</th><th>ticks</th><th>makespan ns</th><th>abort</th></tr>")
    for key, data in labeled:
        t = data["stage_sum"].get("traffic", {})
        html.append(
            "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td>"
            "<td>{}</td><td>{:.1f}</td><td>{}</td></tr>".format(
                html_escape(key or data["path"].name), data["op"], data["flow"],
                t.get("accepted"), t.get("done"), t.get("bytes"),
                data["stage_sum"].get("ticks"), global_makespan(data["summary"]),
                html_escape(data["stage_sum"].get("abort_note", ""))))
    html.append("</table>")

    html.append("<h2>4. Per-core finish and latency</h2>")
    for op in ("read", "write"):
        flows = by_op.get(op) or {}
        if not flows:
            continue
        html.append(f"<h3>{op}</h3><table><tr><th>core</th>")
        for flow in flows_order:
            if flow in flows:
                html.append(f"<th>{flow_label[flow]} last_done (ns)</th><th>p50</th><th>p99</th>")
        html.append("</tr>")
        groups = set()
        for data in flows.values():
            groups.update(int(r["group"]) for r in data["summary"])
        for g in sorted(groups):
            html.append(f"<tr><td>C{g}</td>")
            for flow in flows_order:
                if flow not in flows:
                    continue
                row = next((r for r in flows[flow]["summary"] if int(r["group"]) == g), None)
                if not row:
                    html.append("<td></td><td></td><td></td>")
                    continue
                html.append("<td>{:.1f}</td><td>{}</td><td>{}</td>".format(
                    float(row.get("last_done_ns") or 0), row.get("lat_p50"), row.get("lat_p99")))
            html.append("</tr>")
        html.append("</table>")

    html.append("<h2>5. On-ring / off-ring counts</h2>")
    html.append("<p>Per AI core, summed across both ports and all channels/subs. "
                "<code>inject_succ</code> / <code>eject_succ</code> are flit counts; "
                "<code>inject_fail</code> / <code>eject_fail</code> are cycle×direction events. "
                "<code>fc_blocked</code> is inject-fail attributed to the token bucket. "
                "<code>tx_req+tx_dat</code> and <code>rx_rsp+rx_dat</code> are CHI endpoint checks.</p>")
    for key, data in labeled:
        if not data["ring"]:
            continue
        html.append("<h3>{} {}</h3>".format(data["op"], flow_label.get(data["flow"], data["flow"])))
        html.append("<table><tr><th>core</th><th>inject succ</th><th>inject attempt</th><th>inject fail</th>"
                    "<th>fc blocked</th><th>eject succ</th><th>eject fail</th>"
                    "<th>tx_req</th><th>tx_dat</th><th>rx_rsp</th><th>rx_dat</th></tr>")
        for r in data["ring"]:
            html.append(
                "<tr><td>C{core}</td><td>{inject_succ}</td><td>{inject_attempt}</td>"
                "<td>{inject_fail}</td><td>{fc_blocked}</td><td>{eject_succ}</td>"
                "<td>{eject_fail}</td><td>{tx_req}</td><td>{tx_dat}</td><td>{rx_rsp}</td>"
                "<td>{rx_dat}</td></tr>".format(**{k: r.get(k, "") for k in
                    ("core", "inject_succ", "inject_attempt", "inject_fail", "fc_blocked",
                     "eject_succ", "eject_fail", "tx_req", "tx_dat", "rx_rsp", "rx_dat")}))
        html.append("</table>")
        coc = {"inject_succ": 0, "inject_fail": 0, "fc_blocked": 0, "eject_succ": 0, "eject_fail": 0}
        for r in data["ring_detail"]:
            if r.get("role") != "coc":
                continue
            for k in coc:
                coc[k] += int(r.get(k) or 0)
        html.append("<p>COC ports (all 16): inject_succ {inject_succ}, inject_fail {inject_fail}, "
                    "fc_blocked {fc_blocked}, eject_succ {eject_succ}, eject_fail {eject_fail}.</p>".format(**coc))

    html.append("<h2>6. Parameter sources and inferences</h2>")
    assumptions = (labeled[0][1].get("assumptions") or {}).get("assumptions") or []
    conflicts = (labeled[0][1].get("assumptions") or {}).get("conflicts") or []
    html.append("<p>Values below are copied from assumptions.json written by gen_config.py.</p><ul>")
    for line in assumptions:
        html.append("<li>{}</li>".format(html_escape(line)))
    html.append("</ul>")
    if conflicts:
        html.append("<p>Document conflicts, with the value the model uses:</p><ul>")
        for line in conflicts:
            html.append("<li>{}</li>".format(html_escape(line)))
        html.append("</ul>")

    html.append("<h2>7. Provenance</h2><table><tr><th>Original file</th><th>SHA-256</th></tr>")
    for item in manifest["files"]:
        ok = hashes[item["path"]] == item["sha256"]
        html.append(f"<tr class='{'ok' if ok else 'bad'}'><td>{item['path']}</td>"
                    f"<td>{'unchanged' if ok else 'CHANGED'}</td></tr>")
    html.append("</table>")

    html.append("<h2>8. Figures</h2>")
    for title, rel in figures:
        html.append(f"<h3>{html_escape(title)}</h3><img src='{rel}' alt='{html_escape(title)}'>")
    html.append("</body></html>")

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(html))
    print("Report: " + str(out), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

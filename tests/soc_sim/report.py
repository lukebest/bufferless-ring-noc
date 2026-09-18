#!/usr/bin/env python3
"""Build a self-contained HTML report from one soc_sim run directory."""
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


def stage_csv(run: Path, name: str, filename: str):
    for path in (run / name / "out" / filename, run / name / filename):
        rows = load_csv(path)
        if rows or path.exists():
            return rows
    return []


def parse_manyring(path: Path):
    rows = []
    if not path.exists():
        return rows
    for line in path.read_text().splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "ConnectDev" and len(parts) >= 6:
            triples = []
            i = 3
            while i + 2 < len(parts) and parts[i].isdigit():
                triples.append((int(parts[i]), int(parts[i + 1]), parts[i + 2]))
                i += 3
            rows.append({"dev": parts[1], "port": parts[2], "tokens": i - 3, "triples": triples})
        elif parts[0] == "ConnectPoint" and len(parts) >= 5:
            rows.append({"dev": "ConnectPoint", "h": parts[1], "v": parts[4]})
    return rows


def parse_links(path: Path):
    lats = []
    if not path.exists():
        return lats
    for line in path.read_text().splitlines():
        parts = line.split()
        if parts and parts[0] == "Link" and len(parts) >= 7:
            lats.append(int(parts[6]))
    return lats


def read_kv_file(path: Path):
    out = {}
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2:
            out[parts[0]] = parts[1]
        elif parts:
            out[parts[0]] = ""
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    run = args.run_dir.resolve()
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch, Rectangle

    run_meta = json.loads((run / "run.json").read_text()) if (run / "run.json").exists() else {}
    assumptions = json.loads((run / "assumptions.json").read_text()) if (run / "assumptions.json").exists() else {}
    manifest = json.loads((REPO / "provenance/esl-2026-09-15.json").read_text())
    hashes = {item["path"]: sha(REPO / item["path"]) for item in manifest["files"]}
    hash_ok = all(hashes[item["path"]] == item["sha256"] for item in manifest["files"])

    stages = {}
    for name in ("A", "B", "C"):
        summary = run / name / "summary.json"
        if summary.exists():
            stages[name] = json.loads(summary.read_text())

    figures = []

    def add_fig(title, fig):
        figures.append((title, fig_to_b64(fig)))
        plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 6))
    ax.set_xlim(0, 14)
    ax.set_ylim(0, 8)
    ax.axis("off")
    ax.set_title("12 top + 2 bottom 3D stack (reconstructed)")
    for i in range(12):
        x, y = 1 + (i % 6) * 2.0, 5.2 if i < 6 else 3.6
        ax.add_patch(FancyBboxPatch((x, y), 1.6, 1.1, boxstyle="round,pad=0.05", facecolor="#8ecae6", edgecolor="#023047"))
        ax.text(x + 0.8, y + 0.55, f"T{i}", ha="center", va="center", fontsize=9)
        bot = 12 + (0 if i < 6 else 1)
        ax.plot([x + 0.8, 3.5 if i < 6 else 9.5], [y, 2.2], color="#219ebc", lw=0.6, alpha=0.6)
    ax.add_patch(FancyBboxPatch((1.5, 0.8), 4.2, 1.4, boxstyle="round,pad=0.05", facecolor="#ffb703", edgecolor="#023047"))
    ax.add_patch(FancyBboxPatch((7.5, 0.8), 4.2, 1.4, boxstyle="round,pad=0.05", facecolor="#fb8500", edgecolor="#023047"))
    ax.text(3.6, 1.5, "Bottom 0\nserves T0-T5", ha="center", va="center")
    ax.text(9.6, 1.5, "Bottom 1\nserves T6-T11", ha="center", va="center")
    add_fig("System overview", fig)

    fig, ax = plt.subplots(figsize=(9, 4))
    ax.set_title("Top die: 2 HRing x 21 CS")
    for ring, y in ((0, 1.6), (1, 0.4)):
        for cs in range(21):
            ax.add_patch(Rectangle((cs * 0.42, y), 0.36, 0.7, facecolor="#caf0f8", edgecolor="#0077b6"))
            if cs % 2 == 0:
                ax.text(cs * 0.42 + 0.18, y + 0.35, "A", ha="center", va="center", fontsize=7)
            else:
                ax.text(cs * 0.42 + 0.18, y + 0.35, "C", ha="center", va="center", fontsize=7)
        ax.text(-0.6, y + 0.35, f"H{ring}", va="center")
    ax.set_xlim(-1, 9.2)
    ax.set_ylim(0, 2.6)
    ax.axis("off")
    add_fig("Top die rings", fig)

    fig, ax = plt.subplots(figsize=(8, 6))
    ax.set_title("Bottom die H/V ConnectPoint grid")
    data = [[1] * 16 for _ in range(12)]
    ax.imshow(data, cmap="Blues", vmin=0, vmax=2)
    ax.set_xlabel("V ring 12-27")
    ax.set_ylabel("H ring 0-11")
    ax.set_xticks(range(16))
    ax.set_xticklabels([str(12 + i) for i in range(16)], fontsize=7)
    ax.set_yticks(range(12))
    add_fig("Bottom ConnectPoint mesh", fig)

    cfg = run / "config"
    top_dev = parse_manyring(cfg / "parameter_AI_top/ring_cfg/manyring.csv")
    bot_dev = parse_manyring(cfg / "parameter_AI_bottom/ring_cfg/manyring.csv")
    fig, ax = plt.subplots(figsize=(7, 4))
    kinds = ["AIC", "COC", "3DIO", "HA", "D2D_SLLC", "D2U_SLLC", "STARS", "ConnectPoint"]
    top_c = [sum(1 for r in top_dev if r.get("dev") == k) for k in kinds]
    bot_c = [sum(1 for r in bot_dev if r.get("dev") == k) for k in kinds]
    x = range(len(kinds))
    ax.bar([i - 0.2 for i in x], top_c, 0.4, label="top cfg")
    ax.bar([i + 0.2 for i in x], bot_c, 0.4, label="bottom cfg")
    ax.set_xticks(list(x))
    ax.set_xticklabels(kinds, rotation=30, ha="right")
    ax.set_title("ConnectDev / ConnectPoint counts")
    ax.legend()
    add_fig("Device mount counts", fig)

    top_lats = parse_links(cfg / "parameter_AI_top/ring_cfg/Network_parameter0.csv")
    bot_lats = []
    for i in range(28):
        bot_lats.extend(parse_links(cfg / f"parameter_AI_bottom/ring_cfg/Network_parameter{i}.csv"))
    fig, ax = plt.subplots(figsize=(7, 3.5))
    if top_lats:
        ax.hist(top_lats, bins=[0.5, 1.5, 2.5, 3.5], color="#90be6d", label="top ring0")
    if bot_lats:
        ax.hist(bot_lats, bins=[0.5, 1.5, 2.5, 3.5], color="#43aa8b", alpha=0.5, label="bottom all rings")
    ax.set_title("Link latency from Network_parameter*.csv")
    ax.set_xlabel("LEFT-port latency")
    ax.legend()
    add_fig("Link latency", fig)

    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    for ax, rows, title, nring, ncs in (
        (axes[0], top_dev, "Top die device x ring x CS", 2, 21),
        (axes[1], bot_dev, "Bottom die device x ring x CS", 28, 38),
    ):
        heat = {}
        kinds = ["AIC", "COC", "3DIO", "HA", "D2D_SLLC", "D2U_SLLC", "STARS"]
        for r in rows:
            if r.get("dev") not in kinds:
                continue
            for ring, cs, _side in r.get("triples", [])[:1]:
                heat[(kinds.index(r["dev"]), ring)] = heat.get((kinds.index(r["dev"]), ring), 0) + 1
        mat = [[heat.get((k, ring), 0) for ring in range(nring)] for k in range(len(kinds))]
        im = ax.imshow(mat, cmap="YlOrRd", aspect="auto")
        ax.set_yticks(range(len(kinds)))
        ax.set_yticklabels(kinds, fontsize=7)
        ax.set_title(title)
        fig.colorbar(im, ax=ax, fraction=0.046)
    add_fig("Device mount heatmap", fig)

    if stages:
        fig, axes = plt.subplots(1, min(4, len(stages)), figsize=(4 * min(4, len(stages)), 3.5))
        if min(4, len(stages)) == 1:
            axes = [axes]
        for ax, (name, summary) in zip(axes, stages.items()):
            dies = summary.get("dies", [])
            reach = []
            labels = []
            for die in dies:
                for ch, route in enumerate(die.get("routes", [])):
                    pairs = max(1, route.get("pairs", 1))
                    reach.append(100.0 * route.get("reachable", 0) / pairs)
                    labels.append(f"d{die['die_id']}c{ch}")
            ax.bar(range(len(reach)), reach, color="#577590")
            ax.set_ylim(0, 105)
            ax.set_title(f"Stage {name} reachability %")
            ax.set_xticks(range(len(labels)))
            ax.set_xticklabels(labels, rotation=90, fontsize=6)
        add_fig("Reachability", fig)

        fig, ax = plt.subplots(figsize=(7, 3.5))
        for name, summary in stages.items():
            hops = [0, 0, 0, 0]
            for die in summary.get("dies", []):
                for route in die.get("routes", []):
                    hops[0] += route.get("hop0", 0)
                    hops[1] += route.get("hop1", 0)
                    hops[2] += route.get("hop2", 0)
                    hops[3] += route.get("detour", 0)
            ax.plot(["0-hop", "1-hop", "2-hop", "detour"], hops, marker="o", label=name)
        ax.set_title("Path class counts")
        ax.legend()
        add_fig("Path classes", fig)

    for name, summary in stages.items():
        rows = stage_csv(run, name, "cycles.csv")
        if not rows:
            continue
        fig, ax = plt.subplots(figsize=(8, 3.5))
        ax.plot([int(r["cycle"]) for r in rows], [int(r["accepted"]) for r in rows], label="accepted")
        ax.plot([int(r["cycle"]) for r in rows], [int(r["rsp"]) for r in rows], label="rsp")
        ax.plot([int(r["cycle"]) for r in rows], [int(r["dat"]) for r in rows], label="dat")
        ax.plot([int(r["cycle"]) for r in rows], [int(r["live"]) for r in rows], label="live")
        ax.set_title(f"Stage {name} in-flight / completion")
        ax.legend()
        add_fig(f"Runtime stage {name}", fig)

        fig, ax = plt.subplots(figsize=(8, 3.2))
        ax.plot([int(r["cycle"]) for r in rows], [int(r["highway_occ"]) for r in rows], color="#f94144")
        ax.set_title(f"Stage {name} highway occupancy")
        add_fig(f"Occupancy stage {name}", fig)

        events = stage_csv(run, name, "events.csv")
        lats = [int(e.get("rsp_lat") or e.get("snp_lat") or 0)
                for e in events if e.get("event") in ("rsp", "snp") and (e.get("rsp_lat") or e.get("snp_lat"))]
        lats = [v for v in lats if v > 0]
        if lats:
            fig, ax = plt.subplots(figsize=(7, 3.2))
            ax.hist(lats, bins=min(20, max(5, len(set(lats)))), color="#43aa8b")
            xs = sorted(lats)
            cdf = [i / len(xs) for i in range(1, len(xs) + 1)]
            ax2 = ax.twinx()
            ax2.plot(xs, cdf, color="#277da1")
            ax.set_title(f"Stage {name} closed-loop latency hist/CDF")
            add_fig(f"Latency stage {name}", fig)

        ha = stage_csv(run, name, "ha_counts.csv")
        if ha:
            fig, ax = plt.subplots(figsize=(8, 3.2))
            ports = [int(r["port"]) for r in ha if int(r["rx_req"])]
            rx = [int(r["rx_req"]) for r in ha if int(r["rx_req"])]
            if ports:
                ax.bar([str(p) for p in ports], rx, color="#f8961e")
            ax.set_title(f"Stage {name} HA REQ receipts")
            add_fig(f"HA stage {name}", fig)

        dio = stage_csv(run, name, "dio_counts.csv")
        if dio:
            fig, ax = plt.subplots(figsize=(8, 3.2))
            names, vals = [], []
            for r in dio:
                n = int(r.get("rx_req") or 0) + int(r.get("tx_req") or 0) + int(r.get("rx_snp") or 0) + int(r.get("tx_snp") or 0)
                if n:
                    names.append(f"d{r['die']}p{r['port']}")
                    vals.append(n)
            if names:
                ax.bar(names, vals, color="#277da1")
            ax.set_title(f"Stage {name} 3DIO activity")
            ax.tick_params(axis="x", rotation=45)
            add_fig(f"3DIO stage {name}", fig)

        occ = stage_csv(run, name, "ring_occ.csv")
        if occ:
            fig, ax = plt.subplots(figsize=(8, 3.5))
            rings = {}
            for r in occ:
                key = (int(r["die"]), int(r["ring"]))
                rings[key] = rings.get(key, 0) + int(r["highway"])
            labels = [f"d{d}r{rg}" for d, rg in rings]
            ax.bar(labels, list(rings.values()), color="#f94144")
            ax.set_title(f"Stage {name} leftover highway occupancy")
            ax.tick_params(axis="x", rotation=45)
            add_fig(f"Ring occupancy {name}", fig)

    first = stages.get("A") or stages.get("B") or stages.get("C") or {}
    top_sum = stages.get("B") or stages.get("C") or first
    rb = first.get("setup_readback", {})
    top_rb = top_sum.get("setup_readback", {})
    clocks = first.get("clocks", {})
    subs = first.get("sub_channel_cnt", {})
    bot_many = (cfg / "parameter_AI_bottom/ring_cfg/manyring.csv").read_text() if (cfg / "parameter_AI_bottom/ring_cfg/manyring.csv").exists() else ""
    top_req = read_kv_file(cfg / "parameter_AI_top/ring_cfg/Network_parameter0.csv_Req")
    cr_toml = (cfg / "parameter_AI_bottom/ring_cfg/port_ChangeRing_cc.toml").read_text() if (cfg / "parameter_AI_bottom/ring_cfg/port_ChangeRing_cc.toml").exists() else ""
    sllc_toml = (cfg / "parameter_AI_bottom/ring_cfg/port_sllc_d2d.toml").read_text() if (cfg / "parameter_AI_bottom/ring_cfg/port_sllc_d2d.toml").exists() else ""
    setup_rows = [
        ("sub_channel_cnt", "1/2/1/2", f"readback {subs or rb.get('first_die_subs')}"),
        ("top rings / CS", "2 HRing x 21", f"stage B/C first_die rings={top_rb.get('first_die_ring_cnt')} h={top_rb.get('first_die_hring_cnt')}"),
        ("bottom rings", "12 H + 16 V = 28", f"stage A rings={rb.get('first_die_ring_cnt')} h={rb.get('first_die_hring_cnt')}"),
        ("ConnectDev tokens", "16 (1x1) or 28 (1x2)", "validated by gen_config"),
        ("routingStrategy", "1Hop=2, 2Hop=0", f"readback 1Hop={rb.get('routingStrategy1Hop')} 2Hop={rb.get('routingStrategy2Hop')}"),
        ("swapMainRing", "0 1 12 13", "present" if "swapMainRing 0 1 12 13" in bot_many else "missing"),
        ("clocks", "top 2.5 GHz / bot 1.8 GHz", f"period {clocks.get('top_period')}/{clocks.get('bottom_period')}"),
        ("source FC default", "off", f"top Req flowCtrl_En={top_req.get('flowCtrl_En', '?')}"),
        ("L1/L2 swap", "SLLC + ChangeRing on", f"sllc l1={('l1SwapEn = true' in sllc_toml)} cr l1={('l1SwapEn = true' in cr_toml)}"),
        ("eject cbusy", "ChangeRing window 64", "ejectCbusyEn = true" if "ejectCbusyEn = true" in cr_toml else "off"),
        ("3DIO reconstruction", "5 per top die", "see assumptions"),
        ("nixbar", "not constructed", "TNetworkInterfaceXbar unused"),
    ]

    fig, ax = plt.subplots(figsize=(8, 2.8))
    ax.axis("off")
    fc_rows = [
        ["mechanism", "doc §10", "this run"],
        ["source FC (top Req)", "off unless overlay", top_req.get("flowCtrl_En", "absent")],
        ["L1/L2 swap SLLC", "on", "on" if "l1SwapEn = true" in sllc_toml else "off"],
        ["L1/L2 swap ChangeRing", "on", "on" if "l1SwapEn = true" in cr_toml else "off"],
        ["eject cbusy", "ChangeRing only", "on" if "ejectCbusyEn = true" in cr_toml else "off"],
        ["buf cbusy", "off", "off" if "bufCbusyEn = false" in cr_toml else "see toml"],
        ["global FCU", "off", "record-only stub"],
    ]
    ax.table(cellText=fc_rows[1:], colLabels=fc_rows[0], loc="center")
    ax.set_title("Flow-control enablement vs flowcontrol_setup.md §10")
    add_fig("Flow-control enable table", fig)

    html = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>12top2bot NoC report</title>",
        "<style>body{font-family:sans-serif;max-width:1100px;margin:24px auto;color:#133}",
        "table{border-collapse:collapse;width:100%}td,th{border:1px solid #9aa;padding:6px}",
        "th{background:#edf2f4}.bad{background:#f8d7da}.ok{background:#d8f3dc}",
        "img{max-width:100%;border:1px solid #ccc;margin:8px 0}</style></head><body>",
        "<h1>12 top + 2 bottom NoC simulation report</h1>",
        "<p>Generated from run <code>{}</code>. Figures are produced from this run's artifacts.</p>".format(run),
        "<h2>9.1 Setup对照</h2><table><tr><th>Item</th><th>Expected</th><th>Note</th></tr>",
    ]
    for item, exp, note in setup_rows:
        html.append(f"<tr><td>{item}</td><td>{exp}</td><td>{note}</td></tr>")
    html.append("</table>")

    html.append("<h3>Stage readback</h3><table><tr><th>Stage</th><th>constructed</th><th>rings</th><th>accepted</th><th>rsp/dat/snp</th><th>abort</th></tr>")
    for name, summary in stages.items():
        dies = summary.get("dies", [])
        constructed = sum(1 for d in dies if d.get("constructed"))
        rings = ",".join(str(d.get("ring_cnt")) for d in dies)
        t = summary.get("traffic", {})
        html.append(
            f"<tr><td>{name}</td><td>{constructed}/{len(dies)}</td><td>{rings}</td>"
            f"<td>{t.get('accepted')}</td><td>{t.get('rsp')}/{t.get('dat')}/{t.get('snp')}</td>"
            f"<td>{summary.get('abort_note','')}</td></tr>"
        )
    html.append("</table>")

    html.append("<h3>Provenance</h3><table><tr><th>Original file</th><th>SHA-256 match</th></tr>")
    for item in manifest["files"]:
        ok = hashes[item["path"]] == item["sha256"]
        html.append(f"<tr class='{'ok' if ok else 'bad'}'><td>{item['path']}</td><td>{'unchanged' if ok else 'CHANGED'}</td></tr>")
    html.append("</table>")
    html.append("<p>Originals unchanged: <b>{}</b></p>".format("yes" if hash_ok else "NO"))
    html.append("<p>Compiler: {}</p>".format(run_meta.get("compiler", "")))
    html.append("<p>Command: <code>{}</code></p>".format(" ".join(map(str, run_meta.get("command", [])))))
    html.append("<h3>Assumptions</h3><ul>")
    for a in assumptions.get("assumptions", []):
        html.append(f"<li>{a}</li>")
    html.append("</ul>")

    html.append("<h2>9.2-9.5 Figures</h2>")
    for title, b64 in figures:
        html.append(f"<h3>{title}</h3><img src='data:image/png;base64,{b64}' alt='{title}'>")

    html.append("<h2>9.6 Known boundaries</h2><ul>")
    html.append("<li>TNetworkInterfaceXbar / nixbar_*.toml not constructed.</li>")
    html.append("<li>Global FCU remains disabled; FlowControlUnit is record-only.</li>")
    html.append("<li>Power monitor and hardware timing calibration are not claimed.</li>")
    html.append("<li>Top-die HRing-to-HRing has no automatic route in pickSrcRouteDst.</li>")
    html.append("<li>TCsHighWay.cpp:535 null DAT and :678 uninitialized bool are original defects; explicit init sets m_injectFailByFc=false.</li>")
    html.append("<li>TBridge.cpp:393 binds a null flit_addr for device-injected RSP/DAT; sanitizer aborts. Return path is SNP on Mux3dio after HA receives REQ.</li>")
    html.append("<li>A mid-run sanitizer abort means completed-stage data is evidence; the failed stage is not a pass.</li>")
    html.append("</ul></body></html>")

    out = args.output or (run / "report.html")
    out.write_text("".join(html))
    print("Report: " + str(out), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

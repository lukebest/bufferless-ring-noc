#!/usr/bin/env python3
"""Summarize out/noc_etag_scope into etag_scope_raw.json for the deck."""
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "tests/soc_sim"))
from makespan_report import global_makespan, load_run  # noqa: E402

DATA = json.loads((HERE / "data.json").read_text())
ROOT = REPO / "out/noc_etag_scope"
LABEL = {
    "uniform_read": "均匀读", "uniform_write": "均匀写", "hotspot_read": "hotspot 读",
    "hotspot_write": "hotspot 写", "broadcast": "broadcast", "gather": "gather",
    "reduce": "reduce", "allgather": "allgather", "allreduce": "allreduce", "alltoall": "alltoall",
    "broadcast_c32": "broadcast ×32", "gather_c32": "gather ×32", "reduce_c32": "reduce ×32",
    "allgather_c4": "allgather ×4", "allreduce_c32": "allreduce ×32",
}
NI_TOP, NI_BOT, BITS = 1248, 9864, 10


def makespan(label):
    run = ROOT / label
    if not (run / "C" / "summary.json").exists():
        return None
    data = load_run(run)
    stage = data.get("stage_sum") or {}
    traffic = stage.get("traffic") or {}
    if stage.get("abort_note") or traffic.get("done") != traffic.get("expected_txns"):
        return None
    return global_makespan(data.get("summary") or [])


def main():
    rows, complete = [], True
    for scene in DATA["scenes"]:
        off = DATA["makespan"][scene]["off"]
        top = makespan(f"{scene}_etag_fc_top")
        bot = makespan(f"{scene}_etag_fc_bottom") if scene in ("hotspot_read", "allgather") else None
        complete = complete and top is not None
        rows.append({"scene": scene, "label": LABEL[scene], "off": off,
                     "all": DATA["makespan"][scene]["etag_fc"], "top": top, "bottom": bot})
    stats = {}
    for key in ("all", "top"):
        r = [row[key] / row["off"] for row in rows if row[key]]
        stats[key] = {"worst": max(r) - 1, "best": min(r) - 1,
                      "geomean": math.exp(sum(map(math.log, r)) / len(r)) - 1,
                      "wins": sum(v < 0.9995 for v in r), "losses": sum(v > 1.0005 for v in r)}
    area = {"all": 1 + BITS * (NI_TOP + NI_BOT) / 1e5, "top": 1 + BITS * NI_TOP / 1e5,
            "bottom": 1 + BITS * NI_BOT / 1e5}
    t = stats["top"]
    pct = lambda v, d=1: f"{v * 100:+.{d}f}%".replace("-", "−")
    hr = next(r for r in rows if r["scene"] == "hotspot_read")
    conclusion = (f"只部署在 top：15 个场景最差 {pct(t['worst'])}，最好 {pct(t['best'])}，"
                  f"几何平均 {pct(t['geomean'], 2)}，面积按部署计 {area['top']:.3f} < 1.3。"
                  f"只部署在 bottom 时 hotspot 读仅 {pct(hr['bottom'] / hr['off'] - 1)}：收益来自 top 的 Dat 环。")
    out = {"rows": rows, "complete": complete, "stats": stats, "area": area, "conclusion": conclusion}
    (HERE / "etag_scope_raw.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    for row in rows:
        f = lambda v: "—" if v is None else f"{v:9.1f} ({(v / row['off'] - 1) * 100:+.1f}%)"
        print(f"{row['label']:14} off {row['off']:9.1f}  all {f(row['all'])}  top {f(row['top'])}  bot {f(row['bottom'])}")
    print(json.dumps(stats, indent=1))
    print(conclusion, "complete:", complete)


if __name__ == "__main__":
    main()

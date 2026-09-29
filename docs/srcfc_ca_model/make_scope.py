#!/usr/bin/env python3
"""Summarize out/noc_itag_scope into scope.json for the deck."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "tests/soc_sim"))
from makespan_report import global_makespan, load_run  # noqa: E402

DATA = json.loads((HERE / "data.json").read_text())
ROOT = REPO / "out/noc_itag_scope"
# scope-run scene -> data.json scene
SCENES = {
    "hotspot_read": ("hotspot_read", "hotspot 读"),
    "allgather": ("allgather", "allgather"),
    "alltoall": ("alltoall", "alltoall"),
    "broadcast_c32": ("broadcast_c32", "broadcast ×32"),
    "gather_c32": ("gather_c32", "gather ×32"),
    "allreduce_c32": ("allreduce_c32", "allreduce ×32"),
}
PICKS = {
    "itag_age": ("hotspot_read", "allgather", "alltoall"),
    "itag_deficit": ("hotspot_read", "broadcast_c32", "gather_c32", "allreduce_c32"),
}
# Highways that carry i-tag state per die type (6 sub-networks per CS).
HW_TOP = 36 * 12 * 6
HW_BOT = 434 * 2 * 6
BITS = {"itag_age": 2, "itag_deficit": 30}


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
    rows = []
    keep = {"itag_age": {"top": 0, "bottom": 0}, "itag_deficit": {"top": 0, "bottom": 0}}
    done = True
    for scheme, scenes in PICKS.items():
        for scene in scenes:
            key, label = SCENES[scene]
            off = DATA["makespan"][key]["off"]
            full = DATA["makespan"][key][scheme]
            top = makespan(f"{scene}_{scheme}_top")
            bot = makespan(f"{scene}_{scheme}_bottom")
            done = done and top is not None and bot is not None
            gain = off - full
            # Share of the full-deployment gain retained by each partial deployment.
            for side, v in (("top", top), ("bottom", bot)):
                if v is not None and gain > 0 and (off - v) >= 0.5 * gain:
                    keep[scheme][side] += 1
            rows.append({"scheme": scheme, "scene": key, "label": label, "off": off,
                         "all": full, "top": top, "bottom": bot})
    area = {}
    for scheme, bits in BITS.items():
        area[scheme] = {
            "all": 1 + bits * (HW_TOP + HW_BOT) / 1e5,
            "top": 1 + bits * HW_TOP / 1e5,
            "bottom": 1 + bits * HW_BOT / 1e5,
        }
    out = {"rows": rows, "complete": done, "keep": keep, "area": area,
           "hw": {"top": HW_TOP, "bottom": HW_BOT}}
    (HERE / "scope_raw.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    for r in rows:
        f = lambda v: "—" if v is None else f"{v:9.1f} ({(v / r['off'] - 1) * 100:+.1f}%)"
        print(f"{r['scheme']:13} {r['label']:14} off {r['off']:9.1f}  all {f(r['all'])}  top {f(r['top'])}  bot {f(r['bottom'])}")
    print("keep>=50% gain:", keep)
    print("area:", {k: {s: round(v, 3) for s, v in d.items()} for k, d in area.items()})
    print("complete:", done)


if __name__ == "__main__":
    main()

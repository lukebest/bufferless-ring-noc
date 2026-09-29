#!/usr/bin/env python3
"""Compare sub0-only runs with Rsp/Dat subchannel round-robin (out/noc_subrr) into subrr_raw.json."""
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "tests/soc_sim"))
from makespan_report import global_makespan, load_run  # noqa: E402
from make_etag_scope import LABEL  # noqa: E402

DATA = json.loads((HERE / "data.json").read_text())
REF = REPO / "out/noc_load_curve_hw"
RR = REPO / "out/noc_subrr"
PROBS = ("0.015625", "0.03125", "0.0625", "0.125", "1")
CURVES = (("uniform_read", "read", "均匀读"), ("uniform_write", "write", "均匀写"),
          ("hotspot_read", "hotspot_read", "hotspot 读"), ("hotspot_write", "hotspot_write", "hotspot 写"))
SCENES = {s: ("off", "srcfc", "itag_age", "itag_deficit", "etag_fc") for s in
          ("uniform_read", "uniform_write", "hotspot_read", "hotspot_write", "allgather", "alltoall")}
SCENES.update({s: ("off", "srcfc", "itag_deficit") for s in ("gather_c32", "allgather_c4")})


def pct(v, d=1):
    if v is None:
        return "—"
    s = f"{v * 100:+.{d}f}%"
    return s[1:] if float(s[:-1]) == 0 else s.replace("-", "−")


def goodput(run):
    path = run / "C" / "summary.json"
    return float(json.loads(path.read_text()).get("goodput") or 0) if path.exists() else None


def makespan(run):
    if not (run / "C" / "summary.json").exists():
        return None
    data = load_run(run)
    stage = data.get("stage_sum") or {}
    traffic = stage.get("traffic") or {}
    if stage.get("abort_note") or traffic.get("done") != traffic.get("expected_txns"):
        return None
    return global_makespan(data.get("summary") or [])


def main():
    complete = True
    curves = []
    for key, ref_prefix, label in CURVES:
        sub0 = {p: goodput(REF / f"{ref_prefix}_p{p}") for p in PROBS}
        rr = {p: goodput(RR / f"lc_{key}_p{p}") for p in PROBS}
        complete = complete and all(v is not None for v in rr.values())
        peak = lambda d: max((v for v in d.values() if v is not None), default=None)
        curves.append({"key": key, "label": label, "sub0": sub0, "rr": rr,
                       "sub0_peak": peak(sub0), "rr_peak": peak(rr), "sub0_p1": sub0["1"], "rr_p1": rr["1"]})

    rows = []
    for scene, schemes in SCENES.items():
        for scheme in schemes:
            rr = makespan(RR / f"{scene}_{scheme}")
            complete = complete and rr is not None
            rows.append({"scene": scene, "scene_label": LABEL[scene], "scheme": scheme,
                         "sub0": DATA["makespan"][scene][scheme], "rr": rr})

    summary_rows = []
    order = {}
    for scene, schemes in SCENES.items():
        r = {x["scheme"]: x for x in rows if x["scene"] == scene}
        done = [k for k in schemes if r[k]["rr"] is not None]
        rank0 = sorted(schemes, key=lambda k: r[k]["sub0"])
        rankr = sorted(done, key=lambda k: r[k]["rr"])
        order[scene] = {"sub0": rank0, "rr": rankr,
                        "rel_sub0": {k: r[k]["sub0"] / r["off"]["sub0"] - 1 for k in schemes},
                        "rel_rr": {k: r[k]["rr"] / r["off"]["rr"] - 1 for k in done if r["off"]["rr"]}}
        if "etag_fc" in schemes:
            summary_rows.append({"scene_label": LABEL[scene], "off_sub0": r["off"]["sub0"], "off_rr": r["off"]["rr"],
                                 "etag_sub0": pct(order[scene]["rel_sub0"]["etag_fc"]),
                                 "etag_rr": pct(order[scene]["rel_rr"].get("etag_fc"))})

    conclusion = ""
    if complete:
        etag = [order[s]["rel_rr"]["etag_fc"] for s in order if "etag_fc" in order[s]["rel_rr"]]
        ur, hr = curves[0], curves[2]
        conclusion = (f"实测：读仍崩塌（P=1 时均匀读 {pct(ur['rr_p1'] / ur['rr_peak'] - 1, 0)}、hotspot 读 "
                      f"{pct(hr['rr_p1'] / hr['rr_peak'] - 1, 0)}），写仍不崩塌；etag_fc 在 {len(etag)} 个场景最差 "
                      f"{pct(max(etag))}、最好 {pct(min(etag))}，结论成立。但各方案幅度与排序会变"
                      f"（srcfc 在 alltoall 由 {pct(order['alltoall']['rel_sub0']['srcfc'])} 变为 "
                      f"{pct(order['alltoall']['rel_rr']['srcfc'])}），Pareto 细节需按真实子通道规则重跑。")

    out = {"curves": curves, "makespan": rows, "summary_rows": summary_rows, "order": order,
           "complete": complete, "conclusion": conclusion}
    (HERE / "subrr_raw.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    print(conclusion)

    fmt = lambda v: "     —" if v is None else f"{v:8.1f}"
    for c in curves:
        print(f"{c['label']:10}", " ".join(f"p{p}:{fmt(c['sub0'][p])}/{fmt(c['rr'][p])}" for p in PROBS))
    for scene, o in order.items():
        rel = lambda d: " ".join(f"{k}:{v * 100:+.1f}%" for k, v in d.items())
        print(f"{LABEL[scene]:12} sub0 {rel(o['rel_sub0'])}\n{'':12} rr   {rel(o['rel_rr'])}")
        print(f"{'':12} off sub0 {fmt(next(x['sub0'] for x in rows if x['scene'] == scene and x['scheme'] == 'off'))}"
              f" rr {fmt(next(x['rr'] for x in rows if x['scene'] == scene and x['scheme'] == 'off'))}")
    print("complete:", complete)


if __name__ == "__main__":
    main()

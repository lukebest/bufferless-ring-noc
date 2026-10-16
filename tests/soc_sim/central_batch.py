"""Central arbitration sweep: 6 top dies + 1 bottom die, uniform any-to-any traffic, open loop.

Job sets (select with --central-set, comma separated, or "all"):
  smoke   : tiny run for every scheme, used by the self-checks
  main    : {none, dbid, itag_age, ca_credit, ca_gislip, ca_rate} x {read, write} x LOADS
  pareto  : design variants of the three central schemes at one overloaded point
  rtt     : control round-trip sensitivity at the knee load

Every job writes <run_dir>/<label>/C/summary.json and <label>/run.json (the job dict is in run.json).
Existing summaries are skipped, so the batch can be restarted.
"""
import copy
import json
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed

TOPS = 6
CYCLES = 14000
SAMPLE_EVERY = 500

# per-core injection probability per AIC clock; 6 tops x 10 cores, 512 B txns.
# 48 links x 80 B/ns = 3840 B/ns => link-limited knee at about p = 1/12.
LOADS = [1 / 48, 1 / 32, 1 / 24, 1 / 20, 1 / 16, 1 / 12, 1 / 10, 1 / 8, 1 / 6, 1 / 4, 1.0]
PARETO_LOAD = 1 / 6
RTT_LOAD = 1 / 10
RTTS_NS = [10.0, 100.0, 200.0]

BASELINES = [
    ("none", {}),
    ("dbid", {"cc_scheme": "dbid", "dbid_depth": 8, "dbid_read_depth": 1, "dbid_policy": "fcfs"}),
    ("itag_age", {"itag_policy": "age", "itag_max_tags": 2, "itag_age_boost": 4}),
]
CENTRAL = [
    ("ca_credit", {"cc_scheme": "ca_credit", "ca_link_credit": 32}),
    ("ca_gislip", {"cc_scheme": "ca_gislip", "ca_iters": 1, "ca_grain": "core", "ca_link_credit": 96}),
    ("ca_rate", {"cc_scheme": "ca_rate", "ca_link_credit": 96}),
]
SCHEMES = dict(BASELINES + CENTRAL)

# (variant name, base scheme, overrides)
VARIANTS = [
    ("credit_l24", "ca_credit", {"ca_link_credit": 24}),
    ("credit_l32", "ca_credit", {"ca_link_credit": 32}),
    ("credit_l48", "ca_credit", {"ca_link_credit": 48}),
    ("credit_l64", "ca_credit", {"ca_link_credit": 64}),
    ("credit_l96", "ca_credit", {"ca_link_credit": 96}),
    ("gislip_i0_core", "ca_gislip", {"ca_link_credit": 96, "ca_iters": 0, "ca_grain": "core"}),
    ("gislip_i1_core", "ca_gislip", {"ca_link_credit": 96, "ca_iters": 1, "ca_grain": "core"}),
    ("gislip_i2_core", "ca_gislip", {"ca_link_credit": 96, "ca_iters": 2, "ca_grain": "core"}),
    ("gislip_i0_group", "ca_gislip", {"ca_link_credit": 96, "ca_iters": 0, "ca_grain": "group"}),
    ("gislip_i1_group", "ca_gislip", {"ca_link_credit": 96, "ca_iters": 1, "ca_grain": "group"}),
    ("gislip_i2_group", "ca_gislip", {"ca_link_credit": 96, "ca_iters": 2, "ca_grain": "group"}),
    ("rate_p26", "ca_rate", {"ca_link_credit": 96, "ca_rate_period": 25.6}),
    ("rate_p51", "ca_rate", {"ca_link_credit": 96, "ca_rate_period": 51.2}),
    ("rate_p102", "ca_rate", {"ca_link_credit": 96, "ca_rate_period": 102.4}),
]

JOB_KEYS = (
    "op", "flow_control", "traffic_pattern", "open_loop", "inject_prob", "bytes_per_txn",
    "outstanding", "txns_per_pair", "cc_scheme", "dbid_depth", "dbid_read_depth",
    "dbid_policy", "sample_every", "inject_seed", "ca_rtt", "ca_period", "ca_rate_period",
    "ca_headroom", "ca_iters", "ca_grain", "ca_look", "ca_link_credit", "ca_ha_credit",
    "ca_core_grants", "ca_qdepth", "ca_burst",
)


def _job(label, scheme, op, prob, group, variant=None, **extra):
    item = {
        "label": label, "set": group, "scheme": scheme, "variant": variant or scheme,
        "traffic_pattern": "uniform", "op": op, "flow_control": "off", "open_loop": True,
        "inject_prob": prob, "bytes_per_txn": 512, "outstanding": 0, "txns_per_pair": 4,
        "inject_seed": 1, "sample_every": SAMPLE_EVERY, "cycles": CYCLES,
    }
    item.update(SCHEMES.get(scheme, {}))
    item.update(extra)
    return item


def _p(prob):
    return f"{prob:.5g}"


def main_jobs():
    jobs = []
    # order: loads outer so that partial results already cover every scheme
    for prob in LOADS:
        for op in ("read", "write"):
            for scheme, _ in BASELINES + CENTRAL:
                jobs.append(_job(f"{scheme}_{op}_p{_p(prob)}", scheme, op, prob, "main"))
    return jobs


def pareto_jobs():
    jobs = []
    for op in ("read", "write"):
        for name, scheme, over in VARIANTS:
            jobs.append(_job(f"var_{name}_{op}_p{_p(PARETO_LOAD)}", scheme, op, PARETO_LOAD,
                             "pareto", variant=name, **over))
    return jobs


def rtt_jobs():
    jobs = []
    for rtt in RTTS_NS:
        for op in ("read", "write"):
            for scheme in ("ca_credit", "ca_gislip", "ca_rate"):
                jobs.append(_job(f"rtt{rtt:g}_{scheme}_{op}_p{_p(RTT_LOAD)}", scheme, op, RTT_LOAD,
                                 "rtt", variant=f"{scheme}@{rtt:g}", ca_rtt=rtt))
    return jobs


def smoke_jobs():
    jobs = []
    for scheme in ("none", "ca_credit", "ca_gislip", "ca_rate"):
        for op in ("read", "write"):
            for prob in (1 / 128, 1 / 8):
                jobs.append(_job(f"smoke_{scheme}_{op}_p{_p(prob)}", scheme, op, prob, "smoke",
                                 cycles=4000))
    return jobs


def tune_jobs():
    jobs = []
    for op in ("read", "write"):
        for lc in (24, 32, 48, 64):
            jobs.append(_job(f"tune3_credit_l{lc}_{op}_p{_p(1 / 6)}", "ca_credit", op, 1 / 6, "tune",
                             variant=f"credit_l{lc}", ca_link_credit=lc, cycles=12000))
    return jobs


SETS = {"tune": tune_jobs, "main": main_jobs, "pareto": pareto_jobs, "rtt": rtt_jobs, "smoke": smoke_jobs}


def _execute(jobs, args, exe, env, timeouts, run_dir, generate_config, run_stage, write_payload):
    def one(item):
        child = run_dir / item["label"]
        summary_path = child / "C" / "summary.json"
        if summary_path.exists():
            print(f"{item['label']}: skip existing", flush=True)
            return item["label"], child, {"returncode": 0,
                                           "summary": json.loads(summary_path.read_text())}
        if child.exists():
            shutil.rmtree(child)
        child.mkdir(parents=True)
        config = child / "config"
        generate_config(
            config, item["flow_control"],
            profile=item.get("fc_profile", "hardware"),
            itag_policy=item.get("itag_policy", "fixed"),
            itag_max_tags=item.get("itag_max_tags", 1),
            itag_age_boost=item.get("itag_age_boost", 4),
            itag_window=item.get("itag_window", 64))
        shutil.copy2(config / "assumptions.json", child / "assumptions.json")
        local = copy.copy(args)
        for key in JOB_KEYS:
            if key in item:
                setattr(local, key, item[key])
        result = run_stage(exe, "C", config, child, item.get("cycles", args.cycles), env,
                           timeouts["C"], local)
        write_payload(child, dict(item), [result])
        summ = result.get("summary") or {}
        print(f"{item['label']}: rc={result['returncode']} goodput={summ.get('goodput')} "
              f"lat={summ.get('avg_latency')}", flush=True)
        return item["label"], child, result

    labeled = []
    workers = max(1, getattr(args, "batch_workers", 1))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(one, item) for item in jobs]
        for fut in as_completed(futures):
            labeled.append(fut.result())
    return labeled


def run_mode(args, exe, env, timeouts, run_dir, generate_config, run_stage, write_payload,
             emit_report):
    args.top_dies = TOPS
    args.stages = ["C"]
    args.sample_every = SAMPLE_EVERY
    names = [s.strip() for s in str(getattr(args, "central_set", "main")).split(",") if s.strip()]
    if "all" in names:
        names = ["main", "pareto", "rtt"]
    jobs = []
    for name in names:
        if name not in SETS:
            raise SystemExit("unknown --central-set " + name)
        jobs.extend(SETS[name]())
    seen = set()
    jobs = [j for j in jobs if not (j["label"] in seen or seen.add(j["label"]))]
    labeled = _execute(jobs, args, exe, env, timeouts, run_dir, generate_config, run_stage,
                       write_payload)
    index = run_dir / "index.json"
    old = json.loads(index.read_text()) if index.exists() else {}
    for item in jobs:
        old[item["label"]] = {k: item[k] for k in ("set", "scheme", "variant", "op", "inject_prob")}
    index.write_text(json.dumps(old, indent=1) + "\n")
    bad = [lab for lab, _c, r in labeled if r.get("returncode") not in (0, None)]
    if bad:
        print("FAILED jobs:", ", ".join(sorted(bad)), flush=True)
    return 1 if bad else 0

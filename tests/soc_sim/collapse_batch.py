"""Open-loop load curve, collapse calibration, and collapse-region scheme matrix."""
import copy
import json
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
SETTINGS = HERE / "collapse_settings.json"
SRC_FC = {"rate": 112, "credit": 2, "spread": 3, "window": 16, "timeout": 64}
PROBS = [1 / 512, 1 / 256, 1 / 128, 1 / 64, 1 / 32, 1 / 16, 1 / 8, 1 / 4, 1 / 2, 1.0]
PATTERNS = [
    ("uniform_read", "uniform", "read", 384),
    ("uniform_write", "uniform", "write", 96),
    ("broadcast", "broadcast", "read", 384),
    ("gather", "gather", "read", 384),
    ("reduce", "reduce", "read", 384),
    ("allgather", "allgather", "read", 384),
    ("allreduce", "allreduce", "read", 384),
    ("alltoall", "alltoall", "read", 384),
]
SCHEMES = [
    ("srcfc", {"cc_scheme": "srcfc", "flow_control": "dat", "fc": SRC_FC}),
    ("deficit", {"cc_scheme": "deficit", "deficit_law": "fixed", "deficit_window": 64,
                 "flow_control": "dat", "fc": SRC_FC}),
    ("dbid", {"cc_scheme": "dbid", "dbid_depth": 8, "dbid_read_depth": 1}),
    ("adbid_m8", {"cc_scheme": "adaptive_dbid", "dbid_max_depth": 8}),
    ("age_d8", {"cc_scheme": "age_dbid", "dbid_depth": 8, "dbid_read_depth": 2}),
    ("wdrr_d4", {"cc_scheme": "wdrr_dbid", "dbid_depth": 4, "dbid_read_depth": 1}),
    ("aimd_t20", {"cc_scheme": "aimd", "cc_target": 0.20, "flow_control": "dat", "fc": SRC_FC}),
    ("hat_t50", {"cc_scheme": "hat", "cc_target": 0.50, "flow_control": "dat", "fc": SRC_FC}),
    ("ecn_t25", {"cc_scheme": "ecn", "cc_target": 0.25, "flow_control": "dat", "fc": SRC_FC}),
    ("ecn_adbid", {"cc_scheme": "ecn_adaptive", "cc_target": 0.20, "dbid_max_depth": 16,
                   "flow_control": "dat", "fc": SRC_FC}),
    ("aimd_age", {"cc_scheme": "aimd_age", "cc_target": 0.15, "dbid_depth": 8,
                  "dbid_read_depth": 1, "flow_control": "dat", "fc": SRC_FC}),
    ("tagwin", {"cc_scheme": "tagwin"}),
    ("tagwdrr", {"cc_scheme": "tagwdrr", "dbid_depth": 4, "dbid_read_depth": 1}),
    ("itag_age", {"itag_policy": "age", "itag_max_tags": 2, "itag_age_boost": 4}),
    ("itag_deficit", {"itag_policy": "deficit", "itag_window": 64, "itag_thr_min": 8}),
    ("etag_fc", {"etag_fc": True, "flow_control": "dat", "fc": SRC_FC, "etag_max_slots": 2}),
]


def _base(label, **extra):
    item = {
        "label": label,
        "traffic_pattern": "uniform",
        "op": "read",
        "flow_control": "off",
        "fc": {},
        "cc_scheme": "none",
        "deficit_law": "drr",
        "deficit_window": 32,
        "deficit_bits": 6,
        "deficit_delay": 3,
        "deficit_min_rate": 0.25,
        "deficit_side": "auto",
        "cc_target": 0.20,
        "cc_alpha": 0.25,
        "cc_beta": 0.75,
        "cc_additive": 0.05,
        "dbid_depth": 8,
        "dbid_read_depth": 2,
        "dbid_min_depth": 1,
        "dbid_max_depth": 32,
        "dbid_policy": "fcfs",
        "bottom_dat_cap": 384,
        "etag_reserve_cycle": 10,
        "itag_threshold": 100,
        "bottom_reserved_slots": "off",
        "bottom_reserved_slot_num": 1,
        "open_loop": False,
        "src_account": True,
        "inject_prob": 1.0,
        "itag_policy": "fixed",
        "itag_max_tags": 1,
        "itag_age_boost": 4,
        "itag_window": 64,
        "itag_thr_min": 1,
        "etag_fc": False,
        "etag_max_slots": 1,
        "etag_fc_level": "1 2 4 8",
        "bytes_per_txn": 512,
        "outstanding": 512,
        "txns_per_pair": 2,
        "collapse_baseline": "",
        "collapse_scheme": "off",
    }
    item.update(extra)
    return item


def load_jobs():
    jobs = []
    for op, static_cap in (("read", 384), ("write", 96)):
        for cap in (0, static_cap):
            for outstanding in (64, 512, 4096):
                for prob in PROBS:
                    jobs.append(_base(
                        f"{op}_c{cap}_o{outstanding}_p{prob:.6g}",
                        op=op, bottom_dat_cap=cap, outstanding=outstanding,
                        open_loop=True, inject_prob=prob, src_account=False,
                        traffic_pattern="uniform"))
    return jobs


def calib_jobs():
    jobs = []
    for name, pattern, op, _cap in PATTERNS:
        for nbytes in (512, 2048, 8192):
            for outstanding in (512, 4096):
                jobs.append(_base(
                    f"{name}_b{nbytes}_o{outstanding}",
                    traffic_pattern=pattern, op=op, bottom_dat_cap=0,
                    bytes_per_txn=nbytes, outstanding=outstanding,
                    collapse_baseline="hw_only", collapse_scheme="off"))
    return jobs


def pareto_jobs(settings):
    jobs = []
    for name, pattern, op, static_cap in PATTERNS:
        chosen = settings.get(name) or {}
        nbytes = int(chosen.get("bytes_per_txn", 512))
        outstanding = int(chosen.get("outstanding", 512))
        for baseline, cap in (("hw_only", 0), ("off_cap", static_cap)):
            jobs.append(_base(
                f"{name}_{baseline}_off",
                traffic_pattern=pattern, op=op, bottom_dat_cap=cap,
                bytes_per_txn=nbytes, outstanding=outstanding,
                collapse_baseline=baseline, collapse_scheme="off",
                src_account=False))
            for scheme, overrides in SCHEMES:
                item = _base(
                    f"{name}_{baseline}_{scheme}",
                    traffic_pattern=pattern, op=op, bottom_dat_cap=cap,
                    bytes_per_txn=nbytes, outstanding=outstanding,
                    collapse_baseline=baseline, collapse_scheme=scheme)
                item.update(overrides)
                item["bottom_dat_cap"] = cap
                item["bytes_per_txn"] = nbytes
                item["outstanding"] = outstanding
                item["collapse_baseline"] = baseline
                item["collapse_scheme"] = scheme
                item["src_account"] = False
                jobs.append(item)
    return jobs


def regression_jobs():
    return [
        _base("uniform_read_off", op="read", bottom_dat_cap=384, src_account=False),
        _base("uniform_write_off", op="write", bottom_dat_cap=96, src_account=False),
    ]


def _execute(jobs, args, exe, env, timeouts, run_dir, generate_config, run_stage, write_payload):
    def one(item):
        child = run_dir / item["label"]
        summary_path = child / "C" / "summary.json"
        if summary_path.exists():
            summary = json.loads(summary_path.read_text())
            print(f"{item['label']}: skip existing", flush=True)
            return item["label"], child, {"returncode": 0, "summary": summary}
        if child.exists():
            shutil.rmtree(child)
        child.mkdir(parents=True, exist_ok=False)
        config = child / "config"
        generate_config(
            config, item["flow_control"], args.top_3dio, item["fc"], item["op"],
            item["etag_reserve_cycle"], item["itag_threshold"],
            item["bottom_reserved_slots"], item["bottom_reserved_slot_num"],
            ctrl=item)
        shutil.copy2(config / "assumptions.json", child / "assumptions.json")
        local = copy.copy(args)
        for key in ("op", "flow_control", "cc_scheme", "deficit_law", "deficit_window",
                    "deficit_bits", "deficit_delay", "deficit_min_rate", "deficit_side",
                    "cc_target", "cc_alpha", "cc_beta", "cc_additive", "dbid_depth",
                    "dbid_read_depth", "dbid_min_depth", "dbid_max_depth", "dbid_policy",
                    "bottom_dat_cap", "traffic_pattern", "open_loop", "inject_prob", "src_account",
                    "itag_policy", "itag_max_tags", "itag_age_boost", "itag_window",
                    "itag_thr_min", "etag_fc", "etag_max_slots", "etag_fc_level",
                    "bytes_per_txn", "outstanding", "txns_per_pair"):
            if key in item:
                setattr(local, key, item[key])
        result = run_stage(exe, "C", config, child, args.cycles, env, timeouts["C"], local)
        write_payload(child, dict(item), [result])
        traffic = (result.get("summary") or {}).get("traffic") or {}
        print(f"{item['label']}: rc={result['returncode']} done={traffic.get('done')}"
              f"/{traffic.get('expected_txns')} goodput={result.get('summary', {}).get('goodput')}",
              flush=True)
        return item["label"], child, result

    labeled = []
    workers = max(1, args.batch_workers)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(one, item) for item in jobs]
        for fut in as_completed(futures):
            labeled.append(fut.result())
    return labeled


def _knee(load_dir: Path):
    knees = load_dir / "knees.json"
    if not knees.exists():
        return {}
    rows = json.loads(knees.read_text())
    out = {}
    for row in rows:
        if row.get("cap") == 0 and row.get("outstanding") == 512:
            out[row["op"]] = row
    return out


def _write_settings(run_dir: Path, labeled):
    by = {}
    for _label, child, result in labeled:
        summary = result.get("summary") or {}
        if not summary:
            path = child / "C" / "summary.json"
            if path.exists():
                summary = json.loads(path.read_text())
        meta_path = child / "run.json"
        meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
        name = child.name.rsplit("_b", 1)[0]
        finished = bool(summary.get("ticks")) and not summary.get("abort_note")
        traffic = summary.get("traffic") or {}
        done = traffic.get("done")
        expected = traffic.get("expected_txns")
        complete = finished and done is not None and done == expected
        goodput = float(summary.get("goodput") or 0) if complete else 0.0
        makespan = float(summary.get("g_soc_time") or 0) if complete else 0.0
        inject = float(summary.get("offered_rate") or 0) if complete else 0.0
        if complete and inject <= 0 and makespan > 0:
            inject = float(summary.get("accepted_bytes") or 0) / makespan
        if not complete:
            inject = 1e12
        by.setdefault(name, []).append({
            "bytes_per_txn": meta.get("bytes_per_txn") or traffic.get("bytes_per_txn"),
            "outstanding": meta.get("outstanding") or traffic.get("outstanding"),
            "goodput": goodput,
            "offered_rate": inject,
            "makespan": makespan,
            "complete": complete,
            "op": summary.get("op") or meta.get("op"),
        })
    knees = _knee(Path("/home/lukeliu/Work/bufferless-ring-noc/out/noc_load_curve"))
    settings = {}
    for name, rows in by.items():
        rows = [r for r in rows if r["bytes_per_txn"]]
        if not rows:
            settings[name] = {"bytes_per_txn": 512, "outstanding": 512, "collapsed": False,
                              "note": "没有可用校准点"}
            continue
        finished = [r for r in rows if r["complete"]]
        peak = max((r["goodput"] for r in finished), default=0.0)
        knee = knees.get(rows[0]["op"] or "", {})
        knee_offered = float(knee.get("knee_offered") or 0)
        collapsed = [
            r for r in rows
            if (not r["complete"]) or (peak > 0 and r["goodput"] <= peak * 0.85 and r["offered_rate"] > knee_offered)
        ]
        # Smallest setting that is already in collapse. If none are, keep the largest
        # finished point and mark the pattern as not collapsed.
        if collapsed:
            chosen = min(collapsed, key=lambda r: (r["bytes_per_txn"], r["outstanding"]))
        else:
            chosen = max(finished or rows, key=lambda r: (r["bytes_per_txn"], r["outstanding"]))
        settings[name] = {
            "bytes_per_txn": chosen["bytes_per_txn"],
            "outstanding": chosen["outstanding"],
            "collapsed": bool(collapsed),
            "peak_goodput": peak,
            "chosen_goodput": chosen["goodput"],
            "knee_offered": knee_offered,
            "note": "" if collapsed else "未进入崩塌区",
        }
    SETTINGS.write_text(json.dumps(settings, indent=2) + "\n")
    (run_dir / "collapse_settings.json").write_text(json.dumps(settings, indent=2) + "\n")
    return settings


def _assert_regression(labeled):
    expect = {
        "uniform_read_off": (59579, 11915.8, 33102),
        "uniform_write_off": (37440, 7488.0, 191868704),
    }
    bad = []
    for label, child, result in labeled:
        summary = result.get("summary") or {}
        if not summary and (child / "C" / "summary.json").exists():
            summary = json.loads((child / "C" / "summary.json").read_text())
        traffic = summary.get("traffic") or {}
        ticks, ns, blocked = expect[label]
        got = (summary.get("ticks"), round(float(summary.get("g_soc_time") or 0), 1), traffic.get("blocked"))
        if got != (ticks, ns, blocked):
            bad.append(f"{label}: got {got} expected {(ticks, ns, blocked)}")
    if bad:
        raise SystemExit("tagext regression failed: " + "; ".join(bad))
    print("tagext regression matched the default uniform off baseline", flush=True)


def run_mode(args, exe, env, timeouts, run_dir, generate_config, run_stage, write_payload, emit_report):
    args.target = "ha"
    args.top_dies = 6
    args.top_3dio = "on"
    args.stages = ["C"]
    if args.batch_load_curve:
        if args.cycles == 200000 or args.cycles < 200000:
            args.cycles = 200000
        args.sample_every = 200
        jobs = load_jobs()
        mode_flag = "--load-curve"
    elif args.batch_collapse_calib:
        args.cycles = max(args.cycles, 600000)
        args.sample_every = 200
        jobs = calib_jobs()
        mode_flag = None
    elif args.batch_collapse_pareto:
        if not SETTINGS.exists():
            raise SystemExit("missing collapse_settings.json; run --batch-collapse-calib first")
        settings = json.loads(SETTINGS.read_text())
        args.cycles = max(args.cycles, 600000)
        args.sample_every = 200
        jobs = pareto_jobs(settings)
        mode_flag = "--collapse-pareto"
    else:
        args.cycles = max(args.cycles, 600000)
        args.sample_every = 200
        jobs = regression_jobs()
        mode_flag = None
    labeled = _execute(jobs, args, exe, env, timeouts, run_dir, generate_config, run_stage, write_payload)
    extra = []
    if mode_flag:
        extra.append(mode_flag)
    for label, child, _result in labeled:
        extra += ["--run", f"{label}={child}"]
    if args.batch_collapse_calib:
        _write_settings(run_dir, labeled)
    if args.batch_tagext_regression:
        _assert_regression(labeled)
    report_rc = emit_report(run_dir, extra) if extra else 0
    payload = write_payload(run_dir, {
        "batch": [str(child) for _label, child, _result in labeled],
        "labels": [label for label, _child, _result in labeled],
    }, [])
    payload["report_rc"] = report_rc
    (run_dir / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
    print("Run directory: " + str(run_dir), flush=True)
    return 0 if report_rc == 0 else 1

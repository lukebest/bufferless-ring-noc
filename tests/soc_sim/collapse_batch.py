"""Open-loop load curve and collapse calibration. No congestion-control schemes."""
import json
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
SETTINGS = HERE / "collapse_settings.json"
PROBS = [1 / 512, 1 / 256, 1 / 128, 1 / 64, 1 / 32, 1 / 16, 1 / 8, 1 / 4, 1 / 2, 1.0]
PATTERNS = [
    ("uniform_read", "uniform", "read"),
    ("uniform_write", "uniform", "write"),
    ("broadcast", "broadcast", "read"),
    ("gather", "gather", "read"),
    ("reduce", "reduce", "read"),
    ("allgather", "allgather", "read"),
    ("allreduce", "allreduce", "read"),
    ("alltoall", "alltoall", "read"),
]


def _base(label, **extra):
    item = {
        "label": label,
        "traffic_pattern": "uniform",
        "op": "read",
        "flow_control": "off",
        "open_loop": False,
        "inject_prob": 1.0,
        "bytes_per_txn": 512,
        "outstanding": 0,
        "txns_per_pair": 2,
    }
    item.update(extra)
    return item


def load_jobs():
    # Hardware outstanding (0). Ten log-spaced inject probabilities.
    jobs = []
    for op in ("read", "write"):
        for prob in PROBS:
            jobs.append(_base(
                f"{op}_p{prob:.6g}",
                op=op, outstanding=0,
                open_loop=True, inject_prob=prob,
                traffic_pattern="uniform"))
    return jobs


SCHEMES = [
    ("off", {}),
    ("srcfc", {"cc_scheme": "srcfc", "fc_profile": "experiment_srcfc"}),
    ("deficit", {"cc_scheme": "deficit", "deficit_law": "fixed", "deficit_window": 64,
                 "fc_profile": "experiment_srcfc"}),
    ("dbid", {"cc_scheme": "dbid", "dbid_depth": 8, "dbid_read_depth": 1, "dbid_policy": "fcfs"}),
    ("aimd_t20", {"cc_scheme": "aimd", "cc_target": 0.20, "fc_profile": "experiment_srcfc"}),
    ("hat_t50", {"cc_scheme": "hat", "cc_target": 0.50, "fc_profile": "experiment_srcfc"}),
    ("ecn_t25", {"cc_scheme": "ecn", "cc_target": 0.25, "fc_profile": "experiment_srcfc"}),
    ("adbid_m32", {"cc_scheme": "adaptive_dbid", "dbid_depth": 8, "dbid_read_depth": 2,
                   "dbid_min_depth": 1, "dbid_max_depth": 32}),
    ("age_d8", {"cc_scheme": "age_dbid", "dbid_depth": 8, "dbid_read_depth": 2, "dbid_policy": "age"}),
    ("wdrr_d4", {"cc_scheme": "wdrr_dbid", "dbid_depth": 4, "dbid_read_depth": 1, "dbid_policy": "wdrr"}),
    ("ecn_adbid", {"cc_scheme": "ecn_adaptive", "cc_target": 0.20, "dbid_max_depth": 16,
                   "dbid_depth": 8, "dbid_read_depth": 2, "fc_profile": "experiment_srcfc"}),
    ("aimd_age", {"cc_scheme": "aimd_age", "cc_target": 0.15, "dbid_depth": 8,
                  "dbid_read_depth": 1, "dbid_policy": "age", "fc_profile": "experiment_srcfc"}),
    ("tagwin", {"cc_scheme": "tagwin"}),
    ("tagwdrr", {"cc_scheme": "tagwdrr", "dbid_depth": 4, "dbid_read_depth": 1, "dbid_policy": "wdrr"}),
    ("itag_age", {"itag_policy": "age", "itag_max_tags": 2, "itag_age_boost": 4}),
    ("itag_deficit", {"itag_policy": "deficit", "itag_window": 64}),
    ("etag_fc", {"etag_fc": True, "etag_max_slots": 2, "fc_profile": "experiment_srcfc"}),
]


def pareto4_jobs():
    jobs = []
    for pattern, op, hot in (
        ("uniform_read", "read", 0.0),
        ("uniform_write", "write", 0.0),
        ("hotspot_read", "read", 0.5),
        ("hotspot_write", "write", 0.5),
    ):
        for name, extra in SCHEMES:
            item = _base(f"{pattern}_{name}", op=op, traffic_pattern="uniform",
                         hotspot_frac=hot, hotspot_partition=0, txns_per_pair=4)
            item.update(extra)
            item["scenario"] = pattern
            item["scheme"] = name
            jobs.append(item)
    return jobs


def calib_jobs():
    jobs = []
    for name, pattern, op in PATTERNS:
        for nbytes in (512, 2048, 8192):
            for outstanding in (0, 512, 4096):
                jobs.append(_base(
                    f"{name}_b{nbytes}_o{outstanding}",
                    traffic_pattern=pattern, op=op,
                    bytes_per_txn=nbytes, outstanding=outstanding))
    return jobs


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
            config, item["flow_control"],
            profile=item.get("fc_profile", "hardware"),
            itag_policy=item.get("itag_policy", "fixed"),
            itag_max_tags=item.get("itag_max_tags", 1),
            itag_age_boost=item.get("itag_age_boost", 4),
            itag_window=item.get("itag_window", 64),
            etag_fc=bool(item.get("etag_fc")),
            etag_max_slots=item.get("etag_max_slots", 1))
        shutil.copy2(config / "assumptions.json", child / "assumptions.json")
        local = type(args)()
        # argparse namespace copy
        import copy
        local = copy.copy(args)
        for key in ("op", "flow_control", "traffic_pattern", "open_loop", "inject_prob",
                    "bytes_per_txn", "outstanding", "txns_per_pair", "hotspot_frac",
                    "hotspot_partition", "cc_scheme", "deficit_law", "deficit_window",
                    "deficit_bits", "deficit_delay", "deficit_min_rate", "deficit_side",
                    "cc_target", "cc_alpha", "cc_beta", "cc_additive",
                    "dbid_depth", "dbid_read_depth", "dbid_min_depth", "dbid_max_depth",
                    "dbid_policy"):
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
    workers = max(1, getattr(args, "batch_workers", 1))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(one, item) for item in jobs]
        for fut in as_completed(futures):
            labeled.append(fut.result())
    return labeled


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
        traffic = summary.get("traffic") or {}
        done = traffic.get("done")
        expected = traffic.get("expected_txns")
        finished = bool(summary.get("ticks")) and not summary.get("abort_note")
        complete = finished and done is not None and done == expected
        goodput = float(summary.get("goodput") or 0) if complete else 0.0
        by.setdefault(name, []).append({
            "bytes_per_txn": meta.get("bytes_per_txn") or traffic.get("bytes_per_txn"),
            "outstanding": meta.get("outstanding") or traffic.get("outstanding"),
            "goodput": goodput,
            "complete": complete,
            "op": summary.get("op") or meta.get("op"),
        })
    settings = {}
    for name, rows in by.items():
        rows = [r for r in rows if r["bytes_per_txn"]]
        finished = [r for r in rows if r["complete"]]
        peak = max((r["goodput"] for r in finished), default=0.0)
        collapsed = [r for r in rows if not r["complete"] or (peak > 0 and r["goodput"] <= peak * 0.85)]
        chosen = (min(collapsed, key=lambda r: (r["bytes_per_txn"], r["outstanding"]))
                  if collapsed else max(finished or rows, key=lambda r: (r["bytes_per_txn"], r["outstanding"])))
        settings[name] = {
            "bytes_per_txn": chosen["bytes_per_txn"],
            "outstanding": chosen["outstanding"],
            "collapsed": bool(collapsed),
            "peak_goodput": peak,
            "chosen_goodput": chosen["goodput"],
            "note": "" if collapsed else "未进入崩塌区",
        }
    SETTINGS.write_text(json.dumps(settings, indent=2) + "\n")
    (run_dir / "collapse_settings.json").write_text(json.dumps(settings, indent=2) + "\n")
    return settings


def run_mode(args, exe, env, timeouts, run_dir, generate_config, run_stage, write_payload, emit_report):
    args.top_dies = 12
    args.stages = ["C"]
    if args.batch_pareto4:
        args.cycles = max(args.cycles, 600000)
        args.sample_every = 2000
        args.top_dies = 12
        jobs = pareto4_jobs()
        mode_flag = "--pareto4"
    elif args.batch_load_curve:
        if args.cycles < 100000:
            args.cycles = 100000
        args.sample_every = 200
        jobs = load_jobs()
        mode_flag = "--load-curve"
    else:
        args.cycles = max(args.cycles, 600000)
        args.sample_every = 200
        jobs = calib_jobs()
        mode_flag = None
    labeled = _execute(jobs, args, exe, env, timeouts, run_dir, generate_config, run_stage, write_payload)
    extra = []
    if mode_flag:
        extra.append(mode_flag)
    for label, child, _result in labeled:
        extra += ["--run", f"{label}={child}"]
    if args.batch_collapse_calib:
        _write_settings(run_dir, labeled)
    report_rc = emit_report(run_dir, extra) if extra else 0
    payload = write_payload(run_dir, {
        "batch": [str(child) for _label, child, _result in labeled],
        "labels": [label for label, _child, _result in labeled],
    }, [])
    payload["report_rc"] = report_rc
    (run_dir / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
    print("Run directory: " + str(run_dir), flush=True)
    return 0 if report_rc == 0 else 1

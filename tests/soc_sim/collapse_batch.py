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
    # Hotspot matches the makespan runs: half the requests go to HA partition 0.
    jobs = []
    for op in ("read", "write"):
        for prob in PROBS:
            jobs.append(_base(
                f"{op}_p{prob:.6g}",
                op=op, outstanding=0,
                open_loop=True, inject_prob=prob,
                traffic_pattern="uniform"))
    for op in ("read", "write"):
        for prob in PROBS:
            jobs.append(_base(
                f"hotspot_{op}_p{prob:.6g}",
                op=op, outstanding=0,
                open_loop=True, inject_prob=prob,
                traffic_pattern="uniform",
                hotspot_frac=0.5, hotspot_partition=0))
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
    # Dropped: area proxy > 3.0 — age_d8 3.03, wdrr_d4 11.87, ecn_adbid 3.85,
    # aimd_age 3.95, tagwdrr 11.95. adbid_m32 is 2.93 and is also excluded.
    ("tagwin", {"cc_scheme": "tagwin"}),
    ("itag_age", {"itag_policy": "age", "itag_max_tags": 2, "itag_age_boost": 4}),
    ("itag_deficit", {"itag_policy": "deficit", "itag_window": 64}),
    ("etag_fc", {"etag_fc": True, "etag_max_slots": 2, "fc_profile": "experiment_srcfc"}),
]

AREA_LIMIT = 2.7
COLLECTIVES = ("broadcast", "gather", "reduce", "allgather", "allreduce", "alltoall")


def scheme_area(name, extra):
    from makespan_report import AREA_DENOM, pareto4_components
    meta = {"scheme": name, **extra}
    parts = pareto4_components(meta, dict(extra))
    return 1.0 + sum(value for _, value in parts) / AREA_DENOM


_ACTIVE = None


def active_schemes(limit=AREA_LIMIT):
    global _ACTIVE
    if _ACTIVE is not None and limit == AREA_LIMIT:
        return _ACTIVE
    kept = []
    for name, extra in SCHEMES:
        area = scheme_area(name, extra)
        if area < limit:
            kept.append((name, extra))
        else:
            print(f"drop {name}: area {area:.4f} >= {limit}", flush=True)
    if limit == AREA_LIMIT:
        _ACTIVE = kept
    return kept


def pareto4_jobs():
    jobs = []
    for pattern, op, hot in (
        ("uniform_read", "read", 0.0),
        ("uniform_write", "write", 0.0),
        ("hotspot_read", "read", 0.5),
        ("hotspot_write", "write", 0.5),
    ):
        for name, extra in active_schemes():
            item = _base(f"{pattern}_{name}", op=op, traffic_pattern="uniform",
                         hotspot_frac=hot, hotspot_partition=0, txns_per_pair=4)
            item.update(extra)
            item["scenario"] = pattern
            item["scheme"] = name
            jobs.append(item)
    return jobs


UA = {
    "srcfc": {"cc_scheme": "srcfc_ua", "fc_profile": "experiment_srcfc"},
    "deficit": {"cc_scheme": "deficit_ua", "deficit_law": "fixed", "deficit_window": 64,
                "fc_profile": "experiment_srcfc"},
    "dbid": {"cc_scheme": "dbid_ua", "dbid_depth": 8, "dbid_read_depth": 1, "dbid_policy": "fcfs"},
    "aimd_t20": {"cc_scheme": "aimd_ua", "cc_target": 0.20, "fc_profile": "experiment_srcfc"},
    "hat_t50": {"cc_scheme": "hat_ua", "cc_target": 0.50, "fc_profile": "experiment_srcfc"},
    "ecn_t25": {"cc_scheme": "ecn_ua", "cc_target": 0.25, "fc_profile": "experiment_srcfc"},
    "tagwin": {"cc_scheme": "tagwin_ua"},
    "itag_age": {"itag_policy": "age", "itag_max_tags": 2, "itag_age_boost": 4, "itag_uarch": True},
    "itag_deficit": {"itag_policy": "deficit", "itag_window": 64, "itag_uarch": True},
    "etag_fc": {"etag_fc": True, "etag_max_slots": 2, "fc_profile": "experiment_srcfc",
                "etag_uarch": True},
}

RANK_SCENES = (
    ("uniform_read", "uniform", "read", 0.0),
    ("uniform_write", "uniform", "write", 0.0),
    ("hotspot_read", "uniform", "read", 0.5),
    ("hotspot_write", "uniform", "write", 0.5),
    ("broadcast", "broadcast", "read", 0.0),
    ("gather", "gather", "read", 0.0),
    ("reduce", "reduce", "read", 0.0),
    ("allgather", "allgather", "read", 0.0),
    ("allreduce", "allreduce", "read", 0.0),
    ("alltoall", "alltoall", "read", 0.0),
)


def uarch_jobs(names):
    jobs = []
    for pattern, traffic, op, hot in RANK_SCENES:
        for name in names:
            if name not in UA:
                raise RuntimeError("no microarchitecture model for " + name)
            item = _base(
                f"{pattern}_{name}_ua", op=op, traffic_pattern=traffic,
                hotspot_frac=hot, hotspot_partition=0, txns_per_pair=4, outstanding=0)
            item.update(UA[name])
            item["scenario"] = pattern
            item["scheme"] = name + "_ua"
            item["ideal"] = name
            jobs.append(item)
    return jobs


# Chunks of 512 B. Sized so the read phase is tens of MB, long enough to
# sit in the read-collapse region instead of finishing in one latency.
# allgather is already O(ranks^2), so it needs fewer repeats.
# Same-HA repeats. Broadcast/gather/reduce/allreduce reads otherwise finish
# before the ring fills. allgather is already many readers per HA.
COLLAPSE_CHUNKS = {
    "broadcast": 32,
    "gather": 32,
    "reduce": 32,
    "allreduce": 32,
    "allgather": 4,
}


def collective_jobs(chunks_by_pattern=None):
    jobs = []
    for pattern in COLLECTIVES:
        chunks = 1 if not chunks_by_pattern else chunks_by_pattern.get(pattern, 1)
        for name, extra in active_schemes():
            item = _base(
                f"{pattern}_{name}", op="read", traffic_pattern=pattern,
                txns_per_pair=4, outstanding=0, collective_chunks=chunks)
            item.update(extra)
            item["scenario"] = pattern
            item["scheme"] = name
            jobs.append(item)
    return jobs


def collapse_collective_jobs():
    jobs = []
    for pattern, chunks in COLLAPSE_CHUNKS.items():
        for name, extra in active_schemes():
            item = _base(
                f"{pattern}_{name}", op="read", traffic_pattern=pattern,
                txns_per_pair=4, outstanding=0, collective_chunks=chunks)
            item.update(extra)
            item["scenario"] = pattern
            item["scheme"] = name
            jobs.append(item)
    return jobs


def subrr_jobs():
    extra = dict(SCHEMES)
    jobs = []
    for prefix, op, frac in (
        ("uniform_read", "read", 0),
        ("uniform_write", "write", 0),
        ("hotspot_read", "read", 0.5),
        ("hotspot_write", "write", 0.5),
    ):
        for prob in (1 / 64, 1 / 32, 1 / 16, 1 / 8, 1.0):
            item = _base(
                f"lc_{prefix}_p{prob:.6g}",
                op=op, outstanding=0, open_loop=True, inject_prob=prob,
                traffic_pattern="uniform", hotspot_frac=frac, hotspot_partition=0,
                sub_rr=True, cycles=200000, sample_every=200)
            item["scenario"] = f"lc_{prefix}"
            item["scheme"] = "off"
            jobs.append(item)
    makespan = (
        ("uniform_read", "uniform", "read", 0.0, 1),
        ("uniform_write", "uniform", "write", 0.0, 1),
        ("hotspot_read", "uniform", "read", 0.5, 1),
        ("hotspot_write", "uniform", "write", 0.5, 1),
        ("allgather", "allgather", "read", 0.0, 1),
        ("alltoall", "alltoall", "read", 0.0, 1),
    )
    for scene, traffic, op, frac, chunks in makespan:
        for name in ("off", "srcfc", "itag_age", "itag_deficit", "etag_fc"):
            item = _base(
                f"{scene}_{name}", op=op, traffic_pattern=traffic,
                hotspot_frac=frac, hotspot_partition=0, txns_per_pair=4,
                outstanding=0, collective_chunks=chunks, sub_rr=True)
            item.update(extra[name])
            item["scenario"] = scene
            item["scheme"] = name
            jobs.append(item)
    for scene, traffic, chunks in (
        ("gather_c32", "gather", 32),
        ("allgather_c4", "allgather", 4),
    ):
        for name in ("off", "srcfc", "itag_deficit"):
            item = _base(
                f"{scene}_{name}", op="read", traffic_pattern=traffic,
                hotspot_frac=0, hotspot_partition=0, txns_per_pair=4,
                outstanding=0, collective_chunks=chunks, sub_rr=True)
            item.update(extra[name])
            item["scenario"] = scene
            item["scheme"] = name
            jobs.append(item)
    return jobs


# dstwin sweep. Override with SOC_DSTWIN_WINDOWS="2,4,8" / SOC_DSTWIN_BASES="off,srcfc";
# SOC_DSTWIN_SCENES="uniform_read,..." restricts the scenes.
DSTWIN_WINDOWS = (2, 4, 8)
DSTWIN_BASES = ("off", "srcfc")


def dstwin_jobs():
    import os
    windows = tuple(int(x) for x in os.environ.get(
        "SOC_DSTWIN_WINDOWS", ",".join(map(str, DSTWIN_WINDOWS))).split(",") if x)
    bases = tuple(x for x in os.environ.get(
        "SOC_DSTWIN_BASES", ",".join(DSTWIN_BASES)).split(",") if x)
    scenes = tuple(x for x in os.environ.get("SOC_DSTWIN_SCENES", "").split(",") if x)
    schemes = dict(SCHEMES)
    jobs = []
    for scene, op, hot in (
        ("uniform_read", "read", 0.0),
        ("uniform_write", "write", 0.0),
        ("hotspot_read", "read", 0.5),
        ("hotspot_write", "write", 0.5),
    ):
        if scenes and scene not in scenes:
            continue
        for base in bases:
            for win in windows:
                item = _base(f"{scene}_{base}_dw{win}", op=op, traffic_pattern="uniform",
                             hotspot_frac=hot, hotspot_partition=0, txns_per_pair=4,
                             outstanding=0)
                item.update(schemes[base])
                item["dst_win_read" if op == "read" else "dst_win_write"] = win
                item["scenario"] = scene
                item["scheme"] = f"{base}_dw{win}"
                jobs.append(item)
    return jobs


# robust sweep: several perturbed samples per configuration. Configurations are
# name:base:dst_win_read:dst_win_write[:dst_win_port[:dst_win_lookahead[:fc_rate[:alw]]]]
# (0 = no window; port optional, default 0). Uniform scenes (no RNG) are
# perturbed with order_seed; hotspot scenes with inject_seed (order_seed 0). The
# order_seed 0 / inject_seed 1 baseline samples are not repeated here.
# Env: SOC_ROBUST_CONFIGS, SOC_ROBUST_ORDER_SEEDS, SOC_ROBUST_INJECT_SEEDS, SOC_ROBUST_SCENES.
# Optional: a 7th config field fc_rate (srcfc ring flowCtrl_Static_Rate /128, top-die Network_parameter{0,1}.csv_{Req,Dat}
# rewritten after config generation); an 8th field of alw options
# sig=rtt+rtt_ns=300+md_shift=2+ai_shift=2+winit=12+wmax=64, or
# sig=psw+priv=8+pool=16+epoch_ns=256+k=1+kshift=0+halve=0+selfc=0+selfmode=1+hyst=1
# (keys are alw_* names without the prefix; sig is required; dst_win_port is forced to 1).
# SOC_ROBUST_INJECT_SEEDS_W (inject seeds of hotspot_write only);
# SOC_ROBUST_HOT_PATTERNS "f25n6,f50n6,f50n2" (hotspot fraction %, hot-HA count; one job per pattern, label
# <scene>_<pattern>_<cfg>_s<seed>; f100n1 is frac 1.0 and 1 hot HA). SOC_ROBUST_ACTIVE
# "tag=0,1,2;other=10" stamps active_cores and prefixes the label. Unset env leaves the job list unchanged.
# SOC_TOP_DIES (see run_mode).
ROBUST_CONFIGS = "off:off:0:0,srcfc:srcfc:0:0,r10w10:off:10:10,r12w32:off:12:32"

# Data-flow scenes with the HA L2/HBM and COC L1.5 models (Endpoint.h MemParams), uniform address walk,
# 4 txns per (core, HA). Name -> op, bytes per txn, l2_mode, l15. "<name>_hs" is the hotspot variant
# (hotspot frac 0.5, SOC_ROBUST_HOT_PATTERNS, inject seeds); it exists only for scenes that cross 3DIO.
# All of them split DAT subchannels by direction (dat_dir_sub): with one shared lane, reads and writes
# crossing 3DIO in opposite directions deadlock the 512 B rw scenes under off and srcfc.
# SOC_ROBUST_HBM_LAT overrides hbm_lat_ns for every job (sensitivity runs).
FLOW_SCENES = {
    "mc_rw": ("rw", 512, "miss_clean", 0),
    "mc_rw128": ("rw", 128, "miss_clean", 0),
    "mc_rw64": ("rw", 64, "miss_clean", 0),
    "l2_rw": ("rw", 512, "hit", 0),
    "l2_rw128": ("rw", 128, "hit", 0),
    "l15_rd": ("read", 512, "off", 1),
    "l15_rd64": ("read", 64, "off", 1),
    "l2_rd": ("read", 512, "hit", 0),
    "l2_rd128": ("read", 128, "hit", 0),
    "mc_hbmrd": ("read", 512, "miss_clean", 0),
    "mc_l2wr": ("write", 512, "miss_clean", 0),
    "md_hbmwr": ("write", 512, "miss_dirty", 0),
}


def _flow_scene_rows():
    """(scene, op, hotspot frac, item extras) for every FLOW_SCENES entry and its hotspot variant."""
    rows = []
    for name, (op, size, l2, l15) in FLOW_SCENES.items():
        extra = {"bytes_per_txn": size, "dat_dir_sub": 1}
        if l2 != "off":
            extra["l2_mode"] = l2
        if l15:
            extra["l15"] = 1
        rows.append((name, op, 0.0, extra))
        if not l15:
            rows.append((name + "_hs", op, 0.5, extra))
    return rows


def _parse_robust_alw(opts):
    """8th robust-config field -> item keys. sig=rtt|mux|psw is required."""
    kv = {}
    for o in opts.split("+"):
        if not o:
            continue
        if "=" not in o:
            raise SystemExit(f"bad alw option {o!r} (want key=value)")
        k, v = o.split("=", 1)
        if k == "sig":
            if v not in ("rtt", "mux", "psw", "lbw", "pcb"):
                raise SystemExit(f"alw sig must be rtt, mux, psw, lbw or pcb, got {v!r}")
            kv["alw_sig"] = v
        elif k == "mux_mode":
            kv["alw_mux_mode"] = v
        elif k == "share_frac":
            kv["alw_share_frac"] = float(v)
        else:
            kv["alw_" + k] = int(v)
    if kv.get("alw_sig") not in ("rtt", "mux", "psw", "lbw", "pcb"):
        raise SystemExit("robust alw field requires sig=rtt, mux, psw, lbw or pcb")
    return kv


def _robust_active_sets():
    """SOC_ROBUST_ACTIVE=tag=r,r,...;tag=r,... -> [(tag, canonical rank string)]. Empty if unset."""
    import os
    import re
    raw = os.environ.get("SOC_ROBUST_ACTIVE", "").strip()
    if not raw:
        return []
    sets = []
    for part in raw.split(";"):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise SystemExit(f"bad SOC_ROBUST_ACTIVE entry {part!r} (want tag=rank,rank)")
        tag, ranks = part.split("=", 1)
        tag = tag.strip()
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", tag):
            raise SystemExit(f"bad SOC_ROBUST_ACTIVE tag {tag!r}")
        ids = []
        for tok in ranks.split(","):
            tok = tok.strip()
            if not re.fullmatch(r"\d+", tok):
                raise SystemExit(f"bad SOC_ROBUST_ACTIVE rank {tok!r} in {part!r}")
            ids.append(str(int(tok)))
        if not ids:
            raise SystemExit(f"SOC_ROBUST_ACTIVE tag {tag} has no ranks")
        sets.append((tag, ",".join(ids)))
    return sets


def robust_jobs():
    import os
    import re
    configs = []
    for spec in os.environ.get("SOC_ROBUST_CONFIGS", ROBUST_CONFIGS).split(","):
        spec = spec.strip()
        if not spec:
            continue
        fields = spec.split(":")
        name, base, wr, ww = fields[:4]
        port = int(fields[4]) if len(fields) > 4 else 0
        la = int(fields[5]) if len(fields) > 5 else 0  # optional 6th field = dst_win_lookahead
        rate = int(fields[6]) if len(fields) > 6 else 0  # optional 7th field = fc_rate (0 = profile default)
        opts = fields[7].strip() if len(fields) > 7 else ""  # optional 8th field = alw options
        if len(fields) > 8:
            raise SystemExit(f"robust config has {len(fields)} fields, want at most 8: {spec}")
        configs.append((name, base, int(wr), int(ww), port, la, rate, opts))
    order_seeds = tuple(int(x) for x in os.environ.get(
        "SOC_ROBUST_ORDER_SEEDS", "1,2,3").split(",") if x)
    inject_seeds = tuple(int(x) for x in os.environ.get(
        "SOC_ROBUST_INJECT_SEEDS", "2,3").split(",") if x)
    inject_seeds_w = tuple(int(x) for x in os.environ.get(
        "SOC_ROBUST_INJECT_SEEDS_W", "").split(",") if x)
    scenes = tuple(x for x in os.environ.get("SOC_ROBUST_SCENES", "").split(",") if x)
    patterns = []  # (label tag, hotspot_frac, hot HA count); None = legacy single 0.5 pattern
    for tok in os.environ.get("SOC_ROBUST_HOT_PATTERNS", "").split(","):
        tok = tok.strip()
        if tok:
            m = re.fullmatch(r"f(\d+)n(\d+)", tok)
            if not m or not 1 <= int(m.group(2)) <= 6:
                raise SystemExit(f"bad SOC_ROBUST_HOT_PATTERNS entry {tok!r} (want fPCTnN, N 1..6)")
            patterns.append((tok, int(m.group(1)) / 100.0, int(m.group(2))))
    schemes = dict(SCHEMES)
    hbm_lat = os.environ.get("SOC_ROBUST_HBM_LAT", "").strip()
    jobs = []
    rows = [
        ("uniform_read", "read", 0.0, {}),
        ("uniform_write", "write", 0.0, {}),
        ("hotspot_read", "read", 0.5, {}),
        ("hotspot_write", "write", 0.5, {}),
    ]
    flow_rows = _flow_scene_rows()
    unknown = set(scenes) - {r[0] for r in rows + flow_rows}
    if unknown:
        raise SystemExit(f"unknown SOC_ROBUST_SCENES entries: {sorted(unknown)}")
    if scenes:
        rows += flow_rows
    for scene, op, hot, scene_extra in rows:
        if scenes and scene not in scenes:
            continue
        variants = patterns if (patterns and hot) else [(None, hot, None)]
        for tag, hot_frac, hot_n in variants:
            for name, base, wr, ww, port, la, rate, opts in configs:
                if hot == 0:
                    seeds = order_seeds
                elif inject_seeds_w and op == "write":
                    seeds = inject_seeds_w
                else:
                    seeds = inject_seeds
                for seed in seeds:
                    label = f"{scene}_{name}_s{seed}" if tag is None else f"{scene}_{tag}_{name}_s{seed}"
                    item = _base(label, op=op, traffic_pattern="uniform",
                                 hotspot_frac=hot_frac, hotspot_partition=0, txns_per_pair=4,
                                 outstanding=0)
                    item.update(scene_extra)
                    if hbm_lat:
                        item["hbm_lat_ns"] = float(hbm_lat)
                    item.update(schemes[base])
                    if wr:
                        item["dst_win_read"] = wr
                    if ww:
                        item["dst_win_write"] = ww
                    if port:
                        item["dst_win_port"] = port
                    if la:
                        item["dst_win_lookahead"] = la
                    if rate:
                        item["fc_rate"] = rate
                    if opts:
                        item.update(_parse_robust_alw(opts))
                        item["dst_win_port"] = 1
                    if hot_n is not None:
                        item["hotspot_ha_count"] = hot_n
                    if hot == 0:
                        item["order_seed"] = seed
                    else:
                        item["inject_seed"] = seed
                        item["order_seed"] = 0
                    item["scenario"] = scene
                    item["scheme"] = name
                    item["sample_seed"] = seed
                    jobs.append(item)
    active = _robust_active_sets()
    if not active:
        return jobs
    expanded = []
    for tag, ranks in active:
        for item in jobs:
            it = dict(item)
            it["active_cores"] = ranks
            it["label"] = f"{tag}_{item['label']}"
            expanded.append(it)
    return expanded


# Collective dstwin sweep: 11 collective scenes x configs x start-jitter seeds.
# Configs name:base:wr:ww:port (env SOC_COLL_CONFIGS), seeds SOC_COLL_SEEDS (0 = no jitter),
# scenes SOC_COLL_SCENES.
COLL_CONFIGS = "off:off:0:0:0,srcfc:srcfc:0:0:0,rec:off:12:0:1"
COLL_SCENES = (
    ("broadcast", "broadcast", 1),
    ("gather", "gather", 1),
    ("reduce", "reduce", 1),
    ("allgather", "allgather", 1),
    ("allreduce", "allreduce", 1),
    ("alltoall", "alltoall", 1),
    ("broadcast_c32", "broadcast", 32),
    ("gather_c32", "gather", 32),
    ("reduce_c32", "reduce", 32),
    ("allreduce_c32", "allreduce", 32),
    ("allgather_c4", "allgather", 4),
)


def coll_dstwin_jobs():
    import os
    configs = []
    for spec in os.environ.get("SOC_COLL_CONFIGS", COLL_CONFIGS).split(","):
        spec = spec.strip()
        if not spec:
            continue
        name, base, wr, ww, port = spec.split(":")
        configs.append((name, base, int(wr), int(ww), int(port)))
    seeds = tuple(int(x) for x in os.environ.get("SOC_COLL_SEEDS", "0").split(",") if x)
    scenes = tuple(x for x in os.environ.get("SOC_COLL_SCENES", "").split(",") if x)
    schemes = dict(SCHEMES)
    jobs = []
    for scene, traffic, chunks in COLL_SCENES:
        if scenes and scene not in scenes:
            continue
        for name, base, wr, ww, port in configs:
            for seed in seeds:
                item = _base(f"{scene}_{name}_j{seed}", op="read", traffic_pattern=traffic,
                             hotspot_frac=0, hotspot_partition=0, txns_per_pair=4,
                             outstanding=0, collective_chunks=chunks)
                item.update(schemes[base])
                if wr:
                    item["dst_win_read"] = wr
                if ww:
                    item["dst_win_write"] = ww
                if port:
                    item["dst_win_port"] = port
                if seed:
                    item["start_jitter_seed"] = seed
                item["scenario"] = scene
                item["scheme"] = name
                item["sample_seed"] = seed
                jobs.append(item)
    return jobs


# alw screening (adaptive per-(core, link) read window). Configs name:sig:opt=val+opt=val
# (env SOC_ALW_CONFIGS, comma separated); opts are the alw_* argument names without the prefix.
# Scenes SOC_ALW_SCENES; hotspot_read inject seeds SOC_ALW_SEEDS (1 = the baseline sample, labelled 0
# in dstwin_raw.json); uniform_read uses order_seed 0 (env SOC_ALW_UR_SEEDS: order_seed list, label
# suffix _s<seed>); collectives use seed 0 (env SOC_ALW_COLL_SEEDS: start_jitter_seed list, 0 = no
# jitter, label suffix _j<seed>).
# Scene list follows the current config: no broadcast/reduce, no *_c32 scenes.
ALW_CONFIGS = ("rtt200:rtt:rtt_ns=200,rtt400:rtt:rtt_ns=400,rtt200s:rtt:rtt_ns=200+share=1,"
               "muxocc:mux:mux_mode=occ+mux_k=32,muxbp:mux:mux_mode=bp,"
               "muxbpm:mux:mux_mode=bp+multi=1,muxoccm:mux:mux_mode=occ+mux_k=32+multi=1,"
               # additions beyond the plan: closed-loop cores issue all 384 reads before the first
               # signal returns, so Wmax=512 never binds on non-collectives; start the window lower.
               "muxocc_wi32:mux:mux_mode=occ+mux_k=32+winit=32,"
               "muxbp4_wi32:mux:mux_mode=bp+bp_k=4+winit=32,"
               "rtt200_wi32s2:rtt:rtt_ns=200+winit=32+ai_shift=2")
ALW_SCENES = (
    ("hotspot_read", "uniform", 1),      # longest first so the tail is short
    ("allgather_c4", "allgather", 4),
    ("uniform_read", "uniform", 1),
    ("gather", "gather", 1),
    ("alltoall", "alltoall", 1),
    ("allgather", "allgather", 1),
    ("allreduce", "allreduce", 1),
)
ALW_STR_KEYS = ("mux_mode",)
ALW_FLOAT_KEYS = ("share_frac",)


def alw_screen_jobs():
    import os
    configs = []
    for spec in os.environ.get("SOC_ALW_CONFIGS", ALW_CONFIGS).split(","):
        spec = spec.strip()
        if not spec:
            continue
        name, sig, opts = (spec.split(":") + [""])[:3]
        kv = {}
        for o in opts.split("+"):
            if not o:
                continue
            k, v = o.split("=")
            if k == "base":      # reference scheme: SCHEMES key (e.g. srcfc)
                kv["_base"] = v
            elif k == "dwr":     # reference scheme: dst_win_read
                kv["dst_win_read"] = int(v)
            elif k == "la":      # dst_win_lookahead
                kv["dst_win_lookahead"] = int(v)
            else:
                kv["alw_" + k] = v if k in ALW_STR_KEYS else (float(v) if k in ALW_FLOAT_KEYS else int(v))
        configs.append((name, sig, kv))
    schemes = dict(SCHEMES)
    seeds = tuple(int(x) for x in os.environ.get("SOC_ALW_SEEDS", "1,2,3").split(",") if x)
    scenes = tuple(x for x in os.environ.get("SOC_ALW_SCENES", "").split(",") if x)
    ur_env = os.environ.get("SOC_ALW_UR_SEEDS")
    coll_env = os.environ.get("SOC_ALW_COLL_SEEDS")
    ur_seeds = tuple(int(x) for x in (ur_env or "0").split(",") if x)
    coll_seeds = tuple(int(x) for x in (coll_env or "0").split(",") if x)
    jobs = []
    for scene, traffic, chunks in ALW_SCENES:
        if scenes and scene not in scenes:
            continue
        hot = scene == "hotspot_read"
        ur = scene == "uniform_read"
        for name, sig, kv in configs:
            for seed in (seeds if hot else ur_seeds if ur else coll_seeds):
                suffix = ""
                if hot or (ur and ur_env):
                    suffix = f"_s{seed}"
                elif not ur and coll_env:
                    suffix = f"_j{seed}"
                label = f"{scene}_{name}{suffix}"
                item = _base(label, op="read", traffic_pattern=traffic,
                             hotspot_frac=0.5 if hot else 0, hotspot_partition=0,
                             txns_per_pair=4, outstanding=0, collective_chunks=chunks)
                kv = dict(kv)
                base = kv.pop("_base", None)
                if base:
                    item.update(schemes[base])
                item["alw_sig"] = sig
                item["dst_win_port"] = 1
                item.update(kv)
                if hot:
                    item["inject_seed"] = seed
                    item["order_seed"] = 0
                elif ur:
                    item["order_seed"] = seed
                elif seed:
                    item["start_jitter_seed"] = seed
                item["scenario"] = scene
                item["scheme"] = name
                item["sample_seed"] = seed
                jobs.append(item)
    return jobs


# dlywin sweep (delay-based adaptive per-core window). Override with
# SOC_DLYWIN_TARGETS="150,250,400" / SOC_DLYWIN_BASES="off,srcfc".
DLYWIN_TARGETS = (150, 250, 400)
DLYWIN_BASES = ("off", "srcfc")


def dlywin_jobs():
    import os
    targets = tuple(int(x) for x in os.environ.get(
        "SOC_DLYWIN_TARGETS", ",".join(map(str, DLYWIN_TARGETS))).split(",") if x)
    bases = tuple(x for x in os.environ.get(
        "SOC_DLYWIN_BASES", ",".join(DLYWIN_BASES)).split(",") if x)
    schemes = dict(SCHEMES)
    jobs = []
    for scene, op, hot in (
        ("uniform_read", "read", 0.0),
        ("uniform_write", "write", 0.0),
        ("hotspot_read", "read", 0.5),
        ("hotspot_write", "write", 0.5),
    ):
        for base in bases:
            for tgt in targets:
                item = _base(f"{scene}_{base}_dly{tgt}", op=op, traffic_pattern="uniform",
                             hotspot_frac=hot, hotspot_partition=0, txns_per_pair=4,
                             outstanding=0)
                item.update(schemes[base])
                item["dly_target_read" if op == "read" else "dly_target_write"] = tgt
                item["scenario"] = scene
                item["scheme"] = f"{base}_dly{tgt}"
                jobs.append(item)
    return jobs


def etag_scope_jobs():
    extra = dict(SCHEMES)["etag_fc"]
    scenes = (
        ("uniform_read", "uniform", "read", 0.0, 1),
        ("uniform_write", "uniform", "write", 0.0, 1),
        ("hotspot_read", "uniform", "read", 0.5, 1),
        ("hotspot_write", "uniform", "write", 0.5, 1),
        ("broadcast", "broadcast", "read", 0.0, 1),
        ("gather", "gather", "read", 0.0, 1),
        ("reduce", "reduce", "read", 0.0, 1),
        ("allgather", "allgather", "read", 0.0, 1),
        ("allreduce", "allreduce", "read", 0.0, 1),
        ("alltoall", "alltoall", "read", 0.0, 1),
        ("broadcast_c32", "broadcast", "read", 0.0, 32),
        ("gather_c32", "gather", "read", 0.0, 32),
        ("reduce_c32", "reduce", "read", 0.0, 32),
        ("allreduce_c32", "allreduce", "read", 0.0, 32),
        ("allgather_c4", "allgather", "read", 0.0, 4),
    )
    bottom = {"hotspot_read", "allgather"}
    jobs = []
    for scope in ("top", "bottom"):
        for scene, traffic, op, frac, chunks in scenes:
            if scope == "bottom" and scene not in bottom:
                continue
            item = _base(
                f"{scene}_etag_fc_{scope}", op=op, traffic_pattern=traffic,
                hotspot_frac=frac, hotspot_partition=0, txns_per_pair=4,
                outstanding=0, collective_chunks=chunks)
            item.update(extra)
            item["etag_scope"] = scope
            item["scenario"] = scene
            item["scheme"] = f"etag_fc_{scope}"
            jobs.append(item)
    return jobs


def itag_scope_jobs():
    # Scenes where each i-tag policy reached the Pareto front with scope=all.
    hot = {"hotspot_read": ("uniform", "read", 0.5, 1)}
    picks = {
        "itag_age": dict(hot, allgather=("allgather", "read", 0.0, 1),
                         alltoall=("alltoall", "read", 0.0, 1)),
        "itag_deficit": dict(hot, broadcast_c32=("broadcast", "read", 0.0, 32),
                             gather_c32=("gather", "read", 0.0, 32),
                             allreduce_c32=("allreduce", "read", 0.0, 32)),
    }
    extra = dict(SCHEMES)
    jobs = []
    for name, scenes in picks.items():
        for scene, (traffic, op, frac, chunks) in scenes.items():
            for scope in ("top", "bottom"):
                item = _base(
                    f"{scene}_{name}_{scope}", op=op, traffic_pattern=traffic,
                    hotspot_frac=frac, hotspot_partition=0, txns_per_pair=4,
                    outstanding=0, collective_chunks=chunks)
                item.update(extra[name])
                item["itag_scope"] = scope
                item["scenario"] = scene
                item["scheme"] = f"{name}_{scope}"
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


def _set_fc_rate(config, rate):
    # srcfc retune: rewrite flowCtrl_Static_Rate (token refill = rate/128 per cycle once a congestion signal
    # is received; 128 = no throttling) in the top-die ring parameter files that carry flowCtrl_En true.
    if not 1 <= rate <= 128:
        raise SystemExit(f"fc_rate must be 1..128, got {rate}")
    ring = Path(config) / "parameter_AI_top" / "ring_cfg"
    hits = 0
    for ring_id in (0, 1):
        for chan in ("Req", "Dat"):
            path = ring / f"Network_parameter{ring_id}.csv_{chan}"
            lines = path.read_text().splitlines(keepends=True)
            out = []
            for line in lines:
                if line.startswith("flowCtrl_Static_Rate"):
                    line = f"flowCtrl_Static_Rate {rate}\n"
                    hits += 1
                out.append(line)
            path.write_text("".join(out))
    if hits != 4:
        raise SystemExit(f"fc_rate: expected 4 flowCtrl_Static_Rate lines, rewrote {hits}")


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
            etag_max_slots=item.get("etag_max_slots", 1),
            itag_uarch=bool(item.get("itag_uarch")),
            etag_uarch=bool(item.get("etag_uarch")),
            itag_scope=item.get("itag_scope", "all"),
            etag_scope=item.get("etag_scope", "all"))
        if item.get("fc_rate"):
            _set_fc_rate(config, int(item["fc_rate"]))
        shutil.copy2(config / "assumptions.json", child / "assumptions.json")
        local = type(args)()
        # argparse namespace copy
        import copy
        local = copy.copy(args)
        for key in ("op", "flow_control", "traffic_pattern", "open_loop", "inject_prob",
                    "bytes_per_txn", "outstanding", "txns_per_pair", "collective_chunks",
                    "hotspot_frac", "hotspot_ha_count",
                    "hotspot_partition", "cc_scheme", "deficit_law", "deficit_window",
                    "deficit_bits", "deficit_delay", "deficit_min_rate", "deficit_side",
                    "cc_target", "cc_alpha", "cc_beta", "cc_additive",
                    "dbid_depth", "dbid_read_depth", "dbid_min_depth", "dbid_max_depth",
                    "dbid_policy", "sub_rr", "etag_scope", "sample_every",
                    "dst_win_read", "dst_win_write", "dst_win_port", "dst_win_lookahead", "order_seed", "inject_seed",
                    "active_cores",
                    "start_jitter_seed",
                    "dly_target_read", "dly_target_write", "dly_init", "dly_min", "dly_add",
                    "alw_sig", "alw_wmin", "alw_wmax", "alw_winit", "alw_bp_k", "alw_md_shift", "alw_ai", "alw_ai_shift",
                    "alw_cut_gap", "alw_rtt_ns", "alw_rtt0_ns", "alw_share", "alw_share_frac",
                    "alw_mux_mode", "alw_mux_k", "alw_multi", "alw_multi_epoch",
                    "alw_priv", "alw_pool", "alw_epoch_ns", "alw_k", "alw_kshift", "alw_halve",
                    "alw_selfc", "alw_selfmode", "alw_hyst",
                    "alw_t1", "alw_t2", "alw_t3", "alw_grow", "alw_cut", "alw_merge", "alw_gate",
                    "alw_hold", "alw_hold_div", "alw_beats", "alw_local", "alw_lwin", "alw_wpool", "alw_wgate", "alw_wt1", "alw_lfloor", "alw_wtot", "alw_wbusy", "alw_lpool", "alw_rfloor", "alw_ct1", "alw_ct2", "alw_ct3", "alw_lpred", "alw_ltmo", "alw_lunf", "alw_ltmode", "alw_lsize", "alw_rdpri", "alw_rdlat", "alw_hwla",
                    "l2_mode", "l2_hit_ns", "hbm_lat_ns", "hbm_bw", "l2_sector_bytes", "l2_partial_fill",
                    "l15", "l15_lat_ns", "l15_bw", "dat_dir_sub"):
            if key in item:
                setattr(local, key, item[key])
        cycles = item["cycles"] if "cycles" in item else args.cycles
        result = run_stage(exe, "C", config, child, cycles, env, timeouts["C"], local)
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


def _top_dies():
    # Env SOC_TOP_DIES (1..12) overrides the historical forced 12-die system.
    import os
    n = int(os.environ.get("SOC_TOP_DIES", "12"))
    if n < 1 or n > 12:
        raise SystemExit("SOC_TOP_DIES must be 1..12")
    return n


def run_mode(args, exe, env, timeouts, run_dir, generate_config, run_stage, write_payload, emit_report):
    args.top_dies = _top_dies()
    args.stages = ["C"]
    skip_report = False
    if args.batch_pareto4:
        args.cycles = max(args.cycles, 600000)
        args.sample_every = 2000
        args.top_dies = _top_dies()
        jobs = pareto4_jobs()
        mode_flag = "--pareto4"
    elif getattr(args, "batch_collective", False):
        args.cycles = max(args.cycles, 600000)
        args.sample_every = 2000
        args.top_dies = _top_dies()
        jobs = collective_jobs()
        mode_flag = "--collective-list"
    elif getattr(args, "batch_collective_collapse", False):
        args.cycles = max(args.cycles, 2000000)
        args.sample_every = 2000
        args.top_dies = _top_dies()
        jobs = collapse_collective_jobs()
        mode_flag = "--collective-list"
    elif getattr(args, "batch_itag_scope", False):
        args.cycles = max(args.cycles, 2000000)
        args.sample_every = 2000
        args.top_dies = _top_dies()
        jobs = itag_scope_jobs()
        mode_flag = "--collective-list"
    elif getattr(args, "batch_subrr", False):
        args.cycles = max(args.cycles, 2000000)
        args.sample_every = 2000
        args.top_dies = _top_dies()
        jobs = subrr_jobs()
        mode_flag = "--collective-list"
    elif getattr(args, "batch_dstwin", False):
        args.cycles = max(args.cycles, 2000000)
        args.sample_every = 2000
        args.top_dies = _top_dies()
        jobs = dstwin_jobs()
        mode_flag = "--pareto4"
    elif getattr(args, "batch_robust", False):
        args.cycles = max(args.cycles, 2000000)
        args.sample_every = 2000
        args.top_dies = _top_dies()
        jobs = robust_jobs()
        mode_flag = "--pareto4"
    elif getattr(args, "batch_coll_dstwin", False):
        args.cycles = max(args.cycles, 2000000)
        args.sample_every = 2000
        args.top_dies = _top_dies()
        jobs = coll_dstwin_jobs()
        mode_flag = "--collective-list"
    elif getattr(args, "batch_alw_screen", False):
        args.cycles = max(args.cycles, 2000000)
        args.sample_every = 2000
        args.top_dies = _top_dies()
        jobs = alw_screen_jobs()
        mode_flag = None
        skip_report = True
    elif getattr(args, "batch_dlywin", False):
        args.cycles = max(args.cycles, 2000000)
        args.sample_every = 2000
        args.top_dies = _top_dies()
        jobs = dlywin_jobs()
        mode_flag = "--pareto4"
    elif getattr(args, "batch_etag_scope", False):
        args.cycles = max(args.cycles, 2000000)
        args.sample_every = 2000
        args.top_dies = _top_dies()
        jobs = etag_scope_jobs()
        mode_flag = "--collective-list"
    elif getattr(args, "batch_uarch", False):
        args.cycles = max(args.cycles, 600000)
        args.sample_every = 2000
        args.top_dies = _top_dies()
        top_path = Path(getattr(args, "top3"))
        names = json.loads(top_path.read_text())["top3"]
        jobs = uarch_jobs(names)
        mode_flag = "--uarch-list"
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
    if getattr(args, "batch_alw_screen", False):
        extra = []  # screening is analysed from summary.json / phase_summary.csv, no HTML report
    if args.batch_collapse_calib:
        _write_settings(run_dir, labeled)
    report_rc = emit_report(run_dir, extra) if extra and not skip_report else 0
    payload = write_payload(run_dir, {
        "batch": [str(child) for _label, child, _result in labeled],
        "labels": [label for label, _child, _result in labeled],
    }, [])
    payload["report_rc"] = report_rc
    (run_dir / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
    print("Run directory: " + str(run_dir), flush=True)
    return 0 if report_rc == 0 else 1

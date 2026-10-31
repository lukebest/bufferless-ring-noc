#!/usr/bin/env python3
"""Generate per-reticle TMultiRing configs for the 2x2 reticle study.

Each reticle is the 6H8V ring of tests/3ddram_soc_sim/gen_config.py (imported, not
copied). With --d2d every H ring gets one extra D2D crossstation (CS) on the reticle's
shared vertical edge and every V ring one on the shared horizontal edge:
H row r -> port 48+r, V col c -> port 54+c.

Positions: R0=(0,0) R1=(0,1) R2=(1,0) R3=(1,1) (row, col). Shared vertical edge is
east for col 0 and west for col 1; shared horizontal edge is south for row 0 and north
for row 1. An east/south D2D CS is appended after the last core CS. A west/north CS is
prepended, which shifts every core CS index on that ring by one (cs_offset below).
HalfRing lap = 2*sum(link weight)+2, so the new link adds 2*weight to the lap.
Without --d2d the output is exactly gen_config.write_configs.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[0] / "3ddram_soc_sim"))
import gen_config as g  # noqa: E402

POS = {0: (0, 0), 1: (0, 1), 2: (1, 0), 3: (1, 1)}
D2D_H_BASE = 48
D2D_V_BASE = D2D_H_BASE + g.ROWS
MAX_CS = 63  # m_tgtCs is a uint64_t bitmask in chi_ring_common.h


def d2d_sides(pos: int):
    row, col = POS[pos]
    return ("east" if col == 0 else "west"), ("south" if row == 0 else "north")


def add_d2d(many: Path, ring_dir: Path, pos: int, weight: int, etag_cycle: int):
    h_side, v_side = d2d_sides(pos)
    h_off = 1 if h_side == "west" else 0
    v_off = 1 if v_side == "north" else 0
    hw, vw = g.h_weights(), g.v_weights()
    n_h, n_v = 2 * g.COLS, 2 * g.ROWS
    new_hw = [weight] + hw if h_off else hw + [weight]
    new_vw = [weight] + vw if v_off else vw + [weight]
    h_cs = 0 if h_off else n_h
    v_cs = 0 if v_off else n_v
    assert max(h_cs, v_cs, n_h, n_v) <= MAX_CS
    h_lap, v_lap = g.expected_lap(new_hw), g.expected_lap(new_vw)
    assert h_lap == g.expected_lap(hw) + 2 * weight
    assert v_lap == g.expected_lap(vw) + 2 * weight
    for r in range(g.H_RINGS):
        g.write_ring(ring_dir / f"Network_parameter{r}.csv", n_h + 1, new_hw)
    for c in range(g.V_RINGS):
        g.write_ring(ring_dir / f"Network_parameter{g.H_RINGS + c}.csv", n_v + 1, new_vw)
    for p in ring_dir.glob("Network_parameter[0-9]*.csv"):
        text = p.read_text().replace("etagReserveCycle 0", f"etagReserveCycle {etag_cycle}")
        if etag_cycle > 0:
            text += "etagFcEn true\netagMaxReserveSlots 1\netagFcWindow 64\netagFcLevel 1 2 4 8\n"
        p.write_text(text)

    def shift(ring):
        return h_off if ring < g.H_RINGS else v_off

    out, aic_cfg, last_dev = [], None, -1
    for line in many.read_text().splitlines():
        t = line.split()
        if t and t[0] == "ConnectDev":
            for i in range(3, len(t) - 1, 3):
                t[i + 1] = str(int(t[i + 1]) + shift(int(t[i])))
            aic_cfg = t[-1]
            line = " ".join(t)
            last_dev = len(out)
        elif t and t[0] == "ConnectPoint":
            t[2] = str(int(t[2]) + h_off)
            t[5] = str(int(t[5]) + v_off)
            line = " ".join(t)
        out.append(line)
    extra = []
    for r in range(g.H_RINGS):
        extra.append(f"ConnectDev AIC {D2D_H_BASE + r} " + f"{g.h_ring(r)} {h_cs} UP " * 4 + aic_cfg)
    for c in range(g.V_RINGS):
        extra.append(f"ConnectDev AIC {D2D_V_BASE + c} " + f"{g.v_ring(c)} {v_cs} UP " * 4 + aic_cfg)
    out[last_dev + 1:last_dev + 1] = extra
    many.write_text("\n".join(out) + "\n")
    (ring_dir / "cs_offset.txt").write_text(f"{h_off} {v_off}\n")
    return {
        "pos": pos, "h_side": h_side, "v_side": v_side, "d2d_weight": weight,
        "h_lap": h_lap, "v_lap": v_lap, "h_weights": new_hw, "v_weights": new_vw,
        "cs_offset": {"h": h_off, "v": v_off},
        "h_d2d_cs": h_cs, "v_d2d_cs": v_cs,
        "d2d_ports_h": [D2D_H_BASE + r for r in range(g.H_RINGS)],
        "d2d_ports_v": [D2D_V_BASE + c for c in range(g.V_RINGS)],
    }


def write_all(root: Path, reticles: int, pos: int, d2d: bool, weight: int, scheme: str, endpoint: str):
    itag, etag, isw, resv, hint = g.scheme_params(scheme)
    positions = [pos] if reticles == 1 else list(range(reticles))
    assert reticles in (1, 4) and all(p in POS for p in positions)
    meta = {"reticles": reticles, "d2d": d2d, "scheme": scheme, "endpoint": endpoint, "per_reticle": {}}
    for p in positions:
        rroot = root / f"r{p}"
        many, base = g.write_configs(rroot, itag, etag, isw, resv, endpoint, hint)
        info = {"h_lap": base["h_lap"], "v_lap": base["v_lap"], "d2d": False}
        if d2d:
            info = add_d2d(many, many.parent, p, weight, etag)
            info["d2d"] = True
        meta["per_reticle"][f"r{p}"] = info
    (root / "gen_r4.json").write_text(json.dumps(meta, indent=2) + "\n")
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--scheme", default="doc")
    ap.add_argument("--endpoint", choices=sorted(g.ENDPOINTS), default="thr")
    ap.add_argument("--reticles", type=int, choices=(1, 4), default=1)
    ap.add_argument("--pos", type=int, default=0, help="position of the single reticle when --reticles 1")
    ap.add_argument("--d2d", action="store_true", help="add the 14 D2D crossstations per reticle")
    ap.add_argument("--d2d-weight", type=int, default=1)
    args = ap.parse_args()
    meta = write_all(args.output, args.reticles, args.pos, args.d2d, args.d2d_weight, args.scheme, args.endpoint)
    for name, info in meta["per_reticle"].items():
        print(f"{name}: H lap {info['h_lap']} V lap {info['v_lap']} d2d {info['d2d']}")


if __name__ == "__main__":
    main()

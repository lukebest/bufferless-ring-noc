// Differential check: srcfc_dfw.h against the soc_sim model the results were measured on.
// soc_sim side: TrafficGen's own admission (tgt_exempt / tgt_ok), release (release_link), lbw::PcbCore
// and lbw::L15Mark; only the issue-time increments are restated from TrafficGen::issue().
// Random issue / DAT beat / write beat / Comp sequences; every admission decision and the per-cycle
// state must agree. Build: see build_diff.sh (needs the soc_sim include paths).
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <fstream>
#include <map>
#include <memory>
#include <random>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>
#include "CongestionCtrl.h"
#include "Endpoint.h"
#include "LinkBusyWindow.h"
#define private public  // TrafficGen::release_link is private; call the real one, not a copy
#include "TrafficGen.h"
#undef private
#include "srcfc_dfw.h"

static int g_checks = 0, g_fails = 0;
#define CHECK(c) do { ++g_checks; if (!(c)) { ++g_fails; if (g_fails < 20) std::fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, #c); } } while (0)

using soc_sim::TrafficGen;
using soc_sim::TrafficOp;
using soc_sim::Transaction;

struct Live {
    Transaction t;              // soc_sim's txn (link_w, local_counted, link_counted, ...)
    srcfc_dfw::Kind kind;       // window the reference recorded at issue
    bool coc_hit;               // the read's DAT comes from the COC (L1.5 hit)
};

static void run(uint32_t beats, uint32_t lpred, uint32_t hold_div, uint32_t seed, uint64_t& admits, uint64_t& l15) {
    TrafficGen tg;
    tg.mixed_rw = true;
    tg.beats_per_txn = beats;
    tg.alw_sig = 5; tg.alw_beats = 1;
    tg.alw_priv = 24; tg.alw_pool = 192; tg.alw_gate = 1; tg.alw_hold = 4; tg.alw_hold_div = hold_div;
    tg.dst_win_write = 32; tg.wtot = 384; tg.wbusy = 64;
    tg.local_win = 32; tg.local_floor = 3; tg.local_pool = 36; tg.local_pred = lpred;
    tg.cores.emplace_back();
    tg.alw_init();
    auto& core = tg.cores[0];

    srcfc_dfw::Params p;
    p.enabled = true; p.hold_div = hold_div; p.mark_reset_l15 = lpred >= 2;
    srcfc_dfw::DfwCore<8> ref;
    ref.reset(p);

    std::mt19937 rng(seed);
    std::vector<Live> live;
    bool hit_mode[8];
    for (auto& h : hit_mode) h = rng() & 1;
    uint32_t next_id = 1;
    // Load phases, so the write borrow tests (unsent beats vs wbusy, total vs wtot) sit at their edges.
    uint32_t drain = 2, comp_mod = 2, wr_mod = 3;
    for (int cyc = 0; cyc < 40000; ++cyc) {
        if (cyc % 1000 == 0) {
            const uint32_t d[] = {0, 1, 2, beats, 2 * beats, 4 * beats};
            drain = d[rng() % 6];
            const uint32_t c[] = {2, 8, 32};
            comp_mod = c[rng() % 3];
            wr_mod = 1 + rng() % 3;
        }
        // ① strobe (TrafficGen::tick order)
        const bool fire = soc_sim::lbw::Prescaler::strobe(tg.pcb_p, tg.aic_cycle);
        core.pcb.strobe(tg.pcb_p, fire);
        ++tg.aic_cycle;
        CHECK(ref.begin_cycle() == fire);
        // flush_write_data: some write-data beats leave
        for (uint32_t k = drain ? rng() % (drain + 1) : 0; k; --k) {
            if (core.wq_beats) --core.wq_beats;
            ref.on_write_beat_sent();
        }
        // ② issue
        for (int k = 0; k < 4; ++k) {
            soc_sim::TrafficGen::HaTarget tgt;
            tgt.link = rng() % 8;
            tgt.op = (rng() % wr_mod == 0) ? TrafficOp::Write : TrafficOp::Read;
            const uint32_t L = tgt.link;
            const bool sim_ok = tg.tgt_ok(core, tgt);
            const bool ref_ok = tgt.op == TrafficOp::Read ? ref.can_issue_read(L, beats) : ref.can_issue_write(L, beats);
            CHECK(sim_ok == ref_ok);
            if (!sim_ok || !ref_ok || rng() % 4 == 0) continue;
            ++admits;
            Live lv{};
            Transaction& t = lv.t;
            t.id = next_id++; t.link = L; t.op = tgt.op; t.beats_total = beats;
            t.link_w = tg.link_weight(tgt.op);
            const bool exempt = tg.tgt_exempt(core, tgt);
            const uint32_t win = !exempt ? tg.link_window(core, L, tgt.op) : 0;
            if (tgt.op == TrafficOp::Read && !exempt && core.link_inflight[L] + t.link_w > tg.alw_priv)
                core.pcb.on_issue(tg.pcb_p, L, core.link_inflight[L], t.link_w);
            if (exempt && tg.local_win) {
                t.local_counted = true;
                core.local_inflight[L] += tg.local_weight();
            }
            if (win) {
                t.link_counted = true;
                TrafficGen::link_count(core, L, tgt.op, tg.alw_sig) += t.link_w;
            }
            if (tgt.op == TrafficOp::Write) {
                core.wq_beats += beats;
                ref.on_issue_write(L, beats);
                lv.kind = srcfc_dfw::Kind::Write;
            } else {
                lv.kind = ref.on_issue_read(L, beats);
                CHECK((lv.kind == srcfc_dfw::Kind::L15Read) == exempt);
                if (exempt) ++l15;
                lv.coc_hit = hit_mode[L];
            }
            live.push_back(lv);
        }
        // ③ complete: read DAT beats and write Comps
        for (int k = 0; k < 4 && !live.empty(); ++k) {
            const size_t i = rng() % live.size();
            Live& lv = live[i];
            Transaction& t = lv.t;
            if (t.op == TrafficOp::Write) {
                if (rng() % comp_mod) continue;
                tg.release_link(core, t);
                ref.on_write_done(t.link, beats);
                live.erase(live.begin() + long(i));
                continue;
            }
            const uint32_t src = lv.coc_hit ? soc_sim::kCbusySrcCoc : 0;
            const uint32_t level = lv.coc_hit ? 0 : rng() % 4;  // the COC does not stamp CBusy
            core.l15_mark.on_read_dat(t.link, src == soc_sim::kCbusySrcCoc);
            core.pcb.on_read_beat(t.link, level);
            ref.on_read_beat(t.link, level, src);
            if (++t.beats_done >= t.beats_total) {
                tg.release_link(core, t);
                ref.on_read_done(t.link, lv.kind, beats);
                live.erase(live.begin() + long(i));
            }
        }
        if (rng() % 500 == 0) { const uint32_t g = rng() % 8; hit_mode[g] = !hit_mode[g]; }
        // ④ latch
        const auto ls = core.pcb.end_complete(tg.pcb_p);
        const auto lr = ref.end_cycle();
        CHECK(ls.busy == lr.busy); CHECK(ls.loads == lr.loads);
        // state
        CHECK(core.pcb.pool_used() == ref.rd_pool_used());
        CHECK(core.pcb.pool_used() == tg.psw_pool_used(core));
        CHECK(core.wq_beats == ref.wr_unsent());
        CHECK(tg.wsum(core) == ref.wr_total());
        for (uint32_t L = 0; L < 8; ++L) {
            CHECK(core.link_inflight[L] == ref.rd_inflight(L));
            CHECK(core.local_inflight[L] == ref.l15_inflight(L));
            CHECK(core.link_inflight_w[L] == ref.wr_inflight(L));
            CHECK(core.pcb.hold(L) == ref.hold(L));
            CHECK(core.l15_mark.is_l15(L) == ref.mark(L));
        }
        CHECK(ref.invariant_ok());
    }
}

// Directed: unsent write beats walked across wbusy (63, 64, 65) with link 0's private write window full.
static void edge_wbusy(uint32_t beats) {
    TrafficGen tg;
    tg.mixed_rw = true; tg.beats_per_txn = beats; tg.alw_sig = 5; tg.alw_beats = 1;
    tg.dst_win_write = 32; tg.wtot = 384; tg.wbusy = 64;
    tg.cores.emplace_back();
    tg.alw_init();
    auto& core = tg.cores[0];
    srcfc_dfw::Params p; p.enabled = true;
    srcfc_dfw::DfwCore<8> ref; ref.reset(p);
    soc_sim::TrafficGen::HaTarget tgt; tgt.link = 0; tgt.op = TrafficOp::Write;
    while (core.link_inflight_w[0] < 32 || core.wq_beats < 66) {
        core.link_inflight_w[0] += tg.link_weight(TrafficOp::Write);
        core.wq_beats += beats;
        ref.on_issue_write(0, beats);
    }
    while (core.wq_beats > 63) {
        CHECK(tg.tgt_ok(core, tgt) == ref.can_issue_write(0, beats));
        --core.wq_beats;
        ref.on_write_beat_sent();
    }
    CHECK(tg.tgt_ok(core, tgt) == ref.can_issue_write(0, beats));
    CHECK(ref.can_issue_write(0, beats));
}

int main() {
    for (uint32_t beats : {1u, 2u, 8u}) edge_wbusy(beats);
    uint64_t admits = 0, l15 = 0;
    for (uint32_t beats : {1u, 2u, 8u})
        for (uint32_t lpred : {1u, 2u})
            for (uint32_t hd : {48u, 3u})
                for (uint32_t seed = 1; seed <= 3; ++seed) run(beats, lpred, hd, seed * 7919u + beats, admits, l15);
    if (g_fails) { std::fprintf(stderr, "%d of %d check(s) failed\n", g_fails, g_checks); return 1; }
    std::printf("ok (%d checks, %llu issues, %llu as L1.5)\n", g_checks, (unsigned long long)admits,
                (unsigned long long)l15);
    return 0;
}

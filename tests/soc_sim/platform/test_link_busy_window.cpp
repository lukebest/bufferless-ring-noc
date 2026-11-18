// clang++ -std=c++17 -O2 -Wall -Wextra -Werror -I tests/soc_sim/platform \
//     tests/soc_sim/platform/test_link_busy_window.cpp -o /tmp/test_lbw && /tmp/test_lbw
#include "LinkBusyWindow.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>

namespace {

int g_fails = 0;

#define CHECK(cond) \
    do { \
        if (!(cond)) { \
            std::fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
            ++g_fails; \
        } \
    } while (0)

using soc_sim::lbw::CoreWindow;
using soc_sim::lbw::CycleMerge;
using soc_sim::lbw::DioMonitor;
using soc_sim::lbw::L15Mark;
using soc_sim::lbw::Params;
using soc_sim::lbw::PcbCore;
using soc_sim::lbw::PcbParams;
using soc_sim::lbw::Prescaler;
using soc_sim::lbw::level_of;
using soc_sim::lbw::next_window;

void test_level_of() {
    Params p;  // t1=64, t2=96, t3=160 transactions; beats >> 3
    CHECK(level_of(p, 0) == 0);
    CHECK(level_of(p, (64u << 3) - 1) == 0);  // 511 beats -> 63 txns
    CHECK(level_of(p, 64u << 3) == 1);        // 512 beats -> 64 txns
    CHECK(level_of(p, (96u << 3) - 1) == 1);
    CHECK(level_of(p, 96u << 3) == 2);
    CHECK(level_of(p, (160u << 3) - 1) == 2);
    CHECK(level_of(p, 160u << 3) == 3);
    // The pcb thresholds used by the robust runs: t1=40 txns = 320 beats.
    Params q;
    q.t1 = 40;
    q.t2 = 64;
    q.t3 = 128;
    CHECK(level_of(q, 319) == 0);  // 39 txns
    CHECK(level_of(q, 320) == 1);  // 40 txns
    CHECK(level_of(q, (64u << 3) - 1) == 1);
    CHECK(level_of(q, 64u << 3) == 2);
    CHECK(level_of(q, (128u << 3) - 1) == 2);
    CHECK(level_of(q, 128u << 3) == 3);
}

void test_dio_monitor() {
    Params p;
    p.cnt_max = 16;
    DioMonitor m;
    m.on_read_req(p, 10);
    CHECK(m.owed_beats() == 10);
    m.on_read_req(p, 100);  // saturates, does not wrap
    CHECK(m.owed_beats() == 16);
    CHECK(m.stamp(p, 0) == level_of(p, 16));
    for (int i = 0; i < 20; ++i) m.on_read_dat();  // no underflow past zero
    CHECK(m.owed_beats() == 0);
    m.on_read_dat();
    CHECK(m.owed_beats() == 0);
    // merge_level raises an incoming mark but never an unmarked flit, and never above 3.
    p.merge_level = 2;
    m.on_read_req(p, 1);
    CHECK(m.stamp(p, 0) == 0);
    CHECK(m.stamp(p, 1) == 2);
    p.merge_level = 9;
    CHECK(m.stamp(p, 3) == 3);
    p.merge_level = 0;
    CHECK(m.stamp(p, 3) == 0);  // overwrite, not raise
}

// COC busy monitor (Endpoint coc_cb): thresholds in beats (beat_shift 0); the level stamped on a
// DAT is taken before that beat retires, so a lone 64 B read sees its own owed beat.
void test_coc_monitor() {
    Params p;
    p.t1 = 4;
    p.t2 = 6;
    p.t3 = 8;
    p.beat_shift = 0;
    CHECK(level_of(p, 3) == 0);
    CHECK(level_of(p, 4) == 1);
    CHECK(level_of(p, 6) == 2);
    CHECK(level_of(p, 8) == 3);
    DioMonitor m;
    for (int i = 0; i < 5; ++i) m.on_read_req(p, 1);  // five 64 B reads accepted
    std::vector<uint32_t> lv;
    for (int i = 0; i < 5; ++i) {
        lv.push_back(m.stamp(p, 0));
        m.on_read_dat();
    }
    CHECK((lv == std::vector<uint32_t>{1, 1, 0, 0, 0}));
    CHECK(m.owed_beats() == 0);
    m.on_read_req(p, 8);  // one 512 B read: level 3 on its first beat, 0 on its last four
    CHECK(m.stamp(p, 0) == 3);
    for (int i = 0; i < 4; ++i) m.on_read_dat();
    CHECK(m.stamp(p, 0) == 1);
    m.on_read_dat();
    CHECK(m.stamp(p, 0) == 0);
}

// L1.5 class: one bit per link group, set by the COC hit mark of the last read DAT on that group.
void test_l15_mark() {
    L15Mark<8> m;
    for (uint32_t l = 0; l < 8; ++l) CHECK(!m.is_l15(l));  // reset: every group is a 3DIO group
    CHECK(m.on_read_dat(3, true));                         // first marked DAT flips the bit
    CHECK(m.is_l15(3));
    CHECK(!m.is_l15(2));                                   // other groups untouched
    CHECK(!m.on_read_dat(3, true));                        // same verdict: no flip
    CHECK(m.on_read_dat(3, false));                        // an unmarked DAT (a miss) clears it
    CHECK(!m.is_l15(3));
    CHECK(!m.on_read_dat(9, true));                        // out-of-range link is ignored
    CHECK(!m.is_l15(9));
    m.reset(true);                                         // reset to "L1.5": the first DAT decides
    for (uint32_t l = 0; l < 8; ++l) CHECK(m.is_l15(l));
    CHECK(m.on_read_dat(5, false));
    CHECK(!m.is_l15(5));
    CHECK(m.is_l15(4));
}

// L1.5 stale-mark timer: arm on an L1.5 issue, a DAT disarms it, expiry drops an L1.5 bit to 3DIO.
void test_l15_timer() {
    L15Mark<8> m;
    m.reset(true);
    CHECK(!m.armed(2));
    CHECK(!m.expire(2, 1000));          // never armed: no-op
    CHECK(m.is_l15(2));
    CHECK(m.arm(2, 100));
    CHECK(m.armed(2));
    CHECK(!m.arm(2, 500));              // already armed: the first deadline stands
    CHECK(!m.expire(2, 99));            // before the deadline
    CHECK(m.armed(2) && m.is_l15(2));
    CHECK(m.expire(2, 100));            // at the deadline: L1.5 -> 3DIO
    CHECK(!m.is_l15(2));
    CHECK(!m.armed(2));
    CHECK(!m.expire(2, 200));           // disarmed by the expiry
    CHECK(m.is_l15(3));                 // other groups untouched
    // A DAT disarms: same-verdict DAT keeps the bit, the timer no longer fires.
    CHECK(m.arm(3, 50));
    CHECK(!m.on_read_dat(3, true));
    m.disarm(3);
    CHECK(!m.armed(3));
    CHECK(!m.expire(3, 1000));
    CHECK(m.is_l15(3));
    // Expiry on a 3DIO bit disarms but is not a flip.
    CHECK(m.on_read_dat(4, false));
    CHECK(!m.is_l15(4));
    CHECK(m.arm(4, 10));
    CHECK(!m.expire(4, 10));
    CHECK(!m.is_l15(4));
    CHECK(!m.armed(4));
    // Re-arm after disarm and after expiry, with a fresh deadline.
    CHECK(m.arm(3, 300));
    m.disarm(3);
    CHECK(m.arm(3, 400));
    CHECK(!m.expire(3, 399));
    CHECK(m.expire(3, 400));
    CHECK(!m.is_l15(3));
    CHECK(m.arm(3, 900));               // re-arm after an expiry
    CHECK(m.armed(3));
    CHECK(!m.arm(9, 1));                // out-of-range link is ignored
    CHECK(!m.armed(9));
    CHECK(!m.expire(9, 1000));
    m.disarm(9);
    // reset() leaves timer state alone; the timer is per group.
    CHECK(m.arm(5, 20));
    m.reset(false);
    CHECK(m.armed(5));
    CHECK(!m.expire(5, 20));            // bit is 3DIO after reset: no flip
}

// L1.5 confirmed bit: a COC-marked DAT sets it; any fall back to 3DIO (unmarked DAT, timeout) clears it.
void test_l15_confirmed() {
    L15Mark<8> m;
    for (uint32_t l = 0; l < 8; ++l) CHECK(!m.confirmed(l));  // reset value: nothing confirmed
    m.reset(true);
    CHECK(m.is_l15(1) && !m.confirmed(1));                    // reset-to-L1.5 does not confirm
    CHECK(!m.on_read_dat(1, true));                           // same verdict: no flip, but now confirmed
    CHECK(m.confirmed(1));
    CHECK(!m.confirmed(2));                                   // other groups untouched
    CHECK(m.on_read_dat(1, false));                           // unmarked DAT clears both
    CHECK(!m.is_l15(1) && !m.confirmed(1));
    CHECK(m.on_read_dat(1, true));                            // re-confirm
    CHECK(m.is_l15(1) && m.confirmed(1));
    CHECK(!m.on_read_dat(1, true));
    CHECK(m.confirmed(1));
    // Timeout expiry of an L1.5 bit clears confirmed.
    CHECK(m.arm(1, 100));
    CHECK(!m.expire(1, 99));
    CHECK(m.confirmed(1));
    CHECK(m.expire(1, 100));
    CHECK(!m.is_l15(1) && !m.confirmed(1));
    CHECK(m.on_read_dat(1, true));                            // re-confirm after a timeout
    CHECK(m.confirmed(1));
    // A DAT that disarms the timer leaves confirmed alone.
    CHECK(m.arm(1, 500));
    m.disarm(1);
    CHECK(!m.expire(1, 1000));
    CHECK(m.confirmed(1));
    // reset() clears confirmed.
    m.reset(false);
    CHECK(!m.confirmed(1));
    m.reset(true);
    CHECK(!m.confirmed(1));
    CHECK(!m.on_read_dat(9, true));                           // out-of-range link is ignored
    CHECK(!m.confirmed(9));
}

void test_next_window() {
    Params p;
    p.w_min = 12;
    p.w_max = 24;
    p.grow = 12;
    p.cut = 12;
    CHECK(next_window(p, 12, 12, 0) == 24);  // full, grow, clamped at the ceiling
    CHECK(next_window(p, 24, 24, 0) == 24);  // already at the ceiling
    CHECK(next_window(p, 24, 10, 0) == 24);  // level 0 but the window was not full: no grow
    CHECK(next_window(p, 24, 24, 1) == 24);  // hold
    CHECK(next_window(p, 24, 24, 2) == 12);  // one cut
    CHECK(next_window(p, 24, 24, 3) == 12);  // two cuts, floored at w_min
    CHECK(next_window(p, 12, 12, 2) == 12);  // already on the floor
    CHECK(next_window(p, 20, 20, 2) == 12);  // w - cut would land below w_min
    Params q;
    q.w_min = 2;
    q.w_max = 100;
    q.grow = 1;
    q.cut = 3;
    CHECK(next_window(q, 10, 10, 3) == 4);  // two cuts: 10 - 6
    CHECK(next_window(q, 10, 9, 3) == 4);   // a cut does not need the window to be full
    CHECK(next_window(q, 7, 7, 3) == 2);    // 7 - 6 < w_min + step, so the floor
}

void test_cycle_merge() {
    Params p;
    p.w_min = 2;
    p.w_max = 100;
    p.grow = 5;
    p.cut = 4;
    CycleMerge m;
    m.begin(10);
    CHECK(m.apply(p, 10) == 10);  // nothing finished: unchanged
    m.note(0);
    m.note(2);
    m.note(1);
    CHECK(m.apply(p, 20) == 16);  // worst level wins, against the pre-release inflight
    m.begin(3);
    m.note(9);  // levels above 3 clamp
    CHECK(m.apply(p, 20) == 12);
    m.begin(20);
    m.note(0);
    CHECK(m.apply(p, 20) == 25);  // grow uses the inflight taken at begin()
}

void test_core_window_registered() {
    Params p;
    p.w_init = 2;
    p.w_min = 1;
    p.w_max = 8;
    p.grow = 1;
    p.cut = 1;
    CoreWindow<2> c;
    c.reset(p);
    CHECK(c.can_issue(0));
    c.on_issue(0);
    c.on_issue(0);
    CHECK(!c.can_issue(0));
    c.begin_complete();
    c.on_last_beat(0, 2);
    CHECK(c.window(0) == 2);  // the cut is registered, not visible mid-cycle
    c.end_complete(p);
    CHECK(c.window(0) == 1);
    CHECK(c.inflight(0) == 1);
}

// One AIC cycle of pcb, in the hardware order: strobe, issue, beats, release, latch.
struct PcbEnv {
    PcbParams p;
    PcbCore<8> core;
    uint32_t inflight[8] = {};
    uint64_t aic_cycle = 0;
    void strobe() { core.strobe(p, Prescaler::strobe(p, aic_cycle)); }
    bool issue(uint32_t l) {
        if (!core.can_issue(p, l, inflight[l])) return false;
        core.on_issue(p, l, inflight[l]);
        ++inflight[l];
        return true;
    }
    void beat(uint32_t l, uint32_t level) { core.on_read_beat(l, level); }
    void release(uint32_t l) {
        core.on_release(p, l, inflight[l]);
        if (inflight[l]) --inflight[l];
    }
    void finish() {
        core.end_complete(p);
        ++aic_cycle;
    }
};

uint32_t excess(const PcbEnv& e) {
    uint32_t s = 0;
    for (uint32_t l = 0; l < 8; ++l)
        if (e.inflight[l] > e.p.priv) s += e.inflight[l] - e.p.priv;
    return s;
}

void test_pcb_private_and_pool() {
    PcbEnv e;
    for (uint32_t i = 0; i < e.p.priv; ++i) CHECK(e.issue(0));
    CHECK(e.core.pool_used() == 0);
    CHECK(e.issue(0));  // the first borrow
    CHECK(e.core.pool_used() == 1);
    for (uint32_t i = 1; i < e.p.pool; ++i) CHECK(e.issue(0));
    CHECK(e.core.pool_used() == e.p.pool);
    CHECK(!e.issue(0));   // pool full: no more on this link
    CHECK(e.issue(1));    // another link still has its private slots
    CHECK(e.core.pool_used() == excess(e));
    // Releasing a private slot frees nothing in the pool; releasing the borrowed one does.
    const uint32_t before = e.core.pool_used();
    e.release(1);
    CHECK(e.core.pool_used() == before);
    e.release(0);
    CHECK(e.core.pool_used() == before - 1);
    CHECK(e.core.pool_used() == excess(e));
    CHECK(e.core.window_limit(e.p) == e.p.priv + e.p.pool);
}

void test_pcb_hold() {
    PcbEnv e;  // hold=4, hold_div=48, gate=1
    for (uint32_t i = 0; i < e.p.priv; ++i) e.issue(3);
    CHECK(e.issue(3));  // gate open so far: the borrow is allowed
    e.release(3);
    e.beat(3, 0);  // below the gate: no hold loaded
    e.finish();  // end of cycle 0
    CHECK(e.core.hold(3) == 0);
    CHECK(e.core.level(3) == 0);
    e.strobe();
    CHECK(e.issue(3));  // cycle 1 issue runs before the beat, so it still borrows
    e.release(3);
    e.beat(3, 2);  // >= gate, same cycle
    auto lat = e.core.end_complete(e.p);
    CHECK(lat.loads == 1);
    CHECK(lat.busy);
    CHECK(e.core.hold(3) == 4);
    ++e.aic_cycle;  // loaded at the end of cycle 1
    // Strobes are cycles 47, 95, 143, 191 and run before issue, so the 4th strobe opens the gate during
    // cycle 191. Closed for cycles 2..190: 189 cycles.
    uint64_t closed = 0;
    while (true) {
        e.strobe();
        if (e.issue(3)) break;
        ++closed;
        e.finish();
    }
    CHECK(closed == 189);
    CHECK(e.aic_cycle == 191);
    CHECK(e.core.hold(3) == 0);
    e.release(3);
    // A level below the gate must not reload, and must not clear a hold already running.
    e.beat(3, 0);
    e.finish();
    CHECK(e.core.hold(3) == 0);
    e.strobe();
    e.beat(3, 1);
    e.finish();
    CHECK(e.core.hold(3) == 4);
    e.strobe();
    e.beat(3, 0);
    e.finish();
    CHECK(e.core.hold(3) == 4);
}

void test_pcb_level_gate() {
    // hold == 0: the gate is the latched level. A beat in cycle n is latched at the end of n, so issue
    // in cycle n (which already ran) is unaffected and issue in cycle n+1 sees it.
    PcbEnv e;
    e.p.hold = 0;
    for (uint32_t i = 0; i < e.p.priv; ++i) e.issue(2);
    e.strobe();
    CHECK(e.issue(2));  // cycle 0, before the beat: the borrow is still allowed
    e.beat(2, 1);
    e.finish();
    e.release(2);  // back to exactly P, so the next decision is a borrow again
    e.strobe();
    CHECK(!e.issue(2));  // cycle 1: the latched level is visible now
    e.beat(2, 0);
    e.finish();
    e.strobe();
    CHECK(e.issue(2));  // cycle 2: back below the gate
}

void test_pcb_same_cycle_max() {
    PcbEnv e;
    e.beat(0, 0);
    e.beat(0, 3);
    e.beat(0, 1);  // the worst level of the cycle wins
    e.finish();
    CHECK(e.core.level(0) == 3);
    CHECK(e.core.hold(0) == 4);
    e.beat(0, 5);  // CBusy above 3 clamps
    e.finish();
    CHECK(e.core.level(0) == 3);
}

void test_pcb_hold_phase() {
    // Loaded at the end of cycle 40, so the first strobe that counts it is cycle 47 and the fourth is
    // cycle 191. Closed for cycles 41..190: 150 cycles, not a full 4 * 48.
    PcbEnv e;
    for (uint32_t i = 0; i < e.p.priv; ++i) e.issue(0);
    for (uint64_t c = 0; c < 40; ++c) {
        e.strobe();
        e.finish();
    }
    e.strobe();
    e.beat(0, 1);
    e.finish();  // aic_cycle == 41, hold == 4
    uint64_t closed = 0;
    while (true) {
        e.strobe();
        if (e.issue(0)) break;
        ++closed;
        e.finish();
    }
    CHECK(closed == 150);
    CHECK(e.aic_cycle == 191);
    CHECK(e.core.hold(0) == 0);
}

void test_pcb_random() {
    PcbEnv e;
    uint64_t rng = 0x123456789abcdefull;
    auto next = [&]() {
        rng = rng * 0x9e3779b97f4a7c15ull + 1;
        return rng;
    };
    for (int step = 0; step < 20000; ++step) {
        e.strobe();
        const int n_issue = static_cast<int>(next() % 6);
        for (int i = 0; i < n_issue; ++i) {
            const uint32_t l = static_cast<uint32_t>(next() % 8);
            e.issue(l);  // may be refused; the invariant must hold either way
        }
        const int n_rel = static_cast<int>(next() % 6);
        for (int i = 0; i < n_rel; ++i) {
            const uint32_t l = static_cast<uint32_t>(next() % 8);
            if (e.inflight[l]) e.release(l);
        }
        if (next() % 3 == 0) {
            const uint32_t l = static_cast<uint32_t>(next() % 8);
            e.beat(l, static_cast<uint32_t>(next() % 5));
        }
        e.finish();
        CHECK(e.core.pool_used() == excess(e));
        CHECK(e.core.pool_used() <= e.p.pool);
        if (g_fails) return;
    }
}

// Beat accounting (alw_beats): counts and P/S are in beats, a read weighs its beat count.
void test_pcb_beats() {
    PcbParams p;
    p.priv = 96;
    p.pool = 96;
    PcbCore<8> core;
    uint32_t n = 0;
    for (int i = 0; i < 12; ++i) {  // twelve 512 B reads fill P exactly
        CHECK(core.can_issue(p, 0, n, 8));
        core.on_issue(p, 0, n, 8);
        n += 8;
    }
    CHECK(core.pool_used() == 0);
    CHECK(core.can_issue(p, 0, n, 8));
    core.on_issue(p, 0, n, 8);
    n += 8;
    CHECK(core.pool_used() == 8);
    // A read straddling P takes only its part above P from the pool.
    PcbCore<8> c2;
    c2.on_issue(p, 1, 92, 8);
    CHECK(c2.pool_used() == 4);
    c2.on_release(p, 1, 100, 8);
    CHECK(c2.pool_used() == 0);
    // 64 B reads: 96 of them fit in P, the 97th borrows one beat.
    PcbCore<8> c3;
    uint32_t m = 0;
    for (int i = 0; i < 96; ++i) {
        c3.on_issue(p, 2, m, 1);
        ++m;
    }
    CHECK(c3.pool_used() == 0);
    c3.on_issue(p, 2, m, 1);
    CHECK(c3.pool_used() == 1);
    // Pool with 4 beats left: a 512 B read that needs 8 of them is refused, a 64 B one fits.
    PcbCore<8> c4;
    c4.on_issue(p, 3, 96, 92);
    CHECK(c4.pool_used() == 92);
    CHECK(!c4.can_issue(p, 4, 96, 8));
    CHECK(c4.can_issue(p, 4, 96, 1));
    CHECK(c4.can_issue(p, 4, 88, 8));  // still inside P on that link
}

void test_pcb_beats_random() {
    PcbParams p;
    p.priv = 96;
    p.pool = 96;
    p.hold = 0;
    PcbCore<8> core;
    std::vector<uint32_t> held[8];
    uint32_t inflight[8] = {};
    uint64_t rng = 0xfeedfacecafebeefull;
    auto next = [&]() {
        rng = rng * 0x9e3779b97f4a7c15ull + 1;
        return rng >> 17;
    };
    const uint32_t weights[3] = {1, 2, 8};
    for (int step = 0; step < 20000; ++step) {
        for (int i = 0, k = static_cast<int>(next() % 6); i < k; ++i) {
            const uint32_t l = static_cast<uint32_t>(next() % 8);
            const uint32_t w = weights[next() % 3];
            if (!core.can_issue(p, l, inflight[l], w)) continue;
            core.on_issue(p, l, inflight[l], w);
            inflight[l] += w;
            held[l].push_back(w);
        }
        for (int i = 0, k = static_cast<int>(next() % 6); i < k; ++i) {
            const uint32_t l = static_cast<uint32_t>(next() % 8);
            if (held[l].empty()) continue;
            const size_t j = next() % held[l].size();
            const uint32_t w = held[l][j];
            held[l].erase(held[l].begin() + static_cast<long>(j));
            core.on_release(p, l, inflight[l], w);
            inflight[l] -= w;
        }
        uint32_t ex = 0;
        for (uint32_t l = 0; l < 8; ++l) ex += inflight[l] > p.priv ? inflight[l] - p.priv : 0;
        CHECK(core.pool_used() == ex);
        CHECK(core.pool_used() <= p.pool);
        if (g_fails) return;
    }
}

// open() is the borrow gate can_issue applies above P (the write pool reuses it on its own core).
void test_pcb_open() {
    for (uint32_t hold : {0u, 4u}) {
        PcbEnv e;
        e.p.hold = hold;
        for (uint32_t i = 0; i < e.p.priv; ++i) e.issue(5);
        CHECK(e.core.open(e.p, 5));
        e.strobe();
        e.beat(5, 1);
        e.finish();
        e.strobe();
        CHECK(!e.core.open(e.p, 5));
        CHECK(!e.issue(5));
        CHECK(e.core.open(e.p, 6));
        for (int c = 0; c < 400 && !e.core.open(e.p, 5); ++c) {
            if (!hold) e.beat(5, 0);
            e.finish();
            e.strobe();
        }
        CHECK(e.core.open(e.p, 5));
        CHECK(e.issue(5));
    }
}

}  // namespace

int main() {
    test_level_of();
    test_dio_monitor();
    test_coc_monitor();
    test_l15_mark();
    test_l15_confirmed();
    test_l15_timer();
    test_next_window();
    test_cycle_merge();
    test_core_window_registered();
    test_pcb_private_and_pool();
    test_pcb_hold();
    test_pcb_level_gate();
    test_pcb_same_cycle_max();
    test_pcb_hold_phase();
    test_pcb_random();
    test_pcb_beats();
    test_pcb_beats_random();
    test_pcb_open();
    if (g_fails) {
        std::fprintf(stderr, "%d check(s) failed\n", g_fails);
        return 1;
    }
    std::puts("ok");
    return 0;
}

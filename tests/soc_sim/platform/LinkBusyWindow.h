#pragma once
// lbw: link-busy read window. Cycle-level model of the two hardware blocks of srcfc_lbw.
//
//   DioMonitor  one per 3DIO link, top-die side of the Mux. Counts the read data still owed on the
//               link (beats requested by read REQs that went down, minus read DAT beats that came
//               back up) and stamps a 2-bit busy level into the CBusy field of every read DAT flit
//               it forwards into the top ring.
//   CoreWindow  one per AIC core. A read window W[L] and an in-flight count per 3DIO link L. A read
//               to L may issue only while inflight[L] < W[L]. On the last DAT beat of a read, W[L]
//               moves by the busy level that beat carries: 0 grow, 1 hold, 2 cut, 3 cut twice.
//   PcbCore     one per AIC core. srcfc's private window P and shared pool S, but the per-link in-flight
//               counter stays in the existing srcfc hardware and is passed in. A link may borrow from the
//               pool only while the CBusy level of its last read DAT beat is below the gate. No epoch.
//
// The level travels on the existing CHI DAT CBusy field (flit_cbusy, 0..3), so the signal costs no
// new wires: the ring only ever raises CBusy (TCsHighWay / TNetworkInterface), and nothing on the
// top die raises it on the 3DIO -> AIC path with the current port configs.
//
// Timing (as modelled in soc_sim, see TrafficGen::tick and Mux3dio::tick):
//   - Mux clock (2.5 GHz): REQ increments happen when a read REQ enters the top->bottom link FIFO;
//     the level of a DAT flit is computed from the counter at the moment the flit leaves the
//     bottom->top FIFO (after that cycle's REQ increments), then that beat is retired.
//   - AIC clock (1.5 GHz): issue() runs before complete() in a cycle, so a window or level latched by a
//     completion is seen by issue() in the next AIC cycle (registered update). pcb's hold counter counts
//     down on a prescaler strobe at the start of the cycle, before issue().
//
// Nothing here depends on the simulator; the soc_sim integration calls these functions directly.
#include <algorithm>
#include <array>
#include <cstdint>

namespace soc_sim::lbw {

struct Params {
    // AIC side, per (core, link). Windows are in read transactions (512 B each here).
    uint32_t w_init = 12;
    uint32_t w_min = 2;
    uint32_t w_max = 24;
    uint32_t grow = 1;  // level 0 and the window was full: W += grow
    uint32_t cut = 1;   // level 2: W -= cut; level 3: W -= 2 * cut
    // 3DIO side. Thresholds are in read transactions owed on the link; the counter is in 64 B beats
    // and is compared after >> beat_shift (8 beats per 512 B transaction).
    uint32_t t1 = 64;   // >= t1: level 1 (hold)
    uint32_t t2 = 96;   // >= t2: level 2 (cut)
    uint32_t t3 = 160;  // >= t3: level 3 (cut twice)
    uint32_t beat_shift = 3;
    uint32_t cnt_max = 4095;  // 12-bit saturating beat counter
    // 0: the 3DIO overwrites CBusy with its own level. 1..3: a flit that arrives from the bottom die
    // already carrying CBusy (bottom ring-bridge eject failures) is raised to at least this level.
    uint32_t merge_level = 0;
};

// Busy level for a link that owes `owed_beats` beats of read data.
inline uint32_t level_of(const Params& p, uint32_t owed_beats) {
    const uint32_t txns = owed_beats >> p.beat_shift;
    if (txns >= p.t3) return 3;
    if (txns >= p.t2) return 2;
    if (txns >= p.t1) return 1;
    return 0;
}

// New window after a read on this link completed with busy level `level`. `inflight` still counts the
// completing read (it is released after the update), so `inflight >= w` means the window was full.
inline uint32_t next_window(const Params& p, uint32_t w, uint32_t inflight, uint32_t level) {
    uint32_t n = w;
    if (level == 0) {
        if (inflight >= w) n = std::min(p.w_max, w + p.grow);
    } else if (level >= 2) {
        const uint32_t step = level >= 3 ? 2 * p.cut : p.cut;
        n = w > p.w_min + step ? w - step : p.w_min;
    }
    return n;
}

// Per (core, link), per AIC cycle: several reads on one link may finish in the same cycle. The window
// moves once per cycle, by the worst (highest) level among them, against the in-flight count taken
// before this cycle's releases (it still includes reads issued earlier in the same cycle).
struct CycleMerge {
    int32_t lv_max = -1;  // -1: no read finished on this link this cycle
    uint32_t inflight_pre = 0;
    void begin(uint32_t inflight_now) {
        lv_max = -1;
        inflight_pre = inflight_now;
    }
    void note(uint32_t level) { lv_max = std::max<int32_t>(lv_max, static_cast<int32_t>(std::min<uint32_t>(level, 3))); }
    // Window at the end of the cycle (unchanged when nothing finished).
    uint32_t apply(const Params& p, uint32_t w) const {
        return lv_max < 0 ? w : next_window(p, w, inflight_pre, static_cast<uint32_t>(lv_max));
    }
};

class DioMonitor {
 public:
    // A read REQ for `beats` 64 B beats entered the link towards the bottom die.
    void on_read_req(const Params& p, uint32_t beats) {
        cnt_ = std::min<uint32_t>(p.cnt_max, cnt_ + beats);
    }
    // Level to stamp into a read DAT flit leaving the link towards the top ring. `incoming` is the
    // CBusy the flit already carries.
    uint32_t stamp(const Params& p, uint32_t incoming) const {
        uint32_t lv = level_of(p, cnt_);
        if (p.merge_level && incoming) lv = std::max(lv, std::min<uint32_t>(3, p.merge_level));
        return lv;
    }
    // That flit was accepted by the top ring: one beat is no longer owed.
    void on_read_dat() {
        if (cnt_) --cnt_;
    }
    uint32_t owed_beats() const { return cnt_; }

 private:
    uint32_t cnt_ = 0;
};

template <uint32_t kLinks = 8>
class CoreWindow {
 public:
    void reset(const Params& p) {
        const uint32_t w0 = std::clamp(p.w_init, p.w_min, p.w_max);
        w_.fill(w0);
        inflight_.fill(0);
    }
    // One AIC cycle: issue() first (sees the windows registered at the end of the previous cycle),
    // then begin_complete(), on_last_beat() for every read that finished, end_complete().
    bool can_issue(uint32_t link) const { return inflight_[link] < w_[link]; }
    void on_issue(uint32_t link) { ++inflight_[link]; }
    void begin_complete() {
        for (uint32_t l = 0; l < kLinks; ++l) m_[l].begin(inflight_[l]);
    }
    // Last DAT beat of a read on `link`, carrying CBusy `level`.
    void on_last_beat(uint32_t link, uint32_t level) {
        m_[link].note(level);
        if (inflight_[link]) --inflight_[link];
    }
    void end_complete(const Params& p) {
        for (uint32_t l = 0; l < kLinks; ++l) w_[l] = m_[l].apply(p, w_[l]);
    }
    uint32_t window(uint32_t link) const { return w_[link]; }
    uint32_t inflight(uint32_t link) const { return inflight_[link]; }

 private:
    std::array<uint32_t, kLinks> w_{};
    std::array<uint32_t, kLinks> inflight_{};
    std::array<CycleMerge, kLinks> m_{};
};

// pcb parameters. priv = P (private in-flight reads per link), pool = S (shared borrow slots per core).
// A link may go above P only by borrowing, and only while its gate is open: hold == 0 when hold > 0,
// otherwise the latched level is below gate. hold > 0 arms the hold counter (see PcbCore).
struct PcbParams {
    uint32_t priv = 12;
    uint32_t pool = 12;
    uint32_t gate = 1;      // borrow blocked once the latched level reaches this (1..3)
    uint32_t hold = 4;      // 0: gate on the latched level; >0: a busy beat loads hold[L] = hold
    uint32_t hold_div = 48; // hold[L] counts down once per this many AIC cycles (48 @ 1.5 GHz = 32 ns)
};

// One prescaler per core in hardware. The simulator has a single AIC time base, so every core is strobed
// from the same aic_cycle: strobe when aic_cycle % hold_div == hold_div - 1, taken before issue().
struct Prescaler {
    static bool strobe(const PcbParams& p, uint64_t aic_cycle) {
        return p.hold && p.hold_div && aic_cycle % p.hold_div == p.hold_div - 1;
    }
};

// Per-core pcb state. Does not own the per-link in-flight counter: every method that needs it takes the
// current value (the count before this call's own increment or decrement).
//
// Bit widths: level is the 2-bit CBusy field; cb_new uses -1 as "no beat this cycle"; hold is 8 bits
// (hold above 255 saturates). pool_used is the sum over links of max(0, inflight - P).
//
// One AIC cycle, in order: strobe() (sees hold registered last cycle), then can_issue()/on_issue() for
// every read issued, then on_read_beat() for every read DAT beat and on_release() for every read that
// finished, then end_complete(). A level latched by end_complete() is visible to the next cycle's issue.
struct PcbLatch {
    uint32_t loads = 0;  // links whose hold counter a busy beat reloaded
    bool busy = false;   // a beat this cycle latched a level >= gate
};

template <uint32_t kLinks = 8>
class PcbCore {
 public:
    PcbCore() { cb_new_.fill(-1); }
    // A read weighing w units (1 read, or its beats under beat accounting) fits if it stays within P,
    // or if the part above P fits in the pool and the link's gate is open.
    bool can_issue(const PcbParams& p, uint32_t link, uint32_t inflight, uint32_t w = 1) const {
        const uint32_t take = excess(p, inflight + w) - excess(p, inflight);
        return inflight + w <= p.priv || (pool_used_ + take <= p.pool && open(p, link));
    }
    // Borrow gate of `link`: no busy hold pending (hold mode) or last latched level below gate.
    bool open(const PcbParams& p, uint32_t link) const {
        return p.hold ? hold_[link] == 0 : cb_lv_[link] < p.gate;
    }
    // Lookahead cap: P + S. The 4-entry lookahead only needs a nonzero ceiling; admission is can_issue.
    uint32_t window_limit(const PcbParams& p) const { return p.priv + p.pool; }
    // A read was issued on `link`. `inflight_before` is the count before it was incremented. With
    // beat accounting the counts are in beats and the read weighs `w` beats; it takes the part of
    // [inflight_before, inflight_before + w) that lies above P from the pool.
    void on_issue(const PcbParams& p, uint32_t /*link*/, uint32_t inflight_before, uint32_t w = 1) {
        pool_used_ += excess(p, inflight_before + w) - excess(p, inflight_before);
    }
    // A read on `link` released its slot. `inflight_before` still counts it.
    void on_release(const PcbParams& p, uint32_t /*link*/, uint32_t inflight_before, uint32_t w = 1) {
        const uint32_t after = inflight_before > w ? inflight_before - w : 0;
        const uint32_t d = excess(p, inflight_before) - excess(p, after);
        pool_used_ = pool_used_ > d ? pool_used_ - d : 0;
    }
    static uint32_t excess(const PcbParams& p, uint32_t n) { return n > p.priv ? n - p.priv : 0; }
    // One read DAT beat on `link` carrying CBusy `level`. Same-cycle beats keep the worst level.
    void on_read_beat(uint32_t link, uint32_t level) {
        const int8_t lv = static_cast<int8_t>(std::min<uint32_t>(level, 3));
        if (lv > cb_new_[link]) cb_new_[link] = lv;
    }
    // End of the cycle: latch this cycle's levels.
    PcbLatch end_complete(const PcbParams& p) {
        PcbLatch r;
        for (uint32_t l = 0; l < kLinks; ++l) {
            if (cb_new_[l] < 0) continue;
            cb_lv_[l] = static_cast<uint8_t>(cb_new_[l]);
            if (cb_lv_[l] >= p.gate) {
                r.busy = true;
                if (p.hold) {
                    hold_[l] = static_cast<uint8_t>(std::min<uint32_t>(p.hold, 255));
                    ++r.loads;
                }
            }
            cb_new_[l] = -1;
        }
        return r;
    }
    // Start of the cycle, before issue: count hold down on the prescaler strobe. Returns how many links
    // still have the gate closed afterwards.
    uint32_t strobe(const PcbParams& p, bool fire) {
        (void)p;  // the loaded count is already in hold_; p only documents the prescaler that fired
        uint32_t closed = 0;
        for (uint32_t l = 0; l < kLinks; ++l) {
            if (fire && hold_[l]) --hold_[l];
            if (hold_[l]) ++closed;
        }
        return closed;
    }
    uint32_t pool_used() const { return pool_used_; }
    uint32_t level(uint32_t link) const { return cb_lv_[link]; }
    uint32_t hold(uint32_t link) const { return hold_[link]; }

 private:
    uint32_t pool_used_ = 0;
    std::array<uint8_t, kLinks> cb_lv_{};
    std::array<int8_t, kLinks> cb_new_{};
    std::array<uint8_t, kLinks> hold_{};
};

// AIC side of the L1.5 class: one bit per link group holding the COC's L1.5-hit mark of the last read DAT
// seen on that group. The AIC cannot tell at issue whether a read will hit the COC, so a new read on the
// group is classed by the COC's verdict on the group's previous read.
template <uint32_t kLinks = 8>
class L15Mark {
 public:
    // A read DAT beat on `link` arrived, marked (`coc_hit`) or not. Returns true if the bit changed.
    bool on_read_dat(uint32_t link, bool coc_hit) {
        if (link >= kLinks) return false;
        if (coc_hit) confirmed_[link] = true;
        if (bit_[link] == coc_hit) return false;
        bit_[link] = coc_hit;
        if (!coc_hit) confirmed_[link] = false;
        return true;
    }
    bool is_l15(uint32_t link) const { return link < kLinks && bit_[link]; }
    // A COC-marked read DAT has arrived on the group and the bit has not gone back to 3DIO since.
    bool confirmed(uint32_t link) const { return link < kLinks && confirmed_[link]; }
    // Reset value of every group's bit (nothing is confirmed after a reset).
    void reset(bool l15) {
        bit_.fill(l15);
        confirmed_.fill(false);
    }

    // Optional per-group stale-mark timer: armed when a read goes out on an L1.5-classed group, disarmed by
    // any read DAT on the group; if it expires first, an L1.5 bit falls back to 3DIO.
    bool armed(uint32_t link) const { return link < kLinks && armed_[link]; }
    // Arms only if not already armed (the original deadline stands). Returns true if it armed.
    bool arm(uint32_t link, uint64_t deadline) {
        if (link >= kLinks || armed_[link]) return false;
        armed_[link] = true;
        deadline_[link] = deadline;
        return true;
    }
    void disarm(uint32_t link) {
        if (link < kLinks) armed_[link] = false;
    }
    // If `link` is armed and now >= deadline: disarm it and clear an L1.5 bit to 3DIO.
    // Returns true if a bit was cleared (the mark flipped L1.5 -> 3DIO).
    bool expire(uint32_t link, uint64_t now) {
        if (link >= kLinks || !armed_[link] || now < deadline_[link]) return false;
        armed_[link] = false;
        if (!bit_[link]) return false;
        bit_[link] = false;
        confirmed_[link] = false;
        return true;
    }

 private:
    std::array<bool, kLinks> bit_{};
    std::array<bool, kLinks> confirmed_{};
    std::array<bool, kLinks> armed_{};
    std::array<uint64_t, kLinks> deadline_{};
};

} // namespace soc_sim::lbw

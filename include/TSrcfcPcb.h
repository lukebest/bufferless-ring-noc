#pragma once
// srcfc_pcb: read-side source flow control.
//
//   DioMonitor  one per 3DIO link, top-die side of the bridge. Counts the read data still owed on
//               the link (beats requested by read REQs going down, minus read DAT beats coming up)
//               and stamps a 2-bit busy level into the CBusy field of every read DAT flit leaving
//               for the top ring.
//   PcbCore     one per AIC port. A private in-flight window P per link plus one shared pool S per
//               port. A link may exceed P only by borrowing, and only while its gate is open.
// The per-link in-flight counter is not owned here: it belongs to the bridge and is passed in.
// Nothing here depends on the simulator.
//
// The level travels on the existing CHI DAT CBusy field (flit_cbusy, 0..3), so the signal costs no
// new wire: the ring only ever raises CBusy (TCsHighWay / TNetworkInterface), and nothing on the
// 3DIO -> AIC path raises it with the shipped port configs (ejectCbusyEn / bufCbusyEn false).
//
// Timing: the strobe runs at the start of an AIC cycle, before any read is issued; end_complete()
// runs at the end of the cycle, so a level latched there is visible to the next cycle's issue.
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdlib>

namespace totem_v2_chi_ring {
namespace srcfc_pcb {

inline constexpr uint32_t kCbusySrcDio = 2;  // flit_cbusy_src value; the compat enum lives under tests/

struct RunParams {
    bool enabled = false;
    uint32_t priv = 6;        // private in-flight reads per link, per AIC port
    uint32_t pool = 6;        // shared borrow slots per AIC port
    uint32_t gate = 1;        // borrow blocked once the latched level reaches this
    uint32_t hold = 4;        // a busy beat loads hold[L] = hold; 0 disables the hold (gate on level)
    uint32_t hold_div = 48;   // hold[L] counts down once per this many AIC cycles
    uint32_t t1 = 40;         // >= t1 read transactions owed: level 1
    uint32_t t2 = 64;         // >= t2: level 2
    uint32_t t3 = 128;        // >= t3: level 3
    uint32_t read_beats = 8;  // 64 B beats of one read, used when flit_paid is not a beat count
    // Fixed widths: not configurable.
    uint32_t beat_shift = 3;  // 8 beats per 512 B read
    uint32_t cnt_max = 4095;  // 12-bit saturating beat counter
    static RunParams from_env();
};

// Busy level for a link that owes `owed_beats` beats of read data.
inline uint32_t level_of(const RunParams& p, uint32_t owed_beats) {
    const uint32_t txns = owed_beats >> p.beat_shift;
    if (txns >= p.t3) return 3;
    if (txns >= p.t2) return 2;
    if (txns >= p.t1) return 1;
    return 0;
}

class DioMonitor {
   public:
    // A read REQ for `beats` 64 B beats was accepted towards the bottom die.
    void on_read_req(const RunParams& p, uint32_t beats) { cnt_ = std::min<uint32_t>(p.cnt_max, cnt_ + beats); }
    // Level to stamp into a read DAT flit leaving for the top ring.
    uint32_t level(const RunParams& p) const { return level_of(p, cnt_); }
    // That DAT beat was accepted by the top ring: one beat is no longer owed.
    void on_read_dat() {
        if (cnt_) --cnt_;
    }
    uint32_t owed_beats() const { return cnt_; }

   private:
    uint32_t cnt_ = 0;
};

// One prescaler per port. `aic_cycle` is the port's own cycle counter, incremented after the strobe
// is consumed, so the strobe fires on cycles where aic_cycle % hold_div == hold_div - 1.
class Prescaler {
   public:
    static bool strobe(const RunParams& p, uint64_t aic_cycle) { return p.hold && p.hold_div && aic_cycle % p.hold_div == p.hold_div - 1; }
};

struct PcbLatch {
    uint32_t loads = 0;  // links whose hold a busy beat reloaded this cycle
    bool busy = false;   // some beat this cycle latched a level >= gate
};

template <uint32_t kLinks = 8>
class PcbCore {
   public:
    PcbCore() { cb_new_.fill(-1); }
    void reset() { *this = PcbCore(); }
    void set_params(const RunParams& p) { params_ = p; }
    const RunParams& params() const { return params_; }
    // Private slot, or a borrow while the pool has room and the link's gate is open.
    bool can_issue(uint32_t link, uint32_t inflight) const {
        const bool open = params_.hold ? hold_[link] == 0 : cb_lv_[link] < params_.gate;
        return inflight < params_.priv || (pool_used_ < params_.pool && open);
    }
    // Ceiling for a lookahead/scan window. Admission is can_issue, not this value.
    uint32_t window_limit() const { return params_.priv + params_.pool; }
    // A read was issued on `link`; `inflight_before` is the count before it is incremented.
    void on_issue(uint32_t /*link*/, uint32_t inflight_before) {
        if (inflight_before >= params_.priv) ++pool_used_;
    }
    // A read on `link` released its slot; `inflight_before` still counts it.
    void on_release(uint32_t /*link*/, uint32_t inflight_before) {
        if (inflight_before > params_.priv && pool_used_) --pool_used_;
    }
    // One read DAT beat on `link` carrying CBusy `level`. Same-cycle beats keep the worst level.
    void on_read_beat(uint32_t link, uint32_t level) {
        const int8_t lv = static_cast<int8_t>(std::min<uint32_t>(level, 3));
        if (lv > cb_new_[link]) cb_new_[link] = lv;
    }
    // End of the cycle: latch this cycle's levels (visible to the next cycle's issue).
    PcbLatch end_complete() {
        PcbLatch r;
        for (uint32_t l = 0; l < kLinks; ++l) {
            if (cb_new_[l] < 0) continue;
            cb_lv_[l] = static_cast<uint8_t>(cb_new_[l]);
            if (cb_lv_[l] >= params_.gate) {
                r.busy = true;
                if (params_.hold) {
                    hold_[l] = static_cast<uint8_t>(std::min<uint32_t>(params_.hold, 255));
                    ++r.loads;
                }
            }
            cb_new_[l] = -1;
        }
        return r;
    }
    // Start of the cycle, before issue: count hold down on the strobe. Returns links still gated.
    uint32_t strobe(bool fire) {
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
    RunParams params_{};
    uint32_t pool_used_ = 0;
    std::array<uint8_t, kLinks> cb_lv_{};
    std::array<int8_t, kLinks> cb_new_{};
    std::array<uint8_t, kLinks> hold_{};
};

inline RunParams RunParams::from_env() {
    auto env_u32 = [](const char* name, uint32_t dflt) {
        const char* v = std::getenv(name);
        if (v == nullptr || *v == '\0') return dflt;
        char* end = nullptr;
        const unsigned long n = std::strtoul(v, &end, 10);
        if (end == v) return dflt;
        return static_cast<uint32_t>(n);
    };
    RunParams p;
    p.enabled = env_u32("SRCFC_PCB_EN", 0) != 0;
    p.priv = env_u32("SRCFC_PCB_PRIV", p.priv);
    p.pool = env_u32("SRCFC_PCB_POOL", p.pool);
    p.gate = env_u32("SRCFC_PCB_GATE", p.gate);
    p.hold = env_u32("SRCFC_PCB_HOLD", p.hold);
    p.hold_div = env_u32("SRCFC_PCB_HOLD_DIV", p.hold_div);
    p.t1 = env_u32("SRCFC_PCB_T1", p.t1);
    p.t2 = env_u32("SRCFC_PCB_T2", p.t2);
    p.t3 = env_u32("SRCFC_PCB_T3", p.t3);
    p.read_beats = env_u32("SRCFC_PCB_BEATS", p.read_beats);
    return p;
}

}  // namespace srcfc_pcb
}  // namespace totem_v2_chi_ring

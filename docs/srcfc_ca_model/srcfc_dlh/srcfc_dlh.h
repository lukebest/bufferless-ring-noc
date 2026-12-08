#pragma once
// srcfc_dlh: Dual-Loop Decoupled + Read/Write Split Rate-Window Hybrid Flow Control.
//
// Four-layer architecture for 3D-stacked CHI (snoopless) Bufferless Ring NoC with 3DIO bottleneck:
//   Layer 1 (Fast Inner Loop):
//     - DioBridgeCtrl: Feedforward Read-DAT EWMA estimator + RX/TX DAT FIFO levels -> 4-bit
//       top-die sideband (SB_RD[1:0], SB_WR[1:0]) via pipeline delay line.
//     - RnHybridCtrl: Per-link independent RD and WR AIMD token buckets (pure Q8.8 fixed-point).
//   Layer 2 (Slow Outer Loop):
//     - MemCbusyTracker + DioBridgeCtrl: 3-bit CHI CBusy[2:0] (bits[1:0] level, bit[2] multi-RN).
//     - RnHybridCtrl: 4-domain isolated adaptive windows (L2_RD, HBM_RD, L2_WR, HBM_WR).
//   Layer 3 (Write DBID Pacing Valve):
//     - DbidPacingValve: gates DBIDResp/CompDBIDResp forwarding at 3DIO Bridge based on
//       pending_dbid_beats + tx_dat_occ vs tx_dat_safe_limit_beats, with round-robin RN fairness.
//   Layer 4 (Safety Floor):
//     - CHI RetryAck/PCrdGrant window refund & AllowRetry=0 bypass.
//     - HirdRingGuard: HiRD Injection Guarantee (1-bit per-direction starvation throttle).
//     - TransferSlotReservation: HiRD Transfer Guarantee (1-slot reservation at bridge/NI).
//
// Zero simulator dependencies. Pure C++17 integer / Q8.8 fixed-point arithmetic.

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdlib>
#include <deque>
#include <unordered_map>

namespace srcfc_dlh {

// ============================================================================
// Constants & Bitwise Helpers
// ============================================================================
inline constexpr uint32_t kRateShift = 8;
inline constexpr uint32_t kRateOne = 1u << kRateShift;  // 256 = 1.0 beat/cycle in Q8.8
inline constexpr uint32_t kMaxSidebandDelay = 16;

// Pack 2-bit congestion level (0..3) and 1-bit multi-RN flag into CHI CBusy[2:0].
inline uint8_t cbusy_pack(uint8_t lvl2, bool multi_rn) {
    return static_cast<uint8_t>((lvl2 & 0x3u) | (multi_rn ? 0x4u : 0x0u));
}

inline uint8_t cbusy_level(uint32_t cb) {
    return static_cast<uint8_t>(cb & 0x3u);
}

inline bool cbusy_multi(uint32_t cb) {
    return ((cb >> 2) & 0x1u) != 0;
}

// Fuse backend memory CBusy[2:0] with 3DIO bridge level & multi-RN flag.
inline uint32_t cbusy_fuse(uint32_t cb_mem, uint8_t dio_lvl, bool dio_multi) {
    const uint8_t lv = std::max<uint8_t>(cbusy_level(cb_mem), static_cast<uint8_t>(dio_lvl & 0x3u));
    const bool multi = cbusy_multi(cb_mem) || dio_multi;
    return static_cast<uint32_t>(cbusy_pack(lv, multi));
}

// Safe Ring NoC CBusy merge: compares ring_lvl against bits[1:0] ONLY and preserves bit[2] (multi-RN).
inline uint32_t cbusy_ring_merge(uint32_t cur_flit_cbusy, uint32_t ring_lvl) {
    const uint8_t cur_lv = cbusy_level(cur_flit_cbusy);
    const uint8_t r_lv = static_cast<uint8_t>(std::min<uint32_t>(ring_lvl, 3u));
    const uint8_t merged_lv = std::max(cur_lv, r_lv);
    return static_cast<uint32_t>(cbusy_pack(merged_lv, cbusy_multi(cur_flit_cbusy)));
}

// Convert queue occupancy to 2-bit level: <25% -> 0, [25%,50%) -> 1, [50%,75%) -> 2, >=75% -> 3.
inline uint8_t queue_occ_to_level(uint32_t occ, uint32_t cap) {
    if (cap == 0) return 0;
    const uint64_t o4 = uint64_t(occ) * 4ull;
    if (o4 >= uint64_t(cap) * 3ull) return 3;
    if (o4 >= uint64_t(cap) * 2ull) return 2;
    if (o4 >= uint64_t(cap) * 1ull) return 1;
    return 0;
}

inline uint32_t bytes_to_beats(uint32_t bytes, uint32_t flit_bytes = 64) {
    if (flit_bytes == 0) flit_bytes = 64;
    const uint32_t b = (bytes + flit_bytes - 1u) / flit_bytes;
    return b == 0 ? 1u : b;
}

// ============================================================================
// Configuration Parameters
// ============================================================================
enum class DomainMode : uint8_t {
    AddrDecode = 0,       // Decode L2 vs HBM directly from address/home-target
    FeedbackPredict = 1,  // Transparent L2 cache: predict per-link via returning DAT/RSP hint
};

enum class Domain : uint8_t {
    L2_RD = 0,
    HBM_RD = 1,
    L2_WR = 2,
    HBM_WR = 3,
    Count = 4,
};

struct Params {
    // Master and per-layer enables
    bool enabled = false;           // Master switch; false => bit-exact bypass
    bool inner_loop_en = true;      // Layer 1: EWMA feedforward + sideband + token buckets
    bool outer_loop_en = true;      // Layer 2: CBusy[2:0] + 4-domain adaptive windows
    bool dbid_pacing_en = true;     // Layer 3: Bridge DBIDResp gating valve
    bool hird_inject_en = true;     // Layer 4a: HiRD injection starvation guard
    bool hird_transfer_en = true;   // Layer 4b: HiRD transfer bounce slot reservation
    bool retry_valve_en = true;     // Layer 4c: RetryAck window refund & AllowRetry=0 bypass

    // Geometry / granularity
    uint32_t flit_bytes = 64;
    uint32_t max_req_beats = 8;

    // Layer 1: Fast Inner Loop (3DIO Bridge + Sideband + AIMD Token Bucket)
    uint32_t ewma_shift = 4;                  // 2^4 = 16-cycle EWMA time constant
    uint32_t link_bw_beats_per_cyc_q8 = 512;  // Q8.8: 512 = 2.0 beats/cyc (DV200 128B/cyc @2.5GHz); 256 = 1.0 beat/cyc
    uint32_t ff_healthy_pct = 50;             // EWMA >= 50% BW -> ff_lvl >= 1
    uint32_t ff_warn_pct = 95;                // EWMA >= 95% BW -> ff_lvl >= 2
    uint32_t ff_crit_pct = 110;               // EWMA >= 110% BW -> ff_lvl == 3
    uint32_t sideband_delay_cycles = 4;       // Top-die sideband broadcast latency (cycles, <= 16)

    uint32_t bucket_cap_beats = 16;           // Must be >= max_req_beats
    uint32_t rate_init_q8 = 512;              // Initial refill rate (Q8.8)
    uint32_t rate_max_q8 = 512;               // Max refill rate (Q8.8)
    uint32_t rate_min_q8 = 16;                // Min refill rate floor (16 = 1/16 beat/cycle)
    uint32_t aimd_interval = 4;               // Cycles between AIMD rate updates
    uint32_t add_fast_q8 = 32;                // SB == 0: +0.125 beat/cyc per aimd_interval
    uint32_t add_slow_q8 = 4;                 // SB == 1: +1/64 beat/cyc per aimd_interval
    uint32_t mul_mild_shift = 3;              // SB == 2: rate -= (rate >> 3) -> x7/8
    uint32_t mul_hard_shift = 2;              // SB == 3: rate -= (rate >> 2) -> x3/4

    // Layer 2: Slow Outer Loop (CBusy[2:0] + 4-Domain Adaptive Windows in 64B beats)
    DomainMode domain_mode = DomainMode::AddrDecode;
    bool predict_reset_hbm = false;           // Initial predictor state if FeedbackPredict is used
    std::array<uint32_t, 4> win_min = {16, 16, 16, 16};     // {L2_RD, HBM_RD, L2_WR, HBM_WR}
    std::array<uint32_t, 4> win_init = {32, 64, 32, 64};    // Initial windows (beats)
    std::array<uint32_t, 4> win_max = {64, 192, 64, 192};   // Max windows (beats)
    uint32_t cbusy_sample_window = 16;        // Completed txns per domain before adjusting window
    uint32_t shrink_pct = 25;                 // >=25% (lv3 && multi_rn) -> shrink
    uint32_t hold_pct = 50;                   // >=50% lv2 (or >=25% lv3+lv2) -> hold
    uint32_t grow_pct = 50;                   // >=50% (lv0 || lv1) -> grow
    uint32_t win_step_up = 4;                 // Linear grow step (beats)
    uint32_t win_step_down_min = 4;           // Minimum shrink step (beats)
    uint32_t win_shrink_shift = 2;            // Shrink by max(win_step_down_min, win >> 2)
    uint32_t multi_rn_window_cycles = 32;     // Window for detecting >=2 active RNs

    // Layer 3: Write DBID Pacing Valve
    uint32_t dbid_q_cap = 32;                 // Max queued DBIDResp/CompDBIDResp entries per bridge
    uint32_t tx_dat_safe_limit_beats = 16;    // pending_dbid_beats + tx_dat_occ + req_beats <= limit
    uint32_t default_wr_beats = 4;            // Fallback beats if write REQ beat record missing

    // Layer 4: HiRD Anti-Starvation
    uint32_t hird_inject_th = 64;             // Cycles of failed injection before global throttle
    uint32_t hird_transfer_th = 4;            // Bridge eject failures before reserving 1 slot

    void sanitize() {
        if (flit_bytes == 0) flit_bytes = 64;
        if (max_req_beats == 0) max_req_beats = 1;
        if (ewma_shift > 10) ewma_shift = 10;
        if (sideband_delay_cycles > kMaxSidebandDelay) sideband_delay_cycles = kMaxSidebandDelay;
        if (bucket_cap_beats < max_req_beats) bucket_cap_beats = max_req_beats;
        if (rate_min_q8 == 0) rate_min_q8 = 1;
        if (rate_max_q8 < rate_min_q8) rate_max_q8 = rate_min_q8;
        if (rate_init_q8 < rate_min_q8) rate_init_q8 = rate_min_q8;
        if (rate_init_q8 > rate_max_q8) rate_init_q8 = rate_max_q8;
        if (aimd_interval == 0) aimd_interval = 1;
        if (cbusy_sample_window == 0) cbusy_sample_window = 1;
        if (multi_rn_window_cycles == 0) multi_rn_window_cycles = 1;
        if (dbid_q_cap == 0) dbid_q_cap = 1;
        if (tx_dat_safe_limit_beats < max_req_beats) tx_dat_safe_limit_beats = max_req_beats;
        if (default_wr_beats == 0) default_wr_beats = 1;
        if (hird_inject_th == 0) hird_inject_th = 1;
        if (hird_transfer_th == 0) hird_transfer_th = 1;
        for (uint32_t i = 0; i < 4; ++i) {
            if (win_min[i] < max_req_beats) win_min[i] = max_req_beats;
            if (win_max[i] < win_min[i]) win_max[i] = win_min[i];
            if (win_init[i] < win_min[i]) win_init[i] = win_min[i];
            if (win_init[i] > win_max[i]) win_init[i] = win_max[i];
        }
    }

    static Params from_env() {
        auto env_u32 = [](const char* name, uint32_t dflt) {
            const char* v = std::getenv(name);
            if (v == nullptr || *v == '\0') return dflt;
            char* end = nullptr;
            const unsigned long n = std::strtoul(v, &end, 10);
            if (end == v) return dflt;
            return static_cast<uint32_t>(n);
        };
        Params p;
        p.enabled = env_u32("SRCFC_DLH_EN", 0) != 0;
        p.inner_loop_en = env_u32("SRCFC_DLH_INNER_EN", 1) != 0;
        p.outer_loop_en = env_u32("SRCFC_DLH_OUTER_EN", 1) != 0;
        p.dbid_pacing_en = env_u32("SRCFC_DLH_DBID_EN", 1) != 0;
        p.hird_inject_en = env_u32("SRCFC_DLH_HIRD_INJ_EN", 1) != 0;
        p.hird_transfer_en = env_u32("SRCFC_DLH_HIRD_XFER_EN", 1) != 0;
        p.retry_valve_en = env_u32("SRCFC_DLH_RETRY_EN", 1) != 0;
        p.max_req_beats = env_u32("SRCFC_DLH_MAX_BEATS", p.max_req_beats);
        p.ewma_shift = env_u32("SRCFC_DLH_EWMA_SHIFT", p.ewma_shift);
        p.link_bw_beats_per_cyc_q8 = env_u32("SRCFC_DLH_LINK_BW_Q8", p.link_bw_beats_per_cyc_q8);
        p.ff_healthy_pct = env_u32("SRCFC_DLH_FF_HEALTHY_PCT", p.ff_healthy_pct);
        p.ff_warn_pct = env_u32("SRCFC_DLH_FF_WARN_PCT", p.ff_warn_pct);
        p.ff_crit_pct = env_u32("SRCFC_DLH_FF_CRIT_PCT", p.ff_crit_pct);
        p.sideband_delay_cycles = env_u32("SRCFC_DLH_SB_DELAY", p.sideband_delay_cycles);
        p.bucket_cap_beats = env_u32("SRCFC_DLH_BUCKET_CAP", p.bucket_cap_beats);
        p.rate_init_q8 = env_u32("SRCFC_DLH_RATE_INIT_Q8", p.rate_init_q8);
        p.rate_max_q8 = env_u32("SRCFC_DLH_RATE_MAX_Q8", p.rate_max_q8);
        p.rate_min_q8 = env_u32("SRCFC_DLH_RATE_MIN_Q8", p.rate_min_q8);
        p.aimd_interval = env_u32("SRCFC_DLH_AIMD_INTV", p.aimd_interval);
        p.domain_mode = env_u32("SRCFC_DLH_DOMAIN_MODE", 0) == 0 ? DomainMode::AddrDecode : DomainMode::FeedbackPredict;
        p.win_init[0] = env_u32("SRCFC_DLH_L2_RD_INIT", p.win_init[0]);
        p.win_max[0] = env_u32("SRCFC_DLH_L2_RD_MAX", p.win_max[0]);
        p.win_init[1] = env_u32("SRCFC_DLH_HBM_RD_INIT", p.win_init[1]);
        p.win_max[1] = env_u32("SRCFC_DLH_HBM_RD_MAX", p.win_max[1]);
        p.win_init[2] = env_u32("SRCFC_DLH_L2_WR_INIT", p.win_init[2]);
        p.win_max[2] = env_u32("SRCFC_DLH_L2_WR_MAX", p.win_max[2]);
        p.win_init[3] = env_u32("SRCFC_DLH_HBM_WR_INIT", p.win_init[3]);
        p.win_max[3] = env_u32("SRCFC_DLH_HBM_WR_MAX", p.win_max[3]);
        p.cbusy_sample_window = env_u32("SRCFC_DLH_CBUSY_WIN", p.cbusy_sample_window);
        p.tx_dat_safe_limit_beats = env_u32("SRCFC_DLH_TX_DAT_LIMIT", p.tx_dat_safe_limit_beats);
        p.hird_inject_th = env_u32("SRCFC_DLH_HIRD_INJ_TH", p.hird_inject_th);
        p.hird_transfer_th = env_u32("SRCFC_DLH_HIRD_XFER_TH", p.hird_transfer_th);
        p.sanitize();
        return p;
    }
};

// ============================================================================
// Zero-Allocation 256-Bit Active-RN Tracker (for CBusy[2] multi-RN detection)
// ============================================================================
class MultiRnTracker {
   public:
    void reset() {
        cur_.fill(0);
        prev_.fill(0);
        cyc_ = 0;
    }

    void record(uint32_t src_rn_id) {
        const uint32_t idx = src_rn_id & 0xFFu;
        cur_[idx >> 6] |= (uint64_t(1) << (idx & 63u));
    }

    void tick(uint32_t window_cycles) {
        if (window_cycles == 0) window_cycles = 1;
        ++cyc_;
        if (cyc_ >= window_cycles) {
            prev_ = cur_;
            cur_.fill(0);
            cyc_ = 0;
        }
    }

    bool is_multi_rn() const {
        uint32_t cnt = 0;
        for (size_t i = 0; i < 4; ++i) {
            uint64_t u = cur_[i] | prev_[i];
            while (u != 0) {
                u &= (u - 1);
                ++cnt;
                if (cnt >= 2) return true;
            }
        }
        return false;
    }

   private:
    std::array<uint64_t, 4> cur_{};
    std::array<uint64_t, 4> prev_{};
    uint32_t cyc_ = 0;
};

// ============================================================================
// Layer 3: Write DBIDResp Pacing Valve (at 3DIO Bridge Bot->Top RSP path)
// ============================================================================
class DbidPacingValve {
   public:
    struct Entry {
        uint32_t tgt_rn = 0;
        uint32_t dbid = 0;
        uint32_t beats = 4;
        uint64_t payload_id = 0;
    };

    void reset() {
        q_.clear();
        pending_beats_ = 0;
        rr_cursor_ = 0;
        grants_ = 0;
        stalls_ = 0;
        drops_or_overflows_ = 0;
    }

    bool full(const Params& p) const { return q_.size() >= p.dbid_q_cap; }
    bool empty() const { return q_.empty(); }
    uint32_t queued_count() const { return static_cast<uint32_t>(q_.size()); }
    uint32_t pending_beats() const { return pending_beats_; }
    uint64_t grants() const { return grants_; }
    uint64_t stalls() const { return stalls_; }
    uint64_t overflows() const { return drops_or_overflows_; }

    bool enqueue(const Params& p, uint32_t tgt_rn, uint32_t dbid, uint32_t beats, uint64_t payload_id) {
        if (q_.size() >= p.dbid_q_cap) {
            ++drops_or_overflows_;
            return false;
        }
        Entry e;
        e.tgt_rn = tgt_rn;
        e.dbid = dbid;
        e.beats = beats ? beats : p.default_wr_beats;
        e.payload_id = payload_id;
        q_.push_back(e);
        return true;
    }

    // Attempt to release one DBIDResp/CompDBIDResp fairly across target RNs.
    // Guarantees anti-deadlock forward progress whenever pending_beats_ == 0 && tx_dat_occ == 0.
    bool try_pop_grant(const Params& p, uint32_t tx_dat_occ, uint64_t& out_payload_id) {
        if (q_.empty()) return false;

        if (!p.enabled || !p.dbid_pacing_en) {
            const Entry e = q_.front();
            q_.pop_front();
            out_payload_id = e.payload_id;
            return true;
        }

        const uint32_t n = static_cast<uint32_t>(q_.size());
        size_t chosen_idx = n;  // sentinel = none eligible

        // Round-robin scan by target RN starting from entry >= rr_cursor_
        uint32_t best_dist = UINT32_MAX;
        for (size_t i = 0; i < n; ++i) {
            const Entry& e = q_[i];
            const bool fit = (pending_beats_ + tx_dat_occ + e.beats <= p.tx_dat_safe_limit_beats) ||
                             (pending_beats_ == 0 && tx_dat_occ == 0);
            if (!fit) continue;
            const uint32_t rn_key = e.tgt_rn;
            const uint32_t dist = rn_key >= rr_cursor_ ? (rn_key - rr_cursor_) : (0x10000u + rn_key - rr_cursor_);
            if (dist < best_dist) {
                best_dist = dist;
                chosen_idx = i;
            }
        }

        if (chosen_idx == n) {
            ++stalls_;
            return false;
        }

        const Entry e = q_[chosen_idx];
        q_.erase(q_.begin() + static_cast<std::ptrdiff_t>(chosen_idx));
        pending_beats_ += e.beats;
        rr_cursor_ = e.tgt_rn + 1u;
        ++grants_;
        out_payload_id = e.payload_id;
        return true;
    }

    void on_write_dat_beat_sent() {
        if (pending_beats_ > 0) --pending_beats_;
    }

   private:
    std::deque<Entry> q_;
    uint32_t pending_beats_ = 0;
    uint32_t rr_cursor_ = 0;
    uint64_t grants_ = 0;
    uint64_t stalls_ = 0;
    uint64_t drops_or_overflows_ = 0;
};

// ============================================================================
// Component A: 3DIO Bridge Controller (one per 3DIO link)
// ============================================================================
class DioBridgeCtrl {
   public:
    void reset(const Params& p) {
        p_ = p;
        p_.sanitize();
        ff_rd_cycle_beats_ = 0;
        ewma_q8_s_ = 0;
        delay_rd_.fill(0);
        delay_wr_.fill(0);
        delay_idx_ = 0;
        sb_rd_out_ = 0;
        sb_wr_out_ = 0;
        rn_tracker_.reset();
        wr_req_beats_.clear();
        valve_.reset();
        sb_rd_warn_cycles_ = 0;
        sb_rd_crit_cycles_ = 0;
        sb_wr_crit_cycles_ = 0;
    }

    void set_params(const Params& p) {
        p_ = p;
        p_.sanitize();
    }
    const Params& params() const { return p_; }

    // Call when a Read REQ (AllowRetry=1 or normal) is accepted into Top->Bot 3DIO TX.
    void on_read_req_down(uint32_t beats, uint32_t src_rn_id) {
        if (!p_.enabled) return;
        ff_rd_cycle_beats_ += beats;
        rn_tracker_.record(src_rn_id);
    }

    // Call when a Write REQ is accepted into Top->Bot 3DIO TX (records beats for DBID pacing).
    void on_write_req_down(uint32_t src_rn_id, uint32_t txn_id, uint32_t beats) {
        if (!p_.enabled) return;
        rn_tracker_.record(src_rn_id);
        wr_req_beats_[make_req_key(src_rn_id, txn_id)] = beats ? beats : p_.default_wr_beats;
    }

    // Call when a DBIDResp / CompDBIDResp arrives from Bottom Die at 3DIO Bot->Top RSP path.
    bool enqueue_dbid_rsp(uint32_t tgt_rn_id, uint32_t txn_id, uint32_t dbid, uint64_t payload_id) {
        uint32_t beats = p_.default_wr_beats;
        const uint64_t key = make_req_key(tgt_rn_id, txn_id);
        auto it = wr_req_beats_.find(key);
        if (it != wr_req_beats_.end()) {
            beats = it->second;
            wr_req_beats_.erase(it);
        }
        return valve_.enqueue(p_, tgt_rn_id, dbid, beats, payload_id);
    }

    bool try_pop_dbid_grant(uint32_t tx_dat_occ, uint64_t& out_payload_id) {
        return valve_.try_pop_grant(p_, tx_dat_occ, out_payload_id);
    }

    bool dbid_queue_full() const { return valve_.full(p_); }
    bool dbid_queue_empty() const { return valve_.empty(); }

    // Call when one 64B write DAT beat is accepted/sent on Top->Bot 3DIO TX DAT.
    void on_write_dat_beat_sent() {
        if (!p_.enabled) return;
        valve_.on_write_dat_beat_sent();
    }

    // Call once per 3DIO bridge cycle after collecting this cycle's down-going read REQs.
    void tick_bridge(uint32_t rx_dat_occ, uint32_t rx_dat_cap, uint32_t tx_dat_occ, uint32_t tx_dat_cap) {
        if (!p_.enabled) return;

        // 1. Update EWMA Read-DAT rate estimator (fixed-point scaled by 2^ewma_shift).
        const uint64_t cur_q8 = uint64_t(ff_rd_cycle_beats_) << kRateShift;
        ewma_q8_s_ = ewma_q8_s_ - (ewma_q8_s_ >> p_.ewma_shift) + cur_q8;
        ff_rd_cycle_beats_ = 0;

        // 2. Feedforward level (0..3) compared against scaled link_bw_beats_per_cyc_q8.
        const uint64_t bw_scaled = uint64_t(p_.link_bw_beats_per_cyc_q8) << p_.ewma_shift;
        const uint64_t th_crit = (bw_scaled * p_.ff_crit_pct) / 100ull;
        const uint64_t th_warn = (bw_scaled * p_.ff_warn_pct) / 100ull;
        const uint64_t th_hlth = (bw_scaled * p_.ff_healthy_pct) / 100ull;
        uint8_t ff_lvl = 0;
        if (ewma_q8_s_ >= th_crit) {
            ff_lvl = 3;
        } else if (ewma_q8_s_ >= th_warn) {
            ff_lvl = 2;
        } else if (ewma_q8_s_ >= th_hlth) {
            ff_lvl = 1;
        }

        // 3. Feedback RX DAT and TX DAT levels.
        const uint8_t rx_lvl = queue_occ_to_level(rx_dat_occ, rx_dat_cap);
        const uint32_t wr_eff_occ = tx_dat_occ + valve_.pending_beats();
        const uint32_t wr_eff_cap = tx_dat_cap ? tx_dat_cap : p_.tx_dat_safe_limit_beats;
        const uint8_t tx_lvl = queue_occ_to_level(wr_eff_occ, wr_eff_cap);

        const uint8_t sb_rd_raw = p_.inner_loop_en ? std::max(rx_lvl, ff_lvl) : 0;
        const uint8_t sb_wr_raw = p_.inner_loop_en ? tx_lvl : 0;

        // 4. Sideband pipeline delay line.
        if (p_.sideband_delay_cycles == 0) {
            sb_rd_out_ = sb_rd_raw;
            sb_wr_out_ = sb_wr_raw;
        } else {
            const uint32_t len = p_.sideband_delay_cycles;
            sb_rd_out_ = delay_rd_[delay_idx_];
            sb_wr_out_ = delay_wr_[delay_idx_];
            delay_rd_[delay_idx_] = sb_rd_raw;
            delay_wr_[delay_idx_] = sb_wr_raw;
            delay_idx_ = (delay_idx_ + 1u) % len;
        }

        if (sb_rd_out_ >= 2) ++sb_rd_warn_cycles_;
        if (sb_rd_out_ == 3) ++sb_rd_crit_cycles_;
        if (sb_wr_out_ == 3) ++sb_wr_crit_cycles_;

        rn_tracker_.tick(p_.multi_rn_window_cycles);
    }

    uint8_t sb_rd() const { return (p_.enabled && p_.inner_loop_en) ? sb_rd_out_ : 0; }
    uint8_t sb_wr() const { return (p_.enabled && p_.inner_loop_en) ? sb_wr_out_ : 0; }
    bool is_multi_rn() const { return rn_tracker_.is_multi_rn(); }

    // Outer loop CBusy[2:0] fusion when Read DAT or Write RSP traverses 3DIO Bot->Top.
    uint32_t fuse_read_dat_cbusy(uint32_t cb_mem, uint32_t rx_dat_occ, uint32_t rx_dat_cap) const {
        if (!p_.enabled || !p_.outer_loop_en) return cb_mem;
        const uint8_t dio_lvl = queue_occ_to_level(rx_dat_occ, rx_dat_cap);
        return cbusy_fuse(cb_mem, dio_lvl, rn_tracker_.is_multi_rn());
    }

    uint32_t fuse_write_rsp_cbusy(uint32_t cb_mem, uint32_t tx_dat_occ, uint32_t tx_dat_cap) const {
        if (!p_.enabled || !p_.outer_loop_en) return cb_mem;
        const uint8_t dio_lvl = queue_occ_to_level(tx_dat_occ + valve_.pending_beats(),
                                                   tx_dat_cap ? tx_dat_cap : p_.tx_dat_safe_limit_beats);
        return cbusy_fuse(cb_mem, dio_lvl, rn_tracker_.is_multi_rn());
    }

    // Diagnostics
    uint64_t ewma_q8_scaled() const { return ewma_q8_s_; }
    uint32_t pending_dbid_beats() const { return valve_.pending_beats(); }
    uint64_t dbid_grants() const { return valve_.grants(); }
    uint64_t dbid_stalls() const { return valve_.stalls(); }
    uint64_t dbid_overflows() const { return valve_.overflows(); }
    uint64_t sb_rd_warn_cycles() const { return sb_rd_warn_cycles_; }
    uint64_t sb_rd_crit_cycles() const { return sb_rd_crit_cycles_; }
    uint64_t sb_wr_crit_cycles() const { return sb_wr_crit_cycles_; }

   private:
    static uint64_t make_req_key(uint32_t rn_id, uint32_t txn_id) {
        return (uint64_t(rn_id) << 32) | uint64_t(txn_id);
    }

    Params p_{};
    uint32_t ff_rd_cycle_beats_ = 0;
    uint64_t ewma_q8_s_ = 0;
    std::array<uint8_t, kMaxSidebandDelay> delay_rd_{};
    std::array<uint8_t, kMaxSidebandDelay> delay_wr_{};
    uint32_t delay_idx_ = 0;
    uint8_t sb_rd_out_ = 0;
    uint8_t sb_wr_out_ = 0;
    MultiRnTracker rn_tracker_;
    std::unordered_map<uint64_t, uint32_t> wr_req_beats_;
    DbidPacingValve valve_;
    uint64_t sb_rd_warn_cycles_ = 0;
    uint64_t sb_rd_crit_cycles_ = 0;
    uint64_t sb_wr_crit_cycles_ = 0;
};

// ============================================================================
// Component B: Memory/Cache Backend CBusy Tracker (HHA / L2Buf / DMC)
// ============================================================================
class MemCbusyTracker {
   public:
    void reset(uint32_t multi_rn_window_cycles = 32) {
        window_cycles_ = multi_rn_window_cycles ? multi_rn_window_cycles : 1;
        rn_tracker_.reset();
    }

    void on_req_access(uint32_t src_rn_id) { rn_tracker_.record(src_rn_id); }
    void tick() { rn_tracker_.tick(window_cycles_); }
    bool is_multi_rn() const { return rn_tracker_.is_multi_rn(); }

    uint8_t compute_cbusy(uint32_t occ, uint32_t cap) const {
        return cbusy_pack(queue_occ_to_level(occ, cap), rn_tracker_.is_multi_rn());
    }

   private:
    uint32_t window_cycles_ = 32;
    MultiRnTracker rn_tracker_;
};

// ============================================================================
// Component C: Requester (AIC / RN) Hybrid Controller
// ============================================================================
template <uint32_t kLinks = 8>
class RnHybridCtrl {
   public:
    struct TokenBucket {
        uint32_t tokens_q8 = 0;
        uint32_t rate_q8 = 0;
    };

    struct DomainWindow {
        uint32_t inflight_beats = 0;
        uint32_t win_limit = 32;
        uint32_t cnt_total = 0;
        uint32_t cnt_lv3_multi = 0;
        uint32_t cnt_lv2 = 0;
        uint32_t cnt_lv01 = 0;
    };

    struct TxnRecord {
        uint32_t link = 0;
        Domain dom = Domain::L2_RD;
        uint32_t beats = 0;
        bool is_write = false;
        uint32_t rd_beats_left = 0;
        uint32_t wr_beats_left = 0;
        bool comp_seen = false;
        uint32_t worst_cbusy = 0;
    };

    void reset(const Params& p) {
        p_ = p;
        p_.sanitize();
        cyc_ = 0;
        for (uint32_t l = 0; l < kLinks; ++l) {
            rd_bkt_[l].tokens_q8 = p_.bucket_cap_beats << kRateShift;
            rd_bkt_[l].rate_q8 = p_.rate_init_q8;
            wr_bkt_[l].tokens_q8 = p_.bucket_cap_beats << kRateShift;
            wr_bkt_[l].rate_q8 = p_.rate_init_q8;
            hbm_pred_[l] = p_.predict_reset_hbm;
        }
        for (size_t d = 0; d < 4; ++d) {
            win_[d] = DomainWindow{};
            win_[d].win_limit = p_.win_init[d];
        }
        txns_.clear();
        win_shrink_cnt_.fill(0);
        win_grow_cnt_.fill(0);
        retry_ack_cnt_ = 0;
        inner_block_cnt_ = 0;
        outer_block_cnt_ = 0;
    }

    void set_params(const Params& p) { reset(p); }
    const Params& params() const { return p_; }

    Domain classify(bool is_write, uint32_t link, bool addr_is_hbm) const {
        const uint32_t l = link < kLinks ? link : 0;
        const bool is_hbm = (p_.domain_mode == DomainMode::AddrDecode) ? addr_is_hbm : hbm_pred_[l];
        if (!is_write) {
            return is_hbm ? Domain::HBM_RD : Domain::L2_RD;
        }
        return is_hbm ? Domain::HBM_WR : Domain::L2_WR;
    }

    // Call once per RN clock cycle with the current visible sideband levels for each link.
    void tick_rn(const std::array<uint8_t, kLinks>& sb_rd, const std::array<uint8_t, kLinks>& sb_wr) {
        if (!p_.enabled || !p_.inner_loop_en) return;
        ++cyc_;
        const uint32_t cap_q8 = p_.bucket_cap_beats << kRateShift;
        const bool do_aimd = (cyc_ % p_.aimd_interval) == 0;

        for (uint32_t l = 0; l < kLinks; ++l) {
            refill_bucket(rd_bkt_[l], cap_q8);
            refill_bucket(wr_bkt_[l], cap_q8);
            if (do_aimd) {
                aimd_update(rd_bkt_[l], sb_rd[l]);
                aimd_update(wr_bkt_[l], sb_wr[l]);
            }
        }
    }

    bool can_issue(bool is_write, uint32_t link, Domain dom, uint32_t beats, bool allow_retry = true) const {
        if (!p_.enabled || !allow_retry) return true;
        const uint32_t l = link < kLinks ? link : 0;
        const uint32_t d = static_cast<uint32_t>(dom);
        const uint32_t b = beats ? beats : 1u;

        // Layer 2: Outer-loop per-domain window (always allow if inflight_beats == 0 to prevent deadlock)
        if (p_.outer_loop_en) {
            const DomainWindow& w = win_[d];
            if (w.inflight_beats > 0 && (w.inflight_beats + b > w.win_limit)) {
                return false;
            }
        }

        // Layer 1: Inner-loop per-link token bucket
        if (p_.inner_loop_en) {
            const TokenBucket& bkt = is_write ? wr_bkt_[l] : rd_bkt_[l];
            if (bkt.tokens_q8 < (b << kRateShift)) {
                return false;
            }
        }
        return true;
    }

    // Diagnostic probe returning 0=ok, 1=blocked by outer window, 2=blocked by inner token bucket.
    uint32_t block_reason(bool is_write, uint32_t link, Domain dom, uint32_t beats, bool allow_retry = true) const {
        if (!p_.enabled || !allow_retry) return 0;
        const uint32_t l = link < kLinks ? link : 0;
        const uint32_t d = static_cast<uint32_t>(dom);
        const uint32_t b = beats ? beats : 1u;
        if (p_.outer_loop_en) {
            const DomainWindow& w = win_[d];
            if (w.inflight_beats > 0 && (w.inflight_beats + b > w.win_limit)) return 1;
        }
        if (p_.inner_loop_en) {
            const TokenBucket& bkt = is_write ? wr_bkt_[l] : rd_bkt_[l];
            if (bkt.tokens_q8 < (b << kRateShift)) return 2;
        }
        return 0;
    }

    void record_block_stat(uint32_t reason) {
        if (reason == 1) ++outer_block_cnt_;
        else if (reason == 2) ++inner_block_cnt_;
    }

    void on_issue(uint32_t txn_id, bool is_write, uint32_t link, Domain dom, uint32_t beats, bool allow_retry = true) {
        if (!p_.enabled) return;
        const uint32_t l = link < kLinks ? link : 0;
        const uint32_t d = static_cast<uint32_t>(dom);
        const uint32_t b = beats ? beats : 1u;

        // Even if allow_retry == false bypassed admission, track inflight if we didn't want mismatch,
        // OR skip tracking AllowRetry=0 completely so it neither consumes window nor tokens.
        // We skip tracking AllowRetry=0 completely (it is an emergency/PCrdGrant/non-retryable transaction).
        if (!allow_retry) return;

        if (p_.inner_loop_en) {
            TokenBucket& bkt = is_write ? wr_bkt_[l] : rd_bkt_[l];
            const uint32_t cost = b << kRateShift;
            bkt.tokens_q8 = (bkt.tokens_q8 >= cost) ? (bkt.tokens_q8 - cost) : 0;
        }

        win_[d].inflight_beats += b;

        TxnRecord rec;
        rec.link = l;
        rec.dom = dom;
        rec.beats = b;
        rec.is_write = is_write;
        rec.rd_beats_left = is_write ? 0 : b;
        rec.wr_beats_left = is_write ? b : 0;
        rec.comp_seen = false;
        rec.worst_cbusy = 0;
        txns_[txn_id] = rec;
    }

    // Call on each returning Read DAT beat (CompData / DataSepResp).
    void on_read_dat_beat(uint32_t txn_id, uint32_t cbusy_3bit, bool is_hbm_hint = false) {
        if (!p_.enabled) return;
        auto it = txns_.find(txn_id);
        if (it == txns_.end()) return;
        TxnRecord& rec = it->second;
        if (rec.is_write) return;

        rec.worst_cbusy = cbusy_fuse(rec.worst_cbusy, cbusy_level(cbusy_3bit), cbusy_multi(cbusy_3bit));
        if (rec.rd_beats_left > 0) --rec.rd_beats_left;

        if (rec.rd_beats_left == 0) {
            finalize_txn(it, is_hbm_hint);
        }
    }

    // Call when a Write RSP arrives (DBIDResp, Comp, or CompDBIDResp).
    void on_write_rsp(uint32_t txn_id, bool is_comp, bool /*is_dbid*/, uint32_t cbusy_3bit, bool is_hbm_hint = false) {
        if (!p_.enabled) return;
        auto it = txns_.find(txn_id);
        if (it == txns_.end()) return;
        TxnRecord& rec = it->second;
        if (!rec.is_write) return;

        rec.worst_cbusy = cbusy_fuse(rec.worst_cbusy, cbusy_level(cbusy_3bit), cbusy_multi(cbusy_3bit));
        if (is_comp) rec.comp_seen = true;

        if (rec.comp_seen && rec.wr_beats_left == 0) {
            finalize_txn(it, is_hbm_hint);
        }
    }

    // Call when one 64B NCBWrData beat is sent by RN to the NoC.
    void on_write_dat_beat_sent(uint32_t txn_id) {
        if (!p_.enabled) return;
        auto it = txns_.find(txn_id);
        if (it == txns_.end()) return;
        TxnRecord& rec = it->second;
        if (!rec.is_write) return;

        if (rec.wr_beats_left > 0) --rec.wr_beats_left;

        if (rec.comp_seen && rec.wr_beats_left == 0) {
            finalize_txn(it, false);
        }
    }

    // Layer 4c: Call when RetryAck arrives for a tracked transaction -> immediate window refund.
    void on_retry_ack(uint32_t txn_id) {
        if (!p_.enabled || !p_.retry_valve_en) return;
        auto it = txns_.find(txn_id);
        if (it == txns_.end()) return;
        const uint32_t d = static_cast<uint32_t>(it->second.dom);
        if (win_[d].inflight_beats >= it->second.beats) {
            win_[d].inflight_beats -= it->second.beats;
        } else {
            win_[d].inflight_beats = 0;
        }
        ++retry_ack_cnt_;
        txns_.erase(it);
    }

    // Invariant check: returns 0 if all per-domain inflight beats match txns_ and windows are within bounds.
    uint32_t check_invariants() const {
        uint32_t errs = 0;
        std::array<uint32_t, 4> sum{};
        for (const auto& kv : txns_) {
            const uint32_t d = static_cast<uint32_t>(kv.second.dom);
            if (d >= 4) {
                ++errs;
                continue;
            }
            sum[d] += kv.second.beats;
        }
        for (size_t d = 0; d < 4; ++d) {
            if (sum[d] != win_[d].inflight_beats) ++errs;
            if (win_[d].win_limit < p_.win_min[d] || win_[d].win_limit > p_.win_max[d]) ++errs;
        }
        return errs;
    }

    // Accessors
    uint32_t inflight_beats(Domain dom) const { return win_[static_cast<size_t>(dom)].inflight_beats; }
    uint32_t win_limit(Domain dom) const { return win_[static_cast<size_t>(dom)].win_limit; }
    uint32_t rd_rate_q8(uint32_t link) const { return rd_bkt_[link < kLinks ? link : 0].rate_q8; }
    uint32_t wr_rate_q8(uint32_t link) const { return wr_bkt_[link < kLinks ? link : 0].rate_q8; }
    uint32_t rd_tokens_q8(uint32_t link) const { return rd_bkt_[link < kLinks ? link : 0].tokens_q8; }
    uint32_t wr_tokens_q8(uint32_t link) const { return wr_bkt_[link < kLinks ? link : 0].tokens_q8; }
    uint32_t active_txn_count() const { return static_cast<uint32_t>(txns_.size()); }
    uint64_t win_shrink_cnt(Domain dom) const { return win_shrink_cnt_[static_cast<size_t>(dom)]; }
    uint64_t win_grow_cnt(Domain dom) const { return win_grow_cnt_[static_cast<size_t>(dom)]; }
    uint64_t retry_ack_cnt() const { return retry_ack_cnt_; }
    uint64_t inner_block_cnt() const { return inner_block_cnt_; }
    uint64_t outer_block_cnt() const { return outer_block_cnt_; }

   private:
    void refill_bucket(TokenBucket& bkt, uint32_t cap_q8) {
        const uint32_t nxt = bkt.tokens_q8 + bkt.rate_q8;
        bkt.tokens_q8 = nxt > cap_q8 ? cap_q8 : nxt;
    }

    void aimd_update(TokenBucket& bkt, uint8_t sb_level) {
        uint32_t r = bkt.rate_q8;
        switch (sb_level & 0x3u) {
            case 0:
                r += p_.add_fast_q8;
                break;
            case 1:
                r += p_.add_slow_q8;
                break;
            case 2: {
                const uint32_t dec = std::max<uint32_t>(1u, r >> p_.mul_mild_shift);
                r = r > dec ? (r - dec) : p_.rate_min_q8;
                break;
            }
            case 3:
            default: {
                const uint32_t dec = std::max<uint32_t>(1u, r >> p_.mul_hard_shift);
                r = r > dec ? (r - dec) : p_.rate_min_q8;
                break;
            }
        }
        if (r < p_.rate_min_q8) r = p_.rate_min_q8;
        if (r > p_.rate_max_q8) r = p_.rate_max_q8;
        bkt.rate_q8 = r;
    }

    void finalize_txn(typename std::unordered_map<uint32_t, TxnRecord>::iterator it, bool is_hbm_hint) {
        const TxnRecord rec = it->second;
        const size_t d = static_cast<size_t>(rec.dom);
        if (win_[d].inflight_beats >= rec.beats) {
            win_[d].inflight_beats -= rec.beats;
        } else {
            win_[d].inflight_beats = 0;
        }
        if (p_.domain_mode == DomainMode::FeedbackPredict && !rec.is_write) {
            hbm_pred_[rec.link] = is_hbm_hint;
        }
        if (p_.outer_loop_en) {
            sample_cbusy(d, rec.worst_cbusy);
        }
        txns_.erase(it);
    }

    void sample_cbusy(size_t d, uint32_t cb) {
        DomainWindow& w = win_[d];
        ++w.cnt_total;
        const uint8_t lv = cbusy_level(cb);
        const bool multi = cbusy_multi(cb);
        if (lv == 3 && multi) {
            ++w.cnt_lv3_multi;
        } else if (lv == 2 || lv == 3) {
            ++w.cnt_lv2;
        } else {
            ++w.cnt_lv01;
        }

        if (w.cnt_total < p_.cbusy_sample_window) return;

        const uint32_t total = w.cnt_total;
        if (uint64_t(w.cnt_lv3_multi) * 100ull >= uint64_t(total) * p_.shrink_pct) {
            const uint32_t dec = std::max<uint32_t>(p_.win_step_down_min, w.win_limit >> p_.win_shrink_shift);
            const uint32_t next_w = w.win_limit > dec ? (w.win_limit - dec) : p_.win_min[d];
            w.win_limit = std::max(p_.win_min[d], next_w);
            ++win_shrink_cnt_[d];
        } else if (uint64_t(w.cnt_lv2 + w.cnt_lv3_multi) * 100ull >= uint64_t(total) * p_.hold_pct) {
            // Hold near 75% queue utilization target
        } else if (uint64_t(w.cnt_lv01) * 100ull >= uint64_t(total) * p_.grow_pct) {
            const uint32_t next_w = w.win_limit + p_.win_step_up;
            w.win_limit = std::min(p_.win_max[d], next_w);
            ++win_grow_cnt_[d];
        }

        w.cnt_total = 0;
        w.cnt_lv3_multi = 0;
        w.cnt_lv2 = 0;
        w.cnt_lv01 = 0;
    }

    Params p_{};
    uint64_t cyc_ = 0;
    std::array<TokenBucket, kLinks> rd_bkt_{};
    std::array<TokenBucket, kLinks> wr_bkt_{};
    std::array<bool, kLinks> hbm_pred_{};
    std::array<DomainWindow, 4> win_{};
    std::unordered_map<uint32_t, TxnRecord> txns_;
    std::array<uint64_t, 4> win_shrink_cnt_{};
    std::array<uint64_t, 4> win_grow_cnt_{};
    uint64_t retry_ack_cnt_ = 0;
    uint64_t inner_block_cnt_ = 0;
    uint64_t outer_block_cnt_ = 0;
};

// ============================================================================
// Layer 4a: HiRD Injection Guarantee (per Ring/Channel/Subchannel)
// ============================================================================
template <uint32_t kMaxNodes = 64>
class HirdRingGuard {
    static_assert(kMaxNodes <= 64, "HirdRingGuard supports up to 64 CS nodes per ring");

   public:
    void reset(const Params& p) {
        p_ = p;
        p_.sanitize();
        for (uint32_t d = 0; d < 2; ++d) {
            starve_cnt_[d].fill(0);
            starving_mask_[d] = 0;
            rr_winner_[d] = 0;
        }
        inject_throttle_cycles_ = 0;
    }

    void on_inject_cycle(uint32_t node, uint32_t dir, bool has_cand, bool injected, bool fc_blocked) {
        if (!p_.enabled || !p_.hird_inject_en) return;
        if (node >= kMaxNodes || dir >= 2) return;

        if (injected || !has_cand) {
            starve_cnt_[dir][node] = 0;
            starving_mask_[dir] &= ~(uint64_t(1) << node);
            if (starving_mask_[dir] != 0 && ((starving_mask_[dir] >> rr_winner_[dir]) & 1ull) == 0) {
                advance_winner(dir);
            }
            return;
        }

        // Only count true ring-slot starvation; do not count self-throttling by flow control.
        if (!fc_blocked) {
            ++starve_cnt_[dir][node];
            if (starve_cnt_[dir][node] >= p_.hird_inject_th) {
                const bool was_empty = (starving_mask_[dir] == 0);
                starving_mask_[dir] |= (uint64_t(1) << node);
                if (was_empty) rr_winner_[dir] = node;
            }
        }
    }

    bool should_throttle(uint32_t node, uint32_t dir) {
        if (!p_.enabled || !p_.hird_inject_en) return false;
        if (node >= kMaxNodes || dir >= 2) return false;
        if (starving_mask_[dir] == 0) return false;
        if (node == rr_winner_[dir]) return false;
        ++inject_throttle_cycles_;
        return true;
    }

    uint64_t starving_mask(uint32_t dir) const { return dir < 2 ? starving_mask_[dir] : 0; }
    uint32_t winner(uint32_t dir) const { return dir < 2 ? rr_winner_[dir] : 0; }
    uint64_t inject_throttle_cycles() const { return inject_throttle_cycles_; }

   private:
    void advance_winner(uint32_t dir) {
        const uint64_t m = starving_mask_[dir];
        if (m == 0) return;
        for (uint32_t off = 1; off <= kMaxNodes; ++off) {
            const uint32_t cand = (rr_winner_[dir] + off) % kMaxNodes;
            if ((m >> cand) & 1ull) {
                rr_winner_[dir] = cand;
                return;
            }
        }
    }

    Params p_{};
    std::array<std::array<uint32_t, kMaxNodes>, 2> starve_cnt_{};
    std::array<uint64_t, 2> starving_mask_{};
    std::array<uint32_t, 2> rr_winner_{};
    uint64_t inject_throttle_cycles_ = 0;
};

// ============================================================================
// Layer 4b: HiRD Transfer Guarantee (1-slot reservation at Bridge / 3DIO NI)
// ============================================================================
class TransferSlotReservation {
   public:
    void reset(const Params& p) {
        p_ = p;
        p_.sanitize();
        reserved_ = false;
        reserved_flit_id_ = 0;
        reservations_ = 0;
        rescues_ = 0;
    }

    void on_eject_fail(uint64_t flit_id, uint32_t eject_failed_times) {
        if (!p_.enabled || !p_.hird_transfer_en) return;
        if (!reserved_ && eject_failed_times >= p_.hird_transfer_th) {
            reserved_ = true;
            reserved_flit_id_ = flit_id;
            ++reservations_;
        }
    }

    bool can_accept_eject(uint64_t flit_id, uint32_t free_slots) const {
        if (!p_.enabled || !p_.hird_transfer_en) return free_slots > 0;
        if (free_slots == 0) return false;
        if (!reserved_) return true;
        if (flit_id == reserved_flit_id_) return true;
        return free_slots > 1;  // Protect the last 1 slot exclusively for reserved_flit_id_
    }

    void on_eject_success(uint64_t flit_id) {
        if (!p_.enabled || !p_.hird_transfer_en) return;
        if (reserved_ && flit_id == reserved_flit_id_) {
            reserved_ = false;
            reserved_flit_id_ = 0;
            ++rescues_;
        }
    }

    bool is_reserved() const { return reserved_; }
    uint64_t reserved_flit_id() const { return reserved_flit_id_; }
    uint64_t reservations() const { return reservations_; }
    uint64_t rescues() const { return rescues_; }

   private:
    Params p_{};
    bool reserved_ = false;
    uint64_t reserved_flit_id_ = 0;
    uint64_t reservations_ = 0;
    uint64_t rescues_ = 0;
};

}  // namespace srcfc_dlh

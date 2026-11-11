#pragma once
// srcfc_dfw (v2): source-side flow control for data-flow workloads over shared die-to-die links.
//   DioMonitor : one per 3DIO link, at the requester (top-die) end. Owed read beats -> 2-bit level
//                stamped on every read DAT beat's CBusy (same block as srcfc_pcb).
//   DfwCore    : one per requester core (in the AIC or its NI). Every count is in 64 B beats.
//                3DIO reads : private window P per link + shared pool S per core; borrowing above P
//                             only while the link's hold counter is 0 (srcfc_pcb, counted in beats).
//                writes     : private window per link; above it a write may borrow only while the core's
//                             unsent write-data beats <= wbusy and its writes on all links <= wtot.
//                L1.5 reads : window lwin per link group + shared pool lpool per core; a read weighs
//                             max(beats, lfloor). A read is an L1.5 read when the last read DAT on its
//                             group carried the COC's L1.5-hit source code (one mark bit per group).
//   TxnTable   : requester side, txn id -> (link, class, weight, DAT beats still expected).
// No simulator dependency.
#include <algorithm>
#include <array>
#include <cstdint>
#include <unordered_map>

namespace srcfc_dfw {

// Source code the COC writes on every read DAT beat it serves from L1.5 (CBusy-source field).
inline constexpr uint32_t kSrcCocL15 = 3;

struct Params {
    bool enabled = false;        // master switch; false => integration hooks must do nothing
    // 3DIO reads (beats)
    uint32_t priv = 24;          // P: private read beats per (core, link)
    uint32_t pool = 192;         // S: shared borrow beats per core
    uint32_t gate = 1;           // borrowing blocked once a latched level >= gate
    uint32_t hold = 4;           // a busy beat loads hold[L] = hold; 0 => gate on the latched level
    uint32_t hold_div = 48;      // strobe period in requester cycles (= round(32 ns * f_GHz))
    // link monitor
    uint32_t t1 = 40;            // level thresholds in units of level_unit owed beats
    uint32_t t2 = 64;
    uint32_t t3 = 128;
    uint32_t level_unit = 8;     // 8 => the level is (cnt >> 3) compared with t1/t2/t3
    uint32_t cnt_max = 4095;     // saturating owed-beat counter (12 bit)
    // writes (beats)
    uint32_t wwin = 32;          // private write beats per (core, link); 0 => writes unwindowed
    uint32_t wtot = 384;         // a borrow keeps the core's write beats on all links <= wtot; 0 => no borrow
    uint32_t wbusy = 64;         // no borrow while unsent write-data beats > wbusy; 0 => no such test
    bool wq_at_dbid = false;     // true: a write's beats count as unsent from its DBID, not from its REQ
    // L1.5 reads (beats)
    uint32_t lwin = 32;          // window per link group; 0 => no L1.5 class, every read is a 3DIO read
    uint32_t lfloor = 3;         // an L1.5 read weighs max(beats, lfloor)
    uint32_t lpool = 36;         // shared beats above lwin per core; 0 => no borrow
    bool mark_reset_l15 = false; // reset value of the group marks; false ("3DIO") is the validated one
    uint32_t lookahead = 16;     // issue-queue lookahead depth (used by the integration, not here)
};

inline uint32_t level_of(const Params& p, uint32_t owed_beats) {
    const uint64_t u = p.level_unit ? p.level_unit : 1;
    const uint64_t o = owed_beats;
    if (o >= uint64_t(p.t3) * u) return 3;
    if (o >= uint64_t(p.t2) * u) return 2;
    if (o >= uint64_t(p.t1) * u) return 1;
    return 0;
}

// ---------------------------------------------------------------- link side
class DioMonitor {
   public:
    void reset() { cnt_ = 0; }
    // E1: a read REQ that will return `beats` DAT beats was accepted down the link.
    void on_read_req(const Params& p, uint32_t beats) {
        const uint64_t n = uint64_t(cnt_) + beats;
        cnt_ = static_cast<uint32_t>(std::min<uint64_t>(p.cnt_max, n));
    }
    // E2 step 1: level for the read DAT beat leaving towards the requester (before the decrement).
    uint32_t level(const Params& p) const { return level_of(p, cnt_); }
    // E2 step 2: that beat was accepted by the requester-side network. Call ONLY on acceptance.
    void on_read_dat() {
        if (cnt_) --cnt_;
    }
    uint32_t owed_beats() const { return cnt_; }

   private:
    uint32_t cnt_ = 0;
};

// ---------------------------------------------------------------- requester side
enum class Kind : uint8_t { DioRead = 0, L15Read = 1, Write = 2 };

struct Latch {
    uint32_t loads = 0;  // links whose hold was (re)loaded this cycle
    bool busy = false;   // some link latched level >= gate this cycle
};

template <uint32_t kLinks = 8>
class DfwCore {
   public:
    DfwCore() { cb_new_.fill(-1); }
    void reset(const Params& p) {
        *this = DfwCore();
        p_ = p;
        mark_.fill(p.mark_reset_l15);
    }
    const Params& params() const { return p_; }

    // ① BEGIN of a requester cycle (before any issue). Returns true if the strobe fired.
    bool begin_cycle() {
        const bool fire = p_.hold && p_.hold_div && (prescaler_ % p_.hold_div == p_.hold_div - 1);
        if (fire)
            for (auto& h : hold_)
                if (h) --h;
        ++prescaler_;
        return fire;
    }

    // Window a new read on `link` goes to, decided by the group's mark at issue time.
    Kind read_kind(uint32_t link) const { return (p_.lwin && mark_[link]) ? Kind::L15Read : Kind::DioRead; }
    // Beats a txn of `kind` with `beats` DAT beats holds in its window.
    uint32_t weight(Kind kind, uint32_t beats) const {
        const uint32_t b = std::max<uint32_t>(1, beats);
        return kind == Kind::L15Read ? std::max(b, p_.lfloor) : b;
    }
    bool gate_open(uint32_t link) const { return p_.hold ? hold_[link] == 0 : cb_lv_[link] < p_.gate; }

    // ② admission test for one read to `link` returning `beats` DAT beats. No side effect.
    bool can_issue_read(uint32_t link, uint32_t beats) const {
        const Kind k = read_kind(link);
        const uint32_t w = weight(k, beats);
        if (k == Kind::L15Read) {
            const uint32_t n = l15_[link];
            return n < p_.lwin || (p_.lpool && l15_pool_ + w <= p_.lpool);
        }
        const uint32_t n = rd_[link];
        const uint32_t take = excess(n + w, p_.priv) - excess(n, p_.priv);
        return n + w <= p_.priv || (rd_pool_ + take <= p_.pool && gate_open(link));
    }
    // ② the read really left the requester. Returns the window it entered; store it with the txn.
    Kind on_issue_read(uint32_t link, uint32_t beats) {
        const Kind k = read_kind(link);
        const uint32_t w = weight(k, beats);
        if (k == Kind::L15Read) {
            l15_pool_ += excess(l15_[link] + w, p_.lwin) - excess(l15_[link], p_.lwin);
            l15_[link] += w;
        } else {
            rd_pool_ += excess(rd_[link] + w, p_.priv) - excess(rd_[link], p_.priv);
            rd_[link] += w;
        }
        return k;
    }
    // ③ one read DAT beat of a read on `link`, carrying CBusy `level` and CBusy-source `src`.
    // Every beat refreshes the group mark; only beats not served by the COC feed the 3DIO gate.
    // Returns true if the group mark flipped.
    bool on_read_beat(uint32_t link, uint32_t level, uint32_t src) {
        const bool coc = src == kSrcCocL15;
        if (!coc) {
            const int8_t lv = static_cast<int8_t>(std::min<uint32_t>(level, 3));
            if (lv > cb_new_[link]) cb_new_[link] = lv;
        }
        if (mark_[link] == coc) return false;
        mark_[link] = coc;
        return true;
    }
    // ③ last DAT beat of a read: leave the window recorded at issue (the mark may have flipped since).
    void on_read_done(uint32_t link, Kind kind, uint32_t beats) {
        const uint32_t w = weight(kind, beats);
        if (kind == Kind::L15Read) {
            l15_pool_ -= std::min(l15_pool_, excess(l15_[link], p_.lwin) - excess(sub(l15_[link], w), p_.lwin));
            l15_[link] = sub(l15_[link], w);
        } else {
            rd_pool_ -= std::min(rd_pool_, excess(rd_[link], p_.priv) - excess(sub(rd_[link], w), p_.priv));
            rd_[link] = sub(rd_[link], w);
        }
    }

    // ② admission test for one write to `link` carrying `beats` data beats. No side effect.
    bool can_issue_write(uint32_t link, uint32_t beats) const {
        if (!p_.wwin || wr_[link] < p_.wwin) return true;
        if (p_.wbusy && wq_ > p_.wbusy) return false;
        return p_.wtot && wsum_ + weight(Kind::Write, beats) <= p_.wtot;
    }
    // ② the write REQ really left; unless wq_at_dbid, its `beats` data beats are now waiting to be sent.
    void on_issue_write(uint32_t link, uint32_t beats) {
        const uint32_t w = weight(Kind::Write, beats);
        wr_[link] += w;
        wsum_ += w;
        if (!p_.wq_at_dbid) wq_ += beats;
    }
    // The write's DBID arrived (targets whose write data waits for it); its data may now be sent.
    void on_write_dbid(uint32_t beats) {
        if (p_.wq_at_dbid) wq_ += beats;
    }
    // One write-data beat of this core was accepted by its port.
    void on_write_beat_sent() {
        if (wq_) --wq_;
    }
    // The write's completion response (Comp / CompDBIDResp) arrived.
    void on_write_done(uint32_t link, uint32_t beats) {
        const uint32_t w = weight(Kind::Write, beats);
        wsum_ = sub(wsum_, std::min(wr_[link], w));
        wr_[link] = sub(wr_[link], w);
    }

    // ④ END of the requester cycle: registered latch of this cycle's levels.
    Latch end_cycle() {
        Latch r;
        for (uint32_t l = 0; l < kLinks; ++l) {
            if (cb_new_[l] < 0) continue;
            cb_lv_[l] = static_cast<uint8_t>(cb_new_[l]);
            if (cb_lv_[l] >= p_.gate) {
                r.busy = true;
                if (p_.hold) {
                    hold_[l] = static_cast<uint8_t>(std::min<uint32_t>(p_.hold, 255));
                    ++r.loads;
                }
            }
            cb_new_[l] = -1;
        }
        return r;
    }

    // Invariants: each pool counter equals the sum of its windows' excess; wsum is the write sum.
    bool invariant_ok() const {
        uint32_t rp = 0, lp = 0, ws = 0;
        for (uint32_t l = 0; l < kLinks; ++l) {
            rp += excess(rd_[l], p_.priv);
            lp += excess(l15_[l], p_.lwin);
            ws += wr_[l];
        }
        return rp == rd_pool_ && rd_pool_ <= p_.pool && lp == l15_pool_ && ws == wsum_;
    }

    uint32_t rd_inflight(uint32_t link) const { return rd_[link]; }
    uint32_t rd_pool_used() const { return rd_pool_; }
    uint32_t l15_inflight(uint32_t link) const { return l15_[link]; }
    uint32_t l15_pool_used() const { return l15_pool_; }
    uint32_t wr_inflight(uint32_t link) const { return wr_[link]; }
    uint32_t wr_total() const { return wsum_; }
    uint32_t wr_unsent() const { return wq_; }
    bool mark(uint32_t link) const { return mark_[link]; }
    uint32_t level(uint32_t link) const { return cb_lv_[link]; }
    uint32_t hold(uint32_t link) const { return hold_[link]; }

   private:
    static uint32_t excess(uint32_t n, uint32_t win) { return n > win ? n - win : 0; }
    static uint32_t sub(uint32_t a, uint32_t b) { return a > b ? a - b : 0; }

    Params p_{};
    uint64_t prescaler_ = 0;
    uint32_t rd_pool_ = 0, l15_pool_ = 0, wsum_ = 0, wq_ = 0;
    std::array<uint32_t, kLinks> rd_{}, l15_{}, wr_{};
    std::array<bool, kLinks> mark_{};
    std::array<uint8_t, kLinks> cb_lv_{}, hold_{};
    std::array<int8_t, kLinks> cb_new_{};  // -1 = no beat this cycle
};

// Requester side: per outstanding txn, its link, the window it entered and the DAT beats still expected.
class TxnTable {
   public:
    struct Entry {
        uint32_t link = 0;
        Kind kind = Kind::DioRead;
        uint32_t beats = 0;  // beats the txn was issued with (its window weight derives from this)
        uint32_t left = 0;   // read DAT beats still expected
    };
    struct Beat {
        bool tracked = false;  // false: not a dfw read (unknown id, write, untracked op)
        bool last = false;     // this beat completes the read
        Entry e{};
    };
    void clear() { m_.clear(); }
    void add(uint64_t txn_id, uint32_t link, Kind kind, uint32_t beats) {
        m_[txn_id] = {link, kind, beats, beats ? beats : 1};
    }
    Beat on_read_beat(uint64_t txn_id) {
        Beat b;
        auto it = m_.find(txn_id);
        if (it == m_.end() || it->second.kind == Kind::Write) return b;
        b.tracked = true;
        if (it->second.left) --it->second.left;
        b.e = it->second;
        if (it->second.left == 0) {
            b.last = true;
            m_.erase(it);
        }
        return b;
    }
    // Write completion response. Returns false for an unknown id or a read.
    bool on_write_comp(uint64_t txn_id, Entry& out) {
        auto it = m_.find(txn_id);
        if (it == m_.end() || it->second.kind != Kind::Write) return false;
        out = it->second;
        m_.erase(it);
        return true;
    }
    size_t size() const { return m_.size(); }

   private:
    std::unordered_map<uint64_t, Entry> m_;
};

}  // namespace srcfc_dfw

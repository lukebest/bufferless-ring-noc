#pragma once
// D2D link between two reticles (one per port pair and direction).
//
//   tx ring --eject--> node rx queue --(tx_post)--> txbuf[vc] --serializer--> pipe --> AFIFO[vc]
//   --(rx_pre)--> rxq[vc] --d2d_inject--> rx ring
//
// Timing (all in own-clock ticks, tick k of a domain is at k*period):
//   enter txbuf at tx tick n (tx_post), serialized at tick n+1 (1 cycle), reaches the rx side
//   (n+1+lat)*ptx ns later, is written into the AFIFO at the first rx edge >= that time
//   (k0 = ceil), becomes readable at rx tick k0+sync, popped at that tick if rxq has room.
// Zero-load D2D segment (txbuf enter -> AFIFO pop) = ptx*(1+lat) + align + sync*prx with
//   align = k0*prx - (n+1+lat)*ptx in [0, prx).  At equal clocks align = 0, so 1+lat+sync cycles.
// Credits: per VC, cfg.cr() credits (= AFIFO depth). Consumed at serialization, returned
//   cfg.cret() tx cycles after the rx pop. The pipe and AFIFO are not simulated entity by
//   entity: an item is written into the AFIFO structure at serialization time with its
//   future ready tick. This is causal (and independent of reticle step order) because
//   the rx side only acts on items with ready tick <= its own tick and the global horizon
//   is capped below the minimum one-way latency.
#include "Afifo.h"
#include "reticle.h"
#include <cmath>
#include <algorithm>
#include <deque>
#include <functional>
#include <sstream>
#include <string>

namespace r4 {

inline constexpr uint32_t kVcs = 3;  // Req, Rsp, Dat (Snp unused)
inline uint32_t vc_of(uint32_t ch) { return ch == 3 ? 2 : ch; }
inline uint32_t ch_of(uint32_t vc) { return vc == 2 ? 3 : vc; }

struct D2dCfg {
    // Depths sized to the ~53-cycle credit loop (bandwidth x delay); 8/16 capped a port at ~0.3 flit/cycle.
    uint32_t txbuf = 64;        // per VC
    uint32_t bpc = 64;          // serializer bytes per tx cycle
    uint32_t lat = 20;          // pipe, tx cycles
    uint32_t afifo_depth = 64;  // per VC
    uint32_t sync = 6;          // AFIFO synchronizer latency, rx cycles
    uint32_t rxq = 8;           // rx inject queue per VC
    uint32_t credits = 0;       // per VC, 0 = afifo_depth
    uint32_t ret = 0;           // credit return latency (tx cycles), 0 = lat + sync
    // Per reticle and VC: max flits reserved toward D2D links but not yet in a txbuf (in the ring or an
    // inject queue). 0 = auto (smallest ring capacity of the channel, minus 1). See R4Global::reserve.
    uint32_t ring_cap = 0;
    bool reserve = true;        // reserve a txbuf slot before a flit enters the ring toward this link (deadlock avoidance)
    bool share_ring = false;    // one occupancy counter per physical ring, shared by its links and its local flits
    uint32_t transit = 0;       // --- transit --- txbuf slots per VC usable only by a second-hop flit (0 = none)
    double stat_lo_ns = 0, stat_hi_ns = 1e300;  // statistics window
    uint32_t cr() const { return credits ? credits : afifo_depth; }
    uint32_t cret() const { return ret ? ret : lat + sync; }
};

struct D2dItem {
    uint32_t txn = 0;
    uint32_t opcode = 0;
    uint32_t channel = 0;
    uint64_t arrive = 0;  // rx tick at which it is written into the AFIFO
};

class D2dLink {
 public:
    std::string name;
    Reticle* tx;
    Reticle* rx;
    uint32_t txport, rxport;
    D2dCfg cfg;
    double ptx, prx;
    std::function<void(const D2dItem&, double)> on_enter;  // entered txbuf (ns)
    std::function<void(const D2dItem&, double)> on_pop;    // popped from AFIFO (ns)
    std::function<bool(D2dLink&, const D2dItem&)> forward;  // inject into rx ring; false = retry
    std::function<void(const D2dItem&)> on_send;  // --- request-grant --- serialized (leaves the txbuf)
    std::function<void(uint32_t txn, uint32_t ch)> on_leave_ring;  // --- workload --- ejected flit is now in the txbuf, off the ring

    D2dLink(std::string n, Reticle* t, uint32_t tp, Reticle* r, uint32_t rp, const D2dCfg& c)
        : name(std::move(n)), tx(t), rx(r), txport(tp), rxport(rp), cfg(c),
          ptx(t->cfg().period_ns), prx(r->cfg().period_ns) {
        for (uint32_t v = 0; v < kVcs; ++v) {
            afifo_[v].depth = cfg.cr();
            afifo_[v].latency = cfg.sync;
            cr_[v] = cfg.cr();
            tx->add_d2d_credit(txport, ch_of(v), cfg.txbuf);
            // Half a ring either way. Per link that is the bound the passing runs were measured with. Shared
            // (several links, or the local flits, on one counter) it must stay half too: a full ring cannot eject
            // at the D2D node, so the reverse direction of the edge never drains (deadlock, both directions full).
            const uint32_t slots = std::max<uint32_t>(1, tx->ring_slots(ch_of(v)));
            ring_cap_[v] = cfg.ring_cap ? cfg.ring_cap : slots / 2;
            in_ring_shared_[v] = nullptr;
        }
    }

    // Minimum time (ns) before anything done in one domain can influence the other.
    double min_latency_ns() const {
        return std::min(cfg.lat * ptx + cfg.sync * prx, cfg.cret() * ptx);
    }

    bool try_reserve(uint32_t vc, bool transit = false) {
        if (!cfg.reserve) return true;
        // --- transit --- `cfg.transit` slots are kept for a second-hop flit. A new injection stops at txbuf-k,
        // so a flit already on its route is not shut out by this reticle's own traffic.
        const uint32_t lim = transit ? cfg.txbuf : cfg.txbuf - std::min(cfg.txbuf, cfg.transit);
        if (reserved_[vc] >= lim) { if (!transit) ++deny_txbuf_; return false; }
        // Bufferless-ring bound: flits reserved toward this link but not yet in its txbuf are circulating in
        // (or queued to enter) the ring. If they may fill the ring, through traffic, rx injection and
        // ejection at the D2D node starve each other (deadlock at txbuf/AFIFO >= ~64 with 1 port).
        // With every port active the bound is per link, counted here as reserved minus the txbuf. With fewer
        // ports one physical ring carries several links plus the local flits, so the count is shared
        // (share_ring_count) and the bound is the whole ring.
        if (in_ring_shared_[vc]) {
            if (*in_ring_shared_[vc] >= ring_cap_[vc]) { if (!transit) ++deny_ring_; return false; }
            ++*in_ring_shared_[vc];
        } else if (in_ring(vc) >= ring_cap_[vc]) {
            if (!transit) ++deny_ring_;
            return false;
        }
        ++reserved_[vc];
        return true;
    }
    // Point this link's in-ring counter at the counter of the physical ring it ejects into.
    void share_ring_count(uint32_t vc, uint32_t* shared) { in_ring_shared_[vc] = shared; }
    uint32_t ring_cap(uint32_t vc) const { return ring_cap_[vc]; }
    uint32_t txbuf_size(uint32_t vc) const { return static_cast<uint32_t>(txbuf_[vc].size()); }
    uint32_t in_ring(uint32_t vc) const { return cfg.reserve ? reserved_[vc] - static_cast<uint32_t>(txbuf_[vc].size()) : 0; }
    // Drops the link slot and nothing else. A failed inject gives the shared ring count back itself
    // (release_ring): unlike the per-link count, which is reserved minus the txbuf and so keeps counting a
    // flit that never left, the shared count has no txbuf term.
    void unreserve(uint32_t vc) {
        if (cfg.reserve) --reserved_[vc];
    }
    void release_ring(uint32_t vc) {
        if (cfg.reserve && in_ring_shared_[vc]) --*in_ring_shared_[vc];
    }
    void leave_ring(uint32_t vc) {
        if (cfg.reserve && in_ring_shared_[vc]) --*in_ring_shared_[vc];
    }

    // tx domain, start of cycle: apply credit returns, then serialize.
    void tx_pre() {
        const double now = tx->ticks() * ptx;
        while (!cret_.empty() && cret_.front().ready_ns <= now + 1e-6) {
            ++cr_[cret_.front().vc];
            cret_.pop_front();
        }
        const uint32_t cap = std::max<uint32_t>(kFlitBytes, cfg.bpc);
        acc_ = std::min(acc_ + cfg.bpc, cap);
        uint32_t sent = 0;
        bool waiting = false, blocked = false;
        while (acc_ >= kFlitBytes) {
            int pick = -1;
            for (uint32_t k = 0; k < kVcs; ++k) {
                uint32_t v = (rr_ + k) % kVcs;
                if (txbuf_[v].empty()) continue;
                waiting = true;
                if (cr_[v] > 0) { pick = static_cast<int>(v); break; }
                blocked = true;
            }
            if (pick < 0) break;
            const uint32_t v = static_cast<uint32_t>(pick);
            D2dItem it = txbuf_[v].front();
            txbuf_[v].pop_front();
            --cr_[v];
            acc_ -= kFlitBytes;
            rr_ = (v + 1) % kVcs;
            const double arrive_ns = (tx->ticks() + cfg.lat) * ptx;
            it.arrive = static_cast<uint64_t>(std::ceil(arrive_ns / prx - 1e-6));
            if (!afifo_[v].try_push(it, it.arrive + cfg.sync)) throw std::logic_error(name + ": AFIFO overflow (credit bug)");
            afev_[v].push_back({it.arrive, 1});
            tx->add_d2d_credit(txport, ch_of(v), 1);
            unreserve(v);  // slot only: the ring count left when the flit entered the txbuf (leave_ring)
            if (on_send) on_send(it);  // --- request-grant ---
            ++sent_[v];
            ++sent;
            if (bin_) {  // --- profile --- serialized flits, 500 tx cycles per bin
                const size_t b = tx->ticks() / 500;
                if (bin_->size() <= b) bin_->resize(b + 1, 0);
                (*bin_)[b] += 1;
            }
        }
        if (in_window(now)) {
            ++win_tx_;
            wflits_ += sent;
            if (sent) ++busy_;
            else if (waiting && blocked) ++stall_;
        }
    }

    // tx domain, end of cycle: take what the ring ejected at the D2D node.
    void tx_post() {
        const double now = tx->ticks() * ptx;
        auto& q = tx->d2d_rx(txport);
        while (!q.empty()) {
            D2dFlit f = q.front();
            q.pop_front();
            if (f.channel == 2) throw std::logic_error(name + ": Snp flit on D2D");
            const uint32_t v = vc_of(f.channel);
            if (txbuf_[v].size() >= cfg.txbuf) throw std::logic_error(name + ": txbuf overflow (credit bug)");
            D2dItem it;
            it.txn = f.txn;
            it.opcode = f.opcode;
            it.channel = f.channel;
            txbuf_[v].push_back(it);
            ++in_[v];
            leave_ring(v);  // the flit is out of the ring and in the txbuf
            if (on_leave_ring) on_leave_ring(f.txn, f.channel);  // --- workload ---
            if (on_enter) on_enter(it, now);
        }
        if (in_window(now)) {
            uint64_t occ = 0;
            for (uint32_t v = 0; v < kVcs; ++v) occ += txbuf_[v].size();
            txocc_sum_ += occ;
            txocc_max_ = std::max(txocc_max_, occ);
        }
    }

    // rx domain, start of cycle: pop AFIFO into rxq, then inject into the ring.
    void rx_pre() {
        const uint64_t k = rx->ticks();
        const double now = k * prx;
        for (uint32_t v = 0; v < kVcs; ++v) {
            while (rxq_[v].size() < cfg.rxq && afifo_[v].ready(k)) {
                D2dItem it = afifo_[v].pop();
                afev_[v].push_back({k, -1});
                cret_.push_back({now + cfg.cret() * ptx, v});
                ++popped_[v];
                if (on_pop) on_pop(it, now);
                rxq_[v].push_back(it);
            }
        }
        for (uint32_t v = 0; v < kVcs; ++v) {
            if (rxq_[v].empty()) continue;
            if (forward(*this, rxq_[v].front())) {
                rxq_[v].pop_front();
                ++out_[v];
            } else if (in_window(now)) {
                ++rx_block_;
            }
        }
        if (in_window(now)) {
            ++win_rx_;
            if (win_lo_ == ~0ull) win_lo_ = k;
            win_hi_ = k;
        }
    }

    // AFIFO occupancy statistics. The arrival time of an item depends on the tx domain, which
    // may be stepped after the rx domain inside a batch, so occupancy is integrated from the
    // (arrive, pop) event log after the run instead of being sampled live.
    void finalize() {
        if (final_ || win_lo_ == ~0ull) return;
        final_ = true;
        for (uint32_t v = 0; v < kVcs; ++v) {
            std::sort(afev_[v].begin(), afev_[v].end());
            int64_t occ = 0;
            size_t i = 0;
            for (uint64_t k = win_lo_; k <= win_hi_; ++k) {
                while (i < afev_[v].size() && afev_[v][i].first <= k) occ += afev_[v][i++].second;
                afocc_sum_[v] += static_cast<uint64_t>(occ);
                afocc_max_[v] = std::max<uint64_t>(afocc_max_[v], static_cast<uint64_t>(occ));
            }
        }
    }

    bool idle() const {
        for (uint32_t v = 0; v < kVcs; ++v)
            if (!txbuf_[v].empty() || afifo_[v].size() || !rxq_[v].empty()) return false;
        return true;
    }
    uint64_t buffered() const {
        uint64_t n = 0;
        for (uint32_t v = 0; v < kVcs; ++v) n += txbuf_[v].size() + afifo_[v].size() + rxq_[v].size();
        return n;
    }
    // Stall diagnostics: per VC occupancy, free credits, reservations, node credit.
    std::string dbg() const {
        std::ostringstream os;
        os << name << ":";
        for (uint32_t v = 0; v < kVcs; ++v)
            os << " vc" << v << "[txb " << txbuf_[v].size() << " af " << afifo_[v].size() << " rxq " << rxq_[v].size()
               << " cr " << cr_[v] << " rsv " << reserved_[v] << " nodecr " << tx->d2d_credit(txport, ch_of(v)) << "]";
        os << "\n   txnode" << tx->d2d_dbg(txport) << "\n   rxnode" << rx->d2d_dbg(rxport);
        return os.str();
    }
    uint64_t flits_in() const { return in_[0] + in_[1] + in_[2]; }
    uint64_t flits_out() const { return out_[0] + out_[1] + out_[2]; }
    uint64_t flits_sent() const { return sent_[0] + sent_[1] + sent_[2]; }
    uint64_t busy() const { return busy_; }
    uint64_t stall() const { return stall_; }
    uint64_t afifo_max() const {
        uint64_t m = 0;
        for (uint32_t v = 0; v < kVcs; ++v) m = std::max(m, afocc_max_[v]);
        return m;
    }
    uint64_t txbuf_max() const { return txocc_max_; }
    uint64_t win_tx() const { return win_tx_; }
    // Fraction of serializer capacity (bpc bytes/cycle) used inside the stats window.
    double util() const { return win_tx_ ? double(wflits_) * kFlitBytes / (double(cfg.bpc) * win_tx_) : 0.0; }

    // in = out + buffered per VC; credits: free + returning + in AFIFO (incl. pipe) = total.
    bool conserved(std::string* why) const {
        bool ok = true;
        std::ostringstream os;
        for (uint32_t v = 0; v < kVcs; ++v) {
            uint64_t buf = txbuf_[v].size() + afifo_[v].size() + rxq_[v].size();
            if (in_[v] != out_[v] + buf) { ok = false; os << "vc" << v << " flits " << in_[v] << "!=" << out_[v] << "+" << buf << " "; }
            uint64_t ret = 0;
            for (const auto& c : cret_) ret += c.vc == v;
            if (cr_[v] + ret + afifo_[v].size() != cfg.cr()) { ok = false; os << "vc" << v << " credits " << cr_[v] << "+" << ret << "+" << afifo_[v].size() << "!=" << cfg.cr() << " "; }
        }
        if (why) *why = os.str();
        return ok;
    }

    // --- workload --- why an rx inject failed: 0 the ring cap, 1 no free ring slot, 2 the onward link. Not hashed.
    void set_bins(std::vector<uint64_t>* b) { bin_ = b; }  // --- profile ---
    void note_rx_fail(uint32_t why) { ++rx_fail_[why]; }
    uint32_t rxq_size(uint32_t vc) const { return static_cast<uint32_t>(rxq_[vc].size()); }  // --- cap where ---

    void hash_into(uint64_t& h) const {
        auto mix = [&](uint64_t v) { h ^= v; h *= 1099511628211ull; };
        for (uint32_t v = 0; v < kVcs; ++v) {
            mix(in_[v]); mix(sent_[v]); mix(out_[v]); mix(afocc_max_[v]); mix(afocc_sum_[v]);
        }
        mix(busy_); mix(wflits_); mix(stall_); mix(txocc_sum_); mix(txocc_max_); mix(rx_block_);
    }

    std::string json() const {
        uint64_t afmax = 0, afsum = 0;
        for (uint32_t v = 0; v < kVcs; ++v) { afmax = std::max(afmax, afocc_max_[v]); afsum += afocc_sum_[v]; }
        std::ostringstream js;
        js << "{\"name\": \"" << name << "\", \"tx\": " << tx->id() << ", \"rx\": " << rx->id()
           << ", \"txport\": " << txport << ", \"rxport\": " << rxport
           << ", \"flits\": " << flits_sent() << ", \"flits_vc\": [" << sent_[0] << ", " << sent_[1] << ", " << sent_[2] << "]"
           << ", \"in\": " << flits_in() << ", \"out\": " << flits_out() << ", \"buffered\": " << buffered()
           << ", \"win_cycles\": " << win_tx_ << ", \"busy\": " << busy_
           << ", \"win_flits\": " << wflits_ << ", \"util\": " << util()
           << ", \"tx_stall\": " << stall_ << ", \"tx_stall_frac\": " << (win_tx_ ? double(stall_) / win_tx_ : 0.0)
           << ", \"txbuf_avg\": " << (win_tx_ ? double(txocc_sum_) / win_tx_ : 0.0) << ", \"txbuf_max\": " << txocc_max_
           << ", \"afifo_avg\": " << (win_rx_ ? double(afsum) / win_rx_ : 0.0) << ", \"afifo_max\": " << afmax
           << ", \"rx_inject_blocked\": " << rx_block_
           << ", \"rx_fail_cap\": " << rx_fail_[0] << ", \"rx_fail_slot\": " << rx_fail_[1]
           << ", \"rx_fail_link\": " << rx_fail_[2]
           << ", \"reserve_deny_txbuf\": " << deny_txbuf_ << ", \"reserve_deny_ring\": " << deny_ring_ << "}";
        return js.str();
    }

 private:
    struct CredRet {
        double ready_ns;
        uint32_t vc;
    };
    bool in_window(double ns) const { return ns >= cfg.stat_lo_ns - 1e-6 && ns <= cfg.stat_hi_ns + 1e-6; }

    std::deque<D2dItem> txbuf_[kVcs];
    std::deque<D2dItem> rxq_[kVcs];
    Afifo<D2dItem> afifo_[kVcs];
    std::vector<std::pair<uint64_t, int>> afev_[kVcs];  // (rx tick, +1 arrive / -1 pop)
    uint64_t win_lo_ = ~0ull, win_hi_ = 0;
    bool final_ = false;
    std::deque<CredRet> cret_;
    uint32_t cr_[kVcs] = {};
    uint32_t reserved_[kVcs] = {};
    uint32_t ring_cap_[kVcs] = {};
    uint32_t* in_ring_shared_[kVcs] = {};   // set only when rings are shared (reduced ports)
    uint32_t acc_ = 0;
    uint32_t rr_ = 0;
    uint64_t in_[kVcs] = {}, sent_[kVcs] = {}, popped_[kVcs] = {}, out_[kVcs] = {};
    uint64_t wflits_ = 0, busy_ = 0, stall_ = 0, win_tx_ = 0, win_rx_ = 0, rx_block_ = 0;
    uint64_t rx_fail_[3] = {};  // --- workload --- cap, no slot, onward link
    uint64_t deny_txbuf_ = 0, deny_ring_ = 0;  // --- transit --- new-injection reserves refused, by the txbuf and by the ring cap

    std::vector<uint64_t>* bin_ = nullptr;  // --- profile --- serialized flits per 500 cycles, not hashed
    uint64_t txocc_sum_ = 0, txocc_max_ = 0;
    uint64_t afocc_sum_[kVcs] = {}, afocc_max_[kVcs] = {};
};

}  // namespace r4

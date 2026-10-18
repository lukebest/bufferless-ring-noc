#pragma once
#include "Afifo.h"
#include "Endpoint.h"
#include <algorithm>
#include <array>
#include <cstdint>
#include <deque>
#include <map>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

namespace soc_sim {

struct MuxLinkStats {
    uint64_t enqueued = 0;
    uint64_t delivered = 0;
    uint64_t dropped = 0;
    std::string name;
};

class Mux3dio {
 public:
    // noc_setup mux3dio.cfg: rx/tx buffer 5, pipe 20, p_frequency 2.5.
    // Afifo.cfg: latency 6, depth 15 on each side of the link.
    // topology.md 4.1: link width is "typically 32B", so a 64B beat takes 2 cycles.
    uint32_t rx_tx_buffer = 5;
    uint32_t pipe_delay = 20;
    uint32_t afifo_latency = 6;
    uint32_t afifo_depth = 15;
    uint32_t resource_pool_size = 2048; // parsed, not modeled (semantics not in the docs)
    uint32_t interleave_size = 512;     // parsed, not modeled
    uint32_t bytes_per_cycle = 32;
    uint64_t now = 0;

    // DAT re-flitization. The top die carries 64 B DAT flits, the bottom die carries
    // bottom_flit_bytes (128 B by default). Both Afifo DAT queues (dat_ab, dat_ba) hold TOP-side
    // 64 B flits, so their depth (5 + 20 + 15 = 40) is the same number of bytes as before:
    //   bottom->top: one bottom flit is split on entry into `ratio` top flits (one link slot each,
    //                the later halves arrive 2 mux cycles apart); the link is busy 128/32 = 4 cycles.
    //   top->bottom: top flits are merged at the bottom end; every `ratio`-th flit of a txn
    //                releases one bottom flit. The link is busy 64/32 = 2 cycles per top flit.
    // Req/Rsp/Snp are single-flit messages and keep the 2-cycle slot. ratio 1 = the old model.
    uint32_t bottom_flit_bytes = kBeatBytes;
    uint32_t dat_ratio() const { return std::max<uint32_t>(1, bottom_flit_bytes / kBeatBytes); }
    uint32_t cycles_for(uint32_t bytes) const {
        return std::max<uint32_t>(1, (bytes + bytes_per_cycle - 1) / bytes_per_cycle);
    }

    // alw (adaptive link window) congestion mark. mode 0 = off (no code runs, bit-identical).
    // 1 = occ: mark a read DAT flit when the bottom->top DAT FIFO holds >= alw_k flits after the push.
    // 2 = bp : mark when the bottom-side DAT queue that feeds the link is still non-empty after the pop.
    // 3 = either. alw_multi: mark only while >= 2 distinct top-die cores issued read REQs through
    // this link within the last two epochs (two 10-bit bitmaps, swapped every alw_epoch mux cycles).
    // The mark is kept in a per-txn-id table that the AIC-side window logic reads at completion
    // (fallback of the plan: not carried on the flit).
    uint32_t alw_mode = 0;
    uint32_t alw_k = 32;
    uint32_t alw_bp_k = 1;  // bp: mark if >= this many flits still wait in the bottom-side queue (rx depth 5)
    bool alw_multi = false;
    uint64_t alw_epoch = 250;  // mux cycles (0.4 ns)
    const std::unordered_map<uint32_t, uint32_t>* port_to_core = nullptr;
    std::vector<uint8_t> alw_mark_tab;
    uint64_t alw_dat_seen = 0;
    uint64_t alw_dat_marked = 0;
    uint64_t alw_dat_multi_gated = 0;

    // lw: per-link read in-flight at the top-side 3DIO for the adaptive dstwin variants.
    // mode 0 = off (no code runs, bit-identical). A read is in flight from its REQ entering the
    // link top->bottom until its last top-side DAT flit leaves the link toward the top die.
    //   1 = gate : congestion bit, set at >= lw_thi reads in flight, cleared at <= lw_tlo
    //   2 = share: fair-share window max(lw_wmin, lw_cap / N), N = cores with reads in flight
    //   3 = pool : a REQ flagged kLwBorrow needs one of lw_pool credits. Without one the 3DIO
    //              consumes it and returns RetryAck; a freed credit is reserved for the next
    //              waiting SrcID (round robin) and sent as PCrdGrant. A REQ flagged kLwPcrd
    //              (the re-send) uses the credit reserved for it.
    // 1/2 write the value into lw_tab[txnid] when the last DAT flit leaves the link (models a
    // field on that flit; 0 = no value). The flags ride in REQ opcode bits the HA ignores.
    static constexpr uint32_t kLwBorrow = 0x100;
    static constexpr uint32_t kLwPcrd = 0x200;
    static constexpr size_t kLwOutCap = 8;  // RetryAck/PCrdGrant queue before REQ screening stalls
    uint32_t lw_mode = 0;
    uint32_t lw_thi = 64;
    uint32_t lw_tlo = 40;
    uint32_t lw_cap = 48;
    uint32_t lw_wmin = 12;
    uint32_t lw_pool = 48;
    std::vector<uint8_t> lw_tab;
    uint64_t lw_reads = 0;
    uint64_t lw_borrowed = 0;
    uint64_t lw_retry = 0;
    uint64_t lw_grant = 0;
    uint64_t lw_cong_marks = 0;
    uint32_t lw_inflight_max = 0;
    uint32_t lw_pool_max = 0;
    uint32_t lw_wait_max = 0;
    uint64_t lw_pool_over = 0;  // borrowed REQs admitted beyond lw_pool (must stay 0)

    struct Link {
        Endpoint* a = nullptr;
        Endpoint* b = nullptr;
        // Bottom daw: one 3DIO idx has an H-ring port (b) and a V-ring port (b2) on one link.
        Endpoint* b2 = nullptr;
        uint32_t top_die = 0;
        uint32_t rr_b = 0;
        Afifo<chi_interface::CHIReqInfo> req_ab, req_ba;
        Afifo<chi_interface::CHIRspInfo> rsp_ab, rsp_ba;
        Afifo<chi_interface::CHISnpInfo> snp_ab, snp_ba;
        Afifo<chi_interface::CHIDatInfo> dat_ab, dat_ba;
        uint64_t busy_ab[4] = {};
        uint64_t busy_ba[4] = {};
        // top->bottom DAT merge state (only used when dat_ratio() > 1)
        std::unordered_map<uint32_t, uint32_t> merge_cnt;
        std::deque<chi_interface::CHIDatInfo> merged_out;
        // alw multi-core detector: current/previous epoch bitmaps over core ranks (<256).
        std::array<uint64_t, 4> alw_cur{}, alw_prev{};
        uint64_t alw_epoch_start = 0;
        uint64_t alw_marks = 0;
        uint64_t alw_dat = 0;
        struct LwTxn {
            uint32_t beats = 0;  // top-side DAT flits still to leave the link
            uint32_t core = 0;
            bool borrowed = false;
        };
        uint32_t lw_idx = 0;  // link index on the top die (Dio port 0x50 + idx)
        std::unordered_map<uint32_t, LwTxn> lw_txn;
        std::unordered_map<uint32_t, uint32_t> lw_core;  // core rank -> reads in flight
        uint32_t lw_inflight = 0;
        bool lw_cong = false;
        uint32_t lw_pool_used = 0;  // borrowed reads in flight + credits reserved by PCrdGrant
        std::map<uint32_t, uint32_t> lw_wait;  // SrcID -> RetryAcks not yet granted
        uint32_t lw_wait_n = 0;
        uint32_t lw_rr = 0;  // SrcID of the last PCrdGrant
        std::deque<chi_interface::CHIRspInfo> lw_out;
        MuxLinkStats stats;
    };
    std::vector<Link> links;

    // tx buffer + pipe + one AFIFO. The far-side AFIFO is the latency term;
    // its storage is the destination 3DIO ingress (rx buffer 5).
    uint32_t occupancy() const { return rx_tx_buffer + pipe_delay + afifo_depth; }
    uint32_t hop_delay() const { return pipe_delay + 2 * afifo_latency; }
    uint32_t beat_cycles() const {
        return std::max<uint32_t>(1, (kBeatBytes + bytes_per_cycle - 1) / bytes_per_cycle);
    }

    void add_pair(Endpoint* a, Endpoint* b, std::string name, Endpoint* b2 = nullptr,
                  uint32_t top_die = 0) {
        Link link;
        link.a = a;
        link.b = b;
        link.b2 = b2;
        link.top_die = top_die;
        link.lw_idx = a ? (a->raw_port - 0x50) % chi_interface::kTop3dioPerDie : 0;
        link.stats.name = std::move(name);
        auto set = [&](auto& fifo) {
            fifo.latency = hop_delay();
            fifo.depth = occupancy();
        };
        set(link.req_ab); set(link.req_ba);
        set(link.rsp_ab); set(link.rsp_ba);
        set(link.snp_ab); set(link.snp_ba);
        set(link.dat_ab); set(link.dat_ba);
        links.push_back(std::move(link));
    }

    void tick() {
        ++now;
        for (auto& link : links) {
            pump_from(link.a, link, true);
            if (link.b2) {
                // Both bottom ports share the link; alternate which one feeds it first.
                Endpoint* first = (link.rr_b & 1u) ? link.b2 : link.b;
                Endpoint* second = (link.rr_b & 1u) ? link.b : link.b2;
                pump_from(first, link, false);
                pump_from(second, link, false);
                ++link.rr_b;
            } else {
                pump_from(link.b, link, false);
            }
            deliver(link);
        }
    }

 private:
    void pump_from(Endpoint* src, Link& link, bool ab) {
        if (!src) return;
        // bottom->top DAT with 128 B bottom flits: split into top flits on entry (see dat_ratio()).
        auto take_dat_split = [&](auto& q, auto& fifo, uint64_t& busy) {
            const uint32_t ratio = dat_ratio();
            fifo.depth = occupancy();
            if (q.empty() || fifo.size() + ratio > occupancy() || now < busy) return;
            const auto flit = q.front();
            for (uint32_t k = 0; k < ratio; ++k) {
                const uint64_t ready = now + hop_delay() + uint64_t(k) * beat_cycles();
                if (!fifo.try_push(flit, ready)) return;
            }
            // One mark per bottom flit; the txn is congested if any of its flits was marked.
            if (alw_mode != 0 || alw_multi) alw_observe(link, ab, 3, flit, fifo.size(), q.size() - 1);
            q.pop_front();
            busy = now + cycles_for(bottom_flit_bytes);
            link.stats.enqueued += ratio;
        };
        auto take_one = [&](uint32_t ch, auto& q, auto& fifo, uint64_t& busy) {
            fifo.depth = occupancy();
            const uint32_t held_merged =
                (ch == 3 && ab) ? static_cast<uint32_t>(link.merged_out.size()) * dat_ratio() : 0;
            if (q.empty() || fifo.size() + held_merged >= occupancy() || now < busy) return;
            if (!fifo.try_push(q.front(), now + hop_delay())) return;
            if (alw_mode != 0 || alw_multi) alw_observe(link, ab, ch, q.front(), fifo.size(), q.size() - 1);
            if (lw_mode != 0 && ab && ch == 0) lw_req_in(link, q.front());
            q.pop_front();
            busy = now + beat_cycles();
            ++link.stats.enqueued;
        };
        if (ab) {
            if (lw_mode != 3 || lw_screen(link, src->ingress_req))
                take_one(0, src->ingress_req, link.req_ab, link.busy_ab[0]);
            take_one(1, src->ingress_rsp, link.rsp_ab, link.busy_ab[1]);
            take_one(2, src->ingress_snp, link.snp_ab, link.busy_ab[2]);
            take_one(3, src->ingress_dat, link.dat_ab, link.busy_ab[3]);
        } else {
            take_one(0, src->ingress_req, link.req_ba, link.busy_ba[0]);
            take_one(1, src->ingress_rsp, link.rsp_ba, link.busy_ba[1]);
            take_one(2, src->ingress_snp, link.snp_ba, link.busy_ba[2]);
            if (dat_ratio() > 1) take_dat_split(src->ingress_dat, link.dat_ba, link.busy_ba[3]);
            else take_one(3, src->ingress_dat, link.dat_ba, link.busy_ba[3]);
        }
    }

    void alw_roll(Link& link) {
        if (now - link.alw_epoch_start < alw_epoch) return;
        if (now - link.alw_epoch_start >= 2 * alw_epoch) link.alw_prev = {};
        else link.alw_prev = link.alw_cur;
        link.alw_cur = {};
        link.alw_epoch_start = now;
    }
    bool alw_multi_active(Link& link) {
        alw_roll(link);
        int n = 0;
        for (int i = 0; i < 4; ++i) n += __builtin_popcountll(link.alw_cur[i] | link.alw_prev[i]);
        return n >= 2;
    }
    // Called once per flit accepted into a link FIFO. fifo_after = FIFO size after the push,
    // queue_left = flits still waiting in the sending endpoint's ingress queue for this channel.
    template <class F>
    void alw_observe(Link& link, bool ab, uint32_t ch, const F& flit, uint32_t fifo_after,
                     size_t queue_left) {
        if (ab && ch == 0) {
            // REQ top->bottom: remember which core asked (reads only).
            if (alw_multi && flit.flit_opcode == 0 && port_to_core) {
                auto it = port_to_core->find(flit.flit_srcid);
                if (it != port_to_core->end()) {
                    alw_roll(link);
                    link.alw_cur[(it->second >> 6) & 3] |= 1ull << (it->second & 63);
                }
            }
            return;
        }
        if (ab || ch != 3 || alw_mode == 0) return;
        ++alw_dat_seen;
        ++link.alw_dat;
        bool mark = false;
        if (alw_mode == 1 || alw_mode == 3) mark = fifo_after >= alw_k;
        if (alw_mode == 2 || alw_mode == 3) mark = mark || queue_left >= alw_bp_k;
        if (mark && alw_multi && !alw_multi_active(link)) {
            mark = false;
            ++alw_dat_multi_gated;
        }
        if (!mark) return;
        const uint32_t id = flit.flit_txnid;
        if (id >= alw_mark_tab.size()) alw_mark_tab.resize(std::max<size_t>(id + 1, alw_mark_tab.size() * 2), 0);
        alw_mark_tab[id] = 1;
        ++alw_dat_marked;
        ++link.alw_marks;
    }

    void lw_level(Link& link) {
        if (link.lw_inflight >= lw_thi) link.lw_cong = true;
        else if (link.lw_inflight <= lw_tlo) link.lw_cong = false;
    }
    // pool: the borrowed REQ at the head of the top-side ingress finds no credit -> RetryAck.
    // Returns true if the head may enter the link this cycle; a retry uses up the cycle's REQ slot.
    bool lw_screen(Link& link, std::deque<chi_interface::CHIReqInfo>& q) {
        if (q.empty()) return true;
        const auto& f = q.front();
        if (!(f.flit_opcode & kLwBorrow) || (f.flit_opcode & kLwPcrd) || link.lw_pool_used < lw_pool)
            return true;
        if (link.lw_out.size() >= kLwOutCap) return false;
        chi_interface::CHIRspInfo r{};
        r.flit_srcid = link.a->encoded_port;
        r.flit_tgtid = f.flit_srcid;
        r.flit_txnid = f.flit_txnid;
        r.flit_addr = f.flit_addr;
        r.flit_opcode = Endpoint::kRetryAckOp;
        link.lw_out.push_back(r);
        ++link.lw_wait[f.flit_srcid];
        lw_wait_max = std::max(lw_wait_max, ++link.lw_wait_n);
        ++lw_retry;
        q.pop_front();
        return false;
    }
    void lw_grant_next(Link& link) {
        if (link.lw_wait.empty() || link.lw_pool_used >= lw_pool) return;
        auto it = link.lw_wait.upper_bound(link.lw_rr);
        if (it == link.lw_wait.end()) it = link.lw_wait.begin();
        chi_interface::CHIRspInfo g{};
        g.flit_srcid = link.a->encoded_port;
        g.flit_tgtid = it->first;
        g.flit_txnid = link.lw_idx;
        g.flit_opcode = Endpoint::kPCrdGrantOp;
        link.lw_out.push_back(g);
        ++link.lw_pool_used;
        link.lw_rr = it->first;
        if (--it->second == 0) link.lw_wait.erase(it);
        --link.lw_wait_n;
        ++lw_grant;
    }
    // A read REQ entered the link top->bottom.
    void lw_req_in(Link& link, const chi_interface::CHIFlitFields& f) {
        if ((f.flit_opcode & 0xffu) != 0) return;
        Link::LwTxn x;
        x.beats = f.flit_paid ? f.flit_paid : 1;
        if (lw_mode == 2 && port_to_core) {
            auto it = port_to_core->find(f.flit_srcid);
            x.core = it == port_to_core->end() ? ~0u : it->second;
            ++link.lw_core[x.core];
        }
        if (lw_mode == 3 && (f.flit_opcode & (kLwBorrow | kLwPcrd))) {
            x.borrowed = true;
            ++lw_borrowed;
            if (!(f.flit_opcode & kLwPcrd)) ++link.lw_pool_used;
            lw_pool_max = std::max(lw_pool_max, link.lw_pool_used);
            if (link.lw_pool_used > lw_pool) ++lw_pool_over;
        }
        link.lw_txn[f.flit_txnid] = x;
        lw_inflight_max = std::max(lw_inflight_max, ++link.lw_inflight);
        ++lw_reads;
        lw_level(link);
    }
    // A top-side DAT flit left the link toward the top die.
    void lw_dat_out(Link& link, uint32_t id) {
        auto it = link.lw_txn.find(id);
        if (it == link.lw_txn.end() || --it->second.beats) return;
        const Link::LwTxn x = it->second;
        link.lw_txn.erase(it);
        if (lw_mode == 1 || lw_mode == 2) {
            uint8_t v = 0;
            if (lw_mode == 1) {
                v = link.lw_cong ? 2 : 1;
                if (link.lw_cong) ++lw_cong_marks;
            } else {
                const uint32_t n = std::max<uint32_t>(1, static_cast<uint32_t>(link.lw_core.size()));
                v = static_cast<uint8_t>(std::min<uint32_t>(255, std::max(lw_wmin, lw_cap / n)));
            }
            if (id >= lw_tab.size()) lw_tab.resize(std::max<size_t>(id + 1, lw_tab.size() * 2), 0);
            lw_tab[id] = v;
        }
        if (lw_mode == 2) {
            auto c = link.lw_core.find(x.core);
            if (c != link.lw_core.end() && --c->second == 0) link.lw_core.erase(c);
        }
        --link.lw_inflight;
        lw_level(link);
        if (x.borrowed) {
            --link.lw_pool_used;
            lw_grant_next(link);
        }
    }

    static Endpoint* bottom_for(const Link& link, uint32_t tgt) {
        if (!link.b2) return link.b;
        uint32_t raw = tgt & 0xffffu;
        uint32_t part = (raw >= 0x200 && raw < 0x260) ? (raw - 0x200) / chi_interface::kHaPerPartition : 0;
        return chi_interface::ha_3dio_route(part, link.top_die).port_idx ? link.b2 : link.b;
    }

    template <class T, class Send>
    void pop_one(Afifo<T>& fifo, Endpoint* dst, Send send, MuxLinkStats& stats) {
        if (!fifo.ready(now)) return;
        auto flit = fifo.pop();
        Endpoint::reset_route(flit);
        if (send(dst, flit)) ++stats.delivered;
        else fifo.push_front(flit, now);
    }
    template <class T, class Send>
    void pop_down(Afifo<T>& fifo, const Link& link, Send send, MuxLinkStats& stats) {
        if (!fifo.ready(now)) return;
        auto flit = fifo.pop();
        Endpoint* dst = bottom_for(link, flit.flit_tgtid);
        Endpoint::reset_route(flit);
        if (send(dst, flit)) ++stats.delivered;
        else fifo.push_front(flit, now);
    }
    // top->bottom DAT with 128 B bottom flits: the first `ratio`-1 flits of a txn are absorbed, the
    // last releases one merged bottom flit. A merged flit that cannot be sent stays in merged_out
    // and stalls further pops (it still counts against the FIFO depth in pump_from).
    void merge_dat_ab(Link& link) {
        auto try_out = [&]() {
            if (link.merged_out.empty()) return;
            auto flit = link.merged_out.front();
            Endpoint* dst = bottom_for(link, flit.flit_tgtid);
            Endpoint::reset_route(flit);
            if (dst->try_send_dat(flit)) link.merged_out.pop_front();
        };
        try_out();
        if (!link.merged_out.empty() || !link.dat_ab.ready(now)) return;
        auto flit = link.dat_ab.pop();
        ++link.stats.delivered;
        const uint32_t ratio = dat_ratio();
        uint32_t& cnt = link.merge_cnt[flit.flit_txnid];
        if (++cnt < ratio) return;
        link.merge_cnt.erase(flit.flit_txnid);
        link.merged_out.push_back(flit);
        try_out();
    }
    void deliver(Link& link) {
        pop_down(link.req_ab, link, [](Endpoint* e, auto f) { return e->try_send_req(f); }, link.stats);
        pop_down(link.rsp_ab, link, [](Endpoint* e, auto f) { return e->try_send_rsp(f); }, link.stats);
        pop_down(link.snp_ab, link, [](Endpoint* e, auto f) { return e->try_send_snp(f); }, link.stats);
        if (dat_ratio() > 1) merge_dat_ab(link);
        else pop_down(link.dat_ab, link, [](Endpoint* e, auto f) { return e->try_send_dat(f); }, link.stats);
        pop_one(link.req_ba, link.a, [](Endpoint* e, auto f) { return e->try_send_req(f); }, link.stats);
        // The 3DIO's own RetryAck/PCrdGrant take the top-side Rsp injection slot first.
        if (!link.lw_out.empty() && link.a->try_send_rsp(link.lw_out.front())) link.lw_out.pop_front();
        else pop_one(link.rsp_ba, link.a, [](Endpoint* e, auto f) { return e->try_send_rsp(f); }, link.stats);
        pop_one(link.snp_ba, link.a, [](Endpoint* e, auto f) { return e->try_send_snp(f); }, link.stats);
        if (lw_mode != 0) {
            if (!link.dat_ba.ready(now)) return;
            auto flit = link.dat_ba.pop();
            const uint32_t id = flit.flit_txnid;
            Endpoint::reset_route(flit);
            if (link.a->try_send_dat(flit)) {
                ++link.stats.delivered;
                lw_dat_out(link, id);
            } else {
                link.dat_ba.push_front(flit, now);
            }
        } else {
            pop_one(link.dat_ba, link.a, [](Endpoint* e, auto f) { return e->try_send_dat(f); }, link.stats);
        }
    }
};

} // namespace soc_sim

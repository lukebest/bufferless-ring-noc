#pragma once
#include "Afifo.h"
#include "Endpoint.h"
#include "LinkBusyWindow.h"
#include <algorithm>
#include <array>
#include <cstdint>
#include <deque>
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
    // lbw (alw_sig 4): per-link owed-read-beat counter on the top side; stamps CBusy on read DAT
    // going up. Off = no code runs (bit-identical).
    bool lbw_on = false;
    lbw::Params lbw_p;
    uint64_t lbw_dat_seen = 0;
    uint64_t lbw_level_cnt[4] = {};
    uint32_t lbw_owed_max = 0;
    // pcb wgate 2: per-link owed write-data counter on the top side (write REQ down +beats, write DAT
    // down -1 per beat); stamps CBusy on every RSP going up. Off = no code runs.
    bool lbw_wr = false;
    lbw::Params lbw_wp;  // lbw_p with the write threshold (wt1) in place of t1
    uint32_t lbw_wowed_max = 0;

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
        lbw::DioMonitor lbw_mon;
        lbw::DioMonitor lbw_wmon;
        uint64_t lbw_owed_sum = 0;  // sum over mux cycles of owed beats (diagnostic)
        uint64_t dat_up = 0, dat_down = 0;  // top-sized (64 B) DAT flits that entered the link, per direction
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
            if (lbw_on) link.lbw_owed_sum += link.lbw_mon.owed_beats();
        }
        if (lbw_on) ++lbw_ticks;
    }
    uint64_t lbw_ticks = 0;

 private:
    void pump_from(Endpoint* src, Link& link, bool ab) {
        if (!src) return;
        // bottom->top DAT with 128 B bottom flits: split into top flits on entry (see dat_ratio()).
        auto take_dat_split = [&](auto& q, auto& fifo, uint64_t& busy) {
            // flit_paid below the ratio: a short transaction, only that many top beats are valid.
            const uint32_t paid = q.empty() ? 0 : q.front().flit_paid;
            const uint32_t ratio = (paid && paid < dat_ratio()) ? paid : dat_ratio();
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
            busy = now + cycles_for(ratio * kBeatBytes);
            link.stats.enqueued += ratio;
            link.dat_up += ratio;
        };
        auto take_one = [&](uint32_t ch, auto& q, auto& fifo, uint64_t& busy) {
            fifo.depth = occupancy();
            const uint32_t held_merged =
                (ch == 3 && ab) ? static_cast<uint32_t>(link.merged_out.size()) * dat_ratio() : 0;
            if (q.empty() || fifo.size() + held_merged >= occupancy() || now < busy) return;
            if (!fifo.try_push(q.front(), now + hop_delay())) return;
            if (alw_mode != 0 || alw_multi) alw_observe(link, ab, ch, q.front(), fifo.size(), q.size() - 1);
            // lbw: a read REQ going down adds the beats it will bring back (flit_paid, 64 B beats).
            if (lbw_on && ab && ch == 0 && q.front().flit_opcode == 0)
                link.lbw_mon.on_read_req(lbw_p, q.front().flit_paid ? q.front().flit_paid : 1);
            if (lbw_wr && ab && ch == 0 && q.front().flit_opcode != 0) {
                link.lbw_wmon.on_read_req(lbw_wp, q.front().flit_paid ? q.front().flit_paid : 1);
                lbw_wowed_max = std::max(lbw_wowed_max, link.lbw_wmon.owed_beats());
            }
            if (lbw_wr && ab && ch == 3) link.lbw_wmon.on_read_dat();
            q.pop_front();
            busy = now + beat_cycles();
            ++link.stats.enqueued;
            if (ch == 3) ++(ab ? link.dat_down : link.dat_up);
        };
        if (ab) {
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
        const uint32_t ratio =
            (flit.flit_paid && flit.flit_paid < dat_ratio()) ? flit.flit_paid : dat_ratio();
        uint32_t& cnt = link.merge_cnt[flit.flit_txnid];
        if (++cnt < ratio) return;
        link.merge_cnt.erase(flit.flit_txnid);
        link.merged_out.push_back(flit);
        try_out();
    }
    // lbw: read DAT leaving the link into the top ring. Stamp CBusy from the link's owed count; the
    // beat is retired only if the top 3DIO port takes it (otherwise the flit is retried unchanged).
    void pop_dat_up_lbw(Link& link) {
        if (!link.dat_ba.ready(now)) return;
        auto flit = link.dat_ba.pop();
        Endpoint::reset_route(flit);
        const uint32_t orig = flit.flit_cbusy;
        const uint32_t lv = link.lbw_mon.stamp(lbw_p, orig);
        flit.flit_cbusy = lv;
        if (link.a->try_send_dat(flit)) {
            ++link.stats.delivered;
            ++lbw_dat_seen;
            ++lbw_level_cnt[lv & 3];
            lbw_owed_max = std::max(lbw_owed_max, link.lbw_mon.owed_beats());
            link.lbw_mon.on_read_dat();
        } else {
            flit.flit_cbusy = orig;
            link.dat_ba.push_front(flit, now);
        }
    }
    void deliver(Link& link) {
        pop_down(link.req_ab, link, [](Endpoint* e, auto f) { return e->try_send_req(f); }, link.stats);
        pop_down(link.rsp_ab, link, [](Endpoint* e, auto f) { return e->try_send_rsp(f); }, link.stats);
        pop_down(link.snp_ab, link, [](Endpoint* e, auto f) { return e->try_send_snp(f); }, link.stats);
        if (dat_ratio() > 1) merge_dat_ab(link);
        else pop_down(link.dat_ab, link, [](Endpoint* e, auto f) { return e->try_send_dat(f); }, link.stats);
        pop_one(link.req_ba, link.a, [](Endpoint* e, auto f) { return e->try_send_req(f); }, link.stats);
        if (lbw_wr) {
            const uint32_t lv = lbw::level_of(lbw_wp, link.lbw_wmon.owed_beats());
            pop_one(link.rsp_ba, link.a, [lv](Endpoint* e, auto f) { f.flit_cbusy = lv; return e->try_send_rsp(f); },
                    link.stats);
        } else {
            pop_one(link.rsp_ba, link.a, [](Endpoint* e, auto f) { return e->try_send_rsp(f); }, link.stats);
        }
        pop_one(link.snp_ba, link.a, [](Endpoint* e, auto f) { return e->try_send_snp(f); }, link.stats);
        if (lbw_on) pop_dat_up_lbw(link);
        else pop_one(link.dat_ba, link.a, [](Endpoint* e, auto f) { return e->try_send_dat(f); }, link.stats);
    }
};

} // namespace soc_sim

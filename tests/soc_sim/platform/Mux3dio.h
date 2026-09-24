#pragma once
#include "Afifo.h"
#include "Endpoint.h"
#include <cstdint>
#include <string>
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
        }
    }

 private:
    void pump_from(Endpoint* src, Link& link, bool ab) {
        if (!src) return;
        auto take_one = [&](uint32_t ch, auto& q, auto& fifo, uint64_t& busy) {
            fifo.depth = occupancy();
            if (q.empty() || fifo.size() >= occupancy() || now < busy) return;
            if (!fifo.try_push(q.front(), now + hop_delay())) return;
            q.pop_front();
            busy = now + beat_cycles();
            ++link.stats.enqueued;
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
            take_one(3, src->ingress_dat, link.dat_ba, link.busy_ba[3]);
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
    void deliver(Link& link) {
        pop_down(link.req_ab, link, [](Endpoint* e, auto f) { return e->try_send_req(f); }, link.stats);
        pop_down(link.rsp_ab, link, [](Endpoint* e, auto f) { return e->try_send_rsp(f); }, link.stats);
        pop_down(link.snp_ab, link, [](Endpoint* e, auto f) { return e->try_send_snp(f); }, link.stats);
        pop_down(link.dat_ab, link, [](Endpoint* e, auto f) { return e->try_send_dat(f); }, link.stats);
        pop_one(link.req_ba, link.a, [](Endpoint* e, auto f) { return e->try_send_req(f); }, link.stats);
        pop_one(link.rsp_ba, link.a, [](Endpoint* e, auto f) { return e->try_send_rsp(f); }, link.stats);
        pop_one(link.snp_ba, link.a, [](Endpoint* e, auto f) { return e->try_send_snp(f); }, link.stats);
        pop_one(link.dat_ba, link.a, [](Endpoint* e, auto f) { return e->try_send_dat(f); }, link.stats);
    }
};

} // namespace soc_sim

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
    // Hardware mux3dio.cfg: rx/tx bounce 5, pipe 20; CDC AFIFO depth 15 / latency 6.
    // The 20-stage pipe is a shift register (occupancy 20), not extra delay on a
    // 5-deep FIFO. That artifact capped each link at ~0.19 flit/tick.
    uint32_t rx_tx_buffer = 5;
    uint32_t pipe_delay = 20;
    uint32_t afifo_latency = 6;
    uint32_t afifo_depth = 15;
    uint32_t resource_pool_size = 2048;
    uint32_t interleave_size = 512;
    uint64_t now = 0;

    struct Link {
        Endpoint* a = nullptr;
        Endpoint* b = nullptr;
        Afifo<chi_interface::CHIReqInfo> req_ab, req_ba;
        Afifo<chi_interface::CHIRspInfo> rsp_ab, rsp_ba;
        Afifo<chi_interface::CHISnpInfo> snp_ab, snp_ba;
        Afifo<chi_interface::CHIDatInfo> dat_ab, dat_ba;
        MuxLinkStats stats;
    };
    std::vector<Link> links;

    uint32_t occupancy() const { return pipe_delay + afifo_depth + 2 * rx_tx_buffer; }
    uint32_t hop_delay() const { return pipe_delay + afifo_latency; }

    void add_pair(Endpoint* a, Endpoint* b, std::string name) {
        Link link;
        link.a = a;
        link.b = b;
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
            pump_from(link.b, link, false);
            deliver(link);
        }
    }

 private:
    void pump_from(Endpoint* src, Link& link, bool ab) {
        if (!src) return;
        auto take_one = [&](auto& q, auto& fifo) {
            fifo.depth = occupancy();
            if (q.empty() || fifo.size() >= occupancy()) return;
            if (!fifo.try_push(q.front(), now + hop_delay())) return;
            q.pop_front();
            ++link.stats.enqueued;
        };
        if (ab) {
            take_one(src->ingress_req, link.req_ab);
            take_one(src->ingress_rsp, link.rsp_ab);
            take_one(src->ingress_snp, link.snp_ab);
            take_one(src->ingress_dat, link.dat_ab);
        } else {
            take_one(src->ingress_req, link.req_ba);
            take_one(src->ingress_rsp, link.rsp_ba);
            take_one(src->ingress_snp, link.snp_ba);
            take_one(src->ingress_dat, link.dat_ba);
        }
    }

    template <class T, class Send>
    void pop_one(Afifo<T>& fifo, Endpoint* dst, Send send, MuxLinkStats& stats) {
        if (!fifo.ready(now)) return;
        auto flit = fifo.pop();
        Endpoint::reset_route(flit);
        if (send(dst, flit)) {
            ++stats.delivered;
        } else {
            fifo.push_front(flit, now);
        }
    }
    void deliver(Link& link) {
        pop_one(link.req_ab, link.b, [](Endpoint* e, auto f) { return e->try_send_req(f); }, link.stats);
        pop_one(link.rsp_ab, link.b, [](Endpoint* e, auto f) { return e->try_send_rsp(f); }, link.stats);
        pop_one(link.snp_ab, link.b, [](Endpoint* e, auto f) { return e->try_send_snp(f); }, link.stats);
        pop_one(link.dat_ab, link.b, [](Endpoint* e, auto f) { return e->try_send_dat(f); }, link.stats);
        pop_one(link.req_ba, link.a, [](Endpoint* e, auto f) { return e->try_send_req(f); }, link.stats);
        pop_one(link.rsp_ba, link.a, [](Endpoint* e, auto f) { return e->try_send_rsp(f); }, link.stats);
        pop_one(link.snp_ba, link.a, [](Endpoint* e, auto f) { return e->try_send_snp(f); }, link.stats);
        pop_one(link.dat_ba, link.a, [](Endpoint* e, auto f) { return e->try_send_dat(f); }, link.stats);
    }
};

} // namespace soc_sim

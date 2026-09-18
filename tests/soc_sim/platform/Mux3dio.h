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
    uint32_t rx_tx_buffer = 5;
    uint32_t pipe_delay = 20;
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

    void add_pair(Endpoint* a, Endpoint* b, std::string name) {
        Link link;
        link.a = a;
        link.b = b;
        link.stats.name = std::move(name);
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
        auto take = [&](auto& q, auto& fifo) {
            while (!q.empty()) {
                if (fifo.size() >= rx_tx_buffer) break;
                if (!fifo.try_push(q.front(), now + pipe_delay)) break;
                q.pop_front();
                ++link.stats.enqueued;
            }
        };
        if (ab) {
            take(src->ingress_req, link.req_ab);
            take(src->ingress_rsp, link.rsp_ab);
            take(src->ingress_snp, link.snp_ab);
            take(src->ingress_dat, link.dat_ab);
        } else {
            take(src->ingress_req, link.req_ba);
            take(src->ingress_rsp, link.rsp_ba);
            take(src->ingress_snp, link.snp_ba);
            take(src->ingress_dat, link.dat_ba);
        }
    }

    template <class T, class Send>
    void pop_one(Afifo<T>& fifo, Endpoint* dst, Send send, MuxLinkStats& stats) {
        while (fifo.ready(now)) {
            auto flit = fifo.pop();
            Endpoint::reset_route(flit);
            if (send(dst, flit)) {
                ++stats.delivered;
            } else {
                dst->accept_ingress(flit);
                ++stats.dropped;
                break;
            }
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

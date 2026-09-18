#pragma once
#include "Endpoint.h"
#include <cstdint>
#include <fstream>
#include <string>
#include <unordered_map>
#include <vector>

namespace soc_sim {

struct Transaction {
    uint32_t id = 0;
    uint32_t src_die = 0;
    uint32_t src_port = 0;
    uint32_t dst_die = 0;
    uint32_t dst_port = 0;
    uint64_t offer = 0;
    uint64_t accepted = 0;
    uint64_t rsp_at = 0;
    uint64_t dat_at = 0;
    uint64_t snp_at = 0;
};

class TrafficGen {
 public:
    uint32_t max_outstanding = 2;
    uint32_t injections_per_src = 2;
    uint64_t accepted = 0;
    uint64_t completed_rsp = 0;
    uint64_t completed_dat = 0;
    uint64_t completed_snp = 0;
    uint64_t blocked = 0;
    std::vector<Transaction> txns;
    std::unordered_map<uint32_t, size_t> by_id;
    std::ofstream* events = nullptr;

    struct Source {
        Endpoint* aic = nullptr;
        uint32_t tgt_encoded = 0;
        uint32_t tgt_die = 0;
        uint32_t tgt_raw = 0;
        uint32_t issued = 0;
        uint32_t inflight = 0;
    };
    std::vector<Source> sources;
    uint32_t next_id = 1;

    void add_source(Endpoint* aic, uint32_t tgt_encoded, uint32_t tgt_die, uint32_t tgt_raw) {
        sources.push_back({aic, tgt_encoded, tgt_die, tgt_raw, 0, 0});
    }

    void tick(uint64_t cycle) {
        for (auto& src : sources) {
            if (!src.aic) continue;
            while (src.inflight < max_outstanding && src.issued < injections_per_src) {
                if (!src.aic->chi_exist_credit(chi_interface::Req_CHANNEL)) {
                    ++blocked;
                    break;
                }
                Transaction t;
                t.id = next_id++;
                t.src_die = src.aic->die_id;
                t.src_port = src.aic->encoded_port;
                t.dst_die = src.tgt_die;
                t.dst_port = src.tgt_encoded;
                t.offer = cycle;
                chi_interface::CHIReqInfo req{};
                req.flit_srcid = src.aic->encoded_port;
                req.flit_tgtid = src.tgt_encoded;
                req.flit_txnid = t.id;
                req.flit_addr = 0x100000ull + uint64_t(t.id) * 64;
                if (!src.aic->try_send_req(req)) {
                    ++blocked;
                    break;
                }
                t.accepted = cycle;
                ++accepted;
                ++src.issued;
                ++src.inflight;
                by_id[t.id] = txns.size();
                txns.push_back(t);
                if (events)
                    *events << "accepted," << cycle << ',' << t.id << ',' << t.src_die << ',' << t.dst_die << ','
                            << t.offer << ',' << t.accepted << ",0,0,0\n";
            }
        }
        for (auto& src : sources) {
            if (!src.aic) continue;
            while (!src.aic->completed_txns.empty()) {
                uint32_t id = src.aic->completed_txns.front();
                src.aic->completed_txns.pop_front();
                auto it = by_id.find(id);
                if (it == by_id.end()) continue;
                auto& t = txns[it->second];
                if (!t.rsp_at) {
                    t.rsp_at = cycle;
                    ++completed_rsp;
                    if (src.inflight) --src.inflight;
                    if (events)
                        *events << "rsp," << cycle << ',' << id << ',' << t.src_die << ',' << t.dst_die << ','
                                << t.offer << ',' << t.accepted << ',' << (cycle - t.accepted) << ",0,0\n";
                }
            }
            while (!src.aic->completed_dat.empty()) {
                uint32_t id = src.aic->completed_dat.front();
                src.aic->completed_dat.pop_front();
                auto it = by_id.find(id);
                if (it == by_id.end()) continue;
                auto& t = txns[it->second];
                if (!t.dat_at) {
                    t.dat_at = cycle;
                    ++completed_dat;
                    if (events)
                        *events << "dat," << cycle << ',' << id << ',' << t.src_die << ',' << t.dst_die << ','
                                << t.offer << ',' << t.accepted << ',' << (t.rsp_at ? t.rsp_at - t.accepted : 0)
                                << ',' << (cycle - t.accepted) << ",0\n";
                }
            }
            while (!src.aic->completed_snp.empty()) {
                uint32_t id = src.aic->completed_snp.front();
                src.aic->completed_snp.pop_front();
                auto it = by_id.find(id);
                if (it == by_id.end()) continue;
                auto& t = txns[it->second];
                if (!t.snp_at) {
                    t.snp_at = cycle;
                    ++completed_snp;
                    if (!t.rsp_at) {
                        t.rsp_at = cycle;
                        ++completed_rsp;
                        if (src.inflight) --src.inflight;
                    }
                    if (events)
                        *events << "snp," << cycle << ',' << id << ',' << t.src_die << ',' << t.dst_die << ','
                                << t.offer << ',' << t.accepted << ",0,0," << (cycle - t.accepted) << "\n";
                }
            }
        }
    }
};

} // namespace soc_sim

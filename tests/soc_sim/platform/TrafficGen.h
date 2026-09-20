#pragma once
#include "Endpoint.h"
#include <array>
#include <cstdint>
#include <fstream>
#include <string>
#include <unordered_map>
#include <vector>

namespace soc_sim {

enum class TrafficOp { Read, Write };

struct Transaction {
    uint32_t id = 0;
    uint32_t src_die = 0;
    uint32_t src_port = 0;
    uint32_t dst_die = 0;
    uint32_t dst_port = 0;
    uint32_t group = 0;
    TrafficOp op = TrafficOp::Read;
    uint32_t bytes = 0;
    uint32_t beats_total = 1;
    uint32_t beats_done = 0;
    uint64_t offer = 0;
    uint64_t accepted = 0;
    uint64_t rsp_at = 0;
    uint64_t dat_at = 0;
    uint64_t done_at = 0;
};

struct GroupSnap {
    uint64_t bytes_done = 0;
    uint64_t txns_done = 0;
    uint64_t inflight = 0;
    uint64_t first_issue = 0;
    uint64_t last_done = 0;
    std::vector<uint64_t> latencies;
};

class TrafficGen {
 public:
    TrafficOp op = TrafficOp::Read;
    uint32_t max_outstanding = 512;
    uint32_t txns_per_pair = 4;
    uint32_t bytes_per_txn = 512;
    uint32_t beat_bytes = 64;
    uint32_t beats_per_txn = 1;
    uint64_t accepted = 0;
    uint64_t completed_rsp = 0;
    uint64_t completed_dat = 0;
    uint64_t completed_snp = 0;
    uint64_t completed_txns = 0;
    uint64_t bytes_done = 0;
    uint64_t blocked = 0;
    std::vector<Transaction> txns;
    std::unordered_map<uint32_t, size_t> by_id;
    std::ofstream* events = nullptr;
    std::array<GroupSnap, chi_interface::kSocTopDieCount> groups{};

    struct HaTarget {
        uint32_t encoded = 0;
        uint32_t die = 0;
        uint32_t raw = 0;
    };

    struct Core {
        uint32_t group = 0;
        Endpoint* ports[2] = {nullptr, nullptr};
        uint32_t port_rr = 0;
        uint32_t issued = 0;
        uint32_t inflight = 0;
        uint32_t ha_cursor = 0;
        uint32_t quota = 0;
        struct WriteBurst {
            Endpoint* port = nullptr;
            uint32_t tgt_enc = 0;
            uint32_t txn_id = 0;
            uint32_t beats_left = 0;
        };
        std::vector<WriteBurst> write_q;
        std::vector<HaTarget> targets;
    };
    std::vector<Core> cores;
    uint32_t next_id = 1;

    void add_core(uint32_t group, Endpoint* even, Endpoint* odd, uint32_t ha_start,
                  const std::vector<HaTarget>& targets) {
        Core c;
        c.group = group;
        c.ports[0] = even;
        c.ports[1] = odd;
        c.ha_cursor = targets.empty() ? 0 : (ha_start % static_cast<uint32_t>(targets.size()));
        c.quota = static_cast<uint32_t>(targets.size()) * txns_per_pair;
        c.targets = targets;
        cores.push_back(c);
    }

    bool all_done() const {
        if (cores.empty()) return false;
        for (const auto& c : cores)
            if (c.issued < c.quota || c.inflight || !c.write_q.empty()) return false;
        return true;
    }

    void tick(uint64_t cycle) {
        for (auto& core : cores) flush_write_data(core);
        for (auto& core : cores) issue(core, cycle);
        for (auto& core : cores) complete(core, cycle);
    }

 private:
    static constexpr uint32_t kReadOp = 0;
    static constexpr uint32_t kWriteOp = 1;

    Endpoint* pick_port(Core& core) {
        Endpoint* p = core.ports[core.port_rr & 1];
        core.port_rr ^= 1;
        if (p) return p;
        return core.ports[core.port_rr & 1];
    }

    void record_event(const char* ev, uint64_t cycle, const Transaction& t, uint64_t rsp_lat,
                      uint64_t dat_lat) {
        if (!events) return;
        *events << ev << ',' << cycle << ',' << t.id << ',' << t.src_die << ',' << t.dst_die << ','
                << t.offer << ',' << t.accepted << ',' << rsp_lat << ',' << dat_lat << ",0\n";
    }

    void mark_done(Transaction& t, uint64_t cycle) {
        if (t.done_at) return;
        t.done_at = cycle;
        ++completed_txns;
        bytes_done += t.bytes;
        auto& g = groups[t.group];
        g.bytes_done += t.bytes;
        ++g.txns_done;
        if (g.inflight) --g.inflight;
        g.last_done = cycle;
        if (t.accepted) g.latencies.push_back(cycle - t.accepted);
    }

    void flush_write_data(Core& core) {
        while (!core.write_q.empty()) {
            auto& burst = core.write_q.front();
            const uint32_t bot = 12 + core.group / 6;
            if (!g_cross_dat_tokens || !bottom_dat_can_inject(bot) ||
                !burst.port || !burst.port->chi_exist_credit(chi_interface::Dat_CHANNEL)) {
                ++blocked;
                break;
            }
            chi_interface::CHIDatInfo dat{};
            dat.flit_srcid = burst.port->encoded_port;
            dat.flit_tgtid = burst.tgt_enc;
            dat.flit_txnid = burst.txn_id;
            dat.flit_opcode = kWriteOp;
            if (!burst.port->try_send_dat(dat)) {
                ++blocked;
                break;
            }
            if (g_cross_dat_tokens) --g_cross_dat_tokens;
            if (burst.beats_left) --burst.beats_left;
            if (!burst.beats_left) core.write_q.erase(core.write_q.begin());
        }
    }

    void issue(Core& core, uint64_t cycle) {
        if (core.targets.empty()) return;
        while (core.inflight < max_outstanding && core.issued < core.quota) {
            Endpoint* port = pick_port(core);
            if (!port) break;
            if (!port->chi_exist_credit(chi_interface::Req_CHANNEL)) {
                ++blocked;
                break;
            }
            const auto& tgt = core.targets[core.ha_cursor % core.targets.size()];
            core.ha_cursor = (core.ha_cursor + 1) % static_cast<uint32_t>(core.targets.size());
            Transaction t;
            t.id = next_id++;
            t.src_die = port->die_id;
            t.src_port = port->encoded_port;
            t.dst_die = tgt.die;
            t.dst_port = tgt.encoded;
            t.group = core.group;
            t.op = op;
            t.bytes = bytes_per_txn;
            t.beats_total = beats_per_txn;
            t.offer = cycle;
            chi_interface::CHIReqInfo req{};
            req.flit_srcid = port->encoded_port;
            req.flit_tgtid = tgt.encoded;
            req.flit_txnid = t.id;
            req.flit_addr = 0x100000ull + uint64_t(t.id) * 64;
            req.flit_opcode = (op == TrafficOp::Write) ? kWriteOp : kReadOp;
            req.flit_paid = beats_per_txn;
            if (!port->try_send_req(req)) {
                ++blocked;
                break;
            }
            t.accepted = cycle;
            ++accepted;
            ++core.issued;
            ++core.inflight;
            auto& g = groups[core.group];
            ++g.inflight;
            if (!g.first_issue) g.first_issue = cycle;
            by_id[t.id] = txns.size();
            txns.push_back(t);
            record_event("accepted", cycle, t, 0, 0);
            if (op == TrafficOp::Write) {
                core.write_q.push_back({port, tgt.encoded, t.id, beats_per_txn});
                flush_write_data(core);
            }
        }
    }

    void complete(Core& core, uint64_t cycle) {
        for (Endpoint* port : core.ports) {
            if (!port) continue;
            while (!port->completed_txns.empty()) {
                uint32_t id = port->completed_txns.front();
                port->completed_txns.pop_front();
                auto it = by_id.find(id);
                if (it == by_id.end()) continue;
                auto& t = txns[it->second];
                if (!t.rsp_at) {
                    t.rsp_at = cycle;
                    ++completed_rsp;
                }
                if (t.op == TrafficOp::Write && !t.done_at) {
                    if (core.inflight) --core.inflight;
                    mark_done(t, cycle);
                    record_event("rsp", cycle, t, cycle - t.accepted, 0);
                }
            }
            while (!port->completed_dat.empty()) {
                uint32_t id = port->completed_dat.front();
                port->completed_dat.pop_front();
                auto it = by_id.find(id);
                if (it == by_id.end()) continue;
                auto& t = txns[it->second];
                ++t.beats_done;
                ++completed_dat;
                t.dat_at = cycle;
                if (t.op == TrafficOp::Read && t.beats_done >= t.beats_total && !t.done_at) {
                    if (core.inflight) --core.inflight;
                    mark_done(t, cycle);
                    record_event("dat", cycle, t, t.rsp_at ? t.rsp_at - t.accepted : 0,
                                 cycle - t.accepted);
                }
            }
            while (!port->completed_snp.empty()) {
                port->completed_snp.pop_front();
                ++completed_snp;
            }
        }
    }
};

} // namespace soc_sim

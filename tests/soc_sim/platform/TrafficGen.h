#pragma once
#include "CongestionCtrl.h"
#include "Endpoint.h"
#include <array>
#include <cstdint>
#include <fstream>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <unordered_set>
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
    uint32_t phase = 0;
    uint32_t peer = 0;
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
    uint64_t offered = 0;
    uint64_t lat_sum = 0;
    uint64_t lat_n = 0;
    bool open_loop = false;
    double inject_prob = 1.0;
    uint64_t inject_seed = 1;
    bool dbid_mode = false;
    std::vector<Transaction> txns;
    std::unordered_map<uint32_t, size_t> by_id;
    std::ofstream* events = nullptr;
    std::array<GroupSnap, 128> groups{};
    std::string traffic_pattern = "uniform";
    uint32_t collective_root = 0;
    uint32_t collective_phase = 0;
    uint32_t collective_phases = 0;
    uint64_t expected_txns = 0;
    uint64_t expected_bytes = 0;

    struct HaTarget {
        uint32_t encoded = 0;
        uint32_t die = 0;
        uint32_t raw = 0;
    };

    struct Core {
        uint32_t group = 0;
        uint32_t rank = 0;
        Endpoint* ports[2] = {nullptr, nullptr};
        uint32_t port_rr = 0;
        uint32_t issued = 0;
        uint32_t inflight = 0;
        uint32_t cursor[2] = {0, 0};
        uint32_t issued_port[2] = {0, 0};
        uint32_t quota_port[2] = {0, 0};
        uint32_t quota = 0;
        struct WriteBurst {
            Endpoint* port = nullptr;
            uint32_t tgt_enc = 0;
            uint32_t tgt_die = 0;
            uint32_t txn_id = 0;
            uint32_t beats_left = 0;
        };
        std::vector<WriteBurst> write_q;
        uint32_t awaiting_grant = 0;
        uint64_t rng = 0;
        std::vector<HaTarget> targets[2];
        struct PlannedTxn {
            TrafficOp op = TrafficOp::Read;
            HaTarget target{};
            uint64_t address = 0;
            uint32_t peer = 0;
        };
        std::vector<std::vector<PlannedTxn>> plans;
        uint32_t phase_cursor = 0;
    };
    std::vector<Core> cores;
    uint32_t next_id = 1;

    void add_core(uint32_t group, Endpoint* even, Endpoint* odd,
                  const std::vector<HaTarget>& even_tgts, const std::vector<HaTarget>& odd_tgts,
                  uint32_t even_start = 0, uint32_t odd_start = 0) {
        Core c;
        c.group = group;
        c.rank = static_cast<uint32_t>(cores.size());
        c.ports[0] = even;
        c.ports[1] = odd;
        c.targets[0] = even_tgts;
        c.targets[1] = odd_tgts;
        c.cursor[0] = even_tgts.empty() ? 0 : (even_start % static_cast<uint32_t>(even_tgts.size()));
        c.cursor[1] = odd_tgts.empty() ? 0 : (odd_start % static_cast<uint32_t>(odd_tgts.size()));
        c.quota_port[0] = static_cast<uint32_t>(even_tgts.size()) * txns_per_pair;
        c.quota_port[1] = static_cast<uint32_t>(odd_tgts.size()) * txns_per_pair;
        c.quota = c.quota_port[0] + c.quota_port[1];
        c.rng = inject_seed + c.rank * 0x9e3779b97f4a7c15ull;
        cores.push_back(c);
    }

    bool collective() const { return traffic_pattern != "uniform"; }

    void build_collective(const std::string& pattern, uint32_t root) {
        traffic_pattern = pattern;
        collective_root = root;
        const uint32_t ranks = static_cast<uint32_t>(cores.size());
        if (!ranks) throw std::runtime_error("collective requires at least one rank");
        if (root >= ranks) throw std::runtime_error("collective root is outside rank count");
        if (pattern == "broadcast") collective_phases = 2;
        else if (pattern == "gather" || pattern == "reduce" || pattern == "allgather" ||
                 pattern == "alltoall") collective_phases = 2;
        else if (pattern == "allreduce") collective_phases = 4;
        else throw std::runtime_error("unknown collective " + pattern);
        for (auto& core : cores) {
            core.group = core.rank;
            core.issued = 0;
            core.inflight = 0;
            core.quota = 0;
            core.phase_cursor = 0;
            core.plans.assign(collective_phases, {});
        }
        auto target_for = [&](Core& core, uint64_t cell) -> HaTarget {
            const auto& candidates = !core.targets[0].empty() ? core.targets[0] : core.targets[1];
            if (candidates.empty()) throw std::runtime_error("collective rank has no HA target");
            return candidates[static_cast<size_t>(cell % candidates.size())];
        };
        const uint64_t stride = std::max<uint32_t>(64, bytes_per_txn);
        const uint64_t base = 0x30000000ull;
        auto add = [&](uint32_t rank, uint32_t phase, TrafficOp operation,
                       uint64_t cell, uint32_t peer) {
            auto& core = cores.at(rank);
            core.plans.at(phase).push_back(
                {operation, target_for(core, cell), base + cell * stride, peer});
            ++core.quota;
            ++expected_txns;
            expected_bytes += bytes_per_txn;
        };
        if (pattern == "broadcast") {
            add(root, 0, TrafficOp::Write, 0, root);
            for (uint32_t rank = 0; rank < ranks; ++rank)
                if (rank != root) add(rank, 1, TrafficOp::Read, 0, root);
        } else if (pattern == "gather" || pattern == "reduce") {
            for (uint32_t rank = 0; rank < ranks; ++rank)
                add(rank, 0, TrafficOp::Write, rank, rank);
            for (uint32_t src = 0; src < ranks; ++src)
                add(root, 1, TrafficOp::Read, src, src);
        } else if (pattern == "allgather") {
            for (uint32_t rank = 0; rank < ranks; ++rank)
                add(rank, 0, TrafficOp::Write, rank, rank);
            for (uint32_t rank = 0; rank < ranks; ++rank)
                for (uint32_t src = 0; src < ranks; ++src)
                    add(rank, 1, TrafficOp::Read, src, src);
        } else if (pattern == "allreduce") {
            for (uint32_t rank = 0; rank < ranks; ++rank)
                add(rank, 0, TrafficOp::Write, rank, rank);
            for (uint32_t src = 0; src < ranks; ++src)
                add(root, 1, TrafficOp::Read, src, src);
            add(root, 2, TrafficOp::Write, ranks, root);
            for (uint32_t rank = 0; rank < ranks; ++rank)
                if (rank != root) add(rank, 3, TrafficOp::Read, ranks, root);
        } else if (pattern == "alltoall") {
            for (uint32_t src = 0; src < ranks; ++src)
                for (uint32_t dst = 0; dst < ranks; ++dst)
                    add(src, 0, TrafficOp::Write, uint64_t(src) * ranks + dst, dst);
            for (uint32_t dst = 0; dst < ranks; ++dst)
                for (uint32_t src = 0; src < ranks; ++src)
                    add(dst, 1, TrafficOp::Read, uint64_t(src) * ranks + dst, src);
        }
        uint64_t expected = 0;
        if (pattern == "broadcast") expected = ranks;
        else if (pattern == "gather" || pattern == "reduce") expected = 2ull * ranks;
        else if (pattern == "allgather") expected = uint64_t(ranks) + uint64_t(ranks) * ranks;
        else if (pattern == "allreduce") expected = 3ull * ranks;
        else if (pattern == "alltoall") expected = 2ull * ranks * ranks;
        if (expected_txns != expected)
            throw std::runtime_error("collective planner transaction-count mismatch");
        for (const auto& core : cores) {
            uint64_t planned = 0;
            for (const auto& phase : core.plans) {
                std::unordered_set<std::string> unique;
                for (const auto& txn : phase) {
                    const std::string key =
                        std::to_string(static_cast<int>(txn.op)) + ":" +
                        std::to_string(txn.address);
                    if (!unique.insert(key).second)
                        throw std::runtime_error("duplicate collective transaction in rank phase");
                    ++planned;
                }
            }
            if (planned != core.quota)
                throw std::runtime_error("collective planner rank quota mismatch");
        }
    }

    bool all_done() const {
        if (cores.empty()) return false;
        if (open_loop) return false;
        if (collective()) {
            if (collective_phase < collective_phases) return false;
            for (const auto& c : cores)
                if (c.inflight || !c.write_q.empty() || c.awaiting_grant) return false;
            return completed_txns == expected_txns;
        }
        for (const auto& c : cores)
            if (c.issued < c.quota || c.inflight || !c.write_q.empty() || c.awaiting_grant)
                return false;
        return true;
    }

    void tick(uint64_t cycle) {
        for (auto& core : cores) collect_grants(core);
        for (auto& core : cores) flush_write_data(core);
        for (auto& core : cores) issue(core, cycle);
        for (auto& core : cores) complete(core, cycle);
        if (collective()) advance_collective_phase();
    }

 private:
    static constexpr uint32_t kReadOp = 0;
    static constexpr uint32_t kWriteOp = 1;

    void advance_collective_phase() {
        if (collective_phase >= collective_phases) return;
        for (const auto& core : cores) {
            if (core.phase_cursor < core.plans[collective_phase].size() ||
                core.inflight || !core.write_q.empty() || core.awaiting_grant)
                return;
        }
        ++collective_phase;
        for (auto& core : cores) core.phase_cursor = 0;
    }

    void record_event(const char* ev, uint64_t cycle, const Transaction& t, uint64_t rsp_lat,
                      uint64_t dat_lat) {
        if (!events) return;
        *events << ev << ',' << cycle << ',' << t.id << ',' << t.src_die << ',' << t.dst_die << ','
                << t.offer << ',' << t.accepted << ',' << rsp_lat << ',' << dat_lat
                << ",0," << t.phase << ',' << t.peer << '\n';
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
        if (t.accepted) {
            g.latencies.push_back(cycle - t.accepted);
            lat_sum += cycle - t.accepted;
            ++lat_n;
        }
    }

    void collect_grants(Core& core) {
        if (!dbid_mode) return;
        for (Endpoint* port : core.ports) {
            if (!port) continue;
            while (!port->dbid_grants.empty()) {
                auto g = port->dbid_grants.front();
                port->dbid_grants.pop_front();
                auto it = by_id.find(g.txn_id);
                if (it == by_id.end()) continue;
                const auto& t = txns[it->second];
                core.write_q.push_back({port, t.dst_port, t.dst_die, g.txn_id, beats_per_txn});
                if (core.awaiting_grant) --core.awaiting_grant;
            }
        }
    }

    void flush_write_data(Core& core) {
        std::vector<Core::WriteBurst> keep;
        keep.reserve(core.write_q.size());
        for (auto burst : core.write_q) {
            while (burst.beats_left) {
                if (!burst.port) {
                    ++blocked;
                    break;
                }
                const bool cross = burst.tgt_die != burst.port->die_id;
                if (cross && g_bottom_dat_cap_each &&
                    (!g_cross_dat_tokens ||
                     (g_src_account && g_src_dat_out >= g_bottom_dat_cap_each) ||
                     !bottom_dat_can_inject(burst.tgt_die))) {
                    ++blocked;
                    break;
                }
                if (g_congestion &&
                    !g_congestion->admit_raw(burst.port->die_id, burst.port->raw_port, false)) {
                    ++blocked;
                    break;
                }
                if (!burst.port->chi_exist_credit(chi_interface::Dat_CHANNEL)) {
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
                if (cross && g_cross_dat_tokens) --g_cross_dat_tokens;
                if (cross && g_src_account) ++g_src_dat_out;
                --burst.beats_left;
            }
            if (burst.beats_left) keep.push_back(burst);
        }
        core.write_q.swap(keep);
    }

    static bool bernoulli(Core& core, double prob) {
        core.rng = core.rng * 6364136223846793005ull + 1;
        const double u = static_cast<double>(core.rng >> 11) * (1.0 / 9007199254740992.0);
        return u < prob;
    }

    void issue(Core& core, uint64_t cycle) {
        uint32_t issued_now = 0;
        if (open_loop) {
            if (!bernoulli(core, inject_prob)) return;
            ++offered;
            if (core.inflight >= max_outstanding) {
                ++blocked;
                return;
            }
        }
        while (core.inflight < max_outstanding && (open_loop || core.issued < core.quota)) {
            if (open_loop && issued_now) break;
            if (collective() &&
                (collective_phase >= collective_phases ||
                 core.phase_cursor >= core.plans[collective_phase].size()))
                break;
            int pick = -1;
            bool any_credit_miss = false;
            for (int k = 0; k < 2; ++k) {
                int i = static_cast<int>((core.port_rr + static_cast<uint32_t>(k)) & 1);
                if (!core.ports[i] ||
                    (!open_loop && !collective() && core.issued_port[i] >= core.quota_port[i]) ||
                    core.targets[i].empty())
                    continue;
                if (!core.ports[i]->chi_exist_credit(chi_interface::Req_CHANNEL)) {
                    any_credit_miss = true;
                    continue;
                }
                pick = i;
                break;
            }
            if (pick < 0) {
                if (any_credit_miss) ++blocked;
                break;
            }
            core.port_rr = static_cast<uint32_t>(pick + 1) & 1u;
            Endpoint* port = core.ports[pick];
            HaTarget tgt;
            TrafficOp txn_op = op;
            uint64_t address = 0;
            uint32_t peer = core.group;
            if (collective()) {
                const auto& planned = core.plans[collective_phase][core.phase_cursor];
                tgt = planned.target;
                txn_op = planned.op;
                address = planned.address;
                peer = planned.peer;
            } else {
                const auto n = static_cast<uint32_t>(core.targets[pick].size());
                tgt = core.targets[pick][core.cursor[pick] % n];
                core.cursor[pick] = (core.cursor[pick] + 1) % n;
            }
            Transaction t;
            t.id = next_id++;
            t.src_die = port->die_id;
            t.src_port = port->encoded_port;
            t.dst_die = tgt.die;
            t.dst_port = tgt.encoded;
            t.group = core.group;
            t.phase = collective() ? collective_phase : 0;
            t.peer = peer;
            t.op = txn_op;
            t.bytes = bytes_per_txn;
            t.beats_total = beats_per_txn;
            t.offer = cycle;
            chi_interface::CHIReqInfo req{};
            req.flit_srcid = port->encoded_port;
            req.flit_tgtid = tgt.encoded;
            req.flit_txnid = t.id;
            req.flit_addr = collective() ? address : 0x100000ull + uint64_t(t.id) * 64;
            req.flit_opcode = (txn_op == TrafficOp::Write) ? kWriteOp : kReadOp;
            req.flit_paid = beats_per_txn;
            if (g_congestion &&
                !g_congestion->admit_raw(port->die_id, port->raw_port, false)) {
                ++blocked;
                break;
            }
            if (!port->try_send_req(req)) {
                ++blocked;
                break;
            }
            t.accepted = cycle;
            ++accepted;
            ++core.issued;
            ++core.issued_port[pick];
            if (collective()) ++core.phase_cursor;
            ++issued_now;
            ++core.inflight;
            auto& g = groups[core.group];
            ++g.inflight;
            if (!g.first_issue) g.first_issue = cycle;
            by_id[t.id] = txns.size();
            txns.push_back(t);
            record_event("accepted", cycle, t, 0, 0);
            if (txn_op == TrafficOp::Write) {
                if (dbid_mode) {
                    ++core.awaiting_grant;
                } else {
                    core.write_q.push_back({port, tgt.encoded, tgt.die, t.id, beats_per_txn});
                    flush_write_data(core);
                }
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

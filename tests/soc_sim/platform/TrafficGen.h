#pragma once
#include "CongestionCtrl.h"
#include "Endpoint.h"
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace soc_sim {

inline std::string issue_order_from_env() {
    const char* env = std::getenv("SOC_SIM_ISSUE_ORDER");
    if (!env || !*env) return "arrival";
    if (!std::strcmp(env, "longest") || !std::strcmp(env, "longest-first") ||
        !std::strcmp(env, "lpt"))
        return "longest";
    if (!std::strcmp(env, "shortest") || !std::strcmp(env, "shortest-first") ||
        !std::strcmp(env, "spt"))
        return "shortest";
    return "arrival";
}

inline bool dest_shuffle_from_env() {
    const char* env = std::getenv("SOC_SIM_DEST_SHUFFLE");
    return env && *env && std::strcmp(env, "0") && std::strcmp(env, "off");
}

inline std::string load_kind_from_env() {
    const char* env = std::getenv("SOC_SIM_LOAD_KIND");
    return env ? std::string(env) : "";
}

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
    // 0 selects the hardware_setup outstanding for the op: read 512, write 256.
    uint32_t max_outstanding = 0;
    uint32_t txns_per_pair = 4;
    uint32_t bytes_per_txn = 512;
    uint32_t beat_bytes = kBeatBytes;
    uint32_t beats_per_txn = 8;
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
    double hotspot_frac = 0;
    uint32_t hotspot_partition = 0;
    CongestionCtrl* congestion = nullptr;
    uint64_t expected_uniform = 0;
    std::vector<Transaction> txns;
    std::unordered_map<uint32_t, size_t> by_id;
    std::ofstream* events = nullptr;
    std::array<GroupSnap, 160> groups{};
    std::string traffic_pattern = "uniform";
    uint32_t collective_root = 0;
    // Repeat each collective cell this many 512 B chunks. 1 keeps the original plans.
    uint32_t collective_chunks = 1;
    uint32_t collective_phase = 0;
    uint32_t collective_phases = 0;
    uint64_t expected_txns = 0;
    uint64_t expected_bytes = 0;
    // Platform issue-order arm (M-20 / Jackson LPT-SPT). arrival = plan order.
    // Read once from SOC_SIM_ISSUE_ORDER so soc_main.cpp stays untouched.
    std::string issue_order = issue_order_from_env();
    // Dest shuffle consumes inject_seed (H-SMOKE-SEED-DEAD fix). Off keeps
    // the published deterministic traces.
    bool dest_shuffle = dest_shuffle_from_env();
    // kv_decode / weight_reread differ only when this is set (generate.py).
    std::string load_kind = load_kind_from_env();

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
        uint32_t awaiting_grant = 0;
        struct WriteBurst {
            Endpoint* port = nullptr;
            uint32_t tgt_enc = 0;
            uint32_t tgt_die = 0;
            uint32_t txn_id = 0;
            uint32_t beats_left = 0;
            bool granted = true;
        };
        std::vector<WriteBurst> write_q;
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

    uint32_t outstanding_limit() const {
        if (max_outstanding) return max_outstanding;
        // hardware_setup 1.3: Rd 128 x 4 ports, Wr 64 x 4 ports.
        return op == TrafficOp::Write ? 256u : 512u;
    }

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

    // H-ISSUE-HOPS-RAW: HA raw port is a stable hop-length proxy. TrafficGen
    // cannot query the ring router map without leaving platform/.
    static int hop_proxy(const HaTarget& target) { return static_cast<int>(target.raw); }

    static uint64_t next_rng(Core& core) {
        core.rng = core.rng * 6364136223846793005ull + 1;
        return core.rng;
    }

    static void fisher_yates(Core& core, std::vector<HaTarget>& v) {
        for (size_t n = v.size(); n > 1; --n) {
            const size_t j = static_cast<size_t>(next_rng(core) % n);
            std::swap(v[j], v[n - 1]);
        }
    }

    void apply_dest_shuffle(bool shuffle_plans = true) {
        if (!dest_shuffle) return;
        for (auto& core : cores) {
            fisher_yates(core, core.targets[0]);
            fisher_yates(core, core.targets[1]);
            // Ring neighbor steps are (rank±1) mod N. Shuffling the plan
            // list would break step order (假设 H-RING-BARRIER-PHASE).
            if (!shuffle_plans) continue;
            for (auto& phase : core.plans) {
                for (size_t n = phase.size(); n > 1; --n) {
                    const size_t j = static_cast<size_t>(next_rng(core) % n);
                    std::swap(phase[j], phase[n - 1]);
                }
            }
        }
    }

    void sort_uniform_targets(Core& core) {
        if (issue_order != "longest" && issue_order != "shortest") return;
        const bool longest = issue_order == "longest";
        auto cmp = [&](const HaTarget& a, const HaTarget& b) {
            if (a.raw != b.raw) return longest ? a.raw > b.raw : a.raw < b.raw;
            return a.encoded < b.encoded;
        };
        for (int i = 0; i < 2; ++i)
            std::stable_sort(core.targets[i].begin(), core.targets[i].end(), cmp);
    }

    void apply_issue_order() {
        if (issue_order != "longest" && issue_order != "shortest") return;
        const bool longest = issue_order == "longest";
        auto cmp = [&](const Core::PlannedTxn& a, const Core::PlannedTxn& b) {
            const int ha = hop_proxy(a.target);
            const int hb = hop_proxy(b.target);
            if (ha != hb) return longest ? ha > hb : ha < hb;
            if (a.address != b.address) return a.address < b.address;
            return a.peer < b.peer;
        };
        for (auto& core : cores)
            for (auto& phase : core.plans)
                std::stable_sort(phase.begin(), phase.end(), cmp);
    }

    void build_collective(const std::string& pattern, uint32_t root) {
        traffic_pattern = pattern;
        collective_root = root;
        const uint32_t ranks = static_cast<uint32_t>(cores.size());
        if (!ranks) throw std::runtime_error("collective requires at least one rank");
        if (root >= ranks) throw std::runtime_error("collective root is outside rank count");
        const bool is_ring = pattern.rfind("ring_", 0) == 0;
        const bool is_hier = pattern.rfind("hier_", 0) == 0;
        if (pattern == "broadcast") collective_phases = 2;
        else if (pattern == "gather" || pattern == "reduce" || pattern == "allgather" ||
                 pattern == "alltoall")
            collective_phases = 2;
        else if (pattern == "allreduce") collective_phases = 4;
        else if (pattern == "ring_reducescatter" || pattern == "ring_allgather")
            collective_phases = 2u * (ranks - 1);
        else if (pattern == "ring_allreduce")
            collective_phases = 4u * (ranks - 1);
        else if (pattern == "hier_allreduce")
            collective_phases = 6;
        else throw std::runtime_error("unknown collective " + pattern);
        for (auto& core : cores) {
            core.group = core.rank;
            core.issued = 0;
            core.inflight = 0;
            core.quota = 0;
            core.phase_cursor = 0;
            core.plans.assign(collective_phases, {});
        }
        if (dest_shuffle)
            for (auto& core : cores) {
                fisher_yates(core, core.targets[0]);
                fisher_yates(core, core.targets[1]);
            }
        auto target_for = [&](Core& core, uint64_t cell) -> HaTarget {
            const auto& candidates = !core.targets[0].empty() ? core.targets[0] : core.targets[1];
            if (candidates.empty()) throw std::runtime_error("collective rank has no HA target");
            return candidates[static_cast<size_t>(cell % candidates.size())];
        };
        const uint64_t stride = std::max<uint32_t>(64, bytes_per_txn);
        const uint64_t base = 0x30000000ull;
        const uint32_t chunks = std::max<uint32_t>(1, collective_chunks);
        auto add = [&](uint32_t rank, uint32_t phase, TrafficOp operation, uint64_t cell, uint32_t peer) {
            auto& core = cores.at(rank);
            for (uint32_t chunk = 0; chunk < chunks; ++chunk) {
                // Keep every chunk of a cell on that cell's HA. Spreading chunks
                // across HAs stays at the closed-loop knee and never collapses.
                const uint64_t id = cell * chunks + chunk;
                core.plans.at(phase).push_back(
                    {operation, target_for(core, cell), base + id * stride, peer});
                ++core.quota;
                ++expected_txns;
                expected_bytes += bytes_per_txn;
            }
        };
        if (pattern == "broadcast") {
            add(root, 0, TrafficOp::Write, 0, root);
            for (uint32_t rank = 0; rank < ranks; ++rank)
                if (rank != root) add(rank, 1, TrafficOp::Read, 0, root);
        } else if (pattern == "gather" || pattern == "reduce") {
            for (uint32_t rank = 0; rank < ranks; ++rank) add(rank, 0, TrafficOp::Write, rank, rank);
            for (uint32_t src = 0; src < ranks; ++src) add(root, 1, TrafficOp::Read, src, src);
        } else if (pattern == "allgather") {
            for (uint32_t rank = 0; rank < ranks; ++rank) add(rank, 0, TrafficOp::Write, rank, rank);
            for (uint32_t rank = 0; rank < ranks; ++rank)
                for (uint32_t src = 0; src < ranks; ++src) add(rank, 1, TrafficOp::Read, src, src);
        } else if (pattern == "allreduce") {
            for (uint32_t rank = 0; rank < ranks; ++rank) add(rank, 0, TrafficOp::Write, rank, rank);
            for (uint32_t src = 0; src < ranks; ++src) add(root, 1, TrafficOp::Read, src, src);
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
        } else if (is_ring) {
            // Ring RS + AG. Source: NCCL ring / Patarasuk & Yuan 2009
            // (Bandwidth optimal all-reduce, JPDC). Neighbor = (rank±1) mod N
            // in program rank order (假设 H-RING-NEIGHBOR-RANK; not physical
            // CS order, and 9↔10 / 19↔0 are cross-die). Each step is a global
            // barrier (假设 H-RING-BARRIER-PHASE). One 512 B cell per rank
            // chunk (假设 H-RING-CHUNK-512). Send = write HA cell; recv =
            // neighbor read (假设 H-HA-MEDIATED). Reduction is not modeled.
            auto ring_rs = [&](uint32_t phase0) {
                for (uint32_t s = 0; s + 1 < ranks; ++s) {
                    for (uint32_t i = 0; i < ranks; ++i) {
                        const uint32_t chunk = (i + ranks - s) % ranks;
                        const uint32_t nxt = (i + 1) % ranks;
                        add(i, phase0 + 2 * s, TrafficOp::Write, chunk, nxt);
                    }
                    for (uint32_t i = 0; i < ranks; ++i) {
                        const uint32_t chunk = (i + ranks - 1 - s) % ranks;
                        const uint32_t prv = (i + ranks - 1) % ranks;
                        add(i, phase0 + 2 * s + 1, TrafficOp::Read, chunk, prv);
                    }
                }
            };
            auto ring_ag = [&](uint32_t phase0) {
                for (uint32_t s = 0; s + 1 < ranks; ++s) {
                    for (uint32_t i = 0; i < ranks; ++i) {
                        const uint32_t chunk = (i + ranks - s) % ranks;
                        const uint32_t nxt = (i + 1) % ranks;
                        add(i, phase0 + 2 * s, TrafficOp::Write, chunk, nxt);
                    }
                    for (uint32_t i = 0; i < ranks; ++i) {
                        const uint32_t chunk = (i + ranks - 1 - s) % ranks;
                        const uint32_t prv = (i + ranks - 1) % ranks;
                        add(i, phase0 + 2 * s + 1, TrafficOp::Read, chunk, prv);
                    }
                }
            };
            if (pattern == "ring_reducescatter") ring_rs(0);
            else if (pattern == "ring_allgather") ring_ag(0);
            else {
                ring_rs(0);
                ring_ag(2u * (ranks - 1));
            }
        } else if (is_hier) {
            // Per-die root, then cross-die, then die broadcast.
            // 假设 H-HIER-DIE-SPLIT: first ranks/2 are die1 (matches
            // program_traffic die order). Die roots = 0 and n/2.
            // 假设 H-HIER-HA-MEDIATED: same write/read-HA mapping.
            const uint32_t half = ranks / 2;
            const uint32_t r0 = 0;
            const uint32_t r1 = half;
            for (uint32_t i = 0; i < ranks; ++i) add(i, 0, TrafficOp::Write, i, i);
            for (uint32_t i = 0; i < half; ++i) add(r0, 1, TrafficOp::Read, i, i);
            for (uint32_t i = half; i < ranks; ++i) add(r1, 1, TrafficOp::Read, i, i);
            add(r0, 2, TrafficOp::Write, ranks, r0);
            add(r1, 2, TrafficOp::Write, ranks + 1, r1);
            add(r0, 3, TrafficOp::Read, ranks + 1, r1);
            add(r1, 3, TrafficOp::Read, ranks, r0);
            add(r0, 4, TrafficOp::Write, ranks + 2, r0);
            add(r1, 4, TrafficOp::Write, ranks + 2, r1);
            for (uint32_t i = 0; i < ranks; ++i)
                if (i != r0 && i != r1)
                    add(i, 5, TrafficOp::Read, ranks + 2, i < half ? r0 : r1);
        }
        uint64_t expected = 0;
        if (pattern == "broadcast") expected = ranks;
        else if (pattern == "gather" || pattern == "reduce") expected = 2ull * ranks;
        else if (pattern == "allgather") expected = uint64_t(ranks) + uint64_t(ranks) * ranks;
        else if (pattern == "allreduce") expected = 3ull * ranks;
        else if (pattern == "alltoall") expected = 2ull * ranks * ranks;
        else if (pattern == "ring_reducescatter" || pattern == "ring_allgather")
            expected = 2ull * ranks * (ranks - 1);
        else if (pattern == "ring_allreduce")
            expected = 4ull * ranks * (ranks - 1);
        else if (pattern == "hier_allreduce")
            expected = uint64_t(ranks) + ranks + 2 + 2 + 2 + (ranks - 2);
        expected *= chunks;
        if (expected_txns != expected)
            throw std::runtime_error("collective planner transaction-count mismatch");
        apply_issue_order();
        if (dest_shuffle)
            apply_dest_shuffle(!is_ring);
    }

    bool all_done() const {
        if (cores.empty()) return false;
        if (open_loop) return false;
        if (collective()) {
            if (collective_phase < collective_phases) return false;
            for (const auto& c : cores)
                if (c.inflight || !c.write_q.empty()) return false;
            return completed_txns == expected_txns;
        }
        for (const auto& c : cores)
            if (c.issued < c.quota || c.inflight || !c.write_q.empty() || c.awaiting_grant) return false;
        return true;
    }

    void tick(uint64_t cycle) {
        if (dbid_mode) harvest_dbid();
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
            if (core.phase_cursor < core.plans[collective_phase].size() || core.inflight ||
                !core.write_q.empty())
                return;
        }
        ++collective_phase;
        for (auto& core : cores) core.phase_cursor = 0;
    }

    void record_event(const char* ev, uint64_t cycle, const Transaction& t, uint64_t rsp_lat,
                      uint64_t dat_lat) {
        if (!events) return;
        *events << ev << ',' << cycle << ',' << t.id << ',' << t.src_die << ',' << t.dst_die << ','
                << t.offer << ',' << t.accepted << ',' << rsp_lat << ',' << dat_lat << ",0,"
                << t.phase << ',' << t.peer << '\n';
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

    void harvest_dbid() {
        for (auto& core : cores) {
            for (int i = 0; i < 2; ++i) {
                auto* port = core.ports[i];
                if (!port) continue;
                while (!port->dbid_grants.empty()) {
                    uint32_t txn = port->dbid_grants.front();
                    port->dbid_grants.pop_front();
                    for (auto& burst : core.write_q) {
                        if (burst.txn_id == txn && burst.beats_left && !burst.granted) {
                            burst.granted = true;
                            if (core.awaiting_grant) --core.awaiting_grant;
                            break;
                        }
                    }
                }
            }
        }
    }

    bool admit(Endpoint* port) {
        if (!congestion || !port) return true;
        return congestion->admit_raw(port->die_id, port->raw_port, port->role == EndpointRole::Ha);
    }

    void flush_write_data(Core& core) {
        std::vector<Core::WriteBurst> keep;
        keep.reserve(core.write_q.size());
        for (auto burst : core.write_q) {
            while (burst.beats_left && (!dbid_mode || burst.granted)) {
                if (!admit(burst.port) || !burst.port || !burst.port->take_wr(beat_bytes) ||
                    burst.port->pick_sub(chi_interface::Dat_CHANNEL) < 0) {
                    ++blocked;
                    break;
                }
                chi_interface::CHIDatInfo dat{};
                dat.flit_srcid = burst.port->encoded_port;
                dat.flit_tgtid = burst.tgt_enc;
                dat.flit_txnid = burst.txn_id;
                dat.flit_opcode = kWriteOp;
                if (!burst.port->try_send_dat(dat)) {
                    burst.port->wr_bw += beat_bytes;
                    ++blocked;
                    break;
                }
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

    bool issue_order_applied_ = false;

    void issue(Core& core, uint64_t cycle) {
        if (!issue_order_applied_) {
            issue_order_applied_ = true;
            if (!collective()) {
                for (auto& item : cores) sort_uniform_targets(item);
                apply_dest_shuffle();
            }
        }
        uint32_t issued_now = 0;
        const uint32_t limit = outstanding_limit();
        if (open_loop) {
            if (!bernoulli(core, inject_prob)) return;
            ++offered;
            if (core.inflight >= limit) {
                ++blocked;
                return;
            }
        }
        while (core.inflight < limit && (open_loop || core.issued < core.quota)) {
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
                const uint32_t hot_lo = 0x200 + hotspot_partition * 6;
                uint32_t hot[6];
                uint32_t hot_n = 0;
                if (hotspot_frac > 0 && bernoulli(core, hotspot_frac)) {
                    for (uint32_t i = 0; i < n && hot_n < 6; ++i) {
                        const uint32_t raw = core.targets[pick][i].raw;
                        if (raw >= hot_lo && raw < hot_lo + 6) hot[hot_n++] = i;
                    }
                }
                if (hot_n)
                    tgt = core.targets[pick][hot[core.cursor[pick] % hot_n]];
                else
                    tgt = core.targets[pick][core.cursor[pick] % n];
                // 假设 H-WEIGHT-DEST-STRIDE: weight walks HAs with step 7 so
                // the stream is not the same RR as kv_decode.
                const uint32_t step = (load_kind == "weight_reread") ? 7u : 1u;
                core.cursor[pick] = (core.cursor[pick] + step) % n;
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
            if (collective()) {
                req.flit_addr = address;
            } else if (load_kind == "kv_decode") {
                // 假设 H-KV-ADDR-BASE: KV region, sequential 4 KiB block per HA.
                const uint32_t ha = tgt.raw >= 0x200 ? tgt.raw - 0x200 : tgt.raw;
                req.flit_addr = 0x200000ull + uint64_t(ha) * 4096ull +
                                uint64_t(core.issued_port[pick]) * 64ull;
            } else if (load_kind == "weight_reread") {
                // 假设 H-WEIGHT-ADDR-BASE: high address, 1 MiB stripe per HA.
                const uint32_t ha = tgt.raw >= 0x200 ? tgt.raw - 0x200 : tgt.raw;
                req.flit_addr = 0x80000000ull + uint64_t(ha) * 0x100000ull +
                                uint64_t(core.issued) * 64ull;
            } else {
                req.flit_addr = 0x100000ull + uint64_t(t.id) * 64;
            }
            req.flit_opcode = (txn_op == TrafficOp::Write) ? kWriteOp : kReadOp;
            req.flit_paid = beats_per_txn;
            if (!admit(port) || !port->try_send_req(req)) {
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
                core.write_q.push_back(
                    {port, tgt.encoded, tgt.die, t.id, beats_per_txn, !dbid_mode});
                if (dbid_mode) ++core.awaiting_grant;
            }
        }
    }

    void complete(Core& core, uint64_t cycle) {
        for (Endpoint* port : core.ports) {
            if (!port) continue;
            while (!port->completed_rsp_.empty()) {
                uint32_t id = port->completed_rsp_.front();
                port->completed_rsp_.pop_front();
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
            while (!port->completed_dat_.empty()) {
                if (!port->take_rd(beat_bytes)) break;
                uint32_t id = port->completed_dat_.front();
                port->completed_dat_.pop_front();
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
            while (!port->completed_snp_.empty()) {
                port->completed_snp_.pop_front();
                ++completed_snp;
            }
        }
    }
};

} // namespace soc_sim

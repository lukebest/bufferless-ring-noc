#pragma once
#include "CentralArb.h"
#include "CongestionCtrl.h"
#include "Endpoint.h"
#include "Mux3dio.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <deque>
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
    // 3DIO link (index on the source top die) that the data of this txn crosses.
    uint32_t link = 0;
    bool link_counted = false;
    uint32_t port_idx = 0;  // core port (0 even, 1 odd) that sent the REQ
    uint64_t addr = 0;
    TrafficOp op = TrafficOp::Read;
    uint32_t bytes = 0;
    uint32_t beats_total = 1;
    uint32_t beats_done = 0;
    uint64_t offer = 0;
    uint64_t accepted = 0;
    uint64_t rsp_at = 0;
    uint64_t dat_at = 0;
    uint64_t done_at = 0;
    uint64_t sent = 0;  // central arbitration: cycle the REQ entered the NoC
    uint32_t ca_ha = 0;
    uint32_t ca_link = 0;  // global 3DIO link (die_local * 8 + link)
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
    uint32_t hotspot_ha_count = 6;  // test knob: restrict the hotspot to the first N HAs of the partition (1..6)
    // Per-(core, 3DIO link) outstanding window at the AIC. 0 = unlimited for that op;
    // both 0 disables the feature (bit-identical to the unwindowed generator).
    uint32_t dst_win_read = 0;
    uint32_t dst_win_write = 0;
    // 1 = a window block holds only that port's head (per-port HOL); the other port
    // keeps issuing. 0 = whole-core HOL (legacy). Ignored when dstwin is off.
    uint32_t dst_win_port = 0;
    // dstwin lookahead: a window-blocked head may be bypassed by the first later entry whose
    // link has room, within L entries (collective plans) or the first L entries of the core's
    // pre-generated target sequence (non-collective closed loop, dst_win_port 1). The sequence
    // is generated once, independent of L. 0 or 1 = strictly in order; ignored in open loop.
    uint32_t dst_win_lookahead = 0;
    uint64_t look_bypassed = 0;
    uint64_t look_dist_sum = 0;
    uint32_t look_dist_max = 0;
    // Start-jitter perturbation: nonzero seed gives each core a deterministic start delay
    // in [0, 15] cycles (splitmix64 of seed, core index and collective phase), applied at the
    // start of every collective phase. 0 = off, bit-identical.
    uint32_t start_jitter_seed = 0;
    uint64_t dstwin_blocked = 0;
    uint32_t dstwin_max_seen = 0;
    uint64_t dstwin_violations = 0;
    static constexpr uint32_t kMaxLinks = 8;
    // alw: adaptive per-(core, 3DIO link) read window. Starts at alw_wmax and closes
    // multiplicatively only on a congestion signal. 0 = off (bit-identical).
    //   1 = rtt: one tagged probe read per link, congested if probe RTT > alw_rtt_ns
    //   2 = mux: congestion mark set at the 3DIO Mux on read DAT flits (see Mux3dio.h)
    // Issue/blocking is dstwin's (link_inflight, per-port HOL via dst_win_port, whole-core
    // in-order for collectives, release on the last DAT beat); only the per-link limit W_L
    // moves. Reads only; writes keep dst_win_write.
    uint32_t alw_sig = 0;
    uint32_t alw_wmin = 4;
    uint32_t alw_wmax = 512;
    uint32_t alw_winit = 0;        // initial W_L; 0 = alw_wmax (fully open)
    uint32_t alw_md_shift = 1;     // cut: W -= W >> shift
    uint32_t alw_ai = 1;           // add per clean sample
    uint32_t alw_ai_shift = 0;     // >0: clean step is max(alw_ai, W >> alw_ai_shift)
    uint32_t alw_cut_gap = 500;    // min sim cycles (0.2 ns each) between cuts on one link
    uint32_t alw_rtt_ns = 200;     // rtt: congested if probe RTT above this
    uint32_t alw_rtt0_ns = 100;    // rtt+share: unloaded RTT
    uint32_t alw_share = 0;        // rtt: cut only if own in-flight < frac * estimated queue
    double alw_share_frac = 0.5;
    const std::vector<uint8_t>* alw_marks = nullptr;  // mux: per-txn-id mark table (Mux3dio)
    uint64_t alw_issues = 0;
    uint64_t alw_issue_w_sum = 0;
    uint64_t alw_samples = 0;
    uint64_t alw_congested = 0;    // congested samples (before cut-gap filtering)
    uint64_t alw_cuts = 0;
    uint64_t alw_cut_gated = 0;    // congested samples dropped by the cut gap
    uint64_t alw_incs = 0;
    uint64_t alw_recoveries = 0;   // increases that started below Wmax
    uint64_t alw_probes = 0;       // rtt: completed probes
    uint64_t alw_probes_over = 0;  // rtt: probes over threshold (before share filter)
    uint64_t alw_share_suppressed = 0;
    uint64_t alw_marked_txns = 0;  // mux: completed reads that carried a mark
    uint64_t alw_w_sum = 0;        // sum of W_L after each sample
    uint32_t alw_w_min_seen = 0;
    uint32_t alw_w_max_seen = 0;
    // lw: adaptive dstwin variants on the per-link read in-flight counted at the top-side 3DIO
    // (Mux3dio lw_*). 0 = off (bit-identical). Reads only; issue/blocking is dstwin's.
    //   1 = gate : W_L = lw_hi, or lw_lo after a completion whose last DAT carried the
    //              congestion bit (starts at lw_lo)
    //   2 = share: W_L = the fair share carried by the last completion on L (starts at lw_winit)
    //   3 = pool : up to lw_base reads per (core, link) go out under the local window; beyond that
    //              a read borrows from the 3DIO pool (REQ flag). A RetryAck'ed read waits for its
    //              PCrdGrant and is re-sent; while a core holds an ungranted retry on L it does not
    //              borrow on L.
    uint32_t lw_mode = 0;
    uint32_t lw_hi = 32;
    uint32_t lw_lo = 12;
    uint32_t lw_winit = 12;
    uint32_t lw_base = 0;
    const std::vector<uint8_t>* lw_tab = nullptr;
    uint64_t lw_samples = 0;
    uint64_t lw_cong_samples = 0;
    uint64_t lw_w_sum = 0;
    uint64_t lw_floor_sent = 0;
    uint64_t lw_borrow_sent = 0;
    uint64_t lw_retried = 0;
    uint64_t lw_granted = 0;
    uint64_t lw_resent = 0;
    uint64_t lw_early_grants = 0;  // PCrdGrant overtook its RetryAck (two Rsp subchannels)
    // dlywin: delay-based adaptive per-core outstanding window. One RTT probe per core.
    // Targets are in ns (0 = disabled for that op; both 0 = feature off, bit-identical).
    // One TrafficGen cycle is one simulator step = kSimStepNs (0.2 ns), the same unit
    // as lat_sum, so the cycle threshold is lround(target_ns / kSimStepNs).
    uint32_t dly_target_read = 0;
    uint32_t dly_target_write = 0;
    uint32_t dly_init = 16;
    uint32_t dly_min = 2;
    uint32_t dly_add = 1;
    uint64_t dlywin_updates = 0;
    uint64_t dlywin_cuts = 0;
    uint64_t dlywin_over_target = 0;
    uint32_t dlywin_win_min_seen = 0;
    uint32_t dlywin_win_max_seen = 0;
    uint64_t dlywin_win_sum = 0;   // sum over ticks of sum over cores of win
    uint64_t dlywin_ticks = 0;
    struct DlySample {
        uint64_t tick = 0;
        double mean_win = 0;
        uint32_t min_win = 0;
        uint32_t max_win = 0;
        double mean_inflight = 0;
    };
    std::vector<DlySample> dly_samples;
    CongestionCtrl* congestion = nullptr;
    // Central arbitration (open loop, uniform only). nullptr = original path, bit-identical.
    CentralArbiter* arb = nullptr;
    uint64_t ca_dropped_q = 0;     // arrivals dropped because the source queue was full
    uint64_t ca_sent = 0;
    uint64_t ca_send_blocked = 0;  // granted txn held at the core (no REQ credit)
    // (done cycle, latency in ticks) for every completed txn; used for steady-window p50/p99.
    std::vector<std::pair<uint64_t, uint32_t>> lat_log;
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
    uint64_t phase_start_cycle = 0;  // cycle at which the current collective phase began
    uint32_t collective_phases = 0;
    uint64_t expected_txns = 0;
    uint64_t expected_bytes = 0;

    struct HaTarget {
        uint32_t encoded = 0;
        uint32_t die = 0;
        uint32_t raw = 0;
        // 3DIO link index (0..7) on the core's top die, derived from the HA partition.
        uint32_t link = 0;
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
        // dstwin: in-flight txns per 3DIO link (shared by both ports) and the held
        // head-of-line target per port (so blocked requests are not re-rolled).
        uint32_t link_inflight[kMaxLinks] = {};
        bool pending_valid[2] = {false, false};
        HaTarget pending_tgt[2] = {};
        std::vector<HaTarget> lookq[2];  // port_hol: held targets per port; lookq[0] = L >= 2 sequence
        bool look_ready = false;
        struct PlannedTxn {
            TrafficOp op = TrafficOp::Read;
            HaTarget target{};
            uint64_t address = 0;
            uint32_t peer = 0;
        };
        std::vector<std::vector<PlannedTxn>> plans;
        uint32_t phase_cursor = 0;
        // alw: per-link window, last cut time, per-link RTT probe, touched flag.
        uint32_t alw_w[kMaxLinks] = {};
        uint64_t alw_last_cut[kMaxLinks] = {};
        bool alw_cut_valid[kMaxLinks] = {};
        bool alw_probe_valid[kMaxLinks] = {};
        uint32_t alw_probe_id[kMaxLinks] = {};
        uint64_t alw_probe_t0[kMaxLinks] = {};
        bool alw_touched[kMaxLinks] = {};
        // lw: window (gate/share); pool: RetryAck'ed txn ids per (port, link), grants that
        // arrived before their RetryAck, granted txns to re-send per port, ungranted retries per link.
        uint32_t lw_w[kMaxLinks] = {};
        std::deque<uint32_t> lw_retry_q[2][kMaxLinks];
        uint32_t lw_spare[2][kMaxLinks] = {};
        std::deque<uint32_t> lw_resend[2];
        uint32_t lw_wait[kMaxLinks] = {};
        bool no_hot = false;  // scene probe core: never draws a hotspot target
        // dlywin: current window and the single in-flight RTT probe.
        uint32_t win = 0;
        bool probe_valid = false;
        uint32_t probe_id = 0;
        uint64_t probe_t0 = 0;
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
    bool alw_enabled() const { return alw_sig != 0; }
    bool dstwin_enabled() const {
        return dst_win_read > 0 || dst_win_write > 0 || alw_sig != 0 || lw_mode != 0;
    }
    uint32_t dstwin_window(TrafficOp o) const {
        return o == TrafficOp::Read ? dst_win_read : dst_win_write;
    }
    // Window for (core, link, op): the adaptive W_L for alw/lw reads, else the static dstwin one.
    // lw pool has no blocking window (lw_pool_blocked); link_inflight counts its floor reads.
    uint32_t link_window(const Core& core, uint32_t link, TrafficOp o) const {
        if (alw_sig != 0 && o == TrafficOp::Read) return core.alw_w[link];
        if (lw_mode != 0 && o == TrafficOp::Read) return lw_mode == 3 ? 0 : core.lw_w[link];
        return dstwin_window(o);
    }
    bool lw_floor(const Core& core, uint32_t link, TrafficOp o) const {
        return lw_mode == 3 && o == TrafficOp::Read && core.link_inflight[link] < lw_base;
    }
    bool lw_pool_blocked(const Core& core, uint32_t link, TrafficOp o) const {
        return lw_mode == 3 && o == TrafficOp::Read && !lw_floor(core, link, o) && core.lw_wait[link];
    }
    // Room under the window for a txn of op o to the given link?
    bool link_ok(const Core& core, uint32_t link, TrafficOp o) const {
        const uint32_t l = link < kMaxLinks ? link : 0;
        const uint32_t win = link_window(core, l, o);
        return (!win || core.link_inflight[l] < win) && !lw_pool_blocked(core, l, o);
    }
    // Call once after cores are added and the parameters are set.
    void lw_init() {
        if (lw_mode != 1 && lw_mode != 2) return;
        const uint32_t w0 = std::max<uint32_t>(1, lw_mode == 1 ? lw_lo : lw_winit);
        for (auto& c : cores)
            for (auto& w : c.lw_w) w = w0;
    }
    void note_bypass(uint32_t dist) {
        ++look_bypassed;
        look_dist_sum += dist;
        if (dist > look_dist_max) look_dist_max = dist;
    }
    // Call once after cores are added and the parameters are set.
    void alw_init() {
        if (!alw_enabled()) return;
        alw_wmin = std::max<uint32_t>(1, alw_wmin);
        alw_wmax = std::max(alw_wmax, alw_wmin);
        const uint32_t w0 = alw_winit ? std::min(std::max(alw_winit, alw_wmin), alw_wmax) : alw_wmax;
        for (auto& c : cores)
            for (auto& w : c.alw_w) w = w0;
        alw_w_min_seen = w0;
        alw_w_max_seen = w0;
    }
    // Final W_L over (core, link) pairs that carried at least one windowed read.
    void alw_final(double& mean, uint32_t& mn, uint32_t& mx, uint64_t& n) const {
        uint64_t sum = 0;
        n = 0;
        mn = ~0u;
        mx = 0;
        for (const auto& c : cores)
            for (uint32_t l = 0; l < kMaxLinks; ++l)
                if (c.alw_touched[l]) {
                    sum += c.alw_w[l];
                    mn = std::min(mn, c.alw_w[l]);
                    mx = std::max(mx, c.alw_w[l]);
                    ++n;
                }
        if (!n) mn = 0;
        mean = n ? static_cast<double>(sum) / static_cast<double>(n) : 0.0;
    }
    bool dlywin_enabled() const { return dly_target_read > 0 || dly_target_write > 0; }
    uint32_t dly_target_ns(TrafficOp o) const {
        return o == TrafficOp::Read ? dly_target_read : dly_target_write;
    }
    // Call once after cores are added and the parameters are set.
    void dlywin_init() {
        if (!dlywin_enabled()) return;
        const uint32_t limit = outstanding_limit();
        const uint32_t wmin = std::max<uint32_t>(1, dly_min);
        uint32_t w0 = std::min(std::max(dly_init, wmin), std::max(limit, wmin));
        for (auto& c : cores) c.win = w0;
        dlywin_win_min_seen = dlywin_win_max_seen = w0;
    }

    void build_collective(const std::string& pattern, uint32_t root) {
        traffic_pattern = pattern;
        collective_root = root;
        const uint32_t ranks = static_cast<uint32_t>(cores.size());
        if (!ranks) throw std::runtime_error("collective requires at least one rank");
        if (root >= ranks) throw std::runtime_error("collective root is outside rank count");
        if (pattern == "broadcast") collective_phases = 2;
        else if (pattern == "gather" || pattern == "reduce" || pattern == "allgather" ||
                 pattern == "alltoall")
            collective_phases = 2;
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
        }
        uint64_t expected = 0;
        if (pattern == "broadcast") expected = ranks;
        else if (pattern == "gather" || pattern == "reduce") expected = 2ull * ranks;
        else if (pattern == "allgather") expected = uint64_t(ranks) + uint64_t(ranks) * ranks;
        else if (pattern == "allreduce") expected = 3ull * ranks;
        else if (pattern == "alltoall") expected = 2ull * ranks * ranks;
        expected *= chunks;
        if (expected_txns != expected)
            throw std::runtime_error("collective planner transaction-count mismatch");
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
        if (lw_mode == 3)
            for (auto& core : cores) lw_pool_tick(core);
        for (auto& core : cores) flush_write_data(core);
        if (arb) {
            arb->tick(cycle);
            for (auto& core : cores) issue_central(core, cycle);
        } else {
            for (auto& core : cores) issue(core, cycle);
        }
        for (auto& core : cores) complete(core, cycle);
        if (collective()) advance_collective_phase(cycle);
        if (dlywin_enabled()) {
            uint64_t sum = 0;
            for (const auto& core : cores) sum += core.win;
            dlywin_win_sum += sum;
            ++dlywin_ticks;
        }
    }

    // Time series snapshot (called by the SoC at sample_every).
    void dlywin_sample(uint64_t tick) {
        if (!dlywin_enabled() || cores.empty()) return;
        DlySample s;
        s.tick = tick;
        uint64_t wsum = 0, isum = 0;
        s.min_win = ~0u;
        for (const auto& core : cores) {
            wsum += core.win;
            isum += core.inflight;
            s.min_win = std::min(s.min_win, core.win);
            s.max_win = std::max(s.max_win, core.win);
        }
        s.mean_win = static_cast<double>(wsum) / static_cast<double>(cores.size());
        s.mean_inflight = static_cast<double>(isum) / static_cast<double>(cores.size());
        dly_samples.push_back(s);
    }

 private:
    // May this core issue its next txn under the delay window? The gate applies only
    // when the target for the core's next op is > 0 (per-op, op-agnostic otherwise).
    bool dly_gate_ok(const Core& core) const {
        if (!dlywin_enabled()) return true;
        TrafficOp o = op;
        if (collective()) {
            if (collective_phase >= collective_phases ||
                core.phase_cursor >= core.plans[collective_phase].size())
                return true;
            o = core.plans[collective_phase][core.phase_cursor].op;
        }
        if (!dly_target_ns(o)) return true;
        return core.inflight < std::min(outstanding_limit(), core.win);
    }

    // Probe completed (same points where core.inflight is decremented).
    void dly_probe_done(Core& core, const Transaction& t, uint64_t cycle) {
        if (!core.probe_valid || core.probe_id != t.id) return;
        core.probe_valid = false;
        const uint64_t target_cycles = static_cast<uint64_t>(
            std::llround(static_cast<double>(dly_target_ns(t.op)) / kSimStepNs));
        const uint64_t rtt = cycle - core.probe_t0;
        const uint32_t wmin = std::max<uint32_t>(1, dly_min);
        const uint32_t old = core.win;
        if (rtt > target_cycles) {
            ++dlywin_over_target;
            core.win = std::max(wmin, old - (old >> 2));
            if (core.win < old) ++dlywin_cuts;
        } else {
            core.win = std::min(outstanding_limit(), old + std::max(dly_add, old >> 3));
        }
        ++dlywin_updates;
        dlywin_win_min_seen = std::min(dlywin_win_min_seen, core.win);
        dlywin_win_max_seen = std::max(dlywin_win_max_seen, core.win);
    }

    // A windowed read finished on link t.link (last DAT beat). Called before release_link,
    // so link_inflight still counts this txn.
    void alw_read_done(Core& core, const Transaction& t, uint64_t cycle) {
        const uint32_t L = t.link;
        bool cong = false;
        if (alw_sig == 2) {
            cong = alw_marks && t.id < alw_marks->size() && (*alw_marks)[t.id];
            if (cong) ++alw_marked_txns;
        } else {
            if (!core.alw_probe_valid[L] || core.alw_probe_id[L] != t.id) return;
            core.alw_probe_valid[L] = false;
            ++alw_probes;
            const double rtt_ns = static_cast<double>(cycle - core.alw_probe_t0[L]) * kSimStepNs;
            cong = rtt_ns > static_cast<double>(alw_rtt_ns);
            if (cong) {
                ++alw_probes_over;
                if (alw_share) {
                    // 512 B per 80 B/ns link service time; queue estimated from RTT excess.
                    const double q = std::max(0.0, (rtt_ns - static_cast<double>(alw_rtt0_ns)) / 6.4);
                    if (static_cast<double>(core.link_inflight[L]) >= alw_share_frac * q) {
                        cong = false;
                        ++alw_share_suppressed;
                    }
                }
            }
        }
        ++alw_samples;
        uint32_t& w = core.alw_w[L];
        const uint32_t old = w;
        if (cong) {
            ++alw_congested;
            if (!core.alw_cut_valid[L] || cycle - core.alw_last_cut[L] >= alw_cut_gap) {
                w = std::max(alw_wmin, old - (old >> alw_md_shift));
                if (w > old) w = old;
                core.alw_last_cut[L] = cycle;
                core.alw_cut_valid[L] = true;
                if (w < old) ++alw_cuts;
            } else {
                ++alw_cut_gated;
            }
        } else {
            uint32_t step = alw_ai;
            if (alw_ai_shift) step = std::max(step, old >> alw_ai_shift);
            w = std::min(alw_wmax, old + step);
            if (w > old) {
                ++alw_incs;
                if (old < alw_wmax) ++alw_recoveries;
            }
        }
        alw_w_sum += w;
        alw_w_min_seen = std::min(alw_w_min_seen, w);
        alw_w_max_seen = std::max(alw_w_max_seen, w);
    }

    static constexpr uint32_t kReadOp = 0;
    static constexpr uint32_t kWriteOp = 1;

    // lw gate/share: the value the 3DIO wrote for this read when its last DAT left the link.
    void lw_read_done(Core& core, const Transaction& t) {
        if (!lw_tab || t.id >= lw_tab->size()) return;
        const uint8_t v = (*lw_tab)[t.id];
        if (!v) return;
        uint32_t& w = core.lw_w[t.link];
        if (lw_mode == 1) {
            w = v == 2 ? lw_lo : lw_hi;
            if (v == 2) ++lw_cong_samples;
        } else {
            w = v;
        }
        ++lw_samples;
        lw_w_sum += w;
    }

    // lw pool: take RetryAck/PCrdGrant from both ports, then re-send granted reads (allowed
    // without a pool check: the 3DIO reserved the credit when it sent the PCrdGrant).
    void lw_pool_tick(Core& core) {
        for (uint32_t p = 0; p < 2; ++p) {
            Endpoint* port = core.ports[p];
            if (!port) continue;
            while (!port->lw_rsp.empty()) {
                const auto [opc, x] = port->lw_rsp.front();
                port->lw_rsp.pop_front();
                if (opc == Endpoint::kRetryAckOp) {
                    auto it = by_id.find(x);
                    if (it == by_id.end()) continue;
                    const uint32_t L = txns[it->second].link;
                    ++lw_retried;
                    if (core.lw_spare[p][L]) {
                        --core.lw_spare[p][L];
                        core.lw_resend[p].push_back(x);
                        continue;
                    }
                    core.lw_retry_q[p][L].push_back(x);
                    ++core.lw_wait[L];
                } else {
                    const uint32_t L = x % kMaxLinks;
                    ++lw_granted;
                    auto& q = core.lw_retry_q[p][L];
                    if (q.empty()) {
                        ++core.lw_spare[p][L];
                        ++lw_early_grants;
                        continue;
                    }
                    core.lw_resend[p].push_back(q.front());
                    q.pop_front();
                    --core.lw_wait[L];
                }
            }
            while (!core.lw_resend[p].empty()) {
                auto it = by_id.find(core.lw_resend[p].front());
                if (it == by_id.end()) {
                    core.lw_resend[p].pop_front();
                    continue;
                }
                const auto& t = txns[it->second];
                chi_interface::CHIReqInfo req{};
                req.flit_srcid = port->encoded_port;
                req.flit_tgtid = t.dst_port;
                req.flit_txnid = t.id;
                req.flit_addr = t.addr;
                req.flit_opcode = kReadOp | Mux3dio::kLwPcrd;
                req.flit_paid = beats_per_txn;
                if (!admit(port) || !port->try_send_req(req)) break;
                core.lw_resend[p].pop_front();
                ++lw_resent;
            }
        }
    }

    void advance_collective_phase(uint64_t cycle) {
        if (collective_phase >= collective_phases) return;
        for (const auto& core : cores) {
            if (core.phase_cursor < core.plans[collective_phase].size() || core.inflight ||
                !core.write_q.empty())
                return;
        }
        ++collective_phase;
        phase_start_cycle = cycle;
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
        if (arb) arb->on_done(t.ca_link, t.ca_ha, cycle);
        ++completed_txns;
        bytes_done += t.bytes;
        auto& g = groups[t.group];
        g.bytes_done += t.bytes;
        ++g.txns_done;
        if (g.inflight) --g.inflight;
        g.last_done = cycle;
        if (t.accepted) {
            lat_log.emplace_back(cycle, static_cast<uint32_t>(cycle - t.accepted));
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

    HaTarget next_target(Core& core, int pick) const {
        const auto n = static_cast<uint32_t>(core.targets[pick].size());
        const uint32_t hot_lo = 0x200 + hotspot_partition * 6;
        uint32_t hot[6];
        uint32_t hot_n = 0;
        if (hotspot_frac > 0 && !core.no_hot && bernoulli(core, hotspot_frac)) {
            const uint32_t hot_cap = std::min<uint32_t>(6, std::max<uint32_t>(1, hotspot_ha_count));
            for (uint32_t i = 0; i < n && hot_n < hot_cap; ++i) {
                const uint32_t raw = core.targets[pick][i].raw;
                if (raw >= hot_lo && raw < hot_lo + hot_cap) hot[hot_n++] = i;
            }
        }
        HaTarget tgt;
        if (hot_n)
            tgt = core.targets[pick][hot[core.cursor[pick] % hot_n]];
        else
            tgt = core.targets[pick][core.cursor[pick] % n];
        core.cursor[pick] = (core.cursor[pick] + 1) % n;
        return tgt;
    }

    uint32_t start_delay(const Core& core) const {
        uint64_t s = static_cast<uint64_t>(start_jitter_seed) * 0x9e3779b97f4a7c15ull + core.rank +
                     static_cast<uint64_t>(collective_phase) * 0xd1b54a32d192ed03ull;
        uint64_t z = (s += 0x9e3779b97f4a7c15ull);
        z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ull;
        z = (z ^ (z >> 27)) * 0x94d049bb133111ebull;
        return static_cast<uint32_t>((z ^ (z >> 31)) % 16);
    }

    void issue(Core& core, uint64_t cycle) {
        if (start_jitter_seed != 0 && cycle < phase_start_cycle + start_delay(core)) return;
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
        const bool port_hol = dst_win_port && dstwin_enabled() && !collective();
        const bool look_pre = port_hol && dst_win_lookahead > 1 && !open_loop;
        const size_t look_cap = look_pre ? dst_win_lookahead : 1;
        const bool coll_look = dst_win_lookahead > 1 && dstwin_enabled() && collective();
        if (look_pre && !core.look_ready) {
            // The whole core quota up front, alternating the two port generators.
            core.look_ready = true;
            for (uint32_t k = 0; k < core.quota; ++k) {
                const int g = (k & 1) && !core.targets[1].empty() ? 1 : 0;
                if (!core.targets[g].empty()) core.lookq[0].push_back(next_target(core, g));
            }
        }
        unsigned win_blocked_mask = 0;  // ports found window-blocked in this call
        while (core.inflight < limit && dly_gate_ok(core) &&
               (open_loop || core.issued < core.quota)) {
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
                if (port_hol) {
                    if (win_blocked_mask & (1u << i)) continue;
                    const auto& q = core.lookq[look_pre ? 0 : i];
                    const size_t nwin = std::min(q.size(), look_cap);
                    bool room = false;
                    for (size_t e = 0; e < nwin; ++e)
                        if (link_ok(core, q[e].link, op)) {
                            room = true;
                            break;
                        }
                    const bool can_grow =
                        !look_pre && q.size() < look_cap &&
                        (open_loop || core.issued_port[i] + q.size() < core.quota_port[i]);
                    if (!room && !can_grow) {
                        win_blocked_mask |= 1u << i;
                        continue;
                    }
                }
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
            const bool dstwin = dstwin_enabled();
            HaTarget tgt;
            TrafficOp txn_op = op;
            uint64_t address = 0;
            uint32_t peer = core.group;
            int qi = -1;           // port_hol: index of the queued target being issued
            const int lq = look_pre ? 0 : pick;  // port_hol: queue holding it
            bool gen_new = false;  // port_hol: target freshly generated this iteration
            if (collective()) {
                auto& plan = core.plans[collective_phase];
                if (coll_look) {
                    const size_t cur = core.phase_cursor;
                    const size_t end = std::min(cur + dst_win_lookahead, plan.size());
                    size_t j = cur;
                    while (j < end && !link_ok(core, plan[j].target.link, plan[j].op)) ++j;
                    if (j < end && j > cur) {
                        std::rotate(plan.begin() + cur, plan.begin() + j, plan.begin() + j + 1);
                        note_bypass(static_cast<uint32_t>(j - cur));
                    }
                }
                const auto& planned = plan[core.phase_cursor];
                tgt = planned.target;
                txn_op = planned.op;
                address = planned.address;
                peer = planned.peer;
            } else if (port_hol) {
                auto& q = core.lookq[lq];
                const size_t nwin = std::min(q.size(), look_cap);
                for (size_t e = 0; e < nwin; ++e)
                    if (link_ok(core, q[e].link, op)) {
                        qi = static_cast<int>(e);
                        break;
                    }
                if (qi >= 0) {
                    tgt = q[qi];
                } else {
                    tgt = next_target(core, pick);
                    gen_new = true;
                }
            } else if (dstwin && core.pending_valid[pick]) {
                // Re-issue the held head exactly: no bernoulli re-roll, no cursor advance.
                tgt = core.pending_tgt[pick];
                core.pending_valid[pick] = false;
            } else {
                tgt = next_target(core, pick);
            }
            const uint32_t link = tgt.link < kMaxLinks ? tgt.link : 0;
            const uint32_t win = dstwin ? link_window(core, link, txn_op) : 0;
            if ((win && core.link_inflight[link] >= win) || lw_pool_blocked(core, link, txn_op)) {
                ++dstwin_blocked;
                if (port_hol) {
                    // Per-port HOL: queue the target; try the other port this cycle.
                    core.lookq[lq].push_back(tgt);
                    continue;
                }
                if (!collective()) {
                    core.pending_valid[pick] = true;
                    core.pending_tgt[pick] = tgt;
                }
                // In-order head-of-line stall: retry the same port first next cycle.
                core.port_rr = static_cast<uint32_t>(pick) & 1u;
                break;
            }
            const bool floor_read = lw_floor(core, link, txn_op);
            const bool borrow_read = lw_mode == 3 && txn_op == TrafficOp::Read && !floor_read;
            Transaction t;
            t.id = next_id++;
            t.link = link;
            t.port_idx = static_cast<uint32_t>(pick);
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
            if (borrow_read) req.flit_opcode |= Mux3dio::kLwBorrow;
            req.flit_paid = beats_per_txn;
            t.addr = req.flit_addr;
            if (!admit(port) || !port->try_send_req(req)) {
                ++blocked;
                if (dstwin) {
                    // Hold the head: today's re-roll would change the workload mix.
                    if (port_hol) {
                        if (gen_new) core.lookq[lq].push_back(tgt);
                    } else if (!collective()) {
                        core.pending_valid[pick] = true;
                        core.pending_tgt[pick] = tgt;
                    }
                    core.port_rr = static_cast<uint32_t>(pick) & 1u;
                }
                break;
            }
            if (port_hol) {
                auto& q = core.lookq[lq];
                const uint32_t dist = qi >= 0 ? static_cast<uint32_t>(qi)
                                              : static_cast<uint32_t>(q.size());
                if (dist) note_bypass(dist);
                if (qi >= 0) q.erase(q.begin() + qi);
            }
            t.accepted = cycle;
            ++accepted;
            ++core.issued;
            ++core.issued_port[pick];
            if (collective()) ++core.phase_cursor;
            ++issued_now;
            ++core.inflight;
            if (dlywin_enabled() && !core.probe_valid && dly_target_ns(txn_op)) {
                core.probe_valid = true;
                core.probe_id = t.id;
                core.probe_t0 = cycle;
            }
            if (alw_sig != 0 && txn_op == TrafficOp::Read) {
                core.alw_touched[link] = true;
                ++alw_issues;
                alw_issue_w_sum += win;
                if (alw_sig == 1 && !core.alw_probe_valid[link]) {
                    core.alw_probe_valid[link] = true;
                    core.alw_probe_id[link] = t.id;
                    core.alw_probe_t0[link] = cycle;
                }
            }
            if (win || floor_read) {
                t.link_counted = true;
                const uint32_t now_in = ++core.link_inflight[link];
                if (now_in > dstwin_max_seen) dstwin_max_seen = now_in;
                if (win && now_in > win) ++dstwin_violations;
            }
            if (floor_read) ++lw_floor_sent;
            if (borrow_read) ++lw_borrow_sent;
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

    // Central arbitration path (open loop, uniform). A new arrival waits in the core's source
    // queue until the arbiter grants it; the granted txn then goes out exactly like issue().
    // t.accepted is the generation time, so latency includes queueing and the grant RTT.
    void issue_central(Core& core, uint64_t cycle) {
        if (bernoulli(core, inject_prob)) {
            ++offered;
            if (core.inflight + arb->backlog(core.rank) >= outstanding_limit()) {
                ++blocked;
            } else if (arb->backlog(core.rank) >= arb->p.qdepth) {
                ++ca_dropped_q;
                ++blocked;
            } else {
                int pick = -1;
                for (int k = 0; k < 2; ++k) {
                    const int i = static_cast<int>((core.port_rr + static_cast<uint32_t>(k)) & 1);
                    if (core.ports[i] && !core.targets[i].empty()) {
                        pick = i;
                        break;
                    }
                }
                if (pick >= 0) {
                    core.port_rr = static_cast<uint32_t>(pick + 1) & 1u;
                    const HaTarget tgt = next_target(core, pick);
                    CaEntry e;
                    e.core = core.rank;
                    e.ha = tgt.raw - 0x200;
                    e.tgt_link = tgt.link < kMaxLinks ? tgt.link : 0;
                    e.link = (core.rank / arb->p.cores_per_die) * CaParams::kLinksPerDie + e.tgt_link;
                    e.port = static_cast<uint32_t>(pick);
                    e.tgt_enc = tgt.encoded;
                    e.tgt_die = tgt.die;
                    e.tgt_raw = tgt.raw;
                    arb->note_arrival(core.rank, e.tgt_link);
                    arb->enqueue(e, cycle);
                    ++accepted;
                }
            }
        }
        // At most one REQ per core per AIC clock, like the original open-loop path. If the head
        // granted txn has no REQ credit on its port, the next one (other port) may go first.
        CaEntry e;
        size_t idx = 0;
        for (; idx < 2; ++idx) {
            if (!arb->granted_at(core.rank, idx, cycle, e)) return;
            Endpoint* port = core.ports[e.port];
            if (port->chi_exist_credit(chi_interface::Req_CHANNEL) && admit(port)) break;
            ++ca_send_blocked;
        }
        if (idx == 2) {
            ++blocked;
            return;
        }
        Endpoint* port = core.ports[e.port];
        Transaction t;
        t.id = next_id++;
        t.link = e.tgt_link;
        t.ca_link = e.link;
        t.ca_ha = e.ha;
        t.src_die = port->die_id;
        t.src_port = port->encoded_port;
        t.dst_die = e.tgt_die;
        t.dst_port = e.tgt_enc;
        t.group = core.group;
        t.peer = core.group;
        t.op = op;
        t.bytes = bytes_per_txn;
        t.beats_total = beats_per_txn;
        t.offer = e.gen;
        chi_interface::CHIReqInfo req{};
        req.flit_srcid = port->encoded_port;
        req.flit_tgtid = e.tgt_enc;
        req.flit_txnid = t.id;
        req.flit_addr = 0x100000ull + uint64_t(t.id) * 64;
        req.flit_opcode = (op == TrafficOp::Write) ? kWriteOp : kReadOp;
        req.flit_paid = beats_per_txn;
        if (!port->try_send_req(req)) {
            ++ca_send_blocked;
            ++blocked;
            return;
        }
        arb->erase_granted(core.rank, idx);
        t.accepted = e.gen;
        t.sent = cycle;
        ++ca_sent;
        ++core.issued;
        ++core.issued_port[e.port];
        ++core.inflight;
        auto& g = groups[core.group];
        ++g.inflight;
        if (!g.first_issue) g.first_issue = cycle;
        by_id[t.id] = txns.size();
        txns.push_back(t);
        record_event("accepted", cycle, t, 0, 0);
        if (op == TrafficOp::Write)
            core.write_q.push_back({port, e.tgt_enc, e.tgt_die, t.id, beats_per_txn, true});
    }

    void release_link(Core& core, Transaction& t) {
        if (!t.link_counted) return;
        t.link_counted = false;
        if (core.link_inflight[t.link]) --core.link_inflight[t.link];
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
                    release_link(core, t);
                    mark_done(t, cycle);
                    if (dlywin_enabled()) dly_probe_done(core, t, cycle);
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
                    if (alw_sig != 0 && t.link_counted) alw_read_done(core, t, cycle);
                    if (lw_mode == 1 || lw_mode == 2) lw_read_done(core, t);
                    release_link(core, t);
                    mark_done(t, cycle);
                    if (dlywin_enabled()) dly_probe_done(core, t, cycle);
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

#pragma once
#include "TCsHighWay.h"
#include "TCrossStation.h"
#include "TMultiRing.h"
#include "TNetwork.h"
#include "TNetworkInterfaceRbrg.h"
#include "TRing.h"
#include "TRingConfig.h"
#include "CHIPort.h"
#include "ChiModule.h"
#include <algorithm>
#include <deque>
#include <functional>
#include <memory>
#include <string>
#include <utility>
#include <vector>

namespace r4 {

inline constexpr uint32_t kCores = 48;
inline constexpr uint32_t kRows = 6;
inline constexpr uint32_t kCols = 8;
inline constexpr uint32_t kFlitBytes = 64;
inline constexpr uint32_t kVaultLat = 40;
inline constexpr uint32_t kVaultBw = 2;       // 256 GB/s at 64 B, 2 GHz
inline constexpr uint32_t kRespQueue = 32;
inline constexpr uint32_t kVaultInflight = kVaultBw * kVaultLat + kRespQueue;
inline constexpr uint32_t kStaging = 10;      // SRAM staging per channel
inline constexpr uint32_t kRecvFifo = 2;      // CHIPort receive queue behind the eject stages
inline constexpr uint32_t kPullPerCycle = 2;  // receive FIFO -> SRAM, per channel
inline constexpr uint32_t kD2dPortBase = 48;  // H rows 48..53, V cols 54..61
inline constexpr uint32_t kD2dPorts = 14;
inline constexpr double kBasePeriodNs = 0.5;  // 2 GHz

inline uint32_t row_of(uint32_t id) { return id / kCols; }
inline uint32_t col_of(uint32_t id) { return id % kCols; }
inline uint32_t h_ring(uint32_t row) { return row; }
inline uint32_t v_ring(uint32_t col) { return kRows + col; }

enum class Op { Read, Write };
enum class Pattern { Uniform, Hotspot };

inline uint64_t pct(std::vector<uint32_t> v, double q) {
    if (v.empty()) return 0;
    std::sort(v.begin(), v.end());
    size_t i = static_cast<size_t>(q * (v.size() - 1));
    return v[i];
}

// Traffic and clock parameters of one reticle. Same field names as Soc3d.
struct ReticleCfg {
    uint32_t id = 0;
    double period_ns = kBasePeriodNs;
    std::string config_root;  // holds parameter_3ddram/
    std::string prefix = "r0";
    Op op = Op::Read;
    Pattern pattern = Pattern::Uniform;
    bool open_loop = false;
    double inject_prob = 0.1;
    uint64_t inject_seed = 1;
    uint64_t max_cycles = 20000;
    uint64_t warmup = 3000;
    uint32_t txns_per_core = 512;
    uint32_t window = 32;
    uint32_t hotspot_sources = 8;
    uint32_t hotspot_vault = 0;
    uint64_t watchdog = 20000;
    // External mode (WP2): traffic and completion logic live in the harness. The reticle
    // only steps the ring and exposes core send/receive and the D2D nodes.
    bool external = false;
    // Limited-capacity endpoint (external mode, cores only): receive FIFO of ep_fifo flits (all channels) drained at
    // ep_drain flits/cycle into the harness. 0 = unlimited (the flit goes straight to the harness).
    uint32_t ep_fifo = 0;
    double ep_drain = 0;
};

struct CoreState {
    struct Pending {
        uint32_t dst = 0;
        uint64_t offer_cycle = 0;
    };
    uint32_t generated = 0;
    uint32_t completed = 0;
    uint32_t inflight = 0;
    std::deque<Pending> waiting;
    uint64_t first_inject = ~0ull;
    uint64_t last_complete = 0;
    uint64_t lat_sum = 0;
    uint64_t rng = 1;
    bool hotspot_src = false;
};

struct Completion {
    uint64_t cycle = 0;
    uint32_t src = 0;
    uint32_t dst = 0;
    uint32_t lat = 0;
    uint32_t lat_offer = 0;
    bool hotspot_src = false;
};

// A flit ejected at a D2D node and handed to the harness.
struct D2dFlit {
    uint32_t channel = 0;   // chi_interface::EChannelType
    uint32_t src = 0;       // encoded srcid as carried on the ring
    uint32_t tgt = 0;       // encoded tgtid (the D2D node)
    uint32_t txn = 0;
    uint32_t opcode = 0;
    uint64_t cycle = 0;     // reticle tick at pull
};

class Reticle {
 public:
    explicit Reticle(const ReticleCfg& c) : c_(c) {}

    void build();  // construct ring, connect nodes, seed cores
    // One own-clock cycle. Returns false once the reticle is finished.
    void step();
    // Step every own edge with next_edge() <= t_ns.
    void step_until(double t_ns);
    double next_edge() const { return time_ + c_.period_ns; }
    bool done() const {
        if (c_.external) return finished_ || next_edge() > end_ns_ + 1e-9;
        return finished_ || ticks_ >= c_.max_cycles || all_done();
    }
    double time_ns() const { return time_; }
    void set_end_ns(double t) { end_ns_ = t; }
    void finish() { finished_ = true; }
    uint64_t ticks() const { return ticks_; }
    uint32_t id() const { return c_.id; }
    const ReticleCfg& cfg() const { return c_; }

    // D2D node API. port is 48..61.
    bool has_d2d() const { return !d2d_.empty(); }
    // Credit is per channel so that a full Dat txbuf never blocks Req/Rsp ejection.
    void add_d2d_credit(uint32_t port, uint32_t ch, uint32_t n) { d2d_.at(port - kD2dPortBase)->credit[ch] += n; }
    uint64_t eject_fail() const;  // cumulative failed ejections (flit circulates on) over all rings/CSs
    // Per ring, Dat VC: valid flit-slot-cycles the highway carried (library counter) and failed ejections.
    struct RingUse { uint32_t id = 0; bool horiz = false; uint32_t slots = 0; uint64_t flit_hops = 0, eject_fail = 0; };
    std::vector<RingUse> ring_use(uint32_t ch) const;
    void reset_ring_use(uint32_t ch);  // zero the library counters ring_use reads, so a later read spans only what follows
    // Flits sitting in a node output buffer on channel ch: accepted by the node, not yet on the ring.
    uint64_t node_queued(uint32_t ch) const;
    uint64_t ep_fifo_max() const { return ep_max_; }
    uint32_t ring_slots(uint32_t ch) const;  // min ring flit capacity of channel ch
    std::string d2d_dbg(uint32_t port) const;  // stall diagnostics
    uint32_t d2d_credit(uint32_t port, uint32_t ch) const { return d2d_.at(port - kD2dPortBase)->credit[ch]; }
    std::deque<D2dFlit>& d2d_rx(uint32_t port) { return d2d_.at(port - kD2dPortBase)->rx; }
    // Inject a flit at a D2D node toward core tgt_core (raw id). False if the node has no credit.
    bool d2d_inject(uint32_t port, uint32_t channel, uint32_t tgt_core, uint32_t txn, uint32_t opcode);

    // External mode API.
    std::function<void()> pre_cycle;   // before commit_all: harness injects (cores, D2D rx)
    std::function<void(uint32_t core, const D2dFlit&)> on_core_rx;  // flit delivered to a core
    std::function<void()> post_cycle;  // after pull: harness drains the D2D rx queues
    // Send from a core to tgt (raw core id or D2D port id of this reticle).
    bool core_send(uint32_t core, uint32_t ch, uint32_t tgt, uint32_t txn, uint32_t opcode);

    std::string summary_json() const;  // fields shared with soc3d's summary.json (doc scheme)
    uint64_t checksum() const;         // FNV over every completion (cycle, src, dst, lat)
    std::vector<uint32_t> latencies() const;
    std::vector<uint32_t> offer_latencies() const;
    uint64_t offered() const { return offered_; }
    uint64_t accepted() const { return accepted_; }
    uint64_t completed() const { return completed_; }
    uint64_t measure_done() const { return measure_done_; }
    uint64_t measure_lat() const { return measure_lat_; }
    uint64_t last_complete() const;
    bool frozen() const { return frozen_; }
    uint64_t inflight() const { return live_.size(); }
    uint64_t window_cycles() const;
    const std::vector<Completion>& done_list() const { return done_; }

 private:
    struct Node {
        chi_public_modules::ChiModule mod;
        uint32_t raw = 0;
        uint32_t encoded = 0;
        uint32_t credit[4] = {0, 0, 0, 0};  // D2D nodes: per-channel flits the harness can still accept
        std::deque<D2dFlit> rx;   // D2D nodes: pulled flits
        explicit Node(std::string name) : mod(std::move(name)) {}
    };
    struct VaultItem {
        uint32_t src = 0;
        uint32_t txn = 0;
        uint64_t ready = 0;
        bool is_dat = false;
    };
    struct Live {
        uint32_t src = 0;
        uint32_t dst = 0;
        uint32_t txn = 0;
        uint64_t gen = 0;
        uint64_t offered = 0;
    };

    ReticleCfg c_;
    chi_interface::TSocCfg cfg_;
    std::vector<soc_platform::DIE_TYPE> die_types_;
    std::unique_ptr<totem_v2_chi_ring::TMultiRing> noc_;
    std::vector<std::unique_ptr<Node>> nodes_;  // cores, indexed by raw id
    std::vector<std::unique_ptr<Node>> d2d_;    // D2D nodes, indexed by port - 48
    CoreState cores_[kCores];
    std::deque<D2dFlit> ep_q_[kCores];  // limited endpoint receive FIFO
    double ep_acc_[kCores] = {};
    uint64_t ep_max_ = 0;
    std::vector<uint64_t*> ej_cnt_;  // --- workload --- cached eject-fail counters (the library's, summed directly)
    std::deque<VaultItem> staging_[kCores];
    std::deque<VaultItem> vault_[kCores];
    std::deque<VaultItem> resp_[kCores];
    std::vector<Live> live_;
    std::vector<Completion> done_;
    double time_ = 0.0;  // private socTime of this reticle
    bool finished_ = false;
    bool frozen_ = false;
    uint32_t cs_off_h_ = 0;  // core CS shift when a west D2D CS is prepended
    uint32_t cs_off_v_ = 0;
    double end_ns_ = 1e300;
    uint64_t last_progress_ = 0;
    uint64_t ticks_ = 0;
    uint64_t offered_ = 0;
    uint64_t accepted_ = 0;
    uint64_t completed_ = 0;
    uint64_t blocked_ = 0;
    uint64_t vault_stall_ = 0;
    uint64_t measure_done_ = 0;
    uint64_t measure_lat_ = 0;
    uint64_t measure_lat_offer_ = 0;
    uint64_t hw_occ_sum_ = 0;
    uint64_t hw_cap_sum_ = 0;
    uint64_t hw_samples_ = 0;
    uint32_t next_txn_ = 1;
    uint64_t ingress_req_[kCores] = {};
    uint64_t hot_resp_occ_ = 0, hot_resp_nocrd_ = 0, hot_resp_empty_ = 0;
    uint64_t egress_resp_[kCores] = {};

    uint32_t encode(uint32_t raw) const { return cfg_.catDiePortId(raw); }
    void connect();
    void clear_fc();
    bool bernoulli(CoreState& c, double p);
    uint32_t pick_dst(uint32_t src);
    void step_cycle();
    void inject();
    bool send_request(uint32_t src, uint32_t dst, uint64_t offer_cycle);
    void pull();
    void pull_d2d();
    void pull_external();
    void vaults();
    void finish_one(uint32_t txn);
    void sample_highway();
    bool all_done() const;
};

}  // namespace r4

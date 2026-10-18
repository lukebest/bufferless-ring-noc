#pragma once
#include "CongestionCtrl.h"
#include "Endpoint.h"
#include "Mux3dio.h"
#include "TDaw.h++"
#include "TMultiRing.h"
#include "TrafficGen.h"
#include <array>
#include <functional>
#include <memory>
#include <string>
#include <unordered_map>
#include <vector>

namespace soc_sim {

struct RouteStats {
    uint64_t pairs = 0;
    uint64_t reachable = 0;
    uint64_t hop0 = 0, hop1 = 0, hop2 = 0, detour = 0;
};

struct OccupancySample {
    uint64_t cycle = 0;
    uint64_t highway_occ = 0;
    uint64_t wrap_fail = 0;
    uint64_t ni_inject_fail = 0;
    uint64_t live = 0;
    uint64_t accepted = 0;
    uint64_t offered = 0;
    uint64_t bytes_done = 0;
    uint64_t lat_sum = 0;
    uint64_t lat_n = 0;
    uint64_t rsp = 0;
    uint64_t dat = 0;
    uint64_t snp = 0;
    uint64_t blocked = 0;
    uint64_t done = 0;
};

struct GroupProgressSample {
    uint64_t tick = 0;
    double time_ns = 0;
    uint32_t group = 0;
    uint64_t bytes_done = 0;
    uint64_t txns_done = 0;
    uint64_t inflight = 0;
};

struct DieBox {
    uint32_t die_id = 0;
    soc_platform::DIE_TYPE type = soc_platform::DIE_TYPE::UT_DIE;
    chi_interface::TSocCfg cfg;
    std::unique_ptr<totem_v2_chi_ring::TMultiRing> ring;
    std::vector<std::unique_ptr<Endpoint>> endpoints;
    std::unordered_map<uint32_t, Endpoint*> by_encoded;
    bool constructed = false;
    std::string construct_error;
    std::array<RouteStats, 4> routes{};
    uint32_t ring_cnt = 0;
    uint32_t hring_cnt = 0;
};

class Soc {
 public:
    std::string config_root;
    std::string output_dir;
    std::string mode;
    std::string op_name = "read";
    std::string traffic_pattern = "uniform";
    uint32_t collective_root = 0;
    uint32_t collective_chunks = 1;
    std::string flow_control = "off";
    uint64_t max_cycles = 200;
    uint32_t max_outstanding = 0;
    uint32_t txns_per_pair = 4;
    uint32_t bytes_per_txn = 512;
    uint32_t beat_bytes = kBeatBytes;           // top-die DAT flit bytes
    uint32_t bottom_flit_bytes = 128;           // bottom-die DAT flit bytes (noc_setup.md:307)
    uint32_t sample_every = 500;
    bool strict_validate = false;
    uint32_t die_threads = 1;
    static constexpr uint64_t kValidateStride = 4096;
    uint32_t top_die_count = 12;
    bool open_loop = false;
    bool sub_rr = false;
    uint32_t dst_win_read = 0;
    uint32_t dst_win_write = 0;
    uint32_t dst_win_port = 0;
    uint32_t dst_win_lookahead = 0;
    uint32_t start_jitter_seed = 0;   // 0 = off; else per-core start delay in [0,15] cycles
    uint32_t dly_target_read = 0;
    uint32_t dly_target_write = 0;
    uint32_t dly_init = 16;
    uint32_t dly_min = 2;
    uint32_t dly_add = 1;
    // alw: adaptive per-(core, link) read window (see TrafficGen.h / Mux3dio.h). 0 = off.
    uint32_t alw_sig = 0;        // 0 off, 1 rtt, 2 mux
    uint32_t alw_wmin = 4;
    uint32_t alw_wmax = 512;
    uint32_t alw_winit = 0;
    uint32_t alw_md_shift = 1;
    uint32_t alw_ai = 1;
    uint32_t alw_ai_shift = 0;
    uint32_t alw_cut_gap = 500;
    uint32_t alw_rtt_ns = 200;
    uint32_t alw_rtt0_ns = 100;
    uint32_t alw_share = 0;
    double alw_share_frac = 0.5;
    uint32_t alw_mux_mode = 1;   // 1 occ, 2 bp, 3 either (mux signal only)
    uint32_t alw_mux_k = 32;
    uint32_t alw_bp_k = 1;
    uint32_t alw_multi = 0;
    uint32_t alw_multi_epoch = 100;  // ns
    // lw: adaptive dstwin on the 3DIO per-link read in-flight (see TrafficGen.h / Mux3dio.h).
    uint32_t lw_mode = 0;        // 0 off, 1 gate, 2 share, 3 pool
    uint32_t lw_hi = 32;
    uint32_t lw_lo = 12;
    uint32_t lw_thi = 64;
    uint32_t lw_tlo = 40;
    uint32_t lw_cap = 48;
    uint32_t lw_wmin = 12;
    uint32_t lw_winit = 12;
    uint32_t lw_pool = 48;
    uint32_t lw_base = 0;
    // Scene knobs (uniform pattern). Inactive cores get quota 0.
    uint32_t active_dies = 0;    // first N top dies issue; 0 = all
    uint32_t active_cores = 0;   // first N cores of each active die issue; 0 = all 10
    int32_t target_link = -1;    // active cores read only HAs behind this 3DIO link; -1 = all
    int32_t probe_core = -1;     // this core rank reads only probe_link HAs, never hotspot
    uint32_t probe_link = 0;
    uint32_t probe_txns = 0;     // probe core quota; 0 = its HAs x txns_per_pair
    double inject_prob = 1.0;
    uint64_t inject_seed = 1;
    uint64_t order_seed = 0;   // 0 = default HA walk order; else per-core cursor offset
    double hotspot_frac = 0;
    uint32_t hotspot_partition = 0;
    uint32_t hotspot_ha_count = 6;
    std::string cc_scheme = "none";
    std::string deficit_law = "drr";
    std::string deficit_side = "auto";
    std::string dbid_policy = "fcfs";
    uint32_t deficit_window = 64;
    uint32_t deficit_bits = 6;
    uint32_t deficit_delay = 3;
    double deficit_min_rate = 0.25;
    double cc_target = 0.20;
    double cc_alpha = 0.25;
    double cc_beta = 0.75;
    double cc_additive = 0.05;
    uint32_t cc_sample_stride = 25;
    uint32_t dbid_depth = 8;
    uint32_t dbid_read_depth = 2;
    uint32_t dbid_min_depth = 1;
    uint32_t dbid_max_depth = 32;
    CongestionCtrl congestion;
    // Central arbitration (cc_scheme ca_credit | ca_gislip | ca_rate). Times in ns.
    CaParams ca;
    double ca_rtt_ns = 50.0;
    double ca_period_ns = 12.8;
    double ca_rate_period_ns = 51.2;
    CentralArbiter central;
    std::unordered_map<uint32_t, uint32_t> port_to_core;
    double steady_offered_rate = 0;
    double steady_goodput = 0;
    double steady_avg_latency = 0;
    bool connect_devices = false;
    bool run_traffic = false;
    std::vector<uint32_t> die_ids;
    std::vector<soc_platform::DIE_TYPE> die_types;
    std::vector<std::unique_ptr<DieBox>> dies;
    Mux3dio mux;
    TrafficGen traffic;
    uint64_t ticks = 0;
    std::vector<OccupancySample> samples;
    std::vector<GroupProgressSample> group_samples;
    std::string abort_note;
    uint64_t heartbeat_accepted = ~0ull;
    uint64_t heartbeat_done = ~0ull;
    uint32_t heartbeat_phase = ~0u;

    void configure(const std::string& cfg_root, const std::string& out_dir, const std::string& run_mode);
    void construct();
    void connect();
    void load_mux_cfg();
    void wire_mux();
    void program_traffic();
    void step();
    void run();
    void dump_artifacts();

 private:
    double aic_acc_ = 0;
    double ha_acc_ = 0;
    double mux_acc_ = 0;
    DieBox* find_die(uint32_t die_id);
    Endpoint* find_ep(uint32_t die_id, uint32_t raw_port);
    void dump_routes(DieBox& die);
    void dump_return_routes();
    void dump_top_routes();
    void dump_ring_counts();
    void compute_steady();
    void dump_die_ring_summary();
    void collect_dat_nis(DieBox& die, uint32_t encoded,
                         const std::function<void(totem_v2_chi_ring::TNetworkInterfaceBase*)>& fn);
    void sample_occupancy();
    void sample_groups();
    void bind_control();
    void apply_tag_controls();
    void dump_cc_stats();
    void dump_dbid_stats();
    void explicit_init(DieBox& die);
    std::unordered_map<void*, uint64_t> itag_seen_;
    uint64_t tag_etag_prev_ = 0;
    bool route_ok(DieBox& die, uint32_t channel, uint32_t src_enc, uint32_t dst_enc) const;
    static bool clock_edge(double& acc, double period);
};

} // namespace soc_sim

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
    std::string flow_control = "off";
    std::string cc_scheme = "none";
    std::string deficit_law = "drr";
    uint32_t deficit_window = 16;
    uint32_t deficit_bits = 6;
    uint32_t deficit_delay = 3;
    double deficit_min_rate = 0.25;
    double cc_target = 0.20;
    double cc_alpha = 0.25;
    double cc_beta = 0.75;
    double cc_additive = 0.05;
    uint32_t dbid_depth = 8;
    uint32_t dbid_read_depth = 2;
    uint32_t dbid_min_depth = 1;
    uint32_t dbid_max_depth = 32;
    std::string dbid_policy = "fcfs";
    std::string deficit_side = "auto";
    uint32_t cc_sample_stride = 25;
    std::string target_name = "ha";
    uint64_t max_cycles = 200;
    uint32_t max_outstanding = 512;
    uint32_t txns_per_pair = 4;
    uint32_t bytes_per_txn = 512;
    uint32_t beat_bytes = 64;
    uint32_t sample_every = 500;
    uint32_t top_die_count = 12;
    uint32_t bottom_dat_cap_each = 96;
    uint32_t l15_latency = 8;
    bool open_loop = false;
    bool src_account = false;
    double inject_prob = 1.0;
    uint64_t inject_seed = 1;
    std::string itag_policy = "fixed";
    uint32_t itag_max_tags = 1;
    uint32_t itag_window = 64;
    uint32_t itag_thr_min = 1;
    uint32_t itag_age_boost = 4;
    bool etag_fc = false;
    uint32_t etag_max_slots = 1;
    std::string etag_fc_level = "1 2 4 8";
    uint32_t tag_cap_cur = 0;
    uint32_t tag_cap_min = 8;
    uint64_t tag_etag_prev = 0;
    std::unordered_map<void*, uint64_t> itag_seen;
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
    CongestionCtrl congestion;
    std::unordered_map<uint32_t, uint32_t> port_to_core;
    std::unordered_map<uint32_t, uint32_t> port_to_cs;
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
    DieBox* find_die(uint32_t die_id);
    Endpoint* find_ep(uint32_t die_id, uint32_t raw_port);
    void dump_routes(DieBox& die);
    void dump_return_routes();
    void dump_top_routes();
    void dump_ring_counts();
    void bind_control();
    void apply_tag_controls();
    void compute_steady();
    void dump_cc_stats();
    void dump_dbid_stats();
    void dump_die_ring_summary();
    void collect_dat_nis(DieBox& die, uint32_t encoded,
                         const std::function<void(totem_v2_chi_ring::TNetworkInterfaceBase*)>& fn);
    void sample_occupancy();
    void sample_groups();
    void explicit_init(DieBox& die);
    bool route_ok(DieBox& die, uint32_t channel, uint32_t src_enc, uint32_t dst_enc) const;
};

} // namespace soc_sim

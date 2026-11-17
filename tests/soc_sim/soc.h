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
    MemParams mem;                              // HA L2/HBM and COC L1.5 behaviour (MemModel.h)
    bool dat_dir_sub = false;                   // write DAT on sub 1, read DAT on sub 0 (Endpoint.h)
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
    uint32_t alw_sig = 0;        // 0 off, 1 rtt, 2 mux, 3 psw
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
    // psw (alw_sig == 3). Ignored by rtt/mux, so an absent flag stays bit-identical.
    uint32_t alw_priv = 8;
    uint32_t alw_pool = 16;
    uint32_t alw_epoch_ns = 256;
    uint32_t alw_k = 1;
    uint32_t alw_kshift = 0;
    uint32_t alw_halve = 0;
    uint32_t alw_selfc = 0;      // psw: completions/epoch that mark a core self-limited; 0 = off
    uint32_t alw_selfmode = 1;   // psw: 1 = no window while self-limited; 2 = ignore cong, keep P and pool
    uint32_t alw_hyst = 1;       // psw: consecutive epochs the congestion test must hold; 1 = immediate
    // lbw (alw_sig == 4): 3DIO busy thresholds in owed read txns, AIC window steps, CBusy merge.
    uint32_t alw_t1 = 64;
    uint32_t alw_t2 = 96;
    uint32_t alw_t3 = 160;
    uint32_t alw_grow = 1;
    uint32_t alw_cut = 1;
    uint32_t alw_merge = 0;
    uint32_t alw_gate = 1;  // pcb (alw_sig 5): borrow only while the link's CBusy level < gate
    uint32_t alw_hold = 0;      // pcb: >0 = hold the gate closed this many strobes after a busy beat
    uint32_t alw_hold_div = 48; // pcb: AIC cycles per hold strobe
    uint32_t alw_beats = 0;     // pcb: window units are 64 B read beats
    uint32_t alw_local = 0;     // pcb: L1.5 (COC) reads bypass the link window
    uint32_t alw_lwin = 0;      // pcb: L1.5 reads use their own window of this many beats
    uint32_t alw_wpool = 0;     // pcb: per-core write pool above the per-link write window
    uint32_t alw_wgate = 0;     // pcb: 1 = write borrows need the read gate open, 2 = the write gate
    uint32_t alw_wt1 = 0;       // pcb wgate 2: owed-write threshold (txns) for level 1; 0 = t1
    uint32_t alw_lfloor = 0;    // pcb lwin: minimum weight (beats) of one L1.5 read
    uint32_t alw_wbusy = 0;     // pcb: no write borrow while the core holds more unsent write beats
    uint32_t alw_rfloor = 0;    // pcb beats: minimum weight (beats) of any read in its link window
    uint32_t alw_ct1 = 0, alw_ct2 = 0, alw_ct3 = 0;  // l15: COC owed-read-beat thresholds for CBusy 1/2/3
    uint32_t alw_ltmo = 0;      // lpred: ns before an unrefreshed L1.5 mark falls back to 3DIO (0 = off)
    uint32_t alw_lunf = 0;      // lpred: 1 = an L1.5 read on a group with no COC-marked DAT yet weighs beats, not lfloor
    uint32_t alw_hwla = 0;      // 1 = one-cycle hardware lookahead: admission on a start-of-AIC-cycle snapshot, one accept per port per cycle (needs lookahead); 0 = live checks, unlimited accepts
    uint32_t alw_rdlat = 0;     // rdpri gate (ns): deeper read scan only while the core's read-latency EWMA exceeds its write-latency EWMA by more than this; 0 = rdpri unconditional
    uint32_t alw_rdpri = 0;     // mixed_rw + lookahead: >0 = read-priority scan over the first max(lookahead, rdpri) entries
    uint32_t alw_lsize = 0;     // lpred: >0 = reads with beats >= lsize on an unconfirmed group are not L1.5-exempt (3DIO)
    uint32_t alw_ltmode = 0;    // lpred+ltmo: 1 = arm the timeout timer only while the group is not confirmed
    uint32_t alw_lpred = 0;  // lwin: L1.5 class from the COC hit mark on earlier read DATs, not the target
    uint32_t alw_lpool = 0;     // pcb lwin: shared L1.5 pool (beats) above lwin, summed over groups
    uint32_t alw_wtot = 0;      // pcb: per-core cap on all write units, gating borrows above the link window
    // SOC_LBW_TRACE=1: run the 3DIO owed-beat counters in any config (stamps only a CBusy that
    // non-lbw configs ignore) and write text/lbw_trace.csv every 20 ns.
    bool lbw_trace = false;
    std::vector<std::vector<uint16_t>> lbw_trace_rows;
    // SOC_LINK_TS=1: every 20 ns, per 3DIO link, cumulative DAT flits up/down and the DAT ingress
    // queue on each side; written to text/link_ts.csv. Diagnostic only.
    bool link_ts = false;
    std::vector<std::vector<uint32_t>> link_ts_rows;
    double inject_prob = 1.0;
    uint64_t inject_seed = 1;
    uint64_t order_seed = 0;   // 0 = default HA walk order; else per-core cursor offset
    // Empty: every core injects (bit-identical to the historical run). Otherwise a
    // comma-separated list of core ranks; other ranks keep their slot but quota 0.
    std::string active_cores;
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

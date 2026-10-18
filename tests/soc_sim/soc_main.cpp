#include "soc.h"
#include "TSpdLogger.h"
#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <vector>

int main(int argc, char** argv) {
    std::string mode = "A";
    std::string config;
    std::string output;
    std::string op = "read";
    std::string traffic_pattern = "uniform";
    uint32_t collective_root = 0;
    uint32_t collective_chunks = 1;
    std::string flow = "off";
    uint64_t cycles = 200;
    uint32_t outstanding = 0;
    uint32_t txns_per_pair = 4;
    uint32_t bytes_per_txn = 512;
    uint32_t bottom_flit_bytes = 128;
    uint32_t sample_every = 500;
    uint32_t top_dies = 12;
    bool open_loop = false;
    bool sub_rr = false;
    uint32_t dst_win_read = 0;
    uint32_t dst_win_write = 0;
    uint32_t dst_win_port = 0;
    uint32_t dst_win_lookahead = 0;
    uint32_t start_jitter_seed = 0;
    uint32_t dly_target_read = 0;
    uint32_t dly_target_write = 0;
    uint32_t dly_init = 16;
    uint32_t dly_min = 2;
    uint32_t dly_add = 1;
    uint32_t alw_sig = 0;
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
    uint32_t alw_mux_mode = 1;
    uint32_t alw_mux_k = 32;
    uint32_t alw_bp_k = 1;
    uint32_t alw_multi = 0;
    uint32_t alw_multi_epoch = 100;
    uint32_t lw_mode = 0, lw_hi = 32, lw_lo = 12, lw_thi = 64, lw_tlo = 40, lw_cap = 48;
    uint32_t lw_wmin = 12, lw_winit = 12, lw_pool = 48, lw_base = 0;
    uint32_t active_dies = 0, active_cores = 0, probe_link = 0, probe_txns = 0;
    int32_t target_link = -1, probe_core = -1;
    double inject_prob = 1.0;
    uint64_t inject_seed = 1;
    uint64_t order_seed = 0;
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
    uint32_t dbid_depth = 8;
    uint32_t dbid_read_depth = 2;
    uint32_t dbid_min_depth = 1;
    uint32_t dbid_max_depth = 32;
    double ca_rtt = 50.0, ca_period = 12.8, ca_rate_period = 51.2, ca_headroom = 1.0;
    uint32_t ca_iters = 1, ca_look = 4, ca_link_credit = 96, ca_ha_credit = 64;
    uint32_t ca_core_grants = 2, ca_qdepth = 64, ca_burst = 4;
    bool ca_group = false;
    bool strict_validate = false;
    uint32_t die_threads = 1;
    for (int i = 1; i < argc; ++i) {
        auto take = [&](const char* key) {
            if (std::strcmp(argv[i], key) || i + 1 >= argc) return false;
            ++i;
            return true;
        };
        if (take("--mode")) mode = argv[i];
        else if (take("--config")) config = argv[i];
        else if (take("--output")) output = argv[i];
        else if (take("--cycles")) cycles = std::strtoull(argv[i], nullptr, 10);
        else if (take("--outstanding")) outstanding = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--op")) op = argv[i];
        else if (take("--traffic-pattern")) traffic_pattern = argv[i];
        else if (take("--collective-root"))
            collective_root = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--collective-chunks"))
            collective_chunks = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--txns-per-pair")) txns_per_pair = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--bytes-per-txn")) bytes_per_txn = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--bottom-flit-bytes"))
            bottom_flit_bytes = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--sample-every")) sample_every = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--top-dies")) top_dies = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--flow-control")) flow = argv[i];
        else if (!std::strcmp(argv[i], "--open-loop")) open_loop = true;
        else if (!std::strcmp(argv[i], "--sub-rr")) sub_rr = true;
        else if (take("--dst-win-read"))
            dst_win_read = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--dst-win-write"))
            dst_win_write = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--dst-win-port"))
            dst_win_port = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--dst-win-lookahead"))
            dst_win_lookahead = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--start-jitter-seed"))
            start_jitter_seed = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--dly-target-read"))
            dly_target_read = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--dly-target-write"))
            dly_target_write = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--dly-init"))
            dly_init = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--dly-min"))
            dly_min = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--dly-add"))
            dly_add = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-sig")) {
            const std::string v = argv[i];
            if (v == "off") alw_sig = 0;
            else if (v == "rtt") alw_sig = 1;
            else if (v == "mux") alw_sig = 2;
            else { std::cerr << "--alw-sig must be off, rtt or mux\n"; return 2; }
        }
        else if (take("--alw-mux-mode")) {
            const std::string v = argv[i];
            if (v == "occ") alw_mux_mode = 1;
            else if (v == "bp") alw_mux_mode = 2;
            else if (v == "either") alw_mux_mode = 3;
            else { std::cerr << "--alw-mux-mode must be occ, bp or either\n"; return 2; }
        }
        else if (take("--alw-wmin")) alw_wmin = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-winit")) alw_winit = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-bp-k")) alw_bp_k = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-wmax")) alw_wmax = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-md-shift")) alw_md_shift = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-ai")) alw_ai = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-ai-shift")) alw_ai_shift = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-cut-gap")) alw_cut_gap = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-rtt-ns")) alw_rtt_ns = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-rtt0-ns")) alw_rtt0_ns = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-share")) alw_share = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-share-frac")) alw_share_frac = std::strtod(argv[i], nullptr);
        else if (take("--alw-mux-k")) alw_mux_k = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-multi")) alw_multi = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-multi-epoch")) alw_multi_epoch = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--lw-mode")) {
            const std::string v = argv[i];
            if (v == "off") lw_mode = 0;
            else if (v == "gate") lw_mode = 1;
            else if (v == "share") lw_mode = 2;
            else if (v == "pool") lw_mode = 3;
            else { std::cerr << "--lw-mode must be off, gate, share or pool\n"; return 2; }
        }
        else if (take("--lw-hi")) lw_hi = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--lw-lo")) lw_lo = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--lw-thi")) lw_thi = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--lw-tlo")) lw_tlo = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--lw-cap")) lw_cap = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--lw-wmin")) lw_wmin = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--lw-winit")) lw_winit = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--lw-pool")) lw_pool = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--lw-base")) lw_base = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--active-dies")) active_dies = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--active-cores")) active_cores = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--target-link")) target_link = static_cast<int32_t>(std::strtol(argv[i], nullptr, 10));
        else if (take("--probe-core")) probe_core = static_cast<int32_t>(std::strtol(argv[i], nullptr, 10));
        else if (take("--probe-link")) probe_link = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--probe-txns")) probe_txns = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--inject-prob")) inject_prob = std::strtod(argv[i], nullptr);
        else if (take("--inject-seed")) inject_seed = std::strtoull(argv[i], nullptr, 10);
        else if (take("--order-seed")) order_seed = std::strtoull(argv[i], nullptr, 10);
        else if (take("--hotspot-frac")) hotspot_frac = std::strtod(argv[i], nullptr);
        else if (take("--hotspot-partition"))
            hotspot_partition = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--hotspot-ha-count"))
            hotspot_ha_count = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--cc-scheme")) cc_scheme = argv[i];
        else if (take("--deficit-law")) deficit_law = argv[i];
        else if (take("--deficit-side")) deficit_side = argv[i];
        else if (take("--deficit-window"))
            deficit_window = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--deficit-bits"))
            deficit_bits = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--deficit-delay"))
            deficit_delay = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--deficit-min-rate")) deficit_min_rate = std::strtod(argv[i], nullptr);
        else if (take("--cc-target")) cc_target = std::strtod(argv[i], nullptr);
        else if (take("--cc-alpha")) cc_alpha = std::strtod(argv[i], nullptr);
        else if (take("--cc-beta")) cc_beta = std::strtod(argv[i], nullptr);
        else if (take("--cc-additive")) cc_additive = std::strtod(argv[i], nullptr);
        else if (take("--dbid-depth"))
            dbid_depth = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--dbid-read-depth"))
            dbid_read_depth = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--dbid-min-depth"))
            dbid_min_depth = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--dbid-max-depth"))
            dbid_max_depth = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--dbid-policy")) dbid_policy = argv[i];
        else if (take("--ca-rtt")) ca_rtt = std::strtod(argv[i], nullptr);
        else if (take("--ca-period")) ca_period = std::strtod(argv[i], nullptr);
        else if (take("--ca-rate-period")) ca_rate_period = std::strtod(argv[i], nullptr);
        else if (take("--ca-headroom")) ca_headroom = std::strtod(argv[i], nullptr);
        else if (take("--ca-iters")) ca_iters = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--ca-grain")) ca_group = std::strcmp(argv[i], "group") == 0;
        else if (take("--ca-look")) ca_look = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--ca-link-credit"))
            ca_link_credit = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--ca-ha-credit"))
            ca_ha_credit = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--ca-core-grants"))
            ca_core_grants = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--ca-qdepth")) ca_qdepth = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--ca-burst")) ca_burst = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (!std::strcmp(argv[i], "--strict-validate")) strict_validate = true;
        else if (take("--die-threads"))
            die_threads = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else {
            std::cerr << "unknown argument " << argv[i] << "\n";
            return 2;
        }
    }
    if (config.empty() || output.empty()) {
        std::cerr << "Usage: soc_sim --mode A|B|C --config DIR --output DIR [--op read|write]\n";
        return 2;
    }
    if (mode != "A" && mode != "B" && mode != "C") {
        std::cerr << "--mode must be A, B or C\n";
        return 2;
    }
    if (op != "read" && op != "write") {
        std::cerr << "--op must be read or write\n";
        return 2;
    }
    if (bottom_flit_bytes < soc_sim::kBeatBytes || bottom_flit_bytes % soc_sim::kBeatBytes) {
        std::cerr << "--bottom-flit-bytes must be a multiple of " << soc_sim::kBeatBytes << "\n";
        return 2;
    }
    if (bottom_flit_bytes > soc_sim::kBeatBytes && bytes_per_txn % bottom_flit_bytes) {
        std::cerr << "--bytes-per-txn must be a multiple of --bottom-flit-bytes\n";
        return 2;
    }
    if (flow != "off" && flow != "on") {
        std::cerr << "--flow-control must be off or on\n";
        return 2;
    }
    if (!top_dies || top_dies > chi_interface::kSocTopDieCount) {
        std::cerr << "--top-dies must be 1..12\n";
        return 2;
    }
    const std::vector<std::string> patterns = {
        "uniform", "broadcast", "gather", "reduce", "allgather", "allreduce", "alltoall"};
    if (std::find(patterns.begin(), patterns.end(), traffic_pattern) == patterns.end()) {
        std::cerr << "--traffic-pattern is not supported\n";
        return 2;
    }
    if (traffic_pattern != "uniform" && collective_root >= top_dies * 10) {
        std::cerr << "--collective-root is outside the configured rank count\n";
        return 2;
    }
    if (!(inject_prob >= 0.0 && inject_prob <= 1.0)) {
        std::cerr << "--inject-prob must be in [0,1]\n";
        return 2;
    }
    if (!sample_every) sample_every = 1;
    SPD_LOGGER::esl_log::set_interval(1e9);
    const auto text_dir = std::filesystem::path(output) / "out";
    std::filesystem::create_directories(text_dir);
    std::filesystem::current_path(text_dir);
    soc_sim::Soc soc;
    soc.max_cycles = cycles;
    soc.max_outstanding = outstanding;
    soc.txns_per_pair = txns_per_pair;
    soc.bytes_per_txn = bytes_per_txn;
    soc.beat_bytes = soc_sim::kBeatBytes;
    soc.bottom_flit_bytes = bottom_flit_bytes;
    soc.sample_every = sample_every;
    soc.top_die_count = top_dies;
    soc.op_name = op;
    soc.traffic_pattern = traffic_pattern;
    soc.collective_root = collective_root;
    soc.collective_chunks = collective_chunks ? collective_chunks : 1;
    soc.flow_control = flow;
    soc.open_loop = open_loop;
    soc.sub_rr = sub_rr;
    soc.dst_win_read = dst_win_read;
    soc.dst_win_write = dst_win_write;
    soc.dst_win_port = dst_win_port;
    soc.dst_win_lookahead = dst_win_lookahead;
    soc.start_jitter_seed = start_jitter_seed;
    soc.dly_target_read = dly_target_read;
    soc.dly_target_write = dly_target_write;
    soc.dly_init = dly_init;
    soc.dly_min = dly_min;
    soc.dly_add = dly_add;
    soc.alw_sig = alw_sig;
    soc.alw_wmin = alw_wmin;
    soc.alw_wmax = alw_wmax;
    soc.alw_winit = alw_winit;
    soc.alw_bp_k = alw_bp_k;
    soc.alw_md_shift = alw_md_shift;
    soc.alw_ai = alw_ai;
    soc.alw_ai_shift = alw_ai_shift;
    soc.alw_cut_gap = alw_cut_gap;
    soc.alw_rtt_ns = alw_rtt_ns;
    soc.alw_rtt0_ns = alw_rtt0_ns;
    soc.alw_share = alw_share;
    soc.alw_share_frac = alw_share_frac;
    soc.alw_mux_mode = alw_mux_mode;
    soc.alw_mux_k = alw_mux_k;
    soc.alw_multi = alw_multi;
    soc.alw_multi_epoch = alw_multi_epoch;
    soc.lw_mode = lw_mode;
    soc.lw_hi = lw_hi;
    soc.lw_lo = lw_lo;
    soc.lw_thi = lw_thi;
    soc.lw_tlo = lw_tlo;
    soc.lw_cap = lw_cap;
    soc.lw_wmin = lw_wmin;
    soc.lw_winit = lw_winit;
    soc.lw_pool = lw_pool;
    soc.lw_base = lw_base;
    soc.active_dies = active_dies;
    soc.active_cores = active_cores;
    soc.target_link = target_link;
    soc.probe_core = probe_core;
    soc.probe_link = probe_link;
    soc.probe_txns = probe_txns;
    soc.inject_prob = inject_prob;
    soc.inject_seed = inject_seed;
    soc.order_seed = order_seed;
    soc.hotspot_frac = hotspot_frac;
    soc.hotspot_partition = hotspot_partition;
    soc.hotspot_ha_count = hotspot_ha_count;
    soc.cc_scheme = cc_scheme;
    soc.deficit_law = deficit_law;
    soc.deficit_side = deficit_side;
    soc.deficit_window = deficit_window;
    soc.deficit_bits = deficit_bits;
    soc.deficit_delay = deficit_delay;
    soc.deficit_min_rate = deficit_min_rate;
    soc.cc_target = cc_target;
    soc.cc_alpha = cc_alpha;
    soc.cc_beta = cc_beta;
    soc.cc_additive = cc_additive;
    soc.dbid_depth = dbid_depth;
    soc.dbid_read_depth = dbid_read_depth;
    soc.dbid_min_depth = dbid_min_depth;
    soc.dbid_max_depth = dbid_max_depth;
    soc.dbid_policy = dbid_policy;
    soc.ca_rtt_ns = ca_rtt;
    soc.ca_period_ns = ca_period;
    soc.ca_rate_period_ns = ca_rate_period;
    soc.ca.iters = ca_iters;
    soc.ca.group_grain = ca_group;
    soc.ca.look = ca_look;
    soc.ca.link_credit = ca_link_credit;
    soc.ca.ha_credit = ca_ha_credit;
    soc.ca.core_grants = ca_core_grants;
    soc.ca.qdepth = ca_qdepth;
    soc.ca.headroom = ca_headroom;
    soc.ca.burst = ca_burst;
    soc.strict_validate = strict_validate;
    soc.die_threads = die_threads ? die_threads : 1;
    soc.configure(config, output, mode);
    std::ofstream events((text_dir / "events.csv").string());
    events << "event,cycle,id,src_die,dst_die,offer,accepted,rsp_lat,dat_lat,snp_lat,phase,peer\n";
    soc.traffic.events = &events;
    int code = 0;
    try {
        soc.construct();
        if (soc.abort_note.empty()) soc.connect();
        if (soc.abort_note.empty()) soc.load_mux_cfg();
        if (soc.abort_note.empty()) soc.wire_mux();
        if (soc.abort_note.empty()) soc.program_traffic();
        if (soc.abort_note.empty()) soc.run();
    } catch (const std::exception& e) {
        soc.abort_note = e.what();
        code = 1;
        std::cerr << "exception: " << e.what() << std::endl;
    } catch (...) {
        soc.abort_note = "unknown exception";
        code = 1;
    }
    try {
        soc.dump_artifacts();
    } catch (const std::exception& e) {
        std::cerr << "dump failed: " << e.what() << std::endl;
        code = 1;
    }
    std::cout << "soc_sim mode=" << mode << " op=" << op << " ticks=" << soc.ticks
              << " accepted=" << soc.traffic.accepted
              << " done=" << soc.traffic.completed_txns
              << " bytes=" << soc.traffic.bytes_done
              << " abort=" << soc.abort_note << std::endl;
    if (!soc.abort_note.empty() && code == 0) code = 1;
    return code;
}

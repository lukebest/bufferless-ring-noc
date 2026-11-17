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
    uint32_t alw_priv = 8;
    uint32_t alw_pool = 16;
    uint32_t alw_epoch_ns = 256;
    uint32_t alw_k = 1;
    uint32_t alw_kshift = 0;
    uint32_t alw_halve = 0;
    uint32_t alw_selfc = 0;
    uint32_t alw_selfmode = 1;
    uint32_t alw_hyst = 1;
    uint32_t alw_t1 = 64, alw_t2 = 96, alw_t3 = 160, alw_grow = 1, alw_cut = 1, alw_merge = 0, alw_gate = 1, alw_hold = 0, alw_hold_div = 48;
    uint32_t alw_beats = 0, alw_local = 0, alw_lwin = 0, alw_wpool = 0, alw_wgate = 0, alw_wt1 = 0, alw_lfloor = 0, alw_wtot = 0, alw_wbusy = 0, alw_lpool = 0, alw_rfloor = 0, alw_ct1 = 0, alw_ct2 = 0, alw_ct3 = 0, alw_lpred = 0, alw_ltmo = 0, alw_lunf = 0, alw_ltmode = 0, alw_lsize = 0, alw_rdpri = 0, alw_rdlat = 0, alw_hwla = 0;
    double inject_prob = 1.0;
    uint64_t inject_seed = 1;
    uint64_t order_seed = 0;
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
    uint32_t dbid_depth = 8;
    uint32_t dbid_read_depth = 2;
    uint32_t dbid_min_depth = 1;
    uint32_t dbid_max_depth = 32;
    bool strict_validate = false;
    uint32_t die_threads = 1;
    soc_sim::MemParams mem;
    bool dat_dir_sub = false;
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
            else if (v == "psw") alw_sig = 3;
            else if (v == "lbw") alw_sig = 4;
            else if (v == "pcb") alw_sig = 5;
            else { std::cerr << "--alw-sig must be off, rtt, mux, psw, lbw or pcb\n"; return 2; }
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
        else if (take("--alw-priv")) alw_priv = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-pool")) alw_pool = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-epoch-ns")) alw_epoch_ns = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-k")) alw_k = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-kshift")) alw_kshift = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-halve")) alw_halve = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-selfc")) alw_selfc = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-selfmode")) alw_selfmode = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-hyst")) alw_hyst = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-t1")) alw_t1 = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-t2")) alw_t2 = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-t3")) alw_t3 = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-grow")) alw_grow = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-cut")) alw_cut = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-merge")) alw_merge = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-gate")) alw_gate = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-hold")) alw_hold = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-hold-div")) alw_hold_div = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-beats")) alw_beats = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-local")) alw_local = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-lwin")) alw_lwin = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-wpool")) alw_wpool = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-wgate")) alw_wgate = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-wt1")) alw_wt1 = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-lfloor")) alw_lfloor = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-wtot")) alw_wtot = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-rfloor")) alw_rfloor = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-ct1")) alw_ct1 = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-ct2")) alw_ct2 = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-ct3")) alw_ct3 = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-lpred")) alw_lpred = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-ltmo")) alw_ltmo = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-lunf")) alw_lunf = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-ltmode")) alw_ltmode = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-lsize")) alw_lsize = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-rdpri")) alw_rdpri = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-rdlat")) alw_rdlat = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-hwla")) alw_hwla = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-lpool")) alw_lpool = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--alw-wbusy")) alw_wbusy = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--l2-mode")) {
            const std::string v = argv[i];
            if (v == "off") mem.l2_mode = 0;
            else if (v == "hit") mem.l2_mode = 1;
            else if (v == "miss_clean") mem.l2_mode = 2;
            else if (v == "miss_dirty") mem.l2_mode = 3;
            else { std::cerr << "--l2-mode must be off, hit, miss_clean or miss_dirty\n"; return 2; }
        }
        else if (take("--l2-hit-ns")) mem.l2_hit_ns = std::strtod(argv[i], nullptr);
        else if (take("--hbm-lat-ns")) mem.hbm_lat_ns = std::strtod(argv[i], nullptr);
        else if (take("--hbm-bw")) mem.hbm_bw = std::strtod(argv[i], nullptr);
        else if (take("--l2-sector-bytes"))
            mem.sector_bytes = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--l2-partial-fill")) mem.partial_fill = std::strtoul(argv[i], nullptr, 10) != 0;
        else if (take("--l15")) mem.l15 = std::strtoul(argv[i], nullptr, 10) != 0;
        else if (take("--dat-dir-sub")) dat_dir_sub = std::strtoul(argv[i], nullptr, 10) != 0;
        else if (take("--l15-lat-ns")) mem.l15_lat_ns = std::strtod(argv[i], nullptr);
        else if (take("--l15-bw")) mem.l15_bw = std::strtod(argv[i], nullptr);
        else if (take("--inject-prob")) inject_prob = std::strtod(argv[i], nullptr);
        else if (take("--inject-seed")) inject_seed = std::strtoull(argv[i], nullptr, 10);
        else if (take("--order-seed")) order_seed = std::strtoull(argv[i], nullptr, 10);
        else if (take("--active-cores")) active_cores = argv[i];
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
    if (op != "read" && op != "write" && op != "rw") {
        std::cerr << "--op must be read, write or rw\n";
        return 2;
    }
    if (op == "rw" && (open_loop || traffic_pattern != "uniform")) {
        std::cerr << "--op rw needs closed-loop uniform traffic\n";
        return 2;
    }
    if (mem.l15 && (op != "read" || mem.l2_mode)) {
        std::cerr << "--l15 1 needs --op read and --l2-mode off\n";
        return 2;
    }
    if (!(mem.hbm_bw > 0) || !mem.sector_bytes) {
        std::cerr << "--hbm-bw and --l2-sector-bytes must be positive\n";
        return 2;
    }
    if (bottom_flit_bytes < soc_sim::kBeatBytes || bottom_flit_bytes % soc_sim::kBeatBytes) {
        std::cerr << "--bottom-flit-bytes must be a multiple of " << soc_sim::kBeatBytes << "\n";
        return 2;
    }
    // A txn is whole top beats, and either fits in one bottom flit or is whole bottom flits.
    if (!bytes_per_txn || bytes_per_txn % soc_sim::kBeatBytes ||
        (bytes_per_txn > bottom_flit_bytes && bytes_per_txn % bottom_flit_bytes)) {
        std::cerr << "--bytes-per-txn must be a multiple of " << soc_sim::kBeatBytes
                  << " and below or a multiple of --bottom-flit-bytes\n";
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
    soc.alw_priv = alw_priv;
    soc.alw_pool = alw_pool;
    soc.alw_epoch_ns = alw_epoch_ns;
    soc.alw_k = alw_k;
    soc.alw_kshift = alw_kshift;
    soc.alw_halve = alw_halve;
    soc.alw_selfc = alw_selfc;
    soc.alw_selfmode = alw_selfmode;
    soc.alw_hyst = alw_hyst;
    soc.alw_t1 = alw_t1;
    soc.alw_t2 = alw_t2;
    soc.alw_t3 = alw_t3;
    soc.alw_grow = alw_grow;
    soc.alw_cut = alw_cut;
    soc.alw_merge = alw_merge;
    soc.alw_gate = alw_gate;
    soc.alw_hold = alw_hold;
    soc.alw_hold_div = alw_hold_div;
    soc.alw_beats = alw_beats;
    soc.alw_local = alw_local;
    soc.alw_lwin = alw_lwin;
    soc.alw_wpool = alw_wpool;
    soc.alw_wgate = alw_wgate;
    soc.alw_wt1 = alw_wt1;
    soc.alw_lfloor = alw_lfloor;
    soc.alw_wtot = alw_wtot;
    soc.alw_wbusy = alw_wbusy;
    soc.alw_lpool = alw_lpool;
    soc.alw_rfloor = alw_rfloor;
    soc.alw_ct1 = alw_ct1;
    soc.alw_ct2 = alw_ct2;
    soc.alw_ct3 = alw_ct3;
    soc.alw_lpred = alw_lpred;
    soc.alw_ltmo = alw_ltmo;
    soc.alw_lunf = alw_lunf;
    soc.alw_ltmode = alw_ltmode;
    soc.alw_lsize = alw_lsize;
    soc.alw_rdpri = alw_rdpri;
    soc.alw_rdlat = alw_rdlat;
    soc.alw_hwla = alw_hwla;
    soc.mem = mem;
    soc.dat_dir_sub = dat_dir_sub;
    soc.inject_prob = inject_prob;
    soc.inject_seed = inject_seed;
    soc.order_seed = order_seed;
    soc.active_cores = active_cores;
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

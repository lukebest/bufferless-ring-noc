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
    std::string flow = "off";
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
    std::string target = "ha";
    uint64_t cycles = 200;
    uint32_t outstanding = 512;
    uint32_t txns_per_pair = 4;
    uint32_t bytes_per_txn = 512;
    uint32_t sample_every = 500;
    uint32_t top_dies = 12;
    uint32_t bottom_dat_cap = 96;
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
        else if (take("--txns-per-pair")) txns_per_pair = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--bytes-per-txn")) bytes_per_txn = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--sample-every")) sample_every = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--top-dies")) top_dies = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--bottom-dat-cap")) bottom_dat_cap = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--flow-control")) flow = argv[i];
        else if (take("--cc-scheme")) cc_scheme = argv[i];
        else if (take("--deficit-law")) deficit_law = argv[i];
        else if (take("--deficit-window")) deficit_window = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--deficit-bits")) deficit_bits = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--deficit-delay")) deficit_delay = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--deficit-min-rate")) deficit_min_rate = std::strtod(argv[i], nullptr);
        else if (take("--cc-target")) cc_target = std::strtod(argv[i], nullptr);
        else if (take("--cc-alpha")) cc_alpha = std::strtod(argv[i], nullptr);
        else if (take("--cc-beta")) cc_beta = std::strtod(argv[i], nullptr);
        else if (take("--cc-additive")) cc_additive = std::strtod(argv[i], nullptr);
        else if (take("--dbid-depth")) dbid_depth = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--dbid-read-depth")) dbid_read_depth = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--dbid-min-depth")) dbid_min_depth = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--dbid-max-depth")) dbid_max_depth = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--dbid-policy")) dbid_policy = argv[i];
        else if (take("--deficit-side")) deficit_side = argv[i];
        else if (take("--cc-sample-stride")) cc_sample_stride = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--target")) target = argv[i];
        else if (take("--l15-latency")) l15_latency = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (!std::strcmp(argv[i], "--open-loop")) open_loop = true;
        else if (!std::strcmp(argv[i], "--src-account")) src_account = true;
        else if (take("--inject-prob")) inject_prob = std::strtod(argv[i], nullptr);
        else if (take("--inject-seed")) inject_seed = std::strtoull(argv[i], nullptr, 10);
        else if (take("--itag-policy")) itag_policy = argv[i];
        else if (take("--itag-max-tags")) itag_max_tags = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--itag-window")) itag_window = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--itag-thr-min")) itag_thr_min = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--itag-age-boost")) itag_age_boost = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (!std::strcmp(argv[i], "--etag-fc")) etag_fc = true;
        else if (take("--etag-max-slots")) etag_max_slots = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--etag-fc-level")) etag_fc_level = argv[i];
        else if (take("--injections")) { /* kept for older wrappers */ }
        else {
            std::cerr << "unknown argument " << argv[i] << "\n";
            return 2;
        }
    }
    if (config.empty() || output.empty()) {
        std::cerr << "Usage: soc_sim --mode A|B|C|T --config DIR --output DIR [--op read|write] [--target ha|coc]\n";
        return 2;
    }
    if (op != "read" && op != "write") {
        std::cerr << "--op must be read or write\n";
        return 2;
    }
    if (target != "ha" && target != "coc") {
        std::cerr << "--target must be ha or coc\n";
        return 2;
    }
    const std::vector<std::string> cc_schemes = {
        "none", "srcfc", "deficit", "dbid", "aimd", "hat", "ecn",
        "adaptive_dbid", "age_dbid", "wdrr_dbid", "ecn_adaptive", "aimd_age",
        "tagwin", "tagwdrr"};
    if (std::find(cc_schemes.begin(), cc_schemes.end(), cc_scheme) == cc_schemes.end()) {
        std::cerr << "--cc-scheme is not supported\n";
        return 2;
    }
    if (deficit_law != "drr" && deficit_law != "prop" && deficit_law != "fixed") {
        std::cerr << "--deficit-law must be drr|prop|fixed\n";
        return 2;
    }
    if (dbid_policy != "fcfs" && dbid_policy != "rr" && dbid_policy != "maxdef" &&
        dbid_policy != "far" && dbid_policy != "sjf" && dbid_policy != "age" &&
        dbid_policy != "wdrr") {
        std::cerr << "--dbid-policy must be fcfs|rr|maxdef|far|sjf|age|wdrr\n";
        return 2;
    }
    if (deficit_side != "auto" && deficit_side != "aic" && deficit_side != "ha") {
        std::cerr << "--deficit-side must be auto|aic|ha\n";
        return 2;
    }
    if (!top_dies || top_dies > chi_interface::kSocTopDieCount) {
        std::cerr << "--top-dies must be 1..12\n";
        return 2;
    }
    if (!(deficit_min_rate > 0.0 && deficit_min_rate <= 1.0)) {
        std::cerr << "--deficit-min-rate must be in (0,1]\n";
        return 2;
    }
    const std::vector<std::string> patterns = {
        "uniform", "broadcast", "gather", "reduce", "allgather", "allreduce", "alltoall"};
    if (std::find(patterns.begin(), patterns.end(), traffic_pattern) == patterns.end()) {
        std::cerr << "--traffic-pattern is not supported\n";
        return 2;
    }
    if (traffic_pattern != "uniform" && target != "ha") {
        std::cerr << "collective traffic requires --target ha\n";
        return 2;
    }
    if (traffic_pattern != "uniform" && collective_root >= top_dies * 10) {
        std::cerr << "--collective-root is outside the configured rank count\n";
        return 2;
    }
    if (!(cc_target >= 0.0 && cc_target <= 1.0) ||
        !(cc_alpha > 0.0 && cc_alpha <= 1.0) ||
        !(cc_beta > 0.0 && cc_beta < 1.0) ||
        !(cc_additive > 0.0 && cc_additive <= 1.0)) {
        std::cerr << "invalid adaptive congestion-control gain\n";
        return 2;
    }
    if (!dbid_min_depth || dbid_max_depth < dbid_min_depth) {
        std::cerr << "invalid DBID adaptive depth range\n";
        return 2;
    }
    if (itag_policy != "fixed" && itag_policy != "age" && itag_policy != "deficit") {
        std::cerr << "--itag-policy must be fixed|age|deficit\n";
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
    soc.sample_every = sample_every;
    soc.top_die_count = top_dies;
    soc.bottom_dat_cap_each = bottom_dat_cap;
    soc.op_name = op;
    soc.traffic_pattern = traffic_pattern;
    soc.collective_root = collective_root;
    soc.flow_control = flow;
    soc.cc_scheme = cc_scheme;
    soc.deficit_law = deficit_law;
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
    soc.deficit_side = deficit_side;
    soc.cc_sample_stride = cc_sample_stride;
    soc.target_name = target;
    soc.l15_latency = l15_latency;
    soc.open_loop = open_loop;
    soc.src_account = src_account;
    soc.inject_prob = inject_prob;
    soc.inject_seed = inject_seed;
    soc.itag_policy = itag_policy;
    soc.itag_max_tags = itag_max_tags;
    soc.itag_window = itag_window;
    soc.itag_thr_min = itag_thr_min;
    soc.itag_age_boost = itag_age_boost;
    soc.etag_fc = etag_fc;
    soc.etag_max_slots = etag_max_slots;
    soc.etag_fc_level = etag_fc_level;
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

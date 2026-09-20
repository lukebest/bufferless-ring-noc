#include "soc.h"
#include "TSpdLogger.h"
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>

int main(int argc, char** argv) {
    std::string mode = "A";
    std::string config;
    std::string output;
    std::string op = "read";
    std::string flow = "off";
    std::string target = "ha";
    uint64_t cycles = 200;
    uint32_t outstanding = 512;
    uint32_t txns_per_pair = 4;
    uint32_t bytes_per_txn = 512;
    uint32_t sample_every = 500;
    uint32_t top_dies = 12;
    uint32_t l15_latency = 8;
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
        else if (take("--txns-per-pair")) txns_per_pair = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--bytes-per-txn")) bytes_per_txn = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--sample-every")) sample_every = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--top-dies")) top_dies = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else if (take("--flow-control")) flow = argv[i];
        else if (take("--target")) target = argv[i];
        else if (take("--l15-latency")) l15_latency = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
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
    if (!top_dies || top_dies > chi_interface::kSocTopDieCount) {
        std::cerr << "--top-dies must be 1..12\n";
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
    soc.op_name = op;
    soc.flow_control = flow;
    soc.target_name = target;
    soc.l15_latency = l15_latency;
    soc.configure(config, output, mode);
    std::ofstream events((text_dir / "events.csv").string());
    events << "event,cycle,id,src_die,dst_die,offer,accepted,rsp_lat,dat_lat,snp_lat\n";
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

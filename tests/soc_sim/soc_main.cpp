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
    uint64_t cycles = 200;
    uint32_t outstanding = 2;
    uint32_t injections = 2;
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
        else if (take("--injections")) injections = static_cast<uint32_t>(std::strtoul(argv[i], nullptr, 10));
        else {
            std::cerr << "unknown argument " << argv[i] << "\n";
            return 2;
        }
    }
    if (config.empty() || output.empty()) {
        std::cerr << "Usage: soc_sim --mode A|B|C --config DIR --output DIR [--cycles N]\n";
        return 2;
    }
    SPD_LOGGER::esl_log::set_interval(1e9);
    const auto text_dir = std::filesystem::path(output) / "out";
    std::filesystem::create_directories(text_dir);
    std::filesystem::current_path(text_dir);
    soc_sim::Soc soc;
    soc.max_cycles = cycles;
    soc.max_outstanding = outstanding;
    soc.injections_per_src = injections;
    soc.configure(config, output, mode);
    std::ofstream events((text_dir / "events.csv").string());
    events << "event,cycle,id,src_die,dst_die,offer,accepted,rsp_lat,dat_lat,snp_lat\n";
    soc.traffic.events = &events;
    int code = 0;
    try {
        soc.construct();
        if (soc.abort_note.empty()) soc.connect();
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
    std::cout << "soc_sim mode=" << mode << " ticks=" << soc.ticks
              << " accepted=" << soc.traffic.accepted
              << " rsp=" << soc.traffic.completed_rsp
              << " abort=" << soc.abort_note << std::endl;
    if (!soc.abort_note.empty() && code == 0) code = 1;
    return code;
}

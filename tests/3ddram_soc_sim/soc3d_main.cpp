#include "soc3d.h"
#include <iostream>
#include <string>

static const char* need(int& i, int argc, char** argv) {
    if (i + 1 >= argc) {
        std::cerr << "missing value after " << argv[i] << "\n";
        std::exit(2);
    }
    return argv[++i];
}

int main(int argc, char** argv) {
    dram3d::Soc3d soc;
    std::string mode = "sim";
    std::string config, output = "artifacts/3ddram_soc_sim/runs/manual";
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        if (a == "--mode") mode = need(i, argc, argv);
        else if (a == "--config") config = need(i, argc, argv);
        else if (a == "--output") output = need(i, argc, argv);
        else if (a == "--scheme") soc.scheme = need(i, argc, argv);
        else if (a == "--op") {
            std::string v = need(i, argc, argv);
            soc.op = v == "write" ? dram3d::Op::Write : dram3d::Op::Read;
        } else if (a == "--traffic") {
            std::string v = need(i, argc, argv);
            soc.pattern = v == "hotspot" ? dram3d::Pattern::Hotspot : dram3d::Pattern::Uniform;
        } else if (a == "--open-loop") soc.open_loop = true;
        else if (a == "--inject-prob") soc.inject_prob = std::stod(need(i, argc, argv));
        else if (a == "--inject-seed") soc.inject_seed = std::stoull(need(i, argc, argv));
        else if (a == "--cycles") soc.max_cycles = std::stoull(need(i, argc, argv));
        else if (a == "--warmup") soc.warmup = std::stoull(need(i, argc, argv));
        else if (a == "--txns") soc.txns_per_core = std::stoul(need(i, argc, argv));
        else if (a == "--window") soc.window = std::stoul(need(i, argc, argv));
        else if (a == "--hotspot-sources") soc.hotspot_sources = std::stoul(need(i, argc, argv));
        else if (a == "--hotspot-vault") soc.hotspot_vault = std::stoul(need(i, argc, argv));
        else if (a == "--epoch") soc.epoch = std::stoul(need(i, argc, argv));
        else if (a == "--ctrl-latency") soc.ctrl_latency = std::stoul(need(i, argc, argv));
        else if (a == "--fix-routes") soc.fix_routes = true;
        else {
            std::cerr << "unknown arg " << a << "\n";
            return 2;
        }
    }
    if (config.empty()) {
        std::cerr << "--config is required\n";
        return 2;
    }
    soc.configure(config, output);
    try {
        if (mode == "probe") return soc.probe();
        return soc.run();
    } catch (const std::exception& e) {
        std::cerr << "fatal: " << e.what() << "\n";
        return 1;
    }
}

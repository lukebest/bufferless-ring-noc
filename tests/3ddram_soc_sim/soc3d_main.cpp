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
        else if (a == "--scheme") {
            soc.scheme = need(i, argc, argv);
            if (soc.scheme != "doc" && soc.scheme != "dist" && soc.scheme != "hybrid" &&
                soc.scheme != "cma" && soc.scheme != "distcap" && soc.scheme != "cmaspace" &&
                soc.scheme != "distspace") {
                std::cerr << "unknown scheme " << soc.scheme << "\n";
                return 2;
            }
        }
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
        else if (a == "--cma-epoch") soc.cma_epoch = std::stoul(need(i, argc, argv));
        else if (a == "--cma-ctrl-latency") soc.cma_ctrl_latency = std::stoul(need(i, argc, argv));
        else if (a == "--cma-refuse") soc.cma_refuse = std::stoul(need(i, argc, argv));
        else if (a == "--cma-onset") soc.cma_onset = std::stoul(need(i, argc, argv));
        else if (a == "--cma-credits") soc.cma_credits = std::stoul(need(i, argc, argv));
        else if (a == "--cma-aimd-hi") soc.cma_aimd_hi = std::stoul(need(i, argc, argv));
        else if (a == "--cma-aimd-lo") soc.cma_aimd_lo = std::stoul(need(i, argc, argv));
        else if (a == "--cma-cinc") soc.cma_cinc = std::stoul(need(i, argc, argv));
        else if (a == "--cma-cmin") soc.cma_cmin = std::stoul(need(i, argc, argv));
        else if (a == "--cma-cmax") soc.cma_cmax = std::stoul(need(i, argc, argv));
        else if (a == "--cma-gmax") soc.cma_gmax = std::stoul(need(i, argc, argv));
        else if (a == "--cma-k") soc.cma_k = std::stoul(need(i, argc, argv));
        else if (a == "--cma-toff") soc.cma_toff = std::stoul(need(i, argc, argv));
        else if (a == "--cma-release") soc.cma_release = std::stoul(need(i, argc, argv));
        else if (a == "--cma-flat") soc.cma_flat = std::stoul(need(i, argc, argv));
        else if (a == "--dst-cap") soc.dst_cap = std::stoul(need(i, argc, argv));
        else if (a == "--fix-routes") soc.fix_routes = true;
        else if (a == "--multi-routes") soc.multi_routes = need(i, argc, argv);
        else if (a == "--b-space") soc.space_b = std::stoul(need(i, argc, argv));
        else if (a == "--q-step") soc.space_qstep = std::stoul(need(i, argc, argv));
        else if (a == "--two-turn") soc.two_turn = true;
        else if (a == "--watchdog") soc.watchdog = std::stoull(need(i, argc, argv));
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

#include "r4global.h"
#include "r4soc.h"
#include <iostream>
#include <sstream>
#include <string>

static const char* need(int& i, int argc, char** argv) {
    if (i + 1 >= argc) {
        std::cerr << "missing value after " << argv[i] << "\n";
        std::exit(2);
    }
    return argv[++i];
}

// --mode global: 2x2 reticles exchanging traffic over D2D links (WP2).
static int run_global(int argc, char** argv) {
    r4::R4Global soc;
    auto& c = soc.cfg;
    c.output_dir = "artifacts/reticle4_sim/runs/manual";
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        if (a == "--mode") need(i, argc, argv);
        else if (a == "--clk-ratio") {
            std::stringstream ss(need(i, argc, argv));
            std::string tok;
            while (std::getline(ss, tok, ',')) c.clk_ratio.push_back(std::stod(tok));
        }
        else if (a == "--d2d-txbuf") c.d2d.txbuf = std::stoul(need(i, argc, argv));
        else if (a == "--d2d-bpc") c.d2d.bpc = std::stoul(need(i, argc, argv));
        else if (a == "--d2d-lat") c.d2d.lat = std::stoul(need(i, argc, argv));
        else if (a == "--afifo-depth") c.d2d.afifo_depth = std::stoul(need(i, argc, argv));
        else if (a == "--afifo-sync") c.d2d.sync = std::stoul(need(i, argc, argv));
        else if (a == "--d2d-ringcap") c.d2d.ring_cap = std::stoul(need(i, argc, argv));
        else if (a == "--d2d-rxq") c.d2d.rxq = std::stoul(need(i, argc, argv));
        else if (a == "--d2d-credits") c.d2d.credits = std::stoul(need(i, argc, argv));
        else if (a == "--d2d-ret") c.d2d.ret = std::stoul(need(i, argc, argv));
        else if (a == "--cross-frac") c.cross_frac = std::stod(need(i, argc, argv));
        else if (a == "--inject-prob") c.inject_prob = std::stod(need(i, argc, argv));
        else if (a == "--inject-seed") c.seed = std::stoull(need(i, argc, argv));
        else if (a == "--cycles") c.cycles = std::stoull(need(i, argc, argv));
        else if (a == "--warmup") c.warmup = std::stoull(need(i, argc, argv));
        else if (a == "--msg-flits") c.msg_flits = std::stoul(need(i, argc, argv));
        else if (a == "--channel") c.channel = std::stoul(need(i, argc, argv));
        else if (a == "--hotspot-sources") c.hotspot_sources = std::stoul(need(i, argc, argv));
        else if (a == "--hotspot-dst") c.hotspot_dst = std::stoul(need(i, argc, argv));
        else if (a == "--hotspot-frac") c.hotspot_frac = std::stod(need(i, argc, argv));
        else if (a == "--ep-rx-fifo") c.ep_fifo = std::stoul(need(i, argc, argv));
        else if (a == "--ep-drain") c.ep_drain = std::stod(need(i, argc, argv));
        else if (a == "--watchdog") c.watchdog = std::stoull(need(i, argc, argv));
        else if (a == "--batch-ns") c.batch_ns = std::stod(need(i, argc, argv));
        else if (a == "--config") c.config_root = need(i, argc, argv);
        else if (a == "--output") c.output_dir = need(i, argc, argv);
        else if (a == "--d2d-ports") c.ports = need(i, argc, argv);
        else if (a == "--route") c.route = need(i, argc, argv);
        else if (a == "--traffic") c.traffic = need(i, argc, argv);
        else if (a == "--wl-msgs") c.wl_msgs = std::stoul(need(i, argc, argv));  // --- workload ---
        else if (a == "--wl-sizes") c.wl_sizes = need(i, argc, argv);
        else if (a == "--wl-dst") c.wl_dst = need(i, argc, argv);
        else if (a == "--wl-hot-frac") c.wl_hot_frac = std::stod(need(i, argc, argv));
        else if (a == "--wl-hot-n") c.wl_hot_n = std::stoul(need(i, argc, argv));
        else if (a == "--wl-zipf") c.wl_zipf = std::stod(need(i, argc, argv));
        else if (a == "--wl-arrival") c.wl_arrival = need(i, argc, argv);
        else if (a == "--wl-rate") c.wl_rate = std::stod(need(i, argc, argv));
        else if (a == "--step-order") c.step_order = need(i, argc, argv);
        else if (a == "--script") c.script = need(i, argc, argv);
        else if (a == "--sched") c.sched = need(i, argc, argv);  // --- collective executor ---
        else if (a == "--bg-traffic") c.bg_traffic = need(i, argc, argv);  // --- mixed mode ---
        else if (a == "--bg-prob") c.bg_prob = std::stod(need(i, argc, argv));
        else if (a == "--bg-msg-flits") c.bg_msg_flits = std::stoul(need(i, argc, argv));
        else if (a == "--global") c.global = true;
        else if (a.rfind("--rg-", 0) == 0) {  // --- request-grant ---
            if (!c.rg.set(a.substr(5), need(i, argc, argv))) {
                std::cerr << "unknown arg " << a << "\n";
                return 2;
            }
        }
        else if (a == "--drain") c.drain = true;
        else if (a == "--local-cap") c.local_cap = std::stoi(need(i, argc, argv));  // --- workload ---
        else if (a == "--ring-rx-share") c.ring_rx_share = std::stoul(need(i, argc, argv));  // --- workload ---
        else if (a == "--transit-share") c.transit_share = std::stoul(need(i, argc, argv));  // --- transit ---
        else if (a == "--core-order") c.core_order = need(i, argc, argv);  // --- core order ---
        else if (a == "--d2d-noreserve") c.d2d.reserve = false;
        else if (a == "--events") c.events = true;
        else {
            std::cerr << "unknown arg " << a << "\n";
            return 2;
        }
    }
    if (c.config_root.empty()) {
        std::cerr << "--config is required\n";
        return 2;
    }
    try {
        return soc.run();
    } catch (const std::exception& e) {
        std::cerr << "fatal: " << e.what() << "\n";
        return 1;
    }
}

int main(int argc, char** argv) {
    for (int i = 1; i + 1 < argc; ++i)
        if (std::string(argv[i]) == "--mode" && std::string(argv[i + 1]) == "global") return run_global(argc, argv);
    r4::R4Soc soc;
    soc.output_dir = "artifacts/reticle4_sim/runs/manual";
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        auto& p = soc.proto;
        if (a == "--config") soc.config_root = need(i, argc, argv);
        else if (a == "--output") soc.output_dir = need(i, argc, argv);
        else if (a == "--reticles") soc.reticles = std::stoul(need(i, argc, argv));
        else if (a == "--clk-ratio") {
            std::stringstream ss(need(i, argc, argv));
            std::string tok;
            while (std::getline(ss, tok, ',')) soc.clk_ratio.push_back(std::stod(tok));
        } else if (a == "--pos0") soc.pos0 = std::stoul(need(i, argc, argv));
        else if (a == "--batch-ns") soc.batch_ns = std::stod(need(i, argc, argv));
        else if (a == "--op") {
            std::string v = need(i, argc, argv);
            p.op = v == "write" ? r4::Op::Write : r4::Op::Read;
        } else if (a == "--traffic") {
            std::string v = need(i, argc, argv);
            p.pattern = v == "hotspot" ? r4::Pattern::Hotspot : r4::Pattern::Uniform;
        } else if (a == "--open-loop") p.open_loop = true;
        else if (a == "--inject-prob") p.inject_prob = std::stod(need(i, argc, argv));
        else if (a == "--inject-seed") p.inject_seed = std::stoull(need(i, argc, argv));
        else if (a == "--cycles") p.max_cycles = std::stoull(need(i, argc, argv));
        else if (a == "--warmup") p.warmup = std::stoull(need(i, argc, argv));
        else if (a == "--txns") p.txns_per_core = std::stoul(need(i, argc, argv));
        else if (a == "--window") p.window = std::stoul(need(i, argc, argv));
        else if (a == "--hotspot-sources") p.hotspot_sources = std::stoul(need(i, argc, argv));
        else if (a == "--hotspot-vault") p.hotspot_vault = std::stoul(need(i, argc, argv));
        else if (a == "--watchdog") p.watchdog = std::stoull(need(i, argc, argv));
        else {
            std::cerr << "unknown arg " << a << "\n";
            return 2;
        }
    }
    if (soc.config_root.empty()) {
        std::cerr << "--config is required\n";
        return 2;
    }
    try {
        return soc.run();
    } catch (const std::exception& e) {
        std::cerr << "fatal: " << e.what() << "\n";
        return 1;
    }
}

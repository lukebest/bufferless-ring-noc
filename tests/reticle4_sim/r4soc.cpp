#include "r4soc.h"
#include <chrono>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <sstream>

namespace r4 {

void R4Soc::build() {
    if (reticles != 1 && reticles != 4) throw std::runtime_error("--reticles must be 1 or 4");
    clk_ratio.resize(reticles, 1.0);
    for (uint32_t i = 0; i < reticles; ++i) {
        ReticleCfg c = proto;
        c.id = i;
        c.period_ns = kBasePeriodNs / clk_ratio[i];
        c.config_root = config_root + "/r" + std::to_string(pos0 + i);
        c.prefix = "r" + std::to_string(i);
        // Same seed in every reticle so that each one reproduces a single-reticle run.
        rets_.push_back(std::make_unique<Reticle>(c));
        rets_.back()->build();
    }
}

bool R4Soc::all_finished() const {
    for (const auto& r : rets_)
        if (!r->done()) return false;
    return true;
}

int R4Soc::run() {
    build();
    std::cout << "run reticles " << reticles << " batch_ns " << batch_ns << std::endl;
    const auto t0 = std::chrono::steady_clock::now();
    // Event-driven global clock: t = min over unfinished reticles of the next edge. Lockstep
    // steps every reticle whose edge falls at t. Batched mode steps each reticle in turn up
    // to t + batch_ns, which is only valid while no information crosses reticles faster.
    while (!all_finished()) {
        double t = 1e300;
        for (const auto& r : rets_)
            if (!r->done()) t = std::min(t, r->next_edge());
        const double horizon = t + batch_ns;
        for (auto& r : rets_) r->step_until(horizon);
    }
    const double wall = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    write_outputs(wall);
    for (const auto& r : rets_)
        if (r->frozen()) return 5;
    if (!proto.open_loop)
        for (const auto& r : rets_)
            if (r->completed() < static_cast<uint64_t>(proto.txns_per_core) * kCores) return 3;
    return 0;
}

void R4Soc::write_outputs(double wall_s) {
    namespace fs = std::filesystem;
    fs::create_directories(output_dir);
    uint64_t offered = 0, accepted = 0, completed = 0, mdone = 0, mlat = 0, cycles = 0, makespan = 0;
    double gbps = 0;
    std::vector<uint32_t> lats;
    std::ostringstream per;
    for (size_t i = 0; i < rets_.size(); ++i) {
        auto& r = *rets_[i];
        const std::string s = r.summary_json();
        fs::create_directories(output_dir + "/r" + std::to_string(i));
        std::ofstream(output_dir + "/r" + std::to_string(i) + "/summary.json") << s << "\n";
        std::ofstream ev(output_dir + "/r" + std::to_string(i) + "/events.csv");
        ev << "cycle,src,dst,lat,hotspot_src\n";
        for (const auto& d : r.done_list())
            ev << d.cycle << "," << d.src << "," << d.dst << "," << d.lat << "," << (d.hotspot_src ? 1 : 0) << "\n";
        if (i) per << ",\n";
        per << "    " << s;
        offered += r.offered();
        accepted += r.accepted();
        completed += r.completed();
        mdone += r.measure_done();
        mlat += r.measure_lat();
        cycles = std::max(cycles, r.ticks());
        makespan = std::max(makespan, r.last_complete());
        gbps += r.measure_done() * 128.0 / static_cast<double>(r.window_cycles());
        for (auto l : r.latencies()) lats.push_back(l);
        std::cout << "r" << i << " cycles " << r.ticks() << " completed " << r.completed()
                  << " avg_lat " << (r.measure_done() ? double(r.measure_lat()) / r.measure_done() : 0.0)
                  << " checksum " << std::hex << r.checksum() << std::dec << std::endl;
    }
    std::ofstream js(output_dir + "/summary.json");
    js << "{\n"
       << "  \"reticles\": " << reticles << ",\n"
       << "  \"batch_ns\": " << batch_ns << ",\n"
       << "  \"wall_s\": " << wall_s << ",\n"
       << "  \"cycles\": " << cycles << ",\n"
       << "  \"offered\": " << offered << ",\n"
       << "  \"accepted\": " << accepted << ",\n"
       << "  \"completed\": " << completed << ",\n"
       << "  \"measure_completed\": " << mdone << ",\n"
       << "  \"goodput_GBps\": " << gbps << ",\n"
       << "  \"avg_latency\": " << (mdone ? static_cast<double>(mlat) / mdone : 0) << ",\n"
       << "  \"p99_latency\": " << pct(lats, 0.99) << ",\n"
       << "  \"makespan\": " << makespan << ",\n"
       << "  \"per_reticle\": [\n" << per.str() << "\n  ]\n"
       << "}\n";
    std::cout << "completed " << completed << " goodput_GBps " << gbps << " makespan " << makespan
              << " wall_s " << wall_s << std::endl;
}

}  // namespace r4

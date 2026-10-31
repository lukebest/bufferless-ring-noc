#pragma once
#include "reticle.h"
#include <memory>
#include <string>
#include <vector>

namespace r4 {

// N in {1, 4} reticles under one event-driven global clock. In WP1 the reticles do not
// exchange traffic; D2D nodes exist (if the config has them) but stay idle.
class R4Soc {
 public:
    uint32_t reticles = 1;
    std::vector<double> clk_ratio;  // per reticle, period = kBasePeriodNs / ratio
    uint32_t pos0 = 0;              // reticle i reads config dir r<pos0+i>
    double batch_ns = 0.0;          // 0 = lockstep per edge
    std::string config_root;        // contains r<i>/parameter_3ddram
    std::string output_dir;
    ReticleCfg proto;               // traffic parameters copied to every reticle

    int run();

 private:
    std::vector<std::unique_ptr<Reticle>> rets_;
    void build();
    bool all_finished() const;
    void write_outputs(double wall_s);
};

}  // namespace r4

#pragma once
#include "TNetworkInterfaceBase.h"
#include <algorithm>
#include <array>
#include <cstdint>
#include <deque>
#include <fstream>
#include <string>
#include <vector>

namespace soc_sim {

class CongestionCtrl {
 public:
    bool enabled = false;
    std::string law = "drr";
    uint32_t window = 16;
    uint32_t bits = 6;
    uint32_t delay = 3;
    double min_rate = 0.25;
    uint64_t window_id = 0;

    struct CoreState {
        std::vector<totem_v2_chi_ring::TNetworkInterfaceBase*> nis;
        uint64_t last_succ = 0;
        uint32_t window_succ = 0;
        uint32_t published = 0;
        double deficit = 0;
        double rate = 1.0;
        double acc = 0;
        bool throttle = false;
    };
    std::array<CoreState, 10> cores{};

    struct Sample {
        uint64_t window_id = 0;
        uint64_t noc = 0;
        uint32_t core = 0;
        uint32_t inject_succ = 0;
        uint32_t published = 0;
        double mean = 0;
        uint32_t own = 0;
        uint32_t throttle = 0;
        double deficit = 0;
        double rate = 1;
    };
    std::vector<Sample> samples;

    void add_ni(uint32_t core, totem_v2_chi_ring::TNetworkInterfaceBase* ni) {
        if (core >= cores.size() || !ni) return;
        for (auto* existing : cores[core].nis)
            if (existing == ni) return;
        cores[core].nis.push_back(ni);
    }

    void apply(uint64_t ticks) {
        if (!enabled) return;
        uint64_t noc = ticks / 2;
        if (noc != last_noc_) {
            last_noc_ = noc;
            ++window_pos_;
            if (window_pos_ >= std::max<uint32_t>(1, window)) {
                window_pos_ = 0;
                enqueue_snapshot(noc);
            }
            flush_ready(noc);
        }
        write_tokens();
    }

    void dump(const std::string& path) const {
        std::ofstream out(path);
        out << "window_id,noc_cycle,core,inject_succ,published,mean,own,throttle,deficit,rate\n";
        for (const auto& s : samples) {
            out << s.window_id << ',' << s.noc << ',' << s.core << ',' << s.inject_succ << ','
                << s.published << ',' << s.mean << ',' << s.own << ',' << s.throttle << ','
                << s.deficit << ',' << s.rate << '\n';
        }
    }

 private:
    struct Pending {
        uint64_t ready_noc = 0;
        std::array<uint32_t, 10> snap{};
        std::array<uint32_t, 10> raw{};
    };

    uint64_t last_noc_ = ~0ull;
    uint32_t window_pos_ = 0;
    std::deque<Pending> pending_;
    double last_mean_ = 0;

    static uint64_t ni_succ(const totem_v2_chi_ring::TNetworkInterfaceBase* ni) {
        uint64_t sum = 0;
        if (!ni) return 0;
        for (auto v : ni->m_injectSuccCnt) sum += v;
        return sum;
    }

    uint32_t quantize(uint32_t v) const {
        uint32_t maxv = bits >= 32 ? 0xffffffffu : ((1u << bits) - 1u);
        return v > maxv ? maxv : v;
    }

    void enqueue_snapshot(uint64_t noc) {
        Pending p;
        p.ready_noc = noc + delay;
        for (uint32_t c = 0; c < cores.size(); ++c) {
            uint64_t now = 0;
            for (auto* ni : cores[c].nis) now += ni_succ(ni);
            uint64_t delta = now >= cores[c].last_succ ? now - cores[c].last_succ : 0;
            cores[c].last_succ = now;
            cores[c].window_succ = static_cast<uint32_t>(std::min<uint64_t>(delta, 0xffffffffu));
            p.raw[c] = cores[c].window_succ;
            p.snap[c] = quantize(cores[c].window_succ);
        }
        pending_.push_back(p);
    }

    void apply_law(const std::array<uint32_t, 10>& pub) {
        double sum = 0;
        for (uint32_t v : pub) sum += v;
        double mean = sum / static_cast<double>(pub.size());
        last_mean_ = mean;
        for (uint32_t c = 0; c < cores.size(); ++c) {
            cores[c].published = pub[c];
            if (law == "drr") {
                cores[c].deficit += static_cast<double>(pub[c]) - mean;
                cores[c].throttle = cores[c].deficit > 0 && mean > 0;
                cores[c].rate = cores[c].throttle ? 0.0 : 1.0;
            } else if (law == "prop") {
                if (pub[c] == 0 || mean <= 0) {
                    cores[c].rate = 1.0;
                } else {
                    cores[c].rate = std::clamp(mean / static_cast<double>(pub[c]), min_rate, 1.0);
                }
                cores[c].throttle = cores[c].rate < 1.0;
            } else {
                cores[c].rate = (mean > 0 && pub[c] > mean) ? (112.0 / 128.0) : 1.0;
                cores[c].throttle = cores[c].rate < 1.0;
            }
        }
    }

    void record(uint64_t noc, const Pending& p) {
        ++window_id;
        for (uint32_t c = 0; c < cores.size(); ++c) {
            Sample s;
            s.window_id = window_id;
            s.noc = noc;
            s.core = c;
            s.inject_succ = p.raw[c];
            s.published = p.snap[c];
            s.mean = last_mean_;
            s.own = p.snap[c];
            s.throttle = cores[c].throttle ? 1 : 0;
            s.deficit = cores[c].deficit;
            s.rate = cores[c].rate;
            samples.push_back(s);
        }
    }

    void flush_ready(uint64_t noc) {
        while (!pending_.empty() && pending_.front().ready_noc <= noc) {
            apply_law(pending_.front().snap);
            record(noc, pending_.front());
            pending_.pop_front();
        }
    }

    void write_tokens() {
        for (auto& core : cores) {
            double tok = 8.0;
            if (law == "drr") {
                tok = core.throttle ? 0.0 : 8.0;
            } else if (core.rate < 1.0) {
                core.acc += core.rate;
                if (core.acc >= 1.0) {
                    tok = 8.0;
                    core.acc -= 1.0;
                } else {
                    tok = 0.0;
                }
            }
            for (auto* ni : core.nis) {
                if (!ni || ni->m_tokenBucketFc.empty()) continue;
                ni->m_tokenBucketFc[0] = tok;
                ni->m_flowCtrlSteady = false;
            }
        }
    }
};

} // namespace soc_sim

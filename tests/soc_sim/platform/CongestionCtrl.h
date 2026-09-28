#pragma once
#include "TNetworkInterfaceBase.h"
#include <algorithm>
#include <cstdint>
#include <deque>
#include <fstream>
#include <string>
#include <vector>

namespace soc_sim {

class CongestionCtrl {
 public:
    bool enabled = false;
    // Cycle-level fixed-point path. Off reproduces the ideal double-rate model.
    bool uarch = false;
    std::string law = "drr";
    uint32_t window = 16;
    uint32_t bits = 6;
    uint32_t delay = 3;
    uint32_t sample_stride = 25;
    double min_rate = 0.25;
    double target = 0.20;
    double alpha = 0.25;
    double beta = 0.75;
    double additive = 0.05;
    double global_pressure = 0.0;
    double destination_pressure = 0.0;
    double mux_pressure = 0.0;
    double etag_pressure = 0.0;
    uint64_t window_id = 0;

    struct Member {
        std::vector<totem_v2_chi_ring::TNetworkInterfaceBase*> nis;
        uint64_t last_succ = 0;
        uint64_t last_fail = 0;
        uint32_t window_succ = 0;
        uint32_t window_fail = 0;
        uint32_t published = 0;
        double deficit = 0;
        double rate = 1.0;
        double fairness_cap = 1.0;
        double adaptive_cap = 1.0;
        double ewma = 0.0;
        double acc = 0;
        uint32_t tick_budget = 0;
        bool throttle = false;
        uint16_t rate_q8 = 256;
        uint16_t adaptive_q8 = 256;
        uint16_t ewma_q8 = 0;
        uint16_t acc_q8 = 0;
        uint16_t tokens = 16;
        int16_t deficit_q = 0;
    };
    struct Domain {
        uint32_t die = 0;
        std::vector<Member> members;
        std::deque<uint32_t> mean_pipe;
    };
    std::vector<Domain> domains;

    struct Sample {
        uint64_t window_id = 0;
        uint64_t noc = 0;
        uint32_t die = 0;
        uint32_t member = 0;
        uint32_t inject_succ = 0;
        uint32_t inject_fail = 0;
        uint32_t published = 0;
        double mean = 0;
        uint32_t own = 0;
        uint32_t throttle = 0;
        double deficit = 0;
        double rate = 1;
        double signal = 0;
        double global_pressure = 0;
        double destination_pressure = 0;
        double mux_pressure = 0;
    };
    std::vector<Sample> samples;

    void add_ni(uint32_t die, uint32_t member, totem_v2_chi_ring::TNetworkInterfaceBase* ni) {
        if (!ni) return;
        Domain* d = nullptr;
        for (auto& x : domains) {
            if (x.die == die) {
                d = &x;
                break;
            }
        }
        if (!d) {
            domains.push_back({});
            domains.back().die = die;
            d = &domains.back();
        }
        if (member >= d->members.size()) d->members.resize(member + 1);
        auto& nis = d->members[member].nis;
        for (auto* existing : nis)
            if (existing == ni) return;
        nis.push_back(ni);
    }

    void apply(uint64_t ticks) {
        if (!enabled || domains.empty()) return;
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
        // Rates stay on the harness. Overwriting NI tokens stalls DAT in the
        // input buffer because the ring clamps the bucket after inject.
    }

    // Full rate admits every send. A fractional rate grants a burst of 8
    // (the old token refill) once per accumulated unit, and nothing between.
    void begin_tick() {
        if (!enabled) return;
        if (uarch) {
            begin_tick_uarch();
            return;
        }
        for (auto& dom : domains) {
            for (auto& mem : dom.members) {
                if (mem.nis.empty() || mem.rate >= 1.0) {
                    mem.tick_budget = 0xffffffffu;
                    continue;
                }
                mem.acc += std::max(0.0, mem.rate);
                mem.tick_budget = 0;
                if (mem.acc >= 1.0) {
                    mem.acc -= 1.0;
                    mem.tick_budget = 8;
                }
            }
        }
    }

    bool admit_raw(uint32_t die, uint32_t raw, bool ha) {
        if (!enabled) return true;
        const uint32_t member = ha ? (raw >= 0x200 ? raw - 0x200 : raw) : raw / 2;
        for (auto& dom : domains) {
            if (dom.die != die) continue;
            if (member >= dom.members.size()) return true;
            auto& mem = dom.members[member];
            if (mem.nis.empty() || mem.rate >= 1.0) return true;
            if (uarch) {
                if (mem.rate_q8 >= 256) return true;
                if (!mem.tokens) return false;
                --mem.tokens;
                return true;
            }
            if (!mem.tick_budget) return false;
            --mem.tick_budget;
            return true;
        }
        return true;
    }

    void dump(const std::string& path) const {
        std::ofstream out(path);
        out << "window_id,noc_cycle,die,member,inject_succ,inject_fail,published,mean,own,"
               "throttle,deficit,rate,signal,global_pressure,destination_pressure,mux_pressure\n";
        for (const auto& s : samples) {
            out << s.window_id << ',' << s.noc << ',' << s.die << ',' << s.member << ','
                << s.inject_succ << ',' << s.inject_fail << ',' << s.published << ',' << s.mean
                << ',' << s.own << ',' << s.throttle << ',' << s.deficit << ',' << s.rate << ','
                << s.signal << ',' << s.global_pressure << ',' << s.destination_pressure << ','
                << s.mux_pressure << '\n';
        }
    }

 private:
    struct Pending {
        uint64_t ready_noc = 0;
        std::vector<std::vector<uint32_t>> snap;
        std::vector<std::vector<uint32_t>> raw;
        std::vector<std::vector<uint32_t>> fails;
    };

    uint64_t last_noc_ = ~0ull;
    uint32_t window_pos_ = 0;
    std::deque<Pending> pending_;
    std::vector<double> last_mean_;

    static uint64_t ni_succ(const totem_v2_chi_ring::TNetworkInterfaceBase* ni) {
        uint64_t sum = 0;
        if (!ni) return 0;
        for (auto v : ni->m_injectSuccCnt) sum += v;
        return sum;
    }

    static uint64_t ni_fail(const totem_v2_chi_ring::TNetworkInterfaceBase* ni) {
        uint64_t sum = 0;
        if (!ni) return 0;
        for (auto v : ni->m_injectFailCntAll) sum += v;
        return sum;
    }

    uint32_t quantize(uint32_t v) const {
        uint32_t maxv = bits >= 32 ? 0xffffffffu : ((1u << bits) - 1u);
        return v > maxv ? maxv : v;
    }

    void enqueue_snapshot(uint64_t noc) {
        Pending p;
        p.ready_noc = noc + delay;
        p.snap.resize(domains.size());
        p.raw.resize(domains.size());
        p.fails.resize(domains.size());
        for (size_t di = 0; di < domains.size(); ++di) {
            auto& dom = domains[di];
            p.snap[di].resize(dom.members.size());
            p.raw[di].resize(dom.members.size());
            p.fails[di].resize(dom.members.size());
            for (size_t m = 0; m < dom.members.size(); ++m) {
                uint64_t now = 0;
                uint64_t fail_now = 0;
                for (auto* ni : dom.members[m].nis) now += ni_succ(ni);
                for (auto* ni : dom.members[m].nis) fail_now += ni_fail(ni);
                uint64_t delta = now >= dom.members[m].last_succ ? now - dom.members[m].last_succ : 0;
                uint64_t fail_delta = fail_now >= dom.members[m].last_fail
                                          ? fail_now - dom.members[m].last_fail : 0;
                dom.members[m].last_succ = now;
                dom.members[m].last_fail = fail_now;
                dom.members[m].window_succ = static_cast<uint32_t>(std::min<uint64_t>(delta, 0xffffffffu));
                dom.members[m].window_fail =
                    static_cast<uint32_t>(std::min<uint64_t>(fail_delta, 0xffffffffu));
                p.raw[di][m] = dom.members[m].window_succ;
                p.fails[di][m] = dom.members[m].window_fail;
                p.snap[di][m] = quantize(dom.members[m].window_succ);
            }
        }
        pending_.push_back(std::move(p));
    }

    static uint16_t q8(double x) {
        if (x <= 0) return 0;
        if (x >= 1) return 256;
        return static_cast<uint16_t>(x * 256.0 + 0.5);
    }

    static uint32_t tree_latency(uint32_t n) {
        uint32_t lat = 0;
        while (lat < 16 && (1u << lat) < n) ++lat;
        return lat;
    }

    void begin_tick_uarch() {
        // Q0.8 accumulator, bucket depth 16, one admission token per full unit.
        // Depth 16 is inferred; the ideal path grants a burst of 8.
        for (auto& dom : domains) {
            for (auto& mem : dom.members) {
                if (mem.nis.empty() || mem.rate_q8 >= 256) {
                    mem.tokens = 16;
                    continue;
                }
                uint32_t acc = uint32_t(mem.acc_q8) + mem.rate_q8;
                if (acc > 4096) acc = 4096;
                while (acc >= 256 && mem.tokens < 16) {
                    acc -= 256;
                    ++mem.tokens;
                }
                mem.acc_q8 = static_cast<uint16_t>(acc);
            }
        }
    }

    void apply_law_uarch(Domain& dom, const std::vector<uint32_t>& pub, double& mean_out) {
        if (dom.members.empty()) {
            mean_out = 0;
            return;
        }
        uint64_t sum = 0;
        for (uint32_t v : pub) sum += v;
        const uint32_t n = static_cast<uint32_t>(pub.size());
        const uint32_t mean_now = n ? static_cast<uint32_t>(sum / n) : 0;
        dom.mean_pipe.push_back(mean_now);
        const uint32_t lat = tree_latency(n);
        uint32_t mean = 0;
        if (dom.mean_pipe.size() > lat) {
            mean = dom.mean_pipe.front();
            dom.mean_pipe.pop_front();
        }
        mean_out = mean;
        const uint16_t min_q = q8(min_rate);
        const uint16_t target_q = q8(target);
        const uint16_t beta_q = q8(beta);
        const uint16_t add_q = q8(additive);
        for (size_t m = 0; m < dom.members.size(); ++m) {
            uint32_t own = m < pub.size() ? pub[m] : 0;
            auto& mem = dom.members[m];
            mem.published = own;
            uint16_t rate = 256;
            if (law == "srcfc") {
                rate = 224;  // 112/128
            } else if (law == "drr") {
                int32_t next = int32_t(mem.deficit_q) + int32_t(own) - int32_t(mean);
                if (next > 32767) next = 32767;
                if (next < -32768) next = -32768;
                mem.deficit_q = static_cast<int16_t>(next);
                rate = (mem.deficit_q > 0 && mean > 0) ? 0 : 256;
            } else if (law == "aimd" || law == "hat" || law == "ecn" || law == "tagwin") {
                const uint32_t attempts = mem.window_succ + mem.window_fail;
                uint16_t sample = attempts ? static_cast<uint16_t>((uint32_t(mem.window_fail) * 256) / attempts) : 0;
                // alpha = 1/4 is the configured default. Shift replaces the double EWMA.
                mem.ewma_q8 = static_cast<uint16_t>(mem.ewma_q8 - (mem.ewma_q8 >> 2) + (sample >> 2));
                const bool heavy = mean > 0 && own > mean;
                bool cut = mem.ewma_q8 > target_q;
                if (law == "hat") cut = cut && heavy;
                if (cut) {
                    uint16_t factor = beta_q;
                    if (law == "ecn") {
                        int f = 256 - int(mem.ewma_q8 >> 2);
                        if (f < int(beta_q)) f = beta_q;
                        if (f > 256) f = 256;
                        factor = static_cast<uint16_t>(f);
                    }
                    uint32_t scaled = (uint32_t(mem.adaptive_q8) * factor) >> 8;
                    if (scaled < min_q) scaled = min_q;
                    mem.adaptive_q8 = static_cast<uint16_t>(scaled);
                } else {
                    uint32_t up = uint32_t(mem.adaptive_q8) + add_q;
                    if (up > 256) up = 256;
                    mem.adaptive_q8 = static_cast<uint16_t>(up);
                }
                rate = mem.adaptive_q8;
            } else {
                rate = (mean > 0 && own > mean) ? 224 : 256;
            }
            mem.rate_q8 = rate;
            mem.rate = rate / 256.0;
            mem.deficit = mem.deficit_q;
            mem.adaptive_cap = mem.adaptive_q8 / 256.0;
            mem.ewma = mem.ewma_q8 / 256.0;
            mem.throttle = rate < 256;
        }
    }

    void apply_law_domain(Domain& dom, const std::vector<uint32_t>& pub, double& mean_out) {
        if (uarch) {
            apply_law_uarch(dom, pub, mean_out);
            return;
        }
        if (dom.members.empty()) {
            mean_out = 0;
            return;
        }
        double sum = 0;
        for (uint32_t v : pub) sum += v;
        double mean = sum / static_cast<double>(pub.size());
        mean_out = mean;
        for (size_t m = 0; m < dom.members.size(); ++m) {
            uint32_t own = m < pub.size() ? pub[m] : 0;
            auto& mem = dom.members[m];
            mem.published = own;
            mem.fairness_cap = 1.0;
            if (law == "srcfc") {
                mem.adaptive_cap = 112.0 / 128.0;
            } else if (law == "drr") {
                mem.deficit += static_cast<double>(own) - mean;
                mem.fairness_cap = (mem.deficit > 0 && mean > 0) ? 0.0 : 1.0;
            } else if (law == "prop") {
                if (own == 0 || mean <= 0) mem.fairness_cap = 1.0;
                else
                    mem.fairness_cap =
                        std::clamp(mean / static_cast<double>(own), min_rate, 1.0);
            } else if (law == "aimd") {
                double attempts = static_cast<double>(mem.window_succ + mem.window_fail);
                double fail_fraction = attempts > 0 ? mem.window_fail / attempts : 0.0;
                mem.ewma = (1.0 - alpha) * mem.ewma + alpha * fail_fraction;
                if (mem.ewma > target)
                    mem.adaptive_cap = std::max(min_rate, mem.adaptive_cap * beta);
                else
                    mem.adaptive_cap = std::min(1.0, mem.adaptive_cap + additive);
            } else if (law == "hat") {
                double heavy = mean > 0 ? static_cast<double>(own) / mean : 0.0;
                double signal = std::max(global_pressure, mux_pressure);
                mem.ewma = (1.0 - alpha) * mem.ewma + alpha * signal;
                if (mem.ewma > target && heavy > 1.0)
                    mem.adaptive_cap = std::max(min_rate, mem.adaptive_cap * beta);
                else
                    mem.adaptive_cap = std::min(1.0, mem.adaptive_cap + additive);
            } else if (law == "ecn") {
                double signal = std::max(destination_pressure, mux_pressure);
                mem.ewma = (1.0 - alpha) * mem.ewma + alpha * signal;
                if (mem.ewma > target) {
                    double factor = std::clamp(1.0 - alpha * mem.ewma, beta, 1.0);
                    mem.adaptive_cap = std::max(min_rate, mem.adaptive_cap * factor);
                } else {
                    mem.adaptive_cap = std::min(1.0, mem.adaptive_cap + additive);
                }
            } else if (law == "tagwin") {
                // e-tag pressure drives the same AIMD actuator. The old cap gate is gone.
                mem.ewma = (1.0 - alpha) * mem.ewma + alpha * etag_pressure;
                if (mem.ewma > target)
                    mem.adaptive_cap = std::max(min_rate, mem.adaptive_cap * beta);
                else
                    mem.adaptive_cap = std::min(1.0, mem.adaptive_cap + additive);
            } else {
                mem.fairness_cap = (mean > 0 && own > mean) ? (112.0 / 128.0) : 1.0;
            }
            mem.rate = std::min(mem.fairness_cap, mem.adaptive_cap);
            mem.throttle = mem.rate < 1.0;
        }
    }

    void record(uint64_t noc, const Pending& p) {
        ++window_id;
        if (sample_stride && (window_id % sample_stride) != 0) return;
        last_mean_.resize(domains.size());
        for (size_t di = 0; di < domains.size(); ++di) {
            for (size_t m = 0; m < domains[di].members.size(); ++m) {
                Sample s;
                s.window_id = window_id;
                s.noc = noc;
                s.die = domains[di].die;
                s.member = static_cast<uint32_t>(m);
                s.inject_succ = (di < p.raw.size() && m < p.raw[di].size()) ? p.raw[di][m] : 0;
                s.inject_fail = (di < p.fails.size() && m < p.fails[di].size())
                                    ? p.fails[di][m] : 0;
                s.published = (di < p.snap.size() && m < p.snap[di].size()) ? p.snap[di][m] : 0;
                s.mean = di < last_mean_.size() ? last_mean_[di] : 0;
                s.own = s.published;
                s.throttle = domains[di].members[m].throttle ? 1 : 0;
                s.deficit = domains[di].members[m].deficit;
                s.rate = domains[di].members[m].rate;
                s.signal = domains[di].members[m].ewma;
                s.global_pressure = global_pressure;
                s.destination_pressure = destination_pressure;
                s.mux_pressure = mux_pressure;
                samples.push_back(s);
            }
        }
    }

    void flush_ready(uint64_t noc) {
        while (!pending_.empty() && pending_.front().ready_noc <= noc) {
            last_mean_.assign(domains.size(), 0);
            for (size_t di = 0; di < domains.size(); ++di) {
                const auto& pub = di < pending_.front().snap.size()
                                      ? pending_.front().snap[di]
                                      : std::vector<uint32_t>{};
                apply_law_domain(domains[di], pub, last_mean_[di]);
            }
            record(noc, pending_.front());
            pending_.pop_front();
        }
    }

};

inline CongestionCtrl* g_congestion = nullptr;

} // namespace soc_sim

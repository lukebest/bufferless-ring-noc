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
    std::string law = "drr";
    uint32_t window = 16;
    uint32_t bits = 6;
    uint32_t delay = 3;
    uint32_t sample_stride = 25;
    double min_rate = 0.25;
    uint64_t window_id = 0;

    struct Member {
        std::vector<totem_v2_chi_ring::TNetworkInterfaceBase*> nis;
        uint64_t last_succ = 0;
        uint32_t window_succ = 0;
        uint32_t published = 0;
        double deficit = 0;
        double rate = 1.0;
        double acc = 0;
        bool throttle = false;
    };
    struct Domain {
        uint32_t die = 0;
        std::vector<Member> members;
    };
    std::vector<Domain> domains;

    struct Sample {
        uint64_t window_id = 0;
        uint64_t noc = 0;
        uint32_t die = 0;
        uint32_t member = 0;
        uint32_t inject_succ = 0;
        uint32_t published = 0;
        double mean = 0;
        uint32_t own = 0;
        uint32_t throttle = 0;
        double deficit = 0;
        double rate = 1;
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
        write_tokens();
    }

    void dump(const std::string& path) const {
        std::ofstream out(path);
        out << "window_id,noc_cycle,die,member,inject_succ,published,mean,own,throttle,deficit,rate\n";
        for (const auto& s : samples) {
            out << s.window_id << ',' << s.noc << ',' << s.die << ',' << s.member << ','
                << s.inject_succ << ',' << s.published << ',' << s.mean << ',' << s.own << ','
                << s.throttle << ',' << s.deficit << ',' << s.rate << '\n';
        }
    }

 private:
    struct Pending {
        uint64_t ready_noc = 0;
        std::vector<std::vector<uint32_t>> snap;
        std::vector<std::vector<uint32_t>> raw;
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

    uint32_t quantize(uint32_t v) const {
        uint32_t maxv = bits >= 32 ? 0xffffffffu : ((1u << bits) - 1u);
        return v > maxv ? maxv : v;
    }

    void enqueue_snapshot(uint64_t noc) {
        Pending p;
        p.ready_noc = noc + delay;
        p.snap.resize(domains.size());
        p.raw.resize(domains.size());
        for (size_t di = 0; di < domains.size(); ++di) {
            auto& dom = domains[di];
            p.snap[di].resize(dom.members.size());
            p.raw[di].resize(dom.members.size());
            for (size_t m = 0; m < dom.members.size(); ++m) {
                uint64_t now = 0;
                for (auto* ni : dom.members[m].nis) now += ni_succ(ni);
                uint64_t delta = now >= dom.members[m].last_succ ? now - dom.members[m].last_succ : 0;
                dom.members[m].last_succ = now;
                dom.members[m].window_succ = static_cast<uint32_t>(std::min<uint64_t>(delta, 0xffffffffu));
                p.raw[di][m] = dom.members[m].window_succ;
                p.snap[di][m] = quantize(dom.members[m].window_succ);
            }
        }
        pending_.push_back(std::move(p));
    }

    void apply_law_domain(Domain& dom, const std::vector<uint32_t>& pub, double& mean_out) {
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
            if (law == "srcfc") {
                mem.rate = 112.0 / 128.0;
                mem.throttle = false;
            } else if (law == "drr") {
                mem.deficit += static_cast<double>(own) - mean;
                mem.throttle = mem.deficit > 0 && mean > 0;
                mem.rate = mem.throttle ? 0.0 : 1.0;
            } else if (law == "prop") {
                if (own == 0 || mean <= 0) mem.rate = 1.0;
                else mem.rate = std::clamp(mean / static_cast<double>(own), min_rate, 1.0);
                mem.throttle = mem.rate < 1.0;
            } else {
                mem.rate = (mean > 0 && own > mean) ? (112.0 / 128.0) : 1.0;
                mem.throttle = mem.rate < 1.0;
            }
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
                s.published = (di < p.snap.size() && m < p.snap[di].size()) ? p.snap[di][m] : 0;
                s.mean = di < last_mean_.size() ? last_mean_[di] : 0;
                s.own = s.published;
                s.throttle = domains[di].members[m].throttle ? 1 : 0;
                s.deficit = domains[di].members[m].deficit;
                s.rate = domains[di].members[m].rate;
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

    void write_tokens() {
        for (auto& dom : domains) {
            for (auto& mem : dom.members) {
                double tok = 8.0;
                if (law == "srcfc") {
                    tok = 8.0 * (112.0 / 128.0);
                } else if (law == "drr") {
                    tok = mem.throttle ? 0.0 : 8.0;
                } else if (mem.rate < 1.0) {
                    mem.acc += mem.rate;
                    if (mem.acc >= 1.0) {
                        tok = 8.0;
                        mem.acc -= 1.0;
                    } else {
                        tok = 0.0;
                    }
                }
                for (auto* ni : mem.nis) {
                    if (!ni || ni->m_tokenBucketFc.empty()) continue;
                    ni->m_tokenBucketFc[0] = tok;
                    ni->m_flowCtrlSteady = false;
                }
            }
        }
    }
};

} // namespace soc_sim

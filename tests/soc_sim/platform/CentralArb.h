#pragma once
// Central request-grant arbiter for the 6-top + 1-bottom stack (also works for 12 tops).
//
// A core generates a transaction into a bounded source queue instead of sending the CHI
// REQ at once. The arbiter learns about it one control one-way delay later, decides when
// the transaction may enter the NoC, and the grant reaches the core one more one-way delay
// later. After the grant the core sends the normal CHI REQ; the rings are untouched.
//
// Bottleneck resources the arbiter protects (uniform AIC -> HA traffic):
//   link : a 3DIO link, 8 per top die. Its data direction carries 1 txn per
//          bytes_per_txn / link_bpns ns (80 B/ns, 6.4 ns for 512 B).
//   ha   : one of 96 HAs.
//
// The control plane is a sideband (it does not use NoC bandwidth). One time unit = one
// simulator step = 0.2 ns, the unit of TrafficGen::tick().
//
// Three matching policies share the resource model:
//   credit : FIFO request window per core, in-flight counters per link / HA (greedy).
//   gislip : per-core VOQ bitmap over 96 HAs, grant pointer per link and per HA, accept
//            pointer per core, optional extra iterations, then a fill pass. Capacity per
//            epoch = min(rate tokens, free credit).
//   rate   : every rate period compute max-min rates per (core, link), cores pace with
//            token buckets. No per-transaction request / grant round trip.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <deque>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

namespace soc_sim {

struct CaParams {
    std::string mode = "credit";      // credit | gislip | rate
    uint32_t n_cores = 0;
    uint32_t cores_per_die = 10;
    uint32_t n_dies = 6;
    static constexpr uint32_t kLinksPerDie = 8;
    static constexpr uint32_t kHa = 96;
    uint64_t one_way = 125;           // ticks (0.2 ns); rtt 50 ns = 250 ticks
    uint64_t period = 64;             // epoch, ticks (12.8 ns)
    uint64_t rate_period = 256;       // rate recompute period, ticks
    uint32_t iters = 1;               // gislip iterations before fill
    bool group_grain = false;         // gislip: HA pointer over dies (3 b) instead of cores (6 b)
    uint32_t look = 4;                // credit: FIFO lookahead window
    uint32_t link_credit = 96;        // max granted-not-done txns per link
    uint32_t ha_credit = 64;          // max granted-not-done txns per HA
    uint32_t core_grants = 2;         // max grants per core per epoch
    uint32_t qdepth = 64;             // source queue depth per core
    double link_service = 32;         // ticks per txn per link
    double ha_service = 14.3;         // ticks per txn per HA (134 B/ns)
    double headroom = 1.0;            // rate scheme: fraction of link capacity handed out
    uint32_t burst = 4;               // token bucket depth (txns)
};

struct CaEntry {
    uint32_t core = 0;
    uint32_t ha = 0;       // 0..95
    uint32_t link = 0;     // global 3DIO link = die_local * 8 + link_in_die
    uint32_t port = 0;     // AIC port the txn will use
    uint32_t tgt_enc = 0;
    uint32_t tgt_die = 0;
    uint32_t tgt_raw = 0;
    uint32_t tgt_link = 0;
    uint64_t gen = 0;
    uint64_t vis = 0;      // arbiter sees it from here on
    uint64_t ready = 0;    // grant reaches the core
    uint64_t granted_at = 0;
};

class CentralArbiter {
 public:
    CaParams p;
    // statistics
    uint64_t epochs = 0, req_msgs = 0, grant_msgs = 0, done_msgs = 0, grants = 0;
    uint64_t violations = 0;           // credit above limit, token below zero, epoch cap exceeded
    uint32_t max_link_inflight = 0, max_ha_inflight = 0;
    uint64_t rate_updates = 0;
    std::vector<uint32_t> waits;       // generation -> grant reaches the core, ticks
    uint64_t grants_per_epoch_max = 0;

    void init(const CaParams& params) {
        p = params;
        n_links_ = p.n_dies * CaParams::kLinksPerDie;
        pend_.assign(p.n_cores, {});
        granted_.assign(p.n_cores, {});
        link_in_.assign(n_links_, 0);
        ha_in_.assign(CaParams::kHa, 0);
        lt_.assign(n_links_, 0.0);
        ht_.assign(CaParams::kHa, 0.0);
        gl_.assign(n_links_, 0);
        gh_.assign(CaParams::kHa, 0);
        acc_.assign(p.n_cores, 0);
        rate_.assign(p.n_cores * CaParams::kLinksPerDie, 0.0);
        tb_.assign(p.n_cores * CaParams::kLinksPerDie, 0.0);
        const double fair = p.headroom * p.rate_period / p.link_service / p.cores_per_die;
        for (auto& r : rate_) r = fair;
        next_epoch_ = p.period;
        next_rate_ = p.rate_period;
        cnt_.assign(size_t(p.n_cores) * CaParams::kHa, 0);
        arr_.assign(size_t(p.n_cores) * CaParams::kLinksPerDie, 0.0);
        ha_link_.assign(size_t(p.n_dies) * CaParams::kHa, 0xff);
    }

    bool is_rate() const { return p.mode == "rate"; }
    bool is_gislip() const { return p.mode == "gislip"; }

    size_t backlog(uint32_t core) const { return pend_[core].size() + granted_[core].size(); }

    void enqueue(CaEntry e, uint64_t now) {
        e.gen = now;
        e.vis = is_rate() ? now : now + p.one_way;
        if (!is_rate()) ++req_msgs;
        ha_link_[size_t(e.core / p.cores_per_die) * CaParams::kHa + e.ha] =
            uint8_t(e.link % CaParams::kLinksPerDie);
        pend_[e.core].push_back(e);
    }

    bool granted_at(uint32_t core, size_t idx, uint64_t now, CaEntry& out) const {
        const auto& q = granted_[core];
        if (idx >= q.size() || q[idx].ready > now) return false;
        out = q[idx];
        return true;
    }
    void erase_granted(uint32_t core, size_t idx) { granted_[core].erase(granted_[core].begin() + idx); }

    // A txn finished at the core. Credit schemes learn it one one-way delay later.
    void on_done(uint32_t link, uint32_t ha, uint64_t now) {
        if (is_rate()) return;
        ++done_msgs;
        rel_.push_back({now + p.one_way, link, ha});
    }

    void tick(uint64_t now) {
        while (!rel_.empty() && rel_.front().at <= now) {
            const auto r = rel_.front();
            rel_.pop_front();
            if (link_in_[r.link]) --link_in_[r.link];
            if (ha_in_[r.ha]) --ha_in_[r.ha];
        }
        if (is_rate()) {
            while (!pending_rates_.empty() && pending_rates_.front().at <= now) {
                rate_ = pending_rates_.front().rate;
                pending_rates_.pop_front();
            }
            if (now >= next_rate_) {
                next_rate_ += p.rate_period;
                compute_rates(now);
            }
        }
        if (now < next_epoch_) return;
        next_epoch_ += p.period;
        ++epochs;
        if (is_rate()) epoch_rate(now);
        else if (is_gislip()) epoch_gislip(now);
        else epoch_credit(now);
    }

    std::string json() const {
        std::vector<uint32_t> w = waits;
        std::sort(w.begin(), w.end());
        auto pct = [&](double q) -> double {
            if (w.empty()) return 0;
            return w[std::min<size_t>(w.size() - 1, size_t(q * w.size()))] * 0.2;
        };
        double mean = 0;
        for (auto v : w) mean += v;
        mean = w.empty() ? 0 : mean / w.size() * 0.2;
        std::ostringstream o;
        o << "{\"mode\": \"" << p.mode << "\", \"rtt_ns\": " << 2 * p.one_way * 0.2
          << ", \"period_ns\": " << p.period * 0.2 << ", \"rate_period_ns\": " << p.rate_period * 0.2
          << ", \"iters\": " << p.iters << ", \"group_grain\": " << (p.group_grain ? 1 : 0)
          << ", \"look\": " << p.look << ", \"link_credit\": " << p.link_credit
          << ", \"ha_credit\": " << p.ha_credit << ", \"core_grants\": " << p.core_grants
          << ", \"qdepth\": " << p.qdepth << ", \"headroom\": " << p.headroom
          << ", \"epochs\": " << epochs << ", \"req_msgs\": " << req_msgs
          << ", \"grant_msgs\": " << grant_msgs << ", \"done_msgs\": " << done_msgs
          << ", \"rate_updates\": " << rate_updates << ", \"grants\": " << grants
          << ", \"violations\": " << violations
          << ", \"max_link_inflight\": " << max_link_inflight
          << ", \"max_ha_inflight\": " << max_ha_inflight
          << ", \"grants_per_epoch_max\": " << grants_per_epoch_max
          << ", \"wait_mean_ns\": " << mean << ", \"wait_p50_ns\": " << pct(0.5)
          << ", \"wait_p99_ns\": " << pct(0.99) << ", \"wait_n\": " << w.size() << "}";
        return o.str();
    }

 private:
    struct Rel { uint64_t at; uint32_t link, ha; };
    struct RateUpd { uint64_t at; std::vector<double> rate; };
    uint32_t n_links_ = 0;
    uint64_t next_epoch_ = 0, next_rate_ = 0, rot_ = 0;
    std::vector<std::deque<CaEntry>> pend_, granted_;
    std::vector<uint32_t> link_in_, ha_in_;
    std::vector<double> lt_, ht_;
    std::vector<uint32_t> gl_, gh_, acc_;
    std::vector<double> rate_, tb_;
    std::deque<Rel> rel_;
    std::deque<RateUpd> pending_rates_;
    std::vector<uint16_t> cnt_;
    uint32_t rr_ = 0;

    uint32_t link_of(uint32_t core, uint32_t ha_link_in_die) const {
        return (core / p.cores_per_die) * CaParams::kLinksPerDie + ha_link_in_die;
    }

    void issue_grant(uint32_t core, size_t idx, uint64_t now, bool take_credit) {
        CaEntry e = pend_[core][idx];
        pend_[core].erase(pend_[core].begin() + idx);
        e.granted_at = now;
        e.ready = is_rate() ? now : now + p.one_way;
        if (take_credit) {
            ++link_in_[e.link];
            ++ha_in_[e.ha];
            max_link_inflight = std::max(max_link_inflight, link_in_[e.link]);
            max_ha_inflight = std::max(max_ha_inflight, ha_in_[e.ha]);
            if (link_in_[e.link] > p.link_credit || ha_in_[e.ha] > p.ha_credit) ++violations;
        }
        if (!is_rate()) ++grant_msgs;
        ++grants;
        waits.push_back(static_cast<uint32_t>(e.ready - e.gen));
        granted_[core].push_back(e);
    }

    // ---- credit: greedy over a FIFO lookahead window --------------------------------
    void epoch_credit(uint64_t now) {
        uint64_t g = 0;
        for (uint32_t k = 0; k < p.n_cores; ++k) {
            const uint32_t c = (rr_ + k) % p.n_cores;
            uint32_t got = 0, scanned = 0;
            size_t i = 0;
            while (i < pend_[c].size() && scanned < p.look && got < p.core_grants &&
                   pend_[c][i].vis <= now) {
                ++scanned;
                const auto& e = pend_[c][i];
                if (link_in_[e.link] < p.link_credit && ha_in_[e.ha] < p.ha_credit) {
                    issue_grant(c, i, now, true);
                    ++got;
                    ++g;
                } else {
                    ++i;
                }
            }
        }
        rr_ = (rr_ + 1) % p.n_cores;
        grants_per_epoch_max = std::max(grants_per_epoch_max, g);
    }

    // ---- gislip: two-level iSLIP with unanimity, then fill ---------------------------
    uint32_t epoch_cap(const std::vector<double>& tokens, uint32_t id, uint32_t credit,
                       uint32_t in) const {
        const int free_credit = int(credit) - int(in);
        if (free_credit <= 0) return 0;
        const int tk = int(std::floor(tokens[id]));
        return uint32_t(std::max(0, std::min(tk, free_credit)));
    }

    void epoch_gislip(uint64_t now) {
        const uint32_t nc = p.n_cores, H = CaParams::kHa;
        std::fill(cnt_.begin(), cnt_.end(), 0);
        for (uint32_t c = 0; c < nc; ++c)
            for (const auto& e : pend_[c]) {
                if (e.vis > now) break;
                ++cnt_[size_t(c) * H + e.ha];
            }
        const double lt_add = p.headroom * p.period / p.link_service;
        const double ht_add = p.period / p.ha_service;
        const double lt_max = std::max<double>(p.burst, lt_add + 1);
        const double ht_max = std::max<double>(p.burst, ht_add + 1);
        for (uint32_t l = 0; l < n_links_; ++l) lt_[l] = std::min(lt_max, lt_[l] + lt_add);
        for (uint32_t h = 0; h < H; ++h) ht_[h] = std::min(ht_max, ht_[h] + ht_add);
        std::vector<uint32_t> lcap(n_links_), hcap(H), ccap(nc, p.core_grants);
        std::vector<uint32_t> link_used(n_links_, 0);
        for (uint32_t l = 0; l < n_links_; ++l) lcap[l] = epoch_cap(lt_, l, p.link_credit, link_in_[l]);
        for (uint32_t h = 0; h < H; ++h) hcap[h] = epoch_cap(ht_, h, p.ha_credit, ha_in_[h]);
        struct G { uint32_t c, ha; };
        std::vector<G> won;
        auto accept = [&](uint32_t c, uint32_t h, uint32_t l) {
            --lcap[l];
            --hcap[h];
            if (ccap[c]) --ccap[c];
            --cnt_[size_t(c) * H + h];
            ++link_used[l];
            gl_[l] = (c % p.cores_per_die + 1) % p.cores_per_die;
            gh_[h] = p.group_grain ? (c / p.cores_per_die + 1) % p.n_dies : (c + 1) % nc;
            acc_[c] = (h + 1) % H;
            won.push_back({c, h});
        };
        auto link_for = [&](uint32_t c, uint32_t h) -> int {
            const uint8_t li = ha_link_[size_t(c / p.cores_per_die) * H + h];
            return li == 0xff ? -1 : int(link_of(c, li));
        };
        const uint32_t cstart = uint32_t(epochs % nc);
        for (uint32_t it = 0; it < p.iters; ++it) {
            std::vector<uint8_t> gL(size_t(nc) * n_links_, 0), gH(size_t(nc) * H, 0);
            // grant: each link picks cores, each HA picks cores
            std::vector<uint8_t> has_l(size_t(nc) * n_links_, 0);
            for (uint32_t c = 0; c < nc; ++c) {
                if (!ccap[c]) continue;
                for (uint32_t h = 0; h < H; ++h)
                    if (cnt_[size_t(c) * H + h]) {
                        const int l = link_for(c, h);
                        if (l >= 0) has_l[size_t(c) * n_links_ + l] = 1;
                    }
            }
            for (uint32_t l = 0; l < n_links_; ++l) {
                uint32_t cap = lcap[l];
                const uint32_t die = l / CaParams::kLinksPerDie;
                for (uint32_t k = 0; k < p.cores_per_die && cap; ++k) {
                    const uint32_t c = die * p.cores_per_die + (gl_[l] + k) % p.cores_per_die;
                    if (has_l[size_t(c) * n_links_ + l]) {
                        gL[size_t(c) * n_links_ + l] = 1;
                        --cap;
                    }
                }
            }
            for (uint32_t h = 0; h < H; ++h) {
                uint32_t cap = hcap[h];
                if (p.group_grain) {
                    for (uint32_t kd = 0; kd < p.n_dies && cap; ++kd) {
                        const uint32_t d = (gh_[h] + kd) % p.n_dies;
                        for (uint32_t k = 0; k < p.cores_per_die && cap; ++k) {
                            // within-die rotation comes from a free-running epoch counter
                            const uint32_t c = d * p.cores_per_die + (epochs + k) % p.cores_per_die;
                            if (ccap[c] && cnt_[size_t(c) * H + h]) {
                                gH[size_t(c) * H + h] = 1;
                                --cap;
                            }
                        }
                    }
                } else {
                    for (uint32_t k = 0; k < nc && cap; ++k) {
                        const uint32_t c = (gh_[h] + k) % nc;
                        if (ccap[c] && cnt_[size_t(c) * H + h]) {
                            gH[size_t(c) * H + h] = 1;
                            --cap;
                        }
                    }
                }
            }
            // accept: unanimous (link and HA both granted), core picks from its pointer
            for (uint32_t kc = 0; kc < nc; ++kc) {
                const uint32_t c = (cstart + kc) % nc;
                for (uint32_t k = 0; k < H && ccap[c]; ++k) {
                    const uint32_t h = (acc_[c] + k) % H;
                    if (!cnt_[size_t(c) * H + h]) continue;
                    const int l = link_for(c, h);
                    if (l < 0 || !gL[size_t(c) * n_links_ + l] || !gH[size_t(c) * H + h]) continue;
                    if (!lcap[l] || !hcap[h]) continue;
                    gL[size_t(c) * n_links_ + l] = 0;
                    gH[size_t(c) * H + h] = 0;
                    accept(c, h, l);
                }
            }
        }
        // fill: leftover requests, no pointer movement
        for (uint32_t kc = 0; kc < nc; ++kc) {
            const uint32_t c = (cstart + kc) % nc;
            for (uint32_t k = 0; k < H && ccap[c]; ++k) {
                const uint32_t h = (acc_[c] + k) % H;
                if (!cnt_[size_t(c) * H + h]) continue;
                const int l = link_for(c, h);
                if (l < 0 || !lcap[l] || !hcap[h]) continue;
                --lcap[l];
                --hcap[h];
                --ccap[c];
                --cnt_[size_t(c) * H + h];
                ++link_used[l];
                won.push_back({c, h});
            }
        }
        for (const auto& w : won) {
            size_t idx = 0;
            while (idx < pend_[w.c].size() && !(pend_[w.c][idx].ha == w.ha && pend_[w.c][idx].vis <= now)) ++idx;
            if (idx == pend_[w.c].size()) continue;
            const uint32_t l = pend_[w.c][idx].link;
            lt_[l] -= 1.0;
            ht_[w.ha] -= 1.0;
            if (lt_[l] < -1e-9 || ht_[w.ha] < -1e-9) ++violations;
            issue_grant(w.c, idx, now, true);
        }
        for (uint32_t l = 0; l < n_links_; ++l)
            if (link_used[l] > std::floor(lt_max) + 1) ++violations;
        grants_per_epoch_max = std::max<uint64_t>(grants_per_epoch_max, won.size());
    }
    std::vector<uint8_t> ha_link_;

    // ---- rate: max-min per link every rate period, token buckets at the cores --------
    void compute_rates(uint64_t now) {
        const uint32_t nc = p.n_cores, L = CaParams::kLinksPerDie;
        const double cap = p.headroom * p.rate_period / p.link_service;
        std::vector<double> d(size_t(nc) * L, 1.0);   // floor demand of 1 keeps idle flows alive
        for (uint32_t c = 0; c < nc; ++c)
            for (const auto& e : pend_[c]) d[size_t(c) * L + e.tgt_link] += 1.0;
        for (uint32_t c = 0; c < nc; ++c)
            for (uint32_t l = 0; l < L; ++l)
                d[size_t(c) * L + l] += arr_[size_t(c) * L + l];
        std::fill(arr_.begin(), arr_.end(), 0.0);
        std::vector<double> r(size_t(nc) * L, 0.0);
        for (uint32_t die = 0; die < p.n_dies; ++die)
            for (uint32_t l = 0; l < L; ++l) {
                std::vector<std::pair<double, uint32_t>> flows;
                for (uint32_t k = 0; k < p.cores_per_die; ++k) {
                    const uint32_t c = die * p.cores_per_die + k;
                    flows.push_back({d[size_t(c) * L + l], c});
                }
                std::sort(flows.begin(), flows.end());
                double remaining = cap;
                for (size_t i = 0; i < flows.size(); ++i) {
                    const double share = remaining / double(flows.size() - i);
                    const double v = std::min(flows[i].first, share);
                    r[size_t(flows[i].second) * L + l] = v;
                    remaining -= v;
                }
            }
        ++rate_updates;
        pending_rates_.push_back({now + 2 * p.one_way, std::move(r)});
    }
    std::vector<double> arr_;

    void epoch_rate(uint64_t now) {
        const uint32_t nc = p.n_cores, L = CaParams::kLinksPerDie;
        const double scale = double(p.period) / double(p.rate_period);
        uint64_t g = 0;
        for (uint32_t c = 0; c < nc; ++c) {
            for (uint32_t l = 0; l < L; ++l) {
                double& t = tb_[size_t(c) * L + l];
                t = std::min<double>(p.burst, t + rate_[size_t(c) * L + l] * scale);
            }
            size_t i = 0;
            while (i < pend_[c].size()) {
                const auto& e = pend_[c][i];
                double& t = tb_[size_t(c) * L + e.tgt_link];
                if (t >= 1.0) {
                    t -= 1.0;
                    if (t < -1e-9) ++violations;
                    issue_grant(c, i, now, false);
                    ++g;
                } else {
                    ++i;
                }
            }
        }
        grants_per_epoch_max = std::max(grants_per_epoch_max, g);
    }

 public:
    // Called by the core when a txn is generated (rate scheme keeps arrival counts).
    void note_arrival(uint32_t core, uint32_t link_in_die) {
        if (!is_rate()) return;
        arr_[size_t(core) * CaParams::kLinksPerDie + link_in_die] += 1.0;
    }
};

}  // namespace soc_sim

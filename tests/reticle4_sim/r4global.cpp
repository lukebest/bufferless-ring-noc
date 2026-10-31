#include "r4global.h"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <random>
#include <sstream>
#include <stdexcept>

namespace r4 {

namespace {
uint64_t next_u64(uint64_t& s) {  // xorshift64*
    s ^= s >> 12;
    s ^= s << 25;
    s ^= s >> 27;
    return s * 2685821657736338717ull;
}

// k evenly spread active positions out of n (centres of k equal segments).
std::vector<uint32_t> active_set(uint32_t n, uint32_t k) {
    std::vector<uint32_t> a;
    if (k >= n) {
        for (uint32_t i = 0; i < n; ++i) a.push_back(i);
        return a;
    }
    for (uint32_t j = 0; j < k; ++j) a.push_back((2 * j + 1) * n / (2 * k));
    return a;
}

uint32_t nearest(const std::vector<uint32_t>& act, uint32_t x) {  // ties go to the lower index
    uint32_t best = act[0];
    for (uint32_t a : act)
        if (std::abs(int(a) - int(x)) < std::abs(int(best) - int(x))) best = a;
    return best;
}

int64_t ps(double ns) { return static_cast<int64_t>(std::llround(ns * 1000.0)); }
}  // namespace

// Row r -> D2D port 48+row_active(r); col c -> 54+col_active(c). With fewer active ports than
// rows/cols a row/col uses the nearest active one (centres of equal segments, ties low).
// Mapping for 6 rows: 4 -> {0,2,3,5}, 2 -> {1,4}, 1 -> {3}; for 8 cols: 4 -> {1,3,5,7}, 2 -> {2,6}, 1 -> {4}.
void R4Global::map_ports() {
    uint32_t k = cfg.ports == "full" ? 0 : std::stoul(cfg.ports);
    if (cfg.ports != "full" && k != 4 && k != 2 && k != 1) throw std::runtime_error("--d2d-ports must be full|4|2|1");
    auto ah = active_set(kRows, k ? k : kRows), av = active_set(kCols, k ? k : kCols);
    for (uint32_t r = 0; r < kRows; ++r) active_h_[r] = kD2dPortBase + nearest(ah, r);
    for (uint32_t c = 0; c < kCols; ++c) active_v_[c] = kD2dPortBase + kRows + nearest(av, c);
    for (int t = 0; t < 4; ++t)
        for (uint32_t p = 0; p < kD2dPorts; ++p) link_of_[t][p] = -1;
    for (uint32_t t = 0; t < 4; ++t) {
        auto add = [&](uint32_t port, uint32_t nb) {
            std::string nm = "R" + std::to_string(t) + "->R" + std::to_string(nb) + ":p" + std::to_string(port);
            links_.push_back(std::make_unique<D2dLink>(nm, rets_[t].get(), port, rets_[nb].get(), port, cfg.d2d));
            link_of_[t][port - kD2dPortBase] = static_cast<int>(links_.size()) - 1;
        };
        for (uint32_t a : ah) add(kD2dPortBase + a, t ^ 1);
        for (uint32_t a : av) add(kD2dPortBase + kRows + a, t ^ 2);
    }
    share_ring_caps();
}

// With every port active each ring has one link and the per-link counter is the baseline bound, so nothing
// is shared. With fewer ports one counter per physical ring covers that ring's links and its local flits.
// The request-grant layer keeps its own per-link ring bound (Rg::phys_take) and turns the harness reserve
// off, so it must not also be held to the shared counter: the two bounds together deadlock a reduced-port
// funnel that the per-link bound alone drains.
void R4Global::share_ring_caps() {
    // hier keeps its own per-link bound (phys_take) and turns the harness reserve off; sharing on top of that
    // deadlocks a reduced-port funnel that the per-link bound alone drains.
    if (!cfg.d2d.share_ring || cfg.rg.hier()) return;
    for (uint32_t t = 0; t < 4; ++t)
        for (uint32_t p = 0; p < kD2dPorts; ++p) {
            if (link_of_[t][p] < 0) continue;
            D2dLink& L = *links_[link_of_[t][p]];
            const uint32_t ring = p;  // an H port sits on ring p, a V port on ring 6+c, which is also p
            for (uint32_t v = 0; v < kVcs; ++v) L.share_ring_count(v, &ring_held_[t][ring][v]);
        }
}

void R4Global::build() {
    cfg.clk_ratio.resize(4, 1.0);
    // --- mixed mode ---
    mixed_ = cfg.traffic == "sched" && cfg.bg_traffic != "none" && cfg.bg_prob > 0;
    ttraffic_ = cfg.traffic;
    if (mixed_) {
        cfg.inject_prob = cfg.bg_prob;
        cfg.msg_flits = cfg.bg_msg_flits;
        if (cfg.bg_traffic == "uniform") { ttraffic_ = "uniform"; cfg.global = true; }
        else if (cfg.bg_traffic == "cross") ttraffic_ = "cross";
        else if (cfg.bg_traffic == "hot24") { ttraffic_ = "hotspot"; cfg.global = true; cfg.hotspot_sources = 24; }
        else throw std::runtime_error("--bg-traffic must be none|uniform|cross|hot24");
    } else if (cfg.bg_traffic != "none" && cfg.bg_prob > 0 && cfg.traffic != "sched") {
        throw std::runtime_error("--bg-traffic needs --traffic sched");
    }
    // --- end mixed mode ---
    for (uint32_t i = 0; i < 4; ++i) {
        ReticleCfg c;
        c.id = i;
        c.period_ns = kBasePeriodNs / cfg.clk_ratio[i];
        c.config_root = cfg.config_root + "/r" + std::to_string(i);
        c.prefix = "r" + std::to_string(i);
        c.external = true;
        c.ep_fifo = cfg.ep_fifo;
        c.ep_drain = cfg.ep_drain;
        rets_.push_back(std::make_unique<Reticle>(c));
        rets_.back()->build();
        if (!rets_.back()->has_d2d()) throw std::runtime_error("config has no D2D CS; generate with --d2d");
    }
    end_ns_ = cfg.cycles * kBasePeriodNs;
    warm_ns_ = cfg.drain || cfg.traffic != "script" ? cfg.warmup * kBasePeriodNs : 0;
    cap_end_ = end_ns_;  // --- workload --- --cycles stays a safety cap even when the window is opened
    // --- collective executor ---
    if (cfg.traffic == "sched") {
        end_ns_ = 1e300;
        warm_ns_ = 0;
        exec_ = std::make_unique<Executor>(*this, cfg.sched);
        exec_->load();
    }
    // --- end collective executor ---
    if (cfg.traffic == "workload") { end_ns_ = 1e300; warm_ns_ = 0; }  // --- workload --- closed run: stop when delivered, window is the whole run
    if (cfg.rg.hier()) cfg.d2d.reserve = false;  // --- request-grant --- the grants replace the harness reserve
    // --- workload --- cap flits per ring (see ring_take). On for a closed workload, whatever the scheme: hier turns
    // the harness reserve off but its direct and granted flits fill the same rings. Off for open-loop, where one
    // message per core never fills a ring and the cap would change the measured schedule.
    if (cfg.local_cap < 0) cfg.local_cap = cfg.traffic == "workload" ? 1 : 0;
    // Reduced ports: several rows share a port and one counter per ring covers them. hier keeps its own per-link bound.
    cfg.d2d.share_ring = cfg.ports != "full" && !cfg.rg.on();
    cfg.d2d.transit = cfg.transit_share;  // --- transit --- slots a new injection may not take
    if (cfg.core_order != "fixed" && cfg.core_order != "rotate" && cfg.core_order != "random")
        throw std::runtime_error("--core-order must be fixed|rotate|random");
    ord_rng_.seed(cfg.seed ? cfg.seed : 1);  // --- core order --- one stream, so the order does not touch a core's own RNG
    cfg.d2d.stat_lo_ns = warm_ns_;
    cfg.d2d.stat_hi_ns = end_ns_;
    map_ports();
    out_links_.assign(4, {});
    in_links_.assign(4, {});
    prof_link_.reserve(64);  // --- profile --- a later growth would move the vectors and dangle the per-link pointers
    for (auto& l : links_) {
        out_links_[l->tx->id()].push_back(l.get());
        in_links_[l->rx->id()].push_back(l.get());
        prof_link_.emplace_back();
        l->set_bins(&prof_link_.back());  // --- profile --- serialized flits per 500 tx cycles
    }
    for (auto& lp : links_) {
        D2dLink* l = lp.get();
        const uint32_t ri = l->rx->id();
        l->on_enter = [this](const D2dItem& it, double ns) {
            Live& v = live_.at(it.txn);
            v.t_enter[v.stage] = ns;
        };
        l->on_pop = [this](const D2dItem& it, double ns) {
            Live& v = live_.at(it.txn);
            v.t_pop[v.stage] = ns;
        };
        l->forward = [this, ri](D2dLink& lk, const D2dItem& it) { return forward(ri, lk, it); };
        l->on_leave_ring = [this, l](uint32_t txn, uint32_t ch) {  // --- workload --- the flit left the tx reticle's ring
            const Live& v = live_.at(txn);
            uint32_t rings[2], n = 0;
            leg_rings(v.src, v.dst, 1, l->txport, 0, rings, n);
            ring_give(l->tx->id(), ch, rings, n);
        };
    }
    for (uint32_t i = 0; i < 4; ++i) {
        rets_[i]->set_end_ns(cfg.drain || cfg.traffic == "script" || cfg.traffic == "sched" || cfg.traffic == "workload" ? 1e300 : end_ns_);
        rets_[i]->pre_cycle = [this, i] { pre_cycle(i); };
        rets_[i]->post_cycle = [this, i] { post_cycle(i); };
        rets_[i]->on_core_rx = [this, i](uint32_t core, const D2dFlit& f) { core_rx(i, core, f); };
    }
    cores_.resize(kGlobalCores);
    if (cfg.rg.on()) {  // --- request-grant ---
        rg_ = std::make_unique<Rg>(*this);
        rg_->init();
    }
    for (uint32_t g = 0; g < kGlobalCores; ++g) cores_[g].rng = cfg.seed * 0x9E3779B97F4A7C15ull + g * 0xBF58476D1CE4E5B9ull + 1;
    if (cfg.traffic == "script") {
        std::stringstream ss(cfg.script);
        std::string tok;
        while (std::getline(ss, tok, ',')) {
            ScriptEntry e;
            uint32_t ch, s, d;
            double cyc;
            if (std::sscanf(tok.c_str(), "%u:%u:%u:%lf", &ch, &s, &d, &cyc) != 4) throw std::runtime_error("bad script entry " + tok);
            e.ch = ch; e.src = s; e.dst = d; e.t_ns = cyc;  // t_ns holds the source-reticle tick
            script_.push_back(e);
        }
    }
    // Horizon cap: nothing a domain does can affect another domain sooner than this.
    cap_ns_ = 1e300;
    for (auto& l : links_) cap_ns_ = std::min(cap_ns_, l->min_latency_ns());
    batch_eff_ = cfg.batch_ns == 0 ? 0 : (cfg.batch_ns < 0 ? cap_ns_ : std::min(cfg.batch_ns, cap_ns_));
}

// Waypoints: D2D ports to cross in order, then the final core. See header for the grid.
void R4Global::plan(uint32_t src, uint32_t dst, Live& l) const {
    l.src = src;
    l.dst = dst;
    l.nh = 0;
    const uint32_t rs = src / kCores, rd = dst / kCores;
    const uint32_t Rs = rs / 2, Cs = rs % 2, Rd = rd / 2, Cd = rd % 2;
    const uint32_t ls = src % kCores, ld = dst % kCores;
    const uint32_t r = row_of(ls), c = col_of(ls), rr = row_of(ld), cc = col_of(ld);
    bool xy = cfg.route == "xy";
    if (l.route_xy < 2) xy = l.route_xy != 0;  // --- rg_lda --- per-message override, same mixed xy/yx the harness already runs
    else if (cfg.route == "xy_yx") xy = ((src + dst) & 1) == 0;
    else if (cfg.route != "xy" && cfg.route != "yx") throw std::runtime_error("--route must be xy|yx|xy_yx");
    auto push = [&](uint32_t port) { l.wp[l.nh++] = static_cast<uint8_t>(port); };
    if (xy) {
        if (Cs != Cd) push(active_h_[r]);
        if (Rs != Rd) push(active_v_[cc]);
    } else {
        if (Rs != Rd) push(active_v_[c]);
        if (Cs != Cd) push(active_h_[rr]);
    }
}

// --- rg_lda --- hop 0 leaves the source reticle, hop 1 leaves the reticle reached by hop 0.
int R4Global::hop_link(uint32_t src, uint32_t dst, bool xy, uint32_t hop) const {
    const uint32_t rs = src / kCores, rd = dst / kCores;
    if (rs == rd) return -1;
    const uint32_t Rs = rs / 2, Cs = rs % 2, Rd = rd / 2, Cd = rd % 2;
    const uint32_t ls = src % kCores, ld = dst % kCores;
    const bool h = xy ? Cs != Cd : Rs != Rd, v = xy ? Rs != Rd : Cs != Cd;
    if (hop == 0) {
        if (!h) return -1;
        const uint32_t port = xy ? active_h_[row_of(ls)] : active_v_[col_of(ls)];
        return link_of_[rs][port - kD2dPortBase];
    }
    if (!v) return -1;
    const uint32_t mid = h ? (xy ? rs ^ 1u : rs ^ 2u) : rs;  // the reticle the first hop lands in
    const uint32_t port = xy ? active_v_[col_of(ld)] : active_h_[row_of(ld)];
    return link_of_[mid][port - kD2dPortBase];
}

uint32_t R4Global::target(const Live& l, uint32_t stage) const {
    return stage < l.nh ? l.wp[stage] : l.dst % kCores;
}

bool R4Global::rnd(Core& c, double p) {
    return (next_u64(c.rng) >> 11) * (1.0 / 9007199254740992.0) < p;
}

// A local flit crosses the H ring of its source row and the V ring of its destination column. A flit heading for
// a D2D port crosses only that port's ring (an H port sits on ring p, a V port on ring 6+c, which is also p). The
// second hop of a two-hop flit is in the next reticle: it is counted there, when the flit is injected, not here.
void R4Global::leg_rings(uint32_t src, uint32_t dst, uint32_t nh, uint32_t port0, uint32_t port1, uint32_t out[2], uint32_t& n) const {
    (void)port1;
    if (nh) { out[0] = port0 - kD2dPortBase; n = 1; return; }
    out[0] = h_ring(row_of(src % kCores));
    out[1] = v_ring(col_of(dst % kCores));
    n = out[1] == out[0] ? 1 : 2;
}

// --- workload --- cap how many flits sit in one ring at once. The highway buffer is one slot per hop, so a ring
// holds about as many flits as it has hops; beyond that they circulate and ejection at the D2D node stops, which
// stops the link behind it. Counted per ring rather than per link, and only the rings the flit is on right now.
bool R4Global::ring_take(uint32_t ri, uint32_t ch, const uint32_t* rings, uint32_t n, bool rx) {
    if (!cfg.local_cap) return true;
    const uint32_t v = vc_of(ch);
    uint32_t cap = 0;
    for (auto& lp : links_) { cap = lp->ring_cap(v); break; }
    // --- workload --- a core stops `ring_rx_share` slots below the cap, so the D2D injector is never shut out.
    if (!rx && cfg.ring_rx_share) cap -= std::min(cap, cfg.ring_rx_share);
    for (uint32_t i = 0; i < n; ++i) {
        if (ring_held_[ri][rings[i]][v] >= cap) {
            for (uint32_t j = 0; j < i; ++j) --ring_held_[ri][rings[j]][v];
            return false;
        }
        ++ring_held_[ri][rings[i]][v];
    }
    return true;
}
void R4Global::ring_give(uint32_t ri, uint32_t ch, const uint32_t* rings, uint32_t n) {
    if (!cfg.local_cap) return;
    const uint32_t v = vc_of(ch);
    for (uint32_t i = 0; i < n; ++i) --ring_held_[ri][rings[i]][v];
}

// Reserve a txbuf slot on the link out of reticle ri through D2D port `port` (see D2dCfg::reserve).
bool R4Global::reserve(uint32_t ri, uint32_t port, uint32_t ch, bool rx) { return reserve(ri, port, 0, 1, ch, rx); }
bool R4Global::reserve(uint32_t ri, uint32_t port, uint32_t port2, uint32_t nh, uint32_t ch, bool rx) {
    if (!links_[link_of_[ri][port - kD2dPortBase]]->try_reserve(vc_of(ch), rx && nh > 1)) return false;
    uint32_t rings[2], n = 0;
    leg_rings(0, 0, nh, port, port2, rings, n);
    if (!ring_take(ri, ch, rings, n, rx)) { links_[link_of_[ri][port - kD2dPortBase]]->unreserve(vc_of(ch)); return false; }
    return true;
}
void R4Global::unreserve(uint32_t ri, uint32_t port, uint32_t ch) { unreserve(ri, port, 0, 1, ch); }
void R4Global::unreserve(uint32_t ri, uint32_t port, uint32_t port2, uint32_t nh, uint32_t ch) {
    // Slot only. The shared ring count stays, exactly as the per-link count does: a flit that failed to enter
    // the ring still counts, and that is what throttles a funnel back down to what the ring can carry.
    links_[link_of_[ri][port - kD2dPortBase]]->unreserve(vc_of(ch));
    uint32_t rings[2], n = 0;
    leg_rings(0, 0, nh, port, port2, rings, n);
    ring_give(ri, ch, rings, n);
}
void R4Global::release_ring(uint32_t ri, uint32_t port, uint32_t ch) {
    // The collective does not retry a refused flit, so its count must not linger the way a retrying funnel's does.
    links_[link_of_[ri][port - kD2dPortBase]]->release_ring(vc_of(ch));
}

// A local flit occupies the horizontal ring of its source row and the vertical ring of its destination column.
bool R4Global::reserve_local(uint32_t ri, uint32_t src, uint32_t dst, uint32_t ch) {
    if (cfg.local_cap) {  // --- workload --- same per-ring cap as a cross flit
        uint32_t rings[2], n = 0;
        leg_rings(src, dst, 0, 0, 0, rings, n);
        return ring_take(ri, ch, rings, n);
    }
    if (!cfg.d2d.reserve || !cfg.d2d.share_ring) return true;
    const uint32_t v = vc_of(ch);
    const uint32_t rings[2] = {h_ring(row_of(src % kCores)), v_ring(col_of(dst % kCores))};
    uint32_t cap = 0;
    for (auto& lp : links_) { cap = lp->ring_cap(v); break; }
    for (int i = 0; i < 2; ++i) {
        if (i == 1 && rings[1] == rings[0]) continue;
        if (ring_held_[ri][rings[i]][v] >= cap) {
            for (int j = 0; j < i; ++j) --ring_held_[ri][rings[j]][v];
            return false;
        }
        ++ring_held_[ri][rings[i]][v];
    }
    return true;
}
void R4Global::unreserve_local(uint32_t ri, uint32_t src, uint32_t dst, uint32_t ch) {
    if (cfg.local_cap) {  // --- workload ---
        uint32_t rings[2], n = 0;
        leg_rings(src, dst, 0, 0, 0, rings, n);
        ring_give(ri, ch, rings, n);
        return;
    }
    if (!cfg.d2d.reserve || !cfg.d2d.share_ring) return;
    const uint32_t v = vc_of(ch);
    const uint32_t a = h_ring(row_of(src % kCores)), b = v_ring(col_of(dst % kCores));
    --ring_held_[ri][a][v];
    if (b != a) --ring_held_[ri][b][v];
}

uint32_t R4Global::pick_dst(uint32_t src) {
    Core& c = cores_[src];
    const uint32_t ri = src / kCores;
    auto local = [&]() {
        uint32_t d;
        do d = ri * kCores + next_u64(c.rng) % kCores; while (d == src);
        return d;
    };
    auto global = [&]() {
        uint32_t d;
        do d = next_u64(c.rng) % kGlobalCores; while (d == src);
        return d;
    };
    if (ttraffic_ == "hotspot") {
        // The first hotspot_sources cores other than the target all send to it.
        uint32_t n = 0;
        for (uint32_t g = 0; g < kGlobalCores && n < cfg.hotspot_sources; ++g) {
            if (g == cfg.hotspot_dst) continue;
            if (g == src) return cfg.hotspot_frac >= 1.0 || rnd(c, cfg.hotspot_frac) ? cfg.hotspot_dst : (cfg.global ? global() : local());
            ++n;
        }
        return cfg.global ? global() : local();
    }
    if (ttraffic_ == "cross") {
        if (rnd(c, cfg.cross_frac)) {
            uint32_t d = next_u64(c.rng) % (kGlobalCores - kCores);  // among the 144 remote cores
            const uint32_t skip = ri * kCores;
            return d >= skip ? d + kCores : d;
        }
        return local();
    }
    return cfg.global ? global() : local();
}

void R4Global::pre_cycle(uint32_t ri) {
    for (auto* l : out_links_[ri]) l->tx_pre();
    for (auto* l : in_links_[ri]) l->rx_pre();
    Reticle& ret = *rets_[ri];
    const double now = now_ns(ri);
    if (cfg.traffic == "sched") {  // --- collective executor --- planned traffic first: direct inject (no RG), one flit/core/cycle
        exec_->pre_cycle(ri);
        if (!mixed_) return;
    }
    if (rg_) {  // --- request-grant --- the core scan order only matters to whoever shares the reserve and the cap
        const uint32_t* ord = nullptr;
        if (cfg.core_order == "rotate") {
            for (uint32_t k = 0; k < kCores; ++k) ord_[ri][k] = (ord_rot_[ri] + k) % kCores;
            ord_rot_[ri] = (ord_rot_[ri] + 1) % kCores;
            ord = ord_[ri];
        } else if (cfg.core_order == "random") {
            for (uint32_t k = 0; k < kCores; ++k) ord_[ri][k] = k;
            for (uint32_t k = kCores - 1; k > 0; --k) std::swap(ord_[ri][k], ord_[ri][ord_rng_() % (k + 1)]);
            ord = ord_[ri];
        }
        rg_->pre_cycle(ri, ord);
        return;
    }
    if (cfg.traffic == "script") {
        for (auto& e : script_) {
            if (e.sent || e.src / kCores != ri || ret.ticks() < e.t_ns) continue;
            Live l;
            plan(e.src, e.dst, l);
            l.ch = e.ch;
            uint32_t& seq = cores_[e.src].seq;
            const uint32_t txn = (e.src << 24) | (seq & 0xFFFFFF);
            l.txn = txn;
            l.t_offer = l.t_inj = now;
            if (l.nh ? !reserve(ri, l.wp[0], e.ch) : !reserve_local(ri, e.src, e.dst, e.ch)) continue;
            if (ret.core_send(e.src % kCores, e.ch, target(l, 0), txn, 1)) {
                ++seq;
                if (live_.empty()) last_progress_ns_ = now;
                live_.emplace(txn, l);
                ++injected_;
                e.sent = true;
            } else if (l.nh) {
                unreserve(ri, l.wp[0], e.ch);
            } else {
                unreserve_local(ri, e.src, e.dst, e.ch);
            }
        }
        return;
    }
    const bool counting = now >= warm_ns_ && now < end_ns_;
    for (uint32_t lc = 0; lc < kCores; ++lc) {
        const uint32_t g = ri * kCores + lc;
        Core& c = cores_[g];
        if (now < end_ns_ && rnd(c, cfg.inject_prob)) {
            if (counting) w_offered_ += cfg.msg_flits;
            if (!c.pending) {
                c.pending = true;
                c.msg.dst = pick_dst(g);
                c.msg.left = cfg.msg_flits;
                c.msg.offer_ns = now;
                plan(g, c.msg.dst, c.msg.proto);
                c.msg.proto.ch = cfg.channel;
                c.msg.proto.t_offer = now;
                ++offered_;
            } else {
                ++dropped_;
            }
        }
        if (!c.pending) continue;
        if (exec_ && exec_->injected_now(g)) continue;  // --- mixed mode --- core already injected a collective flit this cycle
        Live l = c.msg.proto;
        const uint32_t txn = (g << 24) | (c.seq & 0xFFFFFF);
        l.txn = txn;
        l.t_inj = now;
        if (l.nh ? !reserve(ri, l.wp[0], l.nh > 1 ? l.wp[1] : 0, l.nh, l.ch) : !reserve_local(ri, g, c.msg.dst, l.ch)) continue;
        if (!ret.core_send(lc, l.ch, target(l, 0), txn, l.ch == 3 ? 1 : 0)) {
            if (l.nh) unreserve(ri, l.wp[0], l.nh > 1 ? l.wp[1] : 0, l.nh, l.ch);
            else unreserve_local(ri, g, c.msg.dst, l.ch);
        } else {
            ++c.seq;
            if (live_.empty()) last_progress_ns_ = now;
            live_.emplace(txn, l);
            ++injected_;
            if (--c.msg.left == 0) c.pending = false;
        }
    }
}

void R4Global::post_cycle(uint32_t ri) {
    if (rg_) rg_->post_cycle(ri);  // --- request-grant ---
    for (auto* l : out_links_[ri]) l->tx_post();
}

bool R4Global::forward(uint32_t ri, D2dLink& link, const D2dItem& it) {
    Live& l = live_.at(it.txn);
    const uint32_t s = l.stage + 1u;
    const bool more = s < l.nh;
    if (more && !reserve(ri, l.wp[s], 0, l.nh, it.channel, true)) { link.note_rx_fail(2); return false; }
    uint32_t rings[2], nr = 0;
    if (!more && cfg.local_cap) leg_rings(l.src, l.dst, 0, 0, 0, rings, nr);  // --- workload --- last leg, to the core
    if (nr && !ring_take(ri, it.channel, rings, nr, true)) {
        if (more) unreserve(ri, l.wp[s], 0, l.nh, it.channel);
        link.note_rx_fail(0);
        return false;
    }
    if (!rets_[ri]->d2d_inject(link.rxport, it.channel, target(l, s), it.txn, it.opcode)) {
        if (more) unreserve(ri, l.wp[s], 0, l.nh, it.channel);
        if (nr) ring_give(ri, it.channel, rings, nr);
        link.note_rx_fail(1);
        return false;
    }
    l.stage = static_cast<uint8_t>(s);
    if (!more && rg_) rg_->lda_arrive(it.txn);  // --- rg_lda --- on the destination ring now
    return true;
}

void R4Global::core_rx(uint32_t ri, uint32_t core, const D2dFlit& f) {
    auto it = live_.find(f.txn);
    if (it == live_.end()) throw std::logic_error("delivery of unknown txn");
    const uint32_t g = ri * kCores + core;
    Live& l = it->second;
    if (l.dst != g || l.stage != l.nh) throw std::logic_error("misdelivered flit");
    if (l.nh == 0 || cfg.local_cap) unreserve_local(ri, l.src, l.dst, l.ch);  // --- workload --- the last leg, local or cross
    const double now = now_ns(ri);
    done_.push_back({l, now});
    const bool planned = l.planned;
    if (planned) exec_->on_flit(now, f.txn, l.src, l.dst, l.t_inj, l.t_enter, l.t_pop, l.nh);  // --- collective executor ---
    const uint32_t rg_txn = f.txn;  // --- request-grant ---
    live_.erase(it);
    ++delivered_;
    last_deliver_ns_ = now;  // --- workload --- the makespan; the drain after this carries no flits
    if (cfg.traffic == "workload") {  // --- profile --- deliveries per 500 base cycles
        const size_t b = static_cast<size_t>(now / kBasePeriodNs) / 500;
        if (prof_del_.size() <= b) prof_del_.resize(b + 1, 0);
        ++prof_del_[b];
    }
    if (rg_ && !planned) rg_->on_rx(ri, core, rg_txn, now);  // --- request-grant ---
    last_progress_ns_ = now;
}

int R4Global::run() {
    build();
    std::cout << "d2d links " << links_.size() << " horizon cap_ns " << cap_ns_ << " batch_ns " << batch_eff_
              << " route " << cfg.route << " ports " << cfg.ports << " order " << cfg.step_order << std::endl;
    const auto t0w = std::chrono::steady_clock::now();
    std::vector<uint32_t> order = {0, 1, 2, 3};
    uint64_t shuf_seed = 0;
    bool shuffle = false;
    if (cfg.step_order == "rev") order = {3, 2, 1, 0};
    else if (cfg.step_order.rfind("shuffle:", 0) == 0) {
        shuffle = true;
        shuf_seed = std::stoull(cfg.step_order.substr(8));
    } else if (cfg.step_order != "fwd") throw std::runtime_error("--step-order must be fwd|rev|shuffle:<seed>");
    std::mt19937_64 shuf(shuf_seed);
    const bool script = cfg.traffic == "script";
    const bool sched = cfg.traffic == "sched";  // --- collective executor ---
    while (true) {
        double t = 1e300;
        for (const auto& r : rets_)
            if (!r->done()) t = std::min(t, r->next_edge());
        if (t > 1e299) break;
        if (live_.empty() && !(rg_ && rg_->busy()) && (script ? all_sent() : cfg.drain ? t > end_ns_ : cfg.traffic == "workload")) {  // --- request-grant --- --- workload ---
            if (cfg.traffic == "workload") {  // snapshot before the drain cycles, which carry nothing
                for (uint32_t r = 0; r < rets_.size(); ++r)
                    for (const Reticle::RingUse& u : rets_[r]->ring_use(static_cast<uint32_t>(chi_interface::Dat_CHANNEL)))
                        ring_snap_.push_back({u.id, u.horiz, u.slots, u.flit_hops, u.eject_fail, last_deliver_ns_});
            }
            break;
        }
        if (sched) {  // --- collective executor ---
            if (mixed_) {  // --- mixed mode --- stop at collective completion, no drain; background window = [0, makespan end]
                if (exec_->finished()) { end_ns_ = exec_->end_ns(); break; }
            } else if (live_.empty() && exec_->finished()) break;
            if (exec_->stalled(t, cfg.watchdog * kBasePeriodNs) && t - last_progress_ns_ > cfg.watchdog * kBasePeriodNs) {
                // Mixed mode: the collective is unfinished while background traffic is in flight. That is
                // the hotspot starving the collective (exit 8, status starved), not the ring-fill deadlock
                // of a schedule with no background, which stays exit 5.
                if (mixed_) starved_ = true;
                else deadlock_ = true;
                std::cout << (mixed_ ? "SCHEDULE STARVED at ns " : "SCHEDULE STALL at ns ") << t << " live " << live_.size() << std::endl;
                break;
            }
        }
        if (cfg.traffic == "workload" ? t > cap_end_ : t > end_ns_) break;  // --- workload --- --cycles is a safety cap
        if ((!live_.empty() || (rg_ && rg_->busy())) && t - last_progress_ns_ > cfg.watchdog * kBasePeriodNs) {  // --- request-grant ---
            deadlock_ = true;
            std::cout << "DEADLOCK/stall at ns " << t << " live " << live_.size() << std::endl;
            for (auto& lk : links_) std::cout << lk->dbg() << std::endl;  // stall diagnostics
            {
                std::map<std::string, int> hist;
                for (const auto& kv : live_) {
                    const Live& x = kv.second;
                    hist["srcR" + std::to_string(x.src / kCores) + " nh" + std::to_string(x.nh) + " stage" + std::to_string(x.stage) + " wp" + std::to_string(x.wp[0]) + "," + std::to_string(x.wp[1])]++;
                }
                for (auto& h : hist) std::cout << "  live " << h.first << " : " << h.second << std::endl;
                std::map<std::pair<uint32_t,uint32_t>, int> holders;
                for (const auto& kv : live_) {
                    const Live& x = kv.second;
                    uint32_t r = x.src / kCores;
                    for (uint32_t i = 0; i < x.stage; ++i) r ^= (x.wp[i] < kD2dPortBase + kRows) ? 1u : 2u;
                    if (x.stage < x.nh) holders[{r, x.wp[x.stage]}]++;
                }
                for (auto& h : holders) std::cout << "  heading ret " << h.first.first << " port " << h.first.second << " : " << h.second << std::endl;
                if (cfg.local_cap)  // --- workload --- the ring cap at the stall
                    for (uint32_t r = 0; r < 4; ++r)
                        for (uint32_t k = 0; k < kD2dPorts; ++k)
                            if (ring_held_[r][k][2]) std::cout << "  ringheld r" << r << " ring" << k << " " << ring_held_[r][k][2] << std::endl;
            }
            break;
        }
        const double horizon = batch_eff_ > 2e-6 ? t + batch_eff_ - 1e-6 : t;
        if (cfg.traffic == "workload" && cfg.local_cap) {  // --- cap where --- one sample per cycle, Dat VC
            const uint32_t ch = static_cast<uint32_t>(chi_interface::Dat_CHANNEL);
            uint64_t node = 0, held = 0, rxq = 0;
            for (uint32_t r = 0; r < rets_.size(); ++r) {
                node += rets_[r]->node_queued(ch);
                for (uint32_t k = 0; k < kD2dPorts; ++k) held += ring_held_[r][k][vc_of(ch)];
            }
            for (const auto& l : links_) rxq += l->rxq_size(vc_of(ch));
            // The cap is taken before the flit reaches any queue, so a unit that is in neither queue is not
            // necessarily on the ring: it may be staged at the port, one cycle behind the accept. That remainder is
            // "other". A node or rx count above the cap (a shared interface counted twice) shows up as a negative
            // remainder rather than being folded into the ring.
            cap_node_ += node;
            cap_rxq_ += rxq;
            cap_held_ += held;
            cap_ring_ += static_cast<int64_t>(held) - static_cast<int64_t>(node) - static_cast<int64_t>(rxq);
            ++cap_samples_;
        }
        if (shuffle) std::shuffle(order.begin(), order.end(), shuf);
        for (uint32_t i : order) rets_[i]->step_until(horizon);
    }
    const double wall = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0w).count();
    if (exec_) exec_->finalize();  // --- collective executor ---
    write_outputs(wall);
    if (starved_) return 8;  // --- mixed mode --- collective starved by background; not a ring deadlock
    if (deadlock_) return 5;
    if (exec_ && !exec_->ok()) return 7;  // --- collective executor ---
    if ((cfg.drain || script || cfg.traffic == "workload") && !live_.empty()) return 4;
    return conserved_ ? 0 : 6;
}

bool R4Global::all_sent() const {
    for (const auto& e : script_)
        if (!e.sent) return false;
    return true;
}

void R4Global::write_outputs(double wall_s) {
    namespace fs = std::filesystem;
    fs::create_directories(cfg.output_dir);
    std::sort(done_.begin(), done_.end(), [](const Done& a, const Done& b) {
        const auto ta = ps(a.t_final), tb = ps(b.t_final);
        return ta != tb ? ta < tb : a.l.txn < b.l.txn;
    });
    const double span = std::max(end_ns_ - warm_ns_, 1e-9);
    uint64_t h = 1469598103934665603ull;
    auto mix = [&](uint64_t v) { h ^= v; h *= 1099511628211ull; };
    uint64_t win = 0, win_cross = 0, in_hops = 0;
    std::vector<double> lat_all, lat_cross, lat_intra, lat_off;
    struct Seg { double n = 0, s[5] = {0, 0, 0, 0, 0}; } seg[3];
    for (const auto& d : done_) {
        const Live& l = d.l;
        mix(l.txn); mix(l.src); mix(l.dst); mix(l.ch); mix(ps(l.t_inj)); mix(ps(d.t_final));
        for (int k = 0; k < l.nh; ++k) { mix(ps(l.t_enter[k])); mix(ps(l.t_pop[k])); }
        in_hops += l.nh;
        if (d.t_final < warm_ns_ || d.t_final > end_ns_) continue;
        ++win;
        const double lat = d.t_final - l.t_inj;
        lat_all.push_back(lat);
        lat_off.push_back(d.t_final - l.t_offer);
        if (l.nh) { ++win_cross; lat_cross.push_back(lat); } else lat_intra.push_back(lat);
        Seg& s = seg[l.nh];
        ++s.n;
        if (l.nh == 0) { s.s[0] += lat; continue; }
        s.s[0] += l.t_enter[0] - l.t_inj;
        s.s[1] += l.t_pop[0] - l.t_enter[0];
        if (l.nh == 1) { s.s[2] += d.t_final - l.t_pop[0]; continue; }
        s.s[2] += l.t_enter[1] - l.t_pop[0];
        s.s[3] += l.t_pop[1] - l.t_enter[1];
        s.s[4] += d.t_final - l.t_pop[1];
    }
    for (auto& l : links_) l->finalize();
    uint64_t live_stage = 0;
    for (const auto& kv : live_) live_stage += kv.second.stage;
    bool links_ok = true;
    uint64_t link_out = 0, link_buf = 0;
    std::ostringstream lj, why;
    double umax = 0, usum = 0, stall_max = 0, stall_sum = 0, txocc_max = 0;
    uint64_t afmax = 0, ulinks = 0;
    for (size_t i = 0; i < links_.size(); ++i) {
        auto& l = *links_[i];
        std::string w;
        if (!l.conserved(&w)) { links_ok = false; why << l.name << ": " << w; }
        link_out += l.flits_out();
        link_buf += l.buffered();
        l.hash_into(h);
        if (i) lj << ",\n    ";
        lj << l.json();
        if (l.flits_in()) {
            ++ulinks;
            usum += l.util();
            umax = std::max(umax, l.util());
            const double sf = l.win_tx() ? double(l.stall()) / l.win_tx() : 0.0;
            stall_sum += sf;
            stall_max = std::max(stall_max, sf);
        }
        afmax = std::max(afmax, l.afifo_max());
        txocc_max = std::max<double>(txocc_max, l.txbuf_max());
    }
    const bool balance = injected_ == delivered_ + live_.size();
    const bool hopsum = link_out == in_hops + live_stage;
    const bool drained = live_.empty() && link_buf == 0;
    conserved_ = links_ok && balance && hopsum && (!(cfg.drain || cfg.traffic == "script" || cfg.traffic == "workload" || (cfg.traffic == "sched" && !mixed_)) || drained);
    mix(injected_); mix(delivered_); mix(live_.size());
    if (exec_) {  // --- collective executor ---
        mix(exec_->hash());
        exec_->write(cfg.output_dir, wall_s);
        std::cout << "makespan_ns " << exec_->end_ns() << " exec_ok " << exec_->ok() << std::endl;
    }
    if (rg_) {  // --- request-grant ---
        rg_->write(cfg.output_dir);
        mix(rg_->hash());
    }
    hash_ = h;
    auto avg = [](const std::vector<double>& v) { double s = 0; for (double x : v) s += x; return v.empty() ? 0.0 : s / v.size(); };
    auto p99 = [](std::vector<double> v) { if (v.empty()) return 0.0; std::sort(v.begin(), v.end()); return v[size_t(0.99 * (v.size() - 1))]; };
    auto segj = [&](int k) {
        std::ostringstream o;
        o << "[";
        for (int i = 0; i < 5; ++i) o << (i ? ", " : "") << (seg[k].n ? seg[k].s[i] / seg[k].n : 0.0);
        o << "]";
        return o.str();
    };
    std::ostringstream mixed_js;
    if (mixed_) {  // --- mixed mode --- background (non-planned) flits over [0, collective end]
        std::vector<double> bl;
        uint64_t bn = 0, pn = 0;
        for (const auto& d : done_) {
            if (d.t_final > end_ns_) continue;
            if (d.l.planned) { ++pn; continue; }
            ++bn;
            bl.push_back(d.t_final - d.l.t_inj);
        }
        const double cyc = std::max(end_ns_, 1e-9) / kBasePeriodNs;
        mixed_js << "  \"mixed\": {\"bg_traffic\": \"" << cfg.bg_traffic << "\", \"bg_prob\": " << cfg.bg_prob << ", \"bg_msg_flits\": " << cfg.bg_msg_flits
                 << ", \"window_ns\": " << end_ns_ << ", \"bg_delivered_flits\": " << bn << ", \"coll_delivered_flits\": " << pn
                 << ", \"bg_flits_per_core_cycle\": " << double(bn) / cyc / kGlobalCores << ", \"bg_avg_flit_lat_ns\": " << avg(bl)
                 << ", \"bg_p99_flit_lat_ns\": " << p99(bl) << ", \"bg_offered_flits_per_core_cycle_direct\": " << double(w_offered_) / cyc / kGlobalCores
                 << ", \"bg_dropped_msgs_direct\": " << dropped_ << "},\n";
    }
    char hx[32];
    std::snprintf(hx, sizeof hx, "%016llx", static_cast<unsigned long long>(hash_));
    std::ostringstream js;
    js << "{\n"
       << "  \"traffic\": \"" << cfg.traffic << "\", \"route\": \"" << cfg.route << "\", \"ports\": \"" << cfg.ports << "\",\n"
       << "  \"inject_prob\": " << cfg.inject_prob << ", \"msg_flits\": " << cfg.msg_flits << ", \"cross_frac\": " << cfg.cross_frac
       << ", \"seed\": " << cfg.seed << ", \"cycles\": " << cfg.cycles << ", \"drain\": " << (cfg.drain ? "true" : "false") << ",\n"
       << "  \"d2d\": {\"txbuf\": " << cfg.d2d.txbuf << ", \"bpc\": " << cfg.d2d.bpc << ", \"lat\": " << cfg.d2d.lat
       << ", \"afifo_depth\": " << cfg.d2d.afifo_depth << ", \"sync\": " << cfg.d2d.sync << ", \"credits\": " << cfg.d2d.cr()
       << ", \"ret\": " << cfg.d2d.cret() << "},\n"
       << "  \"clk_ratio\": [" << cfg.clk_ratio[0] << ", " << cfg.clk_ratio[1] << ", " << cfg.clk_ratio[2] << ", " << cfg.clk_ratio[3] << "],\n"
       << "  \"horizon_cap_ns\": " << cap_ns_ << ", \"batch_ns\": " << batch_eff_ << ", \"step_order\": \"" << cfg.step_order << "\",\n"
       << "  \"wall_s\": " << wall_s << ", \"hash\": \"" << hx << "\",\n"
       << "  \"offered_msgs\": " << offered_ << ", \"offered_flits_window\": " << w_offered_ << ", \"dropped_msgs\": " << dropped_
       << ", \"injected\": " << injected_ << ", \"delivered\": " << delivered_ << ", \"inflight_end\": " << live_.size() << ",\n"
       << "  \"window_ns\": " << span << ", \"window_delivered\": " << win << ", \"window_cross\": " << win_cross << ",\n"
       << "  \"accepted_flits_per_core_cycle\": " << double(win) / (span / kBasePeriodNs) / kGlobalCores << ",\n"
       << "  \"offered_flits_per_core_cycle\": " << double(w_offered_) / (span / kBasePeriodNs) / kGlobalCores << ",\n"
       << "  \"accepted_GBps\": " << win * double(kFlitBytes) / span << ", \"cross_GBps\": " << win_cross * double(kFlitBytes) / span << ",\n"
       << "  \"avg_lat_ns\": " << avg(lat_all) << ", \"p99_lat_ns\": " << p99(lat_all) << ", \"avg_lat_offer_ns\": " << avg(lat_off)
       << ", \"avg_lat_cross_ns\": " << avg(lat_cross) << ", \"p99_lat_cross_ns\": " << p99(lat_cross)
       << ", \"avg_lat_intra_ns\": " << avg(lat_intra) << ", \"p99_lat_intra_ns\": " << p99(lat_intra) << ",\n"
       << "  \"seg_n\": [" << seg[0].n << ", " << seg[1].n << ", " << seg[2].n << "],\n"
       << "  \"seg_intra_ns\": " << segj(0) << ", \"seg_1hop_ns\": " << segj(1) << ", \"seg_2hop_ns\": " << segj(2) << ",\n"
       << "  \"d2d_util_avg\": " << (ulinks ? usum / ulinks : 0.0) << ", \"d2d_util_max\": " << umax
       << ", \"tx_stall_frac_avg\": " << (ulinks ? stall_sum / ulinks : 0.0) << ", \"tx_stall_frac_max\": " << stall_max
       << ", \"afifo_max\": " << afmax << ", \"txbuf_max\": " << txocc_max << ",\n"
       << "  \"conservation\": {\"links_ok\": " << (links_ok ? "true" : "false") << ", \"injected_eq_delivered_plus_live\": "
       << (balance ? "true" : "false") << ", \"link_out_eq_hops\": " << (hopsum ? "true" : "false") << ", \"drained\": "
       << (drained ? "true" : "false") << ", \"ok\": " << (conserved_ ? "true" : "false") << ", \"why\": \"" << why.str() << "\"},\n"
       << "  \"deadlock\": " << (deadlock_ ? "true" : "false") << ",\n"
       << mixed_js.str();
    // --- workload --- per reticle, per ring, Dat VC. A closed run reports the snapshot taken at the last
    // delivery; an open run reads the counters at the end and spans the reticle's own ticks.
    std::ostringstream rj;
    bool first_ring = true;
    auto emit = [&](uint32_t r, uint32_t id, bool horiz, uint32_t slots, uint64_t hops, uint64_t ej, double span_ns) {
        if (!first_ring) rj << ",\n    ";
        first_ring = false;
        const double cyc = std::max(span_ns / kBasePeriodNs, 1.0);
        const double occ = slots ? double(hops) / (double(slots) * cyc) : 0.0;
        rj << "{\"reticle\": " << r << ", \"ring\": " << id << ", \"hv\": \"" << (horiz ? "H" : "V")
           << "\", \"slots\": " << slots << ", \"flit_hops\": " << hops
           << ", \"eject_fail\": " << ej << ", \"occ_avg\": " << occ << "}";
    };
    if (!ring_snap_.empty()) {
        for (size_t i = 0; i < ring_snap_.size(); ++i)
            emit(static_cast<uint32_t>(i / (ring_snap_.size() / rets_.size())), ring_snap_[i].id, ring_snap_[i].horiz,
                 ring_snap_[i].slots, ring_snap_[i].flit_hops, ring_snap_[i].eject_fail, ring_snap_[i].span_ns);
    } else {
        for (uint32_t r = 0; r < rets_.size(); ++r) {
            const double span = rets_[r]->ticks() * rets_[r]->cfg().period_ns;
            for (const Reticle::RingUse& u : rets_[r]->ring_use(static_cast<uint32_t>(chi_interface::Dat_CHANNEL)))
                emit(r, u.id, u.horiz, u.slots, u.flit_hops, u.eject_fail, span);
        }
    }
    // --- profile --- 500-cycle bins: flits delivered anywhere, and flits the busiest link serialized.
    std::ostringstream pj;
    if (!prof_del_.empty()) {
        size_t bi = 0;
        double bu = -1;
        for (size_t i = 0; i < links_.size(); ++i)
            if (links_[i]->util() > bu) { bu = links_[i]->util(); bi = i; }
        const std::vector<uint64_t>& ls = prof_link_[bi];
        const size_t nb = std::max(prof_del_.size(), ls.size());
        pj << "[";
        for (size_t b = 0; b < nb; ++b)
            pj << (b ? ", " : "") << "[" << (b < prof_del_.size() ? prof_del_[b] : 0) << ", " << (b < ls.size() ? ls[b] : 0) << "]";
        pj << "], \"bin_cycles\": 500, \"link\": \"" << links_[bi]->name << "\", \"link_util\": " << bu;
    }
    // --- cap where --- averages over the cycles up to the last delivery. The drain after it holds nothing.
    const double cs = cap_samples_ ? double(cap_samples_) : 1.0;
    std::ostringstream cj;
    if (cap_samples_)
        cj << "\"samples\": " << cap_samples_ << ", \"held_avg\": " << double(cap_held_) / cs
           << ", \"node_avg\": " << double(cap_node_) / cs << ", \"rxq_avg\": " << double(cap_rxq_) / cs
           << ", \"other_avg\": " << double(cap_ring_) / cs;
    js << "  \"rings\": [\n    " << rj.str() << "\n  ],\n"
       << "  \"profile\": {\"bins\": " << (pj.str().empty() ? "[]" : pj.str()) << "},\n"
       << "  \"cap\": {" << cj.str() << "},\n"
       << "  \"links\": [\n    " << lj.str() << "\n  ]\n}\n";
    std::ofstream(cfg.output_dir + "/summary.json") << js.str();
    if (cfg.events) {
        std::ofstream ev(cfg.output_dir + "/events.csv");
        ev << "txn,src,dst,ch,nh,t_offer,t_inj,t_enter0,t_pop0,t_enter1,t_pop1,t_final\n";
        for (const auto& d : done_) {
            const Live& l = d.l;
            ev << l.txn << "," << l.src << "," << l.dst << "," << int(l.ch) << "," << int(l.nh) << "," << l.t_offer << "," << l.t_inj << ","
               << l.t_enter[0] << "," << l.t_pop[0] << "," << l.t_enter[1] << "," << l.t_pop[1] << "," << d.t_final << "\n";
        }
    }
    std::cout << "injected " << injected_ << " delivered " << delivered_ << " inflight " << live_.size() << " avg_lat_ns " << avg(lat_all)
              << " hash " << hx << " conserved " << conserved_ << " wall_s " << wall_s << std::endl;
}

}  // namespace r4

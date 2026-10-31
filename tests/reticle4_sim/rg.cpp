// WP4 request-grant layer. See rg.h for the scheme list.
//
// Common source model (all schemes)
//   - Each cycle a core starts a message with probability inject_prob / msg_flits (so inject_prob is the offered
//     load in flits per core per cycle) if it has fewer than `open` incomplete messages, else the message is dropped.
//   - A core injects at most one flit per cycle. Queued control flits (REQ, GRANT) go first; if none can be
//     injected the DAT of the oldest eligible message is tried. A message is never blocked behind a younger one.
//   - Every flit is an ordinary harness flit (live table, D2D crossing, reserve on/off), tagged in side_.
//
// base       DAT flits are injected directly and retried every cycle.
// rg_dst     REQ(n) on the Req VC to the destination core. The destination arbiter becomes aware of the REQ
//            arb_lat cycles after it arrives and issues at most one GRANT per cycle (Rsp VC): min(G, wanted, B - out)
//            flits. out = flits granted and not yet arrived (receive budget). Policy rr rotates a partially served
//            request to the back of the pending list, age keeps serving the oldest request. The source sends one
//            DAT per granted flit; out is released when the flit arrives, so out <= B always.
// rg_spec    as rg_dst; additionally the first K flits are sent right behind the REQ without grant. On arrival a
//            speculative flit is accepted iff out + 1 <= B (it is consumed immediately and does not stay in out),
//            else it is refused (dropped); the destination then grants one more flit for each refused one, so every
//            message still delivers exactly n flits. REQ and refusal state live in shared simulator memory
//            (hardware: a request tag in the flit).
// rg_hier (rework)  See the block comment above RgHierNotes below; the older description follows.
// rg_hier    As rg_dst for intra-reticle messages. A cross-reticle message is split into atomic chunk REQs of
//            <= G flits (the next chunk REQ is issued when the previous chunk is granted). A REQ that ejects at
//            a D2D node is intercepted by that port's egress arbiter, held arb_lat cycles, and forwarded only
//            when it can reserve one Dat txbuf slot per flit of the chunk. Slots are released one by one as the
//            chunk's DAT flits are serialized (D2dLink::on_send). The slot pool of a link is split in a
//            final-hop part and a non-final-hop part (waits only on a later pool, so no cyclic hold-and-wait);
//            destination grants of an atomic chunk are all-or-nothing. Because REQs are relayed sequentially the
//            destination GRANT implies that every egress arbiter on the route holds its reservation, so DAT is
//            released by the GRANT alone; there is no separate egress-to-source grant flit (documented
//            simplification: egress and destination grant are serialized, not overlapped). Harness reserve is off.
//            Dat flits always find a txbuf slot and the sink always drains, so DAT cannot block control VCs.
// RgHierNotes (rework, supersedes the serialization/pool remarks above where they differ)
//   Two separate resources, with different lifetimes:
//   (1) phys: a txbuf slot per DAT flit per D2D link on its route, taken ATOMICALLY (all hops or none) at injection
//       and released when the flit is serialized on that link. txbuf occupancy <= phys count <= txbuf, so a DAT flit
//       can always eject at the D2D node: the Dat ring is never blocked by a full txbuf. Nothing is held while waiting
//       (all-or-nothing), so there is no hold-and-wait; every holder completes (slot release needs AFIFO credit, which
//       needs the rx ring to forward to a core or to a slot that the flit already owns, and sinks always drain).
//       This replaces the harness reserve (which is off): it is the same guarantee, implemented inside the RG layer.
//   (2) pool (virtual, --rg-pool, may be >> txbuf): flits granted and not yet serialized per link, taken by the egress
//       arbiter when it forwards a chunk REQ (it forwards the REQ immediately, overlapped with the destination
//       grant; no egress GRANT flit exists, the destination GRANT implies the reservation on every hop because REQs
//       are relayed in route order). It sizes the REQ->GRANT->DAT loop (bandwidth-delay of the link), carries no
//       physical space, and is split in a final-hop and a non-final-hop class (a REQ waits for a later class only, and
//       a waiting REQ holds only earlier-class units; final-class units are released by DATs that already own all
//       their resources, so waits are acyclic). A REQ waiting for pool units holds nothing physical.
//   Why pool > txbuf deadlocked in the first design: there the pool WAS the txbuf guarantee (a unit meant a txbuf
//   slot at arrival). With pool > txbuf, granted flits outnumbered slots; the excess waited at the D2D node eject
//   queue and circulated on the bufferless Dat ring, filling it. A full rx ring stops AFIFO pops (rxq full), which stops
//   credit return, which stops serialization on the upstream link, so txbuf slots are not freed: a cyclic wait across
//   ring -> D2D link -> ring (and H<->V links under xy_yx / 2-hop routes). The new design keeps the guarantee in (1)
//   (short-lived, all-or-nothing) and lets (2) be large (see --rg-phys 0 for the negative control).
// rg_adapt   rg_hier protocol for a message only if (policy --rg-adapt both|size|hot) it has >= --rg-min-flits flits
//            and/or its destination is flagged hot; every other message is injected directly (as base, with the same phys
//            slot guarantee). Hot flag: per-sink EWMA (1/16 per cycle) of DAT flits in flight to the sink above
//            --rg-hot-thr, cleared below half of it; flag changes reach sources after --rg-hot-lat cycles. The decision
//            is made when the message is created.
// cma_local  Port of the Soc3d CMA essence, one arbiter per reticle for the sinks of that reticle. Kept: epoch
//            reports with control delay, hot-sink detection (refusals in onset epochs, limit k per reticle, release after
//            calm epochs), per-sink credit cap with AIMD (cut by 1/8 above hi, grow by step when the cap was fully
//            used and refusals are low), credited/uncredited return accounting, token grants (round robin over
//            wanting sources, <= gmax each), tokens expiring when the sink cools. Dropped: macro (ring) level
//            max-min, the cmaspace/distspace extensions and the CHI refuse-bit echo. Sink refusal proxy: a cycle in
//            which more than cma_inflight DAT flits are in flight to the sink counts as one refusal. Control is
//            sideband (not ring flits): lat cycles locally, xlat for sources in another reticle (grants and hot flags);
//            the want bits of remote sources are reported with the local delay (optimistic). Token granularity is one
//            DAT flit; non-hot sinks are injected freely (as base). Epoch timing is wall-clock (0.5 ns units).
#include "rg.h"
#include "r4global.h"
#include <algorithm>
#include <cmath>
#include <iostream>
#include <filesystem>
#include <fstream>
#include <map>
#include <set>
#include <sstream>
#include <stdexcept>

namespace r4 {

namespace {
int64_t ps(double ns) { return static_cast<int64_t>(std::llround(ns * 1000.0)); }
void mixh(uint64_t& h, uint64_t v) { h ^= v; h *= 1099511628211ull; }
uint64_t next_u64(uint64_t& s) {  // xorshift64*, same as R4Global
    s ^= s >> 12;
    s ^= s << 25;
    s ^= s >> 27;
    return s * 2685821657736338717ull;
}
constexpr uint32_t kPer = kCores;

// --- workload --- one RNG for the whole workload, seeded by --inject-seed, so every scheme sees the same messages.
struct Wl { std::vector<std::vector<WlMsg>> q; double last = 0; };
Wl make_workload(const GlobalCfg& gc) {
    const std::string& d = gc.wl_dst;
    if (d != "uniform" && d != "cross" && d != "hot" && d != "zipf")
        throw std::runtime_error("--wl-dst must be uniform|cross|hot|zipf");
    std::vector<std::pair<uint32_t, double>> dist;
    double psum = 0;
    {
        std::stringstream ss(gc.wl_sizes);
        std::string tok;
        while (std::getline(ss, tok, ',')) {
            if (tok.empty()) continue;
            const auto c = tok.find(':');
            uint32_t n;
            double p = 1;
            try {
                n = static_cast<uint32_t>(std::stoul(c == std::string::npos ? tok : tok.substr(0, c)));
                if (c != std::string::npos) p = std::stod(tok.substr(c + 1));
            } catch (const std::exception&) {
                throw std::runtime_error("bad --wl-sizes " + gc.wl_sizes);
            }
            if (!n || p < 0) throw std::runtime_error("bad --wl-sizes " + gc.wl_sizes);
            dist.push_back({n, p});
            psum += p;
        }
    }
    if (dist.empty() || psum <= 0) throw std::runtime_error("--wl-sizes is empty");
    for (auto& e : dist) e.second /= psum;
    uint64_t rng = gc.seed ? gc.seed : 1;
    auto u01 = [&]() { return (next_u64(rng) >> 11) * (1.0 / 9007199254740992.0); };
    auto draw_n = [&]() {
        const double x = u01();
        double a = 0;
        for (const auto& e : dist) {
            a += e.second;
            if (x < a) return e.first;
        }
        return dist.back().first;
    };
    std::vector<uint32_t> hot;
    if (d == "hot") {
        if (!gc.wl_hot_n || gc.wl_hot_n > kGlobalCores) throw std::runtime_error("--wl-hot-n out of range");
        for (uint32_t j = 0; j < gc.wl_hot_n; ++j) hot.push_back(((2 * j + 1) * kGlobalCores) / (2 * gc.wl_hot_n));
    }
    std::vector<uint32_t> perm;
    if (d == "zipf") {
        if (gc.wl_zipf < 0) throw std::runtime_error("--wl-zipf must be >= 0");
        perm.resize(kGlobalCores);
        for (uint32_t i = 0; i < kGlobalCores; ++i) perm[i] = i;
        for (uint32_t i = kGlobalCores - 1; i > 0; --i) std::swap(perm[i], perm[next_u64(rng) % (i + 1)]);
    }
    Wl w;
    w.q.assign(kGlobalCores, {});
    for (uint32_t s = 0; s < kGlobalCores; ++s) {
        const uint32_t ri = s / kCores;
        double t = 0;
        for (uint32_t k = 0; k < gc.wl_msgs; ++k) {
            const uint32_t n = draw_n();
            if (gc.wl_arrival == "poisson") {
                const double mean = double(n) / gc.wl_rate;
                const double u = std::max(u01(), 1e-12);
                t += -std::log(u) * mean;
            }
            uint32_t dst;
            if (d == "uniform") {
                dst = next_u64(rng) % (kGlobalCores - 1);
                if (dst >= s) ++dst;
            } else if (d == "cross") {
                if (u01() < gc.cross_frac) {
                    uint32_t x = next_u64(rng) % (kGlobalCores - kCores);
                    const uint32_t skip = ri * kCores;
                    dst = x >= skip ? x + kCores : x;
                } else {
                    dst = next_u64(rng) % (kCores - 1);
                    if (dst >= s % kCores) ++dst;
                    dst += ri * kCores;
                }
            } else if (d == "hot") {
                std::vector<uint32_t> cand;
                for (uint32_t h : hot)
                    if (h != s) cand.push_back(h);
                if (!cand.empty() && u01() < gc.wl_hot_frac) dst = cand[next_u64(rng) % cand.size()];
                else {
                    dst = next_u64(rng) % (kGlobalCores - 1);
                    if (dst >= s) ++dst;
                }
            } else {  // zipf over the permutation, rank 0 most likely, self excluded
                double h = 0;
                for (uint32_t i = 1; i < kGlobalCores; ++i) h += std::pow(double(i), -gc.wl_zipf);
                double x = u01() * h, a = 0;
                uint32_t rank = kGlobalCores - 2;
                for (uint32_t i = 1; i < kGlobalCores; ++i) {
                    a += std::pow(double(i), -gc.wl_zipf);
                    if (x < a) { rank = i - 1; break; }
                }
                uint32_t seen = 0;
                dst = perm.back() == s ? perm[kGlobalCores - 2] : perm.back();
                for (uint32_t i = 0; i < kGlobalCores; ++i) {
                    if (perm[i] == s) continue;
                    if (seen == rank) { dst = perm[i]; break; }
                    ++seen;
                }
            }
            w.q[s].push_back({t * kBasePeriodNs, dst, n});
            w.last = std::max(w.last, t * kBasePeriodNs);
        }
    }
    return w;
}
}  // namespace

bool RgCfg::set(const std::string& k, const std::string& v) {
    auto u = [&]() { return static_cast<uint32_t>(std::stoul(v)); };
    if (k == "scheme") scheme = v;
    else if (k == "arb") arb = v;
    else if (k == "grant") grant = u();
    else if (k == "budget") budget = u();
    else if (k == "spec-k") spec_k = u();
    else if (k == "arb-lat") arb_lat = u();
    else if (k == "open") open = u();
    else if (k == "pool") pool = u();
    else if (k == "first") first = u();
    else if (k == "phys") phys = u();
    else if (k == "min-flits") min_flits = u();
    else if (k == "hot-thr") hot_thr = u();
    else if (k == "hot-lat") hot_lat = u();
    else if (k == "adapt") adapt = v;
    else if (k == "cma-epoch") cma_epoch = u();
    else if (k == "cma-lat") cma_lat = u();
    else if (k == "cma-xlat") cma_xlat = u();
    else if (k == "cma-refuse") cma_refuse = u();
    else if (k == "cma-onset") cma_onset = u();
    else if (k == "cma-credits") cma_credits = u();
    else if (k == "cma-cmin") cma_cmin = u();
    else if (k == "cma-cmax") cma_cmax = u();
    else if (k == "cma-cinc") cma_cinc = u();
    else if (k == "cma-gmax") cma_gmax = u();
    else if (k == "cma-k") cma_k = u();
    else if (k == "cma-inflight") cma_inflight = u();
    else if (k == "lda-org") lda_org = v;
    else if (k == "lda-pri") lda_pri = v;
    else if (k == "lda-route") lda_route = v;
    else if (k == "lda-lat-c") lda_lat_c = u();
    else if (k == "lda-lat-l") lda_lat_l = u();
    else if (k == "lda-lat-x") lda_lat_x = u();
    else if (k == "lda-q") lda_q = u();
    else if (k == "lda-p") lda_p = u();
    else if (k == "lda-wl") lda_wl = u();
    else if (k == "lda-ws") lda_ws = u();
    else if (k == "lda-report") lda_report = u();
    else if (k == "lda-epoch") lda_epoch = u();
    else if (k == "lda-pbits") lda_pbits = u();
    else if (k == "lda-wr") lda_wr = u();
    else if (k == "lrf-g") lrf_g = u();
    else if (k == "lrf-lat") lrf_lat = u();
    else if (k == "lrf-bits") lrf_bits = u();
    else if (k == "lrf-scope") lrf_scope = v;
    else return false;
    return true;
}

// rg_lda  Sideband request-grant (no ring flits, like cma_local). A core keeps up to lda_q requests outstanding,
//         drawn from its whole backlog, not from the `open` window: FIFO, but at most lda_q/2 of them may name the
//         same first-hop link (or the same sink, for a local message), so one hot resource cannot fill the table.
//         A request covers min(32, remaining) flits of one message (a 64-flit message is two requests).
//         central: one arbiter, every link and every sink, latency lda_lat_c both ways and for the window release.
//         reticle: one arbiter per reticle, owning that reticle's outgoing links and its own sinks. A local request
//         is granted there (lda_lat_l). A cross-reticle request is granted its first-hop link window by the source
//         arbiter, then forwarded (lda_lat_x) to the destination arbiter, which grants the sink budget and sends the
//         grant back (lda_lat_x). The second hop of a 2-hop route is not windowed. With lda_wr > 0 a request also needs
//         room in a ring window (lda_wr flits granted, not yet off that ring); 0, the default, grants none. A request may hold a link window
//         while it waits for the sink budget: the windows are virtual counters, the harness reserve is what keeps the
//         rings safe.
//         Eligible = every window the request needs has room for min(n, G) flits. lda_p grants per arbiter per cycle.
//         fifo serves the oldest eligible request; ldf serves the one whose bottleneck resource (first-hop link, or
//         the sink when local) has the largest remaining demand, quantised to lda_pbits buckets of the current max,
//         ties by age. Demand is the flits of known-but-not-yet-granted requests plus, with lda_report, the backlog
//         each core reports every lda_epoch cycles (arriving after the request latency).
//         lda_route adapt: a diagonal message (source and destination reticles differ in both row and column) is
//         routed xy or yx at grant time, whichever first-hop link has the lower window occupancy plus remaining
//         demand. The choice is stored on the message and plan() honours it, so the harness reserve and the ring cap
//         account the route that is actually taken.
//         Granted chunks are injected oldest-grant first, one DAT flit per cycle, retried exactly as base.

// rg_lrf  One arbiter per outgoing D2D link (the link's tx reticle owns it). A core requests link l when its arrived
//         backlog, not just the `open` window, still has an unsent DAT flit whose first hop is l, and the core holds no
//         grant for l that it has not yet injected. The arbiter grants up to lrf_g reservations a cycle by calling the
//         harness reserve on that port, channel 3; a failed reserve is no grant. The grant is usable lrf_lat cycles
//         later, and the core injects the DAT of its oldest such message without reserving again. A core still injects
//         one flit a cycle; with several usable grants it spends the one on the link where its remaining work is
//         largest. A grant unused for 64 cycles after it became usable is returned (unreserve). A failed core_send keeps
//         the grant. Local (nh=0) messages are injected directly, as base.
//         Priority uses rem(c,l), the core's unsent first-hop-l flits as of lrf_lat cycles ago. The view is a ring of
//         snapshots, one per cycle, so the arbiter reads the snapshot lrf_lat entries back (a value refreshed every
//         lrf_lat cycles would be coarser; this keeps the delay exact). lrf_bits 0 is round robin. Otherwise the level is
//         min(2^b-1, rem*2^b/(maxrem+1)) over this cycle's requesters, the highest level wins, and ties follow the
//         rotating pointer. lrf_scope reticle is a separable allocator: each requesting core first names the link where
//         its level is highest, then each link grants only among the cores that named it, so a core gets at most one new
//         grant a cycle. Deadlock freedom is the harness reserve and the local ring cap; the grant only chooses who
//         calls reserve.

// Per-link arbiter state of rg_lrf. Grants and the delayed remaining-work view live here; the harness owns the slot.
// Central or per-reticle arbiter state of rg_lda.
struct Rg::Lda {
    struct LReq {
        uint32_t mid = 0, src = 0, dst = 0, n = 0, seq = 0, link = ~0u;
        uint8_t route = 2;   // 0 yx, 1 xy, 2 local (no route choice)
        bool cross = false;
        double t_req = 0;
    };
    struct Ev {  // 0 request, 1 grant, 2 link release, 3 backlog report, 4 sink release, 5 forwarded request
        uint8_t type = 0;
        uint32_t a = 0, b = 0, n = 0, seq = 0, link = ~0u;
        uint8_t route = 2;
        bool cross = false;
    };
    struct Arb {
        std::deque<LReq> q;                       // known, not yet granted
        std::vector<int64_t> link_win, sink_out;  // granted, not yet released
        std::vector<int64_t> link_max, sink_max;
        std::vector<int64_t> d_link, d_sink;      // remaining demand (flits)
        std::vector<int64_t> ring_win, ring_max, d_ring;  // per ring: granted not yet off it, and its demand
        std::vector<int64_t> rep_link;            // latest backlog report per outgoing link (report mode)
        std::vector<int64_t> rep_of;              // [src * n_out + j] last contribution, for the delta
    };
    bool central = false;
    uint32_t nlink = 0;
    std::vector<uint32_t> owner;                  // link -> arbiter (0 in central mode)
    std::vector<std::vector<uint32_t>> owned;     // arbiter -> its links, in link-index order
    std::vector<Arb> arb;
    std::multimap<double, Ev> ev;
    std::vector<uint32_t> out_n;                  // requests a core has in flight (sent, not granted)
    std::vector<uint32_t> on_link, on_sink;       // of those, per first-hop link / per local sink
    std::vector<uint32_t> nxt;                    // per core: backlog prefix requested in full
    std::vector<std::vector<uint32_t>> mid_of;    // per core: backlog index -> message id (~0 until requested)
    std::vector<int64_t> rep_pending;             // [src * nlink + link] backlog flits last reported
    std::vector<std::deque<uint32_t>> order;      // granted chunks, oldest first, five words: message, flits left, hop mask, route, ring word
    std::vector<uint32_t> chunk;                  // flits still to inject, per message
    std::vector<uint32_t> covered;                // flits requested so far, per message
    std::vector<uint8_t> route;                   // chosen route, per message
    std::vector<uint32_t> link_of;                // first-hop link of the chosen route, per message (local: ~0)
    std::vector<double> next_rep;
    uint64_t reqs = 0, grants = 0, q_max = 0, adapt_xy = 0, adapt_yx = 0, ring_taken = 0, ring_freed = 0, gflits = 0, iflits = 0, leave_n = 0;
    std::vector<int64_t> rt, rf;
    std::vector<int64_t> rtc, rfc;  // [arb * slots * 4 + slot * 4 + byte]: take/free by byte class
    uint64_t ingress_take = 0, ingress_free = 0, rel_posted = 0, rel_applied = 0, queued_flits = 0, cross_del = 0, cross_b2 = 0;
    std::vector<int64_t> ichg, irel;  // per arbiter slot: ingress charged, and delivery releases naming it
    std::vector<double> wait;
    void init(const RgCfg& c, const R4Global& g) {
        central = c.lda_org == "central";
        nlink = static_cast<uint32_t>(g.links_.size());
        owner.assign(nlink, 0);
        owned.assign(central ? 1 : 4, {});
        for (uint32_t li = 0; li < nlink; ++li) {
            const uint32_t a = central ? 0 : g.links_[li]->tx->id();
            owner[li] = a;
            owned[a].push_back(li);
        }
        arb.resize(owned.size());
        for (size_t a = 0; a < arb.size(); ++a) {
            const uint32_t nl = static_cast<uint32_t>(owned[a].size());
            arb[a].link_win.assign(nl, 0); arb[a].link_max.assign(nl, 0); arb[a].d_link.assign(nl, 0);
            arb[a].sink_out.assign(kGlobalCores, 0); arb[a].sink_max.assign(kGlobalCores, 0); arb[a].d_sink.assign(kGlobalCores, 0);
            arb[a].rep_link.assign(nl, 0);
            arb[a].rep_of.assign(size_t(kGlobalCores) * std::max<uint32_t>(nl, 1), 0);
            const uint32_t nr = central ? 4 * kD2dPorts : kD2dPorts;  // one window per ring, all four reticles when central
            arb[a].ring_win.assign(nr, 0); arb[a].ring_max.assign(nr, 0); arb[a].d_ring.assign(nr, 0);
        }
        out_n.assign(kGlobalCores, 0);
        on_link.assign(size_t(kGlobalCores) * nlink, 0);
        on_sink.assign(size_t(kGlobalCores) * kGlobalCores, 0);
        nxt.assign(kGlobalCores, 0);
        mid_of.assign(kGlobalCores, {});
        rep_pending.assign(size_t(kGlobalCores) * nlink, 0);
        order.assign(kGlobalCores, {});
        next_rep.assign(4, c.lda_epoch * kBasePeriodNs);
        rt.assign(arb.size() * 4 * kD2dPorts, 0);
        rf.assign(arb.size() * 4 * kD2dPorts, 0);
        rtc.assign(arb.size() * 4 * kD2dPorts * 4, 0);
        rfc.assign(arb.size() * 4 * kD2dPorts * 4, 0);
        ichg.assign(arb.size() * 4 * kD2dPorts, 0);
        irel.assign(arb.size() * 4 * kD2dPorts, 0);
    }
    int lslot(uint32_t a, uint32_t li) const {  // index of link li inside arbiter a, or -1
        const auto& o = owned[a];
        for (size_t i = 0; i < o.size(); ++i)
            if (o[i] == li) return static_cast<int>(i);
        return -1;
    }
};

struct Rg::Lrf {
    struct Grant {
        uint32_t link = 0;
        int64_t usable = 0;   // base cycle the grant may first be injected
        int64_t expire = 0;   // usable + 64: returned if still unused
    };
    uint32_t nlink = 0, depth = 1;
    int64_t cyc = 0;
    std::vector<uint32_t> rr;             // per link: rotating pointer, in local-core units
    std::vector<std::deque<Grant>> held;  // per core, unused grants
    std::vector<uint32_t> cur;            // per core, per link: unsent first-hop flits right now
    std::vector<std::vector<uint32_t>> hist;  // depth snapshots; the oldest sits at hist_at once the ring is full
    uint32_t hist_at = 0;
    uint32_t hist_n = 0;
    uint64_t grants = 0, returns = 0, held_max = 0, held_now = 0;
    void init(const RgCfg& c, const R4Global& g) {
        depth = std::max<uint32_t>(1, c.lrf_lat);
        nlink = static_cast<uint32_t>(g.links_.size());
        rr.assign(nlink, 0);
        held.assign(kGlobalCores, {});
        cur.assign(size_t(kGlobalCores) * nlink, 0);
        hist.assign(depth, std::vector<uint32_t>(size_t(kGlobalCores) * nlink, 0));
    }
    uint32_t seen(uint32_t core, uint32_t li) const {  // remaining work as of lrf_lat cycles ago
        const uint32_t slot = hist_n < depth ? 0 : hist_at;  // the oldest snapshot, or the zero snapshot before that
        return hist[slot][size_t(core) * nlink + li];
    }
};

// Central arbiter state of cma_local. Index d = global core id (sink), s = global core id (source).
struct Rg::Cma {
    struct Report {
        double arrive = 0;
        uint32_t rd = 0;
        std::vector<uint32_t> ret_cred, ret_unc, expired, refuse, backlog;  // [local sink]
        std::vector<uint8_t> want;                                        // [s * kCores + local sink]
    };
    struct Ev {
        uint8_t type;  // 0 token grant (a = src, b = dst, n), 1 hot flag (a = reticle, b = dst, n = value)
        uint32_t a, b, n;
    };
    uint32_t refuse_thresh = 1, aimd_hi = 0, aimd_lo = 0;
    std::vector<uint8_t> hot, exhausted, hot_src;  // hot_src[reticle * N + dst]
    std::vector<uint32_t> calm, cap, refuse_cnt, refuse_sum, last_refuse, ret_cred, ret_unc, expired, rr;
    std::vector<int64_t> outstanding, uncredited;
    std::vector<std::deque<uint32_t>> window;
    std::vector<uint16_t> token;  // [s * N + d]
    std::vector<uint8_t> want;    // [s * N + d]
    std::deque<Report> reports;
    std::multimap<double, Ev> ev;
    double next_epoch = 0;
    uint64_t onsets = 0, hot_epochs = 0, grants_total = 0, expired_total = 0;
    void init(const RgCfg& c) {
        const uint32_t N = kGlobalCores;
        refuse_thresh = std::max<uint32_t>(1, (c.cma_refuse * c.cma_epoch + 8) / 16);
        aimd_hi = (c.cma_aimd_hi * c.cma_epoch + 8) / 16;
        aimd_lo = (c.cma_aimd_lo * c.cma_epoch) / 16;
        hot.assign(N, 0); exhausted.assign(N, 0); hot_src.assign(4 * N, 0);
        calm.assign(N, 0); cap.assign(N, c.cma_credits); refuse_cnt.assign(N, 0); refuse_sum.assign(N, 0);
        last_refuse.assign(N, 0); ret_cred.assign(N, 0); ret_unc.assign(N, 0); expired.assign(N, 0); rr.assign(N, 0);
        outstanding.assign(N, 0); uncredited.assign(N, 0);
        window.assign(N, {});
        token.assign(size_t(N) * N, 0);
        want.assign(size_t(N) * N, 0);
        next_epoch = c.cma_epoch * kBasePeriodNs;
    }
};

Rg::Rg(R4Global& g) : g_(g), c_(g.cfg.rg) {}
Rg::~Rg() = default;

bool Rg::busy() const {
    if (!wl_) return msgs_done_ < msgs_.size();
    return !wl_done();  // --- workload --- backlog and not-yet-arrived messages still count
}

bool Rg::wl_done() const {
    for (uint32_t s = 0; s < kGlobalCores; ++s)
        if (wl_at_[s] < wl_q_[s].size() || !cores_[s].backlog.empty()) return false;
    if (c_.lda() && !lda_->ev.empty()) return false;  // --- rg_lda --- a grant still in flight
    if (c_.lrf() && lrf_->held_now) return false;       // --- rg_lrf --- a reserved slot nobody has injected yet
    return msgs_done_ == msgs_.size();
}

bool Rg::win(double ns) const { return ns >= g_.warm_ns_ - 1e-6 && ns < g_.end_ns_ - 1e-6; }

void Rg::init() {
    const std::string& s = c_.scheme;
    if (s != "base" && s != "cma_local" && s != "rg_dst" && s != "rg_hier" && s != "rg_spec" && s != "rg_adapt" && s != "rg_lda" && s != "rg_lrf")
        throw std::runtime_error("--rg-scheme must be base|cma_local|rg_dst|rg_hier|rg_spec|rg_adapt|rg_lda|rg_lrf");
    if (c_.adapt != "both" && c_.adapt != "size" && c_.adapt != "hot") throw std::runtime_error("--rg-adapt must be both|size|hot");
    if (c_.lda()) {
        if (c_.lda_org != "central" && c_.lda_org != "reticle") throw std::runtime_error("--rg-lda-org must be central|reticle");
        if (c_.lda_pri != "fifo" && c_.lda_pri != "ldf") throw std::runtime_error("--rg-lda-pri must be fifo|ldf");
        if (c_.lda_route != "xy" && c_.lda_route != "adapt") throw std::runtime_error("--rg-lda-route must be xy|adapt");
        if (!c_.lda_q || !c_.lda_p || !c_.lda_wl || !c_.lda_ws) throw std::runtime_error("rg_lda windows and lda-q must be positive");
    }
    if (c_.lrf()) {
        if (c_.lrf_scope != "port" && c_.lrf_scope != "reticle") throw std::runtime_error("--rg-lrf-scope must be port|reticle");
        if (!c_.lrf_g) throw std::runtime_error("--rg-lrf-g must be positive");
        if (g_.cfg.traffic != "workload") throw std::runtime_error("rg_lrf needs --traffic workload");
    }
    if (c_.arb != "rr" && c_.arb != "age") throw std::runtime_error("--rg-arb must be rr|age");
    if (g_.batch_eff_ != 0) throw std::runtime_error("request-grant requires lockstep (--batch-ns 0)");
    if ((g_.cfg.traffic == "sched" && !g_.mixed_) || g_.cfg.traffic == "script") throw std::runtime_error("--rg-scheme needs open-loop traffic");
    if (g_.cfg.msg_flits == 0) throw std::runtime_error("msg-flits must be positive");
    // --- workload --- closed traffic: every message is delivered, none dropped. Grant chunk defaults to 32.
    wl_ = g_.cfg.traffic == "workload";
    if (c_.lda() && !wl_) throw std::runtime_error("rg_lda needs --traffic workload");
    if (wl_) {
        if (g_.cfg.wl_msgs == 0) throw std::runtime_error("--wl-msgs must be positive");
        if (g_.cfg.wl_arrival != "batch" && g_.cfg.wl_arrival != "poisson")
            throw std::runtime_error("--wl-arrival must be batch|poisson");
        if (g_.cfg.wl_arrival == "poisson" && g_.cfg.wl_rate <= 0) throw std::runtime_error("--wl-rate must be positive");
        Wl w = make_workload(g_.cfg);
        wl_last_arrive_ = w.last;
        wl_q_.resize(kGlobalCores);
        for (uint32_t s = 0; s < kGlobalCores; ++s)
            for (const auto& it : w.q[s]) wl_q_[s].push_back(it);
        wl_at_.assign(kGlobalCores, 0);
    }
    grant_ = c_.grant ? c_.grant : (wl_ ? 32 : std::min<uint32_t>(g_.cfg.msg_flits, 32));
    if (c_.rg() && c_.budget < grant_) throw std::runtime_error("--rg-budget must be >= --rg-grant");
    const uint32_t N = kGlobalCores, nl = static_cast<uint32_t>(g_.links_.size());
    cores_.assign(N, {});
    dest_.assign(N, {});
    inflight_dat_.assign(N, 0);
    acc_src_.assign(N, 0);
    off_src_.assign(N, 0);
    acc_dst_.assign(N, 0);
    to_hot_.assign(N, 0);
    for (auto& h : hold_) h.assign(nl, {});
    for (auto& r : rsv_) r.assign(nl, 0);
    req_out_.assign(nl, 0);
    phys_.assign(nl, 0);
    hot_ewma_.assign(N, 0.0);
    hot_.assign(N, 0);
    hot_vis_.assign(N, 0);
    out_idx_.assign(4, {});
    for (uint32_t li = 0; li < nl; ++li) {
        out_idx_[g_.links_[li]->tx->id()].push_back(li);
        g_.links_[li]->on_send = [this, li](const D2dItem& it) { on_send(li, it); };
    }
    if (c_.hier()) {
        if (g_.links_[0]->cfg.reserve) throw std::runtime_error("rg_hier replaces the harness reserve (it must be off)");
        // The txbuf guarantee is the atomic per-flit slot reservation (phys, see RgHierNotes); the pool is virtual.
        pool_ = c_.pool ? c_.pool : g_.cfg.d2d.txbuf;
        first_cap_ = c_.first ? c_.first : std::max(grant_, pool_ / 3);
        if (first_cap_ < grant_ || pool_ < first_cap_ + grant_)
            throw std::runtime_error("rg_hier pool too small for --rg-grant chunks");
    }
    if (c_.cma()) {
        cma_ = std::make_unique<Cma>();
        cma_->init(c_);
    }
    if (c_.lda()) {  // --- rg_lda --- window releases ride the link serializer, like the rg_hier pool
        lda_ = std::make_unique<Lda>();
        lda_->init(c_, g_);
        for (uint32_t li = 0; li < lda_->nlink; ++li) {
            g_.links_[li]->on_send = [this, li](const D2dItem& it) { on_send(li, it); };
            auto prev = g_.links_[li]->on_leave_ring;  // the harness gives the ring count back here; the window frees too
            g_.links_[li]->on_leave_ring = [this, li, prev](uint32_t txn, uint32_t ch) {
                if (prev) prev(txn, ch);
                const auto sd = side_.find(txn);
                if (sd == side_.end() || !c_.lda_wr) return;
                // tx_post runs before the next hop is injected, so stage is still the hop this flit is leaving.
                const bool second = g_.live_.at(txn).stage > 0;
                lda_ring_release(sd->second.lda_rings, 1, second ? 1 : 0, second ? 2 : 1, g_.now_ns(g_.links_[li]->tx->id()));
                ++lda_->leave_n;
            };
        }
    }
    if (c_.lrf()) {  // --- rg_lrf --- the arbiter grants the harness reserve; nothing else changes
        lrf_ = std::make_unique<Lrf>();
        lrf_->init(c_, g_);
    }
}

uint32_t Rg::new_req(uint32_t mid, uint32_t n, uint32_t kspec, bool atomic) {
    Req r;
    r.mid = mid; r.src = msgs_[mid].src; r.dst = msgs_[mid].dst; r.n = n; r.kspec = kspec; r.atomic = atomic;
    reqs_.push_back(r);
    return static_cast<uint32_t>(reqs_.size() - 1);
}

void Rg::add_pend(uint32_t rid) {
    Req& r = reqs_[rid];
    if (!r.arrived || r.in_pend || r.granted >= r.total()) return;
    r.in_pend = true;
    dest_[r.dst].pend.push_back(rid);
}

int Rg::inject(uint32_t ri, uint32_t lc, uint32_t ch, uint32_t dst, const Flit& fi, double now, bool held) {
    const uint32_t g = ri * kCores + lc;
    R4Global::Live l;
    if (c_.lda()) l.route_xy = fi.route_xy;  // --- rg_lda --- the route the chunk was granted on, not the message's last one
    g_.plan(g, dst, l);
    l.ch = static_cast<uint8_t>(ch);
    const uint32_t txn = (g << 24) | (g_.cores_[g].seq & 0xFFFFFF);
    l.txn = txn;
    l.t_offer = l.t_inj = now;
    if (l.nh) {
        if (!held && !g_.reserve(ri, l.wp[0], l.nh > 1 ? l.wp[1] : 0, l.nh, ch)) return 1;  // --- rg_lrf --- a grant already holds the slot
    } else if (!g_.reserve_local(ri, g, dst, ch)) return 1;  // --- workload --- nh=0 flit shares the ring cap
    const bool phys = c_.hier() && c_.phys && ch == 3 && l.nh;
    if (phys && !phys_take(ri, l.nh, l.wp[0], l.wp[1])) {
        if (l.nh) g_.unreserve(ri, l.wp[0], l.nh > 1 ? l.wp[1] : 0, l.nh, ch);
        return 1;
    }
    if (!g_.rets_[ri]->core_send(lc, ch, g_.target(l, 0), txn, ch == 3 ? 1 : 0)) {
        if (l.nh && !held) g_.unreserve(ri, l.wp[0], l.nh > 1 ? l.wp[1] : 0, l.nh, ch);  // --- rg_lrf --- a failed send keeps the grant
        else if (!l.nh) g_.unreserve_local(ri, g, dst, ch);
        if (phys) phys_give(ri, l.nh, l.wp[0], l.wp[1]);
        return 2;
    }
    ++g_.cores_[g].seq;
    if (g_.live_.empty()) g_.last_progress_ns_ = now;
    g_.live_.emplace(txn, l);
    ++g_.injected_;
    const auto placed = side_.emplace(txn, fi);
    if (!placed.second) throw std::logic_error("rg: two flits share a txn");
    const uint32_t k = static_cast<uint32_t>(fi.kind);
    ++inj_all_[k];
    if (win(now)) ++inj_[k];
    Msg& m = msgs_[fi.mid];
    if (m.t_start < 0) m.t_start = now;
    return 0;
}

// --- request-grant --- atomic txbuf slot reservation along the whole route (see RgHierNotes).
bool Rg::phys_take(uint32_t ri, uint32_t nh, uint32_t wp0, uint32_t wp1) {
    // Slot count per link is bounded by txbuf; in addition (same rule as D2dLink::try_reserve) at most ring_cap
    // reserved flits per link may not yet be in its txbuf. Those circulate in a bufferless ring; if they could
    // fill it, neither they nor rx-injected flits of the neighbour could move (ring-fill deadlock). With the
    // bound a ring always has free slots for ejection at the D2D node, rx injection and through traffic, so the
    // reserved flits drain into the txbuf (their slot is guaranteed) and the txbuf drains by serialization
    // (credit return depends only on the peer's rx path, which has the same guarantee). For the second hop
    // flits still crossing the first link also count as not in the txbuf (conservative).
    const uint32_t li0 = static_cast<uint32_t>(g_.link_of_[ri][wp0 - kD2dPortBase]);
    const uint32_t cap = g_.cfg.d2d.txbuf;
    auto ok = [&](uint32_t li) {
        const D2dLink& L = *g_.links_[li];
        return phys_[li] < cap && phys_[li] - std::min(phys_[li], L.txbuf_size(2)) < L.ring_cap(2);
    };
    if (!ok(li0)) return false;
    uint32_t li1 = 0;
    if (nh > 1) {
        const uint32_t rn = g_.links_[li0]->rx->id();
        li1 = static_cast<uint32_t>(g_.link_of_[rn][wp1 - kD2dPortBase]);
        if (!ok(li1)) return false;
        ++phys_[li1];
    }
    ++phys_[li0];
    return true;
}

void Rg::phys_give(uint32_t ri, uint32_t nh, uint32_t wp0, uint32_t wp1) {
    const uint32_t li0 = static_cast<uint32_t>(g_.link_of_[ri][wp0 - kD2dPortBase]);
    --phys_[li0];
    if (nh > 1) --phys_[static_cast<uint32_t>(g_.link_of_[g_.links_[li0]->rx->id()][wp1 - kD2dPortBase])];
}

void Rg::start_msg(uint32_t g, uint32_t dst, double now, uint32_t nflits) {
    Msg m;
    m.src = g; m.dst = dst; m.n = m.left = nflits ? nflits : g_.cfg.msg_flits; m.t_offer = now;
    m.t_arrive = now;
    R4Global::Live l;
    g_.plan(g, dst, l);
    m.nh = l.nh;
    if (l.nh) m.hop = static_cast<int16_t>(g_.link_of_[g / kCores][l.wp[0] - kD2dPortBase]);  // --- rg_lrf ---
    m.use_rg = c_.rg();
    if (c_.lda()) m.use_rg = false;  // --- rg_lda --- DAT is injected directly; the grant only decides when
    if (c_.lrf()) m.use_rg = false;  // --- rg_lrf --- same injection as base; the grant only holds the reserve
    if (c_.adaptive()) {
        const bool big = m.n >= c_.min_flits, hot = hot_vis_[dst] != 0;
        m.use_rg = c_.adapt == "both" ? (big && hot) : c_.adapt == "size" ? big : hot;
    }
    const uint32_t mid = static_cast<uint32_t>(msgs_.size());
    msgs_.push_back(m);
    cores_[g].act.push_back(mid);
    ++off_src_[g];
    if (g_.ttraffic_ == "hotspot" && dst == g_.cfg.hotspot_dst) to_hot_[g] = 1;
    if (c_.lda() || !m.use_rg) {  // --- rg_lda --- --- rg_lrf --- no REQ flit
        if (c_.adaptive()) ++direct_msgs_;
        return;
    }
    if (c_.adaptive()) ++rg_msgs_;
    const bool chunked = c_.hier() && l.nh > 0;
    const uint32_t n0 = chunked ? std::min(grant_, m.n) : m.n;
    const uint32_t ks = c_.spec() ? std::min(c_.spec_k, m.n) : 0;
    const uint32_t rid = new_req(mid, n0, ks, chunked);
    msgs_[mid].rids.push_back(rid);
    msgs_[mid].covered = n0;
    cores_[g].ctrl.push_back({0, dst, Flit{Kind::Req, rid, mid, n0, false, false}, now});
}

void Rg::core_step(uint32_t ri, uint32_t lc, double now) {
    const uint32_t g = ri * kCores + lc;
    auto& c = g_.cores_[g];
    CoreRg& cr = cores_[g];
    if (wl_) {  // --- workload --- a message enters the backlog at t_arrive and moves to act while act is under --rg-open
        auto& q = wl_q_[g];
        while (wl_at_[g] < q.size() && q[wl_at_[g]].t <= now + 1e-9) {
            cr.backlog.push_back(static_cast<uint32_t>(wl_at_[g]));
            ++wl_at_[g];
        }
        if (!c_.lda() && !c_.lrf()) {  // --- rg_lda --- --- rg_lrf --- the backlog itself is the source; `open` never gates it
            while (!cr.backlog.empty() && cr.act.size() < c_.open) {
                const WlMsg& w = q[cr.backlog.front()];
                cr.backlog.pop_front();
                start_msg(g, w.dst, now, w.n);
                msgs_.back().t_arrive = w.t;
            }
        }
    } else if (now < g_.end_ns_ && g_.rnd(c, g_.cfg.inject_prob / g_.cfg.msg_flits)) {
        if (win(now)) offered_msgs_win_++;
        if (cr.act.size() < c_.open) start_msg(g, g_.pick_dst(g), now);
        else if (win(now)) ++dropped_win_;
    }
    if (g_.exec_ && g_.exec_->injected_now(g)) return;  // --- mixed mode --- a collective flit already used this core's slot
    bool sent = false;
    if (!cr.ctrl.empty() && cr.ctrl.front().ready <= now + 1e-6) {
        const Ctrl x = cr.ctrl.front();
        const int rc = inject(ri, lc, x.ch, x.dst, x.f, now);
        if (rc == 0) {
            cr.ctrl.pop_front();
            sent = true;
            if (x.f.kind == Kind::Req) reqs_[x.f.rid].t_req = now;
        } else if (win(now)) {
            ++(rc == 1 ? rsv_fail_ : inj_fail_);
        }
    }
    if (!sent) send_dat(ri, lc, now);
}

bool Rg::send_dat(uint32_t ri, uint32_t lc, double now) {
    const uint32_t g = ri * kCores + lc;
    CoreRg& cr = cores_[g];
    if (c_.lda()) {  // --- rg_lda --- oldest grant first; a failed injection retries next cycle, like base
        auto& ord = lda_->order[g];
        for (size_t k = 0; k + 4 < ord.size(); k += 5) {
            const uint32_t mid = ord[k], left = ord[k + 1];
            if (!left) continue;
            Flit f;
            f.kind = Kind::Dat;
            f.mid = mid;
            f.lda_hops = static_cast<uint8_t>(ord[k + 2]);
            f.route_xy = static_cast<uint8_t>(ord[k + 3]);
            f.lda_rings = ord[k + 4];
            const int rc = inject(ri, lc, 3, msgs_[mid].dst, f, now);
            if (rc) {
                if (win(now)) ++(rc == 1 ? rsv_fail_ : inj_fail_);
                if (rc == 1) continue;  // no slot on this route: a later grant may still fit
                return false;
            }
            ++inflight_dat_[msgs_[mid].dst];
            ++lda_->iflits;
            if (c_.lda_wr && !lda_->central)  // source ring now; the destination ingress ring is charged when the flit arrives
                lda_ring_charge(f.lda_rings, 1, (ord[k + 2] & 1) ? 0 : 2, (ord[k + 2] & 1) ? 1 : 4);
            if (--ord[k + 1] == 0) ord.erase(ord.begin() + static_cast<long>(k), ord.begin() + static_cast<long>(k) + 5);
            return true;
        }
        return false;
    }
    if (c_.lrf()) {  // --- rg_lrf --- spend the usable grant on the link this core still has the most work for
        Lrf& F = *lrf_;
        int best = -1;
        uint32_t best_rem = 0, best_mid = ~0u;
        int best_back = -1;  // backlog index, when the winning grant has no active message yet
        auto hop_of = [&](uint32_t dst) {
            R4Global::Live pl;
            g_.plan(g, dst, pl);
            return pl.nh ? g_.link_of_[ri][pl.wp[0] - kD2dPortBase] : -1;
        };
        for (size_t i = 0; i < F.held[g].size(); ++i) {
            const Lrf::Grant& gr = F.held[g][i];
            if (gr.usable > F.cyc) continue;
            const uint32_t rem = F.cur[size_t(g) * F.nlink + gr.link];
            if (!rem || rem <= best_rem) continue;  // equal remaining keeps the older grant
            uint32_t mid = ~0u;
            int back = -1;
            for (uint32_t id : cr.act)  // oldest active message whose first hop is this link
                if (msgs_[id].left && msgs_[id].hop == static_cast<int16_t>(gr.link)) { mid = id; break; }
            if (mid == ~0u)
                for (size_t b = 0; b < cr.backlog.size(); ++b)
                    if (hop_of(wl_q_[g][cr.backlog[b]].dst) == static_cast<int>(gr.link)) { back = static_cast<int>(b); break; }
            if (mid == ~0u && back < 0) continue;
            best = static_cast<int>(i);
            best_rem = rem;
            best_mid = mid;
            best_back = back;
        }
        if (best >= 0 && best_mid == ~0u) {  // the grant admits the oldest backlog message for its link
            const WlMsg& w = wl_q_[g][cr.backlog[best_back]];
            cr.backlog.erase(cr.backlog.begin() + best_back);
            start_msg(g, w.dst, now, w.n);
            msgs_.back().t_arrive = w.t;
            best_mid = static_cast<uint32_t>(msgs_.size() - 1);
        }
        if (best >= 0) {
            const uint32_t li = F.held[g][best].link;
            Flit f;
            f.kind = Kind::Dat;
            f.mid = best_mid;
            const int rc = inject(ri, lc, 3, msgs_[best_mid].dst, f, now, true);
            if (rc) { if (win(now)) ++inj_fail_; return false; }  // slot stays reserved; retry next cycle
            F.held[g].erase(F.held[g].begin() + best);
            --F.held_now;
            --F.cur[size_t(g) * F.nlink + li];
            ++inflight_dat_[msgs_[best_mid].dst];
            if (--msgs_[best_mid].left == 0) cr.act.erase(std::find(cr.act.begin(), cr.act.end(), best_mid));
            return true;
        }
        // No usable grant: a local message still goes, exactly as base. A cross message waits for its grant.
        for (auto it = cr.backlog.begin(); it != cr.backlog.end(); ++it) {
            const WlMsg& w = wl_q_[g][*it];
            R4Global::Live pl;
            g_.plan(g, w.dst, pl);
            if (pl.nh) continue;
            cr.backlog.erase(it);
            start_msg(g, w.dst, now, w.n);
            msgs_.back().t_arrive = w.t;
            break;
        }
        for (size_t k = 0; k < cr.act.size(); ++k) {
            const Msg& m = msgs_[cr.act[k]];
            if (!m.left || m.nh) continue;
            Flit f;
            f.kind = Kind::Dat;
            f.mid = cr.act[k];
            const int rc = inject(ri, lc, 3, m.dst, f, now);
            if (rc) { if (win(now)) ++(rc == 1 ? rsv_fail_ : inj_fail_); return false; }
            ++inflight_dat_[m.dst];
            if (--msgs_[f.mid].left == 0) cr.act.erase(cr.act.begin() + static_cast<long>(k));
            return true;
        }
        return false;
    }
    for (size_t k = 0; k < cr.act.size(); ++k) {
        const uint32_t mid = cr.act[k];
        const Msg& m = msgs_[mid];
        Flit f;
        f.kind = Kind::Dat;
        f.mid = mid;
        uint32_t rid = ~0u;
        if (!m.use_rg) {
            if (m.left == 0) continue;
            if (c_.cma() && !cma_ok(g, m.dst, f.credit)) continue;
        } else {
            for (uint32_t id : m.rids) {
                const Req& r = reqs_[id];
                if (r.t_req < 0) continue;  // REQ not yet on the ring: DAT must not overtake it
                if (r.spec_sent < r.kspec) { f.spec = true; rid = id; break; }
                if (r.sent_g < r.gd) { rid = id; break; }
            }
            if (rid == ~0u) continue;
            f.rid = rid;
            f.pooled = c_.hier() && m.nh > 0;
        }
        const int rc = inject(ri, lc, 3, m.dst, f, now);
        if (rc) {
            if (win(now)) ++(rc == 1 ? rsv_fail_ : inj_fail_);
            if (rc == 1) continue;  // no txbuf slot on this message's route: another message may still go
            return false;
        }
        ++inflight_dat_[m.dst];
        if (m.use_rg) {
            Req& r = reqs_[rid];
            if (f.spec) { ++r.spec_sent; if (win(now)) ++spec_sent_; }
            else ++r.sent_g;
        } else {
            if (c_.cma()) cma_commit(g, m.dst);
            if (--msgs_[mid].left == 0) cr.act.erase(cr.act.begin() + static_cast<long>(k));
        }
        return true;
    }
    return false;
}

// Destination arbiter of core d: one GRANT per cycle.
void Rg::dest_arb(uint32_t d, double now) {
    Dest& D = dest_[d];
    const int64_t avail = static_cast<int64_t>(c_.budget) - D.out;
    int pick = -1;
    for (size_t i = 0; i < D.pend.size();) {
        Req& r = reqs_[D.pend[i]];
        const int64_t want = static_cast<int64_t>(r.total()) - r.granted;
        if (want <= 0) {
            r.in_pend = false;
            D.pend.erase(D.pend.begin() + static_cast<long>(i));
            continue;
        }
        // message-granular grant: the whole chunk (<= G flits) or nothing, so a message costs one REQ and one GRANT
        if (r.ready <= now + 1e-6 && avail >= std::min<int64_t>(want, grant_)) { pick = static_cast<int>(i); break; }
        ++i;
    }
    if (pick < 0) return;
    const uint32_t rid = D.pend[pick];
    Req& r = reqs_[rid];
    const int64_t want = static_cast<int64_t>(r.total()) - r.granted;
    const uint32_t gs = static_cast<uint32_t>(std::min<int64_t>(grant_, want));
    r.granted += gs;
    D.out += gs;
    D.max_out = std::max(D.max_out, D.out);
    if (D.out > static_cast<int64_t>(c_.budget)) ++budget_viol_;
    ++grants_;
    cores_[d].ctrl.push_back({1, r.src, Flit{Kind::Grant, rid, r.mid, gs, false, false}, now});
    if (r.granted >= r.total()) {
        r.in_pend = false;
        D.pend.erase(D.pend.begin() + pick);
    } else if (c_.arb == "rr") {
        D.pend.erase(D.pend.begin() + pick);
        D.pend.push_back(rid);
    }
}

void Rg::pre_cycle(uint32_t ri, const uint32_t* ord) {
    const double now = g_.now_ns(ri);
    const double per = g_.rets_[ri]->cfg().period_ns;
    if (!ej_snap_[ri] && win(now)) { ej_snap_[ri] = true; ej0_[ri] = g_.rets_[ri]->eject_fail(); }
    if (cma_ && ri == 0) cma_step(now);
    if (c_.lda()) lda_step(ri, now);  // --- rg_lda --- reticle 0 grants first, then every core of ri requests, then DAT
    if (c_.lrf()) lrf_arbitrate(ri);  // --- rg_lrf --- reserve the winners before any core of this reticle injects
    if (c_.adaptive() && ri == 0) adapt_step(now);
    if (c_.hier()) {
        for (uint32_t li : out_idx_[ri]) {
            D2dLink& L = *g_.links_[li];
            for (uint32_t cls = 0; cls < 2; ++cls) {
                auto& hq = hold_[cls][li];
                if (hq.empty()) continue;
                const Hold& h = hq.front();
                if (h.ready > now + 1e-6) continue;
                const uint32_t cap = cls == 0 ? pool_ - first_cap_ : first_cap_;
                if (rsv_[cls][li] + h.n > cap || req_out_[li] >= g_.cfg.d2d.txbuf) continue;
                ++req_out_[li];
                rsv_[cls][li] += h.n;
                rsv_max_ = std::max<uint64_t>(rsv_max_, rsv_[cls][li]);
                L.tx->d2d_rx(L.txport).push_back(h.f);
                pass_.insert(h.f.txn);
                if (win(now)) ++egress_grants_;
                hq.pop_front();
            }
        }
    }
    for (uint32_t k = 0; k < kCores; ++k) {  // --- core order --- null keeps the fixed 0..47 scan
        const uint32_t lc = ord ? ord[k] : k;
        const uint32_t g = ri * kCores + lc;
        if (c_.rg() && !dest_[g].pend.empty()) dest_arb(g, now);
        core_step(ri, lc, now);
    }
}

// Egress arbiters: REQ flits ejected at a D2D node are taken off the node queue into the arbiter request table
// (unbounded here, hold_max reports the size needed) and the node credit is returned at once. Req flits circulating
// on the bufferless ring waiting for node credit would otherwise fill the Req ring and starve the REQs that release
// reservations. Released REQs are limited to the txbuf (req_out_) so the Req txbuf cannot overflow.
void Rg::post_cycle(uint32_t ri) {
    if (!c_.hier()) return;
    const double now = g_.now_ns(ri);
    const double per = g_.rets_[ri]->cfg().period_ns;
    for (uint32_t li : out_idx_[ri]) {
        D2dLink& L = *g_.links_[li];
        auto& q = L.tx->d2d_rx(L.txport);
        for (auto it = q.begin(); it != q.end();) {
            if (it->channel != 0) { ++it; continue; }
            auto p = pass_.find(it->txn);
            if (p != pass_.end()) { pass_.erase(p); ++it; continue; }
            const R4Global::Live& l = g_.live_.at(it->txn);
            const uint32_t cls = (l.stage + 1u == l.nh) ? 0 : 1;
            hold_[cls][li].push_back({*it, now + c_.arb_lat * per, reqs_[side_.at(it->txn).rid].n});
            hold_max_ = std::max<uint64_t>(hold_max_, hold_[0][li].size() + hold_[1][li].size());
            it = q.erase(it);
            L.tx->add_d2d_credit(L.txport, 0, 1);  // the arbiter request table absorbs the REQ: the ring never backs up
        }
    }
}

void Rg::on_send(uint32_t li, const D2dItem& it) {
    if (c_.lda()) {  // --- rg_lda --- a window frees when its flit is serialized, and only the hop the grant paid for.
        if (it.channel != 3) return;  // The second hop is windowed in the central org only.
        const auto sd = side_.find(it.txn);
        if (sd == side_.end()) return;
        const R4Global::Live& lv = g_.live_.at(it.txn);
        const bool second = lv.stage > 0;
        if (second ? !(sd->second.lda_hops & 2) : !(sd->second.lda_hops & 1)) return;
        lda_release(li, 1, g_.now_ns(g_.links_[li]->tx->id()));
        return;
    }
    if (!c_.hier() || it.channel != 3) return;
    if (c_.phys) {
        if (phys_[li] == 0) throw std::logic_error("rg: Dat flit serialized without reserved txbuf slot");
        --phys_[li];
    }
    auto sd = side_.find(it.txn);
    if (sd == side_.end() || !sd->second.pooled) return;
    const R4Global::Live& l = g_.live_.at(it.txn);
    const uint32_t cls = (l.stage + 1u == l.nh) ? 0 : 1;
    if (rsv_[cls][li] == 0) throw std::logic_error("rg_hier: Dat flit serialized without reserved slot");
    --rsv_[cls][li];
}

void Rg::on_rx(uint32_t ri, uint32_t core, uint32_t txn, double now) {
    auto it = side_.find(txn);
    if (it == side_.end()) throw std::logic_error("rg: untagged flit delivered");
    const Flit f = it->second;
    side_.erase(it);
    const uint32_t g = ri * kCores + core;
    mixh(hash_, txn);
    mixh(hash_, static_cast<uint64_t>(ps(now)));
    if (f.kind == Kind::Req) {
        Req& r = reqs_[f.rid];
        r.arrived = true;
        r.ready = now + c_.arb_lat * g_.rets_[ri]->cfg().period_ns;
        add_pend(f.rid);
        return;
    }
    if (f.kind == Kind::Grant) {
        Req& r = reqs_[f.rid];
        r.gd += f.n;
        if (!r.waited) {
            r.waited = true;
            if (win(now)) wait_.push_back(now - r.t_req);
            if (r.atomic) {  // issue the next chunk REQ
                const uint32_t mid = r.mid, src = r.src, dst = r.dst;
                const uint32_t cov = msgs_[mid].covered;
                if (cov < msgs_[mid].n) {
                    const uint32_t n1 = std::min(grant_, msgs_[mid].n - cov);
                    const uint32_t rid2 = new_req(mid, n1, 0, true);
                    msgs_[mid].rids.push_back(rid2);
                    msgs_[mid].covered += n1;
                    cores_[src].ctrl.push_back({0, dst, Flit{Kind::Req, rid2, mid, n1, false, false}, now});
                }
            }
        }
        return;
    }
    // DAT
    Msg& m = msgs_[f.mid];
    --inflight_dat_[g];
    if (c_.lda()) {  // --- rg_lda --- the sink budget frees on delivery, after the grant latency back to its arbiter
        Lda& L = *lda_;
        const uint32_t a = L.central ? 0 : g / kCores;
        const double back = (L.central ? c_.lda_lat_c : (m.nh ? c_.lda_lat_x : c_.lda_lat_l)) * kBasePeriodNs;
        L.ev.insert({now + back, {4, a, g, 1, 0, ~0u, 2, false}});
        lda_ring_release(f.lda_rings, 1, 2, 4, now);  // the local rings, or the destination ingress ring
        if (m.nh) {
            ++L.ingress_free;
            ++L.cross_del;
            const uint32_t b = (f.lda_rings >> 16) & 0xff;
            if (b != 0xff) {
                ++L.cross_b2;
                const uint32_t ri2 = b >> 4, ring = b & 0xf;
                const uint32_t a = L.central ? 0 : ri2;
                const uint32_t slot = L.central ? ri2 * kD2dPorts + ring : ring;
                ++L.irel[a * 4 * kD2dPorts + slot];
            }
        }
    }
    if (cma_) {
        if (f.credit) ++cma_->ret_cred[g];
        else if (cma_->hot[g]) ++cma_->ret_unc[g];
    }
    bool accepted = true;
    if (m.use_rg) {
        Req& r = reqs_[f.rid];
        Dest& D = dest_[g];
        if (f.spec) {
            if (D.out + 1 <= static_cast<int64_t>(c_.budget)) ++r.spec_ok;
            else {
                ++r.spec_ref;
                ++spec_ref_all_;
                accepted = false;
                if (win(now)) ++spec_refused_;
                add_pend(f.rid);
            }
        } else {
            --D.out;
            if (D.out < 0) ++budget_viol_;
            if (++r.got > r.granted) ++dat_over_;
        }
    }
    if (!accepted) return;
    ++acc_all_;
    if (wl_) {  // --- tail --- one row per delivered flit; not mixed into the hash
        del_src_.push_back(m.src);
        del_dst_.push_back(g);
        del_nh_.push_back(m.nh);
        del_t_.push_back(now);
    }
    if (win(now)) {
        ++acc_win_;
        ++acc_src_[m.src];
        ++acc_dst_[g];
    }
    if (++m.delivered == m.n) {
        m.t_done = now;
        ++msgs_done_;
        mixh(hash_, f.mid);
        if (m.use_rg) {
            auto& a = cores_[m.src].act;
            a.erase(std::find(a.begin(), a.end(), f.mid));
        }
    }
}

// --- rg_adapt --- hot-sink detection (global, one evaluation per base cycle) with delayed visibility at the sources.
void Rg::adapt_step(double now) {
    const double thr = c_.hot_thr;
    for (uint32_t d = 0; d < kGlobalCores; ++d) {
        hot_ewma_[d] += (static_cast<double>(inflight_dat_[d]) - hot_ewma_[d]) * (1.0 / 16.0);
        if (!hot_[d] && hot_ewma_[d] > thr) {
            hot_[d] = 1;
            ++hot_flags_;
            hot_ev_.insert({now + c_.hot_lat * kBasePeriodNs, {d, 1}});
        } else if (hot_[d] && hot_ewma_[d] < thr * 0.5) {
            hot_[d] = 0;
            hot_ev_.insert({now + c_.hot_lat * kBasePeriodNs, {d, 0}});
        }
    }
    while (!hot_ev_.empty() && hot_ev_.begin()->first <= now + 1e-6) {
        hot_vis_[hot_ev_.begin()->second.first] = hot_ev_.begin()->second.second;
        hot_ev_.erase(hot_ev_.begin());
    }
}

// --- cma_local ---
bool Rg::cma_ok(uint32_t s, uint32_t d, bool& credit) {
    credit = false;
    const uint32_t rs = s / kCores;
    if (!cma_->hot_src[rs * kGlobalCores + d]) return true;
    uint16_t& t = cma_->token[size_t(s) * kGlobalCores + d];
    cma_->want[size_t(s) * kGlobalCores + d] = 1;
    if (t == 0) {
        if (win(g_.now_ns(rs))) ++token_blocked_;
        return false;
    }
    credit = true;
    return true;
}

void Rg::cma_commit(uint32_t s, uint32_t d) {
    uint16_t& t = cma_->token[size_t(s) * kGlobalCores + d];
    if (cma_->hot_src[(s / kCores) * kGlobalCores + d] && t > 0) {
        --t;
        cma_->want[size_t(s) * kGlobalCores + d] = 1;
    }
}

void Rg::cma_step(double now) {
    Cma& C = *cma_;
    for (uint32_t d = 0; d < kGlobalCores; ++d)
        if (inflight_dat_[d] > static_cast<int64_t>(c_.cma_inflight)) ++C.refuse_cnt[d];
    while (C.next_epoch <= now + 1e-6) {
        cma_epoch(C.next_epoch);
        C.next_epoch += c_.cma_epoch * kBasePeriodNs;
    }
    while (!C.reports.empty() && C.reports.front().arrive <= now + 1e-6) {
        cma_process(C.reports.front().arrive);
        C.reports.pop_front();
    }
    while (!C.ev.empty() && C.ev.begin()->first <= now + 1e-6) {
        const Cma::Ev e = C.ev.begin()->second;
        C.ev.erase(C.ev.begin());
        const uint32_t N = kGlobalCores;
        if (e.type == 0) {
            uint16_t& t = C.token[size_t(e.a) * N + e.b];
            C.expired[e.b] += t;
            t = static_cast<uint16_t>(std::min<uint32_t>(255, e.n));
        } else {
            C.hot_src[e.a * N + e.b] = static_cast<uint8_t>(e.n);
            if (!e.n)
                for (uint32_t s = e.a * kCores; s < (e.a + 1) * kCores; ++s) {
                    uint16_t& t = C.token[size_t(s) * N + e.b];
                    C.expired[e.b] += t;
                    C.expired_total += t;
                    t = 0;
                }
        }
    }
}

// Every sink reports to the arbiter of its reticle at the epoch boundary; the report arrives lat cycles later.
void Rg::cma_epoch(double t) {
    Cma& C = *cma_;
    const uint32_t N = kGlobalCores;
    for (uint32_t rd = 0; rd < 4; ++rd) {
        Cma::Report r;
        r.arrive = t + c_.cma_lat * kBasePeriodNs;
        r.rd = rd;
        r.ret_cred.resize(kCores); r.ret_unc.resize(kCores); r.expired.resize(kCores);
        r.refuse.resize(kCores); r.backlog.resize(kCores);
        r.want.assign(size_t(N) * kCores, 0);
        for (uint32_t i = 0; i < kCores; ++i) {
            const uint32_t d = rd * kCores + i;
            r.ret_cred[i] = C.ret_cred[d]; r.ret_unc[i] = C.ret_unc[d]; r.expired[i] = C.expired[d];
            r.refuse[i] = C.refuse_cnt[d];
            r.backlog[i] = static_cast<uint32_t>(std::max<int64_t>(0, inflight_dat_[d]));
            C.ret_cred[d] = C.ret_unc[d] = C.expired[d] = C.refuse_cnt[d] = 0;
            for (uint32_t s = 0; s < N; ++s) {
                uint8_t& w = C.want[size_t(s) * N + d];
                r.want[size_t(s) * kCores + i] = w;
                w = 0;
            }
        }
        C.reports.push_back(std::move(r));
    }
    // Sources with a queued message for a sink (blocked or not) keep their want bit alive.
    for (uint32_t s = 0; s < N; ++s)
        for (uint32_t mid : cores_[s].act)
            if (msgs_[mid].left > 0) C.want[size_t(s) * N + msgs_[mid].dst] = 1;
}

void Rg::cma_process(double arrive) {
    Cma& C = *cma_;
    const Cma::Report& r = C.reports.front();
    const uint32_t N = kGlobalCores, rd = r.rd;
    uint32_t nhot = 0;
    for (uint32_t i = 0; i < kCores; ++i) nhot += C.hot[rd * kCores + i];
    auto delay = [&](uint32_t sr) { return (sr == rd ? c_.cma_lat : c_.cma_xlat) * kBasePeriodNs; };
    auto flag = [&](uint32_t d, uint32_t v) {
        for (uint32_t sr = 0; sr < 4; ++sr) C.ev.insert({arrive + delay(sr), {1, sr, d, v}});
    };
    for (uint32_t i = 0; i < kCores; ++i) {
        const uint32_t d = rd * kCores + i;
        C.outstanding[d] -= r.ret_cred[i] + r.expired[i];
        const int64_t u = std::min<int64_t>(C.uncredited[d], r.ret_unc[i]);
        C.outstanding[d] -= u;
        C.uncredited[d] -= u;
        if (C.outstanding[d] < 0) C.outstanding[d] = 0;
        C.last_refuse[d] = r.refuse[i];
        C.window[d].push_back(r.refuse[i]);
        C.refuse_sum[d] += r.refuse[i];
        if (C.window[d].size() > c_.cma_onset) {
            C.refuse_sum[d] -= C.window[d].front();
            C.window[d].pop_front();
        }
        const bool trig = C.window[d].size() == c_.cma_onset && C.refuse_sum[d] >= c_.cma_onset * C.refuse_thresh;
        if (trig && !C.hot[d] && nhot < c_.cma_k) {
            C.hot[d] = 1;
            ++nhot;
            C.calm[d] = 0;
            ++C.onsets;
            C.cap[d] = c_.cma_credits;
            C.exhausted[d] = 0;
            C.outstanding[d] = C.uncredited[d] = r.backlog[i];
            flag(d, 1);
        } else if (C.hot[d] && r.backlog[i] <= c_.cma_toff && r.refuse[i] < C.refuse_thresh / 2) {
            if (++C.calm[d] >= c_.cma_release) {
                C.hot[d] = 0;
                C.outstanding[d] = C.uncredited[d] = 0;
                flag(d, 0);
            }
        } else {
            C.calm[d] = 0;
        }
    }
    for (uint32_t i = 0; i < kCores; ++i) {
        const uint32_t d = rd * kCores + i;
        if (!C.hot[d]) continue;
        ++C.hot_epochs;
        if (C.last_refuse[d] > C.aimd_hi) C.cap[d] = std::max(c_.cma_cmin, C.cap[d] - C.cap[d] / 8);
        else if (C.last_refuse[d] <= C.aimd_lo && C.exhausted[d]) C.cap[d] = std::min(c_.cma_cmax, C.cap[d] + c_.cma_cinc);
        int64_t left = static_cast<int64_t>(C.cap[d]) - C.outstanding[d];
        C.exhausted[d] = 1;
        if (left <= 0) continue;
        std::vector<uint32_t> ws;
        for (uint32_t s = 0; s < N; ++s)
            if (s != d && r.want[size_t(s) * kCores + i]) ws.push_back(s);
        if (ws.empty()) continue;
        std::vector<uint32_t> give(ws.size(), 0);
        const size_t start = C.rr[d] % ws.size();
        bool progress = true;
        for (size_t k = 0; left > 0 && progress; ) {
            progress = false;
            for (size_t j = 0; j < ws.size() && left > 0; ++j) {
                uint32_t& gv = give[(start + j) % ws.size()];
                if (gv < c_.cma_gmax) { ++gv; --left; progress = true; }
            }
            (void)k;
        }
        C.rr[d] = static_cast<uint32_t>((start + 1) % ws.size());
        for (size_t j = 0; j < ws.size(); ++j) {
            if (!give[j]) continue;
            C.ev.insert({arrive + delay(ws[j] / kCores), {0, ws[j], d, give[j]}});
            C.outstanding[d] += give[j];
            C.grants_total += give[j];
        }
        C.exhausted[d] = left == 0;
    }
}

// --- rg_lrf --- one pass per reticle, before its cores inject. The delayed view is the snapshot lrf_lat cycles back.
void Rg::lrf_arbitrate(uint32_t ri) {
    Lrf& F = *lrf_;
    const int64_t now = F.cyc;
    // Return grants nobody injected, then rebuild the remaining-work view from the whole arrived backlog.
    for (uint32_t lc = 0; lc < kCores; ++lc) {
        const uint32_t g = ri * kCores + lc;
        auto& hq = F.held[g];
        for (uint32_t li = 0; li < F.nlink; ++li) F.cur[size_t(g) * F.nlink + li] = 0;
        auto add = [&](int16_t hop, uint32_t left) { if (hop >= 0) F.cur[size_t(g) * F.nlink + hop] += left; };
        for (uint32_t id : cores_[g].act) add(msgs_[id].hop, msgs_[id].left);
        for (uint32_t bi : cores_[g].backlog) {  // not yet admitted, but already arrived
            const WlMsg& w = wl_q_[g][bi];
            R4Global::Live pl;
            g_.plan(g, w.dst, pl);
            add(pl.nh ? static_cast<int16_t>(g_.link_of_[ri][pl.wp[0] - kD2dPortBase]) : int16_t{-1}, w.n);
        }
        // A grant whose link has nothing left to send is returned at once. Waiting out the 64 cycles would keep the
        // slot reserved, and with it the ring count, after the work it was granted for is gone.
        for (auto it = hq.begin(); it != hq.end();) {
            if (it->expire > now && F.cur[size_t(g) * F.nlink + it->link]) { ++it; continue; }
            const D2dLink& L = *g_.links_[it->link];
            g_.unreserve(L.tx->id(), L.txport, 3);
            --F.held_now;
            ++F.returns;
            it = hq.erase(it);
        }
    }
    // A core is a requester of a link while it still has unsent flits for it and holds no unused grant for it.
    auto holds = [&](uint32_t g, uint32_t li) {
        for (const Lrf::Grant& gr : F.held[g]) if (gr.link == li) return true;
        return false;
    };
    std::vector<int> named(kCores, -1);  // reticle scope: the one link each core asks for this cycle
    if (c_.lrf_scope == "reticle") {
        for (uint32_t lc = 0; lc < kCores; ++lc) {
            const uint32_t g = ri * kCores + lc;
            uint32_t maxrem = 0;
            for (uint32_t li : out_idx_[ri]) maxrem = std::max(maxrem, F.seen(g, li));
            int pick = -1;
            uint32_t best = 0;
            for (uint32_t li : out_idx_[ri]) {
                if (holds(g, li) || !F.cur[size_t(g) * F.nlink + li]) continue;
                const uint32_t rem = F.seen(g, li);
                uint32_t lvl = 0;
                if (c_.lrf_bits) {
                    const uint32_t top = (1u << c_.lrf_bits) - 1;
                    lvl = static_cast<uint32_t>(std::min<uint64_t>(top, uint64_t(rem) * (1ull << c_.lrf_bits) / (maxrem + 1)));
                }
                const bool closer = pick < 0 || lvl > best || (lvl == best && (lc + kCores - F.rr[li]) % kCores < (lc + kCores - F.rr[static_cast<uint32_t>(pick)]) % kCores);
                if (closer) { pick = static_cast<int>(li); best = lvl; }
            }
            named[lc] = pick;
        }
    }
    for (uint32_t li : out_idx_[ri]) {
        const D2dLink& L = *g_.links_[li];
        struct Cand { uint32_t lc, lvl, dist; };
        std::vector<Cand> req;
        uint32_t maxrem = 0;
        for (uint32_t lc = 0; lc < kCores; ++lc) {
            const uint32_t g = ri * kCores + lc;
            if (holds(g, li) || !F.cur[size_t(g) * F.nlink + li]) continue;
            if (c_.lrf_scope == "reticle" && named[lc] != static_cast<int>(li)) continue;
            maxrem = std::max(maxrem, F.seen(g, li));
            req.push_back({lc, 0, (lc + kCores - F.rr[li]) % kCores});
        }
        for (Cand& q : req) {
            if (!c_.lrf_bits) continue;
            const uint32_t top = (1u << c_.lrf_bits) - 1;
            const uint32_t rem = F.seen(ri * kCores + q.lc, li);
            q.lvl = static_cast<uint32_t>(std::min<uint64_t>(top, uint64_t(rem) * (1ull << c_.lrf_bits) / (maxrem + 1)));
        }
        std::sort(req.begin(), req.end(), [](const Cand& a, const Cand& b) { return a.lvl != b.lvl ? a.lvl > b.lvl : a.dist < b.dist; });
        uint32_t given = 0;
        for (const Cand& q : req) {
            if (given >= c_.lrf_g) break;
            const uint32_t g = ri * kCores + q.lc;
            if (!g_.reserve(ri, L.txport, 3)) break;  // the link is full; nobody else gets a slot this cycle either
            F.held[g].push_back({li, now + static_cast<int64_t>(c_.lrf_lat), now + static_cast<int64_t>(c_.lrf_lat) + 64});
            ++F.held_now;
            F.held_max = std::max(F.held_max, F.held_now);
            ++F.grants;
            ++given;
            F.rr[li] = (q.lc + 1) % kCores;
        }
    }
    // The snapshot the arbiter will read lrf_lat cycles from now.
    if (ri == 3) {
        F.hist[F.hist_at] = F.cur;
        F.hist_at = (F.hist_at + 1) % F.depth;
        ++F.hist_n;
        ++F.cyc;
    }
}

// --- rg_lda ---
// Sideband events use one layout throughout:
//   request  a=src b=dst n=flits seq=message id link=first-hop link (~0 local) route=0 yx|1 xy|2 local
//   grant    a=message id b=dst n=flits seq=first-hop link route as granted
//   release  a=arbiter b=link, or a sink id when b >= nlink n=flits
//   report   a=arbiter b=source n unused; the per-link backlog rides in rep_pending[b]
// Cost of a candidate first hop: its window occupancy plus the demand still queued for it.
int64_t Rg::lda_cost(uint32_t li) const {
    const Lda& L = *lda_;
    const uint32_t a = L.owner[li];
    const int s = L.lslot(a, li);
    return L.arb[a].link_win[s] + L.arb[a].d_link[s];
}

void Rg::lda_release(uint32_t li, uint32_t n, double now) {
    Lda& L = *lda_;
    const double back = (L.central ? c_.lda_lat_c : c_.lda_lat_l) * kBasePeriodNs;
    L.ev.insert({now + back, {2, L.owner[li], li, n, 0, ~0u, 2, false}});
}

// Byte i of a ring word is (reticle<<4)|ring, or 0xff. A local chunk puts its two rings in bytes 2 and 3 and frees
// them on delivery. A cross chunk puts the egress ring in byte 0 (freed when the flit leaves that ring), the second
// hop's egress ring in byte 1 under the central org, and the destination reticle's ingress ring in byte 2.
uint32_t Rg::lda_rings_of(uint32_t src, uint32_t dst, uint8_t route, uint32_t link) const {
    auto pack = [](uint32_t ri, uint32_t ring) { return (ri << 4) | ring; };
    uint32_t b[4] = {0xff, 0xff, 0xff, 0xff};
    if (route == 2) {
        const uint32_t ri = src / kCores;
        const uint32_t h = h_ring(row_of(src % kCores)), v = v_ring(col_of(dst % kCores));
        b[2] = pack(ri, h);
        if (v != h) b[3] = pack(ri, v);
    } else if (link != ~0u) {
        const D2dLink& e = *g_.links_[link];
        b[0] = pack(src / kCores, e.txport - kD2dPortBase);
        const int l2 = g_.hop_link(src, dst, route == 1, 1);
        if (l2 >= 0 && c_.lda_org == "central") {
            const D2dLink& s2 = *g_.links_[l2];
            b[1] = pack(s2.tx->id(), s2.txport - kD2dPortBase);
        }
        const D2dLink& in = *g_.links_[l2 >= 0 ? l2 : static_cast<int>(link)];
        b[2] = pack(dst / kCores, in.rxport - kD2dPortBase);
    }
    return b[0] | (b[1] << 8) | (b[2] << 16) | (b[3] << 24);
}

// Free the ring windows in bytes [lo, hi). The reticle in the byte owns the window; the central arbiter owns them all.
void Rg::lda_ring_release(uint32_t word, uint32_t n, int lo, int hi, double now) {
    if (!c_.lda_wr) return;  // --- rg_lda --- no ring window, nothing to release
    Lda& L = *lda_;
    const double back = (L.central ? c_.lda_lat_c : c_.lda_lat_l) * kBasePeriodNs;
    for (int i = lo; i < hi; ++i) {
        const uint32_t b = (word >> (8 * i)) & 0xff;
        if (b == 0xff) continue;
        const uint32_t ri = b >> 4, ring = b & 0xf;
        const uint32_t a = L.central ? 0 : ri;
        const uint32_t slot = L.central ? ri * kD2dPorts + ring : ring;
        L.ev.insert({now + back, {6, a, slot, n, static_cast<uint32_t>(i), ~0u, 2, false}});
        ++L.rel_posted;
    }
}

// The reticle org charges a ring when the flit enters it, not when it is granted. A grant that held the ring while it
// waited for the far side filled the same counter the next grant has to pass, and the wait never ended.
void Rg::lda_ring_charge(uint32_t word, uint32_t n, int lo, int hi) {
    if (!c_.lda_wr) return;  // --- rg_lda --- no ring window, nothing to account
    Lda& L = *lda_;
    for (int i = lo; i < hi; ++i) {
        const uint32_t b = (word >> (8 * i)) & 0xff;
        if (b == 0xff) continue;
        const uint32_t ri = b >> 4, ring = b & 0xf;
        const uint32_t a = L.central ? 0 : ri;
        const uint32_t slot = L.central ? ri * kD2dPorts + ring : ring;
        Lda::Arb& A = L.arb[a];
        A.ring_win[slot] += n;
        A.ring_max[slot] = std::max(A.ring_max[slot], A.ring_win[slot]);
        L.ring_taken += n;
        L.rt[a * 4 * kD2dPorts + slot] += n;
        L.rtc[(a * 4 * kD2dPorts + slot) * 4 + i] += n;
    }
}

void Rg::lda_arrive(uint32_t txn) {
    if (!c_.lda() || lda_->central) return;  // central charged this ring at grant time
    const auto sd = side_.find(txn);
    if (sd == side_.end()) return;
    lda_ring_charge(sd->second.lda_rings, 1, 2, 3);  // the destination ingress ring
}

// Grants and releases once per base cycle (ri == 0, before any core injects), then the cores of reticle ri request.
void Rg::lda_step(uint32_t ri, double now) {
    Lda& L = *lda_;
    const double per = kBasePeriodNs;
    const uint32_t G = 32;  // a request covers one chunk; a 64-flit message is two requests
    auto post = [&](uint8_t type, uint32_t a, uint32_t b, uint32_t n, uint32_t seq, uint32_t link, uint8_t route, bool cross, double at) {
        L.ev.insert({at, {type, a, b, n, seq, link, route, cross}});
    };
    auto grow = [&](uint32_t mid) {
        if (mid < L.chunk.size()) return;
        L.chunk.resize(mid + 1, 0);
        L.covered.resize(mid + 1, 0);
        L.route.resize(mid + 1, 2);
        L.link_of.resize(mid + 1, ~0u);
    };

    if (ri == 0) {
        // A ring byte belongs to the arbiter of its reticle, and to the one central arbiter.
        auto rslot = [&](uint32_t a, uint32_t byte) -> int {
            if (byte == 0xff) return -1;
            const uint32_t r = byte >> 4, ring = byte & 0xf;
            if (!L.central && r != a) return -1;
            return static_cast<int>(L.central ? r * kD2dPorts + ring : ring);
        };
        auto ring_ok = [&](uint32_t a, uint32_t word, uint32_t n) {
            if (!c_.lda_wr) return true;  // --- rg_lda --- 0 disables the ring window; link and sink windows stay
            const Lda::Arb& A = L.arb[a];
            for (int i = 0; i < 4; ++i) {
                const int s = rslot(a, (word >> (8 * i)) & 0xff);
                if (s >= 0 && A.ring_win[s] + n > c_.lda_wr) return false;
            }
            return true;
        };
        auto ring_dem = [&](uint32_t a, uint32_t word, int64_t n) {
            Lda::Arb& A = L.arb[a];
            for (int i = 0; i < 4; ++i) {
                const int s = rslot(a, (word >> (8 * i)) & 0xff);
                if (s >= 0) A.d_ring[s] += n;
            }
        };
        auto ring_take = [&](uint32_t a, uint32_t word, uint32_t n) {
            if (!c_.lda_wr) return;
            Lda::Arb& A = L.arb[a];
            for (int i = 0; i < 4; ++i) {
                const int s = rslot(a, (word >> (8 * i)) & 0xff);
                if (s < 0) continue;
                A.ring_win[s] += n;
                A.ring_max[s] = std::max(A.ring_max[s], A.ring_win[s]);
                L.ring_taken += n;
                L.rt[a * 4 * kD2dPorts + s] += n;
                L.rtc[(a * 4 * kD2dPorts + s) * 4 + i] += n;
            }
        };
        auto ring_hot = [&](uint32_t a, uint32_t word) -> int64_t {
            const Lda::Arb& A = L.arb[a];
            int64_t m = 0;
            for (int i = 0; i < 4; ++i) {
                const int s = rslot(a, (word >> (8 * i)) & 0xff);
                if (s >= 0) m = std::max(m, A.d_ring[s]);
            }
            return m;
        };
        while (!L.ev.empty() && L.ev.begin()->first <= now + 1e-6) {
            const Lda::Ev e = L.ev.begin()->second;
            const double at = L.ev.begin()->first;
            L.ev.erase(L.ev.begin());
            if (e.type == 2) {
                Lda::Arb& A = L.arb[e.a];
                A.link_win[L.lslot(e.a, e.b)] -= e.n;
                if (A.link_win[L.lslot(e.a, e.b)] < 0) throw std::logic_error("rg_lda: link window went negative");
            } else if (e.type == 4) {
                Lda::Arb& A = L.arb[e.a];
                A.sink_out[e.b] -= e.n;
                if (A.sink_out[e.b] < 0) throw std::logic_error("rg_lda: sink budget went negative");
            } else if (e.type == 6) {
                Lda::Arb& A = L.arb[e.a];
                A.ring_win[e.b] -= e.n;
                L.ring_freed += e.n;
                ++L.rel_applied;
                L.rf[e.a * 4 * kD2dPorts + e.b] += e.n;
                L.rfc[(e.a * 4 * kD2dPorts + e.b) * 4 + std::min<uint32_t>(e.seq, 3)] += e.n;
                if (A.ring_win[e.b] < 0) throw std::logic_error("rg_lda: ring window went negative");
            } else if (e.type == 3) {
                Lda::Arb& A = L.arb[e.a];
                const uint32_t nl = static_cast<uint32_t>(L.owned[e.a].size());
                for (uint32_t j = 0; j < nl; ++j) {
                    int64_t& prev = A.rep_of[size_t(e.b) * nl + j];
                    A.d_link[j] += L.rep_pending[size_t(e.b) * L.nlink + L.owned[e.a][j]] - prev;
                    A.rep_link[j] += L.rep_pending[size_t(e.b) * L.nlink + L.owned[e.a][j]] - prev;
                    prev = L.rep_pending[size_t(e.b) * L.nlink + L.owned[e.a][j]];
                }
            } else if (e.type == 5 && !L.central) {
                // Forwarded to the destination arbiter: grant the sink budget, then the grant goes back.
                Lda::Arb& A = L.arb[e.a];
                const uint32_t rw = lda_rings_of(msgs_[e.seq].src, e.b, e.route, e.link);
                if (A.sink_out[e.b] + e.n > static_cast<int64_t>(c_.lda_ws) || !ring_ok(e.a, rw, e.n)) {
                    post(5, e.a, e.b, e.n, e.seq, e.link, e.route, true, now + per);  // link window stays held
                    continue;
                }
                A.sink_out[e.b] += e.n;
                A.sink_max[e.b] = std::max(A.sink_max[e.b], A.sink_out[e.b]);
                A.d_sink[e.b] -= e.n;
                post(1, e.seq, e.b, e.n, e.link, rw, e.route, true, at + c_.lda_lat_x * per);
            } else if (e.type == 0) {
                const uint32_t ai = L.central ? 0 : e.a / kCores;
                Lda::Arb& A = L.arb[ai];
                Lda::LReq r;
                r.mid = e.seq; r.src = e.a; r.dst = e.b; r.n = e.n; r.link = e.link;
                r.route = e.route; r.cross = e.cross; r.t_req = at - (L.central ? c_.lda_lat_c : c_.lda_lat_l) * per;
                if (!e.cross) A.d_sink[e.b] += e.n;
                else {
                    if (c_.lda_route == "adapt") {  // demand rides the cheaper first hop until the grant fixes it
                        const int lx = g_.hop_link(e.a, e.b, true, 0), ly = g_.hop_link(e.a, e.b, false, 0);
                        if (lx >= 0 && ly >= 0) {
                            const uint32_t pick = lda_cost(lx) <= lda_cost(ly) ? uint32_t(lx) : uint32_t(ly);
                            r.link = pick;
                            r.route = pick == uint32_t(lx) ? 1 : 0;
                        }
                    }
                    A.d_link[L.lslot(ai, r.link)] += e.n;
                }
                ring_dem(ai, lda_rings_of(r.src, r.dst, r.route, r.cross ? r.link : ~0u), r.n);
                A.q.push_back(r);
                L.q_max = std::max<uint64_t>(L.q_max, A.q.size());
            } else {  // grant reaches the source
                const uint32_t mid = e.a;
                const uint32_t src = msgs_[mid].src;
                grow(mid);
                L.chunk[mid] += e.n;
                L.route[mid] = e.route;
                msgs_[mid].route_xy = e.route;
                if (e.cross) L.link_of[mid] = e.seq;
                auto& ord = L.order[msgs_[mid].src];
                ord.push_back(mid);
                ord.push_back(e.n);
                ord.push_back(e.cross ? (L.central && g_.hop_link(msgs_[mid].src, e.b, e.route == 1, 1) >= 0 ? 3 : 1) : 0);
                ord.push_back(e.route);
                ord.push_back(e.cross ? e.link : lda_rings_of(msgs_[mid].src, e.b, 2, ~0u));
                L.queued_flits += e.n;
                --L.out_n[src];
                if (e.cross) --L.on_link[size_t(src) * L.nlink + e.seq];
                else --L.on_sink[size_t(src) * kGlobalCores + e.b];
                ++L.grants;
                L.gflits += e.n;
                L.wait.push_back(at - msgs_[mid].t_offer);
            }
        }

        for (uint32_t ai = 0; ai < L.arb.size(); ++ai) {
            Lda::Arb& A = L.arb[ai];
            for (uint32_t k = 0; k < c_.lda_p && !A.q.empty(); ++k) {
                int64_t dmax = 0;
                if (c_.lda_pri == "ldf") {
                    for (int64_t d : A.d_link) dmax = std::max(dmax, d);
                    for (int64_t d : A.d_sink) dmax = std::max(dmax, d);
                    for (int64_t d : A.rep_link) dmax = std::max(dmax, d);  // reported backlog counts as demand too
                    for (int64_t d : A.d_ring) dmax = std::max(dmax, d);
                }
                const int64_t buckets = 1ll << std::min<uint32_t>(c_.lda_pbits, 16);
                int best = -1;
                int64_t best_b = -1;
                for (size_t i = 0; i < A.q.size(); ++i) {
                    Lda::LReq& r = A.q[i];
                    int64_t dem = 0;
                    bool ok;
                    if (!r.cross) {
                        ok = A.sink_out[r.dst] + r.n <= static_cast<int64_t>(c_.lda_ws);
                        dem = A.d_sink[r.dst];
                    } else {
                        uint32_t li = r.link;
                        if (c_.lda_route == "adapt") {
                            const int lx = g_.hop_link(r.src, r.dst, true, 0), ly = g_.hop_link(r.src, r.dst, false, 0);
                            if (lx >= 0 && ly >= 0) {
                                const bool xy = lda_cost(lx) <= lda_cost(ly);
                                const uint32_t pick = xy ? uint32_t(lx) : uint32_t(ly);
                                if (pick != r.link) {
                                    const uint32_t ow = lda_rings_of(r.src, r.dst, r.route, r.link);
                                    A.d_link[L.lslot(ai, r.link)] -= r.n; A.d_link[L.lslot(ai, pick)] += r.n; r.link = pick; r.route = xy ? 1 : 0;
                                    ring_dem(ai, ow, -static_cast<int64_t>(r.n));
                                    ring_dem(ai, lda_rings_of(r.src, r.dst, r.route, r.link), r.n);
                                }
                                li = pick;
                            }
                        }
                        ok = A.link_win[L.lslot(ai, li)] + r.n <= static_cast<int64_t>(c_.lda_wl);
                        if (ok && L.central) {
                            ok = A.sink_out[r.dst] + r.n <= static_cast<int64_t>(c_.lda_ws);
                            const int l2 = g_.hop_link(r.src, r.dst, r.route == 1, 1);
                            if (ok && l2 >= 0) ok = A.link_win[L.lslot(ai, l2)] + r.n <= static_cast<int64_t>(c_.lda_wl);
                        }
                        dem = A.d_link[L.lslot(ai, li)] + A.rep_link[L.lslot(ai, li)];
                    }
                    const uint32_t rw = lda_rings_of(r.src, r.dst, r.route, r.cross ? r.link : ~0u);
                    ok = ok && ring_ok(ai, rw, r.n);
                    dem = std::max(dem, ring_hot(ai, rw));  // the busiest of the link, the rings it uses and the sink
                    if (!ok) continue;
                    const int64_t bucket = (c_.lda_pri == "fifo" || dem <= 0) ? 0 : buckets * dem / (dmax + 1);
                    if (bucket > best_b) { best_b = bucket; best = static_cast<int>(i); }
                    if (c_.lda_pri == "fifo") break;  // oldest eligible
                }
                if (best < 0) break;
                const Lda::LReq r = A.q[best];
                A.q.erase(A.q.begin() + best);
                if (r.cross && c_.lda_route == "adapt") { if (r.route == 1) ++L.adapt_xy; else ++L.adapt_yx; }
                if (r.cross) {
                    const int s = L.lslot(ai, r.link);
                    A.d_link[s] -= r.n;
                    A.link_win[s] += r.n;
                    A.link_max[s] = std::max(A.link_max[s], A.link_win[s]);
                    if (L.central) {  // the central arbiter also windows the second hop, taken now, released when it is serialized
                        const int l2 = g_.hop_link(r.src, r.dst, r.route == 1, 1);
                        if (l2 >= 0) {
                            if (A.link_win[L.lslot(ai, l2)] + r.n > static_cast<int64_t>(c_.lda_wl)) {
                                A.d_link[s] += r.n; A.link_win[s] -= r.n; A.q.push_front(r); break;
                            }
                            A.link_win[L.lslot(ai, l2)] += r.n;
                            A.link_max[L.lslot(ai, l2)] = std::max(A.link_max[L.lslot(ai, l2)], A.link_win[L.lslot(ai, l2)]);
                        }
                        // A cross request's demand sits on its link, added when it arrived. The sink budget is only a cap.
                        A.sink_out[r.dst] += r.n;
                        A.sink_max[r.dst] = std::max(A.sink_max[r.dst], A.sink_out[r.dst]);
                        const uint32_t rw = lda_rings_of(r.src, r.dst, r.route, r.link);
                        ring_take(ai, rw, r.n);
                        post(1, r.mid, r.dst, r.n, r.link, rw, r.route, true, now + c_.lda_lat_c * per);
                    } else {
                        // The link window is held across the destination wait, as specified. The egress ring window is not:
                        // it shares its counter with this reticle's ingress, so holding it while the far side holds its own
                        // would deadlock. It is taken when the grant comes back, once the flit can actually be injected.
                        L.arb[r.dst / kCores].d_sink[r.dst] += r.n;
                        post(5, r.dst / kCores, r.dst, r.n, r.mid, r.link, r.route, true, now + c_.lda_lat_x * per);
                    }
                    const uint32_t rw = lda_rings_of(r.src, r.dst, r.route, r.link);
                    ring_dem(ai, rw, -static_cast<int64_t>(r.n));
                } else {
                    A.d_sink[r.dst] -= r.n;
                    A.sink_out[r.dst] += r.n;
                    A.sink_max[r.dst] = std::max(A.sink_max[r.dst], A.sink_out[r.dst]);
                    post(1, r.mid, r.dst, r.n, ~0u, ~0u, 2, false, now + (L.central ? c_.lda_lat_c : c_.lda_lat_l) * per);
                    const uint32_t rw = lda_rings_of(r.src, r.dst, 2, ~0u);
                    if (L.central) ring_take(ai, rw, r.n);  // reticle charges its local rings when the flit is injected
                    ring_dem(ai, rw, -static_cast<int64_t>(r.n));
                }
            }
        }

        // Backlog reports, one per core per epoch, arriving after the request latency.
        if (c_.lda_report) {
            for (uint32_t rd = 0; rd < 4; ++rd) {
                if (L.next_rep[rd] > now + 1e-6) continue;
                const uint32_t ai = L.central ? 0 : rd;
                const double back = (L.central ? c_.lda_lat_c : c_.lda_lat_l) * per;
                for (uint32_t lc = 0; lc < kCores; ++lc) {
                    const uint32_t g = rd * kCores + lc;
                    std::vector<int64_t> acc(L.nlink, 0);
                    for (uint32_t bi : cores_[g].backlog) {
                        const WlMsg& w = wl_q_[g][bi];
                        if (w.dst / kCores == g / kCores) continue;
                        int li = g_.hop_link(g, w.dst, true, 0);
                        const int ly = g_.hop_link(g, w.dst, false, 0);
                        if (c_.lda_route == "adapt" && li >= 0 && ly >= 0 && lda_cost(ly) < lda_cost(li)) li = ly;
                        if (li >= 0 && L.owner[li] == ai) acc[li] += w.n;
                    }
                    bool any = false;
                    for (uint32_t li : L.owned[ai]) {
                        L.rep_pending[size_t(g) * L.nlink + li] = acc[li];
                        any = any || acc[li];
                    }
                    if (any) post(3, ai, g, 0, 0, ~0u, 2, false, now + back);
                }
                L.next_rep[rd] += c_.lda_epoch * per;
            }
        }
    }

    // Requests, FIFO over the backlog. A message whose first-hop link (or local sink) already has lda_q/2 requests
    // outstanding is skipped, not blocking: otherwise one hot resource fills the table and every younger message waits.
    const uint32_t cap_same = std::max<uint32_t>(1, c_.lda_q / 2);
    const double lat = (L.central ? c_.lda_lat_c : c_.lda_lat_l) * per;
    for (uint32_t lc = 0; lc < kCores; ++lc) {
        const uint32_t g = ri * kCores + lc;
        auto& bl = cores_[g].backlog;
        for (size_t i = 0; i < bl.size() && L.out_n[g] < c_.lda_q;) {
            const uint32_t bi = bl[i];
            const WlMsg& w = wl_q_[g][bi];
            const bool cross = w.dst / kCores != g / kCores;
            int li = -1;
            uint8_t route = 2;
            if (cross) {
                const int lx = g_.hop_link(g, w.dst, true, 0), ly = g_.hop_link(g, w.dst, false, 0);
                // xy only when it has a first hop. A straight vertical message has none, and posting it as xy
                // would take a window on a link the flit never uses.
                route = lx >= 0 ? 1 : 0;
                li = route == 1 ? lx : ly;
                if (L.on_link[size_t(g) * L.nlink + li] >= cap_same) { ++i; continue; }
            } else if (L.on_sink[size_t(g) * kGlobalCores + w.dst] >= cap_same) { ++i; continue; }
            if (L.mid_of[g].size() <= bi) L.mid_of[g].resize(wl_q_[g].size(), ~0u);
            if (L.mid_of[g][bi] == ~0u) {  // the message starts when its first chunk is requested
                start_msg(g, w.dst, now, w.n);
                msgs_.back().t_arrive = w.t;
                L.mid_of[g][bi] = static_cast<uint32_t>(msgs_.size() - 1);
                grow(L.mid_of[g][bi]);
            }
            const uint32_t mid = L.mid_of[g][bi];
            const uint32_t left = msgs_[mid].n - L.covered[mid];
            const uint32_t n = std::min(G, left);
            L.covered[mid] += n;
            ++L.out_n[g];
            ++L.reqs;
            if (cross) ++L.on_link[size_t(g) * L.nlink + li];
            else ++L.on_sink[size_t(g) * kGlobalCores + w.dst];
            post(0, g, w.dst, n, mid, cross ? uint32_t(li) : ~0u, cross ? route : 2, cross, now + lat);
            ++i;
        }
        for (size_t i = 0; i < bl.size();) {  // a fully requested message is the arbiter's; the backlog is what is left
            const uint32_t bi = bl[i];
            const uint32_t id = L.mid_of[g].size() > bi ? L.mid_of[g][bi] : ~0u;
            if (id != ~0u && L.covered[id] >= msgs_[id].n) bl.erase(bl.begin() + static_cast<long>(i));
            else ++i;
        }
    }
}

void Rg::write(const std::string& dir) {
    const double span = std::max(g_.end_ns_ - g_.warm_ns_, 1e-9);
    const double cyc = span / kBasePeriodNs;
    auto avg = [](const std::vector<double>& v) { double s = 0; for (double x : v) s += x; return v.empty() ? 0.0 : s / v.size(); };
    auto p99 = [](std::vector<double> v) { if (v.empty()) return 0.0; std::sort(v.begin(), v.end()); return v[size_t(0.99 * (v.size() - 1))]; };
    std::vector<double> lat, lat_off;
    uint64_t done_win = 0;
    for (const Msg& m : msgs_) {
        if (m.t_done < 0 || !win(m.t_done)) continue;
        ++done_win;
        lat.push_back(m.t_done - m.t_start);
        lat_off.push_back(m.t_done - m.t_offer);
    }
    double s1 = 0, s2 = 0;
    uint64_t nj = 0;
    for (uint32_t s = 0; s < kGlobalCores; ++s) {
        if (!off_src_[s]) continue;
        if (g_.ttraffic_ == "hotspot" && !to_hot_[s]) continue;
        ++nj;
        s1 += double(acc_src_[s]);
        s2 += double(acc_src_[s]) * double(acc_src_[s]);
    }
    const double jain = nj && s2 > 0 ? s1 * s1 / (double(nj) * s2) : 0.0;
    uint64_t unreq = 0, ungr = 0, max_out = 0;
    for (const Req& r : reqs_) {
        if (!r.arrived) ++unreq;
        else if (r.granted < r.total()) ++ungr;
    }
    for (const Dest& d : dest_) max_out = std::max<uint64_t>(max_out, d.max_out);
    double usum = 0, umax = 0;
    uint64_t n = 0, afmax = 0;
    for (auto& lp : g_.links_) {
        lp->finalize();
        if (lp->flits_in()) { ++n; usum += lp->util(); umax = std::max(umax, lp->util()); }
        afmax = std::max(afmax, lp->afifo_max());
    }
    const uint64_t dat_inj_win = inj_[2];
    const double ctrl = dat_inj_win ? double(inj_[0] + inj_[1]) / double(dat_inj_win) : 0.0;
    const double hot_rate = g_.ttraffic_ == "hotspot" ? double(acc_dst_[g_.cfg.hotspot_dst]) / cyc : 0.0;
    // Victim traffic (hotspot): flits accepted from cores that are not hotspot sources.
    uint64_t vic = 0, hotacc = 0, nhot = 0, ejf = 0, epmax = 0;
    if (g_.ttraffic_ == "hotspot") {
        uint32_t n = 0;
        for (uint32_t s = 0; s < kGlobalCores; ++s) {
            const bool hs = s != g_.cfg.hotspot_dst && n < g_.cfg.hotspot_sources;
            if (hs) { ++n; ++nhot; hotacc += acc_src_[s]; } else vic += acc_src_[s];
        }
    }
    for (uint32_t r = 0; r < 4; ++r) { ejf += g_.rets_[r]->eject_fail() - ej0_[r]; epmax = std::max(epmax, g_.rets_[r]->ep_fifo_max()); }
    const uint32_t nvic = kGlobalCores - static_cast<uint32_t>(nhot);
    uint64_t undelivered = 0;
    for (const Msg& m : msgs_) undelivered += m.delivered < m.n;
    uint64_t sent_dat = inj_all_[2];
    uint64_t rsv_left = 0, phys_left = 0;
    for (auto& r : rsv_) for (uint32_t v : r) rsv_left += v;
    for (uint32_t v : phys_) phys_left += v;
    std::filesystem::create_directories(dir);
    auto pct = [](std::vector<double> v, double q) {
        if (v.empty()) return 0.0;
        std::sort(v.begin(), v.end());
        return v[std::min(v.size() - 1, static_cast<size_t>(std::ceil(q * v.size()) - 1))];
    };
    std::ostringstream wljs;
    std::ostringstream ldjs;
    if (c_.lda()) {  // --- rg_lda ---
        const Lda& L = *lda_;
        int64_t win_left = 0, sink_left = 0, win_max = 0, sink_max = 0, ring_left = 0, ring_max = 0;
        for (const Lda::Arb& A : L.arb) {
            for (size_t i = 0; i < A.link_win.size(); ++i) { win_left += A.link_win[i]; win_max = std::max(win_max, A.link_max[i]); }
            for (size_t i = 0; i < A.sink_out.size(); ++i) { sink_left += A.sink_out[i]; sink_max = std::max(sink_max, A.sink_max[i]); }
            for (size_t i = 0; i < A.ring_win.size(); ++i) { ring_left += A.ring_win[i]; ring_max = std::max(ring_max, A.ring_max[i]); }
        }
        ldjs << "  \"lda\": {\"org\": \"" << c_.lda_org << "\", \"pri\": \"" << c_.lda_pri << "\", \"route\": \"" << c_.lda_route
             << "\", \"wl\": " << c_.lda_wl << ", \"ws\": " << c_.lda_ws << ", \"wr\": " << c_.lda_wr
             << ", \"q\": " << c_.lda_q << ", \"report\": " << c_.lda_report
             << ", \"requests\": " << L.reqs << ", \"grants\": " << L.grants
             << ", \"grant_wait_avg_ns\": " << avg(L.wait) << ", \"grant_wait_p99_ns\": " << p99(L.wait)
             << ", \"q_max\": " << L.q_max << ", \"link_win_max\": " << win_max << ", \"sink_out_max\": " << sink_max
             << ", \"link_win_left\": " << win_left << ", \"sink_out_left\": " << sink_left
             << ", \"ring_win_max\": " << ring_max << ", \"ring_win_left\": " << ring_left
             << ", \"adapt_xy\": " << L.adapt_xy << ", \"adapt_yx\": " << L.adapt_yx << "},\n";
    }
    if (c_.lrf())  // --- rg_lrf ---
        ldjs << "  \"lrf\": {\"scope\": \"" << c_.lrf_scope << "\", \"bits\": " << c_.lrf_bits << ", \"lat\": " << c_.lrf_lat
             << ", \"g\": " << c_.lrf_g << ", \"grants\": " << lrf_->grants << ", \"returns\": " << lrf_->returns
             << ", \"held_max\": " << lrf_->held_max << ", \"held_left\": " << lrf_->held_now << "},\n";
    if (wl_) {  // --- workload --- makespan and analytic lower bound (same messages for every scheme)
        std::vector<double> mlat;
        double makespan = 0;
        uint64_t flits = 0, undel = 0;
        std::vector<uint64_t> sent(kGlobalCores, 0), recv(kGlobalCores, 0);
        std::vector<uint64_t> xlink(g_.links_.size(), 0);
        for (const Msg& m : msgs_) {
            flits += m.n;
            sent[m.src] += m.n;
            recv[m.dst] += m.n;
            if (m.t_done < 0) { ++undel; continue; }
            makespan = std::max(makespan, m.t_done);
            mlat.push_back(m.t_done - m.t_arrive);
            R4Global::Live pl;
            pl.route_xy = m.route_xy;  // --- rg_lda --- the route of the message's last chunk; adapt splits are counted separately
            g_.plan(m.src, m.dst, pl);
            uint32_t r = m.src / kCores;
            for (uint32_t h = 0; h < pl.nh; ++h) {
                const int li = g_.link_of_[r][pl.wp[h] - kD2dPortBase];
                if (li >= 0) xlink[li] += m.n;
                r ^= (pl.wp[h] < kD2dPortBase + kRows) ? 1u : 2u;
            }
        }
        // Each core attaches to one H ring and one V ring and ejects one flit per ring per cycle, so an
        // unlimited sink drains 2 flits/cycle. A limited endpoint drains at --ep-drain instead.
        const double sink = g_.cfg.ep_drain > 0 ? g_.cfg.ep_drain : 2.0;
        double lb_src = 0, lb_dst = 0, lb_link = 0;
        for (uint64_t v : sent) lb_src = std::max(lb_src, double(v));
        for (uint64_t v : recv) lb_dst = std::max(lb_dst, double(v) / sink);
        // Link rate is the serializer: 1 flit per tx cycle (bpc == flit bytes). Time is the tx clock.
        for (size_t i = 0; i < xlink.size(); ++i) {
            const double per = g_.links_[i]->tx->cfg().period_ns;
            const double rate = double(g_.cfg.d2d.bpc) / double(kFlitBytes);  // flits per tx cycle
            lb_link = std::max(lb_link, double(xlink[i]) / rate * per / kBasePeriodNs);
        }
        const double lb_arrival = g_.cfg.wl_arrival == "poisson" ? wl_last_arrive_ / kBasePeriodNs : 0.0;
        const double lb_cyc = std::max(std::max(lb_src, lb_dst), std::max(lb_link, lb_arrival));
        // --- workload --- ring bound from the flit-hops the Dat rings carried up to the last delivery.
        double lb_ring = 0;
        uint64_t hops_all = 0, waste = 0;
        for (const R4Global::RingSnap& u : g_.ring_snap_) {
            hops_all += u.flit_hops;
            waste += u.eject_fail;
            if (u.slots) lb_ring = std::max(lb_ring, double(u.flit_hops) / u.slots);
        }
        const char* bind = "src";
        double best = lb_src;
        if (lb_dst > best) { best = lb_dst; bind = "dst"; }
        if (lb_link > best) { best = lb_link; bind = "link"; }
        if (lb_arrival > best) { best = lb_arrival; bind = "arrival"; }
        const double ms_cyc = makespan / kBasePeriodNs;
        uint64_t ejf_all = 0;
        for (uint32_t r = 0; r < 4; ++r) ejf_all += g_.rets_[r]->eject_fail();
        wljs << "  \"workload\": {\"makespan_ns\": " << makespan << ", \"msgs_total\": " << msgs_.size()
             << ", \"flits_total\": " << flits << ", \"msgs_undelivered\": " << undel << ", \"last_arrival_ns\": " << wl_last_arrive_
             << ", \"lat_mean_ns\": " << avg(mlat) << ", \"lat_p50_ns\": " << pct(mlat, 0.50) << ", \"lat_p99_ns\": " << pct(mlat, 0.99)
             << ", \"eject_fail\": " << ejf_all
             << ", \"lb_src_ns\": " << lb_src * kBasePeriodNs << ", \"lb_dst_ns\": " << lb_dst * kBasePeriodNs
             << ", \"lb_link_ns\": " << lb_link * kBasePeriodNs << ", \"lb_arrival_ns\": " << lb_arrival * kBasePeriodNs
             << ", \"lb_ns\": " << lb_cyc * kBasePeriodNs << ", \"lb_ratio\": " << (lb_cyc > 0 ? ms_cyc / lb_cyc : 0.0)
             << ", \"lb_bind\": \"" << bind << "\""
             << ", \"lb_ring_ns\": " << lb_ring * kBasePeriodNs
             << ", \"lb_all_ns\": " << std::max(lb_cyc, lb_ring) * kBasePeriodNs
             << ", \"ring_flit_hops\": " << hops_all << ", \"ring_waste_hops\": " << waste << "},\n";
    }
    std::ostringstream js;
    js << "{\n"
       << "  \"scheme\": \"" << c_.scheme << "\", \"arb\": \"" << c_.arb << "\", \"grant\": " << c_.grant << ", \"budget\": " << c_.budget
       << ", \"spec_k\": " << c_.spec_k << ", \"arb_lat\": " << c_.arb_lat << ", \"open\": " << c_.open
       << ", \"pool\": " << pool_ << ", \"first\": " << first_cap_ << ", \"phys\": " << c_.phys << ", \"grant_eff\": " << grant_
       << ", \"adapt\": {\"mode\": \"" << c_.adapt << "\", \"min_flits\": " << c_.min_flits << ", \"hot_thr\": " << c_.hot_thr
       << ", \"rg_msgs\": " << rg_msgs_ << ", \"direct_msgs\": " << direct_msgs_ << ", \"hot_flags\": " << hot_flags_ << "},\n"
       << "  \"throughput_flits_per_core_cycle\": " << double(acc_win_) / cyc / kGlobalCores
       << ", \"offered_flits_per_core_cycle\": " << double(offered_msgs_win_) * g_.cfg.msg_flits / cyc / kGlobalCores
       << ", \"dropped_msgs\": " << dropped_win_ << ", \"msgs_total\": " << msgs_.size() << ", \"msgs_done\": " << msgs_done_
       << ", \"msgs_done_window\": " << done_win << ",\n"
       << "  \"avg_msg_lat_ns\": " << avg(lat) << ", \"p99_msg_lat_ns\": " << p99(lat)
       << ", \"avg_msg_lat_offer_ns\": " << avg(lat_off) << ", \"p99_msg_lat_offer_ns\": " << p99(lat_off) << ",\n"
       << "  \"grant_wait_avg_ns\": " << avg(wait_) << ", \"grant_wait_p99_ns\": " << p99(wait_) << ", \"grant_wait_n\": " << wait_.size()
       << ", \"ctrl_overhead\": " << ctrl << ", \"req_flits\": " << inj_[0] << ", \"grant_flits\": " << inj_[1]
       << ", \"dat_flits\": " << inj_[2] << ",\n"
       << "  \"jain\": " << jain << ", \"jain_sources\": " << nj << ", \"inj_fail\": " << inj_fail_ << ", \"reserve_fail\": " << rsv_fail_
       << ", \"token_blocked\": " << token_blocked_ << ",\n"
       << "  \"d2d_util_avg\": " << (n ? usum / n : 0.0) << ", \"d2d_util_max\": " << umax << ", \"afifo_max\": " << afmax << ",\n"
       << "  \"victim_thr\": " << (nhot ? double(vic) / cyc / nvic : 0.0) << ", \"hotsrc_thr\": " << (nhot ? double(hotacc) / cyc / nhot : 0.0)
       << ", \"eject_fail\": " << ejf << ", \"eject_fail_per_cycle\": " << double(ejf) / cyc << ", \"ep_fifo_max\": " << epmax << ",\n"
       << "  \"hotspot_rx_flits_per_cycle\": " << hot_rate << ", \"spec_sent\": " << spec_sent_ << ", \"spec_refused\": " << spec_refused_
       << ", \"egress_grants\": " << egress_grants_ << ", \"hold_max\": " << hold_max_ << ", \"rsv_max\": " << rsv_max_ << ",\n"
       << "  \"cma\": {\"onsets\": " << (cma_ ? cma_->onsets : 0) << ", \"hot_epochs\": " << (cma_ ? cma_->hot_epochs : 0)
       << ", \"grants\": " << (cma_ ? cma_->grants_total : 0) << ", \"expired\": " << (cma_ ? cma_->expired_total : 0) << "},\n"
       << ldjs.str()
       << wljs.str()
       << "  \"invariants\": {\"budget_max_out\": " << max_out << ", \"budget_violations\": " << budget_viol_
       << ", \"dat_over_granted\": " << dat_over_ << ", \"reqs\": " << reqs_.size() << ", \"reqs_not_arrived\": " << unreq
       << ", \"reqs_ungranted\": " << ungr << ", \"dat_injected\": " << sent_dat << ", \"spec_refused_all\": " << spec_ref_all_ << ", \"dat_accepted\": " << acc_all_
       << ", \"msgs_undelivered\": " << undelivered << ", \"pool_left\": " << rsv_left << ", \"phys_left\": " << phys_left << "}\n}\n";
    std::ofstream(dir + "/rg.json") << js.str();
    if (wl_ && !del_t_.empty()) {  // --- tail --- per-flit delivery times; the first link is recomputed, so nothing is stored on the hot path
        std::ofstream tf(dir + "/tail.csv");
        tf << "src,dst,nh,port,t\n";
        for (size_t i = 0; i < del_t_.size(); ++i) {
            R4Global::Live l;
            g_.plan(del_src_[i], del_dst_[i], l);
            tf << del_src_[i] << "," << del_dst_[i] << "," << int(del_nh_[i]) << "," << (l.nh ? int(l.wp[0]) : -1) << "," << del_t_[i] << "\n";
        }
    }
    mixh(hash_, acc_all_);
    mixh(hash_, msgs_done_);
}

}  // namespace r4

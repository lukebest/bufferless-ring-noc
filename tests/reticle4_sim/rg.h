#pragma once
// WP4 request-grant layer for dynamic traffic on top of the 2x2 reticle harness.
//
// Schemes (--rg-scheme):
//   base       inject and retry (library e-tag/i-tag, harness txbuf reserve on)
//   cma_local  per-reticle central arbiter: epoch reports, delayed grants, AIMD sink credits, hot-sink detection
//   rg_dst     1-flit REQ (Req VC) -> destination arbiter -> GRANT (Rsp VC, <= G flits) -> DAT (Dat VC)
//   rg_hier    rg_dst for intra-reticle traffic; a cross-reticle message is sent as atomic chunk REQs that are
//              first granted by the egress D2D-port arbiters (which own the link Dat slots), then by the
//              destination arbiter. The harness txbuf reserve is disabled; the grants replace it.
//   rg_spec    rg_dst, plus the first K flits are sent without grant (refused when the sink budget is full)
//   rg_adapt   rg_hier protocol only for messages of >= --rg-min-flits flits whose destination is flagged hot
//              (sink in-flight EWMA, flag visible to sources after --rg-hot-lat cycles); everything else is sent directly
//   rg_lda     link-demand-aware request-grant, sideband (no ring flits, like cma_local). A core requests chunks of its
//              whole backlog; an arbiter grants a link window (--rg-lda-wl flits granted, not yet serialized) and a sink
//              budget (--rg-lda-ws flits granted, not yet delivered). --rg-lda-wr 0 (the default) grants no ring window;
//              a positive value also caps flits granted but not yet off a ring, which stalls. DAT injection is base with the harness reserve and
//              the local ring cap, so deadlock freedom is unchanged. See the rg_lda block comment in rg.cpp.
//   rg_lrf     largest-remaining-first grant of the harness reserve. Each outgoing link has an arbiter that, each cycle,
//              reserves up to --rg-lrf-g slots (channel 3) for the requesters with the most remaining first-hop flits, seen
//              --rg-lrf-lat cycles ago. A grant is usable that many cycles later; the core then injects without reserving
//              again. Local messages stay on the base path. See the rg_lrf block comment in rg.cpp.
//
// All schemes share one source model: --inject-prob is the probability per core per cycle of starting a
// message of --msg-flits flits (same meaning as the WP2 driver); a core keeps up to `open` incomplete
// messages and offers one flit per cycle (queued control flit first, then DAT of the oldest eligible
// message). Protocol details are in rg.cpp. Requires lockstep stepping (batch_ns = 0).
#include "d2d.h"
#include "reticle.h"
#include <cstdint>
#include <deque>
#include <map>
#include <memory>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace r4 {

class R4Global;

// --- workload --- one pre-generated message. The generator and the source model share this so the workload does not
// depend on the scheme.
struct WlMsg { double t; uint32_t dst, n; };

struct RgCfg {
    std::string scheme = "none";  // none|base|cma_local|rg_dst|rg_hier|rg_spec|rg_adapt|rg_lda|rg_lrf
    std::string arb = "rr";       // rr|age (destination arbiter)
    uint32_t grant = 0;           // G: max flits per grant (and rg_hier chunk size), 0 = min(msg_flits, 32): one grant per message
    uint32_t budget = 256;        // B: receive budget per destination core (granted, not yet arrived); ~ eject 1 flit/cycle x
                                  // REQ->GRANT->DAT loop (~120 cycles zero-load cross-reticle, 200+ loaded), see rg.cpp
    uint32_t spec_k = 4;          // K: speculative flits
    uint32_t arb_lat = 2;         // arbiter processing latency, cycles
    uint32_t open = 16;           // max incomplete messages per source core (all schemes)
    uint32_t pool = 512;          // rg_hier: virtual credit-loop pool per link (flits granted, not yet serialized); may exceed txbuf
    uint32_t first = 0;           // rg_hier: share of the pool for non-final egress hops, 0 = pool / 3
    uint32_t phys = 1;            // rg_hier family: injection-time atomic txbuf slot reservation (0 = off, only to show the deadlock)
    uint32_t min_flits = 4;       // rg_adapt: minimum message size for request-grant
    uint32_t hot_thr = 32;        // rg_adapt: sink in-flight EWMA (flits) above which a destination is hot (cleared below half)
    uint32_t hot_lat = 27;        // rg_adapt: cycles until a hot flag change is visible at the sources
    std::string adapt = "both";   // rg_adapt policy: both (size AND hot) | size | hot
    // cma_local (names follow Soc3d; counts per 16 cycles are scaled by the epoch)
    uint32_t cma_epoch = 16, cma_lat = 8, cma_xlat = 27, cma_refuse = 12, cma_onset = 4;
    uint32_t cma_credits = 64, cma_cmin = 16, cma_cmax = 256, cma_cinc = 8;
    uint32_t cma_aimd_hi = 8, cma_aimd_lo = 1, cma_gmax = 8, cma_k = 8, cma_toff = 8, cma_release = 4;
    uint32_t cma_inflight = 48;   // sink refusal proxy: a cycle with more DAT flits in flight to a sink than this
    // rg_lda (sideband; latencies in base cycles). See the rg_lda block comment in rg.cpp.
    std::string lda_org = "reticle";   // central|reticle
    std::string lda_pri = "ldf";       // fifo|ldf
    std::string lda_route = "xy";      // xy|adapt
    uint32_t lda_lat_c = 16, lda_lat_l = 8, lda_lat_x = 27;
    uint32_t lda_q = 8, lda_p = 1, lda_wl = 96, lda_ws = 32;
    uint32_t lda_report = 0, lda_epoch = 16, lda_pbits = 3, lda_wr = 0;  // 0: no ring window (it stalls)
    // rg_lrf (sideband grant of the harness reserve). See the rg_lrf block comment in rg.cpp.
    uint32_t lrf_g = 1;          // --rg-lrf-g: new grants per link per cycle
    uint32_t lrf_lat = 4;        // --rg-lrf-lat: cycles until a grant is usable, and the age of the remaining-work view
    uint32_t lrf_bits = 0;       // --rg-lrf-bits: 0 round robin, else priority levels over the delayed remaining work
    std::string lrf_scope = "port";  // --rg-lrf-scope: port (per link) | reticle (also one new grant per core per cycle)

    bool on() const { return scheme != "none"; }
    bool hier() const { return scheme == "rg_hier" || scheme == "rg_adapt"; }  // egress arbiters + injection reserve
    bool adaptive() const { return scheme == "rg_adapt"; }
    bool spec() const { return scheme == "rg_spec"; }
    bool cma() const { return scheme == "cma_local"; }
    bool lda() const { return scheme == "rg_lda"; }
    bool lrf() const { return scheme == "rg_lrf"; }
    bool rg() const { return scheme == "rg_dst" || scheme == "rg_hier" || scheme == "rg_spec" || scheme == "rg_adapt"; }
    bool set(const std::string& key, const std::string& val);  // key without the leading --rg-
};

class Rg {
 public:
    explicit Rg(R4Global& g);
    ~Rg();
    void init();
    void pre_cycle(uint32_t ri, const uint32_t* ord = nullptr);   // ord: core service order this cycle, null = 0..47
    void post_cycle(uint32_t ri);  // before tx_post: egress arbiters take REQs off the D2D node queues
    void on_rx(uint32_t ri, uint32_t core, uint32_t txn, double now);
    void lda_arrive(uint32_t txn);  // --- rg_lda --- a cross flit entered the destination reticle: charge its ingress ring
    // --- mixed mode --- collective flits bypass RG but must obey the rg_hier txbuf guarantee (atomic slot reservation along the route).
    bool ext_take(uint32_t ri, uint32_t nh, uint32_t wp0, uint32_t wp1) { return !(c_.hier() && c_.phys && nh) || phys_take(ri, nh, wp0, wp1); }
    void ext_give(uint32_t ri, uint32_t nh, uint32_t wp0, uint32_t wp1) { if (c_.hier() && c_.phys && nh) phys_give(ri, nh, wp0, wp1); }
    bool busy() const;
    bool workload() const { return wl_; }  // --- workload ---
    uint64_t hash() const { return hash_; }
    void write(const std::string& dir);

 private:
    enum class Kind : uint8_t { Req = 0, Grant = 1, Dat = 2 };
    struct Flit {  // side information of a flit in flight, keyed by txn
        Kind kind = Kind::Dat;
        uint32_t rid = 0, mid = 0, n = 0;  // request id, message id, Grant: flits granted
        bool spec = false;                 // Dat: speculative
        bool credit = false;               // Dat: sent against a CMA token
        bool pooled = false;               // Dat: holds one egress pool unit per hop (released when serialized)
        uint8_t lda_hops = 0;              // --- rg_lda --- bit 0: this flit holds a first-hop window, bit 1: a second-hop one
        uint8_t route_xy = 2;              // --- rg_lda --- the route this flit's chunk was granted on
        uint32_t lda_rings = ~0u;          // --- rg_lda --- four bytes, (reticle<<4)|ring, 0xff = none. 0,1 leave the ring; 2,3 are delivered
    };
    struct Msg {
        uint32_t src = 0, dst = 0, n = 0, left = 0, covered = 0, delivered = 0;
        uint8_t nh = 0;
        uint8_t route_xy = 2;              // --- rg_lda --- 0 yx, 1 xy, 2 none (only set when the arbiter chose)
        int16_t hop = -1;                  // --- rg_lrf --- first-hop link, -1 when the message never leaves the reticle
        bool use_rg = true;                // false: sent directly (base, rg_adapt small/cold)
        double t_offer = 0, t_start = -1, t_block = -1, t_done = -1;
        double t_arrive = 0;               // --- workload --- when the message entered the backlog
        std::vector<uint32_t> rids;
    };
    struct Req {  // one REQ: per message, or per chunk of a cross-reticle message under rg_hier
        uint32_t mid = 0, src = 0, dst = 0, n = 0, kspec = 0;
        bool atomic = false, waited = false;
        // source side: flits granted by the destination arbiter (egress grants ride on the forwarded REQ)
        uint32_t gd = 0, sent_g = 0, spec_sent = 0;
        double t_req = -1;
        // destination side
        bool arrived = false, in_pend = false;
        uint32_t granted = 0, got = 0, spec_ok = 0, spec_ref = 0;
        double ready = 0;
        uint32_t total() const { return n - kspec + spec_ref; }  // flits that must be granted
    };
    struct Ctrl {
        uint32_t ch, dst;
        Flit f;
        double ready;
    };
    struct CoreRg {
        std::deque<Ctrl> ctrl;
        std::deque<uint32_t> act;  // incomplete message ids, oldest first
        std::deque<uint32_t> backlog;  // --- workload --- arrived, waiting for an open slot
    };
    struct Dest {
        int64_t out = 0, max_out = 0;
        std::deque<uint32_t> pend;  // rids with grantable flits
    };
    struct Hold {
        D2dFlit f;
        double ready;
        uint32_t n;
    };
    struct Cma;

    R4Global& g_;
    const RgCfg& c_;
    std::vector<Msg> msgs_;
    std::vector<Req> reqs_;
    std::unordered_map<uint32_t, Flit> side_;
    std::vector<CoreRg> cores_;
    std::vector<Dest> dest_;
    std::vector<int64_t> inflight_dat_;
    std::vector<uint8_t> to_hot_;
    std::unordered_set<uint32_t> pass_;  // REQs released by an egress arbiter, skipped by the next node drain
    uint64_t msgs_done_ = 0, hash_ = 1469598103934665603ull;
    // rg_hier egress arbiters, per link. [0] = final hop, [1] = non-final hop (separate Dat slot pools).
    std::vector<std::deque<Hold>> hold_[2];
    std::vector<uint32_t> rsv_[2], req_out_;
    std::vector<std::vector<uint32_t>> out_idx_;  // per reticle: indices of its outgoing links
    uint32_t pool_ = 0, first_cap_ = 0, grant_ = 1;
    std::vector<uint32_t> phys_;  // [link]: txbuf slots reserved at injection, released when serialized
    std::vector<double> hot_ewma_;
    std::vector<uint8_t> hot_, hot_vis_;
    std::multimap<double, std::pair<uint32_t, uint8_t>> hot_ev_;
    uint64_t hot_flags_ = 0, rg_msgs_ = 0, direct_msgs_ = 0, phys_fail_ = 0;
    uint64_t hold_max_ = 0, rsv_max_ = 0;
    std::unique_ptr<Cma> cma_;
    struct Lda;
    std::unique_ptr<Lda> lda_;  // --- rg_lda ---
    struct Lrf;
    std::unique_ptr<Lrf> lrf_;  // --- rg_lrf ---
    // statistics (window = [warm, end))
    uint64_t inj_[3] = {0, 0, 0}, inj_fail_ = 0, rsv_fail_ = 0, token_blocked_ = 0;
    uint64_t acc_win_ = 0, spec_sent_ = 0, spec_refused_ = 0, egress_grants_ = 0, grants_ = 0;
    uint64_t inj_all_[3] = {0, 0, 0}, acc_all_ = 0, spec_ref_all_ = 0, budget_viol_ = 0, dat_over_ = 0, dropped_win_ = 0;
    uint64_t offered_msgs_win_ = 0;
    std::vector<uint64_t> acc_src_, off_src_, acc_dst_;
    // --- workload --- closed traffic, generated once at init (independent of the scheme).
    bool wl_ = false;
    std::vector<std::vector<WlMsg>> wl_q_;  // per core, arrival order
    std::vector<size_t> wl_at_;
    double wl_last_arrive_ = 0;
    bool wl_done() const;
    uint64_t ej0_[4] = {0, 0, 0, 0};  // eject-fail counters at the start of the window
    bool ej_snap_[4] = {false, false, false, false};
    std::vector<double> wait_, lat_, lat_off_;
    // --- tail --- per delivered DAT flit: source, destination, hops, delivery time. Written out, never hashed.
    std::vector<uint32_t> del_src_, del_dst_;
    std::vector<uint8_t> del_nh_;
    std::vector<double> del_t_;

    bool win(double ns) const;
    int inject(uint32_t ri, uint32_t lc, uint32_t ch, uint32_t dst, const Flit& fi, double now, bool held = false);  // 0 ok, 1 reserve, 2 port. held: the slot is already reserved
    uint32_t new_req(uint32_t mid, uint32_t n, uint32_t kspec, bool atomic);
    void add_pend(uint32_t rid);
    void core_step(uint32_t ri, uint32_t lc, double now);
    void start_msg(uint32_t g, uint32_t dst, double now, uint32_t nflits = 0);  // nflits 0 = cfg.msg_flits
    bool send_dat(uint32_t ri, uint32_t lc, double now);
    void on_send(uint32_t li, const D2dItem& it);
    void dest_arb(uint32_t d, double now);
    bool phys_take(uint32_t ri, uint32_t nh, uint32_t wp0, uint32_t wp1);
    void phys_give(uint32_t ri, uint32_t nh, uint32_t wp0, uint32_t wp1);
    void adapt_step(double now);
    void cma_step(double now);
    void cma_epoch(double t);
    void cma_process(double arrive);
    bool cma_ok(uint32_t src, uint32_t dst, bool& credit);
    void cma_commit(uint32_t src, uint32_t dst);
    void lda_step(uint32_t ri, double now);   // --- rg_lda ---
    void lrf_arbitrate(uint32_t ri);          // --- rg_lrf --- grants before the cores of this reticle inject
    void lda_release(uint32_t li, uint32_t n, double now);
    void lda_ring_release(uint32_t word, uint32_t n, int lo, int hi, double now);
    void lda_ring_charge(uint32_t word, uint32_t n, int lo, int hi);
    uint32_t lda_rings_of(uint32_t src, uint32_t dst, uint8_t route, uint32_t link) const;
    int64_t lda_cost(uint32_t li) const;
};

}  // namespace r4

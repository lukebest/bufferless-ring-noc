#pragma once
// WP2 global driver: 2x2 reticles exchanging traffic over D2D links.
//
// Global grid 12 x 16. Reticle index i = 2*R + C (R0=(0,0) R1=(0,1) R2=(1,0) R3=(1,1)); core
// global id g = 48*i + local, local = 8*r + c, global coords (6R + r, 8C + c).
// Cross-reticle traffic is modelled as one-way flits (DAT write/push, or single-flit Req/Rsp
// control). A read-type exchange (request, then data back) is not modelled across reticles.
#include "d2d.h"
#include "executor.h"  // --- collective executor ---
#include "reticle.h"
#include "rg.h"  // --- request-grant ---
#include <memory>
#include <random>
#include <string>
#include <unordered_map>
#include <vector>

namespace r4 {

inline constexpr uint32_t kGlobalCores = 4 * kCores;

struct GlobalCfg {
    std::string config_root;  // contains r<i>/parameter_3ddram (generated with D2D CS)
    std::string output_dir;
    std::vector<double> clk_ratio;
    D2dCfg d2d;
    std::string ports = "full";   // full|4|2|1 active D2D ports per edge
    std::string route = "xy";     // xy|yx|xy_yx
    std::string traffic = "cross";  // uniform|hotspot|cross|script|workload
    bool global = false;          // uniform/hotspot destinations over all 192 cores
    // --- workload --- closed traffic, pre-generated at init from --inject-seed (scheme-independent).
    uint32_t wl_msgs = 64;         // --wl-msgs: messages per core
    std::string wl_sizes = "1:0.25,4:0.25,16:0.25,64:0.25";  // --wl-sizes: flits:prob (or one number)
    std::string wl_dst = "uniform";  // --wl-dst: uniform|cross|hot|zipf
    double wl_hot_frac = 0.3;     // --wl-hot-frac
    uint32_t wl_hot_n = 4;         // --wl-hot-n hot sinks, spread over the 4 reticles
    double wl_zipf = 0.8;          // --wl-zipf
    std::string wl_arrival = "batch";  // --wl-arrival: batch|poisson
    double wl_rate = 0.15;         // --wl-rate: poisson offered load, flits/core/cycle
    double cross_frac = 0.8;
    double inject_prob = 0.05;
    uint64_t seed = 1;
    uint64_t cycles = 20000;      // base cycles (0.5 ns each)
    uint64_t warmup = 3000;
    uint32_t msg_flits = 1;
    uint32_t channel = 3;         // traffic class: 0 Req, 1 Rsp, 3 Dat
    uint32_t hotspot_sources = 24;
    uint32_t hotspot_dst = 0;
    double hotspot_frac = 1.0;    // hot sources: share of messages sent to the sink (rest uniform; 1 = all)
    uint32_t ep_fifo = 0;         // limited endpoint at every core: receive FIFO flits (0 = unlimited)
    double ep_drain = 0;          // limited endpoint: drain flits/cycle (0 = unlimited)
    bool drain = false;
    int local_cap = -1;          // --- workload --- count nh=0 flits against the per-ring cap: -1 auto (on for workload), 0 off, 1 on
    uint32_t ring_rx_share = 0;  // --- workload --- cap slots kept for D2D rx injection and transit; local injection stops at cap-k
    uint32_t transit_share = 0;  // --- transit --- txbuf slots per link per VC kept for a second-hop flit (0 = none)
    std::string core_order = "fixed";  // --- core order --- fixed|rotate|random: the order cores are served within a cycle
    bool events = false;          // write events.csv
    uint64_t watchdog = 20000;    // cycles without any delivery while flits are in flight
    double batch_ns = 0.0;        // 0 lockstep, <0 auto = latency cap, >0 min(value, cap)
    std::string step_order = "fwd";  // fwd|rev|shuffle:<seed>
    std::string script;           // ch:src:dst:cycle,... single flits (traffic script)
    RgCfg rg;                     // --- request-grant --- (--rg-scheme ...)
    std::string sched;            // --- collective executor --- schedule CSV (traffic sched)
    // --- mixed mode --- open-loop background traffic concurrent with a schedule (needs traffic sched).
    std::string bg_traffic = "none";  // none|uniform|cross|hot24; uniform/hot24 over all 192 cores, cross uses --cross-frac
    double bg_prob = 0.05;            // --bg-prob: message start probability per core per cycle (replaces --inject-prob)
    uint32_t bg_msg_flits = 8;        // --bg-msg-flits (replaces --msg-flits)
};

class R4Global {
 public:
    GlobalCfg cfg;
    int run();
    uint64_t hash() const { return hash_; }

 private:
    friend class Rg;  // --- request-grant ---
    std::unique_ptr<Rg> rg_;  // --- request-grant ---
    friend class Executor;  // --- collective executor ---
    std::unique_ptr<Executor> exec_;  // --- collective executor ---
    struct Live {
        uint32_t src = 0, dst = 0, txn = 0;
        uint8_t ch = 3, nh = 0, stage = 0;
        uint8_t wp[2] = {0, 0};
        uint8_t route_xy = 2;  // --- rg_lda --- 0 yx, 1 xy, 2 = cfg.route (per-message override of a diagonal route)
        bool planned = false;  // --- mixed mode --- collective (executor) flit: direct inject, bypasses RG
        double t_offer = 0, t_inj = 0, t_enter[2] = {0, 0}, t_pop[2] = {0, 0};
    };
    struct Done {
        Live l;
        double t_final = 0;
    };
    struct Msg {
        uint32_t dst = 0, left = 0;
        double offer_ns = 0;
        Live proto;
    };
    struct Core {
        uint64_t rng = 1;
        uint32_t seq = 0;
        bool pending = false;
        Msg msg;
    };
    struct ScriptEntry {
        uint32_t ch, src, dst;
        double t_ns;
        bool sent = false;
    };

    std::vector<std::unique_ptr<Reticle>> rets_;
    std::vector<std::unique_ptr<D2dLink>> links_;
    std::vector<std::vector<D2dLink*>> out_links_, in_links_;  // per reticle
    std::vector<Core> cores_;
    std::vector<ScriptEntry> script_;
    std::unordered_map<uint32_t, Live> live_;
    std::vector<Done> done_;
    int link_of_[4][kD2dPorts];  // [tx reticle][port-48] -> links_ index or -1
    // In-ring flits per reticle, per physical ring (0..5 horizontal, 6..13 vertical), per VC. A link counts
    // against the ring it ejects into; a local flit counts against the two rings it actually crosses.
    uint32_t ring_held_[4][kD2dPorts][3] = {};
    uint32_t active_h_[kRows], active_v_[kCols];  // row/col -> port id
    double end_ns_ = 0, warm_ns_ = 0, last_deliver_ns_ = 0, cap_end_ = 0;
    // --- workload --- ring counters at the last delivery. The run keeps stepping until the links drain, and those
    // extra cycles carry no flits, so the bound and the occupancy are taken from here rather than from the end.
    struct RingSnap { uint32_t id; bool horiz; uint32_t slots; uint64_t flit_hops, eject_fail; double span_ns; };
    std::vector<RingSnap> ring_snap_;
    std::vector<uint64_t> prof_del_;                 // --- profile --- flits delivered per 500 base cycles
    std::vector<std::vector<uint64_t>> prof_link_;   // --- profile --- per link, flits serialized per 500 tx cycles
    // --- cap where --- time average of where a ring-cap unit sits: node output buffer, on the ring, in an rx
    // queue. Summed once per cycle and divided by the span at the end.
    uint64_t cap_samples_ = 0, cap_node_ = 0, cap_rxq_ = 0, cap_held_ = 0;
    int64_t cap_ring_ = 0;  // --- cap where --- held minus node minus rxq: on the ring plus anything staged at a port
    uint32_t ord_[4][kCores] = {};   // --- core order --- per reticle, the order cores are served this cycle
    uint32_t ord_rot_[4] = {};       // --- core order --- rotate: where the scan starts
    std::mt19937_64 ord_rng_;        // --- core order --- random: one stream for every reticle
    uint64_t offered_ = 0, dropped_ = 0, injected_ = 0, delivered_ = 0;
    uint64_t w_offered_ = 0;
    uint64_t hash_ = 0;
    bool deadlock_ = false, conserved_ = true, starved_ = false;
    double last_progress_ns_ = 0;
    double cap_ns_ = 0, batch_eff_ = 0;
    bool mixed_ = false;      // --- mixed mode ---
    std::string ttraffic_;    // effective open-loop pattern: cfg.traffic, or the mapped background pattern in mixed mode

    void build();
    void map_ports();
    double now_ns(uint32_t ri) const { return rets_[ri]->ticks() * rets_[ri]->cfg().period_ns; }
    void plan(uint32_t src, uint32_t dst, Live& l) const;
    // --- rg_lda --- first and second D2D link of one route direction. -1 when the route has no such hop.
    int hop_link(uint32_t src, uint32_t dst, bool xy, uint32_t hop) const;
    uint32_t target(const Live& l, uint32_t stage) const;
    bool reserve(uint32_t ri, uint32_t port, uint32_t ch, bool rx = false);
    bool reserve(uint32_t ri, uint32_t port, uint32_t port2, uint32_t nh, uint32_t ch, bool rx = false);  // --- workload --- counts the turn ring too
    void unreserve(uint32_t ri, uint32_t port, uint32_t ch);
    void unreserve(uint32_t ri, uint32_t port, uint32_t port2, uint32_t nh, uint32_t ch);
    void release_ring(uint32_t ri, uint32_t port, uint32_t ch);  // a refused flit the caller will not retry
    // --- workload --- the rings a flit occupies inside one reticle. A local flit (or the last leg of a cross flit)
    // crosses its source row's H ring then its destination column's V ring. A flit heading for a D2D port crosses
    // that port's ring, and a two-hop flit also the ring it turns onto before it can eject.
    void leg_rings(uint32_t src, uint32_t dst, uint32_t nh, uint32_t port0, uint32_t port1, uint32_t out[2], uint32_t& n) const;
    bool ring_take(uint32_t ri, uint32_t ch, const uint32_t* rings, uint32_t n, bool rx = false);  // false = one ring is at its cap
    void ring_give(uint32_t ri, uint32_t ch, const uint32_t* rings, uint32_t n);
    bool reserve_local(uint32_t ri, uint32_t src, uint32_t dst, uint32_t ch);  // nh=0
    void unreserve_local(uint32_t ri, uint32_t src, uint32_t dst, uint32_t ch);
    void share_ring_caps();
    uint32_t pick_dst(uint32_t src);
    bool rnd(Core& c, double p);
    void pre_cycle(uint32_t ri);
    void post_cycle(uint32_t ri);
    void core_rx(uint32_t ri, uint32_t core, const D2dFlit& f);
    bool forward(uint32_t ri, D2dLink& link, const D2dItem& it);
    bool all_sent() const;
    void write_outputs(double wall_s);
};

}  // namespace r4

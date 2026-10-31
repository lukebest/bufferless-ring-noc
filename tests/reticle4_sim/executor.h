#pragma once
// WP3 collective-schedule executor, driven inside R4Global (--traffic sched --sched FILE).
//
// Schedule CSV: id,src,dst,chunk_lo,chunk_hi,bytes,op,deps,pace_k,pace_phase (see sched_gen.py). A transfer sends
// max(1, ceil(bytes/64)) DAT flits src -> dst, one flit per core per own-clock cycle, only in cycles with
// ticks % pace_k == pace_phase. A core with several startable transfers round-robins over them.
//
// Completion: last flit delivered (arrival). A reduce additionally occupies the dst core's reduce unit for
// ceil(bytes/750)+8 dst cycles (1.5 TB/s SRAM at 2 GHz); reduces of one core are serialized. The completion time is
// max(arrival, unit free) + compute. Completions go into a heap and are *applied* (contributor bits ORed into the dst,
// dependents released) only by a pre_cycle whose own time is strictly later (> 1e-6 ns) than the completion time, so a
// dependent starts at least one cycle after its dependency completed and the result does not depend on the order in which
// domains with equal edge times are stepped (requires lockstep stepping, --batch-ns 0).
//
// Correctness (V4): bitset of 192 contributors per (core, chunk). core i starts with {i} (allreduce/reduce: every
// chunk; broadcast: only the root has {root}; gather/allgather: chunk slot[i] only). A transfer snapshots src's bits of its
// chunk range when its first flit is sent (after all completions older than that instant were applied, i.e. exactly
// the dependencies the schedule can rely on) and ORs the snapshot into the dst at completion.
#include <cstdint>
#include <queue>
#include <string>
#include <unordered_map>
#include <vector>

namespace r4 {

class R4Global;

class Executor {
 public:
    Executor(R4Global& g, const std::string& file) : g_(g), file_(file) {}
    void load();
    // Called from R4Global (reticle ri, before commit_all / when a flit reaches its core).
    void pre_cycle(uint32_t ri);
    void on_flit(double ns, uint32_t txn, uint32_t src, uint32_t dst, double t_inj, const double* enter, const double* pop, uint32_t nh);
    bool finished() const { return ndone_ == xf_.size(); }
    bool stalled(double ns, double limit_ns) const { return ns - last_event_ns_ > limit_ns; }
    double end_ns() const { return last_complete_ns_; }
    bool injected_now(uint32_t g) const { return inj_now_[g]; }  // core g sent a collective flit in its current cycle
    void finalize();                       // end-of-run checks (V4)
    bool ok() const { return ok_; }
    uint64_t hash() const { return hash_; }
    void write(const std::string& dir, double wall_s) const;

 private:
    struct Xfer {
        uint32_t src = 0, dst = 0, lo = 0, hi = 0, bytes = 0, flits = 0, pk = 1, pph = 0;
        bool reduce = false;
        int ndeps = 0, crit_dep = -1, deps_total = 0;
        uint32_t sent = 0, got = 0;
        uint8_t nh = 0;
        double ready_ns = -1, start = -1, arrive = -1, complete = -1;
        double lat_sum = 0, lat_min = 1e300, lat_max = 0, d2d_sum = 0, last_d2d = 0;
        bool done = false;
        std::vector<uint64_t> snap;  // 3 words per chunk
    };
    struct Ev {
        int64_t t_ps;
        uint32_t tid;
        bool operator>(const Ev& o) const { return t_ps != o.t_ps ? t_ps > o.t_ps : tid > o.tid; }
    };
    struct Phase {
        std::string name;
        uint32_t lo, hi;
    };

    R4Global& g_;
    std::string file_;
    std::string op_, algo_;
    uint32_t nchunks_ = 1, root_ = 0, chunk_bytes_ = 0;
    std::vector<uint32_t> slot_;
    std::vector<Phase> phases_;
    std::vector<Xfer> xf_;
    std::vector<std::vector<uint32_t>> dependents_;
    std::vector<std::vector<uint32_t>> active_;  // per core: startable or running transfers
    std::vector<uint32_t> rr_;
    std::vector<double> unit_free_;
    std::vector<uint8_t> inj_now_ = std::vector<uint8_t>(192, 0);
    std::vector<uint64_t> bits_;  // [core][chunk][3]
    std::priority_queue<Ev, std::vector<Ev>, std::greater<Ev>> heap_;
    std::unordered_map<uint32_t, uint32_t> txn_tid_;
    size_t ndone_ = 0;
    double first_send_ns_ = -1, last_complete_ns_ = 0, last_event_ns_ = 0;
    uint64_t fail_warmup_ = 0, fail_credit_ = 0, fail_reserve_ = 0, fail_cycles_ = 0, flits_sent_ = 0, reduce_cycles_ = 0;
    uint64_t hash_ = 1469598103934665603ull;
    bool ok_ = true;
    std::vector<std::string> problems_;
    std::unordered_map<uint64_t, uint64_t> pair_got_;

    uint64_t* bit(uint32_t core, uint32_t chunk) { return &bits_[(size_t(core) * nchunks_ + chunk) * 3]; }
    void drain(double now);
    void release(uint32_t tid);
    void start_transfer(uint32_t tid, double now);
    void mix(uint64_t v) { hash_ ^= v; hash_ *= 1099511628211ull; }
};

}  // namespace r4

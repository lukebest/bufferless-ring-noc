#include "executor.h"
#include "r4global.h"
#include "rg.h"
#include <algorithm>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <sstream>
#include <stdexcept>

namespace r4 {

namespace {
int64_t ps(double ns) { return static_cast<int64_t>(std::llround(ns * 1000.0)); }
constexpr uint32_t kReduceBytesPerCycle = 750;  // 1.5 TB/s SRAM at 2 GHz
constexpr uint32_t kReduceFixedCycles = 8;
}  // namespace

void Executor::load() {
    std::ifstream in(file_);
    if (!in) throw std::runtime_error("cannot open schedule " + file_);
    std::string line;
    bool header = false;
    while (std::getline(in, line)) {
        if (line.empty()) continue;
        if (line[0] == '#') {
            std::stringstream ss(line);
            std::string tag;
            ss >> tag;
            if (tag == "#meta") {
                std::string kv;
                while (ss >> kv) {
                    const auto e = kv.find('=');
                    const std::string k = kv.substr(0, e), v = kv.substr(e + 1);
                    if (k == "op") op_ = v;
                    else if (k == "algo") algo_ = v;
                    else if (k == "root") root_ = std::max(0, std::stoi(v));
                    else if (k == "nchunks") nchunks_ = std::stoul(v);
                    else if (k == "chunk_bytes") chunk_bytes_ = std::stoul(v);
                }
            } else if (tag == "#slot") {
                std::string v;
                ss >> v;
                std::stringstream vs(v);
                std::string tok;
                while (std::getline(vs, tok, ',')) slot_.push_back(std::stoul(tok));
            } else if (tag == "#phase") {
                Phase p;
                ss >> p.name >> p.lo >> p.hi;
                phases_.push_back(p);
            }
            continue;
        }
        if (!header) { header = true; continue; }  // column names
        std::vector<std::string> f;
        std::stringstream ss(line);
        std::string tok;
        while (std::getline(ss, tok, ',')) f.push_back(tok);
        if (line.back() == ',') f.push_back("");
        if (f.size() != 10) throw std::runtime_error("bad schedule row: " + line);
        Xfer x;
        if (std::stoul(f[0]) != xf_.size()) throw std::runtime_error("schedule ids must be 0..n-1 in order");
        x.src = std::stoul(f[1]); x.dst = std::stoul(f[2]);
        x.lo = std::stoul(f[3]); x.hi = std::stoul(f[4]); x.bytes = std::stoul(f[5]);
        x.reduce = f[6] == "reduce";
        x.flits = std::max<uint32_t>(1, (x.bytes + kFlitBytes - 1) / kFlitBytes);
        x.pk = std::max<uint32_t>(1, std::stoul(f[8])); x.pph = std::stoul(f[9]);
        if (x.src >= kGlobalCores || x.dst >= kGlobalCores || x.src == x.dst || x.hi > nchunks_ || x.lo >= x.hi)
            throw std::runtime_error("bad transfer: " + line);
        std::stringstream ds(f[7]);
        dependents_.resize(xf_.size() + 1);
        while (std::getline(ds, tok, ';')) {
            if (tok.empty()) continue;
            const uint32_t d = std::stoul(tok);
            if (d >= xf_.size()) throw std::runtime_error("dependency must refer to an earlier id: " + line);
            dependents_[d].push_back(xf_.size());
            ++x.ndeps;
        }
        x.deps_total = x.ndeps;
        xf_.push_back(x);
    }
    dependents_.resize(xf_.size());
    active_.assign(kGlobalCores, {});
    rr_.assign(kGlobalCores, 0);
    unit_free_.assign(kGlobalCores, 0.0);
    bits_.assign(size_t(kGlobalCores) * nchunks_ * 3, 0);
    auto set = [&](uint32_t core, uint32_t chunk) { bit(core, chunk)[core / 64] |= 1ull << (core % 64); };
    for (uint32_t g = 0; g < kGlobalCores; ++g) {
        if (op_ == "allreduce" || op_ == "reduce") {
            for (uint32_t c = 0; c < nchunks_; ++c) set(g, c);
        } else if (op_ == "broadcast") {
            if (g == root_) for (uint32_t c = 0; c < nchunks_; ++c) set(g, c);
        } else {
            if (slot_.size() != kGlobalCores) throw std::runtime_error("gather/allgather schedule needs #slot");
            set(g, slot_[g]);
        }
    }
    for (uint32_t i = 0; i < xf_.size(); ++i)
        if (xf_[i].ndeps == 0) release(i);
}

void Executor::release(uint32_t tid) {
    Xfer& x = xf_[tid];
    active_[x.src].push_back(tid);
}

void Executor::drain(double now) {
    const int64_t lim = ps(now);
    while (!heap_.empty() && heap_.top().t_ps < lim) {
        const Ev e = heap_.top();
        heap_.pop();
        Xfer& x = xf_[e.tid];
        for (uint32_t c = x.lo; c < x.hi; ++c) {
            const uint64_t* s = &x.snap[size_t(c - x.lo) * 3];
            uint64_t* d = bit(x.dst, c);
            for (int k = 0; k < 3; ++k) d[k] |= s[k];
        }
        x.done = true;
        ++ndone_;
        x.snap.clear();
        x.snap.shrink_to_fit();
        last_complete_ns_ = std::max(last_complete_ns_, x.complete);
        last_event_ns_ = now;
        g_.last_progress_ns_ = now;
        mix(ps(x.start)); mix(e.t_ps);
        for (uint32_t d : dependents_[e.tid]) {
            Xfer& y = xf_[d];
            if (--y.ndeps == 0) {
                y.ready_ns = x.complete;  // last dependency
                y.crit_dep = static_cast<int>(e.tid);
                release(d);
            }
        }
    }
}

void Executor::start_transfer(uint32_t tid, double now) {
    Xfer& x = xf_[tid];
    x.start = now;
    if (x.ready_ns < 0) x.ready_ns = 0;
    if (first_send_ns_ < 0) first_send_ns_ = now;
    x.snap.resize(size_t(x.hi - x.lo) * 3);
    for (uint32_t c = x.lo; c < x.hi; ++c)
        for (int k = 0; k < 3; ++k) x.snap[size_t(c - x.lo) * 3 + k] = bit(x.src, c)[k];
}

void Executor::pre_cycle(uint32_t ri) {
    Reticle& ret = *g_.rets_[ri];
    const double now = g_.now_ns(ri);
    drain(now);
    const uint64_t tick = ret.ticks();
    for (uint32_t lc = 0; lc < kCores; ++lc) inj_now_[ri * kCores + lc] = 0;
    for (uint32_t lc = 0; lc < kCores; ++lc) {
        const uint32_t g = ri * kCores + lc;
        auto& act = active_[g];
        if (act.empty()) continue;
        const size_t n = act.size();
        for (size_t k = 0; k < n; ++k) {
            const size_t idx = (rr_[g] + k) % n;
            const uint32_t tid = act[idx];
            Xfer& x = xf_[tid];
            if (tick % x.pk != x.pph) continue;
            // One injection attempt per core per cycle (exist_credit gate would drop a second one anyway).
            R4Global::Live l;
            g_.plan(g, x.dst, l);
            l.ch = 3;
            l.planned = true;  // direct inject: bypasses request-grant (see Rg::ext_take for the hier txbuf guarantee)
            uint32_t& seq = g_.cores_[g].seq;
            const uint32_t txn = (g << 24) | (seq & 0xFFFFFF);
            l.txn = txn;
            l.t_offer = l.t_inj = now;
            if (l.nh) {
                if (!g_.reserve(ri, l.wp[0], 3)) { ++fail_reserve_; break; }
            } else if (!g_.reserve_local(ri, g, x.dst, 3)) {
                ++fail_reserve_;
                break;
            }
            const bool took = !g_.rg_ || g_.rg_->ext_take(ri, l.nh, l.wp[0], l.wp[1]);
            if (!took) {
                if (l.nh) { g_.unreserve(ri, l.wp[0], 3); g_.release_ring(ri, l.wp[0], 3); }
                else g_.unreserve_local(ri, g, x.dst, 3);
                ++fail_reserve_;
                break;
            }
            if (!ret.core_send(lc, 3, g_.target(l, 0), txn, 1)) {
                if (l.nh) { g_.unreserve(ri, l.wp[0], 3); g_.release_ring(ri, l.wp[0], 3); }
                else g_.unreserve_local(ri, g, x.dst, 3);
                if (g_.rg_) g_.rg_->ext_give(ri, l.nh, l.wp[0], l.wp[1]);
                if (tick <= 3) ++fail_warmup_; else ++fail_credit_;  // first cycles: link credits not yet granted
                break;
            }
            ++seq;
            inj_now_[g] = 1;
            if (g_.live_.empty()) g_.last_progress_ns_ = now;
            g_.live_.emplace(txn, l);
            ++g_.injected_;
            ++flits_sent_;
            txn_tid_[txn] = tid;
            if (x.sent == 0) start_transfer(tid, now);
            ++x.sent;
            if (x.sent == x.flits) {
                act.erase(act.begin() + idx);
                rr_[g] = act.empty() ? 0 : idx % act.size();
            } else {
                rr_[g] = (idx + 1) % n;
            }
            break;
        }
    }
}

void Executor::on_flit(double ns, uint32_t txn, uint32_t src, uint32_t dst, double t_inj, const double* enter, const double* pop, uint32_t nh) {
    auto it = txn_tid_.find(txn);
    if (it == txn_tid_.end()) throw std::logic_error("executor: delivery of unknown txn");
    const uint32_t tid = it->second;
    Xfer& x = xf_[tid];
    txn_tid_.erase(it);
    if (x.src != src || x.dst != dst) throw std::logic_error("executor: misdelivered flit");
    const double lat = ns - t_inj;
    double d2d = 0;
    for (uint32_t k = 0; k < nh; ++k) d2d += pop[k] - enter[k];
    x.lat_sum += lat;
    x.lat_min = std::min(x.lat_min, lat);
    x.lat_max = std::max(x.lat_max, lat);
    x.d2d_sum += d2d;
    x.nh = static_cast<uint8_t>(nh);
    ++pair_got_[(uint64_t(src) << 16) | dst];
    last_event_ns_ = ns;
    if (++x.got < x.flits) return;
    x.arrive = ns;
    double done = ns;
    if (x.reduce) {
        const uint32_t cyc = (x.bytes + kReduceBytesPerCycle - 1) / kReduceBytesPerCycle + kReduceFixedCycles;
        const double per = g_.rets_[dst / kCores]->cfg().period_ns;
        done = std::max(ns, unit_free_[dst]) + cyc * per;
        unit_free_[dst] = done;
        reduce_cycles_ += cyc;
    }
    x.complete = done;
    heap_.push({ps(done), tid});
}

void Executor::finalize() {
    auto bad = [&](const std::string& s) { ok_ = false; if (problems_.size() < 20) problems_.push_back(s); };
    if (!finished()) bad("only " + std::to_string(ndone_) + " of " + std::to_string(xf_.size()) + " transfers executed");
    // Bytes per (src,dst) delivered == schedule.
    std::unordered_map<uint64_t, uint64_t> want;
    for (const auto& x : xf_) want[(uint64_t(x.src) << 16) | x.dst] += x.flits;
    if (want.size() != pair_got_.size()) bad("pair count mismatch");
    for (const auto& kv : want) {
        auto it = pair_got_.find(kv.first);
        if (it == pair_got_.end() || it->second != kv.second) bad("pair flit count mismatch " + std::to_string(kv.first >> 16) + "->" + std::to_string(kv.first & 0xFFFF));
    }
    if (!txn_tid_.empty()) bad("flits still in flight");
    auto full = [&](uint32_t core, uint32_t chunk, uint32_t want_core) {  // want_core 0xFFFFFFFF = all
        const uint64_t* b = bit(core, chunk);
        if (want_core != 0xFFFFFFFFu) return b[0] == (want_core / 64 == 0 ? 1ull << (want_core % 64) : 0) && b[1] == (want_core / 64 == 1 ? 1ull << (want_core % 64) : 0) &&
                                              b[2] == (want_core / 64 == 2 ? 1ull << (want_core % 64) : 0);
        return b[0] == ~0ull && b[1] == ~0ull && b[2] == ~0ull;
    };
    uint32_t nbad = 0;
    auto chk = [&](uint32_t core, uint32_t chunk, uint32_t who) {
        if (!full(core, chunk, who) && nbad++ < 5) bad("core " + std::to_string(core) + " chunk " + std::to_string(chunk) + " bitset wrong");
    };
    for (uint32_t g = 0; g < kGlobalCores; ++g)
        for (uint32_t c = 0; c < nchunks_; ++c) {
            if (op_ == "allreduce") chk(g, c, 0xFFFFFFFFu);
            else if (op_ == "reduce") { if (g == root_) chk(g, c, 0xFFFFFFFFu); }
            else if (op_ == "broadcast") chk(g, c, root_);
            else {
                // gather/allgather: chunk c holds the block of the core whose slot is c; any holder must hold exactly that bit.
                if (op_ == "allgather" || g == root_) {
                    uint32_t owner = 0;
                    for (uint32_t k = 0; k < kGlobalCores; ++k) if (slot_[k] == c) owner = k;
                    chk(g, c, owner);
                }
            }
        }
    mix(flits_sent_); mix(fail_credit_); mix(fail_reserve_);
}

void Executor::write(const std::string& dir, double wall_s) const {
    const size_t n = xf_.size();
    // Critical path: follow the last-completing dependency back from the last completion.
    int cur = -1;
    for (size_t i = 0; i < n; ++i)
        if (xf_[i].done && (cur < 0 || xf_[i].complete > xf_[cur].complete)) cur = static_cast<int>(i);
    double cp_wait = 0, cp_ring = 0, cp_d2d = 0, cp_red = 0, cp_gap = 0;
    int cp_len = 0;
    std::vector<uint32_t> path;
    for (int i = cur; i >= 0; i = xf_[i].crit_dep) path.push_back(i);
    for (uint32_t i : path) {
        const Xfer& x = xf_[i];
        ++cp_len;
        cp_gap += x.ready_ns >= 0 ? 0 : 0;
        cp_wait += x.start - std::max(0.0, x.ready_ns);
        const double flight = x.arrive - x.start;
        const double frac = x.lat_sum > 0 ? x.d2d_sum / x.lat_sum : 0;
        cp_d2d += flight * frac;
        cp_ring += flight * (1 - frac);
        cp_red += x.complete - x.arrive;
    }
    const double t0 = path.empty() ? 0 : xf_[path.back()].start;
    const double makespan = last_complete_ns_ - std::max(0.0, first_send_ns_);
    std::vector<double> lats;
    double flit_lat = 0, flit_d2d = 0;
    uint64_t cross_flits = 0, nflits = 0;
    for (const auto& x : xf_) {
        if (!x.done) continue;
        lats.push_back(x.complete - x.start);
        flit_lat += x.lat_sum;
        flit_d2d += x.d2d_sum;
        nflits += x.flits;
        if (x.src / kCores != x.dst / kCores) cross_flits += x.flits;
    }
    std::sort(lats.begin(), lats.end());
    auto q = [&](double p) { return lats.empty() ? 0.0 : lats[size_t(p * (lats.size() - 1))]; };
    std::ostringstream js;
    js << std::setprecision(10);
    js << "{\n  \"op\": \"" << op_ << "\", \"algo\": \"" << algo_ << "\", \"nchunks\": " << nchunks_ << ", \"chunk_bytes\": " << chunk_bytes_
       << ", \"transfers\": " << n << ", \"executed\": " << ndone_ << ", \"flits\": " << nflits << ", \"cross_flits\": " << cross_flits << ",\n"
       << "  \"makespan_ns\": " << makespan << ", \"first_send_ns\": " << first_send_ns_ << ", \"last_complete_ns\": " << last_complete_ns_ << ",\n"
       << "  \"inject_fail_credit\": " << fail_credit_ << ", \"inject_fail_warmup\": " << fail_warmup_ << ", \"inject_fail_reserve\": " << fail_reserve_
       << ", \"inject_fail_total\": " << fail_credit_ + fail_reserve_ << ", \"flits_sent\": " << flits_sent_
       << ", \"reduce_cycles_total\": " << reduce_cycles_ << ",\n"
       << "  \"xfer_latency_ns\": {\"avg\": " << (lats.empty() ? 0.0 : [&] { double s = 0; for (double v : lats) s += v; return s / lats.size(); }())
       << ", \"p50\": " << q(0.5) << ", \"p99\": " << q(0.99) << ", \"max\": " << q(1.0) << "},\n"
       << "  \"flit_latency_ns_avg\": " << (nflits ? flit_lat / nflits : 0.0) << ", \"flit_d2d_ns_avg\": " << (nflits ? flit_d2d / nflits : 0.0) << ",\n"
       << "  \"critical_path\": {\"len\": " << cp_len << ", \"start_ns\": " << t0 << ", \"inject_wait_ns\": " << cp_wait << ", \"ring_ns\": " << cp_ring
       << ", \"d2d_ns\": " << cp_d2d << ", \"reduce_ns\": " << cp_red << ", \"sum_ns\": " << cp_wait + cp_ring + cp_d2d + cp_red << "},\n"
       << "  \"ok\": " << (ok_ ? "true" : "false") << ", \"problems\": [";
    for (size_t i = 0; i < problems_.size(); ++i) js << (i ? ", " : "") << '"' << problems_[i] << '"';
    js << "],\n  \"exec_hash\": \"" << std::hex << hash_ << std::dec << "\", \"wall_s\": " << wall_s << ",\n  \"phases\": [";
    for (size_t p = 0; p < phases_.size(); ++p) {
        double s0 = 1e300, e1 = 0;
        for (uint32_t i = phases_[p].lo; i < phases_[p].hi && i < n; ++i)
            if (xf_[i].done) { s0 = std::min(s0, xf_[i].start); e1 = std::max(e1, xf_[i].complete); }
        js << (p ? "," : "") << "\n    {\"name\": \"" << phases_[p].name << "\", \"transfers\": " << phases_[p].hi - phases_[p].lo
           << ", \"first_start_ns\": " << (s0 > 1e299 ? 0.0 : s0) << ", \"last_complete_ns\": " << e1 << "}";
    }
    js << "\n  ]\n}\n";
    std::ofstream(dir + "/exec.json") << js.str();
    std::ofstream tf(dir + "/transfers.csv");
    tf << "id,src,dst,bytes,op,ready_ns,start_ns,arrive_ns,complete_ns,flit_lat_avg_ns,flit_lat_max_ns,flit_d2d_avg_ns,hops\n";
    for (size_t i = 0; i < n; ++i) {
        const Xfer& x = xf_[i];
        tf << i << ',' << x.src << ',' << x.dst << ',' << x.bytes << ',' << (x.reduce ? "reduce" : "copy") << ',' << x.ready_ns << ',' << x.start << ','
           << x.arrive << ',' << x.complete << ',' << (x.got ? x.lat_sum / x.got : 0.0) << ',' << x.lat_max << ',' << (x.got ? x.d2d_sum / x.got : 0.0)
           << ',' << int(x.nh) << '\n';
    }
}

}  // namespace r4

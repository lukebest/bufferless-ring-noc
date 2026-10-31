// WP0 probe: N independent TMultiRing instances in one process, per-instance clock,
// stepped by one global event-driven driver. Also a library-multicast probe.
// Traffic: each core offers a DAT flit with prob p per cycle to a uniform random other core;
// a txn completes when the DAT flit is pulled at the destination.
#include "TMultiRing.h"
#include "TRingConfig.h"
#include "TNetwork.h"
#include "TRing.h"
#include "TBridge.h"
#include "TCrossStation.h"
#include "TNetworkInterface.h"
#include "CHIPort.h"
#include "ChiModule.h"
#include <chrono>
#include <cmath>
#include <deque>
#include <iostream>
#include <memory>
#include <string>
#include <vector>

using namespace totem_v2_chi_ring;
using namespace chi_interface;
using soc_platform::DIE_TYPE;

static constexpr uint32_t kCores = 48;
static constexpr uint32_t kRecvFifo = 2;

struct Node {
    chi_public_modules::ChiModule mod;
    uint32_t raw = 0, encoded = 0;
    explicit Node(std::string n) : mod(std::move(n)) {}
};

struct Inst {
    std::string name;
    double period = 0.5;
    double time = 0.0;  // this instance's private socTime
    uint64_t ticks = 0;
    TSocCfg cfg;
    std::vector<DIE_TYPE> die_types;
    std::unique_ptr<TMultiRing> noc;
    std::vector<std::unique_ptr<Node>> nodes;
    uint64_t rng[kCores];
    std::deque<uint32_t> waiting[kCores];
    std::vector<uint64_t> gen;  // txn -> inject tick
    uint64_t completed = 0, lat_sum = 0, offered = 0;
    uint64_t core_done[kCores] = {}, core_lat[kCores] = {};
    double prob = 0.1;
    uint32_t mc_received = 0;
    std::vector<std::pair<uint32_t, uint64_t>> mc_log;  // (core, tick)

    void build(const std::string& cfg_root, uint64_t seed) {
        die_types.assign(kDieIdLimit, DIE_TYPE::UT_DIE);
        die_types[0] = DIE_TYPE::AI_TOP_DIE;
        const std::string param = cfg_root + "/parameter_3ddram/";
        cfg.bind(0, 0, DIE_TYPE::AI_TOP_DIE, param, period, 2.0, &die_types);
        cfg.m_pSocTime = &time;  // KEY: private clock instead of global g_soc_time
        noc = std::make_unique<TMultiRing>(name, param + "ring_cfg/manyring.csv", &cfg);
        const std::vector<uint32_t> subs = {1, 1, 1, 1};
        for (const auto& kv : noc->m_portIdToChiId) {
            auto node = std::make_unique<Node>(name + "_aic" + std::to_string(cfg.m_pDaw->getPortId(kv.first)));
            node->raw = cfg.m_pDaw->getPortId(kv.first);
            node->encoded = kv.first;
            node->mod.initial_ports(1, 0, subs);
            auto* port = node->mod.get_chi_port(0);
            for (uint32_t ch = 0; ch < 4; ++ch) port->configure_receive_capacity(static_cast<EChannelType>(ch), kRecvFifo, 0);
            noc->connectDevice(port, kv.first, 1, AIC, false);
            nodes.push_back(std::move(node));
        }
        for (auto* bridge : noc->m_manyBridgeList) {
            if (!bridge) continue;
            for (uint32_t ch = 0; ch < 4; ++ch) {
                auto channel = static_cast<EChannelType>(ch);
                uint32_t cap = 1;
                if (!bridge->NIs.empty() && ch < bridge->NIs[0].size() && !bridge->NIs[0][ch].empty() && bridge->NIs[0][ch][0])
                    cap = std::max<uint32_t>(1, bridge->NIs[0][ch][0]->getCreditNum());
                for (uint32_t sub = 0; sub < bridge->get_chi_port(0)->sub_count(channel); ++sub)
                    bridge->get_chi_port(0)->configure_receive_capacity(channel, cap, sub);
            }
        }
        std::sort(nodes.begin(), nodes.end(), [](const auto& a, const auto& b) { return a->raw < b->raw; });
        for (auto* ring : noc->m_ringList)
            for (uint32_t ch = 0; ch < 4; ++ch)
                for (auto* net : ring->m_networkList.at(ch))
                    for (auto* cs : net->m_csList)
                        for (auto* ni : cs->m_niList)
                            if (ni) ni->m_injectFailByFc = false;
        for (uint32_t i = 0; i < kCores; ++i) rng[i] = seed * 0x9E3779B97F4A7C15ull + i * 0xBF58476D1CE4E5B9ull + 1;
    }

    bool bern(uint32_t c) {
        rng[c] ^= rng[c] << 7;
        rng[c] ^= rng[c] >> 9;
        rng[c] ^= rng[c] << 8;
        return (rng[c] >> 11) * (1.0 / 9007199254740992.0) < prob;
    }
    uint32_t pick(uint32_t s) {
        uint32_t d;
        do {
            rng[s] = rng[s] * 6364136223846793005ull + 1;
            d = rng[s] % kCores;
        } while (d == s);
        return d;
    }
    void send(uint32_t src, uint32_t dst) {
        auto* port = nodes[src]->mod.get_chi_port(0);
        if (!port->exist_credit(Dat_CHANNEL, 0)) return;
        CHIDatInfo f;
        f.flit_srcid = cfg.catDiePortId(src);
        f.flit_tgtid = cfg.catDiePortId(dst);
        f.flit_txnid = static_cast<uint32_t>(gen.size());
        f.flit_opcode = 1;
        f.flit_paid = 1;
        port->send_flit(Dat_CHANNEL, f, 0);
        gen.push_back(ticks);
        waiting[src].pop_front();
    }
    void step() {
        time += period;  // identical accumulation to the library's ringTime_work += period
        ++ticks;
        for (auto& n : nodes) {
            auto* port = n->mod.get_chi_port(0);
            for (uint32_t ch = 0; ch < 4; ++ch) {
                auto c = static_cast<EChannelType>(ch);
                while (port->outstanding_reservations(c, 0) < kRecvFifo && port->credit_room(c, 0) > 0) port->send_credit(c, 0);
            }
        }
        if (prob > 0) {
            for (uint32_t s = 0; s < kCores; ++s) {
                if (waiting[s].empty() && bern(s)) {
                    waiting[s].push_back(pick(s));
                    ++offered;
                }
                if (!waiting[s].empty()) send(s, waiting[s].front());
            }
        }
        CHIPort::commit_all();
        for (auto* r : noc->m_ringList) r->work();
        for (auto* b : noc->m_manyBridgeList) b->work();
        for (auto* r : noc->m_ringList) r->xfer();
        for (auto* b : noc->m_manyBridgeList) b->xfer();
        CHIPort::commit_all();
        for (auto& n : nodes) {
            auto* port = n->mod.get_chi_port(0);
            for (uint32_t k = 0; k < 2; ++k) {
                if (!port->check_flit(Dat_CHANNEL, 0)) break;
                CHIDatInfo f;
                if (!port->get_flit(Dat_CHANNEL, &f, 0)) break;
                if (f.flit_opcode == 9) {
                    mc_log.emplace_back(n->raw, ticks);
                    ++mc_received;
                    continue;
                }
                uint32_t src = cfg.m_pDaw->getPortId(f.flit_srcid);
                uint64_t lat = ticks - gen.at(f.flit_txnid);
                ++completed;
                lat_sum += lat;
                ++core_done[src];
                core_lat[src] += lat;
            }
        }
    }
    uint64_t checksum() const {
        uint64_t h = 1469598103934665603ull;
        auto mix = [&](uint64_t v) { h ^= v; h *= 1099511628211ull; };
        for (uint32_t i = 0; i < kCores; ++i) {
            mix(core_done[i]);
            mix(core_lat[i]);
        }
        mix(completed);
        mix(lat_sum);
        mix(gen.size());
        return h;
    }
};

// Global event-driven driver: t = min(next edge); step every domain whose edge == t.
static void drive(std::vector<Inst*>& v, double t_end) {
    const double eps = 1e-9;
    while (true) {
        double t = 1e300;
        for (auto* i : v) t = std::min(t, i->time + i->period);
        if (t > t_end + eps) break;
        for (auto* i : v)
            if (std::fabs(i->time + i->period - t) < eps) i->step();
    }
}

static void report(const char* tag, Inst& i) {
    std::cout << tag << " " << i.name << " period " << i.period << " cycles " << i.ticks << " offered " << i.offered
              << " completed " << i.completed << " avg_lat " << (i.completed ? double(i.lat_sum) / i.completed : 0.0)
              << " checksum " << std::hex << i.checksum() << std::dec << std::endl;
}

static int mode_multi(const std::string& cfg, uint32_t cycles) {
    const double p0 = 0.5;
    const double t_end = cycles * p0 + 1e-6;
    using clk = std::chrono::steady_clock;
    auto a = std::make_unique<Inst>();
    a->name = "single";
    a->period = p0;
    a->prob = 0.1;
    auto w0 = clk::now();
    a->build(cfg, 7);
    std::vector<Inst*> v{a.get()};
    auto w1 = clk::now();
    drive(v, t_end);
    auto w2 = clk::now();
    report("[single]", *a);
    std::cout << "build_s " << std::chrono::duration<double>(w1 - w0).count() << " run_s "
              << std::chrono::duration<double>(w2 - w1).count() << std::endl;
    const uint64_t ref = a->checksum();
    const uint64_t ref_done = a->completed;
    a.reset();
    // four instances, same period, same seed (names differ)
    std::vector<std::unique_ptr<Inst>> four;
    std::vector<Inst*> pv;
    for (int k = 0; k < 4; ++k) {
        four.push_back(std::make_unique<Inst>());
        four[k]->name = "r" + std::to_string(k);
        four[k]->period = p0;
        four[k]->prob = 0.1;
        four[k]->build(cfg, 7);
        pv.push_back(four[k].get());
    }
    auto w3 = clk::now();
    if (getenv("SEQ")) { for (auto* i : pv) { std::vector<Inst*> one{i}; drive(one, t_end); } } else drive(pv, t_end);
    auto w4 = clk::now();
    bool ok = true;
    for (auto* i : pv) {
        report("[same-period]", *i);
        ok = ok && i->checksum() == ref && i->completed == ref_done;
    }
    std::cout << "same_period_all_match_single " << (ok ? "YES" : "NO") << " run4_s "
              << std::chrono::duration<double>(w4 - w3).count() << std::endl;
    four.clear();
    // different periods
    const double periods[4] = {0.5, 0.5 / 0.9, 0.5 / 0.8, 0.5};
    std::vector<std::unique_ptr<Inst>> mix;
    std::vector<Inst*> mv;
    for (int k = 0; k < 4; ++k) {
        mix.push_back(std::make_unique<Inst>());
        mix[k]->name = "m" + std::to_string(k);
        mix[k]->period = periods[k];
        mix[k]->prob = 0.1;
        mix[k]->build(cfg, 7);
        mv.push_back(mix[k].get());
    }
    drive(mv, t_end);
    for (auto* i : mv) report("[mixed-clock]", *i);
    std::cout << "mixed_m0_matches_single " << (mix[0]->checksum() == ref ? "YES" : "NO") << " mixed_m3_matches_single "
              << (mix[3]->checksum() == ref ? "YES" : "NO") << std::endl;
    for (int k = 1; k < 3; ++k)
        std::cout << "cycle_ratio m" << k << " " << double(mix[k]->ticks) / mix[0]->ticks << " expected "
                  << periods[0] / periods[k] << std::endl;
    return ok ? 0 : 1;
}

// Multicast probe: one DAT flit with ctrl.m_isCoalesceSucc from core `src` to the other cores of one H ring.
static int mode_mcast(const std::string& cfg, uint32_t src, uint32_t row) {
    Inst a;
    a.name = "mc";
    a.period = 0.5;
    a.prob = 0;
    a.build(cfg, 1);
    std::vector<uint32_t> tgts;
    for (uint32_t c = 0; c < 8; ++c) {
        uint32_t id = row * 8 + c;
        if (id != src) tgts.push_back(id);
    }
    auto* port = a.nodes[src]->mod.get_chi_port(0);
    for (int i = 0; i < 4; ++i) a.step();
    CHIDatInfo f;
    f.flit_srcid = a.cfg.catDiePortId(src);
    f.flit_tgtid = a.cfg.catDiePortId(getenv("TGTBACK") ? tgts.back() : tgts.front());
    f.flit_txnid = 100;
    f.flit_opcode = 9;
    f.flit_paid = 1;
    f.ctrl.m_isCoalesceSucc = true;
    f.ctrl.m_broadcastGrpNum = 1;
    f.ctrl.m_broadcastTgtList = {{}};
    f.ctrl.m_broadcastTxnList = {{}};
    f.ctrl.m_broadcastTimestampList = {{}};
    for (auto t : tgts) {
        f.ctrl.m_broadcastTgtList[0].push_back(a.cfg.catDiePortId(t));
        f.ctrl.m_broadcastTxnList[0].push_back(100 + t);
        f.ctrl.m_broadcastTimestampList[0].push_back(nullptr);
    }
    if (!port->exist_credit(Dat_CHANNEL, 0)) {
        std::cout << "no credit" << std::endl;
        return 2;
    }
    port->send_flit(Dat_CHANNEL, f, 0);
    uint64_t t0 = a.ticks;
    for (int i = 0; i < 400; ++i) a.step();
    std::cout << "[mcast] src " << src << " row " << row << " targets " << tgts.size() << " received " << a.mc_received
              << std::endl;
    for (auto& e : a.mc_log) std::cout << "  core " << e.first << " latency " << e.second - t0 << std::endl;
    return a.mc_received == tgts.size() ? 0 : 1;
}

int main(int argc, char** argv) {
    std::string mode = argc > 1 ? argv[1] : "multi";
    std::string cfg = argc > 2 ? argv[2] : "";
    if (mode == "multi") return mode_multi(cfg, argc > 3 ? std::stoul(argv[3]) : 20000);
    if (mode == "mcast") return mode_mcast(cfg, argc > 3 ? std::stoul(argv[3]) : 2, argc > 4 ? std::stoul(argv[4]) : 0);
    return 2;
}

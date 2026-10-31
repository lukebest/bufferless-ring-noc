#include "reticle.h"
#include "TBridge.h"
#include "TNetworkInterface.h"
#include <algorithm>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <sstream>
#include "TReserveState.h"
#include <map>
#include <stdexcept>

namespace r4 {
using namespace totem_v2_chi_ring;
using namespace chi_interface;

// Per-reticle copy of Soc3d::build/connect/step for the doc scheme. Same order of
// operations as soc3d.cpp so that --reticles 1 reproduces its results.
void Reticle::build() {
    die_types_.assign(chi_interface::kDieIdLimit, soc_platform::DIE_TYPE::UT_DIE);
    die_types_[0] = soc_platform::DIE_TYPE::AI_TOP_DIE;
    const std::string param = c_.config_root + "/parameter_3ddram/";
    cfg_.bind(0, 0, soc_platform::DIE_TYPE::AI_TOP_DIE, param, c_.period_ns, 2.0, &die_types_);
    cfg_.m_pSocTime = &time_;  // after bind(): bind resets it to the global g_soc_time
    std::ifstream off(param + "ring_cfg/cs_offset.txt");
    if (off) off >> cs_off_h_ >> cs_off_v_;
    const std::string many = param + "ring_cfg/manyring.csv";
    noc_ = std::make_unique<TMultiRing>(c_.prefix, many, &cfg_);
    connect();
}

void Reticle::connect() {
    const std::vector<uint32_t> subs = {1, 1, 1, 1};
    std::vector<std::unique_ptr<Node>> all;
    for (const auto& kv : noc_->m_portIdToChiId) {
        uint32_t encoded = kv.first;
        uint32_t raw = cfg_.m_pDaw->getPortId(encoded);
        auto node = std::make_unique<Node>(c_.prefix + "_aic" + std::to_string(raw));
        node->raw = raw;
        node->encoded = encoded;
        node->mod.initial_ports(1, 0, subs);
        auto* port = node->mod.get_chi_port(0);
        for (uint32_t ch = 0; ch < 4; ++ch)
            port->configure_receive_capacity(static_cast<EChannelType>(ch), kRecvFifo, 0);
        noc_->connectDevice(port, encoded, 1, chi_interface::AIC, false);
        all.push_back(std::move(node));
    }
    // Two-attachment cores live in m_manyBridgeList; single-attachment D2D nodes in
    // m_bridgeList (the ring steps those itself). Both need the receive capacity set.
    std::vector<TBridge*> bridges(noc_->m_manyBridgeList.begin(), noc_->m_manyBridgeList.end());
    bridges.insert(bridges.end(), noc_->m_bridgeList.begin(), noc_->m_bridgeList.end());
    for (auto* bridge : bridges) {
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
    std::sort(all.begin(), all.end(), [](const auto& a, const auto& b) { return a->raw < b->raw; });
    for (auto& n : all) {
        if (n->raw < kCores) nodes_.push_back(std::move(n));
        else d2d_.push_back(std::move(n));
    }
    if (nodes_.size() != kCores) throw std::runtime_error("expected 48 core ports");
    if (!d2d_.empty() && d2d_.size() != kD2dPorts) throw std::runtime_error("expected 14 D2D ports");
    for (size_t i = 0; i < d2d_.size(); ++i)
        if (d2d_[i]->raw != kD2dPortBase + i) throw std::runtime_error("unexpected D2D port id");
    clear_fc();
    for (uint32_t i = 0; i < kCores; ++i) {
        cores_[i].rng = c_.inject_seed * 0x9E3779B97F4A7C15ull + i * 0xBF58476D1CE4E5B9ull + 1;
        cores_[i].hotspot_src = false;
    }
    if (c_.pattern == Pattern::Hotspot) {
        uint32_t n = 0;
        for (uint32_t i = 0; i < kCores && n < c_.hotspot_sources; ++i) {
            if (i == c_.hotspot_vault) continue;
            cores_[i].hotspot_src = true;
            ++n;
        }
    }
}

void Reticle::clear_fc() {
    for (auto* ring : noc_->m_ringList) {
        for (uint32_t ch = 0; ch < 4; ++ch) {
            for (auto* net : ring->m_networkList.at(ch)) {
                for (auto* cs : net->m_csList) {
                    for (auto* ni : cs->m_niList)
                        if (ni) ni->m_injectFailByFc = false;
                }
            }
        }
    }
}

bool Reticle::bernoulli(CoreState& c, double p) {
    c.rng ^= c.rng << 7;
    c.rng ^= c.rng >> 9;
    c.rng ^= c.rng << 8;
    double u = (c.rng >> 11) * (1.0 / 9007199254740992.0);
    return u < p;
}

uint32_t Reticle::pick_dst(uint32_t src) {
    if (cores_[src].hotspot_src) return c_.hotspot_vault;
    uint32_t dst = src;
    do {
        cores_[src].rng = cores_[src].rng * 6364136223846793005ull + 1;
        dst = static_cast<uint32_t>(cores_[src].rng % kCores);
    } while (dst == src);
    return dst;
}

bool Reticle::send_request(uint32_t src, uint32_t dst, uint64_t offer_cycle) {
    auto* port = nodes_.at(src)->mod.get_chi_port(0);
    const bool read = c_.op == Op::Read;
    const auto ch = read ? Req_CHANNEL : Dat_CHANNEL;
    if (!port->exist_credit(ch, 0)) {
        ++blocked_;
        return false;
    }
    if (read) {
        CHIReqInfo f;
        f.flit_srcid = encode(src);
        f.flit_tgtid = encode(dst);
        f.flit_txnid = next_txn_;
        f.flit_opcode = 0;
        f.flit_paid = 1;
        port->send_flit(Req_CHANNEL, f, 0);
    } else {
        CHIDatInfo f;
        f.flit_srcid = encode(src);
        f.flit_tgtid = encode(dst);
        f.flit_txnid = next_txn_;
        f.flit_opcode = 1;
        f.flit_paid = 1;
        port->send_flit(Dat_CHANNEL, f, 0);
    }
    Live live;
    live.src = src;
    live.dst = dst;
    live.txn = next_txn_++;
    live.gen = ticks_;
    live.offered = offer_cycle;
    live_.push_back(live);
    ++accepted_;
    ++cores_[src].inflight;
    ++cores_[src].generated;
    if (cores_[src].first_inject == ~0ull) cores_[src].first_inject = ticks_;
    return true;
}

void Reticle::inject() {
    for (uint32_t src = 0; src < kCores; ++src) {
        auto& c = cores_[src];
        const bool counting = !c_.open_loop || ticks_ >= c_.warmup;
        if (c.waiting.empty()) {
            bool want = false;
            if (c_.open_loop) {
                want = bernoulli(c, c_.inject_prob);
            } else if (c.generated < c_.txns_per_core && c.inflight < c_.window) {
                want = true;
            }
            if (want) {
                if (counting) ++offered_;
                CoreState::Pending pending;
                pending.dst = pick_dst(src);
                pending.offer_cycle = ticks_;
                c.waiting.push_back(pending);
            }
        } else if (c_.open_loop && bernoulli(c, c_.inject_prob)) {
            // One pending_unicast. Extra offers are counted and dropped.
            if (counting) ++offered_;
        }
        if (!c.waiting.empty()) {
            const auto& pending = c.waiting.front();
            if (send_request(src, pending.dst, pending.offer_cycle)) c.waiting.pop_front();
        }
    }
}

void Reticle::finish_one(uint32_t txn) {
    auto it = std::find_if(live_.begin(), live_.end(), [&](const Live& l) { return l.txn == txn; });
    if (it == live_.end()) return;
    last_progress_ = ticks_;
    uint32_t lat = ticks_ >= it->gen ? static_cast<uint32_t>(ticks_ - it->gen) : 0;
    uint32_t lat_offer = ticks_ >= it->offered ? static_cast<uint32_t>(ticks_ - it->offered) : 0;
    Completion rec;
    rec.cycle = ticks_;
    rec.src = it->src;
    rec.dst = it->dst;
    rec.lat = lat;
    rec.lat_offer = lat_offer;
    rec.hotspot_src = cores_[it->src].hotspot_src;
    if (!c_.open_loop || ticks_ > c_.warmup) {
        done_.push_back(rec);
        ++completed_;
        ++measure_done_;
        measure_lat_ += lat;
        measure_lat_offer_ += lat_offer;
        cores_[it->src].lat_sum += lat;
        cores_[it->src].last_complete = ticks_;
    }
    if (cores_[it->src].inflight) cores_[it->src].inflight--;
    cores_[it->src].completed++;
    live_.erase(it);
}

void Reticle::pull() {
    if (c_.external) {
        pull_external();
        pull_d2d();
        return;
    }
    const EChannelType recv_ch = c_.op == Op::Read ? Req_CHANNEL : Dat_CHANNEL;
    for (auto& node : nodes_) {
        auto* port = node->mod.get_chi_port(0);
        uint32_t pulled[4] = {};
        auto take = [&](EChannelType ch) {
            if (pulled[ch] >= kPullPerCycle) return;
            if (ch == recv_ch && staging_[node->raw].size() >= kStaging) return;
            if (!port->check_flit(ch, 0)) return;
            if (ch == Req_CHANNEL) {
                CHIReqInfo f;
                if (!port->get_flit(ch, &f, 0)) return;
                VaultItem item;
                item.src = cfg_.m_pDaw->getPortId(f.flit_srcid);
                item.txn = f.flit_txnid;
                item.is_dat = false;
                // A write ack arriving at the requester completes the write.
                if (f.flit_opcode == 3 && item.src != node->raw) {
                    finish_one(item.txn);
                } else if (c_.op == Op::Read && node->raw != item.src) {
                    staging_[node->raw].push_back(item);
                } else if (f.flit_opcode == 3) {
                    finish_one(item.txn);
                }
            } else if (ch == Dat_CHANNEL) {
                CHIDatInfo f;
                if (!port->get_flit(ch, &f, 0)) return;
                VaultItem item;
                item.src = cfg_.m_pDaw->getPortId(f.flit_srcid);
                item.txn = f.flit_txnid;
                item.is_dat = true;
                if (c_.op == Op::Read && f.flit_opcode == 2) finish_one(item.txn);
                else staging_[node->raw].push_back(item);
            }
            ++pulled[ch];
            if (ch == recv_ch) ingress_req_[node->raw]++;
        };
        // Receive FIFO -> SRAM moves up to kPullPerCycle packets per channel per cycle.
        for (uint32_t k = 0; k < kPullPerCycle; ++k) {
            take(Req_CHANNEL);
            take(Dat_CHANNEL);
        }
    }
    pull_d2d();
}

// External mode: every flit that reaches a core is handed to the harness.
void Reticle::pull_external() {
    const bool ep = c_.ep_fifo || c_.ep_drain > 0;
    for (auto& node : nodes_) {
        auto* port = node->mod.get_chi_port(0);
        auto& q = ep_q_[node->raw];
        for (uint32_t ch = 0; ch < 4; ++ch) {
            auto channel = static_cast<EChannelType>(ch);
            for (uint32_t k = 0; k < kPullPerCycle && port->check_flit(channel, 0); ++k) {
                // Full endpoint FIFO: the flit stays in the CHIPort receive queue, its credit is not returned and the
                // ring cannot eject further flits (they circulate).
                if (ep && c_.ep_fifo && q.size() >= c_.ep_fifo) break;
                CHIFlitFields f;
                bool ok = false;
                if (ch == Req_CHANNEL) { CHIReqInfo x; ok = port->get_flit(channel, &x, 0); f = x; }
                else if (ch == Rsp_CHANNEL) { CHIRspInfo x; ok = port->get_flit(channel, &x, 0); f = x; }
                else if (ch == Snp_CHANNEL) { CHISnpInfo x; ok = port->get_flit(channel, &x, 0); f = x; }
                else { CHIDatInfo x; ok = port->get_flit(channel, &x, 0); f = x; }
                if (!ok) break;
                D2dFlit d;
                d.channel = ch;
                d.src = f.flit_srcid;
                d.tgt = f.flit_tgtid;
                d.txn = f.flit_txnid;
                d.opcode = f.flit_opcode;
                d.cycle = ticks_;
                if (!ep) { if (on_core_rx) on_core_rx(node->raw, d); }
                else q.push_back(d);
            }
        }
        if (!ep) continue;
        ep_max_ = std::max<uint64_t>(ep_max_, q.size());
        if (c_.ep_drain > 0) {  // SRAM staging drain: ep_drain flits per cycle (fractional rates accumulate)
            double& acc = ep_acc_[node->raw];
            acc = std::min(acc + c_.ep_drain, c_.ep_drain + 1.0);
            while (acc >= 1.0 && !q.empty()) {
                if (on_core_rx) on_core_rx(node->raw, q.front());
                q.pop_front();
                acc -= 1.0;
            }
        } else {
            while (!q.empty()) { if (on_core_rx) on_core_rx(node->raw, q.front()); q.pop_front(); }
        }
    }
}

bool Reticle::core_send(uint32_t core, uint32_t ch_i, uint32_t tgt, uint32_t txn, uint32_t opcode) {
    auto* port = nodes_.at(core)->mod.get_chi_port(0);
    auto ch = static_cast<EChannelType>(ch_i);
    if (!port->exist_credit(ch, 0)) return false;
    auto fill = [&](auto& f) {
        f.flit_srcid = encode(core);
        f.flit_tgtid = encode(tgt);
        f.flit_txnid = txn;
        f.flit_opcode = opcode;
        f.flit_paid = 1;
        port->send_flit(ch, f, 0);
    };
    if (ch == Req_CHANNEL) { CHIReqInfo f; fill(f); }
    else if (ch == Rsp_CHANNEL) { CHIRspInfo f; fill(f); }
    else if (ch == Snp_CHANNEL) { CHISnpInfo f; fill(f); }
    else { CHIDatInfo f; fill(f); }
    return true;
}

// D2D nodes: eject into the harness queue while the harness has credit. With no
// credit the flit stays in the CHIPort receive queue, the ring eject path fills up,
// and further flits keep circulating (bufferless back-pressure).
void Reticle::pull_d2d() {
    for (auto& node : d2d_) {
        auto* port = node->mod.get_chi_port(0);
        for (uint32_t ch = 0; ch < 4; ++ch) {
            auto channel = static_cast<EChannelType>(ch);
            for (uint32_t k = 0; k < kPullPerCycle && node->credit[ch] > 0 && port->check_flit(channel, 0); ++k) {
                CHIFlitFields f;
                bool ok = false;
                if (ch == Req_CHANNEL) { CHIReqInfo x; ok = port->get_flit(channel, &x, 0); f = x; }
                else if (ch == Rsp_CHANNEL) { CHIRspInfo x; ok = port->get_flit(channel, &x, 0); f = x; }
                else if (ch == Snp_CHANNEL) { CHISnpInfo x; ok = port->get_flit(channel, &x, 0); f = x; }
                else { CHIDatInfo x; ok = port->get_flit(channel, &x, 0); f = x; }
                if (!ok) break;
                D2dFlit d;
                d.channel = ch;
                d.src = f.flit_srcid;
                d.tgt = f.flit_tgtid;
                d.txn = f.flit_txnid;
                d.opcode = f.flit_opcode;
                d.cycle = ticks_;
                node->rx.push_back(d);
                --node->credit[ch];
            }
        }
    }
}

uint64_t Reticle::eject_fail() const {
    if (ej_cnt_.empty()) {  // --- workload --- the counter addresses are fixed after build; summing them directly skips the ring walk
        auto& self = const_cast<Reticle*>(this)->ej_cnt_;
        for (auto* ring : noc_->m_ringList)
            for (uint32_t ch = 0; ch < 4; ++ch)
                for (auto* c : ring->m_networkList.at(ch).at(0)->m_csList)
                    if (c->m_pCsHighWay)
                        for (auto& v : c->m_pCsHighWay->m_outputFailCntList)
                            for (uint64_t& x : v) self.push_back(&x);
    }
    uint64_t n = 0;
    for (uint64_t* p : ej_cnt_) n += *p;
    return n;
}

// One entry per ring on channel ch. flit_hops is the library's count of valid flits a crossbar handed to the
// highway: each such flit occupies one slot for one cycle, so the sum over a ring is the flit-hops it carried.
// eject_fail is the same counter eject_fail() sums, split per ring.
std::vector<Reticle::RingUse> Reticle::ring_use(uint32_t ch) const {
    std::vector<RingUse> out;
    for (auto* ring : noc_->m_ringList) {
        RingUse u;
        u.id = ring->m_ringId;
        u.horiz = noc_->isHRing(u.id);
        for (auto* c : ring->m_networkList.at(ch).at(0)->m_csList) {
            auto* hw = c->m_pCsHighWay;
            if (!hw) continue;
            for (const auto& b : hw->m_highWayBuf) u.slots += static_cast<uint32_t>(b.capacity());
            for (uint64_t n : hw->m_highWayVailBusyList) u.flit_hops += n;
            for (const auto& v : hw->m_outputFailCntList)
                for (uint64_t n : v) u.eject_fail += n;
        }
        out.push_back(u);
    }
    return out;
}

void Reticle::reset_ring_use(uint32_t ch) {
    for (auto* ring : noc_->m_ringList)
        for (auto* c : ring->m_networkList.at(ch).at(0)->m_csList) {
            auto* hw = c->m_pCsHighWay;
            if (!hw) continue;
            for (uint64_t& n : hw->m_highWayVailBusyList) n = 0;
            for (auto& v : hw->m_outputFailCntList)
                for (uint64_t& n : v) n = 0;
        }
}

// Flits held in a node output buffer on this channel: the node has accepted them and no ring slot has
// taken them yet. Read straight from the buffer rather than from a counter, so it cannot drift.
uint64_t Reticle::node_queued(uint32_t ch) const {
    // A corner node is one station on each of two rings, and both highways point at the same interface, so a
    // pointer is counted once. The buffer holds flits the node accepted and no ring slot has taken yet.
    std::vector<const TNetworkInterfaceBase*> seen;
    uint64_t n = 0;
    for (auto* ring : noc_->m_ringList)
        for (auto* c : ring->m_networkList.at(ch).at(0)->m_csList) {
            auto* hw = c->m_pCsHighWay;
            if (!hw) continue;
            for (auto* ni : hw->m_linkNi) {
                if (!ni || std::find(seen.begin(), seen.end(), ni) != seen.end()) continue;
                seen.push_back(ni);
                n += ni->m_currOutputBufOccu;
            }
        }
    return n;
}

// Smallest total highway-buffer capacity (flit slots) over the rings of channel ch.
uint32_t Reticle::ring_slots(uint32_t ch) const {
    uint32_t best = 0;
    for (auto* ring : noc_->m_ringList) {
        uint32_t cap = 0;
        for (auto* c : ring->m_networkList.at(ch).at(0)->m_csList)
            if (c->m_pCsHighWay)
                for (auto& b : c->m_pCsHighWay->m_highWayBuf) cap += static_cast<uint32_t>(b.capacity());
        if (cap && (!best || cap < best)) best = cap;
    }
    return best;
}

std::string Reticle::d2d_dbg(uint32_t port_id) const {
    auto* port = d2d_.at(port_id - kD2dPortBase)->mod.get_chi_port(0);
    std::ostringstream os;
    for (auto* b : noc_->m_bridgeList) {
        if (!b || cfg_.m_pDaw->getPortId(b->m_portId) != port_id) continue;
        auto* ni = b->NIs[0][3][0];
        os << " NI3[out " << ni->m_outputBufList.size() << "/" << ni->m_outputBufList.capacity() << " resv " << ni->getReserveState()->getReservedSlots() << " outfull " << ni->m_isOutFull << " todev " << b->m_flitToDevice[3][0][0].size() << "/" << b->m_flitToDevice[3][0][0].capacity() << " crd " << b->m_credits[3][0] << " sent " << b->m_credits_sent[3][0] << " rcvd " << b->m_credits_rcvd[3][0] << "]";
    }
    for (uint32_t ch = 0; ch < 4; ++ch) {
        auto c = static_cast<EChannelType>(ch);
        os << " ch" << ch << "[txcr " << port->peek_credit(c, 0) << " ready " << port->ready_count(c, 0) << " outst " << port->outstanding_reservations(c, 0) << "]";
    }
    return os.str();
}

bool Reticle::d2d_inject(uint32_t port_id, uint32_t channel, uint32_t tgt_core, uint32_t txn, uint32_t opcode) {
    auto& node = d2d_.at(port_id - kD2dPortBase);
    auto* port = node->mod.get_chi_port(0);
    auto ch = static_cast<EChannelType>(channel);
    if (!port->exist_credit(ch, 0)) return false;
    auto fill = [&](auto& f) {
        f.flit_srcid = encode(port_id);
        f.flit_tgtid = encode(tgt_core);
        f.flit_txnid = txn;
        f.flit_opcode = opcode;
        f.flit_paid = 1;
        port->send_flit(ch, f, 0);
    };
    if (ch == Req_CHANNEL) { CHIReqInfo f; fill(f); }
    else if (ch == Rsp_CHANNEL) { CHIRspInfo f; fill(f); }
    else if (ch == Snp_CHANNEL) { CHISnpInfo f; fill(f); }
    else { CHIDatInfo f; fill(f); }
    return true;
}

void Reticle::vaults() {
    const bool read_data = c_.op == Op::Read;
    const auto ch = read_data ? Dat_CHANNEL : Req_CHANNEL;
    for (uint32_t id = 0; id < kCores; ++id) {
        auto* port = nodes_.at(id)->mod.get_chi_port(0);
        uint32_t in_budget = kVaultBw;
        while (in_budget && !staging_[id].empty()) {
            // Ideal DRAM: 40-cycle pipeline, 2 txn/cycle in. A txn is admitted only if it is
            // guaranteed a response slot, so storage is the pipeline plus the response queue.
            if (vault_[id].size() + resp_[id].size() >= kVaultInflight) {
                ++vault_stall_;
                break;
            }
            auto item = staging_[id].front();
            staging_[id].pop_front();
            item.ready = ticks_ + kVaultLat;
            vault_[id].push_back(item);
            --in_budget;
        }
        while (!vault_[id].empty() && vault_[id].front().ready <= ticks_) {
            resp_[id].push_back(vault_[id].front());
            vault_[id].pop_front();
        }
        if (id == c_.hotspot_vault) {
            hot_resp_occ_ += resp_[id].size();
            if (!resp_[id].empty() && !port->exist_credit(c_.op == Op::Read ? Dat_CHANNEL : Req_CHANNEL, 0)) ++hot_resp_nocrd_;
            if (resp_[id].empty()) ++hot_resp_empty_;
        }
        uint32_t sent = 0;
        while (sent < kVaultBw && !resp_[id].empty()) {
            auto item = resp_[id].front();
            if (!port->exist_credit(ch, 0)) break;
            if (read_data) {
                CHIDatInfo f;
                f.flit_srcid = encode(id);
                f.flit_tgtid = encode(item.src);
                f.flit_txnid = item.txn;
                f.flit_opcode = 2;
                f.flit_paid = 1;
                port->send_flit(Dat_CHANNEL, f, 0);
            } else {
                CHIReqInfo f;
                f.flit_srcid = encode(id);
                f.flit_tgtid = encode(item.src);
                f.flit_txnid = item.txn;
                f.flit_opcode = 3;
                f.flit_paid = 1;
                port->send_flit(Req_CHANNEL, f, 0);
            }
            resp_[id].pop_front();
            egress_resp_[id]++;
            ++sent;
        }
    }
}

void Reticle::sample_highway() {
    for (uint32_t ch : {static_cast<uint32_t>(Req_CHANNEL), static_cast<uint32_t>(Dat_CHANNEL)}) {
        for (auto* ring : noc_->m_ringList) {
            auto* net = ring->m_networkList.at(ch).at(0);
            for (auto* cs : net->m_csList) {
                auto* hw = cs->m_pCsHighWay;
                if (!hw) continue;
                for (uint32_t dir = 0; dir < 2 && dir < hw->m_highWayBuf.size(); ++dir) {
                    hw_cap_sum_ += hw->m_highWayBuf[dir].capacity();
                    for (auto* flit : hw->m_highWayBuf[dir])
                        if (flit && flit->valid) ++hw_occ_sum_;
                }
            }
        }
    }
    ++hw_samples_;
}

void Reticle::step_cycle() {
    time_ += c_.period_ns;  // same accumulation as the library's ringTime_work += period
    ++ticks_;
    auto grant_credits = [&](Node& node) {
        auto* port = node.mod.get_chi_port(0);
        for (uint32_t ch = 0; ch < 4; ++ch) {
            auto channel = static_cast<EChannelType>(ch);
            while (port->outstanding_reservations(channel, 0) < kRecvFifo && port->credit_room(channel, 0) > 0)
                port->send_credit(channel, 0);
        }
    };
    for (auto& node : nodes_) grant_credits(*node);
    for (auto& node : d2d_) grant_credits(*node);
    if (c_.external) {
        if (pre_cycle) pre_cycle();
    } else {
        vaults();
        inject();
    }
    CHIPort::commit_all();
    for (auto* ring : noc_->m_ringList) ring->work();
    for (auto* b : noc_->m_manyBridgeList) b->work();
    for (auto* ring : noc_->m_ringList) ring->xfer();
    for (auto* b : noc_->m_manyBridgeList) b->xfer();
    CHIPort::commit_all();
    pull();
    if (c_.external) {
        if (post_cycle) post_cycle();
        return;
    }
    if (ticks_ % 50 == 0) sample_highway();
}

bool Reticle::all_done() const {
    if (c_.open_loop) return false;
    for (uint32_t i = 0; i < kCores; ++i)
        if (cores_[i].completed < c_.txns_per_core) return false;
    return true;
}

void Reticle::step() {
    if (done()) {
        finished_ = true;
        return;
    }
    step_cycle();
    if (!c_.external && c_.watchdog && ticks_ > last_progress_ + c_.watchdog) {
        frozen_ = true;
        finished_ = true;
        std::cout << c_.prefix << " FROZEN at cycle " << ticks_ << ": no completion since " << last_progress_
                  << " inflight " << live_.size() << std::endl;
    }
}

void Reticle::step_until(double t_ns) {
    while (!finished_ && !done() && next_edge() <= t_ns + 1e-9) step();
}

std::vector<uint32_t> Reticle::latencies() const {
    std::vector<uint32_t> v;
    for (const auto& d : done_) v.push_back(d.lat);
    return v;
}

std::vector<uint32_t> Reticle::offer_latencies() const {
    std::vector<uint32_t> v;
    for (const auto& d : done_) v.push_back(d.lat_offer);
    return v;
}

uint64_t Reticle::last_complete() const {
    uint64_t last = 0;
    for (const auto& d : done_) last = std::max(last, d.cycle);
    return last;
}

uint64_t Reticle::window_cycles() const {
    return c_.open_loop ? (ticks_ > c_.warmup ? ticks_ - c_.warmup : 1) : std::max<uint64_t>(last_complete(), 1);
}

// JSON object with the summary.json fields shared with soc3d (doc scheme).
std::string Reticle::summary_json() const {
    std::vector<uint32_t> lats = latencies(), offer_lats = offer_latencies();
    uint64_t victim_last = 0, hot_last = 0, last = 0, victim_n = 0, hot_n = 0;
    for (const auto& d : done_) {
        last = std::max(last, d.cycle);
        if (d.hotspot_src) {
            hot_last = std::max(hot_last, d.cycle);
            ++hot_n;
        } else {
            victim_last = std::max(victim_last, d.cycle);
            ++victim_n;
        }
    }
    const double gbps = measure_done_ * 128.0 / static_cast<double>(window_cycles());
    uint64_t turn_refuse = 0, starve = 0, fifo_stall = 0, admitted = 0, left = 0, fifo_occ = 0;
    uint32_t switches = 0;
    for (uint32_t ch : {0u, 3u}) {
        for (auto* ring : noc_->m_ringList) {
            for (auto* cs : ring->m_networkList.at(ch).at(0)->m_csList) {
                for (auto* ni : cs->m_niList) {
                    auto* r = dynamic_cast<TNetworkInterfaceRbrg*>(ni);
                    if (!r || !r->m_portConfig->m_innerSwitchEn) continue;
                    ++switches;
                    turn_refuse += r->m_isTurnRefuse;
                    starve += r->m_isStarve;
                    fifo_stall += r->m_isFifoStall;
                    admitted += r->m_isAdmitted;
                    left += r->m_isLeft;
                    fifo_occ += r->fifoOcc(0) + r->fifoOcc(1);
                }
            }
        }
    }
    const double util = hw_cap_sum_ ? static_cast<double>(hw_occ_sum_) / hw_cap_sum_ : 0;
    const uint32_t hv = c_.hotspot_vault;
    std::ostringstream js;
    js << "{\n"
       << "  \"reticle\": " << c_.id << ",\n"
       << "  \"period_ns\": " << c_.period_ns << ",\n"
       << "  \"op\": \"" << (c_.op == Op::Read ? "read" : "write") << "\",\n"
       << "  \"pattern\": \"" << (c_.pattern == Pattern::Uniform ? "uniform" : "hotspot") << "\",\n"
       << "  \"open_loop\": " << (c_.open_loop ? "true" : "false") << ",\n"
       << "  \"inject_prob\": " << c_.inject_prob << ",\n"
       << "  \"hotspot_sources\": " << c_.hotspot_sources << ",\n"
       << "  \"hotspot_vault\": " << hv << ",\n"
       << "  \"window\": " << c_.window << ",\n"
       << "  \"cycles\": " << ticks_ << ",\n"
       << "  \"offered\": " << offered_ << ",\n"
       << "  \"accepted\": " << accepted_ << ",\n"
       << "  \"completed\": " << completed_ << ",\n"
       << "  \"measure_completed\": " << measure_done_ << ",\n"
       << "  \"goodput_GBps\": " << gbps << ",\n"
       << "  \"avg_latency\": " << (measure_done_ ? static_cast<double>(measure_lat_) / measure_done_ : 0) << ",\n"
       << "  \"p99_latency\": " << pct(lats, 0.99) << ",\n"
       << "  \"avg_latency_offer\": " << (measure_done_ ? static_cast<double>(measure_lat_offer_) / measure_done_ : 0) << ",\n"
       << "  \"p99_latency_offer\": " << pct(offer_lats, 0.99) << ",\n"
       << "  \"makespan\": " << last << ",\n"
       << "  \"victim_makespan\": " << victim_last << ",\n"
       << "  \"hot_makespan\": " << hot_last << ",\n"
       << "  \"victim_txns\": " << victim_n << ",\n"
       << "  \"hot_txns\": " << hot_n << ",\n"
       << "  \"blocked\": " << blocked_ << ",\n"
       << "  \"vault_stall\": " << vault_stall_ << ",\n"
       << "  \"inflight\": " << live_.size() << ",\n"
       << "  \"ring_util\": " << util << ",\n"
       << "  \"turn_refuse\": " << turn_refuse << ",\n"
       << "  \"starve\": " << starve << ",\n"
       << "  \"fifo_stall\": " << fifo_stall << ",\n"
       << "  \"switch_admitted\": " << admitted << ",\n"
       << "  \"switch_left\": " << left << ",\n"
       << "  \"switch_fifo_occ\": " << fifo_occ << ",\n"
       << "  \"switches_counted\": " << switches << ",\n"
       << "  \"hot_cs\": {";
    {
        std::string o;
        const char* rn[2] = {"H", "V"};
        const uint32_t rings[2] = {h_ring(row_of(hv)), v_ring(col_of(hv))};
        const uint32_t css[2] = {2 * col_of(hv) + cs_off_h_, 2 * row_of(hv) + cs_off_v_};
        for (uint32_t k = 0; k < 2; ++k)
            for (uint32_t ch : {0u, 3u}) {
                auto* hw = noc_->m_ringList.at(rings[k])->m_networkList.at(ch).at(0)->m_csList.at(css[k])->m_pCsHighWay;
                uint64_t out = 0, in = 0, ef = 0, inf = 0;
                for (auto v : hw->m_niOutputCnt) out += v;
                for (auto v : hw->m_niInputCnt) in += v;
                for (auto v : hw->m_efailedPassCnt) ef += v;
                for (auto& l : hw->m_inputFailCntList) for (auto v : l) inf += v;
                if (!o.empty()) o += ", ";
                o += "\"" + std::string(rn[k]) + (ch ? "dat" : "req") + "\": [" + std::to_string(out) + ", " + std::to_string(in) + ", " + std::to_string(ef) + ", " + std::to_string(inf) + "]";
            }
        js << o;
    }
    js << "},\n"
       << "  \"hot_resp_avg\": " << (ticks_ ? double(hot_resp_occ_) / ticks_ : 0) << ",\n"
       << "  \"hot_resp_nocredit_cycles\": " << hot_resp_nocrd_ << ",\n"
       << "  \"hot_resp_empty_cycles\": " << hot_resp_empty_ << ",\n"
       << "  \"hot_ingress\": " << ingress_req_[hv] << ",\n"
       << "  \"hot_egress\": " << egress_resp_[hv] << ",\n"
       << "  \"hot_egress_util\": " << (last ? static_cast<double>(egress_resp_[hv]) / last : 0) << ",\n"
       << "  \"hot_ingress_util\": " << (last ? static_cast<double>(ingress_req_[hv]) / last : 0) << ",\n"
       << "  \"frozen\": " << (frozen_ ? "true" : "false") << "\n"
       << "}";
    return js.str();
}

// Per-core completions, for isolation checks that compare more than the aggregates.
uint64_t Reticle::checksum() const {
    uint64_t h = 1469598103934665603ull;
    auto mix = [&](uint64_t v) { h ^= v; h *= 1099511628211ull; };
    for (const auto& d : done_) {
        mix(d.cycle);
        mix(d.src);
        mix(d.dst);
        mix(d.lat);
    }
    return h;
}

}  // namespace r4

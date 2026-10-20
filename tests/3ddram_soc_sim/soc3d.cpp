#include "soc3d.h"
#include "TBridge.h"
#include "TNetworkInterface.h"
#include <algorithm>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <cmath>

namespace dram3d {
using namespace totem_v2_chi_ring;
using namespace chi_interface;
namespace {

uint64_t pct(std::vector<uint32_t> v, double q) {
    if (v.empty()) return 0;
    std::sort(v.begin(), v.end());
    size_t i = static_cast<size_t>(q * (v.size() - 1));
    return v[i];
}
}  // namespace

uint32_t Soc3d::encode(uint32_t raw) const { return cfg_.catDiePortId(raw); }

void Soc3d::configure(const std::string& cfg, const std::string& out) {
    config_root = cfg;
    output_dir = out;
}

void Soc3d::build() {
    die_types_.assign(chi_interface::kDieIdLimit, soc_platform::DIE_TYPE::UT_DIE);
    die_types_[0] = soc_platform::DIE_TYPE::AI_TOP_DIE;
    const std::string param = config_root + "/parameter_3ddram/";
    cfg_.bind(0, 0, soc_platform::DIE_TYPE::AI_TOP_DIE, param, kPeriodNs, 2.0, &die_types_);
    const std::string many = param + "ring_cfg/manyring.csv";
    std::cout << "construct " << many << std::endl;
    noc_ = std::make_unique<TMultiRing>("dram3d", many, &cfg_);
    std::cout << "rings " << noc_->m_ringCnt << " h " << noc_->m_hRingCnt
              << " ports " << noc_->m_portIdToChiId.size()
              << " crossings " << noc_->m_connectList.size() << std::endl;
}

const char* Soc3d::port_name(uint32_t p) {
    if (p == UP_PORT) return "UP";
    if (p == DOWN_PORT) return "DOWN";
    if (p == SIDE_PORT) return "SIDE";
    return "P";
}

int Soc3d::probe() {
    build();
    const char* chname[] = {"Req", "Rsp", "Snp", "Dat"};
    uint32_t xy_ok = 0, xy_fix = 0, xy_miss = 0, pairs = 0;
    const std::string many_path = config_root + "/parameter_3ddram/ring_cfg/manyring.csv";
    if (fix_routes) {
        std::ifstream in(many_path);
        std::vector<std::string> kept;
        std::string line;
        while (std::getline(in, line)) {
            if (line.rfind("SpecialRoute", 0) == 0) continue;
            if (line.rfind("# XY routes", 0) == 0) continue;
            kept.push_back(line);
        }
        std::ofstream rewrite(many_path);
        for (const auto& l : kept) rewrite << l << "\n";
    }
    std::ofstream extra;
    if (fix_routes) {
        extra.open(many_path, std::ios::app);
        extra << "# XY routes forced where the library selection was not ring-aware XY\n";
    }
    for (uint32_t ch = 0; ch < 4; ++ch) {
        const auto& srcs = noc_->m_routerMap.at(ch);
        for (uint32_t s = 0; s < kCores; ++s) {
            for (uint32_t d = 0; d < kCores; ++d) {
                if (s == d) continue;
                ++pairs;
                auto sit = srcs.find(encode(s));
                if (sit == srcs.end() || !sit->second.count(encode(d))) {
                    ++xy_miss;
                    continue;
                }
                const auto& r = sit->second.at(encode(d));
                if (!r.m_isCanArrived || r.m_routerPath.empty()) {
                    ++xy_miss;
                    continue;
                }
                auto matches = [&](const std::vector<TRouterNode>& path) {
                    const uint32_t sr = row_of(s), sc = col_of(s), dr = row_of(d), dc = col_of(d);
                    if (path.empty()) return false;
                    if (sr == dr) return path.size() == 2 && path[0].m_ringId == h_ring(sr);
                    if (sc == dc) return path.size() == 2 && path[0].m_ringId == v_ring(sc);
                    if (path.size() < 4 || path[0].m_ringId != h_ring(sr)) return false;
                    if (path.back().m_ringId != v_ring(dc)) return false;
                    for (const auto& n : path)
                        if (n.m_ringId == h_ring(sr) && n.m_csId == 2 * dc + 1) return true;
                    return false;
                };
                const auto& selected = r.m_routerPath.at(std::min<uint32_t>(r.m_selectId, r.m_routerPath.size() - 1));
                if (matches(selected)) {
                    ++xy_ok;
                    continue;
                }
                const std::vector<TRouterNode>* good = nullptr;
                for (const auto& path : r.m_routerPath)
                    if (matches(path)) {
                        good = &path;
                        break;
                    }
                if (!good) {
                    ++xy_miss;
                    if (xy_miss <= 8) {
                        std::cout << "MISS ch " << chname[ch] << " " << s << "->" << d
                                  << " paths " << r.m_routerPath.size() << " selRing "
                                  << (selected.empty() ? -1 : (int)selected[0].m_ringId) << std::endl;
                    }
                    continue;
                }
                ++xy_fix;
                if (extra) {
                    extra << "SpecialRoute " << chname[ch] << " " << s << " " << d << " Choice 1 Route";
                    for (const auto& n : *good) {
                        extra << " " << n.m_ringId << " " << n.m_csId << " " << port_name(n.m_port)
                              << " " << n.m_direction;
                    }
                    extra << "\n";
                }
            }
        }
    }
    std::cout << "route pairs " << pairs << " already_xy " << xy_ok << " fixed " << xy_fix
              << " miss " << xy_miss << std::endl;
    for (uint32_t i = 0; i < noc_->m_ringCnt; ++i) {
        auto* cfg = noc_->m_ringList.at(i)->m_networkList.at(0).at(0)->m_pRingConfig;
        std::cout << "ring " << i << " cs " << cfg->m_nodeNum << " lap " << cfg->m_oneCycleLatency << std::endl;
    }
    std::filesystem::create_directories(output_dir);
    std::ofstream js(output_dir + "/probe.json");
    js << "{\"pairs\":" << pairs << ",\"already_xy\":" << xy_ok << ",\"fixed\":" << xy_fix
       << ",\"miss\":" << xy_miss << ",\"rings\":" << noc_->m_ringCnt
       << ",\"ports\":" << noc_->m_portIdToChiId.size()
       << ",\"crossings\":" << noc_->m_connectList.size() << "}\n";
    return xy_miss ? 2 : 0;
}

void Soc3d::connect() {
    const std::vector<uint32_t> subs = {1, 1, 1, 1};
    for (const auto& kv : noc_->m_portIdToChiId) {
        uint32_t encoded = kv.first;
        uint32_t raw = cfg_.m_pDaw->getPortId(encoded);
        auto node = std::make_unique<Node>("aic" + std::to_string(raw));
        node->raw = raw;
        node->encoded = encoded;
        node->mod.initial_ports(1, 0, subs);
        auto* port = node->mod.get_chi_port(0);
        for (uint32_t ch = 0; ch < 4; ++ch)
            port->configure_receive_capacity(static_cast<EChannelType>(ch), kStaging, 0);
        noc_->connectDevice(port, encoded, 1, chi_interface::AIC, false);
        nodes_.push_back(std::move(node));
    }
    for (auto* bridge : noc_->m_manyBridgeList) {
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
    std::sort(nodes_.begin(), nodes_.end(), [](const auto& a, const auto& b) { return a->raw < b->raw; });
    clear_fc();
    for (uint32_t i = 0; i < kCores; ++i) {
        cores_[i].rng = inject_seed * 0x9E3779B97F4A7C15ull + i * 0xBF58476D1CE4E5B9ull + 1;
        cores_[i].hotspot_src = false;
    }
    if (pattern == Pattern::Hotspot) {
        uint32_t n = 0;
        for (uint32_t i = 0; i < kCores && n < hotspot_sources; ++i) {
            if (i == hotspot_vault) continue;
            cores_[i].hotspot_src = true;
            ++n;
        }
    }
}

void Soc3d::clear_fc() {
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

bool Soc3d::bernoulli(CoreState& c, double p) {
    c.rng ^= c.rng << 7;
    c.rng ^= c.rng >> 9;
    c.rng ^= c.rng << 8;
    double u = (c.rng >> 11) * (1.0 / 9007199254740992.0);
    return u < p;
}

uint32_t Soc3d::pick_dst(uint32_t src) {
    if (cores_[src].hotspot_src) return hotspot_vault;
    uint32_t dst = src;
    do {
        cores_[src].rng = cores_[src].rng * 6364136223846793005ull + 1;
        dst = static_cast<uint32_t>(cores_[src].rng % kCores);
    } while (dst == src);
    return dst;
}

bool Soc3d::cross_ring(uint32_t src, uint32_t dst) const {
    return row_of(src) != row_of(dst) && col_of(src) != col_of(dst);
}

uint32_t Soc3d::dst_macro(uint32_t src, uint32_t dst) const {
    if (row_of(src) == row_of(dst)) return h_ring(row_of(src));
    if (col_of(src) == col_of(dst)) return v_ring(col_of(src));
    return v_ring(col_of(dst));  // XY lands on the destination column ring
}

TNetworkInterfaceRbrg* Soc3d::switch_at(uint32_t channel, uint32_t row, uint32_t col) {
    uint32_t ring = h_ring(row);
    uint32_t cs = 2 * col + 1;
    auto* net = noc_->m_ringList.at(ring)->m_networkList.at(channel).at(0);
    auto* station = net->m_csList.at(cs);
    for (auto* ni : station->m_niList) {
        auto* rbrg = dynamic_cast<TNetworkInterfaceRbrg*>(ni);
        if (rbrg && rbrg->m_ringId == ring && rbrg->m_csId == cs) return rbrg;
    }
    return nullptr;
}

bool Soc3d::send_request(uint32_t src, uint32_t dst) {
    auto* port = nodes_.at(src)->mod.get_chi_port(0);
    const bool read = op == Op::Read;
    const auto ch = read ? Req_CHANNEL : Dat_CHANNEL;
    if (!port->exist_credit(ch, 0)) {
        ++blocked_;
        return false;
    }
    const bool cross = cross_ring(src, dst);
    const uint32_t macro = dst_macro(src, dst);
    if (scheme == "hybrid" && cross) {
        if (cores_[src].tokens[macro] == 0) {
            ++token_blocked_;
            return false;
        }
    }
    if (read) {
        CHIReqInfo f;
        f.flit_srcid = encode(src);
        f.flit_tgtid = encode(dst);
        f.flit_txnid = next_txn_;
        f.flit_opcode = 0;
        f.flit_paid = 1;
        if (scheme == "hybrid" && cross) f.flit_cbusy_src = kTurnMark;
        port->send_flit(Req_CHANNEL, f, 0);
    } else {
        CHIDatInfo f;
        f.flit_srcid = encode(src);
        f.flit_tgtid = encode(dst);
        f.flit_txnid = next_txn_;
        f.flit_opcode = 1;
        f.flit_paid = 1;
        if (scheme == "hybrid" && cross) f.flit_cbusy_src = kTurnMark;
        port->send_flit(Dat_CHANNEL, f, 0);
    }
    if (scheme == "hybrid" && cross) cores_[src].tokens[macro]--;
    Live live;
    live.src = src;
    live.dst = dst;
    live.txn = next_txn_++;
    live.gen = ticks_;
    live_.push_back(live);
    ++accepted_;
    ++cores_[src].inflight;
    ++cores_[src].generated;
    if (cores_[src].first_inject == ~0ull) cores_[src].first_inject = ticks_;
    return true;
}

void Soc3d::inject() {
    for (uint32_t src = 0; src < kCores; ++src) {
        auto& c = cores_[src];
        const bool counting = !open_loop || ticks_ >= warmup;
        if (c.waiting.empty()) {
            bool want = false;
            if (open_loop) {
                want = bernoulli(c, inject_prob);
            } else if (c.generated < txns_per_core && c.inflight < window) {
                want = true;
            }
            if (want) {
                if (counting) ++offered_;
                c.waiting.push_back(pick_dst(src));
            }
        } else if (open_loop && bernoulli(c, inject_prob)) {
            // One pending_unicast. Extra offers are counted and dropped.
            if (counting) ++offered_;
        }
        if (!c.waiting.empty()) {
            if (send_request(src, c.waiting.front())) c.waiting.pop_front();
        }
    }
}

void Soc3d::finish_one(uint32_t /*dst*/, uint32_t /*src*/, uint32_t txn) {
    auto it = std::find_if(live_.begin(), live_.end(), [&](const Live& l) { return l.txn == txn; });
    if (it == live_.end()) return;
    uint32_t lat = ticks_ >= it->gen ? static_cast<uint32_t>(ticks_ - it->gen) : 0;
    Completion rec;
    rec.cycle = ticks_;
    rec.src = it->src;
    rec.dst = it->dst;
    rec.lat = lat;
    rec.hotspot_src = cores_[it->src].hotspot_src;
    if (!open_loop || ticks_ > warmup) {
        done_.push_back(rec);
        ++completed_;
        ++measure_done_;
        measure_lat_ += lat;
        cores_[it->src].lat_sum += lat;
        cores_[it->src].last_complete = ticks_;
    }
    if (cores_[it->src].inflight) cores_[it->src].inflight--;
    cores_[it->src].completed++;
    live_.erase(it);
}

void Soc3d::pull() {
    for (auto& node : nodes_) {
        auto* port = node->mod.get_chi_port(0);
        uint32_t pulled = 0;
        auto take = [&](EChannelType ch, bool as_dat) {
            if (pulled >= kPullPerCycle) return;
            if (staging_[node->raw].size() >= kStaging) return;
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
                    finish_one(node->raw, node->raw, item.txn);
                } else if (op == Op::Read && node->raw != item.src) {
                    staging_[node->raw].push_back(item);
                } else if (f.flit_opcode == 3) {
                    finish_one(node->raw, item.src, item.txn);
                }
            } else if (ch == Dat_CHANNEL) {
                CHIDatInfo f;
                if (!port->get_flit(ch, &f, 0)) return;
                VaultItem item;
                item.src = cfg_.m_pDaw->getPortId(f.flit_srcid);
                item.txn = f.flit_txnid;
                item.is_dat = true;
                if (op == Op::Read && f.flit_opcode == 2) {
                    finish_one(node->raw, node->raw, item.txn);
                } else {
                    staging_[node->raw].push_back(item);
                }
            }
            ++pulled;
            (void)as_dat;
        };
        // Two pulls total, requests first so control is not stuck behind data.
        take(Req_CHANNEL, false);
        take(Dat_CHANNEL, true);
        if (pulled < kPullPerCycle) take(Req_CHANNEL, false);
        if (pulled < kPullPerCycle) take(Dat_CHANNEL, true);
    }
}

void Soc3d::vaults() {
    for (uint32_t id = 0; id < kCores; ++id) {
        auto* port = nodes_.at(id)->mod.get_chi_port(0);
        uint32_t budget = kVaultBw;
        while (budget && !staging_[id].empty()) {
            if (vault_[id].size() + resp_[id].size() >= kRespQueue) {
                ++vault_stall_;
                break;
            }
            auto item = staging_[id].front();
            // Write data consumes DRAM bandwidth on the way in. Read requests do not.
            if (item.is_dat) {
                if (!budget) break;
                --budget;
            }
            staging_[id].pop_front();
            item.ready = ticks_ + kVaultLat;
            vault_[id].push_back(item);
        }
        while (!vault_[id].empty() && vault_[id].front().ready <= ticks_) {
            resp_[id].push_back(vault_[id].front());
            vault_[id].pop_front();
        }
        uint32_t sent = 0;
        while (sent < kVaultBw && !resp_[id].empty()) {
            auto item = resp_[id].front();
            const bool read_data = op == Op::Read;
            auto ch = read_data ? Dat_CHANNEL : Req_CHANNEL;
            if (!port->exist_credit(ch, 0)) break;
            const bool cross = cross_ring(id, item.src);
            const uint32_t macro = dst_macro(id, item.src);
            if (scheme == "hybrid" && cross && cores_[id].tokens[macro] == 0) break;
            if (read_data) {
                if (!budget) break;
                CHIDatInfo f;
                f.flit_srcid = encode(id);
                f.flit_tgtid = encode(item.src);
                f.flit_txnid = item.txn;
                f.flit_opcode = 2;
                f.flit_paid = 1;
                if (scheme == "hybrid" && cross) f.flit_cbusy_src = kTurnMark;
                port->send_flit(Dat_CHANNEL, f, 0);
                --budget;
            } else {
                CHIReqInfo f;
                f.flit_srcid = encode(id);
                f.flit_tgtid = encode(item.src);
                f.flit_txnid = item.txn;
                f.flit_opcode = 3;
                f.flit_paid = 1;
                if (scheme == "hybrid" && cross) f.flit_cbusy_src = kTurnMark;
                port->send_flit(Req_CHANNEL, f, 0);
            }
            if (scheme == "hybrid" && cross) cores_[id].tokens[macro]--;
            resp_[id].pop_front();
            ++sent;
        }
    }
}

void Soc3d::arbitrate() {
    if (scheme != "hybrid") return;
    if (epoch == 0 || (ticks_ % epoch != 1)) return;
    // demand[core][dst macro]
    uint32_t demand[kCores][kRings] = {};
    auto note = [&](uint32_t from, uint32_t to) {
        if (from >= kCores || to >= kCores || from == to) return;
        if (!cross_ring(from, to)) return;
        demand[from][dst_macro(from, to)]++;
    };
    for (uint32_t s = 0; s < kCores; ++s) {
        for (uint32_t dst : cores_[s].waiting) note(s, dst);
        for (const auto& item : vault_[s]) note(s, item.src);
        for (const auto& item : resp_[s]) note(s, item.src);
    }
    for (uint32_t macro = kRows; macro < kRings; ++macro) {
        uint32_t col = macro - kRows;
        struct Ask { uint32_t core; uint32_t n; uint32_t got; };
        std::vector<Ask> asks;
        uint32_t total = 0;
        for (uint32_t s = 0; s < kCores; ++s) {
            if (!demand[s][macro]) continue;
            asks.push_back({s, demand[s][macro], 0});
            total += demand[s][macro];
        }
        if (asks.empty()) continue;
        uint32_t credit = epoch;
        for (uint32_t row = 0; row < kRows; ++row) {
            for (uint32_t ch : {static_cast<uint32_t>(Req_CHANNEL), static_cast<uint32_t>(Dat_CHANNEL)}) {
                if (auto* sw = switch_at(ch, row, col)) credit = std::min(credit, std::max<uint32_t>(1, sw->freeExtended() + epoch / 2));
            }
        }
        uint32_t left = std::min(total, credit);
        // max-min: raise every still-active ask evenly
        while (left) {
            uint32_t active = 0;
            for (auto& a : asks)
                if (a.got < a.n) ++active;
            if (!active) break;
            uint32_t share = std::max<uint32_t>(1, left / active);
            bool progress = false;
            for (auto& a : asks) {
                if (!left || a.got >= a.n) continue;
                uint32_t give = std::min(share, std::min(left, a.n - a.got));
                a.got += give;
                left -= give;
                progress = true;
            }
            if (!progress) break;
        }
        for (auto& a : asks) {
            if (!a.got) continue;
            DelayedGrant g;
            g.apply = ticks_ + ctrl_latency;
            g.core = a.core;
            g.macro = macro;
            g.n = a.got;
            g.row = row_of(a.core);
            g.col = col;
            grants_.push_back(g);
        }
    }
}

void Soc3d::apply_grants() {
    while (!grants_.empty() && grants_.front().apply <= ticks_) {
        auto g = grants_.front();
        grants_.pop_front();
        cores_[g.core].tokens[g.macro] += g.n;
        for (uint32_t ch : {static_cast<uint32_t>(Req_CHANNEL), static_cast<uint32_t>(Dat_CHANNEL)}) {
            if (auto* sw = switch_at(ch, g.row, g.col)) sw->addTurnCredit(g.n);
        }
    }
}

void Soc3d::sample_highway() {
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

void Soc3d::step() {
    g_soc_time += kPeriodNs;
    ++ticks_;
    for (auto& node : nodes_) {
        auto* port = node->mod.get_chi_port(0);
        for (uint32_t ch = 0; ch < 4; ++ch) {
            auto channel = static_cast<EChannelType>(ch);
            uint32_t held = port->ready_count(channel, 0) + static_cast<uint32_t>(staging_[node->raw].size());
            if (held < kStaging && port->outstanding_reservations(channel, 0) < kStaging)
                port->send_credit(channel, 0);
        }
    }
    vaults();
    apply_grants();
    arbitrate();
    inject();
    CHIPort::commit_all();
    for (auto* ring : noc_->m_ringList) ring->work();
    for (auto* b : noc_->m_manyBridgeList) b->work();
    for (auto* ring : noc_->m_ringList) ring->xfer();
    for (auto* b : noc_->m_manyBridgeList) b->xfer();
    CHIPort::commit_all();
    pull();
    if (ticks_ % 50 == 0) sample_highway();
}

bool Soc3d::all_done() const {
    if (open_loop) return false;
    for (uint32_t i = 0; i < kCores; ++i)
        if (cores_[i].completed < txns_per_core) return false;
    return true;
}

void Soc3d::write_outputs() {
    namespace fs = std::filesystem;
    fs::create_directories(output_dir + "/out");
    std::vector<uint32_t> lats;
    lats.reserve(done_.size());
    uint64_t victim_last = 0, hot_last = 0, last = 0;
    uint64_t victim_n = 0, hot_n = 0;
    for (const auto& d : done_) {
        lats.push_back(d.lat);
        last = std::max(last, d.cycle);
        if (d.hotspot_src) {
            hot_last = std::max(hot_last, d.cycle);
            ++hot_n;
        } else {
            victim_last = std::max(victim_last, d.cycle);
            ++victim_n;
        }
    }
    const uint64_t window_cycles = open_loop ? (ticks_ > warmup ? ticks_ - warmup : 1) : std::max<uint64_t>(last, 1);
    const double gbps = measure_done_ * 128.0 / static_cast<double>(window_cycles);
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
    std::ofstream js(output_dir + "/summary.json");
    js << "{\n"
       << "  \"scheme\": \"" << scheme << "\",\n"
       << "  \"op\": \"" << (op == Op::Read ? "read" : "write") << "\",\n"
       << "  \"pattern\": \"" << (pattern == Pattern::Uniform ? "uniform" : "hotspot") << "\",\n"
       << "  \"open_loop\": " << (open_loop ? "true" : "false") << ",\n"
       << "  \"inject_prob\": " << inject_prob << ",\n"
       << "  \"hotspot_sources\": " << hotspot_sources << ",\n"
       << "  \"epoch\": " << epoch << ",\n"
       << "  \"ctrl_latency\": " << ctrl_latency << ",\n"
       << "  \"window\": " << window << ",\n"
       << "  \"cycles\": " << ticks_ << ",\n"
       << "  \"offered\": " << offered_ << ",\n"
       << "  \"accepted\": " << accepted_ << ",\n"
       << "  \"completed\": " << completed_ << ",\n"
       << "  \"measure_completed\": " << measure_done_ << ",\n"
       << "  \"goodput_GBps\": " << gbps << ",\n"
       << "  \"avg_latency\": " << (measure_done_ ? static_cast<double>(measure_lat_) / measure_done_ : 0) << ",\n"
       << "  \"p99_latency\": " << pct(lats, 0.99) << ",\n"
       << "  \"makespan\": " << last << ",\n"
       << "  \"victim_makespan\": " << victim_last << ",\n"
       << "  \"hot_makespan\": " << hot_last << ",\n"
       << "  \"victim_txns\": " << victim_n << ",\n"
       << "  \"hot_txns\": " << hot_n << ",\n"
       << "  \"blocked\": " << blocked_ << ",\n"
       << "  \"token_blocked\": " << token_blocked_ << ",\n"
       << "  \"vault_stall\": " << vault_stall_ << ",\n"
       << "  \"inflight\": " << live_.size() << ",\n"
       << "  \"ring_util\": " << util << ",\n"
       << "  \"turn_refuse\": " << turn_refuse << ",\n"
       << "  \"starve\": " << starve << ",\n"
       << "  \"fifo_stall\": " << fifo_stall << ",\n"
       << "  \"switch_admitted\": " << admitted << ",\n"
       << "  \"switch_left\": " << left << ",\n"
       << "  \"switch_fifo_occ\": " << fifo_occ << ",\n"
       << "  \"switches_counted\": " << switches << "\n"
       << "}\n";
    std::ofstream ev(output_dir + "/out/events.csv");
    ev << "cycle,src,dst,lat,hotspot_src\n";
    for (const auto& d : done_)
        ev << d.cycle << "," << d.src << "," << d.dst << "," << d.lat << "," << (d.hotspot_src ? 1 : 0) << "\n";
    std::ofstream grp(output_dir + "/out/group_summary.csv");
    grp << "core,generated,completed,first_inject,last_complete,avg_lat,hotspot_src\n";
    for (uint32_t i = 0; i < kCores; ++i) {
        double avg = cores_[i].completed ? static_cast<double>(cores_[i].lat_sum) / cores_[i].completed : 0;
        grp << i << "," << cores_[i].generated << "," << cores_[i].completed << ","
            << (cores_[i].first_inject == ~0ull ? 0 : cores_[i].first_inject) << ","
            << cores_[i].last_complete << "," << avg << "," << (cores_[i].hotspot_src ? 1 : 0) << "\n";
    }
    std::cout << "completed " << completed_ << " goodput_GBps " << gbps
              << " makespan " << last << " inflight " << live_.size() << std::endl;
}

int Soc3d::run() {
    build();
    connect();
    std::cout << "run scheme " << scheme << " op " << (op == Op::Read ? "read" : "write")
              << (open_loop ? " open" : " closed") << std::endl;
    while (ticks_ < max_cycles && !all_done()) {
        step();
        if (ticks_ % 1000 == 0) {
            uint64_t staged = 0, in_vault = 0, waiting_resp = 0, pipes = 0, fifos = 0, admitted = 0, left = 0;
            for (uint32_t i = 0; i < kCores; ++i) {
                staged += staging_[i].size();
                in_vault += vault_[i].size();
                waiting_resp += resp_[i].size();
            }
            for (uint32_t ch : {0u, 3u}) {
                for (auto* ring : noc_->m_ringList) {
                    for (auto* cs : ring->m_networkList.at(ch).at(0)->m_csList) {
                        for (auto* ni : cs->m_niList) {
                            auto* r = dynamic_cast<TNetworkInterfaceRbrg*>(ni);
                            if (!r) continue;
                            for (uint32_t in = 0; in < 2; ++in)
                                for (uint32_t s = 0; s < 4; ++s)
                                    if (r->m_isPipe[in][s]) ++pipes;
                            fifos += r->fifoOcc(0) + r->fifoOcc(1);
                            admitted += r->m_isAdmitted;
                            left += r->m_isLeft;
                        }
                    }
                }
            }
            std::cout << "cycle " << ticks_ << " accepted " << accepted_ << " done " << completed_
                      << " inflight " << live_.size() << " staged " << staged << " vault " << in_vault
                      << " resp " << waiting_resp << " pipe " << pipes << " fifo " << fifos
                      << " admitted " << admitted << " left " << left << std::endl;
        }
    }
    write_outputs();
    if (!open_loop && !all_done()) return 3;
    return 0;
}

}  // namespace dram3d

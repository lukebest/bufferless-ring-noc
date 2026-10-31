#include "soc3d.h"
#include "TBridge.h"
#include "TNetworkInterface.h"
#include <algorithm>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <cmath>
#include <cstring>
#include <sstream>
#include <stdexcept>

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

struct Hop {
    uint32_t ring, cs, dir;
};
constexpr uint32_t kEnd = 4294967295u;
uint32_t hr_dir(uint32_t from, uint32_t to) { return to > from ? 1u : 0u; }

// One XYX column and one YXY row, fixed per sink so the route table and the token
// pools name the same ring. Column 3 (else 4); row 2 (else 3).
uint32_t fixed_req_col(uint32_t dst) { return col_of(dst) == 3 ? 4u : 3u; }
uint32_t fixed_resp_row(uint32_t src) { return row_of(src) == 2 ? 3u : 2u; }

// Cross-ring path as (ring, cs, dir) hops. Choice 0 in the table is the library XY
// route, not this reconstruction; P0 here is only the mismatch check.
std::vector<Hop> build_path(uint32_t s, uint32_t d, PathKind k, uint32_t mid) {
    const uint32_t rs = row_of(s), cs = col_of(s), rd = row_of(d), cd = col_of(d);
    auto seg = [](std::vector<Hop>& p, uint32_t ring, uint32_t a, uint32_t b) {
        p.push_back({ring, a, hr_dir(a, b)});
        p.push_back({ring, b, kEnd});
    };
    std::vector<Hop> p;
    switch (k) {
        case kP0:
            seg(p, h_ring(rs), 2 * cs, 2 * cd + 1);
            seg(p, v_ring(cd), 2 * rs + 1, 2 * rd);
            break;
        case kP1:
            seg(p, v_ring(cs), 2 * rs, 2 * rd + 1);
            seg(p, h_ring(rd), 2 * cs + 1, 2 * cd);
            break;
        case kP2:
            seg(p, h_ring(rs), 2 * cs, 2 * mid + 1);
            seg(p, v_ring(mid), 2 * rs + 1, 2 * rd + 1);
            seg(p, h_ring(rd), 2 * mid + 1, 2 * cd);
            break;
        case kP3:
            seg(p, v_ring(cs), 2 * rs, 2 * mid + 1);
            seg(p, h_ring(mid), 2 * cs + 1, 2 * cd + 1);
            seg(p, v_ring(cd), 2 * mid + 1, 2 * rd);
            break;
    }
    return p;
}

// Four choices: 0 XY, 1 YX, 2 the fixed XYX, 3 the fixed YXY.
uint32_t route_index(PathKind k) { return static_cast<uint32_t>(k); }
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
    const bool multi = !multi_routes.empty();
    uint32_t multi_lines = 0, p0_mismatch = 0;
    std::vector<std::string> old_fixes;
    if (fix_routes || multi) {
        std::ifstream in(many_path);
        std::vector<std::string> kept;
        std::string line;
        while (std::getline(in, line)) {
            if (line.rfind("SpecialRoute", 0) == 0) {
                if (multi) {
                    std::istringstream ss(line);
                    std::string key, chn;
                    uint32_t s = 0, d = 0;
                    ss >> key >> chn >> s >> d;
                    const bool replaced = (chn == "Req" || chn == "Dat") && cross_ring(s, d);
                    if (!replaced) old_fixes.push_back(line);
                }
                continue;
            }
            if (line.rfind("# XY routes", 0) == 0) continue;
            kept.push_back(line);
        }
        std::ofstream rewrite(many_path);
        for (const auto& l : kept) rewrite << l << "\n";
    }
    std::ofstream extra;
    if (multi) {
        extra.open(many_path, std::ios::app);
        extra << "# XY routes forced where the library selection was not ring-aware XY\n";
        for (const auto& l : old_fixes) extra << l << "\n";
    } else if (fix_routes) {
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
                const std::vector<TRouterNode>* good = nullptr;
                if (matches(selected)) good = &selected;
                else
                    for (const auto& path : r.m_routerPath)
                        if (matches(path)) {
                            good = &path;
                            break;
                        }
                if (multi && (ch == 0 || ch == 3) && cross_ring(s, d) && good) {
                    auto p0 = build_path(s, d, kP0, 0);
                    bool same = p0.size() == good->size();
                    for (size_t k = 0; same && k < p0.size(); ++k)
                        same = p0[k].ring == (*good)[k].m_ringId && p0[k].cs == (*good)[k].m_csId &&
                               p0[k].dir == (*good)[k].m_direction && (*good)[k].m_port == UP_PORT;
                    if (!same) ++p0_mismatch;
                    // P2/P3 stay out of the default table. A deflected flit can leave through any
                    // choice's exit on the current ring, so unused 2-turn choices are not neutral.
                    const bool with_turns = multi_routes == "fixed" || multi_routes == "all";
                    std::vector<std::vector<Hop>> choices = {p0, build_path(s, d, kP1, 0)};
                    if (with_turns) {
                        choices.push_back(build_path(s, d, kP2, fixed_req_col(d)));
                        choices.push_back(build_path(s, d, kP3, fixed_resp_row(s)));
                    }
                    // Choice 0 is the library XY route the single-choice probe would have kept.
                    extra << "SpecialRoute " << chname[ch] << " " << s << " " << d << " Choice " << choices.size();
                    extra << " Route";
                    for (const auto& n : *good)
                        extra << " " << n.m_ringId << " " << n.m_csId << " " << port_name(n.m_port) << " " << n.m_direction;
                    for (size_t c = 1; c < choices.size(); ++c) {
                        extra << " Route";
                        for (const auto& h : choices[c]) extra << " " << h.ring << " " << h.cs << " UP " << h.dir;
                    }
                    extra << "\n";
                    ++multi_lines;
                    if (good == &selected) ++xy_ok;
                    else ++xy_fix;
                    continue;
                }
                if (good == &selected) {
                    ++xy_ok;
                    continue;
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
              << " miss " << xy_miss;
    if (multi) std::cout << " multi_lines " << multi_lines << " p0_mismatch " << p0_mismatch;
    std::cout << std::endl;
    for (uint32_t i = 0; i < noc_->m_ringCnt; ++i) {
        auto* cfg = noc_->m_ringList.at(i)->m_networkList.at(0).at(0)->m_pRingConfig;
        std::cout << "ring " << i << " cs " << cfg->m_nodeNum << " lap " << cfg->m_oneCycleLatency << std::endl;
    }
    std::filesystem::create_directories(output_dir);
    std::ofstream js(output_dir + "/probe.json");
    js << "{\"pairs\":" << pairs << ",\"already_xy\":" << xy_ok << ",\"fixed\":" << xy_fix
       << ",\"miss\":" << xy_miss << ",\"rings\":" << noc_->m_ringCnt
       << ",\"ports\":" << noc_->m_portIdToChiId.size()
       << ",\"crossings\":" << noc_->m_connectList.size();
    if (multi) js << ",\"multi_lines\":" << multi_lines << ",\"p0_mismatch\":" << p0_mismatch;
    js << "}\n";
    if (p0_mismatch) return 4;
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
            port->configure_receive_capacity(static_cast<EChannelType>(ch), kRecvFifo, 0);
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
    if (!noc_->m_manyBridgeList.empty()) {
        auto* bridge = noc_->m_manyBridgeList.front();
        auto* ni = bridge->NIs.at(0).at(0).at(0);
        auto* cfg = ni->getPortConfig();
        const uint32_t eject = static_cast<uint32_t>(bridge->NIs.size()) * (cfg->m_outBufDepth + cfg->m_NI2DeviceBufSize) + kRecvFifo;
        std::cout << "endpoint nis " << bridge->NIs.size()
                  << " split " << cfg->m_splitBufferDepth
                  << " double " << cfg->m_doubleSplitEn
                  << " share " << cfg->m_shareBufferEn
                  << " maxSplit " << cfg->m_maxSplitNum
                  << " out " << cfg->m_outBufDepth
                  << " ni2dev " << cfg->m_NI2DeviceBufSize
                  << " recv " << kRecvFifo
                  << " eject_sum " << eject
                  << " staging " << kStaging << std::endl;
    }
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

bool Soc3d::send_request(uint32_t src, uint32_t dst, uint64_t offer_cycle) {
    if (scheme == "distcap" && pair_outstanding_[src][dst] >= dst_cap) {
        ++blocked_;
        return false;
    }
    auto* port = nodes_.at(src)->mod.get_chi_port(0);
    const bool read = op == Op::Read;
    const auto ch = read ? Req_CHANNEL : Dat_CHANNEL;
    if (!port->exist_credit(ch, 0)) {
        ++blocked_;
        return false;
    }
    const bool cross = cross_ring(src, dst);
    const uint32_t macro = dst_macro(src, dst);
    if (!cma_admit(src, dst)) {
        if (cma_.enabled && !cores_[src].waiting.empty() &&
            cores_[src].waiting.front().token_block_since == ~0ull)
            cores_[src].waiting.front().token_block_since = ticks_;
        return false;
    }
    if (scheme == "hybrid" && cross) {
        if (cores_[src].tokens[macro] == 0) {
            ++token_blocked_;
            return false;
        }
    }
    if (cma_.enabled && cma_.hot_at_source[dst] && !cores_[src].waiting.empty()) {
        const uint64_t start = cores_[src].waiting.front().token_block_since;
        token_waits_.push_back(start == ~0ull ? 0u : static_cast<uint32_t>(ticks_ - start));
    }
    const uint32_t hint = sp_.mode ? space_choose(src, dst, false, next_txn_) : 0u;
    if (read) {
        CHIReqInfo f;
        f.flit_srcid = encode(src);
        f.flit_tgtid = encode(dst);
        f.flit_txnid = next_txn_;
        f.flit_opcode = 0;
        f.flit_paid = 1;
        if (sp_.mode) f.flit_cbusy = hint;
        if (scheme == "hybrid" && cross) f.flit_cbusy_src = kTurnMark;
        port->send_flit(Req_CHANNEL, f, 0);
    } else {
        CHIDatInfo f;
        f.flit_srcid = encode(src);
        f.flit_tgtid = encode(dst);
        f.flit_txnid = next_txn_;
        f.flit_opcode = 1;
        f.flit_paid = 1;
        if (sp_.mode) f.flit_cbusy = hint;
        if (scheme == "hybrid" && cross) f.flit_cbusy_src = kTurnMark;
        port->send_flit(Dat_CHANNEL, f, 0);
    }
    if (scheme == "hybrid" && cross) cores_[src].tokens[macro]--;
    if (scheme == "distcap") pair_outstanding_[src][dst]++;
    cma_commit(src, dst, next_txn_);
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
                CoreState::Pending pending;
                pending.dst = pick_dst(src);
                pending.offer_cycle = ticks_;
                c.waiting.push_back(pending);
            }
        } else if (open_loop && bernoulli(c, inject_prob)) {
            // One pending_unicast. Extra offers are counted and dropped.
            if (counting) ++offered_;
        }
        if (!c.waiting.empty()) {
            const auto& pending = c.waiting.front();
            if (send_request(src, pending.dst, pending.offer_cycle)) c.waiting.pop_front();
        }
    }
}

void Soc3d::finish_one(uint32_t txn) {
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
    if (!open_loop || ticks_ > warmup) {
        done_.push_back(rec);
        ++completed_;
        ++measure_done_;
        measure_lat_ += lat;
        measure_lat_offer_ += lat_offer;
        cores_[it->src].lat_sum += lat;
        cores_[it->src].last_complete = ticks_;
    }
    if (scheme == "distcap") pair_outstanding_[it->src][it->dst]--;
    if (cores_[it->src].inflight) cores_[it->src].inflight--;
    cores_[it->src].completed++;
    live_.erase(it);
}

void Soc3d::pull() {
    for (auto& node : nodes_) {
        auto* port = node->mod.get_chi_port(0);
        uint32_t pulled[4] = {};
        auto take = [&](EChannelType ch) {
            if (pulled[ch] >= kPullPerCycle) return;
            if (ch == (op == Op::Read ? Req_CHANNEL : Dat_CHANNEL) && staging_[node->raw].size() >= kStaging) return;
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
                    if (sp_.mode) space_echo(item.txn, true);
                    finish_one(item.txn);
                } else if (op == Op::Read && node->raw != item.src) {
                    if (sp_.mode) space_echo(item.txn, false);
                    staging_[node->raw].push_back(item);
                } else if (f.flit_opcode == 3) {
                    if (sp_.mode) space_echo(item.txn, true);
                    finish_one(item.txn);
                }
            } else if (ch == Dat_CHANNEL) {
                CHIDatInfo f;
                if (!port->get_flit(ch, &f, 0)) return;
                VaultItem item;
                item.src = cfg_.m_pDaw->getPortId(f.flit_srcid);
                item.txn = f.flit_txnid;
                item.is_dat = true;
                if (op == Op::Read && f.flit_opcode == 2) {
                    if (sp_.mode) space_echo(item.txn, true);
                    finish_one(item.txn);
                } else {
                    if (sp_.mode) space_echo(item.txn, false);
                    staging_[node->raw].push_back(item);
                }
            }
            ++pulled[ch];
            if (ch == (op == Op::Read ? Req_CHANNEL : Dat_CHANNEL)) ingress_req_[node->raw]++;
        };
        // Receive FIFO -> SRAM moves up to kPullPerCycle packets per channel per cycle.
        for (uint32_t k = 0; k < kPullPerCycle; ++k) {
            take(Req_CHANNEL);
            take(Dat_CHANNEL);
        }
    }
}

void Soc3d::vaults() {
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
        if (id == hotspot_vault) {
            hot_resp_occ_ += resp_[id].size();
            if (!resp_[id].empty() && !port->exist_credit(op == Op::Read ? Dat_CHANNEL : Req_CHANNEL, 0)) ++hot_resp_nocrd_;
            if (resp_[id].empty()) ++hot_resp_empty_;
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
            const uint32_t hint = sp_.mode ? space_choose(id, item.src, true, item.txn) : 0u;
            if (read_data) {
                CHIDatInfo f;
                f.flit_srcid = encode(id);
                f.flit_tgtid = encode(item.src);
                f.flit_txnid = item.txn;
                f.flit_opcode = 2;
                f.flit_paid = 1;
                if (sp_.mode) f.flit_cbusy = hint;
                if (scheme == "hybrid" && cross) f.flit_cbusy_src = kTurnMark;
                port->send_flit(Dat_CHANNEL, f, 0);
            } else {
                CHIReqInfo f;
                f.flit_srcid = encode(id);
                f.flit_tgtid = encode(item.src);
                f.flit_txnid = item.txn;
                f.flit_opcode = 3;
                f.flit_paid = 1;
                if (sp_.mode) f.flit_cbusy = hint;
                if (scheme == "hybrid" && cross) f.flit_cbusy_src = kTurnMark;
                port->send_flit(Req_CHANNEL, f, 0);
            }
            if (scheme == "hybrid" && cross) cores_[id].tokens[macro]--;
            resp_[id].pop_front();
            egress_resp_[id]++;
            cma_note_return(id, item.txn);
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
        for (const auto& pending : cores_[s].waiting) note(s, pending.dst);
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

uint32_t Soc3d::cma_src_macro(uint32_t s, uint32_t d) {
    if (row_of(s) == row_of(d)) return h_ring(row_of(s));
    if (col_of(s) == col_of(d)) return v_ring(col_of(s));
    return h_ring(row_of(s));
}

void Soc3d::cma_init() {
    if (cma_ctrl_latency == 0) throw std::invalid_argument("cma control latency must be positive");
    cma_.enabled = true;
    cma_.credit_init = cma_credits;
    cma_.epoch = cma_epoch;
    cma_.ctrl_latency = cma_ctrl_latency;
    cma_.release_backlog = cma_toff;
    cma_.grant_max = cma_gmax;
    cma_.release_epochs = cma_release;
    cma_.hot_limit = cma_k;
    cma_.onset_epochs = cma_onset;
    cma_.flat = cma_flat;
    cma_.credit_step = cma_cinc;
    cma_.credit_min = cma_cmin;
    cma_.credit_max = cma_cmax;
    // CLI refuse / AIMD thresholds are counts per 16 cycles.
    cma_.refuse_thresh = std::max<uint32_t>(1, (cma_refuse * cma_.epoch + 8) / 16);
    cma_.aimd_hi = (cma_aimd_hi * cma_.epoch + 8) / 16;
    cma_.aimd_lo = (cma_aimd_lo * cma_.epoch) / 16;
    for (uint32_t d = 0; d < kCores; ++d) cma_.sink_cap[d] = cma_.credit_init;
    cma_.credited.assign(1u << 22, 0);
}

void Soc3d::cma_detect() {
    if (!cma_.enabled) return;
    if (cma_.sink_ports[0].empty()) {
        const uint32_t reqch = op == Op::Read ? 0u : 3u;
        for (uint32_t i = 0; i < kCores; ++i) {
            auto pick = [&](uint32_t ring, uint32_t csid) {
                auto* cs = noc_->m_ringList.at(ring)->m_networkList.at(reqch).at(0)->m_csList.at(csid);
                for (auto* ni : cs->m_niList)
                    if (ni && !dynamic_cast<TNetworkInterfaceRbrg*>(ni)) cma_.sink_ports[i].push_back(ni);
            };
            pick(h_ring(row_of(i)), 2 * col_of(i));
            pick(v_ring(col_of(i)), 2 * row_of(i));
        }
    }
    for (uint32_t i = 0; i < kCores; ++i) {
        bool full = false;
        for (auto* ni : cma_.sink_ports[i]) full = full || ni->m_isOutFull;
        if (full) cma_.refuse_count[i]++;
    }
}

void Soc3d::cma_apply_grants() {
    if (!cma_.enabled) return;
    // Grant batches arrive at the sources L cycles after the arbiter decides.
    while (!cma_.pending.empty() && cma_.pending.front().apply <= ticks_) {
        auto& b = cma_.pending.front();
        for (uint32_t d = 0; d < kCores; ++d) {
            if (!cma_.hot_at_source[d]) continue;
            for (uint32_t c = 0; c < kCores; ++c) {
                cma_.expired[d] += cma_.token[c][d];
                cma_.token[c][d] = 0;
            }
            cma_.hot_at_source[d] = false;
        }
        for (uint32_t d : b.hots) cma_.hot_at_source[d] = true;
        for (auto& g : b.grants) {
            cma_.token[g.core][g.dst] = static_cast<uint8_t>(std::min<uint32_t>(255, g.n));
            if (!arb_grant_tick_) arb_grant_tick_ = ticks_;
        }
        cma_.pending.pop_front();
    }
}

bool Soc3d::cma_admit(uint32_t src, uint32_t dst) {
    if (!cma_.enabled || !cma_.hot_at_source[dst]) return true;
    if (cma_.token[src][dst] == 0) {
        cma_.want[src][dst] = true;
        ++token_blocked_;
        return false;
    }
    return true;
}

void Soc3d::cma_commit(uint32_t src, uint32_t dst, uint32_t txn) {
    if (!cma_.enabled || !cma_.hot_at_source[dst]) return;
    cma_.token[src][dst]--;
    cma_.want[src][dst] = true;
    cma_.credited[txn & ((1u << 22) - 1)] = 1;
}

void Soc3d::cma_note_return(uint32_t sink, uint32_t txn) {
    if (!cma_.enabled) return;
    auto& bit = cma_.credited[txn & ((1u << 22) - 1)];
    if (bit) cma_.ret_credited[sink]++;
    else cma_.ret_uncredited[sink]++;
    bit = 0;
}

void Soc3d::cma_on_epoch() {
    if (!cma_.enabled || cma_.epoch == 0 || ticks_ % cma_.epoch != 0) return;
    // Every agent sends its epoch summary; it reaches the arbiter L cycles later.
    Cma::Report report;
    report.arrive = ticks_ + cma_.ctrl_latency;
    for (uint32_t i = 0; i < kCores; ++i) {
        report.credited_ret[i] = cma_.ret_credited[i];
        report.uncredited_ret[i] = cma_.ret_uncredited[i];
        report.expired[i] = cma_.expired[i];
        report.backlog[i] = static_cast<uint32_t>(staging_[i].size() + vault_[i].size() + resp_[i].size());
        report.refuse[i] = cma_.refuse_count[i];
        cma_.refuse_count[i] = 0;
        for (uint32_t d = 0; d < kCores; ++d) {
            report.want[i][d] = cma_.want[i][d] ||
                (!cores_[i].waiting.empty() && cores_[i].waiting.front().dst == d);
        }
    }
    std::memset(cma_.ret_credited, 0, sizeof(cma_.ret_credited));
    std::memset(cma_.ret_uncredited, 0, sizeof(cma_.ret_uncredited));
    std::memset(cma_.expired, 0, sizeof(cma_.expired));
    std::memset(cma_.want, 0, sizeof(cma_.want));
    cma_.reports.push_back(report);
    if (sp_.mode == 1) {
        sp_.reports.emplace_back();
        auto& sr = sp_.reports.back();
        if (sp_.switch_echo) {
            // Under P0/P1 the V->H side carries only token holders, so a departure returns a token.
            for (uint32_t p = 1; p < kPools; p += 2) {
                const uint64_t left = sp_.rb[p]->m_isLeft;
                const uint32_t n = std::min<uint32_t>(static_cast<uint32_t>(left - sp_.last_left[p]), sp_.pend_sw[p]);
                sp_.last_left[p] = left;
                sp_.pend_sw[p] -= n;
                sp_.ret[p] += n;
            }
        }
        std::memcpy(sr.ret, sp_.ret, sizeof(sr.ret));
        std::memcpy(sr.expired, sp_.expired, sizeof(sr.expired));
        std::memcpy(sr.inj_full, sp_.inj_full, sizeof(sr.inj_full));
        std::memcpy(sr.ej_ref, sp_.ej_ref, sizeof(sr.ej_ref));
        std::memset(sp_.ret, 0, sizeof(sp_.ret));
        std::memset(sp_.expired, 0, sizeof(sp_.expired));
        std::memset(sp_.inj_full, 0, sizeof(sp_.inj_full));
        std::memset(sp_.ej_ref, 0, sizeof(sp_.ej_ref));
        for (uint32_t p = 0; p < kPools; ++p) {
            auto* rb = sp_.rb[p];
            if (!rb) continue;
            sr.load[p] = static_cast<uint32_t>(rb->m_isTurnRefuse - sp_.last_turn_refuse[p]) + rb->fifoOcc(0) + rb->fifoOcc(1);
            sp_.last_turn_refuse[p] = rb->m_isTurnRefuse;
        }
        const uint32_t nrs = net_of(true), nrq = net_of(false);
        for (uint32_t d = 0; d < kCores; ++d) {
            sr.respq[d] = static_cast<uint32_t>(resp_[d].size());
            for (uint32_t side = 0; side < 2; ++side) {
                uint64_t out = 0;
                for (auto v : sp_.side_hw[nrq][d][side]->m_niOutputCnt) out += v;
                sr.ej[d][side] = static_cast<uint32_t>(out - sp_.last_ej[d][side]);
                sp_.last_ej[d][side] = out;
            }
            for (uint32_t side = 0; side < 2; ++side) {
                uint64_t in = 0;
                for (auto v : sp_.side_hw[nrs][d][side]->m_niInputCnt) in += v;
                sr.inj[d][side] = static_cast<uint32_t>(in - sp_.last_inj[d][side]);
                sp_.last_inj[d][side] = in;
            }
        }
        for (uint32_t d = 0; d < kCores; ++d) {
            auto note = [&](const VaultItem& it) {
                if (cross_ring(d, it.src) && sr.dem[d][it.src] < 0xffff) sr.dem[d][it.src]++;
            };
            for (const auto& it : staging_[d]) note(it);
            for (const auto& it : vault_[d]) note(it);
            for (const auto& it : resp_[d]) note(it);
        }
    }

    // Apply every report that has arrived, in order.
    Cma::Report last_report;
    bool have_report = false;
    while (!cma_.reports.empty() && cma_.reports.front().arrive <= ticks_) {
        const Cma::Report& r = cma_.reports.front();
        for (uint32_t d = 0; d < kCores; ++d) {
            cma_.outstanding[d] -= r.credited_ret[d] + r.expired[d];
            int64_t u = std::min<int64_t>(cma_.uncredited[d], r.uncredited_ret[d]);
            cma_.outstanding[d] -= u;
            cma_.uncredited[d] -= u;
            if (cma_.outstanding[d] < 0) cma_.outstanding[d] = 0;
            uint32_t nhot = 0;
            for (uint32_t x = 0; x < kCores; ++x) nhot += cma_.hot[x];
            cma_.last_refuse[d] = r.refuse[d];
            cma_.refuse_window[d].push_back(r.refuse[d]);
            cma_.refuse_sum[d] += r.refuse[d];
            if (cma_.refuse_window[d].size() > cma_.onset_epochs) {
                cma_.refuse_sum[d] -= cma_.refuse_window[d].front();
                cma_.refuse_window[d].pop_front();
            }
            bool trig = cma_.refuse_window[d].size() == cma_.onset_epochs &&
                cma_.refuse_sum[d] >= cma_.onset_epochs * cma_.refuse_thresh;
            if (trig && !cma_.hot[d] && nhot < cma_.hot_limit) {
                cma_.hot[d] = true;
                cma_.calm[d] = 0;
                ++cma_.onsets;
                if (!arb_onset_tick_) arb_onset_tick_ = ticks_;
                cma_.sink_cap[d] = cma_.credit_init;
                cma_.exhausted[d] = false;
                cma_.outstanding[d] = r.backlog[d];
                cma_.uncredited[d] = r.backlog[d];
            } else if (cma_.hot[d] && r.backlog[d] <= cma_.release_backlog &&
                       r.refuse[d] < cma_.refuse_thresh / 2) {
                if (++cma_.calm[d] >= cma_.release_epochs) {
                    cma_.hot[d] = false;
                    cma_.outstanding[d] = 0;
                    cma_.uncredited[d] = 0;
                }
            } else {
                cma_.calm[d] = 0;
            }
        }
        last_report = r;
        have_report = true;
        cma_.reports.pop_front();
    }
    if (!have_report) return;
    Cma::Batch b;
    b.apply = ticks_ + cma_.ctrl_latency;
    for (uint32_t d = 0; d < kCores; ++d) {
        if (!cma_.hot[d]) continue;
        ++cma_.hot_epochs;
        b.hots.push_back(d);
        if (cma_.last_refuse[d] > cma_.aimd_hi)
            cma_.sink_cap[d] = std::max(cma_.credit_min, cma_.sink_cap[d] - cma_.sink_cap[d] / 8);
        else if (cma_.last_refuse[d] <= cma_.aimd_lo && cma_.exhausted[d])
            cma_.sink_cap[d] = std::min(cma_.credit_max, cma_.sink_cap[d] + cma_.credit_step);
        const uint32_t cap_d = cma_.sink_cap[d];
        int64_t avail = static_cast<int64_t>(cap_d) - cma_.outstanding[d];
        cma_.exhausted[d] = true;
        if (avail <= 0) continue;
        std::vector<std::vector<uint32_t>> bym(kRings);
        for (uint32_t c = 0; c < kCores; ++c)
            if (c != d && last_report.want[c][d]) bym[cma_.flat ? 0 : cma_src_macro(c, d)].push_back(c);
        // Level 1: max-min across source macros. A macro's demand is nodes * Gmax.
        uint32_t mg[kRings] = {}, cap[kRings];
        for (uint32_t m = 0; m < kRings; ++m) cap[m] = static_cast<uint32_t>(bym[m].size()) * cma_.grant_max;
        uint32_t left = static_cast<uint32_t>(avail);
        while (left) {
            uint32_t act = 0;
            for (uint32_t m = 0; m < kRings; ++m) act += mg[m] < cap[m];
            if (!act) break;
            uint32_t share = std::max<uint32_t>(1, left / act);
            for (uint32_t k = 0; k < kRings && left; ++k) {
                uint32_t m = (cma_.rr_macro[d] + k) % kRings;
                if (mg[m] >= cap[m]) continue;
                uint32_t g = std::min({share, left, cap[m] - mg[m]});
                mg[m] += g;
                left -= g;
            }
        }
        cma_.rr_macro[d] = (cma_.rr_macro[d] + 1) % kRings;
        // Level 2: round-robin across requesting nodes inside the macro.
        for (uint32_t m = 0; m < kRings; ++m) {
            auto& v = bym[m];
            if (v.empty() || !mg[m]) continue;
            std::vector<uint32_t> give(v.size(), 0);
            uint32_t q = mg[m], start = cma_.rr_node[m][d] % v.size(), i = 0;
            while (q) {
                auto& gv = give[(start + i) % v.size()];
                if (gv < cma_.grant_max) {
                    ++gv;
                    --q;
                }
                ++i;
            }
            cma_.rr_node[m][d] = (start + 1) % v.size();
            for (size_t j = 0; j < v.size(); ++j) {
                if (!give[j]) continue;
                b.grants.push_back({v[j], d, give[j]});
                cma_.grants_total += give[j];
            }
        }
        cma_.outstanding[d] += static_cast<int64_t>(cap_d) - cma_.outstanding[d] - left;
        cma_.exhausted[d] = left == 0;
    }
    if (sp_.mode == 1) space_on_epoch(b.hots, b.grants);
    cma_.pending.push_back(std::move(b));
}

uint32_t Soc3d::net_of(bool resp) const { return ((op == Op::Read) == resp) ? 1u : 0u; }

void Soc3d::space_init() {
    sp_.alt_req.assign(1u << 22, 0);
    sp_.alt_resp.assign(1u << 22, 0);
    sp_.two_turn = two_turn;
    sp_.B = space_b;
    sp_.qstep = space_qstep;
    sp_.qmax = 8;
    sp_.margin = 0;
    sp_.backlog_q = 8;
    sp_.sat = 12;
    sp_.switch_echo = true;
    // Switch-echo return counts every V->H departure as a token holder. That is true
    // for P0/P1 only. Two-turn choices share a ring with the default path, so a
    // departure is not necessarily a token, and the token would never come back.
    if (sp_.switch_echo && sp_.two_turn)
        throw std::invalid_argument("switch echo needs p01 tables");
    sp_.req_en = true;
    sp_.resp_en = true;
    sp_.rng ^= inject_seed * 0x9E3779B97F4A7C15ull;
    for (uint32_t i = 0; i < kCores; ++i) {
        sp_.mid_resp[i] = fixed_resp_row(i);
        sp_.mid_req[i] = fixed_req_col(i);
    }
    auto find = [&](uint32_t ch, uint32_t ring, uint32_t cs, bool rbrg) -> TNetworkInterfaceBase* {
        auto* station = noc_->m_ringList.at(ring)->m_networkList.at(ch).at(0)->m_csList.at(cs);
        for (auto* ni : station->m_niList) {
            if (!ni) continue;
            auto* r = dynamic_cast<TNetworkInterfaceRbrg*>(ni);
            if (rbrg && r && r->m_ringId == ring && r->m_csId == cs) return ni;
            if (!rbrg && !r) return ni;
        }
        return nullptr;
    };
    for (uint32_t net = 0; net < 2; ++net) {
        const uint32_t ch = net ? 3u : 0u;
        for (uint32_t i = 0; i < kCores; ++i) {
            const uint32_t r = row_of(i), c = col_of(i);
            sp_.side_ni[net][i][0] = find(ch, h_ring(r), 2 * c, false);
            sp_.side_ni[net][i][1] = find(ch, v_ring(c), 2 * r, false);
            sp_.side_hw[net][i][0] = noc_->m_ringList.at(h_ring(r))->m_networkList.at(ch).at(0)->m_csList.at(2 * c)->m_pCsHighWay;
            sp_.side_hw[net][i][1] = noc_->m_ringList.at(v_ring(c))->m_networkList.at(ch).at(0)->m_csList.at(2 * r)->m_pCsHighWay;
            sp_.rb[pool_id(net, r, c, 0)] = dynamic_cast<TNetworkInterfaceRbrg*>(find(ch, h_ring(r), 2 * c + 1, true));
            sp_.rb[pool_id(net, r, c, 1)] = dynamic_cast<TNetworkInterfaceRbrg*>(find(ch, v_ring(c), 2 * r + 1, true));
            if (!sp_.side_ni[net][i][0] || !sp_.side_ni[net][i][1] || !sp_.rb[pool_id(net, r, c, 0)] || !sp_.rb[pool_id(net, r, c, 1)])
                throw std::runtime_error("space_init: missing NI");
        }
    }
}

void Soc3d::space_sample() {
    if (!sp_.mode) return;
    const uint32_t rq = net_of(false), rs = net_of(true);
    for (uint32_t i = 0; i < kCores; ++i) {
        for (uint32_t side = 0; side < 2; ++side) {
            if (sp_.side_ni[rs][i][side]->getCreditNum() == 0) sp_.inj_full[i][side]++;
            if (sp_.side_ni[rq][i][side]->m_isOutFull) sp_.ej_ref[i][side]++;
        }
    }
}

void Soc3d::space_apply() {
    if (sp_.mode != 1) return;
    while (!sp_.pending.empty() && sp_.pending.front().first <= ticks_) {
        for (uint32_t n = 0; n < kCores; ++n)
            for (uint32_t p = 0; p < kPools; ++p) {
                if (!sp_.tok[n][p]) continue;
                sp_.expired[p] += sp_.tok[n][p];
                sp_.tok[n][p] = 0;
            }
        for (const auto& g : sp_.pending.front().second)
            sp_.tok[g.node][g.pool] = static_cast<uint8_t>(std::min<uint32_t>(255, sp_.tok[g.node][g.pool] + g.n));
        sp_.pending.pop_front();
    }
    while (!sp_.pending_mid.empty() && sp_.pending_mid.front().first <= ticks_) {
        const auto& m = sp_.pending_mid.front().second;
        for (uint32_t d = 0; d < kCores; ++d) {
            sp_.mid_resp[d] = m.first[d];
            sp_.mid_req[d] = m.second[d];
        }
        sp_.pending_mid.pop_front();
    }
}

void Soc3d::space_on_epoch(const std::vector<uint32_t>& hots, const std::vector<Cma::Grant>& cma_grants) {
    Space::Report last;
    bool have = false;
    // Space reports are pushed in lockstep with CMA reports. The CMA loop has already popped
    // every arrived report, so the arrived space reports are the surplus at the front.
    while (!sp_.reports.empty() && sp_.reports.size() > cma_.reports.size()) {
        const auto& r = sp_.reports.front();
        for (uint32_t p = 0; p < kPools; ++p) {
            sp_.used[p] -= static_cast<int32_t>(r.ret[p] + r.expired[p]);
            if (sp_.used[p] < 0) sp_.used[p] = 0;
        }
        last = r;
        have = true;
        sp_.reports.pop_front();
    }
    if (!have) return;
    const uint32_t nrq = net_of(false), nrs = net_of(true);
    bool is_hot[kCores] = {};
    for (uint32_t d : hots) is_hot[d] = true;
    for (uint32_t d = 0; d < kCores; ++d) {
        if (is_hot[d]) continue;
        if (sp_.q_resp[d]) {
            sp_.q_resp[d] = 0;
            ++sp_.q_changes;
        }
        if (sp_.q_req[d]) {
            sp_.q_req[d] = 0;
            ++sp_.q_changes;
        }
    }
    int32_t avail[kPools];
    for (uint32_t p = 0; p < kPools; ++p) avail[p] = std::max<int32_t>(0, static_cast<int32_t>(sp_.B) - sp_.used[p]);
    std::vector<Space::Grant> grants;
    auto give = [&](uint32_t node, uint32_t pool, uint32_t n) {
        if (!n) return;
        grants.push_back({node, pool, n});
        avail[pool] -= static_cast<int32_t>(n);
        sp_.used[pool] += static_cast<int32_t>(n);
    };
    std::vector<uint32_t> mid_resp(sp_.mid_resp, sp_.mid_resp + kCores);
    std::vector<uint32_t> mid_req(sp_.mid_req, sp_.mid_req + kCores);
    for (uint32_t d : hots) {
        const uint32_t rd = row_of(d), cd = col_of(d);
        auto step = [&](uint32_t& q, uint32_t def, uint32_t alt) {
            const uint32_t before = q;
            if (def > alt + sp_.margin) q = std::min(sp_.qmax, q + sp_.qstep);
            else q = q >= sp_.qstep ? q - sp_.qstep : 0;
            if (q != before) ++sp_.q_changes;
        };
        // The injection lane never refuses, so a standing response queue is the default lane's refusal.
        step(sp_.q_resp[d], last.respq[d] > sp_.backlog_q ? last.inj[d][0] : 0, last.inj[d][1]);
        // Requests: V-side ejection refusals, or a V-side lane that is already saturated.
        const uint32_t sat = (sp_.sat * cma_.epoch + 8) / 16;
        const bool v_sat = last.ej[d][1] >= sat && last.ej[d][1] > last.ej[d][0];
        step(sp_.q_req[d], last.ej_ref[d][1] + (v_sat ? 1u + sp_.margin + last.ej_ref[d][0] : 0u), last.ej_ref[d][0]);
        if (sp_.resp_en && sp_.q_resp[d]) {
            uint32_t n = 0;
            for (uint32_t c = 0; c < kCores; ++c) n += last.dem[d][c];
            n = std::min<uint32_t>(n, cma_.epoch * kVaultBw);
            uint32_t a = (sp_.q_resp[d] * n + 7) / 8;
            std::vector<uint32_t> tok(kPools, 0);
            for (uint32_t k = 0; k < kCores && a; ++k) {
                const uint32_t c = (sp_.rr_dst[d] + k) % kCores;
                uint32_t dem = last.dem[d][c];
                if (!dem) continue;
                const uint32_t p1 = pool_id(nrs, row_of(c), cd, 1);
                uint32_t g = std::min<uint32_t>({dem, a, static_cast<uint32_t>(std::max(0, avail[p1] - static_cast<int32_t>(tok[p1])))});
                tok[p1] += g;
                a -= g;
                dem -= g;
                const uint32_t rm = mid_resp[d];
                if (sp_.two_turn && dem && a && rm != row_of(c) && rm != rd) {
                    const uint32_t pa = pool_id(nrs, rm, cd, 1), pb = pool_id(nrs, rm, col_of(c), 0);
                    uint32_t g2 = std::min<uint32_t>({dem, a,
                        static_cast<uint32_t>(std::max(0, avail[pa] - static_cast<int32_t>(tok[pa]))),
                        static_cast<uint32_t>(std::max(0, avail[pb] - static_cast<int32_t>(tok[pb])))});
                    tok[pa] += g2;
                    tok[pb] += g2;
                    a -= g2;
                }
            }
            sp_.rr_dst[d] = (sp_.rr_dst[d] + 1) % kCores;
            for (uint32_t p = 0; p < kPools; ++p) give(d, p, tok[p]);
        }
        if (sp_.req_en && sp_.q_req[d]) {
            uint32_t total = 0;
            for (const auto& g : cma_grants)
                if (g.dst == d && cross_ring(g.core, d)) total += g.n;
            uint32_t a = (sp_.q_req[d] * total + 7) / 8;
            for (const auto& g : cma_grants) {
                if (!a) break;
                if (g.dst != d || !cross_ring(g.core, d)) continue;
                const uint32_t c = g.core;
                const uint32_t p1 = pool_id(nrq, rd, col_of(c), 1);
                uint32_t ntok = std::min<uint32_t>({g.n, a, static_cast<uint32_t>(std::max(0, avail[p1]))});
                give(c, p1, ntok);
                a -= ntok;
                const uint32_t cm = mid_req[d];
                uint32_t left = g.n - ntok;
                if (sp_.two_turn && left && a && cm != col_of(c) && cm != cd) {
                    const uint32_t pa = pool_id(nrq, row_of(c), cm, 0), pb = pool_id(nrq, rd, cm, 1);
                    uint32_t n2 = std::min<uint32_t>({left, a, static_cast<uint32_t>(std::max(0, avail[pa])),
                                                      static_cast<uint32_t>(std::max(0, avail[pb]))});
                    give(c, pa, n2);
                    give(c, pb, n2);
                    a -= n2;
                }
            }
        }
    }
    const uint64_t apply = ticks_ + cma_.ctrl_latency;
    sp_.pending.emplace_back(apply, std::move(grants));
    sp_.pending_mid.emplace_back(apply, std::make_pair(std::move(mid_resp), std::move(mid_req)));
}

uint32_t Soc3d::space_choose(uint32_t s, uint32_t d, bool resp, uint32_t txn) {
    if (!sp_.mode || !cross_ring(s, d)) return 0;
    const uint32_t net = net_of(resp);
    const uint32_t rs = row_of(s), cs = col_of(s), rd = row_of(d), cd = col_of(d);
    PathKind kind = kP0;
    uint32_t mid = 0, pa = ~0u, pb = ~0u;
    if (sp_.mode == 2) {
        const uint32_t classes = sp_.two_turn ? 4 : 2;
        sp_.rng ^= sp_.rng << 13;
        sp_.rng ^= sp_.rng >> 7;
        sp_.rng ^= sp_.rng << 17;
        kind = static_cast<PathKind>(sp_.rng % classes);
        if (kind == kP2) mid = fixed_req_col(d);
        else if (kind == kP3) mid = fixed_resp_row(s);
    } else if (sp_.mode == 1) {
        const uint32_t p1 = pool_id(net, rd, cs, 1);
        if (sp_.tok[s][p1]) {
            kind = kP1;
            sp_.tok[s][p1]--;
        } else if (sp_.two_turn && resp) {
            const uint32_t rm = sp_.mid_resp[s];
            if (rm != rs && rm != rd) {
                const uint32_t qa = pool_id(net, rm, cs, 1), qb = pool_id(net, rm, cd, 0);
                if (sp_.tok[s][qa] && sp_.tok[s][qb]) {
                    kind = kP3;
                    mid = rm;
                    sp_.tok[s][qa]--;
                    sp_.tok[s][qb]--;
                }
            }
        } else if (sp_.two_turn && !resp) {
            const uint32_t cm = sp_.mid_req[d];
            if (cm != cs && cm != cd) {
                const uint32_t qa = pool_id(net, rs, cm, 0), qb = pool_id(net, rd, cm, 1);
                if (sp_.tok[s][qa] && sp_.tok[s][qb]) {
                    kind = kP2;
                    mid = cm;
                    sp_.tok[s][qa]--;
                    sp_.tok[s][qb]--;
                }
            }
        }
    }
    sp_.mix[kind]++;
    if (kind == kP0) return 0;
    switch (kind) {
        case kP1: pa = pool_id(net, rd, cs, 1); break;
        case kP2: pa = pool_id(net, rs, mid, 0); pb = pool_id(net, rd, mid, 1); break;
        case kP3: pa = pool_id(net, mid, cs, 1); pb = pool_id(net, mid, cd, 0); break;
        default: break;
    }
    if (sp_.mode == 1 && sp_.switch_echo) sp_.pend_sw[pa]++;
    auto& slot = (resp ? sp_.alt_resp : sp_.alt_req)[txn & ((1u << 22) - 1)];
    slot = (pa + 1) | (pb == ~0u ? 0u : (pb + 1) << 16);
    for (uint32_t p : {pa, pb}) {
        if (p == ~0u) continue;
        sp_.max_inflight_pool = std::max(sp_.max_inflight_pool, ++sp_.inflight[p]);
    }
    ++sp_.inflight_total;
    return route_index(kind);
}

void Soc3d::space_echo(uint32_t txn, bool resp) {
    if (!sp_.mode) return;
    auto& slot = (resp ? sp_.alt_resp : sp_.alt_req)[txn & ((1u << 22) - 1)];
    if (!slot) return;
    for (uint32_t v : {slot & 0xffffu, slot >> 16}) {
        if (!v) continue;
        if (sp_.mode == 1 && !sp_.switch_echo) sp_.ret[v - 1]++;
        sp_.inflight[v - 1]--;
    }
    sp_.inflight_total--;
    slot = 0;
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
            while (port->outstanding_reservations(channel, 0) < kRecvFifo && port->credit_room(channel, 0) > 0)
                port->send_credit(channel, 0);
        }
    }
    vaults();
    apply_grants();
    arbitrate();
    cma_detect();
    if (sp_.mode) space_sample();
    cma_apply_grants();
    if (sp_.mode) space_apply();
    cma_on_epoch();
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
    std::vector<uint32_t> lats, offer_lats;
    lats.reserve(done_.size());
    offer_lats.reserve(done_.size());
    uint64_t victim_last = 0, hot_last = 0, last = 0;
    uint64_t victim_n = 0, hot_n = 0;
    for (const auto& d : done_) {
        lats.push_back(d.lat);
        offer_lats.push_back(d.lat_offer);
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
       << "  \"hotspot_vault\": " << hotspot_vault << ",\n"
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
       << "  \"avg_latency_offer\": " << (measure_done_ ? static_cast<double>(measure_lat_offer_) / measure_done_ : 0) << ",\n"
       << "  \"p99_latency_offer\": " << pct(offer_lats, 0.99) << ",\n"
       << "  \"dst_cap\": " << dst_cap << ",\n"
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
       << "  \"switches_counted\": " << switches << ",\n"
       << "  \"hot_cs\": {" << [&]() {
              std::string o;
              const char* rn[2] = {"H", "V"};
              const uint32_t rings[2] = {h_ring(row_of(hotspot_vault)), v_ring(col_of(hotspot_vault))};
              const uint32_t css[2] = {2 * col_of(hotspot_vault), 2 * row_of(hotspot_vault)};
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
              return o;
          }() << "},\n"
       << "  \"hot_resp_avg\": " << (ticks_ ? double(hot_resp_occ_) / ticks_ : 0) << ",\n"
       << "  \"hot_resp_nocredit_cycles\": " << hot_resp_nocrd_ << ",\n"
       << "  \"hot_resp_empty_cycles\": " << hot_resp_empty_ << ",\n"
       << "  \"hot_ingress\": " << ingress_req_[hotspot_vault] << ",\n"
       << "  \"hot_egress\": " << egress_resp_[hotspot_vault] << ",\n"
       << "  \"hot_egress_util\": " << (last ? static_cast<double>(egress_resp_[hotspot_vault]) / last : 0) << ",\n"
       << "  \"hot_ingress_util\": " << (last ? static_cast<double>(ingress_req_[hotspot_vault]) / last : 0) << ",\n"
       << "  \"cma_epoch\": " << cma_epoch << ",\n"
       << "  \"cma_ctrl_latency\": " << cma_ctrl_latency << ",\n"
       << "  \"cma_refuse\": " << cma_refuse << ",\n"
       << "  \"cma_onset\": " << cma_onset << ",\n"
       << "  \"cma_credits\": " << cma_credits << ",\n"
       << "  \"cma_aimd_hi\": " << cma_aimd_hi << ",\n"
       << "  \"cma_aimd_lo\": " << cma_aimd_lo << ",\n"
       << "  \"cma_cinc\": " << cma_cinc << ",\n"
       << "  \"cma_cmin\": " << cma_cmin << ",\n"
       << "  \"cma_cmax\": " << cma_cmax << ",\n"
       << "  \"cma_gmax\": " << cma_gmax << ",\n"
       << "  \"cma_k\": " << cma_k << ",\n"
       << "  \"cma_toff\": " << cma_toff << ",\n"
       << "  \"cma_release\": " << cma_release << ",\n"
       << "  \"cma_flat\": " << cma_flat << ",\n"
       << "  \"cma_refuse_eff\": " << cma_.refuse_thresh << ",\n"
       << "  \"cma_aimd_hi_eff\": " << cma_.aimd_hi << ",\n"
       << "  \"cma_aimd_lo_eff\": " << cma_.aimd_lo << ",\n"
       << "  \"cma_hot_epochs\": " << cma_.hot_epochs << ",\n"
       << "  \"cma_onsets\": " << cma_.onsets << ",\n"
       << "  \"cma_grants\": " << cma_.grants_total << ",\n";
    double hot_h_util = 0, hot_v_util = 0;
    if (sp_.mode) {
        const uint32_t ch = op == Op::Read ? 3u : 0u;
        auto injected = [&](uint32_t ring, uint32_t cs) {
            auto* hw = noc_->m_ringList.at(ring)->m_networkList.at(ch).at(0)->m_csList.at(cs)->m_pCsHighWay;
            uint64_t in = 0;
            if (hw)
                for (auto v : hw->m_niInputCnt) in += v;
            return in;
        };
        const uint64_t denom = std::max<uint64_t>(1, open_loop ? ticks_ : (last ? last : ticks_));
        hot_h_util = static_cast<double>(injected(h_ring(row_of(hotspot_vault)), 2 * col_of(hotspot_vault))) / denom;
        hot_v_util = static_cast<double>(injected(v_ring(col_of(hotspot_vault)), 2 * row_of(hotspot_vault))) / denom;
    }
    double tok_avg = 0;
    uint64_t tok_p99 = 0;
    if (cma_.enabled && !token_waits_.empty()) {
        uint64_t sum = 0;
        for (uint32_t w : token_waits_) sum += w;
        tok_avg = static_cast<double>(sum) / token_waits_.size();
        tok_p99 = pct(token_waits_, 0.99);
    }
    const uint64_t onset_cycles =
        (cma_.enabled && arb_onset_tick_ && arb_grant_tick_ && arb_grant_tick_ >= arb_onset_tick_)
            ? arb_grant_tick_ - arb_onset_tick_
            : 0;
    js << "  \"path_p0\": " << (sp_.mode ? sp_.mix[0] : 0) << ",\n"
       << "  \"path_p1\": " << (sp_.mode ? sp_.mix[1] : 0) << ",\n"
       << "  \"path_p2\": " << (sp_.mode ? sp_.mix[2] : 0) << ",\n"
       << "  \"path_p3\": " << (sp_.mode ? sp_.mix[3] : 0) << ",\n"
       << "  \"space_token_max\": " << (sp_.mode ? sp_.max_inflight_pool : 0) << ",\n"
       << "  \"hot_h_util\": " << hot_h_util << ",\n"
       << "  \"hot_v_util\": " << hot_v_util << ",\n"
       << "  \"arb_onset_cycles\": " << onset_cycles << ",\n"
       << "  \"arb_token_wait_avg\": " << tok_avg << ",\n"
       << "  \"arb_token_wait_p99\": " << tok_p99 << ",\n"
       << "  \"arb_q_changes\": " << (sp_.mode == 1 ? sp_.q_changes : 0) << ",\n"
       << "  \"frozen\": " << (frozen_ ? "true" : "false") << "\n"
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
    if (scheme == "cma" || scheme == "cmaspace") cma_init();
    if (scheme == "cmaspace") sp_.mode = 1;
    if (scheme == "distspace") sp_.mode = 2;
    if (sp_.mode) space_init();
    std::cout << "run scheme " << scheme << " op " << (op == Op::Read ? "read" : "write")
              << (open_loop ? " open" : " closed") << std::endl;
    while (ticks_ < max_cycles && !all_done()) {
        step();
        if (watchdog && ticks_ > last_progress_ + watchdog) {
            frozen_ = true;
            std::cout << "FROZEN at cycle " << ticks_ << ": no completion since " << last_progress_
                      << " inflight " << live_.size() << " alt_inflight " << sp_.inflight_total << std::endl;
            break;
        }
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
    if (frozen_) return 5;
    if (!open_loop && !all_done()) return 3;
    return 0;
}

}  // namespace dram3d

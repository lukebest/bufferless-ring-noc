#include "soc.h"

#include "TBridge.h"
#include "TCrossStation.h"
#include "TCsHighWay.h"
#include "TNetwork.h"
#include "TNetworkInterface.h"
#include "TNetworkInterfaceBase.h"
#include "TReserveState.h"
#include "TRing.h"
#include "TSchedulerBridge.h"
#include "TSpdLogger.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <condition_variable>
#include <cstdlib>
#include <exception>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iomanip>
#include <iostream>
#include <iterator>
#include <map>
#include <mutex>
#include <set>
#include <sstream>
#include <thread>

namespace soc_sim {
using totem_v2_chi_ring::TMultiRing;
using totem_v2_chi_ring::TBridge;
using totem_v2_chi_ring::TNetworkInterface;
using totem_v2_chi_ring::TNetworkInterfaceBase;
using totem_v2_chi_ring::UP_DIRECTION;

static const std::vector<uint32_t> kSubs{1, 2, 1, 2};

static EndpointRole role_from_type(chi_interface::ENocDeviceType type, bool top, uint32_t raw) {
    // The reverted model treats every top-die port below 0x80 as COC.
    // topology.md puts the 8 3DIO ports at 0x50-0x57.
    if (top && raw >= 0x50 && raw <= 0x57) return EndpointRole::Dio;
    switch (type) {
        case chi_interface::AIC: return EndpointRole::Aic;
        case chi_interface::COC: return EndpointRole::Coc;
        case chi_interface::HA: return EndpointRole::Ha;
        case chi_interface::T_3DIO: return EndpointRole::Dio;
        case chi_interface::SLLC_D2D:
        case chi_interface::SLLC_D2U: return EndpointRole::Sllc;
        case chi_interface::STARS: return EndpointRole::Stars;
        default: return EndpointRole::Other;
    }
}

static chi_interface::ENocDeviceType connect_type(bool top, uint32_t raw, chi_interface::ENocDeviceType by_port) {
    if (top && raw >= 0x50 && raw <= 0x57) return chi_interface::T_3DIO;
    if (by_port != chi_interface::DEVICE_TYPE_NUM) return by_port;
    if (top && raw < 0x40) return chi_interface::AIC;
    if (top && raw < 0x80) return chi_interface::COC;
    return chi_interface::NORMAL;
}

DieBox* Soc::find_die(uint32_t die_id) {
    for (auto& die : dies)
        if (die->die_id == die_id) return die.get();
    return nullptr;
}

Endpoint* Soc::find_ep(uint32_t die_id, uint32_t raw_port) {
    auto* die = find_die(die_id);
    if (!die) return nullptr;
    for (auto& ep : die->endpoints)
        if (ep->raw_port == raw_port) return ep.get();
    return nullptr;
}

void Soc::configure(const std::string& cfg_root, const std::string& out_dir, const std::string& run_mode) {
    config_root = cfg_root;
    output_dir = out_dir;
    mode = run_mode;
    die_types.assign(chi_interface::kDieIdLimit, soc_platform::DIE_TYPE::UT_DIE);
    for (uint32_t id : chi_interface::kTopDieIds)
        die_types[id] = soc_platform::DIE_TYPE::AI_TOP_DIE;
    for (uint32_t id : chi_interface::kBottomDieIds)
        die_types[id] = soc_platform::DIE_TYPE::AI_BOTTOM_DIE;

    die_ids.clear();
    if (mode == "A") {
        die_ids = {0};
        connect_devices = false;
        run_traffic = false;
    } else if (mode == "B") {
        die_ids = {1, 0};
        connect_devices = true;
        run_traffic = true;
    } else {
        const uint32_t ntop = std::min(top_die_count, chi_interface::kSocTopDieCount);
        std::set<uint32_t> bots;
        for (uint32_t i = 0; i < ntop; ++i) {
            uint32_t top = chi_interface::kTopDieIds[i];
            die_ids.push_back(top);
            bots.insert(chi_interface::soc_bottom_for_top(top));
        }
        for (uint32_t b : bots) die_ids.push_back(b);
        connect_devices = true;
        run_traffic = true;
    }
}

void Soc::construct() {
    SPD_LOGGER::esl_log::set_interval(1e9);
    for (uint32_t die_id : die_ids) {
        auto box = std::make_unique<DieBox>();
        box->die_id = die_id;
        box->type = die_types[die_id];
        const bool top = box->type == soc_platform::DIE_TYPE::AI_TOP_DIE;
        const std::string cfg = config_root + (top ? "/parameter_AI_top/" : "/parameter_AI_bottom/");
        const double period = top ? kTopNocPeriodNs : kBottomNocPeriodNs;
        const double freq = top ? 2.5 : 1.8;
        box->cfg.bind(0, die_id, box->type, cfg, period, freq, &die_types);
        const std::string many = cfg + "ring_cfg/manyring.csv";
        const std::string name = (top ? "top" : "bot") + std::to_string(die_id);
        try {
            std::cout << "construct " << name << " from " << many << std::endl;
            box->ring = std::make_unique<TMultiRing>(name, many, &box->cfg);
            box->constructed = true;
            box->ring_cnt = box->ring->m_ringCnt;
            box->hring_cnt = box->ring->m_hRingCnt;
            dump_routes(*box);
            std::cout << "constructed " << name << " rings=" << box->ring_cnt << std::endl;
        } catch (const std::exception& e) {
            box->construct_error = e.what();
            abort_note = name + ": " + e.what();
            std::cerr << "construct failed " << name << ": " << e.what() << std::endl;
        }
        dies.push_back(std::move(box));
        if (!abort_note.empty()) break;
    }
}

void Soc::dump_routes(DieBox& die) {
    if (!die.ring) return;
    for (uint32_t ch = 0; ch < 4; ++ch) {
        RouteStats st;
        const auto& srcs = die.ring->m_routerMap.at(ch);
        for (const auto& src : srcs) {
            for (const auto& dst : src.second) {
                ++st.pairs;
                const auto& r = dst.second;
                if (!r.m_isCanArrived) continue;
                ++st.reachable;
                if (r.m_vringDetourIdx != UINT32_MAX) ++st.detour;
                size_t hops = 0;
                if (!r.m_routerPath.empty()) hops = r.m_routerPath.front().size() > 0 ? r.m_routerPath.front().size() - 1 : 0;
                if (hops <= 1) ++st.hop0;
                else if (hops <= 3) ++st.hop1;
                else ++st.hop2;
            }
        }
        die.routes[ch] = st;
    }
}

void Soc::dump_return_routes() {
    const std::string text_dir = (std::filesystem::path(output_dir) / "out").string();
    std::filesystem::create_directories(text_dir);
    std::ofstream out(text_dir + "/return_routes.csv");
    out << "die,channel,ha_raw,ha_enc,dio_raw,dio_enc,has,arrived,hops\n";
    uint64_t pairs = 0, arrived = 0;
    for (auto& die : dies) {
        if (!die->ring || die->type != soc_platform::DIE_TYPE::AI_BOTTOM_DIE) continue;
        std::vector<std::pair<uint32_t, uint32_t>> has, dios;
        for (const auto& kv : die->ring->m_portIdToChiId) {
            uint32_t enc = kv.first;
            uint32_t raw = die->cfg.m_pDaw->getPortId(enc);
            if (raw >= 0x200 && raw < 0x260) has.push_back({raw, enc});
            if (raw >= 0x100 && raw < 0x180) dios.push_back({raw, enc});
        }
        for (uint32_t ch : {static_cast<uint32_t>(chi_interface::Rsp_CHANNEL),
                            static_cast<uint32_t>(chi_interface::Dat_CHANNEL)}) {
            if (ch >= die->ring->m_routerMap.size()) continue;
            const auto& srcs = die->ring->m_routerMap.at(ch);
            for (const auto& ha : has) {
                for (const auto& dio : dios) {
                    bool has_entry = srcs.count(ha.second) && srcs.at(ha.second).count(dio.second);
                    bool ok = false;
                    uint32_t hops = 0;
                    if (has_entry) {
                        const auto& r = srcs.at(ha.second).at(dio.second);
                        ok = r.m_isCanArrived;
                        if (!r.m_routerPath.empty() && !r.m_routerPath.front().empty())
                            hops = static_cast<uint32_t>(r.m_routerPath.front().size() - 1);
                    }
                    ++pairs;
                    if (ok) ++arrived;
                    out << die->die_id << ',' << ch << ',' << ha.first << ',' << ha.second << ','
                        << dio.first << ',' << dio.second << ',' << has_entry << ',' << ok << ','
                        << hops << '\n';
                }
            }
        }
    }
    std::ofstream sum(text_dir + "/return_routes_summary.txt");
    sum << "pairs " << pairs << " arrived " << arrived << "\n";
    if (pairs)
        sum << "frac " << (100.0 * arrived / pairs) << "\n";
}

void Soc::dump_top_routes() {
    const std::string text_dir = (std::filesystem::path(output_dir) / "out").string();
    std::filesystem::create_directories(text_dir);
    std::ofstream out(text_dir + "/top_routes.csv");
    out << "core,aic_raw,aic_enc,coc_raw,coc_enc,req_fwd,dat_fwd,dat_back,rsp_back,ok\n";
    for (auto& die : dies) {
        if (!die->ring || die->type != soc_platform::DIE_TYPE::AI_TOP_DIE) continue;
        for (uint32_t c = 0; c < 10; ++c) {
            for (uint32_t side = 0; side < 2; ++side) {
                auto* aic = find_ep(die->die_id, 2 * c + side);
                if (!aic) continue;
                for (uint32_t p = 0x40; p <= 0x4f; ++p) {
                    auto* coc = find_ep(die->die_id, p);
                    if (!coc) continue;
                    bool req_fwd = route_ok(*die, chi_interface::Req_CHANNEL, aic->encoded_port, coc->encoded_port);
                    bool dat_fwd = route_ok(*die, chi_interface::Dat_CHANNEL, aic->encoded_port, coc->encoded_port);
                    bool dat_back = route_ok(*die, chi_interface::Dat_CHANNEL, coc->encoded_port, aic->encoded_port);
                    bool rsp_back = route_ok(*die, chi_interface::Rsp_CHANNEL, coc->encoded_port, aic->encoded_port);
                    bool ok = req_fwd && dat_fwd && dat_back && rsp_back;
                    out << c << ',' << aic->raw_port << ',' << aic->encoded_port << ','
                        << coc->raw_port << ',' << coc->encoded_port << ','
                        << req_fwd << ',' << dat_fwd << ',' << dat_back << ',' << rsp_back << ','
                        << ok << '\n';
                }
            }
        }
    }
}

void Soc::dump_ring_counts() {
    const std::string text_dir = (std::filesystem::path(output_dir) / "out").string();
    std::filesystem::create_directories(text_dir);
    std::ofstream detail(text_dir + "/core_ring_counts.csv");
    detail << "role,core,port,raw,ring,channel,sub,inject_succ,inject_attempt,inject_fail,fc_blocked,eject_succ,eject_fail\n";
    std::ofstream summary(text_dir + "/core_ring_summary.csv");
    summary << "core,inject_succ,inject_attempt,inject_fail,fc_blocked,eject_succ,eject_fail,tx_req,tx_dat,rx_rsp,rx_dat\n";

    struct Agg {
        uint64_t inject_succ = 0, inject_attempt = 0, inject_fail = 0, fc_blocked = 0;
        uint64_t eject_succ = 0, eject_fail = 0;
        uint64_t tx_req = 0, tx_dat = 0, rx_rsp = 0, rx_dat = 0;
    };
    std::array<Agg, 10> cores{};

    for (auto& die : dies) {
        if (!die->ring) continue;
        for (auto& ep : die->endpoints) {
            if (ep->role != EndpointRole::Aic && ep->role != EndpointRole::Coc) continue;
            uint32_t ring_id = 0, cs_id = 0;
            try {
                ring_id = die->ring->getRingIdFromPortId(ep->encoded_port);
                cs_id = die->ring->getCsIdFromPortId(ep->encoded_port);
            } catch (...) {
                continue;
            }
            const char* role = ep->role == EndpointRole::Aic ? "aic" : "coc";
            int core = -1;
            if (ep->role == EndpointRole::Aic && ep->raw_port < 20)
                core = static_cast<int>(ep->raw_port / 2);
            for (auto* ring : die->ring->m_ringList) {
                if (ring->m_ringId != ring_id) continue;
                for (uint32_t ch = 0; ch < ring->m_networkList.size(); ++ch) {
                    for (auto* net : ring->m_networkList[ch]) {
                        if (!net || cs_id >= net->m_csList.size()) continue;
                        auto* cs = net->m_csList[cs_id];
                        if (!cs || !cs->m_pCsHighWay) continue;
                        auto* hw = cs->m_pCsHighWay;
                        uint64_t inj_s = 0, inj_f = 0, ej_s = 0, ej_f = 0, att = 0, fcb = 0;
                        if (hw->m_niInputCnt.size() > UP_DIRECTION) inj_s += hw->m_niInputCnt.at(UP_DIRECTION);
                        if (hw->m_niOutputCnt.size() > UP_DIRECTION) ej_s += hw->m_niOutputCnt.at(UP_DIRECTION);
                        if (hw->m_inputFailCntList.size() > UP_DIRECTION)
                            for (auto v : hw->m_inputFailCntList.at(UP_DIRECTION)) inj_f += v;
                        if (hw->m_outputFailCntList.size() > UP_DIRECTION)
                            for (auto v : hw->m_outputFailCntList.at(UP_DIRECTION)) ej_f += v;
                        TNetworkInterfaceBase* ni = nullptr;
                        if (hw->m_linkNi.size() > UP_DIRECTION) ni = hw->m_linkNi.at(UP_DIRECTION);
                        if (!ni && cs->m_niList.size() > UP_DIRECTION) ni = cs->m_niList.at(UP_DIRECTION);
                        if (ni) {
                            for (auto v : ni->m_injectAttemptCnt) att += v;
                            for (size_t d = 0; d < ni->m_injectFailCntAll.size(); ++d) {
                                uint64_t all = ni->m_injectFailCntAll.at(d);
                                uint64_t nofc = d < ni->m_injectFailCntNoFlowCtrl.size()
                                                   ? ni->m_injectFailCntNoFlowCtrl.at(d)
                                                   : 0;
                                fcb += (all > nofc) ? (all - nofc) : 0;
                            }
                        }
                        detail << role << ',' << (core < 0 ? -1 : core) << ',' << ep->encoded_port << ','
                               << ep->raw_port << ',' << ring_id << ',' << ch << ',' << net->m_subChannel
                               << ',' << inj_s << ',' << att << ',' << inj_f << ',' << fcb << ','
                               << ej_s << ',' << ej_f << '\n';
                        if (core >= 0 && core < 10) {
                            cores[core].inject_succ += inj_s;
                            cores[core].inject_attempt += att;
                            cores[core].inject_fail += inj_f;
                            cores[core].fc_blocked += fcb;
                            cores[core].eject_succ += ej_s;
                            cores[core].eject_fail += ej_f;
                        }
                    }
                }
            }
            if (core >= 0 && core < 10) {
                cores[core].tx_req += ep->tx_req;
                cores[core].tx_dat += ep->tx_dat;
                cores[core].rx_rsp += ep->rx_rsp;
                cores[core].rx_dat += ep->rx_dat;
            }
        }
    }
    for (uint32_t c = 0; c < 10; ++c) {
        const auto& a = cores[c];
        summary << c << ',' << a.inject_succ << ',' << a.inject_attempt << ',' << a.inject_fail << ','
                << a.fc_blocked << ',' << a.eject_succ << ',' << a.eject_fail << ','
                << a.tx_req << ',' << a.tx_dat << ',' << a.rx_rsp << ',' << a.rx_dat << '\n';
    }
}

void Soc::dump_die_ring_summary() {
    const std::string text_dir = (std::filesystem::path(output_dir) / "out").string();
    std::filesystem::create_directories(text_dir);
    std::ofstream out(text_dir + "/die_ring_summary.csv");
    out << "die,role,core,inject_succ,inject_attempt,inject_fail,fc_blocked,eject_succ,eject_fail,"
           "tx_req,tx_dat,rx_rsp,rx_dat\n";
    struct Agg {
        uint64_t inject_succ = 0, inject_attempt = 0, inject_fail = 0, fc_blocked = 0;
        uint64_t eject_succ = 0, eject_fail = 0;
        uint64_t tx_req = 0, tx_dat = 0, rx_rsp = 0, rx_dat = 0;
    };
    struct Key {
        uint32_t die = 0;
        std::string role;
        uint32_t core = 0;
        bool operator<(const Key& o) const {
            if (die != o.die) return die < o.die;
            if (role != o.role) return role < o.role;
            return core < o.core;
        }
    };
    std::map<Key, Agg> rows;
    for (auto& die : dies) {
        if (!die->ring) continue;
        for (auto& ep : die->endpoints) {
            if (ep->role != EndpointRole::Aic && ep->role != EndpointRole::Ha) continue;
            Key key;
            key.die = die->die_id;
            if (ep->role == EndpointRole::Aic && ep->raw_port < 20) {
                key.role = "aic";
                key.core = ep->raw_port / 2;
            } else if (ep->role == EndpointRole::Ha && ep->raw_port >= 0x200 && ep->raw_port < 0x260) {
                key.role = "ha";
                key.core = ep->raw_port - 0x200;
            } else {
                continue;
            }
            auto& agg = rows[key];
            agg.tx_req += ep->tx_req;
            agg.tx_dat += ep->tx_dat;
            agg.rx_rsp += ep->rx_rsp;
            agg.rx_dat += ep->rx_dat;
            collect_dat_nis(*die, ep->encoded_port, [&](TNetworkInterfaceBase* ni) {
                for (auto v : ni->m_injectAttemptCnt) agg.inject_attempt += v;
                for (auto v : ni->m_injectSuccCnt) agg.inject_succ += v;
                for (size_t d = 0; d < ni->m_injectFailCntAll.size(); ++d) {
                    uint64_t all = ni->m_injectFailCntAll.at(d);
                    uint64_t nofc = d < ni->m_injectFailCntNoFlowCtrl.size()
                                        ? ni->m_injectFailCntNoFlowCtrl.at(d)
                                        : 0;
                    agg.fc_blocked += (all > nofc) ? (all - nofc) : 0;
                    agg.inject_fail += all;
                }
            });
        }
    }
    for (const auto& kv : rows) {
        const auto& k = kv.first;
        const auto& a = kv.second;
        out << k.die << ',' << k.role << ',' << k.core << ',' << a.inject_succ << ','
            << a.inject_attempt << ',' << a.inject_fail << ',' << a.fc_blocked << ','
            << a.eject_succ << ',' << a.eject_fail << ',' << a.tx_req << ',' << a.tx_dat << ','
            << a.rx_rsp << ',' << a.rx_dat << '\n';
    }
}

void Soc::explicit_init(DieBox& die) {
    if (!die.ring) return;
    // TCsHighWay.cpp:678 reads an uninitialized bool on any NI that is not a
    // connected bridge (RBRG / unused local). Force a defined value on every CS NI.
    for (auto* ring : die.ring->m_ringList)
        for (auto& ch : ring->m_networkList)
            for (auto* net : ch)
                for (auto* cs : net->m_csList)
                    for (auto* ni : cs->m_niList)
                        if (ni) ni->m_injectFailByFc = false;
    auto touch = [&](TBridge* bridge) {
        if (!bridge) return;
        for (auto& port_nis : bridge->NIs)
            for (auto& ch : port_nis)
                for (auto* ni : ch)
                    if (ni) ni->m_injectFailByFc = false;
        for (uint32_t ch = 0; ch < 4; ++ch) {
            auto channel = static_cast<chi_interface::EChannelType>(ch);
            uint32_t cap = 1;
            if (!bridge->NIs.empty() && !bridge->NIs[0].empty() && ch < bridge->NIs[0].size() &&
                !bridge->NIs[0][ch].empty() && bridge->NIs[0][ch][0])
                cap = std::max<uint32_t>(1, bridge->NIs[0][ch][0]->getCreditNum());
            for (uint32_t sub = 0; sub < bridge->get_chi_port(0)->sub_count(channel); ++sub)
                bridge->get_chi_port(0)->configure_receive_capacity(channel, cap, sub);
        }
    };
    for (auto* b : die.ring->m_bridgeList) touch(b);
    for (auto* b : die.ring->m_manyBridgeList) touch(b);
    for (auto* sch : die.ring->m_schedulerBridgeList)
        for (auto* b : sch->m_bridgeList) touch(b);
}

void Soc::connect() {
    if (!connect_devices) return;
    for (auto& die : dies) {
        if (!die->constructed || !die->ring) continue;
        const bool top = die->type == soc_platform::DIE_TYPE::AI_TOP_DIE;
        for (const auto& kv : die->ring->m_portIdToChiId) {
            uint32_t encoded = kv.first;
            uint32_t raw = die->cfg.m_pDaw->getPortId(encoded);
            auto by_port = die->ring->devTypeByPort(encoded);
            auto ctype = connect_type(top, raw, by_port);
            auto role = role_from_type(by_port, top, raw);
            if (role == EndpointRole::Other && ctype == chi_interface::NORMAL) continue;
            uint32_t freq = 1;
            bool cross = (role == EndpointRole::Dio || ctype == chi_interface::SLLC_D2D);
            auto ep = std::make_unique<Endpoint>(
                (top ? "T" : "B") + std::to_string(die->die_id) + "_p" + std::to_string(raw),
                role, die->die_id, raw, encoded, kSubs);
            ep->sub_rr = sub_rr;
            ep->flit_bytes = top ? beat_bytes : bottom_flit_bytes;
            ep->beats_per_txn = std::max<uint32_t>(1, bytes_per_txn / std::max<uint32_t>(1, ep->flit_bytes));
            ep->mem = mem;
            ep->dat_dir_sub = dat_dir_sub;
            ep->configure_rx();
            if (!die->ring->connectDevice(ep->port(), encoded, freq, ctype, cross)) {
                abort_note = "connectDevice failed die=" + std::to_string(die->die_id);
                return;
            }
            die->by_encoded[encoded] = ep.get();
            die->endpoints.push_back(std::move(ep));
        }
        explicit_init(*die);
    }
}

void Soc::collect_dat_nis(DieBox& die, uint32_t encoded,
                          const std::function<void(TNetworkInterfaceBase*)>& fn) {
    if (!die.ring) return;
    auto it = die.ring->m_portIdToChiId.find(encoded);
    if (it == die.ring->m_portIdToChiId.end()) return;
    std::vector<std::pair<uint32_t, uint32_t>> slots;
    const auto& v = it->second;
    for (size_t i = 0; i + 2 < v.size(); i += 3) {
        uint32_t ring_id = v[i];
        uint32_t cs_id = v[i + 1];
        bool seen = false;
        for (const auto& s : slots)
            if (s.first == ring_id && s.second == cs_id) {
                seen = true;
                break;
            }
        if (!seen) slots.emplace_back(ring_id, cs_id);
    }
    for (auto [ring_id, cs_id] : slots) {
        for (auto* ring : die.ring->m_ringList) {
            if (ring->m_ringId != ring_id) continue;
            if (ring->m_networkList.size() <= chi_interface::Dat_CHANNEL) continue;
            for (auto* net : ring->m_networkList[chi_interface::Dat_CHANNEL]) {
                if (!net || cs_id >= net->m_csList.size()) continue;
                auto* cs = net->m_csList[cs_id];
                if (!cs || !cs->m_pCsHighWay) continue;
                auto* hw = cs->m_pCsHighWay;
                TNetworkInterfaceBase* ni = nullptr;
                if (hw->m_linkNi.size() > UP_DIRECTION) ni = hw->m_linkNi.at(UP_DIRECTION);
                if (!ni && cs->m_niList.size() > UP_DIRECTION) ni = cs->m_niList.at(UP_DIRECTION);
                if (ni) fn(ni);
            }
        }
    }
}

void Soc::load_mux_cfg() {
    const std::string path = config_root + "/mux3dio.cfg";
    std::ifstream in(path);
    if (!in) return;
    std::string text((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    auto grab = [&](const char* key, uint32_t& dst) {
        auto pos = text.find(std::string("\"") + key + "\"");
        if (pos == std::string::npos) pos = text.find(key);
        if (pos == std::string::npos) return;
        auto colon = text.find(':', pos);
        if (colon == std::string::npos) return;
        dst = static_cast<uint32_t>(std::strtoul(text.c_str() + colon + 1, nullptr, 10));
    };
    grab("rx_tx_buffer", mux.rx_tx_buffer);
    grab("pipe", mux.pipe_delay);
    grab("resource_pool_size", mux.resource_pool_size);
    grab("interleave_size", mux.interleave_size);
    grab("afifo_latency", mux.afifo_latency);
    grab("afifo_depth", mux.afifo_depth);
}

void Soc::wire_mux() {
    if (!connect_devices) return;
    mux.bottom_flit_bytes = bottom_flit_bytes;
    for (uint32_t top : die_ids) {
        if (!chi_interface::is_top_die_id(top) || !find_die(top)) continue;
        uint32_t bot = chi_interface::soc_bottom_for_top(top);
        uint32_t local = chi_interface::soc_local_top_on_bottom(top);
        if (!find_die(bot)) continue;
        for (uint32_t i = 0; i < chi_interface::kTop3dioPerDie; ++i) {
            const uint32_t idx = local * chi_interface::kTop3dioPerDie + i;
            auto* a = find_ep(top, 0x50 + i);
            auto* b = find_ep(bot, chi_interface::bottom_3dio_port(idx, 0));
            auto* b2 = find_ep(bot, chi_interface::bottom_3dio_port(idx, 1));
            if (a && b)
                mux.add_pair(a, b, "3dio_t" + std::to_string(top) + "_i" + std::to_string(i), b2, top);
        }
    }
}

bool Soc::route_ok(DieBox& die, uint32_t channel, uint32_t src_enc, uint32_t dst_enc) const {
    if (!die.ring || channel >= die.ring->m_routerMap.size()) return false;
    const auto& srcs = die.ring->m_routerMap.at(channel);
    auto sit = srcs.find(src_enc);
    if (sit == srcs.end()) return false;
    auto dit = sit->second.find(dst_enc);
    return dit != sit->second.end() && dit->second.m_isCanArrived;
}

void Soc::program_traffic() {
    if (!run_traffic) return;
    traffic.op = (op_name == "write") ? TrafficOp::Write : TrafficOp::Read;
    traffic.mixed_rw = op_name == "rw";
    traffic.partial_beats = bytes_per_txn < bottom_flit_bytes ? bytes_per_txn / beat_bytes : 0;
    traffic.max_outstanding = max_outstanding;
    traffic.txns_per_pair = txns_per_pair;
    traffic.bytes_per_txn = bytes_per_txn;
    traffic.beat_bytes = beat_bytes;
    traffic.beats_per_txn = std::max<uint32_t>(1, bytes_per_txn / std::max<uint32_t>(1, beat_bytes));
    traffic.open_loop = open_loop;
    traffic.inject_prob = inject_prob;
    traffic.inject_seed = inject_seed;
    uint32_t group = 0;
    for (auto& die : dies) {
        if (die->type != soc_platform::DIE_TYPE::AI_TOP_DIE) continue;
        uint32_t bot = chi_interface::soc_bottom_for_top(die->die_id);
        auto* bottom = find_die(bot);
        if (!bottom) continue;
        std::vector<TrafficGen::HaTarget> targets;
        std::vector<TrafficGen::HaTarget> coc_targets[2];
        for (uint32_t i = 0; i < chi_interface::kHaCount; ++i) {
            uint32_t ha_raw = 0x200 + i;
            // 3DIO link on this top die that carries HA ha_raw: same function as
            // TDaw::getPaPort (0x50 + dio_idx % 8) and wire_mux (idx = local*8 + link).
            const auto route = chi_interface::ha_3dio_route(i / chi_interface::kHaPerPartition,
                                                            die->die_id);
            const uint32_t local = chi_interface::soc_local_top_on_bottom(die->die_id);
            if (route.dio_idx / chi_interface::kTop3dioPerDie != local && abort_note.empty())
                abort_note = "dstwin link map inconsistent with wire_mux die=" +
                             std::to_string(die->die_id);
            TrafficGen::HaTarget target{bottom->cfg.catDiePortId(ha_raw), bot, ha_raw,
                                        route.dio_idx % chi_interface::kTop3dioPerDie};
            targets.push_back(target);
            if (mem.l15) {
                // All L1.5 hits: the read is served by the same-die COC of the HA's link group
                // (COC 0x40 + 2g and 0x41 + 2g sit with 3DIO link g). Even AIC ports only reach
                // even COCs and odd ports odd ones (top_routes.csv). link keeps the address map.
                for (uint32_t side = 0; side < 2; ++side) {
                    TrafficGen::HaTarget coc = target;
                    coc.raw = 0x40 + 2 * target.link + side;
                    coc.encoded = die->cfg.catDiePortId(coc.raw);
                    coc.die = die->die_id;
                    coc.local = true;
                    coc_targets[side].push_back(coc);
                }
            }
        }
        for (uint32_t c = 0; c < 10; ++c) {
            auto* even = find_ep(die->die_id, 2 * c);
            auto* odd = find_ep(die->die_id, 2 * c + 1);
            if (!even || !odd) continue;
            uint32_t start = (c * 96 / 10 + die->die_id) % 96;
            uint32_t even_start = start, odd_start = start;
            if (order_seed != 0 && !targets.empty()) {
                // Perturb only the walk order: per-core offsets, same targets and quota.
                const uint64_t n = targets.size();
                uint64_t state = order_seed * 0x9e3779b97f4a7c15ull + traffic.cores.size();
                auto splitmix64 = [](uint64_t& s) {
                    uint64_t z = (s += 0x9e3779b97f4a7c15ull);
                    z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ull;
                    z = (z ^ (z >> 27)) * 0x94d049bb133111ebull;
                    return z ^ (z >> 31);
                };
                even_start = static_cast<uint32_t>((start + splitmix64(state) % n) % n);
                odd_start = static_cast<uint32_t>((start + splitmix64(state) % n) % n);
            }
            if (mem.l15)
                traffic.add_core(group, even, odd, coc_targets[0], coc_targets[1], even_start, odd_start);
            else
                traffic.add_core(group, even, odd, targets, targets, even_start, odd_start);
            // Both ports may inject. The core stops at 96*txns_per_pair total.
            auto& core = traffic.cores.back();
            const uint32_t per = static_cast<uint32_t>(targets.size()) * txns_per_pair;
            core.quota = per;
            core.quota_port[0] = per;
            core.quota_port[1] = per;
            ++group;
        }
    }
    // Rank = position in this loop: top dies follow kTopDieIds, 10 cores each
    // (core c on a die owns AIC ports 2c and 2c+1). With --top-dies 6 that is
    // die 1 ranks 0-9, die 2 ranks 10-19, ... die 6 ranks 50-59.
    traffic.expected_uniform =
        static_cast<uint64_t>(traffic.cores.size()) * chi_interface::kHaCount * txns_per_pair;
    if (!active_cores.empty()) {
        std::vector<char> on(traffic.cores.size(), 0);
        uint32_t nwant = 0;
        const char* s = active_cores.c_str();
        while (*s) {
            while (*s == ' ') ++s;
            if (!*s) break;
            char* end = nullptr;
            unsigned long v = std::strtoul(s, &end, 10);
            if (end == s || v >= traffic.cores.size()) {
                abort_note = "bad --active-cores";
                return;
            }
            if (on[v]) {
                abort_note = "duplicate --active-cores rank";
                return;
            }
            on[static_cast<uint32_t>(v)] = 1;
            ++nwant;
            s = end;
            while (*s == ' ') ++s;
            if (*s == ',') {
                ++s;
                continue;
            }
            if (*s) {
                abort_note = "bad --active-cores";
                return;
            }
        }
        if (!nwant) {
            abort_note = "bad --active-cores";
            return;
        }
        uint64_t exp = 0;
        for (auto& core : traffic.cores) {
            if (!on[core.rank]) {
                core.active = false;
                core.quota = 0;
                core.quota_port[0] = 0;
                core.quota_port[1] = 0;
            }
            exp += core.quota;
        }
        traffic.expected_uniform = exp;
    }
    traffic.hotspot_frac = hotspot_frac;
    traffic.hotspot_partition = hotspot_partition;
    traffic.hotspot_ha_count = hotspot_ha_count;
    traffic.collective_chunks = collective_chunks;
    traffic.dst_win_read = dst_win_read;
    traffic.dst_win_write = dst_win_write;
    traffic.dst_win_port = dst_win_port;
    traffic.dst_win_lookahead = dst_win_lookahead;
    traffic.start_jitter_seed = start_jitter_seed;
    traffic.dly_target_read = dly_target_read;
    traffic.dly_target_write = dly_target_write;
    traffic.dly_init = dly_init;
    traffic.dly_min = dly_min;
    traffic.dly_add = dly_add;
    traffic.dlywin_init();
    traffic.alw_sig = alw_sig;
    traffic.alw_wmin = alw_wmin;
    traffic.alw_wmax = alw_wmax;
    traffic.alw_winit = alw_winit;
    traffic.alw_md_shift = std::min<uint32_t>(alw_md_shift, 31);
    traffic.alw_ai = alw_ai;
    traffic.alw_ai_shift = std::min<uint32_t>(alw_ai_shift, 31);
    traffic.alw_cut_gap = alw_cut_gap;
    traffic.alw_rtt_ns = alw_rtt_ns;
    traffic.alw_rtt0_ns = alw_rtt0_ns;
    traffic.alw_share = alw_share;
    traffic.alw_share_frac = alw_share_frac;
    traffic.alw_priv = alw_priv;
    traffic.alw_pool = alw_pool;
    traffic.alw_epoch_ns = alw_epoch_ns;
    traffic.alw_k = alw_k;
    traffic.alw_kshift = alw_kshift;
    traffic.alw_halve = alw_halve;
    traffic.alw_selfc = alw_selfc;
    traffic.alw_selfmode = alw_selfmode;
    traffic.alw_hyst = alw_hyst;
    traffic.alw_gate = alw_gate;
    traffic.alw_hold = alw_hold;
    traffic.alw_hold_div = alw_hold_div;
    traffic.alw_beats = alw_beats;
    traffic.local_exempt = alw_local;
    traffic.local_win = alw_lwin;
    traffic.wpool = alw_wpool;
    traffic.wgate = alw_wgate;
    traffic.local_floor = alw_lfloor;
    traffic.wtot = alw_wtot;
    traffic.wbusy = alw_wbusy;
    traffic.local_pool = alw_lpool;
    traffic.read_floor = alw_rfloor;
    traffic.local_pred = alw_lpred;
    traffic.ltmo_ns = alw_ltmo;
    traffic.lunf = alw_lunf;
    traffic.ltmode = alw_ltmode;
    traffic.lsize = alw_lsize;
    traffic.rdpri = alw_rdpri;
    traffic.rdlat = alw_rdlat;
    traffic.hwla = alw_hwla;
    if (alw_lpred && mem.l15)
        for (auto& die : dies)
            for (auto& ep : die->endpoints)
                if (ep->role == EndpointRole::Coc) ep->coc_mark = true;
    if (alw_ct1 && mem.l15) {
        lbw::Params cp;
        cp.t1 = alw_ct1;
        cp.t2 = std::max(alw_ct2, alw_ct1);
        cp.t3 = std::max(alw_ct3, cp.t2);
        cp.beat_shift = 0;
        for (auto& die : dies)
            for (auto& ep : die->endpoints)
                if (ep->role == EndpointRole::Coc) {
                    ep->coc_cb = true;
                    ep->coc_p = cp;
                }
    }
    if (alw_sig == 4 || alw_sig == 5) {
        lbw::Params lp;
        lp.t1 = alw_t1;
        lp.t2 = alw_t2;
        lp.t3 = alw_t3;
        lp.grow = alw_grow;
        lp.cut = alw_cut;
        lp.merge_level = alw_merge;
        traffic.lbw_p = lp;
    }
    traffic.alw_init();
    if (const char* tr = std::getenv("SOC_LBW_TRACE")) lbw_trace = tr[0] == '1';
    if (const char* ts = std::getenv("SOC_LINK_TS")) link_ts = ts[0] == '1';
    if (alw_sig == 4 || alw_sig == 5 || lbw_trace) {
        mux.lbw_on = true;
        mux.lbw_p = traffic.lbw_p;
    }
    mux.lbw_wr = alw_sig == 5 && alw_wgate == 2;
    mux.lbw_wp = mux.lbw_p;
    if (alw_wt1) {
        mux.lbw_wp.t1 = alw_wt1;
        mux.lbw_wp.t2 = std::max(mux.lbw_wp.t2, alw_wt1);
        mux.lbw_wp.t3 = std::max(mux.lbw_wp.t3, alw_wt1);
    }
    if (alw_sig == 2) {
        mux.alw_mode = alw_mux_mode;
        mux.alw_k = alw_mux_k;
        mux.alw_bp_k = alw_bp_k;
        mux.alw_multi = alw_multi != 0;
        mux.alw_epoch = std::max<uint64_t>(
            1, static_cast<uint64_t>(std::llround(alw_multi_epoch / kMuxPeriodNs)));
        mux.port_to_core = &port_to_core;
        traffic.alw_marks = &mux.alw_mark_tab;
    }
    traffic.congestion = &congestion;
    if (traffic_pattern != "uniform")
        traffic.build_collective(traffic_pattern, collective_root);
    bind_control();
}

void Soc::bind_control() {
    g_congestion = &congestion;
    std::string base = cc_scheme;
    const bool uarch = base.size() > 3 && base.compare(base.size() - 3, 3, "_ua") == 0;
    if (uarch) base.resize(base.size() - 3);
    const bool dbid_control =
        base == "dbid" || base == "adaptive_dbid" || base == "age_dbid" ||
        base == "wdrr_dbid" || base == "ecn_adaptive" || base == "aimd_age" ||
        base == "tagwdrr";
    const bool adaptive_rate =
        base == "aimd" || base == "hat" || base == "ecn" ||
        base == "ecn_adaptive" || base == "aimd_age" || base == "tagwin";
    traffic.dbid_mode = dbid_control;
    // srcfc's AIC-side rate gates writes; under --op rw TrafficGen admits only the writes through it.
    const bool srcfc_write = (base == "srcfc" && (op_name == "write" || op_name == "rw"));
    congestion.enabled = (base == "deficit" || srcfc_write || adaptive_rate);
    congestion.uarch = uarch && congestion.enabled;
    if (srcfc_write) congestion.law = "srcfc";
    else if (base == "deficit") congestion.law = deficit_law;
    else if (base == "ecn_adaptive") congestion.law = "ecn";
    else if (base == "aimd_age") congestion.law = "aimd";
    else congestion.law = base;
    congestion.window = std::max<uint32_t>(1, deficit_window);
    congestion.bits = std::max<uint32_t>(1, deficit_bits);
    congestion.delay = deficit_delay;
    congestion.min_rate = deficit_min_rate;
    congestion.target = cc_target;
    congestion.alpha = cc_alpha;
    congestion.beta = cc_beta;
    congestion.additive = cc_additive;
    congestion.sample_stride = std::max<uint32_t>(1, cc_sample_stride);
    congestion.domains.clear();
    port_to_core.clear();
    for (const auto& core : traffic.cores) {
        for (Endpoint* port : core.ports) {
            if (port) port_to_core[port->encoded_port] = core.rank;
        }
    }
    for (auto& die : dies) {
        for (auto& ep : die->endpoints) {
            ep->port_to_core = &port_to_core;
            ep->dbid_mode = dbid_control;
            ep->dbid_depth = std::max<uint32_t>(1, dbid_depth);
            ep->dbid_read_depth = std::max<uint32_t>(1, dbid_read_depth);
            ep->dbid_min_depth = std::max<uint32_t>(1, dbid_min_depth);
            ep->dbid_max_depth = std::max(ep->dbid_min_depth, dbid_max_depth);
            ep->dynamic_dbid_depth = std::clamp(ep->dbid_depth, ep->dbid_min_depth, ep->dbid_max_depth);
            ep->dynamic_dbid_read_depth =
                std::clamp(ep->dbid_read_depth, ep->dbid_min_depth, ep->dbid_max_depth);
            ep->dbid_adjust_window = std::max<uint32_t>(1, deficit_window);
            ep->dbid_uarch = uarch && dbid_control;
            ep->adaptive_dbid = base == "adaptive_dbid" || base == "ecn_adaptive";
            if (base == "age_dbid" || base == "aimd_age") ep->dbid_policy = "age";
            else if (base == "wdrr_dbid" || base == "tagwdrr") ep->dbid_policy = "wdrr";
            else ep->dbid_policy = dbid_policy;
        }
    }
    if (!congestion.enabled) return;
    std::string side = deficit_side;
    if (srcfc_write || base == "tagwin") side = "aic";
    else if (side == "auto") side = (op_name == "read") ? "ha" : "aic";
    for (auto& die : dies) {
        if (!die->ring) continue;
        if (side == "aic" && die->type != soc_platform::DIE_TYPE::AI_TOP_DIE) continue;
        if (side == "ha" && die->type != soc_platform::DIE_TYPE::AI_BOTTOM_DIE) continue;
        for (auto& ep : die->endpoints) {
            uint32_t member = 0;
            if (side == "aic") {
                if (ep->role != EndpointRole::Aic || ep->raw_port >= 20) continue;
                auto it = port_to_core.find(ep->encoded_port);
                member = it == port_to_core.end() ? ep->raw_port / 2 : it->second;
            } else {
                if (ep->role != EndpointRole::Ha || ep->raw_port < 0x200 || ep->raw_port >= 0x260)
                    continue;
                member = ep->raw_port - 0x200;
            }
            collect_dat_nis(*die, ep->encoded_port, [&](totem_v2_chi_ring::TNetworkInterfaceBase* ni) {
                congestion.add_ni(die->die_id, member, ni);
            });
        }
    }
}

void Soc::apply_tag_controls() {
    if (cc_scheme != "tagwin" && cc_scheme != "tagwdrr") return;
    const uint32_t window = std::max<uint32_t>(1, deficit_window);
    if (ticks % window) return;
    std::unordered_map<uint32_t, uint64_t> core_delta;
    std::unordered_map<void*, uint64_t> etag_once;
    std::unordered_map<void*, uint64_t> now_itag;
    for (auto& die : dies) {
        if (!die->ring) continue;
        for (auto& ep : die->endpoints) {
            if (ep->role != EndpointRole::Aic || ep->raw_port >= 20) continue;
            auto cit = port_to_core.find(ep->encoded_port);
            const uint32_t core = cit == port_to_core.end() ? 0 : cit->second;
            collect_dat_nis(*die, ep->encoded_port, [&](totem_v2_chi_ring::TNetworkInterfaceBase* ni) {
                if (!ni || !ni->m_pBelongCS || !ni->m_pBelongCS->m_pCsHighWay) return;
                auto* hw = ni->m_pBelongCS->m_pCsHighWay;
                const uint64_t cur = hw->m_itagIssuedCnt;
                const uint64_t prev = itag_seen_.count(hw) ? itag_seen_[hw] : 0;
                if (cur >= prev) core_delta[core] = std::max(core_delta[core], cur - prev);
                now_itag[hw] = cur;
                if (ni->m_pOutputReserve)
                    etag_once[ni->m_pOutputReserve] = ni->m_pOutputReserve->m_etagIssuedCnt;
            });
        }
    }
    uint64_t etag = 0;
    for (const auto& item : etag_once) etag += item.second;
    itag_seen_.swap(now_itag);
    const double delta = static_cast<double>(etag >= tag_etag_prev_ ? etag - tag_etag_prev_ : 0);
    tag_etag_prev_ = etag;
    congestion.etag_pressure = std::clamp(delta / static_cast<double>(window) / 8.0, 0.0, 1.0);
    if (cc_scheme == "tagwdrr") {
        for (auto& die : dies)
            for (auto& ep : die->endpoints) {
                if (ep->role != EndpointRole::Ha) continue;
                for (uint32_t src = 0; src < Endpoint::kMaxSrc; ++src) {
                    const uint64_t d = core_delta.count(src) ? core_delta[src] : 0;
                    ep->wdrr_weight[src] = static_cast<uint32_t>(std::min<uint64_t>(16, 1 + d));
                }
            }
    }
}

void Soc::sample_occupancy() {
    OccupancySample s;
    s.cycle = ticks;
    for (auto& die : dies) {
        if (!die->ring) continue;
        for (auto* ring : die->ring->m_ringList) {
            for (auto& ch : ring->m_networkList) {
                for (auto* net : ch) {
                    for (auto* cs : net->m_csList) {
                        auto* hw = cs->m_pCsHighWay;
                        for (auto& q : hw->m_highWayBuf)
                            for (auto* f : q)
                                if (f && f->valid) ++s.highway_occ;
                        for (auto& row : hw->m_inputFailCntList)
                            for (auto v : row) s.ni_inject_fail += v;
                        for (auto* ni : cs->m_niList) {
                            if (!ni) continue;
                            for (auto* f : ni->m_shareBuffer)
                                if (f) ++s.highway_occ;
                            for (auto& q : ni->m_splitBuffer) s.highway_occ += q.size();
                            s.highway_occ += ni->m_outputBufList.size();
                        }
                    }
                }
            }
        }
        for (auto* b : die->ring->m_bridgeList)
            s.highway_occ += b->get_chi_port(0)->ready_count(chi_interface::Req_CHANNEL);
    }
    s.accepted = traffic.accepted;
    s.offered = traffic.offered;
    s.bytes_done = traffic.bytes_done;
    s.lat_sum = traffic.lat_sum;
    s.lat_n = traffic.lat_n;
    s.rsp = traffic.completed_rsp;
    s.dat = traffic.completed_dat;
    s.snp = traffic.completed_snp;
    s.blocked = traffic.blocked;
    s.done = traffic.completed_txns;
    s.live = traffic.accepted - traffic.completed_txns;
    samples.push_back(s);
}

bool Soc::clock_edge(double& acc, double period) {
    acc += kSimStepNs;
    if (acc + 1e-9 < period) return false;
    acc -= period;
    if (acc >= period) acc = std::fmod(acc, period);
    return true;
}

namespace {
// One worker owns a fixed slice of dies. Cross-die writes in these phases are
// limited to CHI staged lanes, which commit_all publishes serially in registry
// order. g_soc_time is read-only here. Congestion, traffic, and the mux stay
// on the calling thread.
struct DiePool {
    std::mutex mu;
    std::condition_variable go, done;
    std::function<void(uint32_t)> fn;
    std::exception_ptr error;
    std::vector<std::thread> threads;
    uint32_t nthreads = 0;
    uint32_t nitems = 0;
    uint32_t finished = 0;
    uint32_t epoch = 0;
    bool stop = false;

    void ensure(uint32_t n) {
        if (n <= 1 || nthreads == n) return;
        if (!threads.empty()) return;
        nthreads = n;
        threads.reserve(n);
        for (uint32_t id = 0; id < n; ++id)
            threads.emplace_back([this, id] { worker(id); });
    }
    void worker(uint32_t id) {
        uint32_t seen = 0;
        while (true) {
            std::unique_lock<std::mutex> lock(mu);
            go.wait(lock, [&] { return stop || epoch != seen; });
            if (stop) return;
            seen = epoch;
            auto local = fn;
            const uint32_t items = nitems;
            const uint32_t stride = nthreads;
            lock.unlock();
            try {
                for (uint32_t i = id; i < items; i += stride) local(i);
            } catch (...) {
                std::lock_guard<std::mutex> guard(mu);
                if (!error) error = std::current_exception();
            }
            std::lock_guard<std::mutex> guard(mu);
            if (++finished == stride) done.notify_one();
        }
    }
    void run(uint32_t items, const std::function<void(uint32_t)>& body) {
        std::unique_lock<std::mutex> lock(mu);
        fn = body;
        nitems = items;
        finished = 0;
        error = nullptr;
        ++epoch;
        go.notify_all();
        done.wait(lock, [&] { return finished == nthreads; });
        fn = nullptr;
        if (error) std::rethrow_exception(error);
    }
    ~DiePool() {
        {
            std::lock_guard<std::mutex> lock(mu);
            stop = true;
        }
        go.notify_all();
        for (auto& t : threads)
            if (t.joinable()) t.join();
    }
};

DiePool& die_pool() {
    static DiePool pool;
    return pool;
}
} // namespace

void Soc::step() {
    g_soc_time += kSimStepNs;
    ++ticks;
    const bool aic_edge = clock_edge(aic_acc_, kAicPeriodNs);
    const bool ha_edge = clock_edge(ha_acc_, kHaPeriodNs);
    const bool mux_edge = clock_edge(mux_acc_, kMuxPeriodNs);
    const uint32_t workers = die_threads <= 1 ? 1 : std::min<uint32_t>(die_threads, dies.size());
    auto run_dies = [&](const std::function<void(uint32_t)>& body) {
        if (workers <= 1) {
            for (uint32_t i = 0; i < dies.size(); ++i) body(i);
            return;
        }
        die_pool().ensure(workers);
        die_pool().run(static_cast<uint32_t>(dies.size()), body);
    };
    run_dies([&](uint32_t i) {
        for (auto& ep : dies[i]->endpoints) {
            ep->refill_bw();
            if (ep->role == EndpointRole::Aic || ep->role == EndpointRole::Coc)
                ep->clock_due = aic_edge;
            else if (ep->role == EndpointRole::Dio)
                ep->clock_due = mux_edge;
            else
                ep->clock_due = ha_edge;
            ep->work();
        }
    });
    uint32_t ha_tracked_max = 0;
    uint32_t ha_n = 0;
    for (auto& die : dies)
        for (auto& ep : die->endpoints)
            if (ep->role == EndpointRole::Ha) {
                ha_tracked_max = std::max(ha_tracked_max, ep->tracked());
                ++ha_n;
            }
    congestion.destination_pressure = ha_n ? std::clamp(ha_tracked_max / double(kHaTrackers), 0.0, 1.0) : 0;
    uint64_t mux_used = 0;
    for (const auto& link : mux.links) {
        mux_used += link.req_ab.size() + link.req_ba.size();
        mux_used += link.dat_ab.size() + link.dat_ba.size();
    }
    const double mux_cap = std::max<double>(1, mux.links.size() * mux.occupancy() * 2);
    congestion.mux_pressure = std::clamp(mux_used / mux_cap, 0.0, 1.0);
    congestion.global_pressure = std::max(congestion.destination_pressure, congestion.mux_pressure);
    if (aic_edge) {
        congestion.begin_tick();
        traffic.tick(ticks);
    }
    congestion.apply(ticks);
    apply_tag_controls();
    chi_interface::CHIPort::commit_all();
    run_dies([&](uint32_t i) {
        if (!dies[i]->ring) return;
        for (auto* ring : dies[i]->ring->m_ringList) ring->work();
        for (auto* b : dies[i]->ring->m_manyBridgeList) b->work();
        for (auto* b : dies[i]->ring->m_schedulerBridgeList) b->work();
    });
    run_dies([&](uint32_t i) {
        if (!dies[i]->ring) return;
        for (auto* ring : dies[i]->ring->m_ringList) ring->xfer();
        for (auto* b : dies[i]->ring->m_manyBridgeList) b->xfer();
        for (auto* b : dies[i]->ring->m_schedulerBridgeList) b->xfer();
    });
    if (mux_edge) mux.tick();
    if (lbw_trace && ticks % 100 == 0) {
        std::vector<uint16_t> row;
        row.reserve(mux.links.size());
        for (const auto& link : mux.links)
            row.push_back(static_cast<uint16_t>(std::min<uint32_t>(65535, link.lbw_mon.owed_beats())));
        lbw_trace_rows.push_back(std::move(row));
    }
    if (link_ts && ticks % 100 == 0) {
        std::vector<uint32_t> row;
        row.reserve(mux.links.size() * 4);
        for (const auto& link : mux.links) {
            size_t bq = link.b ? link.b->ingress_dat.size() : 0;
            if (link.b2) bq += link.b2->ingress_dat.size();
            row.push_back(static_cast<uint32_t>(link.dat_up));
            row.push_back(static_cast<uint32_t>(link.dat_down));
            row.push_back(static_cast<uint32_t>(bq));
            row.push_back(static_cast<uint32_t>(link.a ? link.a->ingress_dat.size() : 0));
        }
        link_ts_rows.push_back(std::move(row));
    }
    chi_interface::CHIPort::commit_all();
    if (strict_validate || ticks % kValidateStride == 0)
        chi_interface::CHIPort::validate_all();
    if (ticks == 1 || ticks % sample_every == 0) {
        sample_occupancy();
        sample_groups();
        traffic.dlywin_sample(ticks);
    }
    const uint64_t heartbeat_stride =
        std::max<uint64_t>(1000, static_cast<uint64_t>(sample_every) * 10);
    if (ticks == 1 || ticks % heartbeat_stride == 0) {
        const uint32_t phase = traffic.collective() ? traffic.collective_phase : 0;
        if (traffic.open_loop || traffic.accepted != heartbeat_accepted ||
            traffic.completed_txns != heartbeat_done || phase != heartbeat_phase) {
            std::ofstream heartbeat(
                (std::filesystem::path(output_dir) / "out" / "heartbeat.txt").string());
            heartbeat << ticks << ' ' << traffic.accepted << ' ' << traffic.completed_txns
                      << ' ' << phase << '\n';
            heartbeat_accepted = traffic.accepted;
            heartbeat_done = traffic.completed_txns;
            heartbeat_phase = phase;
        }
    }
}

void Soc::sample_groups() {
    for (uint32_t g = 0; g < traffic.groups.size(); ++g) {
        const auto& snap = traffic.groups[g];
        if (!snap.first_issue && !snap.bytes_done && !snap.inflight) continue;
        GroupProgressSample s;
        s.tick = ticks;
        s.time_ns = g_soc_time;
        s.group = g;
        s.bytes_done = snap.bytes_done;
        s.txns_done = snap.txns_done;
        s.inflight = snap.inflight;
        group_samples.push_back(s);
    }
}

void Soc::run() {
    if (!run_traffic) return;
    for (uint64_t i = 0; i < max_cycles; ++i) {
        step();
        if (!traffic.open_loop && traffic.all_done()) {
            sample_occupancy();
            sample_groups();
            break;
        }
    }
    if (!strict_validate && ticks % kValidateStride != 0)
        chi_interface::CHIPort::validate_all();
}

void Soc::dump_cc_stats() {
    const std::string text_dir = (std::filesystem::path(output_dir) / "out").string();
    std::filesystem::create_directories(text_dir);
    congestion.dump(text_dir + "/cc_stats.csv");
}

void Soc::dump_dbid_stats() {
    const std::string text_dir = (std::filesystem::path(output_dir) / "out").string();
    std::filesystem::create_directories(text_dir);
    std::ofstream out(text_dir + "/dbid_stats.csv");
    out << "die,raw,grants,wait_sum,max_wait,queue_depth_sum,schedule_ticks,pending,issued,adjustments\n";
    for (auto& die : dies)
        for (auto& ep : die->endpoints) {
            if (!ep->dbid_mode && !ep->dbid_grants_issued) continue;
            out << ep->die_id << ',' << ep->raw_port << ',' << ep->dbid_grants_issued << ','
                << ep->dbid_wait_sum << ',' << ep->dbid_max_wait << ',' << ep->dbid_queue_depth_sum
                << ',' << ep->dbid_schedule_ticks << ',' << ep->dbid_pending.size() << ','
                << ep->outstanding_grants << ',' << ep->dbid_adjustments << '\n';
        }
}

void Soc::compute_steady() {
    steady_offered_rate = 0;
    steady_goodput = 0;
    steady_avg_latency = 0;
    if (samples.size() < 2 || !ticks) return;
    const uint64_t lo = ticks / 5;
    const uint64_t hi = ticks * 9 / 10;
    const OccupancySample* left = nullptr;
    const OccupancySample* right = nullptr;
    for (const auto& s : samples) {
        if (!left && s.cycle >= lo) left = &s;
        if (s.cycle <= hi) right = &s;
    }
    if (!left || !right || right->cycle <= left->cycle) return;
    const double dt = static_cast<double>(right->cycle - left->cycle) * 0.2;
    if (dt <= 0) return;
    steady_offered_rate = static_cast<double>(right->offered - left->offered) * bytes_per_txn / dt;
    const uint64_t bytes = right->bytes_done >= left->bytes_done ? right->bytes_done - left->bytes_done : 0;
    steady_goodput = static_cast<double>(bytes) / dt;
    if (right->lat_n > left->lat_n)
        steady_avg_latency = static_cast<double>(right->lat_sum - left->lat_sum) * 0.2 /
                             static_cast<double>(right->lat_n - left->lat_n);
}

void Soc::dump_artifacts() {
    const std::string text_dir = (std::filesystem::path(output_dir) / "out").string();
    std::filesystem::create_directories(text_dir);
    dump_return_routes();
    dump_top_routes();
    dump_ring_counts();
    dump_die_ring_summary();
    dump_cc_stats();
    dump_dbid_stats();
    uint64_t ha_rx_total = 0, aic_snp_total = 0;
    uint64_t ha_tx_dat_total = 0, ha_rx_dat_total = 0, aic_tx_dat_total = 0, aic_rx_dat_total = 0;
    uint64_t ha_tx_win_max = 0;
    for (auto& die : dies)
        for (auto& ep : die->endpoints) {
            if (ep->role == EndpointRole::Ha) {
                ha_rx_total += ep->rx_req;
                ha_tx_dat_total += ep->tx_dat;
                ha_rx_dat_total += ep->rx_dat;
                ha_tx_win_max = std::max(ha_tx_win_max, ep->tx_win_max);
            }
            if (ep->role == EndpointRole::Aic) {
                aic_snp_total += ep->rx_snp;
                aic_tx_dat_total += ep->tx_dat;
                aic_rx_dat_total += ep->rx_dat;
            }
        }
    compute_steady();
    std::ofstream summary(output_dir + "/summary.json");
    summary << "{\n";
    summary << "  \"mode\": \"" << mode << "\",\n";
    summary << "  \"ticks\": " << ticks << ",\n";
    summary << "  \"g_soc_time\": " << g_soc_time << ",\n";
    summary << "  \"abort_note\": \"" << abort_note << "\",\n";
    summary << "  \"known_defects\": [\"TBridge.cpp:393 null flit_addr on RSP/DAT\"],\n";
    summary << "  \"op\": \"" << op_name << "\",\n";
    summary << "  \"traffic_pattern\": \"" << traffic_pattern << "\",\n";
    summary << "  \"collective_root\": " << collective_root << ",\n";
    summary << "  \"collective_chunks\": " << collective_chunks << ",\n";
    summary << "  \"flow_control\": \"" << flow_control << "\",\n";
    summary << "  \"cc_scheme\": \"" << cc_scheme << "\",\n";
    summary << "  \"deficit_law\": \"" << deficit_law << "\",\n";
    summary << "  \"deficit_window\": " << deficit_window << ",\n";
    summary << "  \"deficit_bits\": " << deficit_bits << ",\n";
    summary << "  \"deficit_delay\": " << deficit_delay << ",\n";
    summary << "  \"deficit_min_rate\": " << deficit_min_rate << ",\n";
    summary << "  \"deficit_side\": \"" << deficit_side << "\",\n";
    summary << "  \"cc_target\": " << cc_target << ",\n";
    summary << "  \"cc_alpha\": " << cc_alpha << ",\n";
    summary << "  \"cc_beta\": " << cc_beta << ",\n";
    summary << "  \"cc_additive\": " << cc_additive << ",\n";
    summary << "  \"dbid_depth\": " << dbid_depth << ",\n";
    summary << "  \"dbid_read_depth\": " << dbid_read_depth << ",\n";
    summary << "  \"dbid_min_depth\": " << dbid_min_depth << ",\n";
    summary << "  \"dbid_max_depth\": " << dbid_max_depth << ",\n";
    summary << "  \"dbid_policy\": \"" << dbid_policy << "\",\n";
    summary << "  \"hotspot_frac\": " << hotspot_frac << ",\n";
    summary << "  \"hotspot_partition\": " << hotspot_partition << ",\n";
    summary << "  \"open_loop\": " << (open_loop ? "true" : "false") << ",\n";
    summary << "  \"sub_rr\": " << (sub_rr ? "true" : "false") << ",\n";
    summary << "  \"order_seed\": " << order_seed << ",\n";
    if (!active_cores.empty()) {
        uint32_t nact = 0;
        for (const auto& c : traffic.cores)
            if (c.active) ++nact;
        summary << "  \"active_cores\": \"" << active_cores << "\",\n";
        summary << "  \"active_core_count\": " << nact << ",\n";
    }
    summary << "  \"dst_win_read\": " << dst_win_read << ",\n";
    summary << "  \"dst_win_write\": " << dst_win_write << ",\n";
    summary << "  \"dst_win_port\": " << dst_win_port << ",\n";
    summary << "  \"dst_win_lookahead\": " << dst_win_lookahead << ",\n";
    summary << "  \"look_bypassed\": " << traffic.look_bypassed << ",\n";
    summary << "  \"look_dist_max\": " << traffic.look_dist_max << ",\n";
    summary << "  \"look_dist_mean\": "
            << (traffic.look_bypassed ? static_cast<double>(traffic.look_dist_sum) /
                                            static_cast<double>(traffic.look_bypassed)
                                      : 0.0)
            << ",\n";
    summary << "  \"start_jitter_seed\": " << start_jitter_seed << ",\n";
    summary << "  \"dstwin_blocked\": " << traffic.dstwin_blocked << ",\n";
    summary << "  \"dstwin_max_seen\": " << traffic.dstwin_max_seen << ",\n";
    summary << "  \"dstwin_violations\": " << traffic.dstwin_violations << ",\n";
    summary << "  \"dly_target_read\": " << dly_target_read << ",\n";
    summary << "  \"dly_target_write\": " << dly_target_write << ",\n";
    summary << "  \"dly_init\": " << dly_init << ",\n";
    summary << "  \"dly_min\": " << dly_min << ",\n";
    summary << "  \"dly_add\": " << dly_add << ",\n";
    summary << "  \"dlywin_updates\": " << traffic.dlywin_updates << ",\n";
    summary << "  \"dlywin_cuts\": " << traffic.dlywin_cuts << ",\n";
    summary << "  \"dlywin_over_target\": " << traffic.dlywin_over_target << ",\n";
    summary << "  \"dlywin_win_avg\": "
            << ((traffic.dlywin_ticks && !traffic.cores.empty())
                    ? static_cast<double>(traffic.dlywin_win_sum) /
                          (static_cast<double>(traffic.dlywin_ticks) *
                           static_cast<double>(traffic.cores.size()))
                    : 0.0)
            << ",\n";
    summary << "  \"dlywin_win_min_seen\": " << traffic.dlywin_win_min_seen << ",\n";
    summary << "  \"dlywin_win_max_seen\": " << traffic.dlywin_win_max_seen << ",\n";
    {
        double fmean = 0;
        uint32_t fmin = 0, fmax = 0;
        uint64_t fn = 0;
        traffic.alw_final(fmean, fmin, fmax, fn);
        const char* sig = alw_sig == 1 ? "rtt" : alw_sig == 2 ? "mux" : alw_sig == 3 ? "psw"
                        : alw_sig == 4 ? "lbw" : alw_sig == 5 ? "pcb" : "off";
        const char* mm = alw_mux_mode == 1 ? "occ" : alw_mux_mode == 2 ? "bp" : "either";
        summary << "  \"alw\": {\"sig\": \"" << sig << "\", \"wmin\": " << alw_wmin
                << ", \"wmax\": " << alw_wmax << ", \"winit\": " << alw_winit << ", \"bp_k\": " << alw_bp_k << ", \"md_shift\": " << alw_md_shift
                << ", \"ai\": " << alw_ai << ", \"ai_shift\": " << alw_ai_shift
                << ", \"cut_gap\": " << alw_cut_gap
                << ", \"rtt_ns\": " << alw_rtt_ns << ", \"rtt0_ns\": " << alw_rtt0_ns
                << ", \"share\": " << alw_share << ", \"share_frac\": " << alw_share_frac
                << ", \"mux_mode\": \"" << mm << "\", \"mux_k\": " << alw_mux_k
                << ", \"multi\": " << alw_multi << ", \"multi_epoch_ns\": " << alw_multi_epoch
                << ",\n    \"issues\": " << traffic.alw_issues
                << ", \"w_issue_mean\": "
                << (traffic.alw_issues ? static_cast<double>(traffic.alw_issue_w_sum) /
                                             static_cast<double>(traffic.alw_issues) : 0.0)
                << ", \"samples\": " << traffic.alw_samples
                << ", \"congested\": " << traffic.alw_congested
                << ", \"cuts\": " << traffic.alw_cuts
                << ", \"cut_gated\": " << traffic.alw_cut_gated
                << ", \"incs\": " << traffic.alw_incs
                << ", \"recoveries\": " << traffic.alw_recoveries
                << ", \"probes\": " << traffic.alw_probes
                << ", \"probes_over\": " << traffic.alw_probes_over
                << ", \"share_suppressed\": " << traffic.alw_share_suppressed
                << ", \"marked_txns\": " << traffic.alw_marked_txns
                << ", \"mux_dat_seen\": " << mux.alw_dat_seen
                << ", \"marks\": " << mux.alw_dat_marked
                << ", \"mux_multi_gated\": " << mux.alw_dat_multi_gated
                << ",\n    \"w_min_seen\": " << traffic.alw_w_min_seen
                << ", \"w_max_seen\": " << traffic.alw_w_max_seen
                << ", \"w_mean_upd\": "
                << (traffic.alw_samples ? static_cast<double>(traffic.alw_w_sum) /
                                              static_cast<double>(traffic.alw_samples) : 0.0)
                << ", \"final_pairs\": " << fn << ", \"w_final_mean\": " << fmean
                << ", \"w_final_min\": " << fmin << ", \"w_final_max\": " << fmax;
        if (alw_sig == 5) {
            summary << ", \"priv\": " << alw_priv << ", \"pool\": " << alw_pool << ", \"gate\": " << alw_gate
                    << ", \"t1\": " << alw_t1 << ", \"t2\": " << alw_t2 << ", \"t3\": " << alw_t3
                    << ", \"psw_borrow_issues\": " << traffic.psw_borrow_issues
                    << ", \"psw_pool_max\": " << traffic.psw_pool_max
                    << ", \"hold\": " << alw_hold << ", \"hold_div\": " << alw_hold_div
                    << ", \"pcb_hold_loads\": " << traffic.pcb_hold_loads
                    << ", \"pcb_closed_frac\": "
                    << (traffic.aic_cycle && !traffic.cores.empty()
                            ? static_cast<double>(traffic.pcb_closed_cycles) /
                                  (static_cast<double>(traffic.aic_cycle) * traffic.cores.size() * 8)
                            : 0.0)
                    << ", \"pcb_pool_mismatch\": " << traffic.pcb_pool_mismatch
                    << ", \"pcb_first_busy_ns\": " << traffic.pcb_first_busy * kSimStepNs
                    << ", \"lbw_aic_level\": [" << traffic.lbw_level_seen[0] << ", "
                    << traffic.lbw_level_seen[1] << ", " << traffic.lbw_level_seen[2] << ", "
                    << traffic.lbw_level_seen[3] << "]"
                    << ", \"lbw_dio_level\": [" << mux.lbw_level_cnt[0] << ", " << mux.lbw_level_cnt[1]
                    << ", " << mux.lbw_level_cnt[2] << ", " << mux.lbw_level_cnt[3] << "]";
            uint64_t residual = 0;
            for (const auto& link : mux.links) residual += link.lbw_mon.owed_beats();
            summary << ", \"lbw_owed_beats_residual\": " << residual;
            if (alw_beats || alw_local || alw_lwin || alw_wpool || alw_wgate || alw_wt1 || alw_lfloor || alw_wtot || alw_wbusy || alw_lpool)
                summary << ", \"beats\": " << alw_beats << ", \"local\": " << alw_local
                        << ", \"lwin\": " << alw_lwin << ", \"wpool\": " << alw_wpool
                        << ", \"wgate\": " << alw_wgate << ", \"wt1\": " << alw_wt1
                        << ", \"lfloor\": " << alw_lfloor << ", \"wtot\": " << alw_wtot
                        << ", \"wbusy\": " << alw_wbusy << ", \"lpool\": " << alw_lpool;
            if (alw_lpred)
                summary << ", \"lpred\": " << alw_lpred << ", \"l15_mark_flips\": " << traffic.l15_mark_flips
                        << ", \"l15_mispredict\": " << traffic.l15_mispredict
                        << ", \"ltmo\": " << alw_ltmo << ", \"l15_mark_timeouts\": " << traffic.l15_mark_timeouts
                        << ", \"lunf\": " << alw_lunf << ", \"ltmode\": " << alw_ltmode << ", \"lsize\": " << alw_lsize << ", \"rdpri\": " << alw_rdpri << ", \"rdpri_picks\": " << traffic.rdpri_picks << ", \"l15_unconf_issues\": " << traffic.l15_unconf_issues;
            if (alw_rdlat) {
                // lat_*_ewma_ns: mean over cores with >= 1 sample of that op of the final per-core EWMA (cycles/16 * kSimStepNs).
                double rd_sum = 0, wr_sum = 0;
                uint32_t rd_n = 0, wr_n = 0;
                for (const auto& c : traffic.cores) {
                    if (c.n_rd_done) { rd_sum += c.lat_rd_ewma / 16.0; ++rd_n; }
                    if (c.n_wr_done) { wr_sum += c.lat_wr_ewma / 16.0; ++wr_n; }
                }
                summary << ", \"rdlat\": " << alw_rdlat
                        << ", \"rdpri_on_cycles\": " << traffic.rdpri_on_cycles
                        << ", \"lat_rd_ewma_ns\": " << (rd_n ? rd_sum / rd_n * kSimStepNs : 0.0)
                        << ", \"lat_wr_ewma_ns\": " << (wr_n ? wr_sum / wr_n * kSimStepNs : 0.0);
            }
            if (alw_hwla)
                summary << ", \"hwla\": " << alw_hwla << ", \"hwla_overshoot\": " << traffic.hwla_overshoot;
            if (alw_rfloor || alw_ct1) {
                uint32_t owed_max = 0, owed_res = 0;
                uint64_t lv[4] = {};
                for (const auto& die : dies)
                    for (const auto& ep : die->endpoints)
                        if (ep->coc_cb) {
                            owed_max = std::max(owed_max, ep->coc_owed_max);
                            owed_res += ep->coc_mon.owed_beats();
                            for (int k = 0; k < 4; ++k) lv[k] += ep->coc_level_sent[k];
                        }
                summary << ", \"rfloor\": " << alw_rfloor << ", \"ct1\": " << alw_ct1
                        << ", \"ct2\": " << alw_ct2 << ", \"ct3\": " << alw_ct3
                        << ", \"coc_owed_max\": " << owed_max << ", \"coc_owed_residual\": " << owed_res
                        << ", \"coc_level\": [" << lv[0] << ", " << lv[1] << ", " << lv[2] << ", "
                        << lv[3] << "]";
            }
            if (alw_wgate == 2) {
                uint64_t wres = 0;
                for (const auto& link : mux.links) wres += link.lbw_wmon.owed_beats();
                summary << ", \"pcbw_closed_frac\": "
                        << (traffic.aic_cycle && !traffic.cores.empty()
                                ? static_cast<double>(traffic.pcbw_closed_cycles) /
                                      (static_cast<double>(traffic.aic_cycle) * traffic.cores.size() * 8)
                                : 0.0)
                        << ", \"wlevel_aic\": [" << traffic.wlevel_seen[0] << ", " << traffic.wlevel_seen[1]
                        << ", " << traffic.wlevel_seen[2] << ", " << traffic.wlevel_seen[3] << "]"
                        << ", \"wowed_beats_max\": " << mux.lbw_wowed_max
                        << ", \"wowed_beats_residual\": " << wres;
            }
        }
        if (alw_sig == 3) {
            summary << ", \"priv\": " << alw_priv << ", \"pool\": " << alw_pool
                    << ", \"epoch_ns\": " << alw_epoch_ns << ", \"k\": " << alw_k
                    << ", \"kshift\": " << alw_kshift << ", \"halve\": " << alw_halve
                    << ", \"selfc\": " << alw_selfc << ", \"selfmode\": " << alw_selfmode
                    << ", \"hyst\": " << alw_hyst
                    << ", \"psw_borrow_issues\": " << traffic.psw_borrow_issues
                    << ", \"psw_link_epochs\": " << traffic.psw_link_epochs
                    << ", \"psw_cong_epochs\": " << traffic.psw_cong_epochs
                    << ", \"psw_half_epochs\": " << traffic.psw_half_epochs
                    << ", \"psw_self_epochs\": " << traffic.psw_self_epochs
                    << ", \"psw_pool_max\": " << traffic.psw_pool_max
                    << ", \"psw_first_cong_ns\": " << traffic.psw_first_cong * kSimStepNs;
        }
        if (alw_sig == 4) {
            summary << ", \"t1\": " << alw_t1 << ", \"t2\": " << alw_t2 << ", \"t3\": " << alw_t3
                    << ", \"grow\": " << alw_grow << ", \"cut\": " << alw_cut
                    << ", \"merge\": " << alw_merge
                    << ", \"lbw_updates\": " << traffic.lbw_updates
                    << ", \"lbw_grows\": " << traffic.lbw_grows
                    << ", \"lbw_cuts\": " << traffic.lbw_cuts
                    << ", \"lbw_aic_level\": [" << traffic.lbw_level_seen[0] << ", "
                    << traffic.lbw_level_seen[1] << ", " << traffic.lbw_level_seen[2] << ", "
                    << traffic.lbw_level_seen[3] << "]"
                    << ", \"lbw_dio_dat\": " << mux.lbw_dat_seen
                    << ", \"lbw_dio_level\": [" << mux.lbw_level_cnt[0] << ", " << mux.lbw_level_cnt[1]
                    << ", " << mux.lbw_level_cnt[2] << ", " << mux.lbw_level_cnt[3] << "]"
                    << ", \"lbw_owed_beats_max\": " << mux.lbw_owed_max
                    << ", \"lbw_first_cut_ns\": " << traffic.lbw_first_cut * kSimStepNs;
            // Counter drift check: every owed beat must have come back by the end of a closed-loop run.
            uint64_t residual = 0;
            for (const auto& link : mux.links) residual += link.lbw_mon.owed_beats();
            summary << ", \"lbw_owed_beats_residual\": " << residual;
        }
        summary << "},";
        summary << "\n";
    }
    if (mux.lbw_on) {
        double mean_max = 0;
        for (const auto& link : mux.links)
            if (mux.lbw_ticks)
                mean_max = std::max(mean_max, static_cast<double>(link.lbw_owed_sum) / mux.lbw_ticks);
        summary << "  \"lbw_mon\": {\"owed_beats_max\": " << mux.lbw_owed_max
                << ", \"owed_beats_mean_hot\": " << mean_max << ", \"trace\": " << (lbw_trace ? 1 : 0)
                << "},\n";
    }
    summary << "  \"inject_prob\": " << inject_prob << ",\n";
    summary << "  \"offered\": " << traffic.offered << ",\n";
    summary << "  \"offered_bytes\": " << (traffic.offered * bytes_per_txn) << ",\n";
    summary << "  \"accepted_bytes\": " << (traffic.accepted * bytes_per_txn) << ",\n";
    summary << "  \"completed_bytes\": " << traffic.bytes_done << ",\n";
    summary << "  \"offered_rate\": " << steady_offered_rate << ",\n";
    summary << "  \"goodput\": " << steady_goodput << ",\n";
    summary << "  \"avg_latency\": " << steady_avg_latency << ",\n";
    summary << "  \"target\": \"ha\",\n";
    summary << "  \"return_path\": \"HA chi_send DAT/RSP through bottom NoC to 3DIO\",\n";
    summary << "  \"ha_trackers\": " << kHaTrackers << ",\n";
    summary << "  \"ha_bandwidth_B_per_ns\": " << kHaBandwidthBPerNs << ",\n";
    summary << "  \"aic_bandwidth_B_per_ns\": " << kAicBandwidthBPerNs << ",\n";
    summary << "  \"hbm_latency_ns\": " << (mem.l2_mode >= 2 ? mem.hbm_lat_ns : 0.0) << ",\n";
    if (mem.l2_mode || mem.l15 || traffic.mixed_rw || traffic.partial_beats || dat_dir_sub) {
        uint64_t hbm_rd = 0, hbm_wr = 0, hbm_ha_max = 0, coc_tx_dat = 0;
        double hbm_busy_max = 0;
        uint32_t trk_max = 0;
        for (auto& die : dies)
            for (auto& ep : die->endpoints) {
                if (ep->role == EndpointRole::Ha) {
                    hbm_rd += ep->hbm.rd_bytes;
                    hbm_wr += ep->hbm.wr_bytes;
                    hbm_ha_max = std::max(hbm_ha_max, ep->hbm.rd_bytes + ep->hbm.wr_bytes);
                    hbm_busy_max = std::max(hbm_busy_max, ep->hbm.busy_ns);
                    trk_max = std::max(trk_max, ep->tracked_max);
                } else if (ep->role == EndpointRole::Coc) {
                    coc_tx_dat += ep->tx_dat;
                    if (mem.l15) trk_max = std::max(trk_max, ep->tracked_max);
                }
            }
        uint64_t n_op[2] = {0, 0}, last_op[2] = {0, 0}, lat_op[2] = {0, 0};
        for (const auto& t : traffic.txns) {
            if (!t.done_at) continue;
            const int o = t.op == TrafficOp::Write ? 1 : 0;
            ++n_op[o];
            last_op[o] = std::max(last_op[o], t.done_at);
            lat_op[o] += t.done_at - t.accepted;
        }
        static const char* kL2[] = {"off", "hit", "miss_clean", "miss_dirty"};
        summary << "  \"mem\": {\"op\": \"" << op_name << "\", \"l2_mode\": \""
                << kL2[std::min<uint32_t>(mem.l2_mode, 3)] << "\", \"l2_hit_ns\": " << mem.l2_hit_ns
                << ", \"hbm_lat_ns\": " << mem.hbm_lat_ns << ", \"hbm_bw\": " << mem.hbm_bw
                << ", \"sector_bytes\": " << mem.sector_bytes << ", \"partial_fill\": " << mem.partial_fill
                << ", \"l15\": " << mem.l15 << ", \"l15_lat_ns\": " << mem.l15_lat_ns
                << ", \"l15_bw\": " << mem.l15_bw << ", \"hbm_rd_bytes\": " << hbm_rd
                << ", \"hbm_wr_bytes\": " << hbm_wr << ", \"hbm_bytes_max_ha\": " << hbm_ha_max
                << ", \"hbm_busy_ns_max_ha\": " << hbm_busy_max << ", \"tracked_max\": " << trk_max
                << ", \"coc_tx_dat\": " << coc_tx_dat << ", \"partial_beats\": " << traffic.partial_beats
                << ", \"dat_dir_sub\": " << dat_dir_sub
                << ", \"rd_done\": " << n_op[0] << ", \"wr_done\": " << n_op[1]
                << ", \"rd_last_ns\": " << last_op[0] * kSimStepNs
                << ", \"wr_last_ns\": " << last_op[1] * kSimStepNs
                << ", \"rd_lat_ns\": " << (n_op[0] ? lat_op[0] * kSimStepNs / n_op[0] : 0)
                << ", \"wr_lat_ns\": " << (n_op[1] ? lat_op[1] * kSimStepNs / n_op[1] : 0) << "},\n";
    }
    summary << "  \"issue_rate\": {\"issue_per_cycle_hist\": [" << traffic.issue_per_cycle_hist[0] << ", "
            << traffic.issue_per_cycle_hist[1] << ", " << traffic.issue_per_cycle_hist[2] << ", "
            << traffic.issue_per_cycle_hist[3] << "], \"issue_per_port_cycle_max\": "
            << traffic.issue_per_port_cycle_max << "},\n";
    summary << "  \"traffic\": {\"accepted\": " << traffic.accepted
            << ", \"done\": " << traffic.completed_txns
            << ", \"bytes\": " << traffic.bytes_done
            << ", \"rsp\": " << traffic.completed_rsp
            << ", \"dat\": " << traffic.completed_dat
            << ", \"snp\": " << traffic.completed_snp
            << ", \"blocked\": " << traffic.blocked
            << ", \"ha_rx\": " << ha_rx_total
            << ", \"aic_rx_snp\": " << aic_snp_total
            << ", \"cores\": " << traffic.cores.size()
            << ", \"txns_per_pair\": " << txns_per_pair
            << ", \"bytes_per_txn\": " << bytes_per_txn
            << ", \"beats_per_txn\": " << traffic.beats_per_txn
            << ", \"ha_tx_dat\": " << ha_tx_dat_total
            << ", \"ha_rx_dat\": " << ha_rx_dat_total
            << ", \"ha_tx_max_B_per_us_window\": " << ha_tx_win_max
            << ", \"aic_tx_dat\": " << aic_tx_dat_total
            << ", \"aic_rx_dat\": " << aic_rx_dat_total
            << ", \"top_flit_bytes\": " << beat_bytes
            << ", \"bottom_flit_bytes\": " << bottom_flit_bytes
            << ", \"bottom_beats_per_txn\": "
            << std::max<uint32_t>(1, bytes_per_txn / std::max<uint32_t>(1, bottom_flit_bytes))
            << ", \"outstanding\": " << traffic.outstanding_limit()
            << ", \"expected_txns\": "
            << (traffic.collective() ? traffic.expected_txns : traffic.expected_uniform)
            << ", \"expected_bytes\": "
            << (traffic.collective()
                    ? traffic.expected_bytes
                    : traffic.expected_uniform * bytes_per_txn)
            << ", \"phases\": " << (traffic.collective() ? traffic.collective_phases : 1)
            << ", \"phase_reached\": "
            << (traffic.collective() ? traffic.collective_phase : 1) << "},\n";
    summary << "  \"mux\": {\"rx_tx_buffer\": " << mux.rx_tx_buffer
            << ", \"pipe\": " << mux.pipe_delay
            << ", \"afifo_latency\": " << mux.afifo_latency
            << ", \"afifo_depth\": " << mux.afifo_depth
            << ", \"occupancy\": " << mux.occupancy()
            << ", \"hop_delay\": " << mux.hop_delay()
            << ", \"resource_pool_size\": " << mux.resource_pool_size
            << ", \"interleave_size\": " << mux.interleave_size << "},\n";
    summary << "  \"dies\": [\n";
    for (size_t i = 0; i < dies.size(); ++i) {
        auto& d = *dies[i];
        summary << "    {\"die_id\": " << d.die_id
                << ", \"type\": \"" << (d.type == soc_platform::DIE_TYPE::AI_TOP_DIE ? "top" : "bottom")
                << "\", \"constructed\": " << (d.constructed ? "true" : "false")
                << ", \"ring_cnt\": " << d.ring_cnt
                << ", \"hring_cnt\": " << d.hring_cnt
                << ", \"endpoints\": " << d.endpoints.size()
                << ", \"construct_error\": \"" << d.construct_error << "\", \"routes\": [";
        for (uint32_t ch = 0; ch < 4; ++ch) {
            auto& r = d.routes[ch];
            summary << "{\"pairs\": " << r.pairs << ", \"reachable\": " << r.reachable
                    << ", \"hop0\": " << r.hop0 << ", \"hop1\": " << r.hop1
                    << ", \"hop2\": " << r.hop2 << ", \"detour\": " << r.detour << "}";
            if (ch + 1 < 4) summary << ", ";
        }
        summary << "]}";
        if (i + 1 < dies.size()) summary << ",";
        summary << "\n";
    }
    summary << "  ],\n";
    summary << "  \"mux_links\": [\n";
    for (size_t i = 0; i < mux.links.size(); ++i) {
        auto& l = mux.links[i].stats;
        summary << "    {\"name\": \"" << l.name << "\", \"enqueued\": " << l.enqueued
                << ", \"delivered\": " << l.delivered << ", \"dropped\": " << l.dropped << "}";
        if (i + 1 < mux.links.size()) summary << ",";
        summary << "\n";
    }
    summary << "  ],\n";
    summary << "  \"clocks\": {\"top_period\": " << kTopNocPeriodNs
            << ", \"bottom_period\": " << kBottomNocPeriodNs
            << ", \"aic_period\": " << kAicPeriodNs
            << ", \"ha_period\": " << kHaPeriodNs
            << ", \"mux_period\": " << kMuxPeriodNs
            << ", \"step\": " << kSimStepNs
            << ", \"top_ghz\": 2.5, \"bottom_ghz\": 1.8, \"aic_ghz\": 1.5, \"ha_ghz\": 1.8},\n";
    summary << "  \"sub_channel_cnt\": {\"req\": 1, \"rsp\": 2, \"snp\": 1, \"dat\": 2},\n";
    summary << "  \"setup_readback\": {\n";
    if (!dies.empty() && dies[0]->ring) {
        auto* r = dies[0]->ring.get();
        summary << "    \"first_die_ring_cnt\": " << r->m_ringCnt << ",\n";
        summary << "    \"first_die_hring_cnt\": " << r->m_hRingCnt << ",\n";
        summary << "    \"first_die_subs\": [" << r->sub_channl_cnt[0] << ", " << r->sub_channl_cnt[1]
                << ", " << r->sub_channl_cnt[2] << ", " << r->sub_channl_cnt[3] << "],\n";
        summary << "    \"routingStrategy1Hop\": " << r->m_routingStrategy1Hop << ",\n";
        summary << "    \"routingStrategy2Hop\": " << r->m_routingStrategy2Hop << "\n";
    } else {
        summary << "    \"first_die_ring_cnt\": 0\n";
    }
    summary << "  }\n";
    summary << "}\n";

    std::ofstream cycles(text_dir + "/cycles.csv");
    cycles << "cycle,accepted,rsp,dat,snp,blocked,highway_occ,ni_inject_fail,live,offered,bytes,lat_sum,lat_n\n";
    for (auto& s : samples) {
        cycles << s.cycle << ',' << s.accepted << ',' << s.rsp << ',' << s.dat << ',' << s.snp
               << ',' << s.blocked << ',' << s.highway_occ << ',' << s.ni_inject_fail << ',' << s.live
               << ',' << s.offered << ',' << s.bytes_done << ',' << s.lat_sum << ',' << s.lat_n
               << '\n';
    }

    if (traffic.dlywin_enabled()) {
        std::ofstream dly(text_dir + "/dlywin.csv");
        dly << "tick,mean_win,min_win,max_win,mean_inflight\n";
        for (const auto& s : traffic.dly_samples)
            dly << s.tick << ',' << s.mean_win << ',' << s.min_win << ',' << s.max_win << ','
                << s.mean_inflight << '\n';
    }

    if (std::getenv("SOC_LINK_STATE_DUMP")) {
        // End-of-run 3DIO queue occupancy (diagnoses a run that stopped making progress).
        std::ofstream ls(text_dir + "/link_state.csv");
        ls << "link,req_ab,dat_ab,merged_out,rsp_ba,dat_ba,top_in_req,top_in_dat,bot_in_dat,bot2_in_dat,"
              "bot_in_rsp,top_credit_dat,bot_credit_dat\n";
        for (auto& l : mux.links) {
            auto qd = [](Endpoint* e) { return e ? e->ingress_dat.size() : 0; };
            ls << l.stats.name << ',' << l.req_ab.size() << ',' << l.dat_ab.size() << ','
               << l.merged_out.size() << ',' << l.rsp_ba.size() << ',' << l.dat_ba.size() << ','
               << l.a->ingress_req.size() << ',' << qd(l.a) << ',' << qd(l.b) << ',' << qd(l.b2) << ','
               << l.b->ingress_rsp.size() << ','
               << l.a->pick_sub(chi_interface::Dat_CHANNEL) << ','
               << l.b->pick_sub(chi_interface::Dat_CHANNEL) << '\n';
        }
        std::ofstream hs(text_dir + "/ha_state.csv");
        hs << "die,port,tracked,rx_req,tx_dat,rx_dat\n";
        for (auto& die : dies)
            for (auto& ep : die->endpoints)
                if (ep->role == EndpointRole::Ha)
                    hs << ep->die_id << ',' << ep->raw_port << ',' << ep->tracked() << ',' << ep->rx_req
                       << ',' << ep->tx_dat << ',' << ep->rx_dat << '\n';
    }

    std::ofstream ha(text_dir + "/ha_counts.csv");
    ha << "die,port,rx_req,tx_rsp,tx_dat,tx_snp\n";
    for (auto& die : dies)
        for (auto& ep : die->endpoints)
            if (ep->role == EndpointRole::Ha)
                ha << ep->die_id << ',' << ep->raw_port << ',' << ep->rx_req << ',' << ep->tx_rsp
                   << ',' << ep->tx_dat << ',' << ep->tx_snp << '\n';

    std::ofstream dio(text_dir + "/dio_counts.csv");
    dio << "die,port,rx_req,tx_req,rx_rsp,tx_rsp,rx_snp,tx_snp,rx_dat,tx_dat\n";
    for (auto& die : dies)
        for (auto& ep : die->endpoints)
            if (ep->role == EndpointRole::Dio)
                dio << ep->die_id << ',' << ep->raw_port << ',' << ep->rx_req << ',' << ep->tx_req
                    << ',' << ep->rx_rsp << ',' << ep->tx_rsp << ',' << ep->rx_snp << ',' << ep->tx_snp
                    << ',' << ep->rx_dat << ',' << ep->tx_dat << '\n';

    std::ofstream aic(text_dir + "/aic_counts.csv");
    aic << "die,port,encoded,tx_req,rx_req,rx_rsp,rx_dat,credit_req,pending\n";
    uint64_t bridge_hold = 0;
    for (auto& die : dies) {
        for (auto& ep : die->endpoints) {
            if (ep->role != EndpointRole::Aic && ep->role != EndpointRole::Coc) continue;
            aic << ep->die_id << ',' << ep->raw_port << ',' << ep->encoded_port << ',' << ep->tx_req << ','
                << ep->rx_req << ',' << ep->rx_rsp << ',' << ep->rx_dat << ','
                << ep->chi_peek_credit(chi_interface::Req_CHANNEL) << ','
                << ep->port()->pending_req_ids().size() << '\n';
        }
        if (!die->ring) continue;
        auto touch_b = [&](TBridge* b) {
            if (!b) return;
            for (uint32_t ch = 0; ch < CHANNEL_NUM; ++ch)
                for (uint32_t sub = 0; sub < b->sub_channl_cnt.at(ch); ++sub) {
                    if (ch < b->m_flitToCs.size() && sub < b->m_flitToCs[ch].size() && b->m_flitToCs[ch][sub])
                        ++bridge_hold;
                    bridge_hold += b->get_chi_port(0)->ready_count(static_cast<chi_interface::EChannelType>(ch), sub);
                }
        };
        for (auto* b : die->ring->m_bridgeList) touch_b(b);
        for (auto* b : die->ring->m_manyBridgeList) touch_b(b);
        for (auto* sch : die->ring->m_schedulerBridgeList)
            for (auto* b : sch->m_bridgeList) touch_b(b);
        if (!die->endpoints.empty()) {
            uint32_t src = die->endpoints[0]->encoded_port;
            auto& rm = die->ring->m_routerMap.at(0);
            std::ofstream rt(text_dir + "/route_probe_die" + std::to_string(die->die_id) + ".txt");
            rt << "sample_src " << src << " routes=" << (rm.count(src) ? rm.at(src).size() : 0) << "\n";
            if (rm.count(src)) {
                uint32_t ok = 0;
                for (auto& kv : rm.at(src)) ok += kv.second.m_isCanArrived;
                rt << "reachable_from_src " << ok << "\n";
                for (uint32_t tgt : {0x100u, 0x2u, 0x0u, die->cfg.catDiePortId(0x200)}) {
                    bool has = rm.at(src).count(tgt);
                    bool arr = has && rm.at(src).at(tgt).m_isCanArrived;
                    rt << "tgt " << tgt << " has=" << has << " arrived=" << arr << "\n";
                }
            }
        }
    }
    std::ofstream extra(text_dir + "/debug_hold.txt");
    extra << "bridge_hold " << bridge_hold << " staged " << chi_interface::CHIPort::staged_flit_count() << "\n";
    uint64_t valid_hw = 0, valid_ni = 0, dio_rx = 0, aic_tx = 0, aic_rx = 0;
    for (auto& die : dies) {
        for (auto& ep : die->endpoints) {
            if (ep->role == EndpointRole::Dio) dio_rx += ep->rx_req + ep->rx_rsp + ep->rx_dat;
            if (ep->role == EndpointRole::Aic) { aic_tx += ep->tx_req; aic_rx += ep->rx_req + ep->rx_rsp; }
        }
        if (!die->ring) continue;
        for (auto* ring : die->ring->m_ringList)
            for (auto& ch : ring->m_networkList)
                for (auto* net : ch)
                    for (auto* cs : net->m_csList) {
                        for (auto& q : cs->m_pCsHighWay->m_highWayBuf)
                            for (auto* f : q) if (f && f->valid) ++valid_hw;
                        for (auto* ni : cs->m_niList) {
                            if (!ni) continue;
                            for (auto* f : ni->m_shareBuffer) if (f && f->valid) ++valid_ni;
                            for (auto& q : ni->m_splitBuffer) for (auto* f : q) if (f && f->valid) ++valid_ni;
                            for (auto* f : ni->m_outputBufList) if (f && f->valid) ++valid_ni;
                        }
                    }
    }
    extra << "valid_hw " << valid_hw << " valid_ni " << valid_ni
          << " dio_rx " << dio_rx << " aic_tx " << aic_tx << " aic_rx " << aic_rx << "\n";
    uint64_t ha_rx = 0, ha_rev = 0, aic_snp = 0;
    for (auto& die : dies)
        for (auto& ep : die->endpoints) {
            if (ep->role == EndpointRole::Ha) { ha_rx += ep->rx_req; ha_rev += ep->tracked(); }
            if (ep->role == EndpointRole::Aic) aic_snp += ep->rx_snp;
        }
    extra << "ha_rx " << ha_rx << " ha_tracked " << ha_rev << " aic_rx_snp " << aic_snp << "\n";

    std::ofstream occ(text_dir + "/ring_occ.csv");
    occ << "die,ring,channel,cs,highway,eject_fail\n";
    for (auto& die : dies) {
        if (!die->ring) continue;
        for (auto* ring : die->ring->m_ringList)
            for (uint32_t ch = 0; ch < ring->m_networkList.size(); ++ch)
                for (auto* net : ring->m_networkList[ch])
                    for (auto* cs : net->m_csList) {
                        uint64_t hw = 0, ej = 0;
                        for (auto& q : cs->m_pCsHighWay->m_highWayBuf)
                            for (auto* f : q) {
                                if (f && f->valid) {
                                    ++hw;
                                    ej += f->eject_failed_times;
                                }
                            }
                        if (hw)
                            occ << die->die_id << ',' << ring->m_ringId << ',' << ch << ',' << cs->m_csId
                                << ',' << hw << ',' << ej << '\n';
                    }
    }
    for (auto& die : dies) {
        if (!die->ring) continue;
        for (auto* ring : die->ring->m_ringList)
            for (auto& ch : ring->m_networkList)
                for (auto* net : ch)
                    for (auto* cs : net->m_csList)
                        for (auto* ni : cs->m_niList) {
                            if (!ni) continue;
                            uint32_t n = 0;
                            for (auto* f : ni->m_shareBuffer) if (f && f->valid) ++n;
                            for (auto& q : ni->m_splitBuffer) for (auto* f : q) if (f && f->valid) ++n;
                            uint32_t nout = 0;
                            for (auto* f : ni->m_outputBufList) if (f && f->valid) ++nout;
                            if (n || nout)
                                extra << "ni " << ni->m_moduleName << " in=" << n << " out=" << nout
                                      << " crd=" << ni->getCreditNum() << "\n";
                        }
    }

    std::ofstream routes(text_dir + "/routes.csv");
    routes << "die,channel,pairs,reachable,hop0,hop1,hop2,detour\n";
    for (auto& die : dies)
        for (uint32_t ch = 0; ch < 4; ++ch) {
            auto& r = die->routes[ch];
            routes << die->die_id << ',' << ch << ',' << r.pairs << ',' << r.reachable << ','
                   << r.hop0 << ',' << r.hop1 << ',' << r.hop2 << ',' << r.detour << '\n';
        }

    std::ofstream gprog(text_dir + "/group_progress.csv");
    gprog << "tick,time_ns,group,bytes_done,txns_done,inflight\n";
    for (const auto& s : group_samples)
        gprog << s.tick << ',' << s.time_ns << ',' << s.group << ',' << s.bytes_done << ','
              << s.txns_done << ',' << s.inflight << '\n';

    auto pct_ns = [](std::vector<uint64_t> xs, double p) {
        if (xs.empty()) return 0.0;
        std::sort(xs.begin(), xs.end());
        size_t i = static_cast<size_t>(p / 100.0 * (xs.size() - 1));
        if (i >= xs.size()) i = xs.size() - 1;
        return static_cast<double>(xs[i]) * 0.2;
    };
    std::ofstream gsum(text_dir + "/group_summary.csv");
    gsum << "group,op,traffic_pattern,flow_control,txns,bytes,first_issue_ns,last_done_ns,"
            "makespan_ns,lat_p50,lat_p99\n";
    for (uint32_t g = 0; g < traffic.groups.size(); ++g) {
        const auto& snap = traffic.groups[g];
        if (!snap.first_issue && !snap.txns_done) continue;
        double first_ns = static_cast<double>(snap.first_issue) * 0.2;
        double last_ns = static_cast<double>(snap.last_done) * 0.2;
        gsum << g << ',' << op_name << ',' << traffic_pattern << ',' << flow_control << ','
             << snap.txns_done << ','
             << snap.bytes_done << ',' << first_ns << ',' << last_ns << ','
             << (last_ns - first_ns) << ',' << pct_ns(snap.latencies, 50) << ','
             << pct_ns(snap.latencies, 99) << '\n';
    }

    std::ofstream ranks(text_dir + "/rank_summary.csv");
    ranks << "rank,traffic_pattern,txns,bytes,first_issue_ns,last_done_ns,makespan_ns,"
             "lat_p50,lat_p99\n";
    for (uint32_t rank = 0; rank < traffic.groups.size(); ++rank) {
        const auto& snap = traffic.groups[rank];
        if (!snap.first_issue && !snap.txns_done) continue;
        double first_ns = static_cast<double>(snap.first_issue) * 0.2;
        double last_ns = static_cast<double>(snap.last_done) * 0.2;
        ranks << rank << ',' << traffic_pattern << ',' << snap.txns_done << ','
              << snap.bytes_done << ',' << first_ns << ',' << last_ns << ','
              << (last_ns - first_ns) << ',' << pct_ns(snap.latencies, 50) << ','
              << pct_ns(snap.latencies, 99) << '\n';
    }
    if (lbw_trace && !lbw_trace_rows.empty()) {
        std::ofstream tr(text_dir + "/lbw_trace.csv");
        tr << "ns";
        for (const auto& link : mux.links) tr << ',' << link.stats.name;
        tr << '\n';
        for (size_t r = 0; r < lbw_trace_rows.size(); ++r) {
            tr << (r + 1) * 20;
            for (auto v : lbw_trace_rows[r]) tr << ',' << v;
            tr << '\n';
        }
    }
    if (link_ts && !link_ts_rows.empty()) {
        std::ofstream ts(text_dir + "/link_ts.csv");
        ts << "ns,link,top_die,dat_up,dat_down,bot_q,top_q\n";
        for (size_t r = 0; r < link_ts_rows.size(); ++r)
            for (size_t l = 0; l < mux.links.size(); ++l) {
                const auto* v = &link_ts_rows[r][l * 4];
                ts << (r + 1) * 20 << ',' << l << ',' << mux.links[l].top_die << ',' << v[0] << ',' << v[1]
                   << ',' << v[2] << ',' << v[3] << '\n';
            }
    }
    std::ofstream phases(text_dir + "/phase_summary.csv");
    phases << "phase,traffic_pattern,txns,bytes,first_issue_ns,last_done_ns,makespan_ns\n";
    const uint32_t phase_count = traffic.collective() ? traffic.collective_phases : 1;
    for (uint32_t phase = 0; phase < phase_count; ++phase) {
        uint64_t count = 0, bytes = 0, first = 0, last = 0;
        for (const auto& txn : traffic.txns) {
            if (txn.phase != phase) continue;
            ++count;
            bytes += txn.bytes;
            if (txn.accepted && (!first || txn.accepted < first)) first = txn.accepted;
            last = std::max(last, txn.done_at);
        }
        phases << phase << ',' << traffic_pattern << ',' << count << ',' << bytes << ','
               << first * 0.2 << ',' << last * 0.2 << ','
               << (last >= first ? (last - first) * 0.2 : 0.0) << '\n';
    }

    std::ofstream sample_txn(output_dir + "/sample_paths.json");
    sample_txn << "[\n";
    size_t shown = 0;
    for (auto& t : traffic.txns) {
        if (shown >= 8) break;
        if (shown) sample_txn << ",\n";
        sample_txn << "  {\"id\": " << t.id << ", \"src_die\": " << t.src_die << ", \"src\": " << t.src_port
                   << ", \"dst_die\": " << t.dst_die << ", \"dst\": " << t.dst_port
                   << ", \"accepted\": " << t.accepted << ", \"rsp\": " << t.rsp_at
                   << ", \"dat\": " << t.dat_at << ", \"done\": " << t.done_at << "}";
        ++shown;
    }
    sample_txn << "\n]\n";
}

} // namespace soc_sim

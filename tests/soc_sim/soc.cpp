#include "soc.h"

#include "TBridge.h"
#include "TCrossStation.h"
#include "TCsHighWay.h"
#include "TNetwork.h"
#include "TNetworkInterface.h"
#include "TRing.h"
#include "TSchedulerBridge.h"
#include "TSpdLogger.h"

#include <algorithm>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <sstream>

namespace soc_sim {
using totem_v2_chi_ring::TMultiRing;
using totem_v2_chi_ring::TBridge;
using totem_v2_chi_ring::TNetworkInterface;

static const std::vector<uint32_t> kSubs{1, 2, 1, 2};

static EndpointRole role_from_type(chi_interface::ENocDeviceType type, bool top, uint32_t raw) {
    if (top && raw >= 0x100 && raw < 0x180) return EndpointRole::Dio;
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
    if (top && raw >= 0x100 && raw < 0x180) return chi_interface::T_3DIO;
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
    die_types.assign(chi_interface::kSocDieCount, soc_platform::DIE_TYPE::UT_DIE);
    for (uint32_t i = 0; i < chi_interface::kSocTopDieCount; ++i)
        die_types[i] = soc_platform::DIE_TYPE::AI_TOP_DIE;
    for (uint32_t i = 0; i < chi_interface::kSocBottomDieCount; ++i)
        die_types[chi_interface::kSocTopDieCount + i] = soc_platform::DIE_TYPE::AI_BOTTOM_DIE;

    die_ids.clear();
    if (mode == "A") {
        die_ids = {12};
        connect_devices = false;
        run_traffic = false;
    } else if (mode == "B") {
        die_ids = {0, 12};
        connect_devices = true;
        run_traffic = true;
    } else {
        for (uint32_t i = 0; i < chi_interface::kSocDieCount; ++i) die_ids.push_back(i);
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
        const double period = top ? 0.4 : (1.0 / 1.8);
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
            uint32_t cap = 32;
            if (!bridge->NIs.empty() && !bridge->NIs[0].empty() && ch < bridge->NIs[0].size() &&
                !bridge->NIs[0][ch].empty() && bridge->NIs[0][ch][0])
                cap = std::max<uint32_t>(32, bridge->NIs[0][ch][0]->getCreditNum());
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
            uint32_t freq = (role == EndpointRole::Aic || role == EndpointRole::Coc) ? 2 : 1;
            bool cross = (role == EndpointRole::Dio || ctype == chi_interface::SLLC_D2D);
            auto ep = std::make_unique<Endpoint>(
                (top ? "T" : "B") + std::to_string(die->die_id) + "_p" + std::to_string(raw),
                role, die->die_id, raw, encoded, kSubs);
            ep->freq_div = freq;
            ep->configure_all_capacity(16);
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

void Soc::wire_mux() {
    if (!connect_devices) return;
    for (uint32_t top = 0; top < chi_interface::kSocTopDieCount; ++top) {
        if (!find_die(top)) continue;
        uint32_t bot = chi_interface::soc_bottom_for_top(top);
        uint32_t local = chi_interface::soc_local_top_on_bottom(top);
        if (!find_die(bot)) continue;
        for (uint32_t i = 0; i < chi_interface::kTop3dioPerDie; ++i) {
            auto* a = find_ep(top, 0x100 + i);
            auto* b = find_ep(bot, 0x100 + local * chi_interface::kTop3dioPerDie + i);
            if (a && b) mux.add_pair(a, b, "3dio_t" + std::to_string(top) + "_i" + std::to_string(i));
        }
    }
    if (find_die(12) && find_die(13)) {
        for (uint32_t i = 0; i < 32; ++i) {
            auto* a = find_ep(12, i);
            auto* b = find_ep(13, i);
            if (a && b) mux.add_pair(a, b, "d2d_" + std::to_string(i));
        }
    }
}

void Soc::program_traffic() {
    if (!run_traffic) return;
    traffic.max_outstanding = max_outstanding;
    traffic.injections_per_src = injections_per_src;
    for (auto& die : dies) {
        if (die->type != soc_platform::DIE_TYPE::AI_TOP_DIE) continue;
        uint32_t bot = chi_interface::soc_bottom_for_top(die->die_id);
        auto* bottom = find_die(bot);
        if (!bottom) continue;
        uint32_t ha_raw = 0x200 + (die->die_id % 6) * 6;
        uint32_t ha_enc = bottom->cfg.catDiePortId(ha_raw);
        uint32_t used = 0;
        Endpoint* first_aic = nullptr;
        Endpoint* second_aic = nullptr;
        for (auto& ep : die->endpoints) {
            if (ep->role != EndpointRole::Aic) continue;
            if (!first_aic) first_aic = ep.get();
            else if (!second_aic && ep->raw_port % 2 == first_aic->raw_port % 2) second_aic = ep.get();
            traffic.add_source(ep.get(), ha_enc, bot, ha_raw);
            if (mode == "B" && ++used >= 2) break;
            if (mode == "C" && ++used >= 1) break;
        }
        if (mode == "B" && first_aic && second_aic)
            traffic.add_source(first_aic, second_aic->encoded_port, first_aic->die_id, second_aic->raw_port);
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
    s.live = traffic.accepted - std::min(traffic.accepted, traffic.completed_rsp);
    samples.push_back(s);
}

void Soc::step() {
    g_soc_time += 0.2;
    ++ticks;
    for (auto& die : dies)
        for (auto& ep : die->endpoints) ep->work();
    traffic.tick(ticks);
    chi_interface::CHIPort::commit_all();
    for (auto& die : dies) {
        if (!die->ring) continue;
        for (auto* ring : die->ring->m_ringList) ring->work();
        for (auto* b : die->ring->m_manyBridgeList) b->work();
        for (auto* b : die->ring->m_schedulerBridgeList) b->work();
    }
    for (auto& die : dies) {
        if (!die->ring) continue;
        for (auto* ring : die->ring->m_ringList) ring->xfer();
        for (auto* b : die->ring->m_manyBridgeList) b->xfer();
        for (auto* b : die->ring->m_schedulerBridgeList) b->xfer();
    }
    sideband_reverse();
    mux.tick();
    chi_interface::CHIPort::commit_all();
    chi_interface::CHIPort::validate_all();
    if (ticks % 4 == 0) sample_occupancy();
}

void Soc::sideband_reverse() {
    for (auto& die : dies) {
        for (auto& ep : die->endpoints) {
            if (ep->role != EndpointRole::Ha) continue;
            while (!ep->reverse_q.empty()) {
                auto snp = ep->reverse_q.front();
                ep->reverse_q.pop_front();
                uint32_t tgt_die = die->cfg.m_pDaw->getDieId(snp.flit_tgtid);
                if (tgt_die >= chi_interface::kSocTopDieCount) continue;
                uint32_t bot = chi_interface::soc_bottom_for_top(tgt_die);
                uint32_t local = chi_interface::soc_local_top_on_bottom(tgt_die);
                uint32_t dio = 0x100 + local * chi_interface::kTop3dioPerDie +
                               (snp.flit_txnid % chi_interface::kTop3dioPerDie);
                if (auto* dst = find_ep(bot, dio)) dst->accept_ingress(snp);
            }
        }
    }
}

void Soc::run() {
    if (!run_traffic) return;
    for (uint64_t i = 0; i < max_cycles; ++i) {
        step();
        if (traffic.accepted && traffic.completed_rsp >= traffic.accepted)
            break;
    }
}

void Soc::dump_artifacts() {
    const std::string text_dir = (std::filesystem::path(output_dir) / "out").string();
    std::filesystem::create_directories(text_dir);
    uint64_t ha_rx_total = 0, aic_snp_total = 0;
    for (auto& die : dies)
        for (auto& ep : die->endpoints) {
            if (ep->role == EndpointRole::Ha) ha_rx_total += ep->rx_req;
            if (ep->role == EndpointRole::Aic) aic_snp_total += ep->rx_snp;
        }
    std::ofstream summary(output_dir + "/summary.json");
    summary << "{\n";
    summary << "  \"mode\": \"" << mode << "\",\n";
    summary << "  \"ticks\": " << ticks << ",\n";
    summary << "  \"g_soc_time\": " << g_soc_time << ",\n";
    summary << "  \"abort_note\": \"" << abort_note << "\",\n";
    summary << "  \"known_defects\": [\"TBridge.cpp:393 null flit_addr on RSP/DAT\",\"HA SNP V-ring wrap; reverse via Mux3dio\"],\n";
    summary << "  \"traffic\": {\"accepted\": " << traffic.accepted
            << ", \"rsp\": " << traffic.completed_rsp
            << ", \"dat\": " << traffic.completed_dat
            << ", \"snp\": " << traffic.completed_snp
            << ", \"blocked\": " << traffic.blocked
            << ", \"ha_rx\": " << ha_rx_total
            << ", \"aic_rx_snp\": " << aic_snp_total << "},\n";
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
    summary << "  \"clocks\": {\"top_period\": 0.4, \"bottom_period\": " << (1.0 / 1.8)
            << ", \"top_ghz\": 2.5, \"bottom_ghz\": 1.8},\n";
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
    cycles << "cycle,accepted,rsp,dat,snp,blocked,highway_occ,ni_inject_fail,live\n";
    for (auto& s : samples) {
        cycles << s.cycle << ',' << traffic.accepted << ',' << traffic.completed_rsp << ','
               << traffic.completed_dat << ',' << traffic.completed_snp << ',' << traffic.blocked << ','
               << s.highway_occ << ',' << s.ni_inject_fail << ',' << s.live << '\n';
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
            if (ep->role == EndpointRole::Ha) { ha_rx += ep->rx_req; ha_rev += ep->reverse_q.size(); }
            if (ep->role == EndpointRole::Aic) aic_snp += ep->rx_snp;
        }
    extra << "ha_rx " << ha_rx << " ha_reverse_q " << ha_rev << " aic_rx_snp " << aic_snp << "\n";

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

    std::ofstream sample_txn(output_dir + "/sample_paths.json");
    sample_txn << "[\n";
    size_t shown = 0;
    for (auto& t : traffic.txns) {
        if (shown >= 8) break;
        if (shown) sample_txn << ",\n";
        sample_txn << "  {\"id\": " << t.id << ", \"src_die\": " << t.src_die << ", \"src\": " << t.src_port
                   << ", \"dst_die\": " << t.dst_die << ", \"dst\": " << t.dst_port
                   << ", \"accepted\": " << t.accepted << ", \"rsp\": " << t.rsp_at
                   << ", \"dat\": " << t.dat_at << ", \"snp\": " << t.snp_at << "}";
        ++shown;
    }
    sample_txn << "\n]\n";
}

} // namespace soc_sim

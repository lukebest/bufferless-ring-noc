/* $$$!!Warning: Huawei key information asset. No spread without permission.$$$ */
/* CODEMARK:RKeR1B8WMAfemkt1tTDGp4eOEddgxKn4NOPmdw0w+6Q3n1pxgDEX+kGBiRV20e1NKuLwOh60qWwx
7DOUvTqsDvrq/dE8ffW/PWwRCL3YmtlMyfxpAUih8AM/wLP033RA1IpTc25Ez5kBG4blUNBIrpC7
7EVMlh5UuysAQO4V7rvlBloo1nKXHiirVqsytCRI4VItwyJS/YGlrUhoHE3JEtPBgR/LOlmB4Whr
SCZLJ/I7925HPR/ptHIE/2OMpNjQRTA9JtrOFpHKT0xKTI086RJpdwQeoMIeKJxYemzLc9zdLynm
YyxMtI8qtan+3EOw# */
/* $$$!!Warning: Deleting or modifying the preceding information is prohibited.$$$ */
//=======================================================================================================================
/*
 * TRingBridge.cpp
 *
 *  Author	  : huangsibo
 *  Created on: Sep 22, 2020
 */
//=======================================================================================================================
#include "TBridge.h"

#include "TCrossStation.h"
#include "TCsConfig.h"
#include "TDaw.h++"
#include "TEslLog.hpp"
#include "TMultiRing.h"
#include "TNetwork.h"
#include "TNetworkInterface.h"
#include "TPortConfig.h"
#include "TReserveState.h"
#include "TSpdLogger.h"
#include "chi_ring_common.h"
//=======================================================================================================================
namespace totem_v2_chi_ring {
//=======================================================================================================================
TBridge::TBridge(std::string name, uint32_t portID, chi_interface::TSocCfg* socCfg, std::string portCfgPath, uint32_t freqDivision, vector<uint32_t> _sub_channl_cnt, TMultiRing* top)
    : ChiModule(name) {
    m_top = top;
    sub_channl_cnt = _sub_channl_cnt;

    initial_ports(1, 0, sub_channl_cnt);
    // TODO Auto-generated constructor stub
    m_moduleName = name;
    m_pSocCfg = socCfg;
    m_belongRingCycle_work = 0;
    m_belongRingCycle_xfer = 0;
    m_freqDivision = freqDivision;
    m_ringTime_work = 0.0;
    m_ringTime_prexfer = 0.0;

    static const char* CH_NAME[CHANNEL_NUM] = {"req", "rsp", "snp", "dat"};
    for (uint32_t i = 0; i < CHANNEL_NUM; i++) {
        m_portCfg[i] = new TPortConfig(portCfgPath, CH_NAME[i], socCfg);
    }

    m_credits.resize(CHANNEL_NUM);
    m_credits_sent.resize(CHANNEL_NUM);
    m_credits_rcvd.resize(CHANNEL_NUM);
    m_flitToCs.resize(CHANNEL_NUM);
    m_flitToDevice.resize(CHANNEL_NUM);
    m_selectNiRRList.resize(CHANNEL_NUM);
    m_sendToDeviceRRPtr.resize(CHANNEL_NUM);

    m_wrrCounter.resize(CHANNEL_NUM);

    m_detourHa2HAArbitor.resize(CHANNEL_NUM);
    m_detour3dioArbitor.resize(CHANNEL_NUM);
    m_detourHa2TopArbitor.resize(CHANNEL_NUM);

    // Collect this port's ring id list from m_portIdToChiId (already populated by
    // TMultiRing::readConfigFile). Each entry is <ringId, csId, port> per channel;
    // deduplication collapses the 4 (1x1) or 8 (1x2) repeated ring ids into 1 or 2.
    // Used to look up per-source-ring D2U WRR weights from m_portCfg[ch]->m_wrrD2uWeights.
    std::vector<uint32_t> portRingIds;
    {
        auto it = m_top->m_portIdToChiId.find(portID);
        assert(it != m_top->m_portIdToChiId.end());
        for (uint32_t k = 0; k < it->second.size(); k += 3) {
            portRingIds.push_back(it->second.at(k));
        }
        std::sort(portRingIds.begin(), portRingIds.end());
        portRingIds.erase(std::unique(portRingIds.begin(), portRingIds.end()), portRingIds.end());
    }
    // Raw port id (without die id prefix) for matching against TOML portIds.
    uint32_t rawPortId = portID & m_pSocCfg->m_pDaw->m_portIdMask;
    uint32_t d2uSllcNumPerDie = m_pSocCfg->m_pDaw->m_d2uSllcNumPerDie;

    for (uint32_t i = 0; i < sub_channl_cnt.size(); i++) {
        auto& sub_chnl_cnt = sub_channl_cnt.at(i);

        m_credits.at(i).resize(sub_chnl_cnt, 0);
        m_credits_sent.at(i).resize(sub_chnl_cnt, 0);
        m_credits_rcvd.at(i).resize(sub_chnl_cnt, 0);
        m_flitToCs.at(i).resize(sub_chnl_cnt, nullptr);
        m_flitToDevice.at(i).resize(sub_chnl_cnt);
        m_selectNiRRList.at(i).resize(sub_chnl_cnt, 0);
        m_sendToDeviceRRPtr.at(i).resize(sub_chnl_cnt, 0);

        m_wrrCounter.at(i).resize(sub_chnl_cnt);
        for (uint32_t sub = 0; sub < sub_chnl_cnt; sub++) {
            std::string seed = name + "_chn" + std::to_string(i) + "_sub" + std::to_string(sub);
            m_wrrCounter.at(i).at(sub).m_d2dSllcCnt = std::hash<std::string>{}(seed);
            m_wrrCounter.at(i).at(sub).m_3dioCnt    = std::hash<std::string>{}(seed);
        }

        m_detourHa2HAArbitor.at(i).resize(sub_chnl_cnt);
        m_detour3dioArbitor.at(i).resize(sub_chnl_cnt);
        m_detourHa2TopArbitor.at(i).resize(sub_chnl_cnt);

        uint32_t pctHa2HA  = m_pSocCfg->m_pDaw->m_d2dSllcPgDetourHa2HAPct.at(i);
        uint32_t pct3dio = m_pSocCfg->m_pDaw->m_d2dSllcPgDetour3dioPct.at(i);
        uint32_t pctHa2Top = m_pSocCfg->m_pDaw->m_d2dSllcPgDetourHa2TopPct.at(i);
        for (uint32_t sub = 0; sub < sub_chnl_cnt; sub++) {
            std::string seedStr = name + "_chn" + std::to_string(i) + "_sub" + std::to_string(sub);
            uint32_t seedVal = std::hash<std::string>{}(seedStr);
            m_detourHa2HAArbitor.at(i).at(sub).init(2, {100 - pctHa2HA, pctHa2HA}, seedVal);
            m_detour3dioArbitor.at(i).at(sub).init(2, {100 - pct3dio, pct3dio}, seedVal);
            m_detourHa2TopArbitor.at(i).at(sub).init(2, {100 - pctHa2Top, pctHa2Top}, seedVal);

            // D2U SLLC arbiter: pick weights by matching this port's ring id list
            // and/or raw port id against the [[common.wrrD2uWeight]] tables in the channel's
            // port config. OR logic: ring match OR port match. First match wins (break);
            // no match => equal weight (RR, baseline-compatible).
            // Skip initialization when m_d2uSllcNumPerDie == 0 (e.g. AI_top die has no D2U
            // SLLC ports; its TDaw leaves the field at reset() default 0). The arbiter
            // stays in its default-constructed state and getNext() safely returns 0; it is
            // never called anyway since getPaPort never routes AI_top ports to D2U.
            if (d2uSllcNumPerDie > 0) {
                std::vector<uint32_t> d2uWeights;
                for (auto& entry : m_portCfg[i]->m_wrrD2uWeights) {
                    // ringIds empty = wildcard; else check intersection with portRingIds
                    bool ringMatch = entry.m_ringIds.empty();
                    for (uint32_t rid : portRingIds) {
                        if (std::find(entry.m_ringIds.begin(), entry.m_ringIds.end(), rid) != entry.m_ringIds.end()) {
                            ringMatch = true;
                            break;
                        }
                    }
                    // portIds empty = wildcard; else check rawPortId in portIds
                    bool portMatch = entry.m_portIds.empty() ||
                        (std::find(entry.m_portIds.begin(), entry.m_portIds.end(), rawPortId) != entry.m_portIds.end());
                    // OR logic: any match => adopt, break (first match wins)
                    if (ringMatch && portMatch) {
                        d2uWeights = entry.m_weights;
                        break;
                    }
                }
                if (d2uWeights.empty()) {
                    m_wrrCounter.at(i).at(sub).m_d2uArbitor.init(
                        d2uSllcNumPerDie, std::vector<uint32_t>(d2uSllcNumPerDie, 1), seedVal);
                } else {
                    assert(d2uWeights.size() == d2uSllcNumPerDie &&
                           "wrrD2uWeight length must equal m_d2uSllcNumPerDie");
                    m_wrrCounter.at(i).at(sub).m_d2uArbitor.init(d2uWeights.size(), d2uWeights, seedVal);
                }
            }
        }
    }

    m_portId = portID;

    m_pRouterMap = nullptr;

    std::string debug_log_fullpath = name + "_Debug.txt";
    m_debugLogger = SPD_LOGGER::esl_log::create_logger("RingDebug", debug_log_fullpath);

    // srcfc_pcb: resolve the role once. Nothing else runs while the switch is off.
    // The two sides are identified by this bridge's own port id: devTypeByPort() reports the top
    // die's 0x50..0x57 as COC, and the bottom die's 0x100.. has its own 3DIO bridges that must not
    // join the window (only the top side of a 3DIO link counts beats).
    m_pcbParams = srcfc_pcb::RunParams::from_env();
    if (m_pcbParams.enabled && m_top != nullptr && m_pSocCfg != nullptr) {
        const uint32_t rawPort = m_pSocCfg->m_pDaw->getPortId(m_portId);
        if (m_pSocCfg->m_dieType == soc_platform::DIE_TYPE::AI_TOP_DIE && rawPort >= 0x50 && rawPort <= 0x57) {
            m_pcbRole = PcbRole::Dio;
            m_pcbLink = rawPort - 0x50;
        } else if (m_top->devTypeByPort(m_portId) == chi_interface::AIC) {
            m_pcbRole = PcbRole::Aic;
            m_pcbCore.reset();
            m_pcbCore.set_params(m_pcbParams);
        }
    }
}
//=======================================================================================================================
TBridge::~TBridge() {
    if (m_pcbRole != PcbRole::None) {
        std::cout << "[srcfc_pcb] " << m_moduleName << " role=" << (m_pcbRole == PcbRole::Dio ? "Dio" : "Aic") << " link=" << m_pcbLink << " first_busy_ns=" << m_pcbFirstBusyNs
                  << " borrow_issues=" << m_pcbBorrowIssues << " pool_mismatch=" << m_pcbPoolMismatch << " released_txns=" << m_pcbBeatsReleased
                  << " owed_beats=" << m_pcbDio.owed_beats() << " txn_residual=" << m_pcbTxn.size() << "\n";
    }
    for (uint32_t i = 0; i < CHANNEL_NUM; i++) {
        delete m_portCfg[i];
        m_portCfg[i] = nullptr;
    }
}
//=======================================================================================================================
void TBridge::work_phase() {
    storeFlitFromOutside();
    while (m_ringTime_work < *(m_pSocCfg->m_pSocTime)) {
        m_ringTime_work += m_pSocCfg->m_nocClkPeriod;
        m_belongRingCycle_work++;
        // srcfc_pcb: strobe first, so hold values registered at the end of the previous cycle count
        // down before this cycle's reads are issued.
        if (m_pcbRole == PcbRole::Aic) {
            if (srcfc_pcb::Prescaler::strobe(m_pcbParams, m_pcbAicCycle)) m_pcbCore.strobe(true);
            ++m_pcbAicCycle;
        }
        if (m_belongRingCycle_work % m_freqDivision == 0) {
            sendCredit();
            sendFlitOutFromNI();  //FIXME: the clock freq ? store and send use different clock freq?
        }
        // srcfc_pcb: registered latch at the end of the cycle; the next cycle's issue() sees it.
        if (m_pcbRole == PcbRole::Aic) {
            const srcfc_pcb::PcbLatch lat = m_pcbCore.end_complete();
            if (lat.busy && !m_pcbFirstBusyNs) m_pcbFirstBusyNs = static_cast<uint64_t>(m_belongRingCycle_work * m_pSocCfg->m_nocClkPeriod);
            if (m_pcbCore.pool_used() != pcb_derived_pool()) ++m_pcbPoolMismatch;
        }
    }
}
//=======================================================================================================================
uint32_t TBridge::pcb_derived_pool() const {
    uint32_t used = 0;
    for (uint32_t l = 0; l < 8; l++) {
        if (m_pcbInflight[l] > m_pcbParams.priv) used += m_pcbInflight[l] - m_pcbParams.priv;
    }
    return used;
}
//=======================================================================================================================
bool TBridge::pcb_req_blocked(uint32_t chn_id, uint32_t sub) const {
    return m_pcbRole == PcbRole::Aic && m_flitToCs.at(chn_id).at(sub) != nullptr;
}
//=======================================================================================================================
bool TBridge::pcb_admit_req(NetworkFlit* flit) {
    if (m_pcbRole != PcbRole::Aic || flit->Reqflit->flit_opcode != 0) return true;  // reads only
    const uint32_t localPort = m_pSocCfg->m_pDaw->getPortId(flit->m_nocRouterInfo.m_localDiePortId);
    if (localPort < 0x50 || localPort > 0x57) return true;  // only cross-die reads use a 3DIO link
    const uint32_t link = localPort - 0x50;
    if (!m_pcbCore.can_issue(link, m_pcbInflight[link])) return false;
    const uint32_t before = m_pcbInflight[link];
    m_pcbCore.on_issue(link, before);
    if (before >= m_pcbParams.priv) ++m_pcbBorrowIssues;
    ++m_pcbInflight[link];
    m_pcbTxn[flit->Reqflit->flit_txnid] = {link, m_pcbParams.read_beats};
    return true;
}
//=======================================================================================================================
uint32_t TBridge::pick_NI_to_insert(NetworkFlit* m_FlitToCs, EChannelType chnl_type, uint32_t sub_chnl_id) {
    if (NIs.size() == 1) return 0;

    uint32_t niIndex = 0;
    auto& ni0 = NIs.at(0).at(chnl_type).at(sub_chnl_id);
    auto& ni1 = NIs.at(1).at(chnl_type).at(sub_chnl_id);

    //check whether there are two paths for two NIs
    vector<uint32_t> shortLen(2, (uint32_t)-1);

    uint32_t routeLevel = m_FlitToCs->m_nocRouterInfo.m_routerLevel;
    uint32_t pathCnt = 0;
    uint32_t selectId = m_FlitToCs->m_nocRouterInfo.m_routeSelect;
    uint32_t preferredNI = -1;

    for (uint32_t j = 0; j < NIs.size(); j++) {
        auto& ni = NIs.at(j).at(chnl_type).at(sub_chnl_id);
        bool pathMatchNI = false;
        for (uint32_t i = 0; i < m_FlitToCs->m_nocRouterInfo.m_pRoute->m_routerPath.size(); i++) {
            const TRouterNode* pNode = &(m_FlitToCs->m_nocRouterInfo.m_pRoute->m_routerPath.at(i).at(routeLevel));
            if (ni->m_pBelongCS->m_pBelongRing->m_id == pNode->m_ringId && ni->m_pBelongCS->m_csId == pNode->m_csId && ni->m_port == pNode->m_port) {
                pathMatchNI = true;
                uint32_t lenOnThisRing = m_FlitToCs->m_nocRouterInfo.m_pRoute->m_priDist.at(i);
                if (lenOnThisRing < shortLen.at(j)) {
                    shortLen.at(j) = lenOnThisRing;
                }
                if (selectId == i) {
                    preferredNI = j;
                }
            }
        }
        if (pathMatchNI) {
            pathCnt++;
        }
    }

    assert(pathCnt);
    assert(preferredNI != -1);

    if (pathCnt == 1 || (pathCnt > 1 && !ni0->getPortConfig()->m_dualRingRouteFlag && !ni0->getPortConfig()->m_dualRingRRFlag)) {
        niIndex = preferredNI;
        //FIXME TODO: this is a de-routing, possible error that it can not reach the destination any more!
        //since you do not update the route info!
        auto& ni = NIs.at(niIndex).at(chnl_type).at(sub_chnl_id);
        auto& ni_other = NIs.at((niIndex + 1) % NIs.size()).at(chnl_type).at(sub_chnl_id);
        uint32_t crd_th_this = ni->getCreditNum() + ni->getPortConfig()->m_adaptBridgeThreshold * ni->getPortConfig()->m_splitBufferDepth;
        uint32_t crd_th_other = ni_other->getCreditNum();
        if (ni->getPortConfig()->m_adaptRouteFlag && crd_th_this < crd_th_other) {
            niIndex = (niIndex + 1) % NIs.size();
        }
        return niIndex;
    }

    //now we pick one NI from two NIs
    assert(pathCnt == 2);
    assert(shortLen.at(0) < (uint32_t)-1 && (shortLen.at(1) < (uint32_t)-1));

    niIndex = preferredNI;

    if (ni0->getPortConfig()->m_dualRingRouteFlag) {
        auto& preferred_ni = NIs.at(preferredNI).at(chnl_type).at(sub_chnl_id);
        auto& other_ni = NIs.at(NIs.size() - preferredNI).at(chnl_type).at(sub_chnl_id);

        if (preferred_ni->getCreditNum() <= ni0->getPortConfig()->m_dualRingLowCrd &&
            other_ni->getCreditNum() >= ni1->getPortConfig()->m_dualRingHighCrd)  //FIXME: TODO: ni0->getCreditNum() > ni1->getCreditNum()
        {
            niIndex = NIs.size() - preferredNI;
        }
    }

    if (ni0->getPortConfig()->m_dualRingRRFlag) {
        assert(shortLen.size() == 2);
        if (shortLen.at(0) == shortLen.at(1)) {
            niIndex = m_selectNiRRList.at(chnl_type).at(sub_chnl_id);
        }
        m_selectNiRRList.at(chnl_type).at(sub_chnl_id) = (niIndex + 1) % NIs.size();
    }

    auto& cur_ni = NIs.at(niIndex).at(chnl_type).at(sub_chnl_id);
    // after select the ni, set the correct route info
    uint32_t min_dist = (uint32_t)-1;
    const TRouter* tmp_router = m_FlitToCs->m_nocRouterInfo.m_pRoute;
    for (uint32_t j = 0; j < tmp_router->m_routerPath.size(); j++) {
        const TRouterNode* pNode = &(tmp_router->m_routerPath.at(j).at(routeLevel));
        if (cur_ni->m_pBelongCS->m_pBelongRing->m_id == pNode->m_ringId && cur_ni->m_pBelongCS->m_csId == pNode->m_csId && cur_ni->m_port == pNode->m_port) {
            if (tmp_router->m_priDist.at(j) < min_dist) {
                m_FlitToCs->m_nocRouterInfo.m_routeSelect = j;
                min_dist = tmp_router->m_priDist.at(j);
            }
        }
    }
    return niIndex;
}
//=======================================================================================================================
void TBridge::preXfer() {
    uint32_t defaultPortID = 0;
    for (uint32_t chn_id = 0; chn_id < CHANNEL_NUM; chn_id++) {
        EChannelType chn_type = (EChannelType)chn_id;
        for (uint32_t sub = 0; sub < sub_channl_cnt.at(chn_id); sub++) {
            auto& flit = m_flitToCs.at(chn_id).at(sub);
            if (!flit) continue;

            // srcfc_pcb: leave the read in the slot and send nothing else (no credit consumed) when the
            // window/pool/gate refuses it this cycle.
            if (chn_type == Req_CHANNEL && !pcb_admit_req(flit)) continue;

            uint32_t niIndex = pick_NI_to_insert(flit, chn_type, sub);
            flit->inject_time = m_belongRingCycle_xfer;

            auto& cur_ni = NIs.at(niIndex).at(chn_id).at(sub);
            cur_ni->pushFlitToIn(flit);  //It is guaranteed that this flit will be inserted successful
            //Note: once  pushed into the NI input buffer,  the credit is reduced inside NI
            //at this time, we also reduce the credits_sent here, so we can keep credits_sent == credit
            //Once credit in NI is increased again, we know we can send a new credit by comparing credits_sent < credit
            assert(m_credits_sent.at(chn_id).at(sub) > 0);
            m_credits_sent.at(chn_id).at(sub)--;

            ESL_LOG_DEBUGI(m_debugLogger, "Time: {:d} {:s} send to ni chn={:s}, sub={:d}, flit: {}", m_belongRingCycle_xfer, m_moduleName, CHANNEL_INDEX_NAME[chn_id], sub, *flit);
            flit = nullptr;
        }
    }
    updateCredit();

    while (m_ringTime_prexfer < m_ringTime_work) {
        m_belongRingCycle_xfer++;
        m_ringTime_prexfer += m_pSocCfg->m_nocClkPeriod;
        if (m_belongRingCycle_xfer % m_freqDivision == 0) {
            getFlitFromNI();
        }
    }
}
//=======================================================================================================================
void TBridge::getFlitFromNI() {
    for (uint32_t chn_id = 0; chn_id < CHANNEL_NUM; chn_id++) {
        for (uint32_t sub = 0; sub < sub_channl_cnt.at(chn_id); sub++) {
            for (uint32_t ni_id = 0; ni_id < NIs.size(); ni_id++) {
                auto& cur_ni = NIs.at(ni_id).at(chn_id).at(sub);
                if (!cur_ni) continue;

                auto& buf = m_flitToDevice.at(chn_id).at(sub).at(ni_id);
                if (buf.full()) continue;

                NetworkFlit* curFlit = cur_ni->getFlitFromOut();
                if (curFlit != nullptr) {
                    switch (chn_id) {
                        case Req_CHANNEL:
                            curFlit->Reqflit->flit_router = curFlit->m_nocRouterInfo;
                            break;
                        case Rsp_CHANNEL:
                            curFlit->Rspflit->flit_router = curFlit->m_nocRouterInfo;
                            break;
                        case Snp_CHANNEL:
                            curFlit->Snpflit->flit_router = curFlit->m_nocRouterInfo;
                            break;
                        case Dat_CHANNEL:
                            curFlit->Datflit->flit_router = curFlit->m_nocRouterInfo;
                            break;
                        default:
                            assert(0);
                    }
                    ESL_LOG_DEBUGI(m_debugLogger, "Time: {:d} {:s} receive from ni chn={:s}, sub={:d}, flit: {}", m_belongRingCycle_xfer, m_moduleName, CHANNEL_INDEX_NAME[chn_id], sub,
                                   *curFlit);

                    buf.push_back(curFlit);
                }
            }
        }
    }
}
//=======================================================================================================================
void TBridge::initializeRoutingInfo(EChannelType chn_type, uint32_t sub, NetworkFlit* newFlit) {
    uint32_t* p_flit_tgtid = nullptr;
    uint32_t* p_flit_srcid = nullptr;
    uint32_t* p_flit_paid = nullptr;
    uint64_t* p_flit_addr = nullptr;
    totem_v2_chi_ring::TNoCRouterInf* p_route;

    switch (chn_type) {
        case Req_CHANNEL: {
            p_route = &newFlit->Reqflit->flit_router;
            p_flit_srcid = &newFlit->Reqflit->flit_srcid;
            p_flit_tgtid = &newFlit->Reqflit->flit_tgtid;
            p_flit_paid = &newFlit->Reqflit->flit_paid;
            p_flit_addr = &newFlit->Reqflit->flit_addr;
            break;
        }
        case Rsp_CHANNEL: {
            p_route = &newFlit->Rspflit->flit_router;
            p_flit_srcid = &newFlit->Rspflit->flit_srcid;
            p_flit_tgtid = &newFlit->Rspflit->flit_tgtid;
            p_flit_paid = &newFlit->Rspflit->flit_paid;
            break;
        }
        case Snp_CHANNEL: {
            p_route = &newFlit->Snpflit->flit_router;
            p_flit_srcid = &newFlit->Snpflit->flit_srcid;
            p_flit_tgtid = &newFlit->Snpflit->flit_tgtid;
            p_flit_paid = &newFlit->Snpflit->flit_paid;
            p_flit_addr = &newFlit->Snpflit->flit_addr;
            break;
        }
        case Dat_CHANNEL: {
            p_route = &newFlit->Datflit->flit_router;
            p_flit_srcid = &newFlit->Datflit->flit_srcid;
            p_flit_tgtid = &newFlit->Datflit->flit_tgtid;
            p_flit_paid = &newFlit->Datflit->flit_paid;
            break;
        }
        default:
            assert(0);
    }
    uint32_t& flit_tgtid = *p_flit_tgtid;
    uint32_t& flit_srcid = *p_flit_srcid;
    uint32_t& flit_paid = *p_flit_paid;
    uint64_t& flit_addr = *p_flit_addr;
    totem_v2_chi_ring::TNoCRouterInf& route = *p_route;

    auto& routeMap = m_pRouterMap->at(chn_type);

    if (route.m_pRoute == nullptr) {
        //received from device, and there is no routing information
        assert(routeMap.find(m_portId) != routeMap.end() && "don't find the srcPort in Router");

        bool realTgtOnTheSameDie = true;
        uint32_t tgtIDOnThisDie = -1;
        uint32_t src_port = m_portId;
        uint32_t tgt_port = flit_tgtid;
        bool need_detour = false;

        if (m_pSocCfg != nullptr && !m_pSocCfg->isLocalDie(flit_tgtid)) {
            //m_pSocCfg is null in UT case, and there is no cross die flit
            realTgtOnTheSameDie = false;
            //it is a cross-die flit, we need find the tgtID on this DIE(not necessry on this ring) to jump to next DIE
            //Notice the SoC is only this DIE who has no informantion about other die/soc!

            bool is_dmt = chn_type == Dat_CHANNEL && newFlit->Datflit->ctrl.m_isDmtBroadcast;

            tgtIDOnThisDie = m_pSocCfg->m_pDaw->getPaPort(m_portId, flit_tgtid, flit_paid, flit_srcid, is_dmt, m_wrrCounter.at(chn_type).at(sub));

            if (m_pSocCfg->m_pDaw->isChannelDetourEn(chn_type) && m_top->devTypeByPort(tgtIDOnThisDie) == chi_interface::SLLC_D2D) {
                // Vring detour forward
                // 用portid找到sllcidx和partition
                uint32_t sllc_idx = m_pSocCfg->m_pDaw->getSllcPortIdx(tgtIDOnThisDie);
                uint32_t src_partition_id = m_pSocCfg->m_pDaw->getPartitionIdFromPortId(src_port, true);
                uint32_t d2d_partition_id = m_pSocCfg->m_pDaw->getPartitionIdFromPortId(tgtIDOnThisDie, true);
                // 分流与sllc的port无任何关系，取决于走到sllc的Vring上时处于哪个partition，
                // 目的是在跨D2D的Vring（即分流的目标Vring）上走非瓶颈的partition，
                // 任意两条Vring的partition关系有两种：等价、镜像，
                // 判断分流源头Vring和分流目标Vring，根据相对关系则选择源头一组partition分流
                if (m_pSocCfg->m_pDaw->isD2DSllcNeedDetour(sllc_idx, true) && m_pSocCfg->m_pDaw->isPartitionNeedDetour(src_partition_id, d2d_partition_id)) {
                    // 用daw函数判断是否需要绕路
                    if (m_top->devTypeByPort(tgt_port) == chi_interface::HA) {
                        if (m_top->devTypeByPort(src_port) == chi_interface::HA && (m_detourHa2HAArbitor.at(chn_type).at(sub).getNext() == 1)) {
                            // 无论Vgroup，只看概率
                            need_detour = true;
                        }
                        else if (m_top->devTypeByPort(src_port) == chi_interface::T_3DIO) {
                            // source与target要在同一Vgroup，用srcid判断，不用3DIO port id
                            if (m_pSocCfg->m_pDaw->isSameVgroup(flit_srcid, tgt_port)) {
                                if (m_detour3dioArbitor.at(chn_type).at(sub).getNext() == 1) {
                                    need_detour = true;
                                }
                            }
                        }
                    }
                    else if (m_top->devTypeByPort(src_port) == chi_interface::HA && m_pSocCfg->m_pDaw->isTopDiePort(tgt_port)) {
                        if (is_dmt) {
                            // local HA与target要在同一Vgroup
                            uint32_t local_ha_port = m_pSocCfg->m_pDaw->m_hhaHomeRemoteMap.at(src_port);
                            if (m_pSocCfg->m_pDaw->isSameVgroup(local_ha_port, tgt_port) && (m_detourHa2TopArbitor.at(chn_type).at(sub).getNext() == 1)) {
                                need_detour = true;
                            }
                        }
                        else {
                            // source与target要在同一Vgroup
                            if (m_pSocCfg->m_pDaw->isSameVgroup(src_port, tgt_port) && (m_detourHa2TopArbitor.at(chn_type).at(sub).getNext() == 1)) {
                                need_detour = true;
                            }
                        }
                    }
                }
                // 如果需要绕路，直接修改tgtIDOnThisDie
                if (need_detour) {
                    uint32_t detour_sllc_idx = m_pSocCfg->m_pDaw->getD2DSllcDetourIdx(sllc_idx);
                    tgtIDOnThisDie = m_pSocCfg->m_pDaw->catChipDiePortId(m_pSocCfg->m_pDaw->m_sllcPortList.at(detour_sllc_idx).at(0)); 
                    if (newFlit->Reqflit)      newFlit->Reqflit->m_isVringDetour = true;
                    else if (newFlit->Rspflit) newFlit->Rspflit->m_isVringDetour = true;
                    else if (newFlit->Snpflit) newFlit->Snpflit->m_isVringDetour = true;
                    else if (newFlit->Datflit) newFlit->Datflit->m_isVringDetour = true;
                    ESL_LOG_DEBUGI(m_debugLogger, "Time: {:d} {:s} flit detour old_sllc_idx={:d}, new_sllc_idx={:d}, tgt_port={:#x}",
                        m_belongRingCycle_work, m_moduleName, sllc_idx, detour_sllc_idx, tgt_port);
                }
            }
        }
        else {  //in the same soc/die
            tgtIDOnThisDie = flit_tgtid;
        }

        if (m_pSocCfg->m_pDaw->isChannelDetourEn(chn_type) && m_top->devTypeByPort(src_port) == chi_interface::SLLC_D2D) {
            // Vring detour backward
            if (newFlit->Reqflit) {
                need_detour = newFlit->Reqflit->m_isVringDetour;
            }
            else if (newFlit->Rspflit) {
                need_detour = newFlit->Rspflit->m_isVringDetour;
            }
            else if (newFlit->Snpflit) {
                need_detour = newFlit->Snpflit->m_isVringDetour;
            }
            else if (newFlit->Datflit) {
                need_detour = newFlit->Datflit->m_isVringDetour;
            }
            if (need_detour && m_top->devTypeByPort(tgt_port) == chi_interface::AIC) {
                // if the target is AIC, select the 3DIO on the adjacent Vring based on current tgtIDOnThisDie
                uint32_t old_tgt_on_this_die = tgtIDOnThisDie;
                tgtIDOnThisDie = m_pSocCfg->m_pDaw->getVringDetour3DioPortId(tgtIDOnThisDie);
                ESL_LOG_DEBUGI(m_debugLogger, "Time: {:d} {:s} flit to aic detour back, old_tgt={:#x}, new_tgt={:#x}",
                    m_belongRingCycle_work, m_moduleName, old_tgt_on_this_die, tgtIDOnThisDie); 
            }
        }

        newFlit->m_nocRouterInfo.m_localDiePortId = tgtIDOnThisDie;  //at this moment, we only consider one possible destination
        unordered_map<uint32_t, TRouter>::const_iterator iter = routeMap.at(m_portId).find(tgtIDOnThisDie);
        assert(iter != routeMap.at(m_portId).end() && "don't find the dstPort in Router");
        const TRouter* pRouter = &(routeMap.at(m_portId).at(tgtIDOnThisDie));
        assert(pRouter->m_isCanArrived);
        newFlit->m_nocRouterInfo.m_pRoute = pRouter;
        //multicast and dmt processing, we only consider it when it is on the final real tgt soc
        //otherwise, it is just a normal flit
        if (Dat_CHANNEL == chn_type && newFlit->Datflit->ctrl.m_isDmtBroadcast) {
            realTgtOnTheSameDie = realTgtOnTheSameDie || m_pSocCfg->isLocalDie(newFlit->Datflit->ctrl.m_otherTgtId);
        }

        if (Dat_CHANNEL == chn_type && realTgtOnTheSameDie) {
            //FIXME: we should activate this only when one of the dest ring is arrived
            CHIDatInfo* pChiDat = newFlit->Datflit;
            //dmt is activated here
            newFlit->m_isDmtBroadCast = pChiDat->ctrl.m_isDmtBroadcast;
            newFlit->m_otherTgtId = pChiDat->ctrl.m_otherTgtId;
            newFlit->m_otherTxnId = pChiDat->ctrl.m_otherTxnId;
            if (newFlit->m_isDmtBroadCast) {
                if (!m_pSocCfg->isLocalDie(newFlit->m_otherTgtId)) {
                    newFlit->m_otherTgtIdOnThisDie = m_pSocCfg->m_pDaw->getPaPort(m_portId, newFlit->m_otherTgtId, flit_paid, flit_srcid, true, m_wrrCounter.at(chn_type).at(sub));
                } else {
                    newFlit->m_otherTgtIdOnThisDie = newFlit->m_otherTgtId;
                }
            }
            //multicast is activated here
            newFlit->m_isMultiCast = pChiDat->ctrl.m_isCoalesceSucc;
            if (pChiDat->ctrl.m_isCoalesceSucc) {
                newFlit->m_multiCastGrpNum = pChiDat->ctrl.m_broadcastGrpNum;
                newFlit->m_pCoreMultiTgt = &(pChiDat->ctrl.m_broadcastTgtList);
                newFlit->m_pCoreMultiTxnId = &(pChiDat->ctrl.m_broadcastTxnList);
                newFlit->m_pCoreMultiTimestamp = &(pChiDat->ctrl.m_broadcastTimestampList);
            }
        }

        if (need_detour && newFlit->m_nocRouterInfo.m_pRoute->m_vringDetourIdx != UINT32_MAX) {
            newFlit->m_nocRouterInfo.m_routeSelect = newFlit->m_nocRouterInfo.m_pRoute->m_vringDetourIdx;
        } else {
            newFlit->m_nocRouterInfo.m_routeSelect = newFlit->m_nocRouterInfo.m_pRoute->m_selectId;
        }
    }
    newFlit->m_nocRouterInfo.m_tgtPortId = flit_tgtid;
}
//=======================================================================================================================
void TBridge::storeFlitFromOutside() {
    NetworkFlit* newFlit;
    uint32_t default_chi_port = 0;

    for (uint32_t chn_id = 0; chn_id < sub_channl_cnt.size(); chn_id++) {
        EChannelType chn_type = (EChannelType)chn_id;
        for (uint32_t sub = 0; sub < sub_channl_cnt.at(chn_id); sub++) {
            // srcfc_pcb: a gated REQ is still sitting in the single slot; reading another flit would
            // overwrite (and lose) it. Leave it in the device port instead.
            if (pcb_req_blocked(chn_id, sub)) continue;
            if (chi_check_flit(chn_type, default_chi_port, sub)) {
                switch (chn_id) {
                    case Req_CHANNEL: {
                        CHIReqInfo* pChiFlit = new CHIReqInfo();
                        assert(chi_get_flit(chn_type, pChiFlit, default_chi_port, sub));
                        newFlit = new NetworkFlit(pChiFlit);
                        break;
                    }
                    case Rsp_CHANNEL: {
                        CHIRspInfo* pChiFlit = new CHIRspInfo();
                        assert(chi_get_flit(chn_type, pChiFlit, default_chi_port, sub));
                        newFlit = new NetworkFlit(pChiFlit);
                        break;
                    }
                    case Snp_CHANNEL: {
                        CHISnpInfo* pChiFlit = new CHISnpInfo();
                        assert(chi_get_flit(chn_type, pChiFlit, default_chi_port, sub));
                        newFlit = new NetworkFlit(pChiFlit);
                        break;
                    }
                    case Dat_CHANNEL: {
                        CHIDatInfo* pChiFlit = new CHIDatInfo();
                        assert(chi_get_flit(chn_type, pChiFlit, default_chi_port, sub));
                        // srcfc_pcb: read DAT leaving the 3DIO for the top ring. Countdown runs before
                        // the ring accepts it, so the level stamped here still includes this beat.
                        if (m_pcbRole == PcbRole::Dio) {
                            pChiFlit->flit_cbusy = m_pcbDio.level(m_pcbParams);
                            pChiFlit->flit_cbusy_src = srcfc_pcb::kCbusySrcDio;
                            m_pcbDio.on_read_dat();
                        }
                        newFlit = new NetworkFlit(pChiFlit);
                        break;
                    }
                    default:
                        assert(0);
                }

                newFlit->inject_time = m_belongRingCycle_work;
                newFlit->injectTimeFromDevice = m_belongRingCycle_work;

                initializeRoutingInfo(chn_type, sub, newFlit);
                m_flitToCs.at(chn_id).at(sub) = newFlit;  //It is guaranteed that this flit will be inserted successful

                ESL_LOG_DEBUGI(m_debugLogger, "Time: {:d} {:s} receive from device chn={:s}, sub={:d}, flit: {}", m_belongRingCycle_work, m_moduleName, CHANNEL_INDEX_NAME[chn_id], sub, *newFlit);
            }
        }
    }
}
//=======================================================================================================================
void TBridge::sendFlitOutFromNI() {
    uint32_t default_portID = 0;
    for (uint32_t chn_id = 0; chn_id < CHANNEL_NUM; chn_id++) {
        EChannelType chn_type = (EChannelType)chn_id;
        for (uint32_t sub = 0; sub < sub_channl_cnt.at(chn_id); sub++) {
            if (!oneToTwoBridge) {
                //swap state update
                auto& cur_ni = NIs.at(defaultCSNIID).at(chn_id).at(sub);
                if (!cur_ni) continue;
            }

            uint32_t start = m_sendToDeviceRRPtr.at(chn_id).at(sub);
            for (uint32_t i = 0; i < NIs.size(); i++) {
                uint32_t ni_id = (start + i) % NIs.size();
                auto& buf = m_flitToDevice.at(chn_id).at(sub).at(ni_id);
                if (buf.empty()) continue;

                NetworkFlit* cur_flit = buf.front();
                assert(cur_flit);

                if (!chi_exist_credit(chn_type, default_portID, sub)) {
                    // TODO: need pmu
                    ESL_LOG_DEBUGI(m_debugLogger, "Time: {:d} {:s} tx no credit chn={:s} sub={:d}", m_belongRingCycle_work, m_moduleName, CHANNEL_INDEX_NAME[chn_id], sub);
                    break;
                }

                uint32_t crd_num = chi_peek_credit(chn_type, default_portID, sub);
                ESL_LOG_DEBUGI(m_debugLogger, "Time: {:d} {:s} send to device chn={:s}, sub={:d}, crd_num={:d}, flit: {}", m_belongRingCycle_work, m_moduleName, CHANNEL_INDEX_NAME[chn_id], sub, crd_num,
                               *cur_flit);

                switch (chn_id) {
                    case Req_CHANNEL: {
                        // srcfc_pcb: a read REQ is going down the 3DIO link, so that much read data
                        // is now owed. flit_paid is a 64 B beat count only when it looks like one.
                        if (m_pcbRole == PcbRole::Dio && cur_flit->Reqflit->flit_opcode == 0) {
                            uint32_t beats = cur_flit->Reqflit->flit_paid;
                            if (beats == 0 || beats > 64) beats = m_pcbParams.read_beats;
                            m_pcbDio.on_read_req(m_pcbParams, beats);
                        }
                        chi_send_req(*(cur_flit->Reqflit), default_portID, sub);
                        delete_req_flit(cur_flit->Reqflit);
                        break;
                    }
                    case Rsp_CHANNEL: {
                        chi_send_rsp(*(cur_flit->Rspflit), default_portID, sub);
                        delete_rsp_flit(cur_flit->Rspflit);
                        break;
                    }
                    case Snp_CHANNEL: {
                        chi_send_snp(*(cur_flit->Snpflit), default_portID, sub);
                        delete_snp_flit(cur_flit->Snpflit);
                        break;
                    }
                    case Dat_CHANNEL: {
                        // srcfc_pcb: read DAT arriving at the AIC. The level is latched at the end of
                        // the cycle; the txn's slot is released on its last beat, before the decrement.
                        if (m_pcbRole == PcbRole::Aic) {
                            auto it = m_pcbTxn.find(cur_flit->Datflit->flit_txnid);
                            if (it != m_pcbTxn.end()) {
                                const uint32_t link = it->second.link;
                                m_pcbCore.on_read_beat(link, cur_flit->Datflit->flit_cbusy);
                                if (it->second.beats_left) --it->second.beats_left;
                                if (it->second.beats_left == 0) {
                                    m_pcbCore.on_release(link, m_pcbInflight[link]);
                                    if (m_pcbInflight[link]) --m_pcbInflight[link];
                                    ++m_pcbBeatsReleased;
                                    m_pcbTxn.erase(it);
                                }
                            }
                        }
                        chi_send_dat(*(cur_flit->Datflit), default_portID, sub);
                        delete_dat_flit(cur_flit->Datflit);
                        break;
                    }
                    default:
                        assert(0);
                }

                delete_network_flit(cur_flit);

                buf.pop_front();
                m_sendToDeviceRRPtr.at(chn_id).at(sub) = (ni_id + 1) % NIs.size();
                break;
            }
        }
    }
}
//=======================================================================================================================
void TBridge::setNi(vector<vector<TNetworkInterface*>> _NIs0, vector<vector<TNetworkInterface*>> _NIs1) {
    oneToTwoBridge = true;
    vector<vector<vector<TNetworkInterface*>>> temp_NIs;
    temp_NIs.resize(2);
    temp_NIs.at(0) = _NIs0;
    temp_NIs.at(1) = _NIs1;
    setNi(temp_NIs);
}
//=======================================================================================================================
void TBridge::setNi(vector<vector<TNetworkInterface*>> _NIs) {
    oneToTwoBridge = false;
    vector<vector<vector<TNetworkInterface*>>> temp_NIs;
    temp_NIs.resize(1);
    temp_NIs.at(0) = _NIs;
    setNi(temp_NIs);
}
//=======================================================================================================================
void TBridge::setNi(vector<vector<vector<TNetworkInterface*>>> _NIs) {
    NIs = _NIs;
    assert(NIs.size() == 1 || NIs.size() == 2);
    assert(NIs.at(0).size() == CHANNEL_NUM);

    m_flitToDevice.clear();
    m_flitToDevice.resize(CHANNEL_NUM);
    for (uint32_t chn_id = 0; chn_id < CHANNEL_NUM; chn_id++) {
        m_flitToDevice.at(chn_id).resize(sub_channl_cnt.at(chn_id));
        uint32_t bufSize = m_portCfg[chn_id]->m_NI2DeviceBufSize;
        for (uint32_t sub = 0; sub < sub_channl_cnt.at(chn_id); sub++) {
            m_flitToDevice.at(chn_id).at(sub).resize(NIs.size());
            for (uint32_t ni_id = 0; ni_id < NIs.size(); ni_id++) {
                m_flitToDevice.at(chn_id).at(sub).at(ni_id).set_capacity(bufSize);
                auto& cur_ni = NIs.at(ni_id).at(chn_id).at(sub);
                if (!cur_ni) continue;
                cur_ni->m_pConnectBridge = this;
            }
        }
    }

    m_sendToDeviceRRPtr.clear();
    m_sendToDeviceRRPtr.resize(CHANNEL_NUM);
    for (uint32_t chn_id = 0; chn_id < CHANNEL_NUM; chn_id++) {
        m_sendToDeviceRRPtr.at(chn_id).resize(sub_channl_cnt.at(chn_id), 0);
    }
}
//=======================================================================================================================
void TBridge::updateCredit() {
    for (uint32_t chn_id = 0; chn_id < CHANNEL_NUM; chn_id++) {
        for (uint32_t sub = 0; sub < sub_channl_cnt.at(chn_id); sub++) {
            uint32_t mixCredit = 0xffff;
            for (uint32_t i = 0; i < NIs.size(); i++) {
                auto& cur_ni = NIs.at(i).at(chn_id).at(sub);
                if (!cur_ni) continue;
                mixCredit = min(mixCredit, cur_ni->getCreditNum());
            }
            m_credits.at(chn_id).at(sub) = mixCredit;
        }
    }
}
//=======================================================================================================================
void TBridge::setRouter(const vector<std::unordered_map<uint32_t, std::unordered_map<uint32_t, TRouter>>>* pRouterMap) {
    assert(pRouterMap != nullptr);
    m_pRouterMap = pRouterMap;
}
//=======================================================================================================================
void TBridge::xfer_phase() {
    for (uint32_t chn_id = 0; chn_id < CHANNEL_NUM; chn_id++) {
        EChannelType chn_type = (EChannelType)chn_id;
        for (uint32_t sub = 0; sub < sub_channl_cnt.at(chn_id); sub++) {
            uint32_t crd_num = chi_peek_credit(chn_type, 0, sub);
            m_credits_rcvd.at(chn_id).at(sub) = crd_num;
        }
    }
}
//=======================================================================================================================
void TBridge::sendCredit() {
    uint32_t defaultPortID = 0;
    for (uint32_t chn_id = 0; chn_id < CHANNEL_NUM; chn_id++) {
        EChannelType chn_type = (EChannelType)chn_id;
        for (uint32_t sub = 0; sub < sub_channl_cnt.at(chn_id); sub++) {
            if (m_credits_sent.at(chn_id).at(sub) < m_credits.at(chn_id).at(sub)) {
                chi_send_credit(chn_type, defaultPortID, sub);
                m_credits_sent.at(chn_id).at(sub)++;
            }
        }
    }
}
//=====================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================

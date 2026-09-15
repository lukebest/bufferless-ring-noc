/* $$$!!Warning: Huawei key information asset. No spread without permission.$$$ */
/* CODEMARK:RKeR1B8WMAfemkt1tTDGp4eOEddgxKn4NOPmdw0w+6Q3n1pxgDEX+kGBiRV20e1NKuLwOh60qWwx
7DOUvTqsDvrq/dE8ffW/PWwRCL3YmtlMyfxpAUih8AM/wLP033RA1IpTc25Ez5kBG4blUNBIrpC7
7EVMlh5UuysAQO4V7rvlBloo1nKXHiirVqsytCRI4VItwyJS/YGlrUhoHE3JEhck1G5ToaKlp1h0
p4mTJF3FQQbt4oM53cT4anZwtZJ21fXjgBnC2qiYsZ9YA2O3HDemOunwIZQ5DsR6dgr4epJtb8NH
g3UCvrApttXGyYkc# */
/* $$$!!Warning: Deleting or modifying the preceding information is prohibited.$$$ */
//=======================================================================================================================
/*
 * TNetworkInterface.cpp
 *
 *  Author	  : huangsibo
 *  Created on: Sep 18, 2020
 */
//=======================================================================================================================
#include "TNetworkInterface.h"

#include "FlowControlUnit.h"
#include "TCrossStation.h"
#include "TCsConfig.h"
#include "TCsHighWay.h"
#include "TDaw.h++"
#include "TMultiRing.h"
#include "TNetwork.h"
#include "TPortConfig.h"
#include "TReserveState.h"
#include "TRing.h"
#include "TRingConfig.h"
#include "chi_ring_common.h"
#include "common.h"

//=======================================================================================================================
namespace totem_v2_chi_ring {
//=======================================================================================================================
TNetworkInterface::TNetworkInterface(std::string moduleName, TCrossStation *csTop, EChannelType channel, uint32_t subChannel, uint32_t port, std::string portCfgPath)
    : TNetworkInterfaceBase(moduleName, csTop, channel, subChannel, port, portCfgPath) {
    m_nocDeviceType = chi_interface::NORMAL;

    m_totalDelay = 0;
    m_totalFlitCnt = 0;

    m_directrionRR = CC_DIRECTION;

    m_ha_special_routing_rr_dir = 0;
    m_sllc_special_routing_rr_dir = 0;

    m_ratioRoutingArbitor.resize(m_portConfig->m_ratioRoutingEntries.size());
    for (uint32_t i = 0; i < m_portConfig->m_ratioRoutingEntries.size(); i++) {
        const auto& e = m_portConfig->m_ratioRoutingEntries.at(i);
        uint32_t total = e.m_ratioOptimal + e.m_ratioReverse;
        std::string seedStr = m_moduleName + "_ratioRouting" + std::to_string(i);
        uint32_t seedVal = std::hash<std::string>{}(seedStr);
        if (total == 0) {
            m_ratioRoutingArbitor.at(i).init(2, {1u, 0u}, seedVal);
        } else {
            m_ratioRoutingArbitor.at(i).init(2, {e.m_ratioOptimal, e.m_ratioReverse}, seedVal);
        }
    }

    setFlowCtrlConfig();

    initBufList();
}
//=======================================================================================================================
TNetworkInterface::~TNetworkInterface() {
    delete m_pOutputReserve;
    m_pOutputReserve = nullptr;
    if (m_portConfig) {
        delete m_portConfig;
        m_portConfig = nullptr;
    }
}
//=======================================================================================================================
void TNetworkInterface::pre_work() {
    inputBufferFlow();

    m_lastMergeInCnt = m_mergeInCnt;
    m_lastMergeOutCnt = m_mergeOutCnt;
    m_mergeInCnt = 0;
    m_mergeOutCnt = 0;
}
//=======================================================================================================================
void TNetworkInterface::work() {
    for (int i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
        m_successIntowayNum.at(i) = 0;
    }

    updateSwapState();
    updateInputCredit();
    tryClearEtag();

    if (m_portConfig->m_ubDynRouting) {
        if (m_inputStatusQueue.full() && m_inputStatusQueue.front() == false) {
            m_inputStatusFailCnt--;
        }
    }
    if (isInjectFailed(CC_DIRECTION) || isInjectFailed(CW_DIRECTION)) {
        m_inputStallCycle++;
        if (m_portConfig->m_ubDynRouting) {
            m_inputStatusQueue.push_back(false);
            m_inputStatusFailCnt++;
        }
    } else {
        m_inputStallCycle = 0;
        if (m_portConfig->m_ubDynRouting) {
            m_inputStatusQueue.push_back(true);
        }
    }

    for (int i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
        m_totalInputBufOccu[i] += m_currInputBufOccu[i];
        m_windowMaxInputBufOccu[i] = std::max(m_currInputBufOccu[i], m_windowMaxInputBufOccu[i]);
        m_alltimeMaxInputBufOccu[i] = std::max(m_currInputBufOccu[i], m_alltimeMaxInputBufOccu[i]);
    }
    uint32_t in_buf_occu_sum = m_currInputBufOccu[CC_DIRECTION] + m_currInputBufOccu[CW_DIRECTION];
    m_windowMaxInputBufOccuSum = std::max(in_buf_occu_sum, m_windowMaxInputBufOccuSum);
    m_alltimeMaxInputBufOccuSum = std::max(in_buf_occu_sum, m_alltimeMaxInputBufOccuSum);

    m_totalOutputBufOccu += m_currOutputBufOccu;
    m_windowMaxOutputBufOccu = std::max(m_currOutputBufOccu, m_windowMaxOutputBufOccu);
    m_alltimeMaxOutputBufOccu = std::max(m_currOutputBufOccu, m_alltimeMaxOutputBufOccu);

    workFc();
    printInputBufStatus();
}
//=======================================================================================================================
void TNetworkInterface::xfer() {
    xferFc();
}
//=======================================================================================================================
void TNetworkInterface::initBufList() {
    initInputBuffer();

    m_outputBufList.clear();
    m_outputBufList.set_capacity(m_portConfig->m_outBufDepth);

    m_mergeInCnt = 0;
    m_lastMergeInCnt = 0;
    m_lastMergeOutCnt = 0;
    m_mergeOutCnt = 0;
    m_l1SwapCurrDirection = static_cast<HighwayDirection>(m_portConfig->m_l1SwapDirection);
}
// input function begin
//=======================================================================================================================
void TNetworkInterface::dmtFlitRoutingOptimization(NetworkFlit *flit) {
    if (!m_pBelongCS->m_pBelongRing->m_top->dmt_swap_tgt01_optimization) return;
    if (!flit->m_isDmtBroadCast) return;
    if (m_nocDeviceType != chi_interface::SLLC_D2D) return;

    uint32_t tgt0 = flit->m_nocRouterInfo.m_localDiePortId;  //AIC
    uint32_t tgt1 = flit->Datflit->ctrl.m_otherTgtId;        //HHA

    assert(m_pBelongCS->m_pCsConfig->m_pSocCfg->isLocalDie(tgt0));
    assert(m_pBelongCS->m_pCsConfig->m_pSocCfg->isLocalDie(tgt1));
    assert(m_pBelongCS->m_channel == Dat_CHANNEL);

    uint32_t cur_cs = m_pBelongCS->m_csId;
    uint32_t cur_ring = m_pBelongCS->m_pBelongRing->m_id;

    //FIXME:TODO: assign a portID to CS port
    vector<uint32_t> chiPortID = m_pBelongCS->m_pBelongRing->m_top->getPortIDByRingPort(m_pBelongCS->m_pBelongRing->m_id, m_pBelongCS->m_csId, m_port, m_pBelongCS->m_channel);
    uint32_t thisPortID = chiPortID.at(0);

    auto &routeMap = m_pBelongCS->m_pBelongRing->m_top->m_routerMap.at(Dat_CHANNEL);

    assert(routeMap.at(thisPortID).find(tgt0) != routeMap.at(thisPortID).end() && "don't find the dstPort in Router");
    const TRouter *pRouter0 = &(routeMap.at(thisPortID).at(tgt0));

    assert(routeMap.at(thisPortID).find(tgt1) != routeMap.at(thisPortID).end() && "don't find the dstPort in Router");
    const TRouter *pRouter1 = &(routeMap.at(thisPortID).at(tgt1));

    // TODO: 当前只有两个target都存在detour路径才会使用detour距离比较，否则都按照正常路径比较。
    // 复杂PG规格下，这个逻辑需要优化。
    bool opt_with_detour = flit->Datflit->m_isVringDetour && pRouter0->m_vringDetourIdx != UINT32_MAX && pRouter1->m_vringDetourIdx != UINT32_MAX;
    uint32_t len0 = 0;
    uint32_t len1 = 0;
    if (opt_with_detour) {
        // this is a Vring detour flit, and both target have detour path
        len0 = pRouter0->m_priDist.at(pRouter0->m_vringDetourIdx);
        len1 = pRouter1->m_priDist.at(pRouter1->m_vringDetourIdx);
    } else {
        uint32_t nextRing0 = pRouter0->m_routerPath.at(pRouter0->m_selectId).at(1).m_ringId;
        uint32_t nextCS0 = pRouter0->m_routerPath.at(pRouter0->m_selectId).at(1).m_csId;
        uint32_t nextRing1 = pRouter1->m_routerPath.at(pRouter1->m_selectId).at(1).m_ringId;
        uint32_t nextCS1 = pRouter1->m_routerPath.at(pRouter1->m_selectId).at(1).m_csId;

        assert(nextRing0 == nextRing1 && nextRing0 == cur_ring);

        len0 = m_pBelongCS->m_pBelongRing->m_pRingConfig->m_shortestLatencyList.at(cur_cs).at(nextCS0);
        len1 = m_pBelongCS->m_pBelongRing->m_pRingConfig->m_shortestLatencyList.at(cur_cs).at(nextCS1);
    }

    if (len0 > len1) {  // original target is further, we need swap
        ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s}  NI swap tgtid txnid. before: flit : {} . ", m_pBelongCS->m_currentTime, m_moduleName, *flit);

        std::swap(flit->Datflit->flit_tgtid, flit->Datflit->ctrl.m_otherTgtId);
        std::swap(flit->Datflit->flit_txnid, flit->Datflit->ctrl.m_otherTxnId);

        flit->m_otherTgtId = flit->Datflit->ctrl.m_otherTgtId;
        flit->m_otherTxnId = flit->Datflit->ctrl.m_otherTxnId;

        flit->m_otherTgtIdOnThisDie = tgt0;

        flit->m_nocRouterInfo.m_tgtPortId = flit->Datflit->flit_tgtid;
        flit->m_nocRouterInfo.m_localDiePortId = tgt1;
        flit->m_nocRouterInfo.m_pRoute = pRouter1;
        assert(pRouter1->m_isCanArrived);

        if (opt_with_detour) {
            flit->m_nocRouterInfo.m_routeSelect = flit->m_nocRouterInfo.m_pRoute->m_vringDetourIdx;
        } else {
            flit->m_nocRouterInfo.m_routeSelect = flit->m_nocRouterInfo.m_pRoute->m_selectId;
        }

        ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} get into NI . after swap flit : {} . ", m_pBelongCS->m_currentTime, m_moduleName, *flit);
    }
}
//=======================================================================================================================
bool TNetworkInterface::canSplit(NetworkFlit *flit) {
    if (!flit->m_isMultiCast) {
        return false;
    }

    TMultiRing *multiRing = m_pBelongCS->m_pBelongRing->m_top;
    bool needSplit = false;
    bool ccFlag = false;
    bool cwFlag = false;

    std::vector<uint32_t> coalesceDistList = m_pBelongCS->m_pBelongRing->getCoalesceDistList(flit->Datflit->flit_srcid);

    for (unsigned i = 0; i < flit->m_multiCastGrpNum; i++) {
        for (unsigned j = 0; j < flit->m_pCoreMultiTgt->at(i).size(); j++) {
            uint32_t tgtPortId = flit->m_pCoreMultiTgt->at(i).at(j);
            auto iter = multiRing->m_portIdToChiId.find(tgtPortId);
            assert(iter != multiRing->m_portIdToChiId.end());

            uint32_t ringId = m_pBelongCS->m_pBelongRing->m_id;
            uint32_t conNum = 12;
            uint32_t channelInfoSize = 3;
            uint32_t channelCsIdIndex = 1;

            bool findRing = false;
            uint32_t tgtCsId;
            for (uint32_t ring_index = 0; ring_index < iter->second.size() / conNum; ring_index++) {
                if (ringId == iter->second.at(ring_index * conNum)) {
                    findRing = true;
                    tgtCsId = iter->second.at(Dat_CHANNEL * channelInfoSize + channelCsIdIndex + conNum * ring_index);
                    break;
                }
            }
            assert(findRing);

            uint32_t direction = m_pBelongCS->calOutputDirection(tgtCsId);
            uint32_t dist_tmp = tgtCsId > m_pBelongCS->m_csId ? (tgtCsId - m_pBelongCS->m_csId) : (m_pBelongCS->m_csId - tgtCsId);
            uint32_t distance = std::min(dist_tmp, m_pBelongCS->m_pBelongRing->m_pRingConfig->m_nodeNum - dist_tmp);

            if (direction == CC_DIRECTION && distance < coalesceDistList.at(CC_DIRECTION)) {
                ccFlag = true;
            } else if (direction == CW_DIRECTION && distance < coalesceDistList.at(CW_DIRECTION)) {
                cwFlag = true;
            }

            if (ccFlag && cwFlag) {
                if (!needSplit) {
                    ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} pre split detect. flit : direction : {:d}.", m_pBelongCS->m_currentTime, *flit, flit->outport_id);
                }
                needSplit = true;
                break;
            }
        }
        if (needSplit) break;
    }
    return needSplit;
}
//=======================================================================================================================
NetworkFlit *TNetworkInterface::datFlitSplitProcess(NetworkFlit *flit) {
    if (!flit->m_isMultiCast) {
        return nullptr;
    }

    TMultiRing *multiRing = m_pBelongCS->m_pBelongRing->m_top;
    bool needSplit = false;

    std::vector<std::vector<uint32_t>> mainTgt;
    std::vector<std::vector<uint32_t>> mainTxn;
    std::vector<std::vector<TSmmuTimeStamp *>> mainStamp;
    mainTgt.resize(flit->m_multiCastGrpNum);
    mainTxn.resize(flit->m_multiCastGrpNum);
    mainStamp.resize(flit->m_multiCastGrpNum);
    uint32_t mainDirection = flit->outport_id;
    uint64_t mainTgtCsCopy = flit->m_tgtCs;

    NetworkFlit *splitFlit = nullptr;
    std::vector<std::vector<uint32_t>> newTgt;
    std::vector<std::vector<uint32_t>> newTxn;
    std::vector<std::vector<TSmmuTimeStamp *>> newStamp;
    newTgt.resize(flit->m_multiCastGrpNum);
    newTxn.resize(flit->m_multiCastGrpNum);
    newStamp.resize(flit->m_multiCastGrpNum);
    uint32_t splitFlitTgtid = uint32_t(-1);
    uint64_t splitTgtCs = 0;

    std::vector<uint32_t> coalesceDistList = m_pBelongCS->m_pBelongRing->getCoalesceDistList(flit->Datflit->flit_srcid);

    bool ccFlag = false;
    bool cwFlag = false;

    for (unsigned i = 0; i < flit->m_multiCastGrpNum; i++) {
        for (unsigned j = 0; j < flit->m_pCoreMultiTgt->at(i).size(); j++) {
            uint32_t tgtPortId = flit->m_pCoreMultiTgt->at(i).at(j);
            auto iter = multiRing->m_portIdToChiId.find(tgtPortId);
            assert(iter != multiRing->m_portIdToChiId.end());
            uint32_t ringId = m_pBelongCS->m_pBelongRing->m_id;
            uint32_t conNum = 12;
            uint32_t channelInfoSize = 3;
            uint32_t channelCsIdIndex = 1;
            //FIXME:TODO: conNum * ringId??
            //assuming 1 tgtPortID is for one CS
            //uint32_t tgtCsId = iter->second.at(Dat_CHANNEL * channelInfoSize + channelCsIdIndex);

            bool findRing = false;
            uint32_t tgtCsId;
            for (uint32_t ring_index = 0; ring_index < iter->second.size() / conNum; ring_index++) {
                if (ringId == iter->second.at(ring_index * conNum)) {
                    findRing = true;
                    tgtCsId = iter->second.at(Dat_CHANNEL * channelInfoSize + channelCsIdIndex + conNum * ring_index);
                    break;
                }
            }
            assert(findRing);
            //uint32_t tgtCsId = iter->second.at(Dat_CHANNEL * channelInfoSize + channelCsIdIndex + conNum * ringId);

            uint32_t direction = m_pBelongCS->calOutputDirection(tgtCsId);
            uint32_t dist_tmp = tgtCsId > m_pBelongCS->m_csId ? (tgtCsId - m_pBelongCS->m_csId) : (m_pBelongCS->m_csId - tgtCsId);
            uint32_t distance = std::min(dist_tmp, m_pBelongCS->m_pBelongRing->m_pRingConfig->m_nodeNum - dist_tmp);

            ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger,
                           "Time : {:d} {:s} split info. flit : {}. coalesceCsId : {:d}, tgtCsId : {:d}, "
                           "mainDirection : "
                           "{:d}, tgtCsDirection : {:d}, distance : {:d}, coalesceDistList : < {:d}, "
                           "{:d}>",
                           m_pBelongCS->m_currentTime, m_moduleName, *flit, m_pBelongCS->m_csId, tgtCsId, mainDirection, m_pBelongCS->calOutputDirection(tgtCsId), distance,
                           coalesceDistList.at(CC_DIRECTION), coalesceDistList.at(CW_DIRECTION));

            if (direction == CC_DIRECTION && distance < coalesceDistList.at(CC_DIRECTION)) {
                ccFlag = true;
            } else if (direction == CW_DIRECTION && distance < coalesceDistList.at(CW_DIRECTION)) {
                cwFlag = true;
            }

            if (ccFlag && cwFlag) {
                if (!needSplit) {
                    ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s}  get into NI before split. flit : {}. direction : {:d}.", m_pBelongCS->m_currentTime, m_moduleName,
                                   *flit, mainDirection);
                }
                needSplit = true;
            }

            if (mainDirection != m_pBelongCS->calOutputDirection(tgtCsId)) {
                // change to new
                splitFlitTgtid = tgtPortId;
                newTgt.at(i).push_back(flit->m_pCoreMultiTgt->at(i).at(j));
                newTxn.at(i).push_back(flit->m_pCoreMultiTxnId->at(i).at(j));
                newStamp.at(i).push_back(flit->m_pCoreMultiTimestamp->at(i).at(j));
                ClrBitValue(mainTgtCsCopy, tgtCsId);
                SetBitValue(splitTgtCs, tgtCsId);
            } else {
                // save in thisRing
                mainTgt.at(i).push_back(flit->m_pCoreMultiTgt->at(i).at(j));
                mainTxn.at(i).push_back(flit->m_pCoreMultiTxnId->at(i).at(j));
                mainStamp.at(i).push_back(flit->m_pCoreMultiTimestamp->at(i).at(j));
            }
        }
    }

    if (needSplit) {
        // update main flit
        flit->m_tgtCs = mainTgtCsCopy;
        *(flit->m_pCoreMultiTgt) = mainTgt;
        *(flit->m_pCoreMultiTxnId) = mainTxn;
        *(flit->m_pCoreMultiTimestamp) = mainStamp;
        flit->m_tgtAllCs = flit->m_tgtCs;  // FIXME: why do we need m_tgtAllCs

        // generate splited flit
        splitFlit = new NetworkFlit(flit->Datflit);
        splitFlit->injectTimeFromDevice = flit->injectTimeFromDevice;
        splitFlit->flitID = m_pBelongCS->m_pBelongRing->getFlitId();
        *splitFlit = *flit;  // use originial flit's info for most part

        // update dataflit
        CHIDatInfo *pChiDat = new CHIDatInfo(*(flit->Datflit));
        pChiDat->flit_tgtid = splitFlitTgtid;
        splitFlit->Datflit = pChiDat;
        splitFlit->m_pCoreMultiTgt = &(splitFlit->Datflit->ctrl.m_broadcastTgtList);
        splitFlit->m_pCoreMultiTxnId = &(splitFlit->Datflit->ctrl.m_broadcastTxnList);
        splitFlit->m_pCoreMultiTimestamp = &(splitFlit->Datflit->ctrl.m_broadcastTimestampList);

        // update other information
        splitFlit->flitID = flit->flitID;
        splitFlit->changeRingCanUseFlagList = flit->changeRingCanUseFlagList;

        splitFlit->m_tgtCs = splitTgtCs;
        splitFlit->m_tgtAllCs = splitTgtCs;
        splitFlit->outport_id = mainDirection == CC_DIRECTION ? CW_DIRECTION : CC_DIRECTION;

        auto iter_findSrcid = multiRing->m_routerMap.at(Dat_CHANNEL).find(flit->Datflit->flit_srcid);
        assert(iter_findSrcid != multiRing->m_routerMap.at(Dat_CHANNEL).end() && "don't find srcport in router.");
        auto iter_findTgtid = iter_findSrcid->second.find(splitFlitTgtid);
        assert(iter_findTgtid != iter_findSrcid->second.end() && "don't find tgtport in router.");
        const TRouter *pRouter = &(iter_findTgtid->second);
        splitFlit->m_nocRouterInfo.m_pRoute = pRouter;
        splitFlit->m_nocRouterInfo.m_localDiePortId = splitFlitTgtid;
        splitFlit->m_nocRouterInfo.m_tgtPortId = splitFlitTgtid;
        splitFlit->m_nocRouterInfo.m_routerLevel = flit->m_nocRouterInfo.m_routerLevel;
        *(splitFlit->m_pCoreMultiTgt) = newTgt;
        *(splitFlit->m_pCoreMultiTxnId) = newTxn;
        *(splitFlit->m_pCoreMultiTimestamp) = newStamp;

        m_multicastSplitCnt++;
    }

    ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} get into NI after split main flit. flit : {}.", m_pBelongCS->m_currentTime, m_moduleName, *flit);

    if (needSplit) {
        ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} get into NI after split splited flit. flit : {}.", m_pBelongCS->m_currentTime, m_moduleName, *splitFlit);
    }
    return splitFlit;
}
//=======================================================================================================================
void TNetworkInterface::pushFlitToIn(NetworkFlit *flit) {
    if (flit->flitID == uint64_t(-1)) {
        flit->flitID = m_pBelongCS->m_pBelongRing->getFlitId();
    }
    flit->m_eBlockCycle = 0;

    dmtFlitRoutingOptimization(flit);

    TNoCRouterInf &r_info = flit->m_nocRouterInfo;

    if (m_portConfig->m_adaptRouteFlag || r_info.m_onceSecSwapFlag) {
        r_info.m_secSwapFlag = false;
        uint32_t tgtId = r_info.m_localDiePortId;
        if (flit->m_isMultiCast) {
            m_pBelongCS->m_pBelongRing->m_top->getThisRingTgtForMultiCast(m_channel, m_pBelongCS->m_pBelongRing->m_id, flit->m_multiCastGrpNum, flit->m_pCoreMultiTgt, flit->m_tgtCs, flit->m_tgtport);
        } else {
            m_pBelongCS->m_pBelongRing->m_top->getThisRingTgt(m_channel, m_pBelongCS->m_pBelongRing->m_id, m_pBelongCS->m_csId, tgtId, flit->m_tgtCs, flit->m_tgtport, flit->outport_id);
        }

        flit->m_tgtAllCs = flit->m_tgtCs;

        if (m_portConfig->m_adaptRouteFlag && r_info.m_pRoute != nullptr && r_info.m_pRoute->m_routerPath.size() != 0 && r_info.m_routerLevel == 0 && r_info.m_pRoute->m_routerPath.at(0).size() != 0 &&
            r_info.m_pRoute->m_routerPath.at(0).at(0).m_ringId == m_pBelongCS->m_pBelongRing->m_id && r_info.m_pRoute->m_routerPath.at(0).at(0).m_csId == m_pBelongCS->m_csId) {
            assert(m_nocDeviceType != chi_interface::RBRG);
            flit->outport_id = r_info.m_pRoute->m_routerPath.at(r_info.m_routeSelect).at(0).m_direction;
        }

        r_info.m_routerLevel++;
    } else {
        assert(r_info.m_pRoute->m_routerPath.at(r_info.m_routeSelect).at(r_info.m_routerLevel).m_ringId == m_pBelongCS->m_pBelongRing->m_id);

        uint32_t shortest_port = r_info.m_pRoute->m_routerPath.at(r_info.m_routeSelect).at(r_info.m_routerLevel).m_direction;

        // --- ratioRouting: configurable srcid/tgtid ratio-based direction split ---
        bool ratio_routing_hit = false;
        uint32_t ratio_routing_idx = 0;
        if (!m_portConfig->m_ratioRoutingEntries.empty()) {
            uint32_t port_id_mask = (1 << m_pBelongCS->m_pBelongRing->m_top->m_pSocCfg->m_portIdBits) - 1;
            uint32_t srcid_masked = flit->get_srcid() & port_id_mask;
            uint32_t tgtid_masked = flit->get_tgtid() & port_id_mask;
            for (uint32_t i = 0; i < m_portConfig->m_ratioRoutingEntries.size(); i++) {
                const auto& e = m_portConfig->m_ratioRoutingEntries.at(i);
                bool srcMatch = (e.m_srcid == UINT32_MAX) || (srcid_masked == e.m_srcid);
                bool tgtMatch = (e.m_tgtid == UINT32_MAX) || (tgtid_masked == e.m_tgtid);
                if (srcMatch && tgtMatch) {
                    ratio_routing_hit = true;
                    ratio_routing_idx = i;
                    break;
                }
            }
        }

        bool ha_special_routing = false;
        if (m_portConfig->m_ha_special_routing) {
            bool send_to_sllc = m_pBelongCS->m_pCsConfig->m_pSocCfg->m_pDaw->isSllcPort(r_info.m_localDiePortId);
            ha_special_routing = send_to_sllc;
        }

        bool sllc_special_routing = false;
        if (m_portConfig->m_sllc_special_routing) {
            uint32_t tgtid = flit->get_tgtid();
            uint32_t port_id_mask = (1 << m_pBelongCS->m_pBelongRing->m_top->m_pSocCfg->m_portIdBits) - 1;
            uint32_t tgtid_masked = tgtid & port_id_mask;
            bool send_to_far_ha = m_pBelongCS->m_pCsConfig->m_pSocCfg->m_pDaw->isHaPort(tgtid);
            send_to_far_ha = send_to_far_ha && m_pBelongCS->m_pBelongRing->m_top->isPortConnectToRing(flit->m_nocRouterInfo.m_localDiePortId, m_pBelongCS->m_pBelongRing->m_id);
            send_to_far_ha = send_to_far_ha && ((tgtid_masked == 0x205) || (tgtid_masked == 0x211) || (tgtid_masked == 0x21d) || (tgtid_masked == 0x229) || (tgtid_masked == 0x23b) ||
                                                (tgtid_masked == 0x247) || (tgtid_masked == 0x253) || (tgtid_masked == 0x25f));
            sllc_special_routing = send_to_far_ha;
        }

        bool ub_dynamic_routing = false;
        if (m_portConfig->m_ubDynRouting) {
            if (m_inputStatusFailCnt > m_portConfig->m_ubDynRoutingFailTh) {
                ub_dynamic_routing = true;
            }
        }

        if (ratio_routing_hit) {
            uint32_t sel = m_ratioRoutingArbitor.at(ratio_routing_idx).getNext();
            if (sel == 0) {
                flit->outport_id = shortest_port;
            } else {
                flit->outport_id = (shortest_port + 1) % HIGHWAY_DIRECTION_NUM;
                ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time: {:d} {:s} ratioRouting reverse: srcid={:#x}, tgtid={:#x}.",
                               m_pBelongCS->m_currentTime, m_moduleName, flit->get_srcid(), flit->get_tgtid());
            }
        } else if (ha_special_routing) {
            if (m_ha_special_routing_rr_dir == 0) {
                flit->outport_id = shortest_port;
            } else {
                flit->outport_id = (shortest_port + 1) % HIGHWAY_DIRECTION_NUM;
                ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time: {:d} {:s} HA special routing cross die RR: srcid={:#x}, tgtid={:#x}.", m_pBelongCS->m_currentTime, m_moduleName,
                               flit->get_srcid(), flit->get_tgtid());
            }
            m_ha_special_routing_rr_dir = (m_ha_special_routing_rr_dir + 1) % 3;
        } else if (sllc_special_routing) {
            if (m_sllc_special_routing_rr_dir == 0) {
                flit->outport_id = shortest_port;
            } else {
                flit->outport_id = (shortest_port + 1) % HIGHWAY_DIRECTION_NUM;
                ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} SLLC special routing far HA RR: srcid={:#x}, tgtid={:#x}.", m_pBelongCS->m_currentTime, m_moduleName,
                               flit->get_srcid(), flit->get_tgtid());
            }
            m_sllc_special_routing_rr_dir = (m_sllc_special_routing_rr_dir + 1) % 3;
        } else if (ub_dynamic_routing) {
            flit->outport_id = (shortest_port + 1) % HIGHWAY_DIRECTION_NUM;
            ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} UB dynamic routing: win_size={:d}, fail_th={:d}, fail_cnt={:d}.", m_pBelongCS->m_currentTime, m_moduleName,
                           m_portConfig->m_ubDynRoutingWinSize, m_portConfig->m_ubDynRoutingFailTh, m_inputStatusFailCnt);
        } else {
            flit->outport_id = shortest_port;
        }

        // if there is no direction assigned, RR between cc/cw direction
        if (flit->outport_id >= HIGHWAY_DIRECTION_NUM) {
            flit->outport_id = m_directrionRR;
            m_directrionRR = (m_directrionRR + 1) % HIGHWAY_DIRECTION_NUM;
        }
        // once we get into a new Ring, we move up this routerLevel. FIXME:TODO: however, what if we use swap? do we use this NI?
        r_info.m_routerLevel++;

        //clear all tgtinfo for this ring
        flit->m_tgtCs = 0x0;
        flit->m_tgtAllCs = 0x0;
        flit->m_tgtport = 0x0;

        //now we find all possible tgts on THIS ring
        for (uint32_t i = 0; i < r_info.m_pRoute->m_routerPath.size(); i++) {
            if (r_info.m_pRoute->m_routerPath.at(i).size() <= r_info.m_routerLevel) {
                continue;
            }
            const TRouterNode &tgt_node = r_info.m_pRoute->m_routerPath.at(i).at(r_info.m_routerLevel);
            uint32_t tgtRing = tgt_node.m_ringId;
            uint32_t tgtCs = tgt_node.m_csId;
            uint32_t tgtPort = tgt_node.m_port;  //up or down

            if (tgtRing != m_pBelongCS->m_pBelongRing->m_id) continue;  // not this ring

            SetBitValue(flit->m_tgtAllCs, tgtCs);  //FIXME:TODO: replace bit value with vector
            if (tgtPort == DOWN_PORT) {
                SetBitValue(flit->m_tgtport, tgtCs);  //FIXME:TODO: if 1: down port ;0 : up port;
            }
        }

        const TRouterNode &tgt_node = r_info.m_pRoute->m_routerPath.at(r_info.m_routeSelect).at(r_info.m_routerLevel);
        uint32_t tgt_ring = tgt_node.m_ringId;
        uint32_t tgt_cs = tgt_node.m_csId;
        uint32_t tgt_prot = tgt_node.m_port;
        assert(tgt_ring == m_pBelongCS->m_pBelongRing->m_id);
        SetBitValue(flit->m_tgtCs, tgt_cs);
        if (tgt_prot == DOWN_PORT) {
            SetBitValue(flit->m_tgtport, tgt_cs);
        }

        if (flit->m_isMultiCast && m_pBelongCS->m_pBelongRing->m_top->getDistOfRingToTgtPort(m_channel, m_pBelongCS->m_pBelongRing->m_id, r_info.m_localDiePortId) == 1)
        // 1 means only 1 hop, so this is the tgtRing to broadcast
        {
            m_pBelongCS->m_pBelongRing->m_top->getThisRingTgtForMultiCast(m_channel, m_pBelongCS->m_pBelongRing->m_id, flit->m_multiCastGrpNum, flit->m_pCoreMultiTgt, flit->m_tgtCs, flit->m_tgtport);
            flit->m_tgtAllCs = flit->m_tgtCs;
        }
        assert(flit->m_tgtCs != 0);
    }

    // IO die，本Die中转=D2U SLLC —— 优选优先，isTgtCs命中后自动放开
    if (m_pBelongCS->m_pBelongRing->m_top->m_d2uSllcAllTgtEn &&
        m_pBelongCS->m_pBelongRing->m_pSocCfg->m_dieType == soc_platform::DIE_TYPE::IO_DIE &&
        m_pBelongCS->m_pBelongRing->m_top->devTypeByPort(r_info.m_localDiePortId) == chi_interface::SLLC_D2U) {
        m_pBelongCS->m_pBelongRing->m_top->expandTgtAllCsByDevType(
            m_channel, m_pBelongCS->m_pBelongRing->m_id,
            chi_interface::SLLC_D2U, flit->m_tgtAllCs, flit->m_tgtport);
    }

    // AI_BOTTOM_DIE，tgtid为AIC且本Die目的节点为3DIO(非DAT channel)，当前ring为该3DIO的ring时，
    // 把当前ring上所有连接到 AIC 所在 topDie 的 3DIO 都作为目标CS（可从这些3DIO中任意一个出本Die）
    if (m_pBelongCS->m_pBelongRing->m_top->m_aic3dioAllTgtEn &&
        m_pBelongCS->m_pBelongRing->m_pSocCfg->m_dieType == soc_platform::DIE_TYPE::AI_BOTTOM_DIE &&
        m_channel != Dat_CHANNEL &&
        m_pBelongCS->m_pBelongRing->m_top->devTypeByPort(flit->get_tgtid()) == chi_interface::AIC &&
        m_pBelongCS->m_pBelongRing->m_top->devTypeByPort(r_info.m_localDiePortId) == chi_interface::T_3DIO &&
        m_pBelongCS->m_pBelongRing->m_top->getDistOfRingToTgtPort(m_channel, m_pBelongCS->m_pBelongRing->m_id, r_info.m_localDiePortId) == 1) {
        uint32_t tgtTopDieId = m_pBelongCS->m_pBelongRing->m_pSocCfg->m_pDaw->getDieId(flit->get_tgtid());
        m_pBelongCS->m_pBelongRing->m_top->expandTgtAllCsBy3DioTopDie(
            m_channel, m_pBelongCS->m_pBelongRing->m_id, tgtTopDieId,
            flit->m_tgtCs, flit->m_tgtport);
        flit->m_tgtAllCs = flit->m_tgtCs;
    }

    if (m_pBelongCS->m_pBelongRing->m_top->m_portIdtoGroupId.find(r_info.m_localDiePortId) != m_pBelongCS->m_pBelongRing->m_top->m_portIdtoGroupId.end()) {
        assert(flit->m_isMultiCast == false && "group portID can not multicast.");
        r_info.m_isGroupTgt = true;
        r_info.m_groupId = m_pBelongCS->m_pBelongRing->m_top->m_portIdtoGroupId.at(r_info.m_localDiePortId);
    }

    if (flit->m_isMultiCast) {
        m_multicastCnt++;
    }

    HighwayDirection dir = CC_DIRECTION, opposite_dir = CW_DIRECTION;
    if (m_portConfig->m_shareBufferEn) {
        dir = static_cast<HighwayDirection>(flit->outport_id % HIGHWAY_DIRECTION_NUM);
    } else if (m_portConfig->m_singleSplitEn) {
        dir = CC_DIRECTION;
    } else {
        // double split must be true
        if (m_pBelongCS->isSameDirection(flit->outport_id, CW_DIRECTION)) {
            dir = CW_DIRECTION;
            opposite_dir = CC_DIRECTION;
        } else if (m_pBelongCS->isSameDirection(flit->outport_id, CC_DIRECTION)) {
            dir = CC_DIRECTION;
            opposite_dir = CW_DIRECTION;
        } else {
            assert(false && "Invalid highway direction");
        }

        uint32_t dir_thres = m_splitBuffer.at(dir).size();
        uint32_t opposite_dir_thres = m_splitBuffer.at(opposite_dir).size() + m_portConfig->m_adaptThreshold * m_portConfig->m_splitBufferDepth;
        bool adapt_change_dir = m_portConfig->m_adaptRouteFlag && (dir_thres > opposite_dir_thres || m_splitCrdNum.at(dir) == 0);
        bool swap_change_dir = (m_splitCrdNum.at(dir) == 0) && m_l1SwapState;
        bool sllc_change_dir = (m_splitCrdNum.at(dir) == 0) && (m_nocDeviceType == chi_interface::SLLC_D2D || m_nocDeviceType == chi_interface::SLLC_D2U);
        bool coc_change_dir = m_nocDeviceType == chi_interface::COC && m_portConfig->m_splitBufMixEn && getCredit(dir) <= m_portConfig->m_splitBufMixCrdTh &&
                              m_splitBuffer.at(opposite_dir).size() <= m_portConfig->m_splitBufMixOccuTh;
        if (adapt_change_dir || swap_change_dir || sllc_change_dir || coc_change_dir) {
            std::swap(dir, opposite_dir);
        }
    }

    pushFlitToInBuffer(flit, dir);

    if (!m_portConfig->m_shareBufferEn && m_portConfig->m_doubleSplitEn && m_portConfig->m_broadcastSplitEn) {
        // try split data flit for two-direction broadcast
        NetworkFlit *split_flit = datFlitSplitProcess(flit);
        if (split_flit) {
            split_flit->outport_id = opposite_dir;
            pushFlitToInBuffer(split_flit, opposite_dir);
        }
    }
}
//=======================================================================================================================
// input function end
// output function begin
//=======================================================================================================================
void TNetworkInterface::pushFlitToOut(NetworkFlit *flit, uint32_t direction) {
    flit->m_eFailedTotalCnt += flit->eject_failed_times;
    assert(!m_outputBufList.full());
    if (flit->m_nocRouterInfo.m_secSwapFlag) {
        flit->m_nocRouterInfo.m_onceSecSwapFlag = true;
        flit->m_nocRouterInfo.m_secSwapFlag = false;
    }

    m_outputBufList.push_back(flit);
    flit->m_nocRouterInfo.m_routerLevel++;

    if (flit->Rspflit != nullptr) {
        flit->Rspflit->flit_dirFromRing=direction;
    }
    
    m_currOutputBufOccu++;
    m_mergeInCnt++;
    m_outputStallCycle = 0;
}
//=======================================================================================================================
NetworkFlit *TNetworkInterface::getFlitFromOut() {
    if (m_outputBufList.empty() || m_outputBufList.at(0)->ready_time > m_pBelongCS->m_currentTime) {
        return nullptr;
    }

    if (m_portConfig->m_l1SwapEn && !m_l1SwapState && getOutSlotWithCrd() < m_portConfig->m_l1SwapOutBufferThLow) {
        return nullptr;
    }

    NetworkFlit *flit = m_outputBufList.at(0);

    double latency = m_pBelongCS->m_currentTime - flit->injectTimeFromDevice;
    assert(latency > 0);
    m_totalDelay += latency;
    m_totalFlitCnt++;

    uint32_t outputBufDepth = m_outputBufList.size();
    float outputBufDepthPct = float(outputBufDepth) / m_portConfig->m_outBufDepth;
    ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} send out of NI . outputbuffer size: {}/{}({}),  flit : {}", m_pBelongCS->m_currentTime, m_moduleName, outputBufDepth,
                   m_portConfig->m_outBufDepth, outputBufDepthPct, *flit);

    if (m_portConfig->m_bufCbusyEn) {
        uint32_t bufCbusy = 0;

        if (flit->Rspflit != nullptr) {
            //if it's rsp flit, we should also see the outputbuffer depth of data channel
            uint32_t csIdTmp = this->m_csId;
            for (auto sub_channel = 0; sub_channel < this->m_pBelongRing->m_pRing->sub_channel_cnt[Dat_CHANNEL]; sub_channel++) {
                uint32_t dataOutBufDepthUse = this->m_pBelongRing->m_pRing->m_networkList[Dat_CHANNEL][sub_channel]->m_csList[csIdTmp]->m_pCsHighWay->m_linkNi.at(UP_DIRECTION)->m_outputBufList.size();
                uint32_t dataOutBufDepthSet =
                        this->m_pBelongRing->m_pRing->m_networkList[Dat_CHANNEL][sub_channel]->m_csList[csIdTmp]->m_pCsHighWay->m_linkNi.at(UP_DIRECTION)->m_portConfig->m_outBufDepth;
                outputBufDepthPct = outputBufDepthPct > float(dataOutBufDepthUse) / dataOutBufDepthSet ? outputBufDepthPct : float(dataOutBufDepthUse) / dataOutBufDepthSet;
            }
        }

        if (outputBufDepthPct > m_portConfig->m_bufCbusyThd3) {
            bufCbusy = 3;
        } else if (outputBufDepthPct > m_portConfig->m_bufCbusyThd2) {
            bufCbusy = 2;
        } else if (outputBufDepthPct > m_portConfig->m_bufCbusyThd1) {
            bufCbusy = 1;
        } else {
            bufCbusy = 0;
        }
        if (flit->Datflit != nullptr) {
            if (bufCbusy > flit->Datflit->flit_cbusy) {
                flit->Datflit->flit_cbusy = bufCbusy;
                flit->Datflit->flit_cbusy_src = CBUSY_SRC_NOC_RB;
            }
        }
        if (flit->Rspflit != nullptr) {
            if (bufCbusy > flit->Rspflit->flit_cbusy) {
                flit->Rspflit->flit_cbusy = bufCbusy;
                flit->Rspflit->flit_cbusy_src = CBUSY_SRC_NOC_RB;
            }
        }

        auto socCfg = m_pBelongCS->m_pBelongRing->m_pSocCfg;
        if (socCfg->m_globalFlowCtlRingEnable && bufCbusy > 0) {
            auto *fcu = static_cast<soc_platform::FlowControlUnit *>(socCfg->m_flowCtlUnit);
            fcu->writeNocStatus(m_pBelongCS->m_pBelongRing->m_moduleName, m_pBelongCS->m_currentTime, socCfg->m_nocClkPeriod, bufCbusy);

            ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} send a cbusy to ni direction. cbusy level :  {:d}.", m_pBelongCS->m_currentTime, m_moduleName, bufCbusy);
        }

        ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} send out of NI . outbuf size: {}/{}({}), cbusy: {},  flit : {}", m_pBelongCS->m_currentTime, m_moduleName,
                       outputBufDepth, m_portConfig->m_outBufDepth, outputBufDepthPct, bufCbusy, *flit);
    }

    popFlitFromOut();
    return flit;
}
//=======================================================================================================================
void TNetworkInterface::popFlitFromOut() {
    m_outputBufList.pop_front();

    if (m_l1SwapState == false) {
        m_pOutputReserve->grantReserveSlot(m_pBelongCS->m_currentTime);
    }
    m_currOutputBufOccu--;
    m_mergeOutCnt++;
}
//=======================================================================================================================
bool TNetworkInterface::isOutFull() {
    return (m_outputBufList.size() + m_pOutputReserve->getReservedSlots() >= m_outputBufList.capacity());
}
//=======================================================================================================================
uint32_t TNetworkInterface::getOutBufDepth() {
    return (m_outputBufList.capacity() - m_pOutputReserve->getReservedSlots() - m_outputBufList.size());
}
//=======================================================================================================================
uint32_t TNetworkInterface::getOutSlotWithCrd() {
    return (m_pConnectBridge->m_credits_rcvd.at(m_channel).at(m_subChannel) + m_outputBufList.capacity() - m_outputBufList.size());
}
// egress function end
} /* namespace totem_v2_chi_ring */

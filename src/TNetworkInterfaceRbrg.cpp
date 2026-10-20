/* $$$!!Warning: Huawei key information asset. No spread without permission.$$$ */
/* CODEMARK:RKeR1B8WMAfemkt1tTDGp4eOEddgxKn4NOPmdw0w+6Q3n1pxgDEX+kGBiRV20e1NKuLwOh60qWwx
7DOUvTqsDvrq/dE8ffW/PWwRCL3YmtlMyfxpAUih8AM/wLP033RA1IpTc25Ez5kBG4blUNBIrpC7
7EVMlh5UuysAQO4V7rvlBloo1nKXHiirVqsytCRI4VItwyJS/YGlrUhoHE3JErj5OipcDnI6vh2m
wctXiEAKbP8xgVutO4qL5aq5XIam+QU/MxBPaAYO5UPNu4w7x+TechYGsxa3BbYw9fyWAZKHnYzd
/xQxMWGXNPLHbLiZ# */
/* $$$!!Warning: Deleting or modifying the preceding information is prohibited.$$$ */
//=======================================================================================================================
/*
 * @Author: h00425264
 * @Date: 2021-01-08 14:24:53
 * @Description:
 */
//=======================================================================================================================
#include "TNetworkInterfaceRbrg.h"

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
TNetworkInterfaceRbrg::TNetworkInterfaceRbrg(std::string moduleName, TCrossStation *csTop, EChannelType channel, uint32_t subChannel, uint32_t port, std::string portCfgPath)
    : TNetworkInterfaceBase(moduleName, csTop, channel, subChannel, port, portCfgPath) {
    m_nocDeviceType = chi_interface::RBRG;

    setFlowCtrlConfig();

    initBufList();
}
//=======================================================================================================================
void TNetworkInterfaceRbrg::pre_work() {
    advanceInnerSwitch();
    inputBufferFlow();
}
//=======================================================================================================================
void TNetworkInterfaceRbrg::work() {

    updateInputCredit();
    tryClearEtag();
    workFc();
    for (int i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
        m_successIntowayNum.at(i) = 0;
    }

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
}
//=======================================================================================================================
void TNetworkInterfaceRbrg::reInitializeNetworkFlit(NetworkFlit *flit) {
    assert(flit);
    // we reinitialize the network flit
    uint64_t old_tgtCs = flit->m_tgtCs;
    uint64_t old_tgtAllCs = flit->m_tgtAllCs;
    uint64_t old_tgtport = flit->m_tgtport;
    uint32_t old_outport_id = flit->outport_id;
    auto old_router = flit->m_nocRouterInfo;
    auto old_Reqflit = flit->Reqflit;
    auto old_Rspflit = flit->Rspflit;
    auto old_Snpflit = flit->Snpflit;
    auto old_Datflit = flit->Datflit;
    auto old_flitId = flit->flitID;
    auto old_isMultiCast = flit->m_isMultiCast;
    auto old_isDMTBroadcast = flit->m_isDmtBroadCast;

    assert(flit->Channel_type == m_channel);
    if (m_channel == Req_CHANNEL) {
        flit->reset();
        flit->Reqflit = old_Reqflit;
        flit->Reqflit->flit_router = old_router;
    } else if (m_channel == Rsp_CHANNEL) {
        flit->reset();
        flit->Rspflit = old_Rspflit;
        flit->Rspflit->flit_router = old_router;
    } else if (m_channel == Snp_CHANNEL) {
        flit->reset();
        flit->Snpflit = old_Snpflit;
        flit->Snpflit->flit_router = old_router;
    } else if (m_channel == Dat_CHANNEL) {
        flit->reset();
        flit->Datflit = old_Datflit;
        flit->Datflit->flit_router = old_router;

        flit->m_isMultiCast = old_isMultiCast;

        if (old_isMultiCast) {
            flit->m_multiCastGrpNum = flit->Datflit->ctrl.m_broadcastGrpNum;
            flit->m_pCoreMultiTgt = &(flit->Datflit->ctrl.m_broadcastTgtList);
            flit->m_pCoreMultiTxnId = &(flit->Datflit->ctrl.m_broadcastTxnList);
            flit->m_pCoreMultiTimestamp = &(flit->Datflit->ctrl.m_broadcastTimestampList);
        }
        if (old_isDMTBroadcast) {
            flit->m_isDmtBroadCast = flit->Datflit->ctrl.m_isDmtBroadcast;
            flit->m_otherTxnId = flit->Datflit->ctrl.m_otherTxnId;
            flit->m_otherTgtId = flit->Datflit->ctrl.m_otherTgtId;
        }
    } else {
        assert(0);
    }

    flit->m_nocRouterInfo = old_router;
    flit->flitID = old_flitId;
    flit->m_tgtCs = old_tgtCs;
    flit->m_tgtAllCs = old_tgtAllCs;
    flit->m_tgtport = old_tgtport;
    flit->outport_id = old_outport_id;

    flit->inject_time = m_pBelongCS->m_currentTime;
}
//=======================================================================================================================
void TNetworkInterfaceRbrg::xfer() {
    if (m_portConfig->m_innerSwitchEn) {
        for (uint32_t dir = 0; dir < HIGHWAY_DIRECTION_NUM; dir++) {
            if (m_isFifo[dir].empty()) continue;
            NetworkFlit* head = m_isFifo[dir].front();
            if (head->ready_time > m_pBelongCS->m_currentTime) continue;
            if (m_rbrgNi->getCredit(static_cast<HighwayDirection>(dir)) == 0) continue;
            m_isFifo[dir].pop_front();
            reInitializeNetworkFlit(head);
            m_rbrgNi->pushFlitToInBuffer(head, static_cast<HighwayDirection>(dir));
            m_isLeft++;
        }
        updateSwapState();
        xferFc();
        m_lastMergeInCnt = m_mergeInCnt;
        m_lastMergeOutCnt = m_mergeOutCnt;
        m_mergeInCnt = 0;
        m_mergeOutCnt = 0;
        return;
    }
    for (uint32_t i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
        HighwayDirection dir = static_cast<HighwayDirection>(i);
        if (m_rbrgNi->getCredit(dir) > 0) {
            NetworkFlit *flit = getFlitFromOut(dir);
            if (flit != nullptr) {
                reInitializeNetworkFlit(flit);
                m_rbrgNi->pushFlitToInBuffer(flit, dir);
            }
        }
    }

    updateSwapState();
    xferFc();

    m_lastMergeInCnt = m_mergeInCnt;
    m_lastMergeOutCnt = m_mergeOutCnt;
    m_mergeInCnt = 0;
    m_mergeOutCnt = 0;
}
//=======================================================================================================================
void TNetworkInterfaceRbrg::initBufList() {
    initInputBuffer();

    m_outputBufList.clear();
    m_outputBufList.resize(m_portConfig->m_outBufDepth, nullptr);
    m_indexOfMergeList.resize(HIGHWAY_DIRECTION_NUM);
    m_indexOfMergeList.at(0).clear();
    m_indexOfMergeList.at(0).set_capacity(m_portConfig->m_outBufDepth);
    m_indexOfMergeList.at(1).clear();
    m_indexOfMergeList.at(1).set_capacity(m_portConfig->m_outBufDepth);
    m_noUseIndexOfMergeList.clear();
    m_noUseIndexOfMergeList.set_capacity(m_portConfig->m_outBufDepth);
    for (uint32_t i = 0; i < m_portConfig->m_outBufDepth; i++) {
        m_noUseIndexOfMergeList.push_back(i);
    }

    m_mergeInCnt = 0;
    m_lastMergeInCnt = 0;
    m_lastMergeOutCnt = 0;
    m_l1SwapCurrDirection = static_cast<HighwayDirection>(m_portConfig->m_l1SwapDirection);

}
//=======================================================================================================================
TNetworkInterfaceRbrg::~TNetworkInterfaceRbrg() {
    // TODO Auto-generated destructor stub
    delete m_pOutputReserve;
    m_pOutputReserve = nullptr;

    if (m_portConfig) {
        delete m_portConfig;
        m_portConfig = nullptr;
    }
}
//=======================================================================================================================
void TNetworkInterfaceRbrg::pushFlitToOut(NetworkFlit *flit, uint32_t direction) {
    assert(m_noUseIndexOfMergeList.size() > 0);
    flit->ready_time = m_pBelongCS->m_currentTime + m_portConfig->m_outLatency;
    flit->m_eFailedTotalCnt += flit->eject_failed_times;

    uint32_t next_ring_id = m_rbrgNi->m_pBelongCS->m_pBelongRing->m_id;
    uint32_t next_cs_id = m_rbrgNi->m_pBelongCS->m_csId;
    // compute direction for next hop
    TNoCRouterInf &r_info = flit->m_nocRouterInfo;
    uint32_t tgtid = r_info.m_localDiePortId;
    // use the start point of next ring, therefore increment router level
    r_info.m_routerLevel++;
    uint32_t dir;
    if (r_info.m_secSwapFlag || r_info.m_onceSecSwapFlag) {
        r_info.m_onceSecSwapFlag = true;
        r_info.m_secSwapFlag = false;
        m_pBelongCS->m_pBelongRing->m_top->getThisRingTgt(m_channel, next_ring_id, next_cs_id, tgtid, flit->m_tgtCs, flit->m_tgtport, dir);
    } else {
        dir = r_info.m_pRoute->m_routerPath.at(r_info.m_routeSelect).at(r_info.m_routerLevel).m_direction;
    }
    flit->outport_id = dir;

    // compute target for next hop
    flit->m_tgtCs = 0;
    flit->m_tgtAllCs = 0;
    flit->m_tgtport = 0;

    uint32_t dist_nextring_to_tgtring = m_pBelongCS->m_pBelongRing->m_top->getDistOfRingToTgtPort(m_channel, next_ring_id, tgtid);
    if (r_info.m_onceSecSwapFlag) {
        if (flit->m_isMultiCast && dist_nextring_to_tgtring == 1) {
            // neet multi-cast and next ring is the target ring
            m_pBelongCS->m_pBelongRing->m_top->getThisRingTgtForMultiCast(m_channel, m_rbrgNi->m_pBelongCS->m_pBelongRing->m_id, flit->m_multiCastGrpNum, flit->m_pCoreMultiTgt, flit->m_tgtAllCs,
                                                                          flit->m_tgtport);
        } else {
            m_pBelongCS->m_pBelongRing->m_top->getThisRingTgt(m_channel, next_ring_id, next_cs_id, tgtid, flit->m_tgtAllCs, flit->m_tgtport, dir);
        }
        // increment router level, since pushFlitToInBuffer() function does nothing on router
        r_info.m_routerLevel++;
    } else {
        // normal branch follows the original routing
        assert(r_info.m_pRoute->m_routerPath.at(r_info.m_routeSelect).at(r_info.m_routerLevel).m_csId == next_cs_id);
        assert(r_info.m_pRoute->m_routerPath.at(r_info.m_routeSelect).at(r_info.m_routerLevel).m_ringId == next_ring_id);
        // now use the end point of next ring, therefore increment router level
        r_info.m_routerLevel++;
        // end points on the next ring
        for (uint32_t i = 0; i < r_info.m_pRoute->m_routerPath.size(); i++) {
            if (r_info.m_pRoute->m_routerPath.at(i).size() <= r_info.m_routerLevel) {
                continue;
            }
            uint32_t thisRing = r_info.m_pRoute->m_routerPath.at(i).at(r_info.m_routerLevel).m_ringId;
            uint32_t thisCs = r_info.m_pRoute->m_routerPath.at(i).at(r_info.m_routerLevel).m_csId;
            uint32_t thisPort = r_info.m_pRoute->m_routerPath.at(i).at(r_info.m_routerLevel).m_port;
            if (thisRing == next_ring_id) {
                SetBitValue(flit->m_tgtAllCs, thisCs);
                if (thisPort == DOWN_PORT) {
                    SetBitValue(flit->m_tgtport, thisCs);
                }
            }
        }
        if (flit->m_isMultiCast && dist_nextring_to_tgtring == 1) {
            // neet multi-cast and next ring is the target ring
            m_pBelongCS->m_pBelongRing->m_top->getThisRingTgtForMultiCast(m_channel, m_rbrgNi->m_pBelongCS->m_pBelongRing->m_id, flit->m_multiCastGrpNum, flit->m_pCoreMultiTgt, flit->m_tgtAllCs,
                                                                          flit->m_tgtport);
        }
    }
    // AI_BOTTOM_DIE，tgtid为AIC且本Die目的节点为3DIO(非DAT channel)，当前ring为该3DIO的ring时，
    // 把当前ring上所有连接到 AIC 所在 topDie 的 3DIO 都作为目标CS（可从这些3DIO中任意一个出本Die）
    if (m_pBelongCS->m_pBelongRing->m_top->m_aic3dioAllTgtEn &&
        m_pBelongCS->m_pBelongRing->m_pSocCfg->m_dieType == soc_platform::DIE_TYPE::AI_BOTTOM_DIE &&
        m_channel != Dat_CHANNEL &&
        m_pBelongCS->m_pBelongRing->m_top->devTypeByPort(flit->get_tgtid()) == chi_interface::AIC &&
        m_pBelongCS->m_pBelongRing->m_top->devTypeByPort(tgtid) == chi_interface::T_3DIO &&
        dist_nextring_to_tgtring == 1) {
        uint32_t tgtTopDieId = m_pBelongCS->m_pBelongRing->m_pSocCfg->m_pDaw->getDieId(flit->get_tgtid());
        m_pBelongCS->m_pBelongRing->m_top->expandTgtAllCsBy3DioTopDie(
            m_channel, next_ring_id, tgtTopDieId,
            flit->m_tgtAllCs, flit->m_tgtport);
    }
    flit->m_tgtCs = flit->m_tgtAllCs;
    assert(flit->m_tgtCs != 0);

    if (m_portConfig->m_innerSwitchEn) {
        assert(direction < HIGHWAY_DIRECTION_NUM);
        assert(m_isPipe[direction][0] == nullptr);
        m_isPipe[direction][0] = flit;
        return;
    }

    uint32_t index = m_noUseIndexOfMergeList.at(0);
    m_noUseIndexOfMergeList.pop_front();
    m_indexOfMergeList.at(dir % HIGHWAY_DIRECTION_NUM).push_back(index);
    m_outputBufList.at(index) = flit;

    // cbusy
    uint32_t outputBufDepth = m_portConfig->m_outBufDepth - getOutBufDepth();
    float outputBufDepthPct = float(outputBufDepth) / m_portConfig->m_outBufDepth;
    ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} send out of NI . outputbuffer size: {}/{}({}),  flit : {}", m_pBelongCS->m_currentTime, m_moduleName, outputBufDepth,
                   m_portConfig->m_outBufDepth, outputBufDepthPct, *flit);

    if (m_portConfig->m_bufCbusyEn) {
        if (flit->Rspflit != nullptr) {
            //if it's rsp flit, we should also see the outputbuffer depth of data channel
            uint32_t csIdTmp = this->m_csId;
            for (auto sub_channel = 0; sub_channel < this->m_pBelongRing->m_pRing->sub_channel_cnt[Dat_CHANNEL]; sub_channel++) {
                uint32_t dataOutBufDepthLeft = this->m_pBelongRing->m_pRing->m_networkList[Dat_CHANNEL][sub_channel]->m_csList[csIdTmp]->m_pCsHighWay->m_linkNi.at(UP_DIRECTION)->getOutBufDepth();
                uint32_t dataOutBufDepthSet =
                        this->m_pBelongRing->m_pRing->m_networkList[Dat_CHANNEL][sub_channel]->m_csList[csIdTmp]->m_pCsHighWay->m_linkNi.at(UP_DIRECTION)->m_portConfig->m_outBufDepth;
                uint32_t tmpDepth = 1.0 * (dataOutBufDepthSet - dataOutBufDepthLeft) / dataOutBufDepthSet;
                outputBufDepthPct = outputBufDepthPct > tmpDepth ? outputBufDepthPct : tmpDepth;
            }
        }

        uint32_t bufCbusy = 0;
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

            ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} send a cbusy to ni direction :  . cbusy level :  {:d}.", m_pBelongCS->m_currentTime, m_moduleName, bufCbusy);
        }

        ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} send out of NI . outbuf size: {}/{}({}), cbusy: {},  flit : {}", m_pBelongCS->m_currentTime, m_moduleName,
                       outputBufDepth, m_portConfig->m_outBufDepth, outputBufDepthPct, bufCbusy, *flit);
    }
    // statistics
    m_currOutputBufOccu++;
    m_mergeInCnt++;
    m_outputStallCycle = 0;
}
//=======================================================================================================================
NetworkFlit *TNetworkInterfaceRbrg::getFlitFromOut(uint32_t direction) {
    if (m_indexOfMergeList.at(direction).empty()) {
        return nullptr;
    }

    uint32_t index = m_indexOfMergeList.at(direction).at(0);
    if (m_outputBufList.at(index)->ready_time > m_pBelongCS->m_currentTime) {
        return nullptr;
    }

    NetworkFlit *flit = m_outputBufList.at(index);
    assert(flit != nullptr);

    ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} send out of NI . flit : {}", m_pBelongCS->m_currentTime, m_moduleName, *flit);

    popFlitFromOut(direction);
    return flit;
}
//=======================================================================================================================
void TNetworkInterfaceRbrg::popFlitFromOut(uint32_t direction) {
    uint32_t index = m_indexOfMergeList.at(direction).at(0);
    m_indexOfMergeList.at(direction).pop_front();
    m_noUseIndexOfMergeList.push_back(index);
    m_outputBufList.at(index) = nullptr;
    if (!m_l1SwapState) {
        m_pOutputReserve->grantReserveSlot(m_pBelongCS->m_currentTime);
    }
    m_currOutputBufOccu--;
    m_mergeOutCnt++;
}
//=======================================================================================================================
bool TNetworkInterfaceRbrg::isOutFull() {
    if (m_portConfig->m_innerSwitchEn) {
        return m_isPipe[0][0] != nullptr && m_isPipe[1][0] != nullptr;
    }
    return m_pOutputReserve->getReservedSlots() >= m_noUseIndexOfMergeList.size();
}
//=======================================================================================================================
bool TNetworkInterfaceRbrg::noReservedBuf(uint32_t direction) {
    if (!m_portConfig->m_innerSwitchEn) {
        return TNetworkInterfaceBase::noReservedBuf(direction);
    }
    if (direction >= HIGHWAY_DIRECTION_NUM || m_isPipe[direction][0] != nullptr) {
        m_isTurnRefuse++;
        return true;
    }
    return false;
}
//=======================================================================================================================
void TNetworkInterfaceRbrg::addTurnCredit(uint32_t n) {
    if (m_portConfig->m_innerSwitchEn && m_portConfig->m_isTurnResvEn) m_turnCredits += n;
}
//=======================================================================================================================
uint32_t TNetworkInterfaceRbrg::fifoOcc(uint32_t dir) const {
    if (dir >= HIGHWAY_DIRECTION_NUM) return 0;
    return static_cast<uint32_t>(m_isFifo[dir].size());
}
//=======================================================================================================================
uint32_t TNetworkInterfaceRbrg::freeExtended() const {
    if (!m_portConfig->m_innerSwitchEn) return 0;
    const uint32_t depth = m_portConfig->m_isDirFifoDepth;
    const uint32_t normal = m_portConfig->m_isNormalDepth;
    uint32_t free_ext = 0;
    for (uint32_t dir = 0; dir < HIGHWAY_DIRECTION_NUM; dir++) {
        uint32_t occ = static_cast<uint32_t>(m_isFifo[dir].size());
        uint32_t ext = depth > normal ? depth - normal : 0;
        uint32_t used_ext = occ > normal ? occ - normal : 0;
        if (ext > used_ext) free_ext += ext - used_ext;
    }
    return free_ext > m_turnCredits ? free_ext - m_turnCredits : 0;
}
//=======================================================================================================================
void TNetworkInterfaceRbrg::advanceInnerSwitch() {
    if (!m_portConfig->m_innerSwitchEn) return;
    const uint32_t stages = 4;
    const uint32_t depth = m_portConfig->m_isDirFifoDepth;
    const uint32_t normal = m_portConfig->m_isNormalDepth;
    for (uint32_t in = 0; in < HIGHWAY_DIRECTION_NUM; in++) {
        NetworkFlit* tail = m_isPipe[in][stages - 1];
        if (tail != nullptr) {
            uint32_t out = tail->outport_id % HIGHWAY_DIRECTION_NUM;
            bool credited = tail->m_turnResvId != 0 && m_turnCredits > 0 && m_portConfig->m_isTurnResvEn;
            bool tagged = tail->dest_port_tagged;
            uint32_t occ = static_cast<uint32_t>(m_isFifo[out].size());
            uint32_t limit = (credited || tagged) ? depth : normal;
            if (occ < limit) {
                if (credited) {
                    m_turnCredits--;
                    tail->m_turnResvId = 0;
                }
                tail->ready_time = m_pBelongCS->m_currentTime + 1;
                m_isFifo[out].push_back(tail);
                m_isPipe[in][stages - 1] = nullptr;
                m_isAdmitted++;
            } else {
                m_isFifoStall++;
            }
        }
        for (int s = static_cast<int>(stages) - 1; s > 0; --s) {
            if (m_isPipe[in][s] == nullptr && m_isPipe[in][s - 1] != nullptr) {
                m_isPipe[in][s] = m_isPipe[in][s - 1];
                m_isPipe[in][s - 1] = nullptr;
            }
        }
    }
    const uint64_t now = m_pBelongCS->m_currentTime;
    for (uint32_t out = 0; out < HIGHWAY_DIRECTION_NUM; out++) {
        if (m_isFifo[out].empty()) continue;
        NetworkFlit* head = m_isFifo[out].front();
        if (now >= head->ready_time && now - head->ready_time == m_portConfig->m_isStarve) {
            head->sender_tagged = true;
            m_isStarve++;
        }
    }
}
//=======================================================================================================================
uint32_t TNetworkInterfaceRbrg::getOutBufDepth() { return m_noUseIndexOfMergeList.size() - m_pOutputReserve->getReservedSlots(); }
//=======================================================================================================================
uint32_t TNetworkInterfaceRbrg::getOutSlotWithCrd() { return (m_noUseIndexOfMergeList.size() + m_rbrgNi->getCreditNum()); }
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================

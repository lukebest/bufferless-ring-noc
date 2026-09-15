/* $$$!!Warning: Huawei key information asset. No spread without permission.$$$ */
/* CODEMARK:RKeR1B8WMAfemkt1tTDGp4eOEddgxKn4NOPmdw0w+6Q3n1pxgDEX+kGBiRV20e1NKuLwOh60qWwx
7DOUvTqsDvrq/dE8ffW/PWwRCL3YmtlMyfxpAUih8AM/wLP033RA1IpTc25Ez5kBG4blUNBIrpC7
7EVMlh5UuysAQO4V7rvlBloo1nKXHiirVqsytCRI4VItwyJS/YGlrUhoHE3JEt3xCIGOh7UD2SOJ
RPsd3M/T1YtPFlsBqmQDmhpFFcvDB3AemGC2d32c5ux+IeGtR5liA1cxsRPbTwGmEVWpPQfMNh7R
dwJt2o/8+x5lkBUT# */
/* $$$!!Warning: Deleting or modifying the preceding information is prohibited.$$$ */
//=======================================================================================================================
/*
 * TNetwork.cpp
 *
 *  Author	  : huangsibo
 *  Created on: Sep 24, 2020
 */
//=======================================================================================================================
#include "TNetwork.h"

#include <numeric>

#include "TCrossStation.h"
#include "TCsConfig.h"
#include "TCsHighWay.h"
#include "TDaw.h++"
#include "TEslLog.hpp"
#include "TMultiRing.h"
#include "TNetworkInterface.h"
#include "TRing.h"
#include "TRingConfig.h"
#include "TSpdLogger.h"
#include "chi_common.h"
//=======================================================================================================================
namespace totem_v2_chi_ring {
//=======================================================================================================================
TNetwork::TNetwork(string name, string configureFile, uint32_t id, EChannelType channel, uint32_t subChannel, chi_interface::TSocCfg* pSocCfg, TMultiRing* top, TRing* pRing) : TUnit(name) {
    // TODO Auto-generated constructor stub
    m_moduleName = name;
    m_channel = channel;
    m_subChannel = subChannel;
    m_pSocCfg = pSocCfg;
    m_top = top;
    m_pRingConfig = new TRingConfig(configureFile, pSocCfg, CHANNEL_INDEX_NAME[channel]);
    m_currentCycle = 0;
    m_id = id;
    m_ringTime_work = 0.0;
    m_ringTime_xfer = 0.0;
    m_flitId = 0;
    m_isSwapMainRing = false;
    m_pRing = pRing;

    std::string debug_log_fullpath = name + "_Debug.txt";
    m_debugLogger = SPD_LOGGER::esl_log::create_logger("RingDebug", debug_log_fullpath);

    std::string perf_log_fullpath = name + "_Perf.csv";
    m_perfLogger = SPD_LOGGER::esl_log::create_logger("RingPerf", perf_log_fullpath);

    ESL_LOG_INFO(m_perfLogger, "Ns,Cycle,StatType,ChipId,DieId,RingId,Channel,SubChannel,CSId,CCOutVail,CWOutVail,CCLoop,CWLoop,UPID,UPType,UPOut,UPOutCC,UPOutCW,UPOutFail,UPOutFailCC,UPOutFailCW,UPOutBuf,UPOutBufMax,UPIn,UPInCC,UPInCW,UPInFail,UPInFailCC,UPInFailCW,UPInBuf,UPInBufCC,UPInBufCW,UPInBufMax,UPInBufMaxCC,UPInBufMaxCW,UPL1Swap,UPL2Swap,UPL1SwapChangeRoute,UPFCBlockCC,UPFCBlockCW,DNID,DNType,DNOut,DNOutCC,DNOutCW,DNOutFail,DNOutFailCC,DNOutFailCW,DNOutBuf,DNOutBufMax,DNIn,DNInCC,DNInCW,DNInFail,DNInFailCC,DNInFailCW,DNInBuf,DNInBufCC,DNInBufCW,DNInBufMax,DNInBufMaxCC,DNInBufMaxCW,DNL1Swap,DNL2Swap,DNL1SwapChangeRoute");
    constructRing();
}
//=======================================================================================================================
TNetwork::~TNetwork() {
    delete m_pRingConfig;
    m_pRingConfig = nullptr;

    for (auto cs : m_csList) {
        delete cs;
        cs = nullptr;
    }
}
//=======================================================================================================================
uint64_t TNetwork::getFlitId() {
    m_flitId = m_flitId + (m_id * 10 + m_channel) * 1000000 + 1;  //distinct for differnt ring and different channel,
    return m_flitId;
}
//=======================================================================================================================
void TNetwork::constructRing() {
    uint32_t nodeNum = m_pRingConfig->m_nodeNum;
    m_csList.resize(nodeNum);
    for (uint32_t i = 0; i < nodeNum; i++) {
        string csName = m_moduleName + "CS" + to_string(m_pRingConfig->m_csConfigList.at(i)->m_csId);
        m_csList.at(i) = new TCrossStation(csName, this, m_channel, m_subChannel, m_pRingConfig->m_csConfigList.at(i)->m_csId, m_pRingConfig->m_csConfigList.at(i));
    }

    for (uint32_t i = 1; i < nodeNum - 1; i++) {
        uint32_t middleCsId = m_pRingConfig->m_nodeIdList.at(i);
        uint32_t leftCsId = m_pRingConfig->m_nodeIdList.at(i - 1);
        uint32_t rightCsId = m_pRingConfig->m_nodeIdList.at(i + 1);

        m_csList.at(middleCsId)->setNeighbourCS(m_csList.at(leftCsId)->m_pCsHighWay, m_csList.at(rightCsId)->m_pCsHighWay);

        assert(m_pRingConfig->m_topologyGraphList.at(m_csList.at(leftCsId)->m_csId).at(m_csList.at(middleCsId)->m_csId) != m_pRingConfig->INFINITE_LATENCY);
        assert(m_pRingConfig->m_neighboringPortMapList.at(m_csList.at(middleCsId)->m_csId).at(m_csList.at(leftCsId)->m_csId) == CC_DIRECTION);
        assert(m_pRingConfig->m_topologyGraphList.at(m_csList.at(rightCsId)->m_csId).at(m_csList.at(middleCsId)->m_csId) != m_pRingConfig->INFINITE_LATENCY);
        assert(m_pRingConfig->m_neighboringPortMapList.at(m_csList.at(middleCsId)->m_csId).at(m_csList.at(rightCsId)->m_csId) == CW_DIRECTION);
    }

    uint32_t firstCsId = m_pRingConfig->m_nodeIdList.at(0);
    uint32_t secondCsId = m_pRingConfig->m_nodeIdList.at(1);
    uint32_t lastSecondCsId = m_pRingConfig->m_nodeIdList.at(nodeNum - 2);
    uint32_t lastCsId = m_pRingConfig->m_nodeIdList.at(nodeNum - 1);

    if (m_pRingConfig->m_topology == HalfRing) {
        m_csList.at(firstCsId)->setNeighbourCS(m_csList.at(firstCsId)->m_pCsHighWay, m_csList.at(secondCsId)->m_pCsHighWay);
        m_csList.at(lastCsId)->setNeighbourCS(m_csList.at(lastSecondCsId)->m_pCsHighWay, m_csList.at(lastCsId)->m_pCsHighWay);
    } else {
        m_csList.at(firstCsId)->setNeighbourCS(m_csList.at(lastCsId)->m_pCsHighWay, m_csList.at(secondCsId)->m_pCsHighWay);
        m_csList.at(lastCsId)->setNeighbourCS(m_csList.at(lastSecondCsId)->m_pCsHighWay, m_csList.at(firstCsId)->m_pCsHighWay);
    }

    if (m_pRingConfig->m_reservedChangeRingSlotEn) {
        for (auto csId : m_pRingConfig->m_changeRingSlotList) {
            for (uint32_t num = 0; num < m_pRingConfig->m_changeRingSlotNum; num++) {
                if (m_pRingConfig->m_topology == HalfRing && m_pRingConfig->m_halfRingJustCCSlotFalg) {
                    m_csList.at(csId)->initRbrgSlot(CC_DIRECTION);
                } else {
                    m_csList.at(csId)->initRbrgSlot(CC_DIRECTION);
                    m_csList.at(csId)->initRbrgSlot(CW_DIRECTION);
                }
            }
        }

        for (auto csId : m_pRingConfig->m_changeRingSlotForMeList) {
            for (uint32_t num = 0; num < m_pRingConfig->m_changeRingSlotNum; num++) {
                if (m_pRingConfig->m_topology == HalfRing && m_pRingConfig->m_halfRingJustCCSlotFalg) {
                    m_csList.at(csId)->initRbrgSlot(CC_DIRECTION, chi_interface::RBRG, true);
                } else {
                    m_csList.at(csId)->initRbrgSlot(CC_DIRECTION, chi_interface::RBRG, true);
                    m_csList.at(csId)->initRbrgSlot(CW_DIRECTION, chi_interface::RBRG, true);
                }
            }
        }

        for (uint32_t i = 0; i < m_pRingConfig->m_changeRingSlotForRingIdList.size(); i++) {
            uint32_t ringId = m_pRingConfig->m_changeRingSlotForRingIdList.at(i);
            assert(ringId < m_top->m_ringCnt);
            for (auto csId : m_pRingConfig->m_changeRingSlotForRingList.at(i)) {
                for (uint32_t num = 0; num < m_pRingConfig->m_changeRingSlotNum; num++) {
                    if (m_pRingConfig->m_topology == HalfRing && m_pRingConfig->m_halfRingJustCCSlotFalg) {
                        m_csList.at(csId)->initRbrgSlot(CC_DIRECTION, chi_interface::RBRG, false, true, ringId);
                    } else {
                        m_csList.at(csId)->initRbrgSlot(CC_DIRECTION, chi_interface::RBRG, false, true, ringId);
                        m_csList.at(csId)->initRbrgSlot(CW_DIRECTION, chi_interface::RBRG, false, true, ringId);
                    }
                }
            }
        }

        for (auto csId : m_pRingConfig->m_changeRing3DIOSlotList) {
            for (uint32_t num = 0; num < m_pRingConfig->m_changeRingSlotNum; num++) {
                if (m_pRingConfig->m_topology == HalfRing && m_pRingConfig->m_halfRingJustCCSlotFalg) {
                    m_csList.at(csId)->initRbrgSlot(CC_DIRECTION, chi_interface::T_3DIO);
                } else {
                    m_csList.at(csId)->initRbrgSlot(CC_DIRECTION, chi_interface::T_3DIO);
                    m_csList.at(csId)->initRbrgSlot(CW_DIRECTION, chi_interface::T_3DIO);
                }
            }
        }

        for (auto csId : m_pRingConfig->m_changeRingCpuSlotList) {
            for (uint32_t num = 0; num < m_pRingConfig->m_changeRingSlotNum; num++) {
                // CPU SLOT just is saved in  one direction
                m_csList.at(csId)->initRbrgSlot(CC_DIRECTION, chi_interface::CPU);
            }
        }

        if (m_pSocCfg->m_dieType == soc_platform::DIE_TYPE::AI_TOP_DIE) {
            for (auto cs_id : m_pRingConfig->m_sta_leaf_tag_cc_cs) {
                m_csList.at(cs_id)->initRbrgSlot(CC_DIRECTION, chi_interface::COC);
            }

            for (auto cs_id : m_pRingConfig->m_sta_leaf_tag_cw_cs) {
                m_csList.at(cs_id)->initRbrgSlot(CW_DIRECTION, chi_interface::COC);
            }
        }

        if (m_pSocCfg->m_dieType == soc_platform::DIE_TYPE::IO_DIE) {
            for (auto cs_id : m_pRingConfig->m_sta_leaf_tag_cc_cs) {
                m_csList.at(cs_id)->initRbrgSlot(CC_DIRECTION, chi_interface::SLLC_D2U);
            }

            for (auto cs_id : m_pRingConfig->m_sta_leaf_tag_cw_cs) {
                m_csList.at(cs_id)->initRbrgSlot(CW_DIRECTION, chi_interface::SLLC_D2U);
            }
        }
    }

    if(m_pRingConfig->m_flowCtrl_en)
    {
        for(uint32_t i = 0; i < nodeNum; i++)
        {
            uint64_t mask = (1 << nodeNum)- 1;
            uint32_t rate = m_pRingConfig->m_flowCtrlStaticRate;
            uint32_t window = m_pRingConfig->m_flowCtrlWindow;
            uint32_t timeout = m_pRingConfig->m_flowCtrlTimeOutLine;
            for (int i = 0; i < m_csList.size(); i ++){
                if (BitValueInBool(m_pRingConfig->m_flowCtrlStaticCs.at(0), i)) m_csList.at(i)->setUpNiFlowCtrl(mask, mask, rate, window, timeout);
                if (BitValueInBool(m_pRingConfig->m_flowCtrlStaticCs.at(1), i)) m_csList.at(i)->setDownNiFlowCtrl(mask, mask, rate, window, timeout);
            }
        }

    }
}
//=======================================================================================================================
void TNetwork::work() {
    while (m_ringTime_work < *(m_pSocCfg->m_pSocTime)) {
        m_ringTime_work += m_pSocCfg->m_nocClkPeriod;
        m_currentCycle++;
    }
}
//=======================================================================================================================
void TNetwork::xfer() {
    while (m_ringTime_xfer < m_ringTime_work) {
        m_ringTime_xfer += m_pSocCfg->m_nocClkPeriod;
        if (m_currentCycle % static_cast<uint32_t>(std::round(SPD_LOGGER::esl_log::get_interval("RingPerf") * m_pSocCfg->m_nocFrequency)) == 0) {
            print_perf_log();
        }
        // dynamic leaf-tag debug
        if (m_pRingConfig->m_dyn_leaf_tag_en) {
            for (int hw_idx = CC_DIRECTION; hw_idx < HIGHWAY_DIRECTION_NUM; hw_idx++) {
                uint32_t total_tag_num = 0;
                for (int cs_idx = 0; cs_idx < m_csList.size(); cs_idx++) {
                    TCsHighWay* cs_hw = m_csList[cs_idx]->m_pCsHighWay;
                    for (auto flit : cs_hw->m_highWayBuf[hw_idx]) {
                        if (flit->is_dyn_leaf_tagged) {
                            total_tag_num++;
                        }
                    }
                    if (cs_hw->m_sendFlit.at(hw_idx) != nullptr && cs_hw->m_sendFlit.at(hw_idx)->is_dyn_leaf_tagged) {
                        total_tag_num++;
                    }
                }
                ESL_LOG_TRACEI(m_debugLogger, "Time: {:d} {:s} Dynamic leaf-tag direction: {:d}, total num: {:d}", m_currentCycle, m_moduleName, hw_idx, total_tag_num);
            }
        }
    }
}
//=======================================================================================================================
void TNetwork::print_perf_log() {
    for (const auto& cs : m_csList) {
        cs->perfStatSnapshot();
    }

    for (const auto& cs : m_csList) {
        if (cs->m_pCsHighWay->m_linkNi.at(UP_DIRECTION) != nullptr) {
            cs->m_pCsHighWay->m_linkNi.at(UP_DIRECTION)->m_totalDelayPreInterval = cs->m_pCsHighWay->m_linkNi.at(UP_DIRECTION)->m_totalDelay;
            cs->m_pCsHighWay->m_linkNi.at(UP_DIRECTION)->m_totalFlitCntPreInterval = cs->m_pCsHighWay->m_linkNi.at(UP_DIRECTION)->m_totalFlitCnt;
        }
        if (cs->m_pCsHighWay->m_linkNi.at(DOWN_DIRECTION) != nullptr) {
            cs->m_pCsHighWay->m_linkNi.at(DOWN_DIRECTION)->m_totalDelayPreInterval = cs->m_pCsHighWay->m_linkNi.at(DOWN_DIRECTION)->m_totalDelay;
            cs->m_pCsHighWay->m_linkNi.at(DOWN_DIRECTION)->m_totalFlitCntPreInterval = cs->m_pCsHighWay->m_linkNi.at(DOWN_DIRECTION)->m_totalFlitCnt;
        }
    }

    for (const auto& cs : m_csList) {
        cs->printIntervalPerfLog(std::round(SPD_LOGGER::esl_log::get_interval("RingPerf") * m_pSocCfg->m_nocFrequency), m_currentCycle);
    }
    for (const auto& cs : m_csList) {
        cs->printTotalPerfLog(m_currentCycle);
    }
}
//=======================================================================================================================
uint32_t TNetwork::getZoneInfo(uint32_t portId) {
    if (m_pSocCfg == nullptr) {
        return chi_interface::ThisDie;
    }
    return m_pSocCfg->getZoneInfo(portId);
}
//=======================================================================================================================
std::vector<uint32_t> TNetwork::getCoalesceDistList(uint32_t coaPortId) {
    std::vector<uint32_t> distance;
    std::vector<uint32_t>& coaPortList = m_top->m_pSocCfg->m_pDaw->m_coalesceBufPortList;
    uint32_t ringId = m_top->getRingIdFromPortId(coaPortId);
    assert(ringId == m_id);
    uint32_t csId = m_top->getCsIdFromPortId(coaPortId);
    distance.resize(HIGHWAY_DIRECTION_NUM, uint32_t(-1));
    for (uint32_t i = 0; i < coaPortList.size(); i++) {
        uint32_t coaRingId = m_top->getRingIdFromPortId(coaPortList.at(i));
        if (coaRingId != ringId) {
            continue;
        }
        uint32_t coaCsId = m_top->getCsIdFromPortId(coaPortList.at(i));
        if (csId == coaCsId) {
            continue;
        }
        uint32_t direction = m_csList.at(csId)->calOutputDirection(coaCsId);
        assert(direction < HIGHWAY_DIRECTION_NUM);
        uint32_t dist_tmp = coaCsId > csId ? (coaCsId - csId) : (csId - coaCsId);
        uint32_t dist = std::min(dist_tmp, m_pRingConfig->m_nodeNum - dist_tmp);
        if (dist < distance.at(direction)) {
            distance.at(direction) = dist;
        }
    }
    return distance;
}
//=======================================================================================================================
//=======================================================================================================================
    uint32_t TNetwork::getNextNodeLatency(uint32_t csId, uint32_t direction)
    {
        // 获取 csId 在 ring 中的位置
        if (csId >= m_pRingConfig->m_csIdToPosIdList.size())
        {
            return 0;
        }

        uint32_t posId = m_pRingConfig->m_csIdToPosIdList.at(csId);
        uint32_t nodeNum = m_pRingConfig->m_nodeNum;

        if (posId >= nodeNum)
        {
            return 0;
        }

        uint32_t nextCsId = m_pRingConfig->INFINITE_LATENCY;

        if (m_pRingConfig->m_topology == FullRing)
        {
            // FullRing: 每个节点在 CC 和 CW 方向都有邻居
            if (direction == CC_DIRECTION)
            {
                // CC (逆时针): 指向前一个节点
                uint32_t prevPosId = (posId == 0) ? (nodeNum - 1) : (posId - 1);
                nextCsId = m_pRingConfig->m_nodeIdList.at(prevPosId);
            }
            else if (direction == CW_DIRECTION)
            {
                // CW (顺时针): 指向下一个节点
                uint32_t nextPosId = (posId == nodeNum - 1) ? 0 : (posId + 1);
                nextCsId = m_pRingConfig->m_nodeIdList.at(nextPosId);
            }
        }
        else // HalfRing
        {
            // HalfRing: 头节点(0)只有 CW 邻居，尾节点(nodeNum-1)只有 CC 邻居
            if (posId == 0)
            {
                // 头节点: 只能 CW 到第二个节点
                if (direction == CW_DIRECTION)
                {
                    nextCsId = m_pRingConfig->m_nodeIdList.at(1);
                }
            }
            else if (posId == nodeNum - 1)
            {
                // 尾节点: 只能 CC 到倒数第二个节点
                if (direction == CC_DIRECTION)
                {
                    nextCsId = m_pRingConfig->m_nodeIdList.at(nodeNum - 2);
                }
            }
            else
            {
                // 中间节点: CC 指向前一个，CW 指向下一个
                if (direction == CC_DIRECTION)
                {
                    nextCsId = m_pRingConfig->m_nodeIdList.at(posId - 1);
                }
                else if (direction == CW_DIRECTION)
                {
                    nextCsId = m_pRingConfig->m_nodeIdList.at(posId + 1);
                }
            }
        }

        // 查找从当前 csId 到 nextCsId 的 latency
        if (nextCsId != m_pRingConfig->INFINITE_LATENCY)
        {
            if (csId < m_pRingConfig->m_linkLatencyList.size() &&
                nextCsId < m_pRingConfig->m_linkLatencyList.at(csId).size())
            {
                return m_pRingConfig->m_linkLatencyList.at(csId).at(nextCsId);
            }
        }

        return 0;
    }

} /* namespace totem_v2_chi_ring */
//=======================================================================================================================

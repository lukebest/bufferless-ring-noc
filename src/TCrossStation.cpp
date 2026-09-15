/* $$$!!Warning: Huawei key information asset. No spread without permission.$$$ */
/* CODEMARK:RKeR1B8WMAfemkt1tTDGp4eOEddgxKn4NOPmdw0w+6Q3n1pxgDEX+kGBiRV20e1NKuLwOh60qWwx
7DOUvTqsDvrq/dE8ffW/PWwRCL3YmtlMyfxpAUih8AM/wLP033RA1IpTc25Ez5kBG4blUNBIrpC7
7EVMlh5UuysAQO4V7rvlBloo1nKXHiirVqsytCRI4VItwyJS/YGlrUhoHE3JEt9OqvCOt9AN13P3
jWIXhyTh+1AsulCswZV1FBLOgSnjMIFC7WjPgZajtKD0rVtr+DeF21i3lgeHf9cHjiSy+c9/RzNP
1bVdvC9PT+cgbu7f# */
/* $$$!!Warning: Deleting or modifying the preceding information is prohibited.$$$ */
//=======================================================================================================================
/*
 * TCrossStation.cpp
 *
 *  Author	  : huangsibo
 *  Created on: Sep 21, 2020
 */
//=======================================================================================================================
#include "TCrossStation.h"

#include <spdlog/fmt/bundled/format.h>

#include "TCsConfig.h"
#include "TCsHighWay.h"
#include "TNetwork.h"
#include "TNetworkInterface.h"
#include "TNetworkInterfaceBase.h"
#include "TNetworkInterfaceRbrg.h"
#include "TPortConfig.h"
#include "TRingConfig.h"
#include "chi_common.h"
#include "chi_ring_common.h"
#include "power_monitor.h"
//=======================================================================================================================
namespace totem_v2_chi_ring {
//=======================================================================================================================
TCrossStation::TCrossStation(std::string moduleName, TNetwork* ringTop, EChannelType channel, uint32_t subChannel, uint32_t csId, TCsConfig* pCsConfig) : TUnit(moduleName) {
    // TODO Auto-generated constructor stub
    m_moduleName = moduleName;
    m_pBelongRing = ringTop;
    m_pCsConfig = pCsConfig;
    m_currentTime = 0;
    m_ringTime_work = 0.0;
    m_ringTime_xfer = 0.0;
    m_csId = csId;
    m_channel = channel;
    m_subChannel = subChannel;

    m_niList.clear();
    m_niList.resize(LOCAL_DIRECTION_NUM, nullptr);

    m_pCsHighWay = new TCsHighWay(moduleName + "_highWay", this, pCsConfig->m_highWaylatencyList.at(LEFT_PORT), pCsConfig->m_highWaylatencyList.at(RIGHT_PORT));

    m_pCsHighWay->setLinkNi(m_niList.at(UP_DIRECTION), m_niList.at(DOWN_DIRECTION));

    m_perfStatTotal.clear();
    m_perfStatWindow.clear();
    m_perfStatSample.clear();

    m_flowCtrl  = new FlowCtrl();
}
//=======================================================================================================================
uint32_t TCrossStation::calOutputDirection(uint32_t tgtCsId) {
    uint32_t outport = m_pCsConfig->m_routeTableMap[tgtCsId];
    return outport;
}
//=======================================================================================================================
void TCrossStation::work() {
    while (m_ringTime_work < *(m_pCsConfig->m_pSocCfg->m_pSocTime)) {
        m_currentTime++;
        m_ringTime_work += m_pCsConfig->m_pSocCfg->m_nocClkPeriod;

        // the pre_work is to update the credits/buffer happened on previouse xfer() cycle, must be called  before
        // m_pCsHighWay->work_phase() and m_niList.at(UP_DIRECTION)->work()
        if (m_niList.at(UP_DIRECTION)) {
            m_niList.at(UP_DIRECTION)->pre_work();
        }

        if (m_niList.at(DOWN_DIRECTION)) {
            m_niList.at(DOWN_DIRECTION)->pre_work();
        }

        // TODO: check whether we need m_pCsHighWay->work_phase() and m_niList.at(UP_DIRECTION)->work() in order
        m_pCsHighWay->work_phase();

        if (m_niList.at(UP_DIRECTION)) {
            m_niList.at(UP_DIRECTION)->work();
        }

        if (m_niList.at(DOWN_DIRECTION)) {
            m_niList.at(DOWN_DIRECTION)->work();
        }
    }
}
//=======================================================================================================================
void TCrossStation::xfer() {
    while (m_ringTime_xfer < m_ringTime_work) {
        m_ringTime_xfer += m_pCsConfig->m_pSocCfg->m_nocClkPeriod;

        m_pCsHighWay->xfer_phase();

        if (m_niList.at(UP_DIRECTION)) {
            m_niList.at(UP_DIRECTION)->xfer();
        }

        if (m_niList.at(DOWN_DIRECTION)) {
            m_niList.at(DOWN_DIRECTION)->xfer();
        }
    }
}
//=======================================================================================================================
bool TCrossStation::isSameDirection(uint32_t flitOutput, uint32_t output) {
    if (flitOutput == output || (isLocalPort(flitOutput) && output == m_pCsConfig->m_circleDirection)) {
        return true;
    }
    return false;
}
//=======================================================================================================================
TCrossStation::~TCrossStation() {
    // TODO Auto-generated destructor stub
    delete m_pCsHighWay;
    m_pCsHighWay = nullptr;

    if (m_niList.at(UP_DIRECTION) != nullptr) {
        delete m_niList.at(UP_DIRECTION);
        m_niList.at(UP_DIRECTION) = nullptr;
    }

    if (m_niList.at(DOWN_DIRECTION) != nullptr) {
        delete m_niList.at(DOWN_DIRECTION);
        m_niList.at(DOWN_DIRECTION) = nullptr;
    }

    delete m_flowCtrl;
    m_flowCtrl = nullptr;
}
//=======================================================================================================================
void TCrossStation::setNeighbourCS(TCsHighWay* ccHighway, TCsHighWay* cwHighway) { m_pCsHighWay->setCcCwHighWay(ccHighway, cwHighway); }
//=======================================================================================================================
void TCrossStation::initRbrgSlot(uint32_t highWayDirection, chi_interface::ENocDeviceType device, bool changeRingReservedJustForMe, bool changeRingResrvedJustForRing,
                                 uint32_t changeRingResrvedJustForRingId) {
    NetworkFlit* initFlit = new NetworkFlit();
    initFlit->valid = false;
    initFlit->changeRingReserved = true;
    initFlit->changeRingReservedJustForMe = changeRingReservedJustForMe;
    initFlit->changeRingReservedForCSID = m_pCsConfig->m_csId;
    initFlit->changeRingReservedJustForRing = changeRingResrvedJustForRing;
    initFlit->changeRingReservedForRingId = changeRingResrvedJustForRingId;
    for (uint32_t i = 0; i < chi_interface::DEVICE_TYPE_NUM; i++) {
        for (uint32_t j = 0; j < chi_interface::InfoNum; j++) {
            initFlit->changeRingCanUseFlagList[i][j] = false;
        }
    }

    if (device == chi_interface::RBRG) {
        initFlit->changeRingCanUseFlagList[chi_interface::RBRG][chi_interface::ThisDie] = true;
        initFlit->changeRingCanUseFlagList[chi_interface::RBRG][chi_interface::OtherDie] = true;
        initFlit->changeRingCanUseFlagList[chi_interface::RBRG][chi_interface::OtherChip] = true;
        initFlit->changeRingCanUseFlagList[chi_interface::RBRG][chi_interface::OtherChipByPa] = true;
    } else if (device == chi_interface::CPU) {
        initFlit->changeRingCanUseFlagList[chi_interface::CPU][chi_interface::ThisDie] = true;
        initFlit->changeRingCanUseFlagList[chi_interface::CPU][chi_interface::OtherDie] = true;
        initFlit->changeRingCanUseFlagList[chi_interface::CPU][chi_interface::OtherChip] = true;
        initFlit->changeRingCanUseFlagList[chi_interface::CPU][chi_interface::OtherChipByPa] = true;
    } else if (device == chi_interface::T_3DIO) {
        initFlit->changeRingCanUseFlagList[chi_interface::T_3DIO][chi_interface::ThisDie] = true;
        initFlit->changeRingCanUseFlagList[chi_interface::T_3DIO][chi_interface::OtherDie] = true;
        initFlit->changeRingCanUseFlagList[chi_interface::T_3DIO][chi_interface::OtherChip] = true;
        initFlit->changeRingCanUseFlagList[chi_interface::T_3DIO][chi_interface::OtherChipByPa] = true;
    } else if (device == chi_interface::COC || device == chi_interface::SLLC_D2U) {
        initFlit->is_sta_leaf_tagged = true;
        initFlit->changeRingCanUseFlagList[device][chi_interface::ThisDie] = true;
    } else {
        assert(0);
    }

    initFlit->outport_id = highWayDirection;
    initFlit->ready_time = 0;
    initFlit->Channel_type = m_channel;
    m_pCsHighWay->storeFlit(highWayDirection, initFlit);
}
//=======================================================================================================================
TNetworkInterface* TCrossStation::createNi(uint32_t direction, const std::string& portCfgPath) {
    assert(m_niList.at(direction - UP_PORT) == nullptr);
    TNetworkInterface* ni = new TNetworkInterface(m_moduleName + "_base_Ni_" + int_to_string(direction), this, m_channel, m_subChannel, direction, portCfgPath);
    m_niList.at(direction - UP_PORT) = ni;
    m_pCsHighWay->setLinkNi(m_niList.at(UP_DIRECTION), m_niList.at(DOWN_DIRECTION));

    return ni;
}
//=======================================================================================================================
TNetworkInterfaceRbrg* TCrossStation::createRbrgNi(uint32_t direction, const std::string& portCfgPath) {
    assert(m_niList.at(direction - UP_PORT) == nullptr);
    TNetworkInterfaceRbrg* ni = new TNetworkInterfaceRbrg(m_moduleName + "_RBRG_Ni_" + int_to_string(direction), this, m_channel, m_subChannel, direction, portCfgPath);
    m_niList.at(direction - UP_PORT) = ni;
    m_pCsHighWay->setLinkNi(m_niList.at(UP_DIRECTION), m_niList.at(DOWN_DIRECTION));

    return ni;
}
//=======================================================================================================================
void TCrossStation::perfStatSnapshot() {
    m_perfStatTotal["cc_out_valid"].push_back(m_pCsHighWay->m_highWayVailBusyList[CC_DIRECTION]);
    m_perfStatTotal["cw_out_valid"].push_back(m_pCsHighWay->m_highWayVailBusyList.at(CW_DIRECTION));
    m_perfStatTotal["cc_loop_cnt"].push_back(m_pCsHighWay->m_efailedPassCnt[CC_DIRECTION]);
    m_perfStatTotal["cw_loop_cnt"].push_back(m_pCsHighWay->m_efailedPassCnt.at(CW_DIRECTION));

    m_perfStatTotal["up_out"].push_back(m_pCsHighWay->m_niOutputCnt.at(UP_DIRECTION));
    m_perfStatTotal["up_out_cc"].push_back(m_pCsHighWay->m_niOutputDirCnt.at(UP_DIRECTION).at(CC_DIRECTION));
    m_perfStatTotal["up_out_cw"].push_back(m_pCsHighWay->m_niOutputDirCnt.at(UP_DIRECTION).at(CW_DIRECTION));
    m_perfStatTotal["up_out_fail"].push_back(m_pCsHighWay->m_outputFailCntList.at(UP_DIRECTION).at(CC_DIRECTION) + m_pCsHighWay->m_outputFailCntList.at(UP_DIRECTION).at(CW_DIRECTION));
    m_perfStatTotal["up_out_fail_cc"].push_back(m_pCsHighWay->m_outputFailCntList.at(UP_DIRECTION).at(CC_DIRECTION));
    m_perfStatTotal["up_out_fail_cw"].push_back(m_pCsHighWay->m_outputFailCntList.at(UP_DIRECTION).at(CW_DIRECTION));

    m_perfStatTotal["up_in"].push_back(m_pCsHighWay->m_niInputCnt.at(UP_DIRECTION));
    m_perfStatTotal["up_in_cc"].push_back(m_pCsHighWay->m_niInputDirCnt.at(UP_DIRECTION).at(CC_DIRECTION));
    m_perfStatTotal["up_in_cw"].push_back(m_pCsHighWay->m_niInputDirCnt.at(UP_DIRECTION).at(CW_DIRECTION));
    m_perfStatTotal["up_in_fail"].push_back(m_pCsHighWay->m_inputFailCntList.at(UP_DIRECTION).at(CC_DIRECTION) + m_pCsHighWay->m_inputFailCntList.at(UP_DIRECTION).at(CW_DIRECTION));
    m_perfStatTotal["up_in_fail_cc"].push_back(m_pCsHighWay->m_inputFailCntList.at(UP_DIRECTION).at(CC_DIRECTION));
    m_perfStatTotal["up_in_fail_cw"].push_back(m_pCsHighWay->m_inputFailCntList.at(UP_DIRECTION).at(CW_DIRECTION));

    m_perfStatTotal["up_l1_swap"].push_back(m_pCsHighWay->m_niSwapCntList.at(UP_DIRECTION));
    m_perfStatTotal["up_l2_swap"].push_back(m_pCsHighWay->m_niSecSwapCntList.at(UP_DIRECTION));
    m_perfStatTotal["up_l1_swap_change_route"].push_back(m_pCsHighWay->m_niSwapChangeRouCntList.at(UP_DIRECTION));

    m_perfStatTotal["dn_out"].push_back(m_pCsHighWay->m_niOutputCnt.at(DOWN_DIRECTION));
    m_perfStatTotal["dn_out_cc"].push_back(m_pCsHighWay->m_niOutputDirCnt.at(DOWN_DIRECTION).at(CC_DIRECTION));
    m_perfStatTotal["dn_out_cw"].push_back(m_pCsHighWay->m_niOutputDirCnt.at(DOWN_DIRECTION).at(CW_DIRECTION));
    m_perfStatTotal["dn_out_fail"].push_back(m_pCsHighWay->m_outputFailCntList.at(DOWN_DIRECTION).at(CC_DIRECTION) + m_pCsHighWay->m_outputFailCntList.at(DOWN_DIRECTION).at(CW_DIRECTION));
    m_perfStatTotal["dn_out_fail_cc"].push_back(m_pCsHighWay->m_outputFailCntList.at(DOWN_DIRECTION).at(CC_DIRECTION));
    m_perfStatTotal["dn_out_fail_cw"].push_back(m_pCsHighWay->m_outputFailCntList.at(DOWN_DIRECTION).at(CW_DIRECTION));

    m_perfStatTotal["dn_in"].push_back(m_pCsHighWay->m_niInputCnt.at(DOWN_DIRECTION));
    m_perfStatTotal["dn_in_cc"].push_back(m_pCsHighWay->m_niInputDirCnt.at(DOWN_DIRECTION).at(CC_DIRECTION));
    m_perfStatTotal["dn_in_cw"].push_back(m_pCsHighWay->m_niInputDirCnt.at(DOWN_DIRECTION).at(CW_DIRECTION));
    m_perfStatTotal["dn_in_fail"].push_back(m_pCsHighWay->m_inputFailCntList.at(DOWN_DIRECTION).at(CC_DIRECTION) + m_pCsHighWay->m_inputFailCntList.at(DOWN_DIRECTION).at(CW_DIRECTION));
    m_perfStatTotal["dn_in_fail_cc"].push_back(m_pCsHighWay->m_inputFailCntList.at(DOWN_DIRECTION).at(CC_DIRECTION));
    m_perfStatTotal["dn_in_fail_cw"].push_back(m_pCsHighWay->m_inputFailCntList.at(DOWN_DIRECTION).at(CW_DIRECTION));

    m_perfStatTotal["dn_l1_swap"].push_back(m_pCsHighWay->m_niSwapCntList.at(DOWN_DIRECTION));
    m_perfStatTotal["dn_l2_swap"].push_back(m_pCsHighWay->m_niSecSwapCntList.at(DOWN_DIRECTION));
    m_perfStatTotal["dn_l1_swap_change_route"].push_back(m_pCsHighWay->m_niSwapChangeRouCntList.at(DOWN_DIRECTION));

    uint64_t out_buf_occu;
    out_buf_occu = m_niList.at(UP_DIRECTION) == nullptr ? 0 : m_niList.at(UP_DIRECTION)->m_totalOutputBufOccu;
    m_perfStatTotal["up_out_buffer_occupy"].push_back(out_buf_occu);

    out_buf_occu = m_niList.at(DOWN_DIRECTION) == nullptr ? 0 : m_niList.at(DOWN_DIRECTION)->m_totalOutputBufOccu;
    m_perfStatTotal["dn_out_buffer_occupy"].push_back(out_buf_occu);

    uint64_t in_buf_occu_cc, in_buf_occu_cw;
    in_buf_occu_cc = m_niList.at(UP_DIRECTION) == nullptr ? 0 : m_niList.at(UP_DIRECTION)->m_totalInputBufOccu.at(CC_DIRECTION);
    in_buf_occu_cw = m_niList.at(UP_DIRECTION) == nullptr ? 0 : m_niList.at(UP_DIRECTION)->m_totalInputBufOccu.at(CW_DIRECTION);
    m_perfStatTotal["up_in_buffer_occupy"].push_back(in_buf_occu_cc + in_buf_occu_cw);
    m_perfStatTotal["up_in_buffer_occupy_cc"].push_back(in_buf_occu_cc);
    m_perfStatTotal["up_in_buffer_occupy_cw"].push_back(in_buf_occu_cw);

    in_buf_occu_cc = m_niList.at(DOWN_DIRECTION) == nullptr ? 0 : m_niList.at(DOWN_DIRECTION)->m_totalInputBufOccu.at(CC_DIRECTION);
    in_buf_occu_cw = m_niList.at(DOWN_DIRECTION) == nullptr ? 0 : m_niList.at(DOWN_DIRECTION)->m_totalInputBufOccu.at(CW_DIRECTION);
    m_perfStatTotal["dn_in_buffer_occupy"].push_back(in_buf_occu_cc + in_buf_occu_cw);
    m_perfStatTotal["dn_in_buffer_occupy_cc"].push_back(in_buf_occu_cc);
    m_perfStatTotal["dn_in_buffer_occupy_cw"].push_back(in_buf_occu_cw);

    uint32_t fcBlockCnt_CC, fcBlockCnt_CW;
    fcBlockCnt_CC = m_niList.at(UP_DIRECTION) == nullptr ? 0 : (m_niList.at(UP_DIRECTION)->m_injectFailCntAll.at(CC_DIRECTION) - m_niList.at(UP_DIRECTION)->m_injectFailCntNoFlowCtrl.at(CC_DIRECTION));
    fcBlockCnt_CW = m_niList.at(UP_DIRECTION) == nullptr ? 0 : (m_niList.at(UP_DIRECTION)->m_injectFailCntAll.at(CW_DIRECTION) - m_niList.at(UP_DIRECTION)->m_injectFailCntNoFlowCtrl.at(CW_DIRECTION));
    m_perfStatTotal["fcBlockCnt_CC_UP"].push_back(fcBlockCnt_CC);
    m_perfStatTotal["fcBlockCnt_CW_UP"].push_back(fcBlockCnt_CW);

    // interval stat vector
    for (auto& item : m_perfStatTotal) {
        auto& k = item.first;
        auto& v = item.second;
        if (v.size() == 1) {
            m_perfStatWindow[k].push_back(v.back());
        } else {
            uint64_t prev_val = v[v.size() - 2];
            m_perfStatWindow[k].push_back(v.back() - prev_val);
        }
    }

    // sample stat
    for (uint32_t dir = 0; dir < LOCAL_DIRECTION_NUM; dir++) {
        std::string prefix = (dir == UP_DIRECTION) ? "up" : "dn";
        uint64_t out_win_max, out_all_max;
        uint64_t in_win_max_cc, in_win_max_cw, in_win_max_sum;
        uint64_t in_all_max_cc, in_all_max_cw, in_all_max_sum;
        if (m_niList.at(dir) == nullptr) {
            out_win_max = 0;
            out_all_max = 0;

            in_win_max_cc = 0;
            in_win_max_cw = 0;
            in_win_max_sum = 0;
            in_all_max_cc = 0;
            in_all_max_cw = 0;
            in_all_max_sum = 0;
        } else {
            out_win_max = m_niList.at(dir)->m_windowMaxOutputBufOccu;
            m_niList.at(dir)->m_windowMaxOutputBufOccu = 0;
            out_all_max = m_niList.at(dir)->m_alltimeMaxOutputBufOccu;

            in_win_max_cc = m_niList.at(dir)->m_windowMaxInputBufOccu.at(CC_DIRECTION);
            in_win_max_cw = m_niList.at(dir)->m_windowMaxInputBufOccu.at(CW_DIRECTION);
            in_win_max_sum = m_niList.at(dir)->m_windowMaxInputBufOccuSum;
            m_niList.at(dir)->m_windowMaxInputBufOccu.at(CC_DIRECTION) = 0;
            m_niList.at(dir)->m_windowMaxInputBufOccu.at(CW_DIRECTION) = 0;
            m_niList.at(dir)->m_windowMaxInputBufOccuSum = 0;
            in_all_max_cc = m_niList.at(dir)->m_alltimeMaxInputBufOccu.at(CC_DIRECTION);
            in_all_max_cw = m_niList.at(dir)->m_alltimeMaxInputBufOccu.at(CW_DIRECTION);
            in_all_max_sum = m_niList.at(dir)->m_alltimeMaxInputBufOccuSum;
        }
        m_perfStatSample["window_" + prefix + "_out_buffer_max_occupy"].push_back(out_win_max);
        m_perfStatSample["alltime_" + prefix + "_out_buffer_max_occupy"].push_back(out_all_max);

        m_perfStatSample["window_" + prefix + "_in_buffer_max_occupy"].push_back(in_win_max_sum);
        m_perfStatSample["window_" + prefix + "_in_buffer_max_occupy_cc"].push_back(in_win_max_cc);
        m_perfStatSample["window_" + prefix + "_in_buffer_max_occupy_cw"].push_back(in_win_max_cw);
        m_perfStatSample["alltime_" + prefix + "_in_buffer_max_occupy"].push_back(in_all_max_sum);
        m_perfStatSample["alltime_" + prefix + "_in_buffer_max_occupy_cc"].push_back(in_all_max_cc);
        m_perfStatSample["alltime_" + prefix + "_in_buffer_max_occupy_cw"].push_back(in_all_max_cw);
    }
}
//===============================================================================================================
void TCrossStation::printTotalPerfLog(uint64_t cycle) {
    if (cycle == 0) return;
    double ns = g_soc_time;
    uint32_t chipId = m_pBelongRing->m_pSocCfg->m_chipId;
    uint32_t dieId = m_pBelongRing->m_pSocCfg->m_dieId;
    uint32_t ringId = m_pBelongRing->m_id;
    uint32_t channel = static_cast<uint32_t>(m_pBelongRing->m_channel);
    uint32_t subChannel = m_pBelongRing->m_subChannel;

    TNetworkInterfaceBase* upNi = m_niList.at(UP_DIRECTION);
    TNetworkInterfaceBase* dnNi = m_niList.at(DOWN_DIRECTION);

    std::string upPart, dnPart;
    if (upNi == nullptr) {
        upPart = "NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA";
    } else {
        std::string upId = (upNi->m_portId == 0xFFFFFFFF) ? "NA" : fmt::format("0x{:x}", upNi->m_portId);
        std::string upType = (upNi->m_portId == 0xFFFFFFFF) ? "RBRG" : deviceTypeToString(upNi->getDeviceType());
        upPart = fmt::format("{},{},{},{},{},{},{},{},{:.2f},{},{},{},{},{},{},{},{:.2f},{:.2f},{:.2f},{},{},{},{},{},{},{},{}",
            upId, upType,
            m_perfStatTotal["up_out"].back(), m_perfStatTotal["up_out_cc"].back(), m_perfStatTotal["up_out_cw"].back(),
            m_perfStatTotal["up_out_fail"].back(), m_perfStatTotal["up_out_fail_cc"].back(), m_perfStatTotal["up_out_fail_cw"].back(),
            (double)m_perfStatTotal["up_out_buffer_occupy"].back() / cycle, m_perfStatSample["alltime_up_out_buffer_max_occupy"].back(),
            m_perfStatTotal["up_in"].back(), m_perfStatTotal["up_in_cc"].back(), m_perfStatTotal["up_in_cw"].back(),
            m_perfStatTotal["up_in_fail"].back(), m_perfStatTotal["up_in_fail_cc"].back(), m_perfStatTotal["up_in_fail_cw"].back(),
            (double)m_perfStatTotal["up_in_buffer_occupy"].back() / cycle, (double)m_perfStatTotal["up_in_buffer_occupy_cc"].back() / cycle,
            (double)m_perfStatTotal["up_in_buffer_occupy_cw"].back() / cycle, m_perfStatSample["alltime_up_in_buffer_max_occupy"].back(),
            m_perfStatSample["alltime_up_in_buffer_max_occupy_cc"].back(), m_perfStatSample["alltime_up_in_buffer_max_occupy_cw"].back(),
            m_perfStatTotal["up_l1_swap"].back(), m_perfStatTotal["up_l2_swap"].back(), m_perfStatTotal["up_l1_swap_change_route"].back(),
            m_perfStatTotal["fcBlockCnt_CC_UP"].back(),m_perfStatTotal["fcBlockCnt_CW_UP"].back());
    }
    if (dnNi == nullptr) {
        dnPart = "NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA";
    } else {
        std::string dnId = (dnNi->m_portId == 0xFFFFFFFF) ? "NA" : fmt::format("0x{:x}", dnNi->m_portId);
        std::string dnType = (dnNi->m_portId == 0xFFFFFFFF) ? "RBRG" : deviceTypeToString(dnNi->getDeviceType());
        dnPart = fmt::format("{},{},{},{},{},{},{},{},{:.2f},{},{},{},{},{},{},{},{:.2f},{:.2f},{:.2f},{},{},{},{},{},{}",
            dnId, dnType,
            m_perfStatTotal["dn_out"].back(), m_perfStatTotal["dn_out_cc"].back(), m_perfStatTotal["dn_out_cw"].back(),
            m_perfStatTotal["dn_out_fail"].back(), m_perfStatTotal["dn_out_fail_cc"].back(), m_perfStatTotal["dn_out_fail_cw"].back(),
            (double)m_perfStatTotal["dn_out_buffer_occupy"].back() / cycle, m_perfStatSample["alltime_dn_out_buffer_max_occupy"].back(),
            m_perfStatTotal["dn_in"].back(), m_perfStatTotal["dn_in_cc"].back(), m_perfStatTotal["dn_in_cw"].back(),
            m_perfStatTotal["dn_in_fail"].back(), m_perfStatTotal["dn_in_fail_cc"].back(), m_perfStatTotal["dn_in_fail_cw"].back(),
            (double)m_perfStatTotal["dn_in_buffer_occupy"].back() / cycle, (double)m_perfStatTotal["dn_in_buffer_occupy_cc"].back() / cycle,
            (double)m_perfStatTotal["dn_in_buffer_occupy_cw"].back() / cycle, m_perfStatSample["alltime_dn_in_buffer_max_occupy"].back(),
            m_perfStatSample["alltime_dn_in_buffer_max_occupy_cc"].back(), m_perfStatSample["alltime_dn_in_buffer_max_occupy_cw"].back(),
            m_perfStatTotal["dn_l1_swap"].back(), m_perfStatTotal["dn_l2_swap"].back(), m_perfStatTotal["dn_l1_swap_change_route"].back());
    }

    ESL_LOG_INFO(m_pBelongRing->m_perfLogger, "{:.2f},{},TOTAL,{},{},{},{},{},{},{},{},{},{},{}",
        ns, cycle, chipId, dieId, ringId, channel, subChannel, m_csId,
        m_perfStatTotal["cc_out_valid"].back(), m_perfStatTotal["cw_out_valid"].back(),
        m_perfStatTotal["cc_loop_cnt"].back(), m_perfStatTotal["cw_loop_cnt"].back(), upPart + "," + dnPart);
}
//===============================================================================================================
void TCrossStation::printIntervalPerfLog(uint64_t cycle, uint64_t cur_cycle) {
    if (cycle == 0) return;
    double ns = g_soc_time;
    uint32_t chipId = m_pBelongRing->m_pSocCfg->m_chipId;
    uint32_t dieId = m_pBelongRing->m_pSocCfg->m_dieId;
    uint32_t ringId = m_pBelongRing->m_id;
    uint32_t channel = static_cast<uint32_t>(m_pBelongRing->m_channel);
    uint32_t subChannel = m_pBelongRing->m_subChannel;

    TNetworkInterfaceBase* upNi = m_niList.at(UP_DIRECTION);
    TNetworkInterfaceBase* dnNi = m_niList.at(DOWN_DIRECTION);

    std::string upPart, dnPart;
    if (upNi == nullptr) {
        upPart = "NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA";
    } else {
        std::string upId = (upNi->m_portId == 0xFFFFFFFF) ? "NA" : fmt::format("0x{:x}", upNi->m_portId);
        std::string upType = (upNi->m_portId == 0xFFFFFFFF) ? "RBRG" : deviceTypeToString(upNi->getDeviceType());
        upPart = fmt::format("{},{},{},{},{},{},{},{},{:.2f},{},{},{},{},{},{},{},{:.2f},{:.2f},{:.2f},{},{},{},{},{},{},{},{}",
            upId, upType,
            m_perfStatWindow["up_out"].back(), m_perfStatWindow["up_out_cc"].back(), m_perfStatWindow["up_out_cw"].back(),
            m_perfStatWindow["up_out_fail"].back(), m_perfStatWindow["up_out_fail_cc"].back(), m_perfStatWindow["up_out_fail_cw"].back(),
            (double)m_perfStatWindow["up_out_buffer_occupy"].back() / cycle, m_perfStatSample["window_up_out_buffer_max_occupy"].back(),
            m_perfStatWindow["up_in"].back(), m_perfStatWindow["up_in_cc"].back(), m_perfStatWindow["up_in_cw"].back(),
            m_perfStatWindow["up_in_fail"].back(), m_perfStatWindow["up_in_fail_cc"].back(), m_perfStatWindow["up_in_fail_cw"].back(),
            (double)m_perfStatWindow["up_in_buffer_occupy"].back() / cycle, (double)m_perfStatWindow["up_in_buffer_occupy_cc"].back() / cycle,
            (double)m_perfStatWindow["up_in_buffer_occupy_cw"].back() / cycle, m_perfStatSample["window_up_in_buffer_max_occupy"].back(),
            m_perfStatSample["window_up_in_buffer_max_occupy_cc"].back(), m_perfStatSample["window_up_in_buffer_max_occupy_cw"].back(),
            m_perfStatWindow["up_l1_swap"].back(), m_perfStatWindow["up_l2_swap"].back(), m_perfStatWindow["up_l1_swap_change_route"].back(),
            m_perfStatWindow["fcBlockCnt_CC_UP"].back(), m_perfStatWindow["fcBlockCnt_CC_UP"].back());
    }

    if (dnNi == nullptr) {
        dnPart = "NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA,NA";
    } else {
        std::string dnId = (dnNi->m_portId == 0xFFFFFFFF) ? "NA" : fmt::format("0x{:x}", dnNi->m_portId);
        std::string dnType = (dnNi->m_portId == 0xFFFFFFFF) ? "RBRG" : deviceTypeToString(dnNi->getDeviceType());
        dnPart = fmt::format("{},{},{},{},{},{},{},{},{:.2f},{},{},{},{},{},{},{},{:.2f},{:.2f},{:.2f},{},{},{},{},{},{}",
            dnId, dnType,
            m_perfStatWindow["dn_out"].back(), m_perfStatWindow["dn_out_cc"].back(), m_perfStatWindow["dn_out_cw"].back(),
            m_perfStatWindow["dn_out_fail"].back(), m_perfStatWindow["dn_out_fail_cc"].back(), m_perfStatWindow["dn_out_fail_cw"].back(),
            (double)m_perfStatWindow["dn_out_buffer_occupy"].back() / cycle, m_perfStatSample["window_dn_out_buffer_max_occupy"].back(),
            m_perfStatWindow["dn_in"].back(), m_perfStatWindow["dn_in_cc"].back(), m_perfStatWindow["dn_in_cw"].back(),
            m_perfStatWindow["dn_in_fail"].back(), m_perfStatWindow["dn_in_fail_cc"].back(), m_perfStatWindow["dn_in_fail_cw"].back(),
            (double)m_perfStatWindow["dn_in_buffer_occupy"].back() / cycle, (double)m_perfStatWindow["dn_in_buffer_occupy_cc"].back() / cycle,
            (double)m_perfStatWindow["dn_in_buffer_occupy_cw"].back() / cycle, m_perfStatSample["window_dn_in_buffer_max_occupy"].back(),
            m_perfStatSample["window_dn_in_buffer_max_occupy_cc"].back(), m_perfStatSample["window_dn_in_buffer_max_occupy_cw"].back(),
            m_perfStatWindow["dn_l1_swap"].back(), m_perfStatWindow["dn_l2_swap"].back(), m_perfStatWindow["dn_l1_swap_change_route"].back());
    }

    ESL_LOG_INFO(m_pBelongRing->m_perfLogger, "{:.2f},{},WINDOW,{},{},{},{},{},{},{},{},{},{},{}",
        ns, cur_cycle, chipId, dieId, ringId, channel, subChannel, m_csId,
        m_perfStatWindow["cc_out_valid"].back(), m_perfStatWindow["cw_out_valid"].back(),
        m_perfStatWindow["cc_loop_cnt"].back(), m_perfStatWindow["cw_loop_cnt"].back(), upPart + "," + dnPart);

    NOC_POWER_INFO power_info;
    power_info.chip_id = m_pCsConfig->m_pSocCfg->m_chipId;
    power_info.die_id = m_pCsConfig->m_pSocCfg->m_dieId;
    power_info.ring_id = m_pBelongRing->m_id;
    power_info.cs_id = m_csId;
    power_info.cc_irs_num = m_pBelongRing->getNextNodeLatency(m_csId, CC_DIRECTION);
    power_info.cw_irs_num = m_pBelongRing->getNextNodeLatency(m_csId, CW_DIRECTION);
    power_info.chnl_type = static_cast<PMC_NOC_CHANNEL_TYPE>(m_channel);
    power_info.cc_out_num = m_perfStatWindow["cc_out_valid"].back();
    power_info.cc_out_valid_num = m_perfStatWindow["cc_out_valid"].back();
    power_info.cw_out_num = m_perfStatWindow["cw_out_valid"].back();
    power_info.cw_out_valid_num = m_perfStatWindow["cw_out_valid"].back();
    power_info.up_out_succ_num = m_perfStatWindow["up_out"].back();
    power_info.down_out_succ_num = m_perfStatWindow["dn_out"].back();
    power_info.up_in_succ_num = m_perfStatWindow["up_in"].back();
    power_info.down_in_succ_num = m_perfStatWindow["dn_in"].back();
    power_info.up_is_rbrg = 0;
    power_info.down_is_rbrg = 0;
    if (m_pCsConfig->m_pSocCfg->m_dieType == soc_platform::DIE_TYPE::AI_BOTTOM_DIE) {
        POWER_MONITOR::get_instance()->push_noc_power_info(std::round(cur_cycle * 1.0 / m_pCsConfig->m_pSocCfg->m_nocFrequency),
        std::round(SPD_LOGGER::esl_log::get_interval("RingPerf") * m_pCsConfig->m_pSocCfg->m_nocFrequency), power_info);
    } else if (m_pCsConfig->m_pSocCfg->m_dieType == soc_platform::DIE_TYPE::AI_TOP_DIE) {
        POWER_MONITOR::get_instance()->push_topdie_noc_power_info(std::round(cur_cycle * 1.0 / m_pCsConfig->m_pSocCfg->m_nocFrequency),
        std::round(SPD_LOGGER::esl_log::get_interval("RingPerf") * m_pCsConfig->m_pSocCfg->m_nocFrequency), power_info);
    }
}

//=======================================================================================================================
// flow ctrl begin
//=======================================================================================================================
    void TCrossStation::setUpNiFlowCtrl(uint64_t upmask, uint64_t downmask, uint32_t rate, uint32_t window, uint32_t timeout)
    {
        m_pCsConfig->m_upNiflowCtrlEn = true;
        m_pCsConfig->m_upNiflowCtrlTableUpMask = upmask;
        m_pCsConfig->m_upNiflowCtrlTableDownMask = downmask;
        m_pCsConfig->m_upNiflowCtrlRate = rate;
        m_pCsConfig->m_upNiflowCtrlCntWindow = window;
        m_pCsConfig->m_upNiflowCtrlTimeOutLine = timeout;
    }
//=======================================================================================================================
    void TCrossStation::setDownNiFlowCtrl(uint64_t upmask, uint64_t downmask, uint32_t rate, uint32_t window, uint32_t timeout)
    {
        m_pCsConfig->m_downNiflowCtrlEn = true;
        m_pCsConfig->m_downNiflowCtrlTableUpMask = upmask;
        m_pCsConfig->m_downNiflowCtrlTableDownMask = downmask;
        m_pCsConfig->m_downNiflowCtrlRate = rate;
        m_pCsConfig->m_downNiflowCtrlCntWindow = window;
        m_pCsConfig->m_downNiflowCtrlTimeOutLine = timeout;
    }
//=======================================================================================================================
// flow ctrl end
//=======================================================================================================================
//===============================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================

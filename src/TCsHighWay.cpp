/* $$$!!Warning: Huawei key information asset. No spread without permission.$$$ */
/* CODEMARK:RKeR1B8WMAfemkt1tTDGp4eOEddgxKn4NOPmdw0w+6Q3n1pxgDEX+kGBiRV20e1NKuLwOh60qWwx
7DOUvTqsDvrq/dE8ffW/PWwRCL3YmtlMyfxpAUih8AM/wLP033RA1IpTc25Ez5kBG4blUNBIrpC7
7EVMlh5UuysAQO4V7rvlBloo1nKXHiirVqsytCRI4VItwyJS/YGlrUhoHE3JEpSTM9WdNl4nY9Xw
nW3XW8ltRpUpEoZnMcJBal48mAo3lt6v7mCyh12mNcVwbOLXyznX1VeWze/Ije+iXLAXkwefPRAP
jH4Arb+eTzTAbOsI# */
/* $$$!!Warning: Deleting or modifying the preceding information is prohibited.$$$ */
//=======================================================================================================================
/*
 * TCsHighWay.cpp
 *
 *  Author	  : huangsibo
 *  Created on: Sep 19, 2020
 */
//=======================================================================================================================
#include "TCsHighWay.h"

#include <cassert>

#include "FlowControlUnit.h"
#include "TCrossStation.h"
#include "TCsConfig.h"
#include "TDaw.h++"
#include "TMultiRing.h"
#include "TNetwork.h"
#include "TNetworkInterfaceBase.h"
#include "TPortConfig.h"
#include "TReserveState.h"
#include "TRing.h"
#include "TRingConfig.h"
#include "chi_ring_common.h"
//=======================================================================================================================
namespace totem_v2_chi_ring {
//=======================================================================================================================
TCsHighWay::TCsHighWay(std::string moduleName, TCrossStation *csTop, uint32_t ccOutLatency, uint32_t cwOutLatency) {
    // TODO Auto-generated constructor stub
    m_moduleName = moduleName;
    m_pBelongCS = csTop;

    m_linkNi.clear();

    m_specialStructForOneCycleLatency = false;

    uint32_t ccInLatency = cwOutLatency;
    uint32_t cwInLatency = ccOutLatency;

    m_efailedPassCnt.resize(HIGHWAY_DIRECTION_NUM, 0);

    m_input_fail_cycle_list.clear();
    m_input_fail_cycle_list.resize(HIGHWAY_DIRECTION_NUM);
    m_input_fail_cycle_list.at(CC_DIRECTION).reserve(m_pBelongCS->m_pBelongRing->m_pRingConfig->m_dyn_leaf_tag_monitor_window);
    m_input_fail_cycle_list.at(CW_DIRECTION).reserve(m_pBelongCS->m_pBelongRing->m_pRingConfig->m_dyn_leaf_tag_monitor_window);
    m_dyn_leaf_tag_th.clear();
    m_dyn_leaf_tag_th.push_back(0);
    for (int i = 0; i < m_pBelongCS->m_pBelongRing->m_pRingConfig->m_dyn_leaf_tag_th.size(); i++) {
        m_dyn_leaf_tag_th.push_back(m_pBelongCS->m_pBelongRing->m_pRingConfig->m_dyn_leaf_tag_th.at(i));
    }
    m_dyn_leaf_tag_num.clear();
    m_dyn_leaf_tag_num.push_back(0);
    for (int i = 0; i < m_pBelongCS->m_pBelongRing->m_pRingConfig->m_dyn_leaf_tag_num.size(); i++) {
        m_dyn_leaf_tag_num.push_back(m_pBelongCS->m_pBelongRing->m_pRingConfig->m_dyn_leaf_tag_num.at(i));
    }
    m_dyn_leaf_tag_curr_lvl.clear();
    m_dyn_leaf_tag_curr_lvl.resize(HIGHWAY_DIRECTION_NUM, 0);
    m_dyn_leaf_tag_curr_num.clear();
    m_dyn_leaf_tag_curr_num.resize(HIGHWAY_DIRECTION_NUM, 0);

    m_highWayBuf.clear();
    m_highWayBuf.resize(HIGHWAY_DIRECTION_NUM);
    m_highWayBuf.at(CC_DIRECTION).set_capacity(ccInLatency + 1);  // cc
    m_highWayBuf.at(CW_DIRECTION).set_capacity(cwInLatency + 1);  // cw

    m_inLatency.clear();
    m_inLatency.resize(HIGHWAY_DIRECTION_NUM);
    m_inLatency.at(CC_DIRECTION) = ccInLatency;
    m_inLatency.at(CW_DIRECTION) = cwInLatency;

    m_outLatency.clear();
    m_outLatency.resize(HIGHWAY_DIRECTION_NUM);
    m_outLatency.at(CC_DIRECTION) = ccOutLatency;
    m_outLatency.at(CW_DIRECTION) = cwOutLatency;

    m_sendFlit.clear();
    m_sendFlit.resize(HIGHWAY_DIRECTION_NUM, nullptr);

    m_neighbourHighWay.clear();
    m_neighbourHighWay.resize(HIGHWAY_DIRECTION_NUM, nullptr);

    m_localInputTokenList.clear();
    m_localInputTokenList.resize(HIGHWAY_DIRECTION_NUM, UP_DIRECTION);

    m_directToNi.clear();
    m_directToNi.resize(LOCAL_DIRECTION_NUM);

    m_localNiNum = 0;

    m_isSwapRR = false;
    m_haveItag = false;

    m_ringTime_work = 0.0;
    m_ringTime_xfer = 0.0;

    m_sendFlitFlag.clear();
    m_sendFlitFlag.resize(HIGHWAY_DIRECTION_NUM, false);

    m_highWayBusyList.clear();
    m_highWayBusyList.resize(HIGHWAY_DIRECTION_NUM, 0);

    m_niInputCnt.clear();
    m_niInputCnt.resize(LOCAL_DIRECTION_NUM, 0);

    m_niInputDirCnt.clear();
    m_niInputDirCnt.resize(LOCAL_DIRECTION_NUM);
    for (uint32_t i = 0; i < LOCAL_DIRECTION_NUM; i++) {
        m_niInputDirCnt.at(i).resize(HIGHWAY_DIRECTION_NUM, 0);
    }

    m_niOutputCnt.clear();
    m_niOutputCnt.resize(LOCAL_DIRECTION_NUM, 0);

    m_niOutputDirCnt.clear();
    m_niOutputDirCnt.resize(LOCAL_DIRECTION_NUM);

    for (uint32_t i = 0; i < LOCAL_DIRECTION_NUM; i++) {
        m_niOutputDirCnt.at(i).resize(HIGHWAY_DIRECTION_NUM, 0);
    }

    m_highWayVailBusyList.clear();
    m_highWayVailBusyList.resize(HIGHWAY_DIRECTION_NUM, 0);

    m_inputFailCntList.clear();
    m_inputFailCntList.resize(LOCAL_DIRECTION_NUM);
    for (int i = 0; i < LOCAL_DIRECTION_NUM; i++) {
        m_inputFailCntList.at(i).resize(HIGHWAY_DIRECTION_NUM, 0);
    }

    m_outputFailCntList.clear();
    m_outputFailCntList.resize(LOCAL_DIRECTION_NUM);
    for (int i = 0; i < LOCAL_DIRECTION_NUM; i++) {
        m_outputFailCntList.at(i).resize(HIGHWAY_DIRECTION_NUM, 0);
    }

    m_niSwapCntList.clear();
    m_niSwapCntList.resize(LOCAL_DIRECTION_NUM, 0);
    m_niSecSwapCntList.clear();
    m_niSecSwapCntList.resize(LOCAL_DIRECTION_NUM, 0);
    m_niSwapChangeRouCntList.clear();
    m_niSwapChangeRouCntList.resize(LOCAL_DIRECTION_NUM, 0);

    m_hasOutputFlit.assign(HIGHWAY_DIRECTION_NUM, false);

    m_highWayFcBuf.clear();
    m_highWayFcBuf.resize(HIGHWAY_DIRECTION_NUM);
    m_highWayFcBuf.at(CC_DIRECTION).set_capacity(ccInLatency*2 + 1); // cc
    m_highWayFcBuf.at(CW_DIRECTION).set_capacity(cwInLatency*2 + 1); // cw
    m_sendFlowCtrl.clear();
    m_sendFlowCtrl.resize(HIGHWAY_DIRECTION_NUM, nullptr);
    m_sendFlowCtrlFlag.clear();
    m_sendFlowCtrlFlag.resize(HIGHWAY_DIRECTION_NUM, false);
    m_ejectFailCntList.clear();
    m_ejectFailCntList.resize(LOCAL_DIRECTION_NUM, 0);
    m_ejectFailCntOldList.clear();
    m_ejectFailCntOldList.resize(LOCAL_DIRECTION_NUM, 0);
    m_secSwapRouCntList.clear();
    m_secSwapRouCntList.resize(LOCAL_DIRECTION_NUM, 0);
    m_niSwapChangeRouCntOldList.clear();
    m_niSwapChangeRouCntOldList.resize(LOCAL_DIRECTION_NUM, 0);
    m_highWayBusyOldList.clear();
    m_highWayBusyOldList.resize(HIGHWAY_DIRECTION_NUM, 0);
    m_highWayVailBusyOldList.clear();
    m_highWayVailBusyOldList.resize(HIGHWAY_DIRECTION_NUM, 0);
    m_niSwapCntOldList.clear();
    m_niSwapCntOldList.resize(LOCAL_DIRECTION_NUM, 0);
    m_niSecSwapCntOldList.clear();
    m_niSecSwapCntOldList.resize(LOCAL_DIRECTION_NUM, 0);
    m_niSwapChangeRouCntOldList.clear();
    m_niSwapChangeRouCntOldList.resize(LOCAL_DIRECTION_NUM, 0);
    m_secSwapRouCntOldList.clear();
    m_secSwapRouCntOldList.resize(LOCAL_DIRECTION_NUM, 0);
}
// input begin
bool TCsHighWay::isHighwayEmpty(HighwayDirection direction) { return m_sendFlit[direction] == nullptr; }
// input end
//=======================================================================================================================
NetworkFlit *TCsHighWay::getFlit(unsigned direction) {
    if (m_highWayBuf.at(direction).empty() || m_highWayBuf.at(direction).at(0)->ready_time > m_pBelongCS->m_currentTime) {
        return nullptr;
    }

    NetworkFlit *flit = m_highWayBuf.at(direction).at(0);
    m_highWayBuf.at(direction).pop_front();

    return flit;
}
//=======================================================================================================================
void TCsHighWay::setCcCwHighWay(TCsHighWay *cc, TCsHighWay *cw) {
    m_neighbourHighWay.at(CC_DIRECTION) = cc;
    m_neighbourHighWay.at(CW_DIRECTION) = cw;
    return;
}
//=======================================================================================================================
void TCsHighWay::setLinkNi(TNetworkInterfaceBase *upNi, TNetworkInterfaceBase *downNi) {
    m_linkNi.clear();
    m_localNiNum = 0;

    m_linkNi.push_back(upNi);
    if (upNi != nullptr) {
        m_localNiNum++;
    }

    m_linkNi.push_back(downNi);
    if (downNi != nullptr) {
        m_localNiNum++;
    }
}
//=======================================================================================================================
void TCsHighWay::arbitration() {
    for (unsigned i = 0; i < LOCAL_DIRECTION_NUM; i++) {
        m_directToNi.at(i) = ALLOW_DIRECT;
    }

    for (unsigned hw_dir = 0; hw_dir < HIGHWAY_DIRECTION_NUM; hw_dir++) {
        m_sendFlit.at(hw_dir) = getFlit(hw_dir);
        if (m_sendFlit.at(hw_dir) != nullptr) {
            NetworkFlit *&flit = m_sendFlit.at(hw_dir);
            bool isInitTgt = false;
            if (isTgtCs(flit, isInitTgt) && isInitTgt) {
                flit->looped_times++;
                ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} can send to local : {:d} .flit : {}.", m_pBelongCS->m_currentTime, m_moduleName, flit->outport_id, *flit);
            }
        }
    }
    m_hasOutputFlit.assign(HIGHWAY_DIRECTION_NUM, false);
    for (unsigned i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
        NetworkFlit *flit = m_sendFlit.at(i);
        if (flit != nullptr && flit->valid && isLocalPort(flit->outport_id)) {
            m_hasOutputFlit.at(i) = true;
        }
    }
    updateMergeInfo();

    // consider Uturn first
    if (m_pBelongCS->m_pCsConfig->m_isUturn) {
        tryUTurn();
        // uturn node should not connect to other device
        return;
    }
    // then do normal process
    if (m_pBelongCS->m_pCsConfig->m_canInsertAfterRemove || m_pBelongCS->m_pCsConfig->m_directConnect) {
        for (unsigned i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
            tryWayToLocal(i);
        }
    }
    for (unsigned i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
        tryItagProcess(i);
    }
    for (unsigned i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
        tryLocalToWay(i);
    }
    if (!(m_pBelongCS->m_pCsConfig->m_canInsertAfterRemove || m_pBelongCS->m_pCsConfig->m_directConnect)) {
        for (unsigned i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
            tryWayToLocal(i);
        }
    }
}
//=======================================================================================================================
bool TCsHighWay::isDmtSplit(uint32_t outputId, NetworkFlit *flit) {
    if (!flit->m_isDmtBroadCast) return false;

    if (m_linkNi.at(outputId - UP_PORT)->m_nocDeviceType == chi_interface::RBRG) {
        if (m_pBelongCS->m_pBelongRing->m_top->dmt_split_at_ringBridge_optimization) {
            //if m_onceSecSwapFlag, it is de-routed to main ring, and main ring could send this flit
            //into other ring first, so we can not split it in other ring
            if (flit->m_nocRouterInfo.m_onceSecSwapFlag) return false;
            //do not split when it is in swap state
            if (m_linkNi.at(outputId - UP_PORT)->m_l1SwapState) return false;
            if (!m_pBelongCS->m_pBelongRing->m_top->isPortConnectToRing(flit->m_otherTgtIdOnThisDie, m_pBelongCS->m_pBelongRing->m_id)) {
                return false;
            }
            return true;
        } else {
            return false;
        }
    } else {
        return true;
    }
}
//=======================================================================================================================
void TCsHighWay::tryWayToLocal(unsigned direction) {
    if (m_localNiNum == 0) {
        return;
    }

    if (m_sendFlit.at(direction) == nullptr) {
        return;
    }

    NetworkFlit *&CurFlit = m_sendFlit.at(direction);
    if (!CurFlit->valid) {
        return;
    }

    uint32_t outputId = CurFlit->outport_id;
    if (!isLocalPort(outputId)) {
        return;
    }

    TNetworkInterfaceBase *tgtNI = m_linkNi.at(outputId - UP_PORT);

    if (tgtNI->getPortConfig()->m_ejectCbusyEn) {
        if (tgtNI->m_ejectFailWindowCnt > 0) {
            auto socCfg = m_pBelongCS->m_pBelongRing->m_pSocCfg;

            if (socCfg->m_globalFlowCtlRingEnable && tgtNI->m_ejectCbusy > 0) {
                auto *fcu = static_cast<soc_platform::FlowControlUnit *>(socCfg->m_flowCtlUnit);
                fcu->writeNocStatus(m_pBelongCS->m_pBelongRing->m_moduleName, m_pBelongCS->m_currentTime, socCfg->m_nocClkPeriod, tgtNI->m_ejectCbusy);

                ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} send a cbusy to ni direction : {:d} . cbusy level :  {:d}.", m_pBelongCS->m_currentTime, m_moduleName,
                               outputId - UP_PORT, tgtNI->m_ejectCbusy);
            }
        }
    }

    NetworkFlit *candidateFlit = tgtNI->peekCandidate(direction);
    if (!(tgtNI->m_l1SwapState) || ((direction == tgtNI->m_l1SwapCurrDirection) && (tgtNI->getPortConfig()->m_maxSplitNum < 2)) ||
        ((tgtNI->getPortConfig()->m_maxSplitNum >= 2) && (candidateFlit != nullptr) &&
         (m_pBelongCS->isSameDirection(candidateFlit->outport_id, direction) || tgtNI->m_nocDeviceType == chi_interface::SLLC_D2D || tgtNI->m_nocDeviceType == chi_interface::SLLC_D2U))) {
        //can send flit to local
        if (canSendFlitToLocal(CurFlit, tgtNI, direction)) {
            if (tgtNI->getPortConfig()->m_ejectCbusyEn && CurFlit->Datflit != nullptr) {
                if (tgtNI->m_ejectCbusy > CurFlit->Datflit->flit_cbusy) {
                    ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} mark a higher cbusy value={:d} to Dat flit.", m_pBelongCS->m_currentTime, m_moduleName, tgtNI->m_ejectCbusy);
                    CurFlit->Datflit->flit_cbusy = tgtNI->m_ejectCbusy;
                    CurFlit->Datflit->flit_cbusy_src = CBUSY_SRC_NOC_RB;
                }
            }
            if (tgtNI->getPortConfig()->m_ejectCbusyEn && CurFlit->Rspflit != nullptr) {
                uint32_t tmp_cbusy = tgtNI->m_ejectCbusy;
                uint32_t csIdTmp = tgtNI->m_csId;
                for (auto sub_channel = 0; sub_channel < tgtNI->m_pBelongRing->m_pRing->sub_channel_cnt[Dat_CHANNEL]; sub_channel++) {
                    uint32_t dataEjectCbusy = tgtNI->m_pBelongRing->m_pRing->m_networkList[Dat_CHANNEL][sub_channel]->m_csList[csIdTmp]->m_pCsHighWay->m_linkNi.at(outputId - UP_PORT)->m_ejectCbusy;
                    tmp_cbusy = tmp_cbusy > dataEjectCbusy ? tmp_cbusy : dataEjectCbusy;
                    assert(tmp_cbusy <= 3 && "cbusy level should be in the range of 0 (free) to 3 (serious).");
                }
                if (tmp_cbusy > CurFlit->Rspflit->flit_cbusy) {
                    ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} mark a higher cbusy value={:d} to Rsp flit.", m_pBelongCS->m_currentTime, m_moduleName, tgtNI->m_ejectCbusy);
                    CurFlit->Rspflit->flit_cbusy = tmp_cbusy;
                    CurFlit->Rspflit->flit_cbusy_src = CBUSY_SRC_NOC_RB;
                }
            }

            if (CurFlit->m_isMultiCast) {
                assert(CurFlit->Datflit != nullptr && "just dat support multicast");
                NetworkFlit *newFlit = new NetworkFlit(*CurFlit);  //since the flit has to be split into two flits, we create a new one
                newFlit->injectTimeFromDevice = CurFlit->injectTimeFromDevice;
                newFlit->flitID = m_pBelongCS->m_pBelongRing->getFlitId();
                newFlit->ready_time = m_pBelongCS->m_currentTime + tgtNI->getPortConfig()->m_outLatency - 1;

                std::vector<std::vector<uint32_t>> newTgt;
                std::vector<std::vector<uint32_t>> newTxn;
                std::vector<std::vector<TSmmuTimeStamp *>> newStamp;
                newTgt.resize(newFlit->m_multiCastGrpNum);
                newTxn.resize(newFlit->m_multiCastGrpNum);
                newStamp.resize(newFlit->m_multiCastGrpNum);

                if (tgtNI->m_nocDeviceType == chi_interface::RBRG) {
                    if (newFlit->m_nocRouterInfo.m_secSwapFlag) {
                        CurFlit->m_tgtCs = 0;
                    } else {
                        m_pBelongCS->m_pBelongRing->m_top->clearThisRingTgtCs(m_pBelongCS->m_channel, m_pBelongCS->m_pBelongRing->m_id, tgtNI->m_rbrgNi->m_ringId, CurFlit->m_tgtCs,
                                                                              CurFlit->m_multiCastGrpNum, CurFlit->m_pCoreMultiTgt, CurFlit->m_pCoreMultiTxnId, CurFlit->m_pCoreMultiTimestamp, &newTgt,
                                                                              &newTxn, &newStamp);
                    }
                } else {
                    ClrBitValue(CurFlit->m_tgtCs, m_pBelongCS->m_csId);
                    m_pBelongCS->m_pBelongRing->m_top->clearCoreList(m_pBelongCS->m_channel, m_pBelongCS->m_pBelongRing->m_id, m_pBelongCS->m_csId, outputId, newFlit->Datflit->flit_tgtid,
                                                                     newFlit->Datflit->flit_txnid, CurFlit->m_tgtCs, CurFlit->m_multiCastGrpNum, CurFlit->m_pCoreMultiTgt, CurFlit->m_pCoreMultiTxnId,
                                                                     CurFlit->m_pCoreMultiTimestamp, &newTgt, &newTxn, &newStamp);
                }

                CurFlit->m_tgtAllCs = CurFlit->m_tgtCs;

                //becareful::   CurFlit->m_pCoreMultiTgt is pointing to CurFlit->Datflit->m_pCoreMultiTgt, which is changed above
                //so we can only initialize here!
                newFlit->Datflit = new ChiRingChiFlitDAT(*(CurFlit->Datflit));
                newFlit->m_pCoreMultiTgt = &(newFlit->Datflit->ctrl.m_broadcastTgtList);  //shellow copy problem
                newFlit->m_pCoreMultiTxnId = &(newFlit->Datflit->ctrl.m_broadcastTxnList);
                newFlit->m_pCoreMultiTimestamp = &(newFlit->Datflit->ctrl.m_broadcastTimestampList);

                newFlit->Datflit->ctrl.m_broadcastTgtList = newTgt;
                newFlit->Datflit->ctrl.m_broadcastTxnList = newTxn;
                newFlit->Datflit->ctrl.m_broadcastTimestampList = newStamp;

                assert(newFlit->Datflit->flit_txnid != 0xffffffff);

                if (CurFlit->m_tgtCs == 0) {
                    CurFlit->m_isMultiCast = false;
                    CurFlit->m_pCoreMultiTgt = nullptr;
                    CurFlit->m_pCoreMultiTxnId = nullptr;
                    CurFlit->m_pCoreMultiTimestamp = nullptr;
                    CurFlit->valid = false;
                    CurFlit->m_tgtAllCs = 0;
                    CurFlit->m_tgtCs = 0;
                    CurFlit->m_tgtport = 0;
                    CurFlit->m_nocRouterInfo.reset();

                    delete_dat_flit(CurFlit->Datflit);
                    if (!isSlotReservedFlit(CurFlit)) {
                        delete_network_flit(CurFlit);
                    }
                }

                ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} send a multi-cast flit to ni direction : {:d} .flit : {}.", m_pBelongCS->m_currentTime, m_moduleName,
                               outputId - UP_PORT, *newFlit);

                tgtNI->pushFlitToOut(newFlit, direction);
                m_niOutputCnt.at(outputId - UP_PORT)++;
                m_niOutputDirCnt.at(outputId - UP_PORT).at(direction)++;
            } else if (isDmtSplit(outputId, CurFlit)) {
                // TODO: 这里策略有问题，newFlit是要下ring的，CurFlit是继续highway走的，
                // 要下ring的走的是最初的tgtid，应该记为CurFlit，
                // 继续走highway的是分裂去广播节点的，称为newFlit更合理，
                // 更新后的newFlit应该做一个新的router，CurFlit继续沿用原router。
                // DmtFlit has reached its first destination.
                NetworkFlit *newFlit = new NetworkFlit(*CurFlit);
                newFlit->injectTimeFromDevice = CurFlit->injectTimeFromDevice;
                newFlit->flitID = m_pBelongCS->m_pBelongRing->getFlitId();
                newFlit->Datflit = new ChiRingChiFlitDAT(*(CurFlit->Datflit));
                newFlit->m_pCoreMultiTgt = &(newFlit->Datflit->ctrl.m_broadcastTgtList);  //shallow copy problem
                newFlit->m_pCoreMultiTxnId = &(newFlit->Datflit->ctrl.m_broadcastTxnList);
                newFlit->m_pCoreMultiTimestamp = &(newFlit->Datflit->ctrl.m_broadcastTimestampList);
                newFlit->Datflit->ctrl.m_isDmtBroadcast = false;
                newFlit->m_isDmtBroadCast = false;
                newFlit->ready_time = m_pBelongCS->m_currentTime + tgtNI->getPortConfig()->m_outLatency - 1;

                CurFlit->Datflit->ctrl.m_isDmtBroadcast = false;
                CurFlit->m_isDmtBroadCast = false;
                CurFlit->Datflit->flit_txnid = CurFlit->m_otherTxnId;
                CurFlit->Datflit->flit_tgtid = CurFlit->m_otherTgtId;

                uint32_t thisPortID = -1;
                uint32_t startRing;
                uint32_t startCs;
                uint32_t startPort;
                if (tgtNI->m_nocDeviceType == chi_interface::RBRG) {
                    //there is no portID on ringBridge, we just use the srcid on this ring
                    auto &route = CurFlit->m_nocRouterInfo.m_pRoute->m_routerPath.at(0);
                    auto &route_level = CurFlit->m_nocRouterInfo.m_routerLevel;
                    assert(route_level > 0);
                    startRing = route.at(route_level - 1).m_ringId;
                    startCs = route.at(route_level - 1).m_csId;
                    startPort = route.at(route_level - 1).m_port;
                    assert(startRing == m_pBelongCS->m_pBelongRing->m_id);
                } else {  //we use current port as a start
                    startRing = m_pBelongCS->m_pBelongRing->m_id;
                    startCs = m_pBelongCS->m_csId;
                    startPort = outputId;
                }

                vector<uint32_t> chiPortID = m_pBelongCS->m_pBelongRing->m_top->getPortIDByRingPort(startRing, startCs, startPort, m_pBelongCS->m_channel);
                thisPortID = chiPortID.at(0);

                chi_interface::TSocCfg *pSocCfg = m_pBelongCS->m_pBelongRing->m_pSocCfg;

                uint32_t tgtIdOnThisDie = CurFlit->Datflit->flit_tgtid;
                if (!pSocCfg->isLocalDie(CurFlit->Datflit->flit_tgtid)) {
                    tgtIdOnThisDie = CurFlit->m_otherTgtIdOnThisDie;
                }

                const TRouter *pRouter = &(m_pBelongCS->m_pBelongRing->m_top->m_routerMap.at(Dat_CHANNEL).at(thisPortID).at(tgtIdOnThisDie));
                assert(pRouter->m_isCanArrived);

                CurFlit->m_nocRouterInfo.m_localDiePortId = tgtIdOnThisDie;
                CurFlit->m_nocRouterInfo.m_tgtPortId = CurFlit->Datflit->flit_tgtid;
                if (CurFlit->Datflit->m_isVringDetour) {
                    CurFlit->m_nocRouterInfo.m_routeSelect = CurFlit->m_nocRouterInfo.m_pRoute->m_vringDetourIdx;
                } else {
                    CurFlit->m_nocRouterInfo.m_routeSelect = CurFlit->m_nocRouterInfo.m_pRoute->m_selectId;
                }

                //update group information as well
                CurFlit->m_nocRouterInfo.m_isGroupTgt = false;
                if (m_pBelongCS->m_pBelongRing->m_top->m_portIdtoGroupId.find(CurFlit->m_nocRouterInfo.m_localDiePortId) != m_pBelongCS->m_pBelongRing->m_top->m_portIdtoGroupId.end()) {
                    assert(CurFlit->m_isMultiCast == false && "group portID can not multicast.");
                    CurFlit->m_nocRouterInfo.m_isGroupTgt = true;
                    CurFlit->m_nocRouterInfo.m_groupId = m_pBelongCS->m_pBelongRing->m_top->m_portIdtoGroupId.at(CurFlit->m_nocRouterInfo.m_localDiePortId);
                }

                CurFlit->m_nocRouterInfo.m_pRoute = pRouter;
                CurFlit->m_nocRouterInfo.m_secSwapFlag = false;
                CurFlit->m_nocRouterInfo.m_routerLevel = 1;

                CurFlit->m_tgtCs = 0x0;
                CurFlit->m_tgtAllCs = 0x0;
                CurFlit->m_tgtport = 0x0;

                for (uint32_t i = 0; i < CurFlit->m_nocRouterInfo.m_pRoute->m_routerPath.size(); i++) {
                    if (CurFlit->m_nocRouterInfo.m_pRoute->m_routerPath.at(i).size() <= CurFlit->m_nocRouterInfo.m_routerLevel) {
                        continue;
                    }
                    uint32_t thisRing = CurFlit->m_nocRouterInfo.m_pRoute->m_routerPath.at(i).at(CurFlit->m_nocRouterInfo.m_routerLevel).m_ringId;
                    uint32_t thisCs = CurFlit->m_nocRouterInfo.m_pRoute->m_routerPath.at(i).at(CurFlit->m_nocRouterInfo.m_routerLevel).m_csId;
                    uint32_t thisPort = CurFlit->m_nocRouterInfo.m_pRoute->m_routerPath.at(i).at(CurFlit->m_nocRouterInfo.m_routerLevel).m_port;

                    if (thisRing == m_pBelongCS->m_pBelongRing->m_id) {
                        SetBitValue(CurFlit->m_tgtAllCs, thisCs);
                        if (thisPort == DOWN_PORT) {
                            SetBitValue(CurFlit->m_tgtport, thisCs);
                        }
                    }
                }

                CurFlit->m_tgtCs = CurFlit->m_tgtAllCs;

                assert(CurFlit->m_tgtCs != 0);

                ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} send a flit to ni direction : {:d} .flit : {}. It is a dmt splitted new flit.", m_pBelongCS->m_currentTime,
                               m_moduleName, outputId - UP_PORT, *newFlit);

                tgtNI->pushFlitToOut(newFlit, direction);
                m_niOutputCnt.at(outputId - UP_PORT)++;
                m_niOutputDirCnt.at(outputId - UP_PORT).at(direction)++;
            } else {
                if (isSlotReservedFlit(CurFlit)) {
                    NetworkFlit *newFlit = new NetworkFlit(*CurFlit);
                    newFlit->injectTimeFromDevice = CurFlit->injectTimeFromDevice;
                    newFlit->flitID = m_pBelongCS->m_pBelongRing->getFlitId();
                    //Note： now the newflit's dataflit/req/rsp/snp is pointing to the real payload already
                    //Note: we do not delete the payload req/rsp/snp/dat, since it is already pointed by newFlit，but we need clear the pointers
                    CurFlit->Reqflit = nullptr;
                    CurFlit->Rspflit = nullptr;
                    CurFlit->Snpflit = nullptr;
                    CurFlit->Datflit = nullptr;

                    newFlit->m_pCoreMultiTgt = &(newFlit->Datflit->ctrl.m_broadcastTgtList);  //shellow copy problem
                    newFlit->m_pCoreMultiTxnId = &(newFlit->Datflit->ctrl.m_broadcastTxnList);
                    newFlit->m_pCoreMultiTimestamp = &(newFlit->Datflit->ctrl.m_broadcastTimestampList);

                    newFlit->ready_time = m_pBelongCS->m_currentTime + tgtNI->getPortConfig()->m_outLatency - 1;

                    ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} send a flit to ni direction : {:d} .flit : {}. But it is Slot, have to send.",
                                   m_pBelongCS->m_currentTime, m_moduleName, outputId - UP_PORT, *newFlit);
                    tgtNI->pushFlitToOut(newFlit, direction);
                    m_niOutputCnt.at(outputId - UP_PORT)++;
                    m_niOutputDirCnt.at(outputId - UP_PORT).at(direction)++;

                    assert(CurFlit->m_isMultiCast == false || CurFlit->m_nocRouterInfo.m_secSwapFlag);
                    if (!CurFlit->m_nocRouterInfo.m_secSwapFlag) {
                        CurFlit->m_isMultiCast = false;
                        CurFlit->m_pCoreMultiTgt = nullptr;
                        CurFlit->m_pCoreMultiTxnId = nullptr;
                        CurFlit->m_pCoreMultiTimestamp = nullptr;
                    }
                    CurFlit->valid = false;
                    CurFlit->m_nocRouterInfo.reset();
                    CurFlit->m_tgtAllCs = 0;
                    CurFlit->m_tgtCs = 0;
                    CurFlit->m_tgtport = 0;
                    CurFlit->m_nocRouterInfo.reset();
                } else {
                    // just send flit out
                    CurFlit->ready_time = m_pBelongCS->m_currentTime + tgtNI->getPortConfig()->m_outLatency - 1;

                    ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} send a flit to ni direction : {:d} .flit: {}", m_pBelongCS->m_currentTime, m_moduleName,
                                   outputId - UP_PORT, *CurFlit);

                    tgtNI->pushFlitToOut(CurFlit, direction);
                    m_niOutputCnt.at(outputId - UP_PORT)++;
                    m_niOutputDirCnt.at(outputId - UP_PORT).at(direction)++;

                    CurFlit = nullptr;
                }
            }
        } else {
            tgtNI->m_outputStallCycle++;
            CurFlit->eject_failed_times++;
            CurFlit->can_uturn = true;
            ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} fail eject to ni direction : {:d} .flit: {}", m_pBelongCS->m_currentTime, m_moduleName, outputId - UP_PORT,
                           *CurFlit);

            m_outputFailCntList.at(outputId - UP_PORT).at(direction)++;

            if (tgtNI->getPortConfig()->m_ejectCbusyEn) {
                // CurFlit->Datflit->flit_cbusy=3;
                tgtNI->m_ejectFailWindowCnt = tgtNI->getPortConfig()->m_ejectCbusyWindowSize;
            }
        }
    } else {
        CurFlit->eject_failed_times++;

        ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} because of swap, fail eject to ni direction : {:d} .flit: {}", m_pBelongCS->m_currentTime, m_moduleName,
                       outputId - UP_PORT, *CurFlit);
        m_outputFailCntList.at(outputId - UP_PORT).at(direction)++;
    }
    m_directToNi.at(outputId - UP_PORT) = NOT_ALLOW_DIRECT;
}
//=======================================================================================================================
void TCsHighWay::tryLocalToWay(uint32_t direction) {
    if (m_localNiNum == 0) {
        return;
    }

    uint32_t inPort = m_localInputTokenList.at(direction);
    TNetworkInterfaceBase *srcNI, *tgtNI;

    for (int i = 0; i < LOCAL_DIRECTION_NUM; i++) {
        inPort = (inPort + 1) % LOCAL_DIRECTION_NUM;
        srcNI = m_linkNi.at(inPort);
        if (srcNI == nullptr) {
            continue;
        }
        if (srcNI->isIntoWay() == false) {
            continue;
        }
        NetworkFlit *candidateFlit = srcNI->peekCandidate(direction);
        if (candidateFlit == nullptr) {
            continue;
        }else{
            m_linkNi.at(inPort)->m_injectAttemptFlag.at(direction) = true;
        }

        assert(candidateFlit->m_nocRouterInfo.m_localDiePortId != 0xffff);

        m_linkNi.at(inPort)->printFlowCtrlCredit(direction);

        if((m_linkNi.at(inPort)->m_flowCtrlEn && m_linkNi.at(inPort)->m_tokenBucketFc.at(0) < 1) && !(m_linkNi.at(inPort)->m_l1SwapState || m_linkNi.at(inPort)->m_l2SwapState) && !m_linkNi.at(inPort)->m_flowCtrlSteady)
        {
            m_linkNi.at(inPort)->m_injectFailByFc = true;
            ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} blocked by flow ctrl",
                    m_pBelongCS->m_currentTime, m_moduleName);
            std::string csInfo = "";
            csInfo += "Blocked Time : " + std::to_string(m_pBelongCS->m_currentTime) + " CSId : " + std::to_string(m_pBelongCS->m_csId) +
                      " direction : " + std::to_string(direction) +
                      " m_tokenBucketFc : " +std::to_string(m_linkNi.at(inPort)->m_tokenBucketFc.at(0)) + 
                      " m_flowCtrl : " +std::to_string(m_linkNi.at(inPort)->m_flowCtrl.at(direction)) + 
                      " m_flowCtrlCreditRate : " +std::to_string(m_linkNi.at(inPort)->m_flowCtrlCreditRate.at(direction)) + 
                      " m_injectFailCntAllAvg : " + std::to_string(m_linkNi.at(inPort)->m_injectFailCntAllAvg.at(direction)) + 
                      " m_injectFailCntNoFlowCtrlAvg : " + std::to_string(m_linkNi.at(inPort)->m_injectFailCntNoFlowCtrlAvg.at(direction)) + 
                      " m_injectAttemptCntAvg : " + std::to_string(m_linkNi.at(inPort)->m_injectAttemptCntAvg.at(direction)) +                    
                      " m_rcvFcValue : " + std::to_string(m_linkNi.at(inPort)->m_rcvFcValue.at(direction)) +
                      " m_ownFcValue : " + std::to_string(m_linkNi.at(inPort)->m_ownFcValue.at(direction));
            csInfo += "\n";
            continue;
        }

        uint32_t outputId = candidateFlit->outport_id;
        // flit target is the same node, try direct transfer first, send to highway if failed
        if (m_pBelongCS->m_pCsConfig->m_directConnect && isLocalPort(outputId)) {
            uint32_t port_idx = outputId - UP_PORT;
            tgtNI = m_linkNi.at(port_idx);
            if (canSendFlitToLocal(candidateFlit, tgtNI, direction) && m_directToNi.at(port_idx) == ALLOW_DIRECT) {
                srcNI->popCandidate(direction);
                tgtNI->pushFlitToOut(candidateFlit, direction);
                m_niOutputCnt.at(port_idx)++;
                //m_niOutputDirCnt.at(port_idx).at(direction)++; FIXME: direct flit is not recorded here!
                ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} send a direct flit to ni direction : {:d} .flit: {}", m_pBelongCS->m_currentTime, m_moduleName, port_idx,
                               *candidateFlit);
            } else {
                tgtNI->m_outputStallCycle++;
                m_sendFlitFlag.at(direction) = sendFlitToWay(candidateFlit, inPort, direction);
            }
        } else {
            m_sendFlitFlag.at(direction) = sendFlitToWay(candidateFlit, inPort, direction);
        }
        // else if (m_pBelongCS->isSameDirection(candidateFlit->outport_id, direction)
        // || srcNI->m_l1SwapState
        // || srcNI->m_nocDeviceType == chi_interface::SLLC_D2D
        // || srcNI->m_nocDeviceType == chi_interface::SLLC_D2U
        // || srcNI->m_nocDeviceType == chi_interface::COC) //FIXME:TODO: SLLC will use two split buffer randomly
        // {
        //     m_sendFlitFlag.at(direction) = sendFlitToWay(candidateFlit, inPort, direction);
        // }
        m_niInputCnt.at(inPort) += uint32_t(m_sendFlitFlag.at(direction));
        m_niInputDirCnt.at(inPort).at(direction) += uint32_t(m_sendFlitFlag.at(direction));
    }
    if (m_linkNi.at(UP_DIRECTION) && m_linkNi.at(UP_DIRECTION)->isInjectFailed(direction)) {
        m_inputFailCntList.at(UP_DIRECTION).at(direction)++;
        m_linkNi.at(UP_DIRECTION)->m_injectFailNoFlowCtrlFlag.at(direction) = !m_linkNi.at(inPort)->m_injectFailByFc;
        m_linkNi.at(UP_DIRECTION)->m_injectFailAllFlag.at(direction) = true;
    }
    if (m_linkNi.at(DOWN_DIRECTION) && m_linkNi.at(DOWN_DIRECTION)->isInjectFailed(direction)) {
        m_inputFailCntList.at(DOWN_DIRECTION).at(direction)++;
        m_linkNi.at(DOWN_DIRECTION)->m_injectFailNoFlowCtrlFlag.at(direction) = !m_linkNi.at(inPort)->m_injectFailByFc;
        m_linkNi.at(DOWN_DIRECTION)->m_injectFailAllFlag.at(direction) = true;
    }

    if(m_linkNi.at(inPort)->m_injectFailNoFlowCtrlFlag.at(direction)){
        std::string csInfo = "";
        csInfo += "Not Blocked Time : " + std::to_string(m_pBelongCS->m_currentTime) + " CSId : " + std::to_string(m_pBelongCS->m_csId) +
                  " direction : " + std::to_string(direction) +
                  " m_tokenBucketFc : " +std::to_string(m_linkNi.at(inPort)->m_tokenBucketFc.at(0)) + 
                  " m_flowCtrl : " +std::to_string(m_linkNi.at(inPort)->m_flowCtrl.at(direction)) + 
                  " m_flowCtrlCreditRate : " +std::to_string(m_linkNi.at(inPort)->m_flowCtrlCreditRate.at(direction)) + 
                  " m_injectFailCntAllAvg : " + std::to_string(m_linkNi.at(inPort)->m_injectFailCntAllAvg.at(direction)) + 
                  " m_injectFailCntNoFlowCtrlAvg : " + std::to_string(m_linkNi.at(inPort)->m_injectFailCntNoFlowCtrlAvg.at(direction)) + 
                  " m_rcvFcValue : " + std::to_string(m_linkNi.at(inPort)->m_rcvFcValue.at(direction)) +
                  " m_ownFcValue : " + std::to_string(m_linkNi.at(inPort)->m_ownFcValue.at(direction));
        csInfo += "\n";
    }
}
//=======================================================================================================================
bool TCsHighWay::isTopDieRing() {
    bool is_top_die = m_pBelongCS->m_pBelongRing->m_pSocCfg->m_pDaw->m_dieType == soc_platform::DIE_TYPE::AI_TOP_DIE ? true : false;  // we ignore IO_DIE & UT_DIE
    return is_top_die;
}
//=======================================================================================================================
bool TCsHighWay::canSendFlitToLocal(NetworkFlit *CurFlit, TNetworkInterfaceBase *tgtNI, uint32_t direction) {
    if (!isLocalPort(CurFlit->outport_id)) return false;

    TReserveState *reserveState = tgtNI->getReserveState();
    if (tgtNI->noReservedBuf(direction)) {
        if (CurFlit->dest_port_tagged) {
            // have etag
            // if it is tag other output port,it can not tag this port any more
            if (CurFlit->tagger_dest_ID.StationID != m_pBelongCS->m_csId) {
                return false;
            }
            // this flit has tagged a slot at this node, this direction
            if (reserveState->checkSlotReserved(direction, m_pBelongCS->m_currentTime)) {
                reserveState->clearReserveBit(direction);
                return true;
            } else {
                return false;
            }
        } else {
            // try to etag
            CurFlit->dest_port_tagged = reserveState->tryToTag(direction, m_pBelongCS->m_currentTime);
            CurFlit->tagger_dest_ID.StationID = m_pBelongCS->m_csId;
            return false;
        }
        return false;
    }
    return true;
}
//=======================================================================================================================
void TCsHighWay::mark_lvl2_swap() {
    uint32_t this_chnl_id, this_ring_id;
    this_chnl_id = m_pBelongCS->m_channel;
    this_ring_id = m_pBelongCS->m_pBelongRing->m_id;

    for (unsigned i = 0; i < LOCAL_DIRECTION_NUM; i++) {
        if (m_linkNi.at(i) != nullptr && m_linkNi.at(i)->m_l2SwapState) {
            for (unsigned direction = 0; direction < HIGHWAY_DIRECTION_NUM; direction++) {
                if (m_sendFlit.at(direction) != nullptr && m_sendFlit.at(direction)->valid && m_sendFlit.at(direction)->m_nocRouterInfo.m_secSwapFlag == false) {
                    m_sendFlit.at(direction)->m_nocRouterInfo.m_secSwapFlag = true;
                    uint32_t tgt_port_id = m_sendFlit.at(direction)->m_nocRouterInfo.m_localDiePortId;
                    uint32_t disOfTgt = m_pBelongCS->m_pBelongRing->m_top->getDistOfRingToTgtPort(this_chnl_id, this_ring_id, tgt_port_id);
                    uint64_t newCs = 0;
                    uint64_t newPort = 0;
                    uint32_t optdir = 0;
                    if (m_pBelongCS->m_pBelongRing->m_top->m_sllcSpecialSecSwapGroup.find(tgt_port_id) != m_pBelongCS->m_pBelongRing->m_top->m_sllcSpecialSecSwapGroup.end()) {
                        m_pBelongCS->m_pBelongRing->m_top->getGoSwapMainRingCs(this_chnl_id, this_ring_id, m_pBelongCS->m_csId, newCs, newPort, optdir);
                        m_sendFlit.at(direction)->m_tgtCs = m_sendFlit.at(direction)->m_tgtCs | newCs;
                        m_sendFlit.at(direction)->m_tgtAllCs = m_sendFlit.at(direction)->m_tgtAllCs | newCs;
                        m_sendFlit.at(direction)->m_tgtport = m_sendFlit.at(direction)->m_tgtport | newPort;
                    } else if ((m_pBelongCS->m_pBelongRing->m_isSwapMainRing && disOfTgt > 2) || (!m_pBelongCS->m_pBelongRing->m_isSwapMainRing && disOfTgt > 1)) {
                        //add go other Main Ring.
                        m_pBelongCS->m_pBelongRing->m_top->getGoSwapMainRingCs(m_pBelongCS->m_channel, m_pBelongCS->m_pBelongRing->m_id, m_pBelongCS->m_csId, newCs, newPort, optdir);
                        m_sendFlit.at(direction)->m_tgtCs = m_sendFlit.at(direction)->m_tgtCs | newCs;
                        m_sendFlit.at(direction)->m_tgtAllCs = m_sendFlit.at(direction)->m_tgtAllCs | newCs;
                        m_sendFlit.at(direction)->m_tgtport = m_sendFlit.at(direction)->m_tgtport | newPort;
                    }

                    ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} Swap Second : {:s} send a flit to direction : {:d} ", m_pBelongCS->m_currentTime, m_moduleName, direction);
                }
            }
        }
    }
}
//=======================================================================================================================
void TCsHighWay::updateLeafTagStatus() {
    if (m_pBelongCS->m_pBelongRing->m_pRingConfig->m_dyn_leaf_tag_en == false) return;

    uint32_t window_size = m_pBelongCS->m_pBelongRing->m_pRingConfig->m_dyn_leaf_tag_monitor_window;
    for (uint32_t hw_idx = CC_DIRECTION; hw_idx < HIGHWAY_DIRECTION_NUM; hw_idx++) {
        // update m_input_fail_cycle_list
        bool inject_failed = false;
        for (unsigned i = 0; i < LOCAL_DIRECTION_NUM; i++) {
            if (m_linkNi[i] == nullptr) continue;
            inject_failed = inject_failed || m_linkNi[i]->isInjectFailed(hw_idx);
        }
        if (inject_failed) {
            m_input_fail_cycle_list[hw_idx].push_back(m_pBelongCS->m_currentTime);
        }
        // calculate fail rate, this loop is expected to run once in each call
        if (!m_input_fail_cycle_list[hw_idx].empty()) {
            if (m_input_fail_cycle_list[hw_idx].front() < m_pBelongCS->m_currentTime - window_size) {
                m_input_fail_cycle_list[hw_idx].erase(m_input_fail_cycle_list[hw_idx].begin());
            }
        }
        uint32_t rate = m_input_fail_cycle_list[hw_idx].size() * 100 / window_size;
        // get m_dyn_leaf_tag_curr_lvl
        if (m_dyn_leaf_tag_curr_lvl[hw_idx] < m_dyn_leaf_tag_th.size() - 1 && rate >= m_dyn_leaf_tag_th[m_dyn_leaf_tag_curr_lvl[hw_idx] + 1]) {
            m_dyn_leaf_tag_curr_lvl[hw_idx]++;
        } else if (m_dyn_leaf_tag_curr_lvl[hw_idx] > 0 && rate < m_dyn_leaf_tag_th[m_dyn_leaf_tag_curr_lvl[hw_idx]]) {
            m_dyn_leaf_tag_curr_lvl[hw_idx]--;
        }
        // set or clear leaf tag according to m_dyn_leaf_tag_curr_num
        if (m_sendFlit[hw_idx] != nullptr) {
            if (m_dyn_leaf_tag_curr_num[hw_idx] < m_dyn_leaf_tag_num[m_dyn_leaf_tag_curr_lvl[hw_idx]]) {
                // try set leaf tag
                if (!m_sendFlit[hw_idx]->is_dyn_leaf_tagged && !m_sendFlit[hw_idx]->is_sta_leaf_tagged) {
                    m_sendFlit[hw_idx]->is_dyn_leaf_tagged = true;
                    m_dyn_leaf_tag_curr_num[hw_idx]++;
                    ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Cycle: {:d} {:s} Set dynamic leaf-tag: direction={:d}, rate={:d}, lvl={:d}, max={:d}, num={:d}",
                                   m_pBelongCS->m_currentTime, m_moduleName, hw_idx, rate, m_dyn_leaf_tag_curr_lvl[hw_idx], m_dyn_leaf_tag_num[m_dyn_leaf_tag_curr_lvl[hw_idx]],
                                   m_dyn_leaf_tag_curr_num[hw_idx]);
                }
            } else if (m_dyn_leaf_tag_curr_num[hw_idx] > m_dyn_leaf_tag_num[m_dyn_leaf_tag_curr_lvl[hw_idx]]) {
                // try clear leaf tag
                if (m_sendFlit[hw_idx]->is_dyn_leaf_tagged) {
                    m_sendFlit[hw_idx]->is_dyn_leaf_tagged = false;
                    m_dyn_leaf_tag_curr_num[hw_idx]--;
                    // 释放 invalid placeholder slot, 避免垃圾空转堆积导致 ring highway 被占死
                    if (!m_sendFlit[hw_idx]->valid &&
                        !m_sendFlit[hw_idx]->is_sta_leaf_tagged &&
                        !m_sendFlit[hw_idx]->sender_tagged &&
                        !m_sendFlit[hw_idx]->changeRingReserved &&
                        !m_sendFlit[hw_idx]->virtualChannelReserved) {
                        delete_chi_flits_in_network_flit(m_sendFlit[hw_idx]);
                        delete_network_flit(m_sendFlit[hw_idx]);
                        m_sendFlit[hw_idx] = nullptr;
                    }
                    ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Cycle: {:d} {:s} Clear dynamic leaf-tag: direction={:d}, rate={:d}, lvl={:d}, max={:d}, num={:d}",
                                   m_pBelongCS->m_currentTime, m_moduleName, hw_idx, rate, m_dyn_leaf_tag_curr_lvl[hw_idx], m_dyn_leaf_tag_num[m_dyn_leaf_tag_curr_lvl[hw_idx]],
                                   m_dyn_leaf_tag_curr_num[hw_idx]);
                }
            }
        }
    }
}
//=======================================================================================================================
void TCsHighWay::work_phase() {
    arbitration();
    arbitrationFc();

    mark_lvl2_swap();
    updateLeafTagStatus();

    for (unsigned i = CC_DIRECTION; i < HIGHWAY_DIRECTION_NUM; i++) {
        if (m_sendFlit.at(i) != nullptr) {
            m_sendFlit.at(i)->ready_time = m_pBelongCS->m_currentTime + m_outLatency.at(i);
            m_sendFlit.at(i)->outport_id = i;
            if ((m_sendFlit.at(i)->eject_failed_times > 0) && (m_sendFlit.at(i)->valid)) {
                m_efailedPassCnt.at(i)++;
            }
            ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} send a flit to direction : {:d} .flit : {}", m_pBelongCS->m_currentTime, m_moduleName, i, *(m_sendFlit.at(i)));

            m_highWayBusyList.at(i)++;
            if (m_sendFlit.at(i)->valid) {
                m_highWayVailBusyList.at(i)++;
            }
        }
        m_sendFlitFlag.at(i) = false;
    }

    for (unsigned i = CC_DIRECTION; i < HIGHWAY_DIRECTION_NUM; i++) {
        if(m_sendFlowCtrl.at(i) != nullptr) {
            m_sendFlowCtrl.at(i)->ready_time = m_pBelongCS->m_currentTime + m_outLatency.at(i);
            ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} send a flowctrl to direction : {:d} .fc : {}",
                    m_pBelongCS->m_currentTime, m_moduleName, i, *(m_sendFlowCtrl.at(i)));
        }
        m_sendFlowCtrlFlag.at(i) = false;
    }

    for (auto ni : m_linkNi) {
        if (ni != nullptr) {
            // update cbusy
            ni->m_ejectFailWindowCnt = ni->m_ejectFailWindowCnt == 0 ? 0 : ni->m_ejectFailWindowCnt - 1;
            if (ni->m_ejectFailWindowCnt > 0) {
                ni->m_ejectCbusy = isTopDieRing() ? 2 : 3;
            }
            else {
                ni->m_ejectCbusy = 0;
            }
            // update input fail
            ni->updateInjectFailCnt();
            // update swap state
            if (ni->m_l1SwapState) {
                m_niSwapCntList.at(ni->m_port - UP_PORT)++;
            }
            if (ni->m_l2SwapState) {
                m_niSecSwapCntList.at(ni->m_port - UP_PORT)++;
            }
        }
    }
}
//=======================================================================================================================
void TCsHighWay::xfer_phase() {
    m_ringTime_xfer += m_pBelongCS->m_pBelongRing->m_pSocCfg->m_nocClkPeriod;

    for (unsigned i = CC_DIRECTION; i < HIGHWAY_DIRECTION_NUM; i++) {
        if (m_sendFlit.at(i) != nullptr) {
            if (m_neighbourHighWay.at(i) == this) {
                //send it to yourself
                storeFlit((i + 1) % HIGHWAY_DIRECTION_NUM, m_sendFlit.at(i));
            } else {
                m_neighbourHighWay.at(i)->storeFlit(i, m_sendFlit.at(i));
            }
            m_sendFlit.at(i) = nullptr;
        }
    }

    for (unsigned i = CC_DIRECTION; i < HIGHWAY_DIRECTION_NUM; i++) {
        if(m_sendFlowCtrl.at(i) != nullptr) {
            if(m_neighbourHighWay.at(i) == this) {
                //send it to yourself
                storeFlowCtrl((i+1)%HIGHWAY_DIRECTION_NUM, m_sendFlowCtrl.at(i));
            }
            else {
                m_neighbourHighWay.at(i)->storeFlowCtrl(i, m_sendFlowCtrl.at(i));
                ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} store flow ctrl to direction : {:d} fc: {} ",
                            m_pBelongCS->m_currentTime, m_moduleName, i, *m_sendFlowCtrl.at(i));
            }
            m_sendFlowCtrl.at(i) = nullptr;
        }
    }
}
//=======================================================================================================================
void TCsHighWay::tryItagProcess(unsigned direction) {
    if (m_localNiNum == 0) {
        return;
    }

    NetworkFlit *&CurFlit = m_sendFlit.at(direction);

    if (CurFlit == nullptr) return;
    if (CurFlit->valid == true) return;

    if (CurFlit->sender_tagged && CurFlit->tagger_sender_ID.StationID == m_pBelongCS->m_csId && (CurFlit->sender_tagger_OutputPort == direction)) {
        uint32_t input = CurFlit->tagger_sender_ID.PortID;

        if((m_linkNi.at(input)->m_flowCtrlEn && m_linkNi.at(input)->m_tokenBucketFc.at(0) < 1) && !(m_linkNi.at(input)->m_l1SwapState || m_linkNi.at(input)->m_l2SwapState) && !m_linkNi.at(input)->m_flowCtrlSteady)
        {
            ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} blocked by flow ctrl",
                    m_pBelongCS->m_currentTime, m_moduleName);
            return;
        }

        NetworkFlit *candidate = m_linkNi.at(input)->peekCandidate(direction);
        if (candidate && m_pBelongCS->isSameDirection(candidate->outport_id, direction) && m_linkNi.at(input)->isIntoWay()) {
            copyTagStatusToOther(CurFlit, candidate);
            if (CurFlit->m_canCancel == false) {
                candidate->m_canCancel = true;
            } else {
                candidate->sender_tagged = false;
                m_haveItag = false;
                if (m_itagLive) --m_itagLive;
            }

            delete_chi_flits_in_network_flit(CurFlit);
            delete_network_flit(CurFlit);

            CurFlit = candidate;

            ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} receive a flit from ni : {:d} send to direction : {:d} flit: {} . this is itag flit ",
                           m_pBelongCS->m_currentTime, m_moduleName, input, direction, *CurFlit);

            m_linkNi.at(input)->popCandidate(direction);
            m_localInputTokenList.at(direction) = input;
        } else {
            ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} remove empty src-tagged flit from ni : {:d} send to direction : {:d} flit: {} .", m_pBelongCS->m_currentTime,
                           m_moduleName, input, direction, *CurFlit);
            if (CurFlit->m_canCancel) {
                CurFlit->sender_tagged = false;
                if (!isSlotReservedFlit(CurFlit)) {
                    delete_chi_flits_in_network_flit(CurFlit);
                    delete_network_flit(CurFlit);
                }
                m_haveItag = false;
                if (m_itagLive) --m_itagLive;
            } else {
                CurFlit->m_canCancel = true;
            }
        }
    }
}
void TCsHighWay::storeFlit(uint32_t direction, NetworkFlit * flit) {
    assert(m_highWayBuf.at(direction).full() == false);
    m_highWayBuf.at(direction).push_back(flit);
}
//=======================================================================================================================
bool TCsHighWay::wantItag(NetworkFlit* localFlit, uint32_t inport) {
    if (!localFlit || localFlit->sent_tag || !m_linkNi.at(inport)) return false;
    auto* cfg = m_linkNi.at(inport)->getPortConfig();
    if (!cfg) return false;
    const uint64_t now = m_pBelongCS->m_currentTime;
    const uint32_t thr = cfg->m_tagTriggerThreshold;
    if (cfg->m_itagPolicy == 0)
        return m_haveItag == false && localFlit->checked_time + uint64_t(thr) * 2 <= now;
    const uint32_t max_tags = cfg->m_itagMaxTags ? cfg->m_itagMaxTags : 1;
    if (m_itagLive >= max_tags) return false;
    uint64_t wait = uint64_t(thr) * 2;
    if (cfg->m_itagPolicy == 1) {
        const uint32_t boost = cfg->m_itagAgeBoost ? cfg->m_itagAgeBoost : 1;
        wait = uint64_t(thr) * boost;
    } else {
        const uint32_t window = cfg->m_itagWindow ? cfg->m_itagWindow : 64;
        if (m_itagStamp + window <= now) {
            uint64_t succ = 0, fail = 0;
            for (auto v : m_niInputCnt) succ += v;
            for (const auto& row : m_inputFailCntList)
                for (auto v : row) fail += v;
            m_itagWinSucc = succ - m_itagBaseSucc;
            m_itagWinFail = fail - m_itagBaseFail;
            m_itagBaseSucc = succ;
            m_itagBaseFail = fail;
            m_itagStamp = now;
        }
        const uint64_t tot = m_itagWinSucc + m_itagWinFail;
        double ratio = tot ? static_cast<double>(m_itagWinSucc) / static_cast<double>(tot) : 1.0;
        double thr_eff = static_cast<double>(thr) * 2.0 * ratio;
        const double lo = cfg->m_itagThrMin ? static_cast<double>(cfg->m_itagThrMin) : 1.0;
        const double hi = static_cast<double>(thr) * 2.0;
        if (thr_eff < lo) thr_eff = lo;
        if (hi > 0 && thr_eff > hi) thr_eff = hi;
        wait = static_cast<uint64_t>(thr_eff);
    }
    return localFlit->checked_time + wait <= now;
}

bool TCsHighWay::sendFlitToWay(NetworkFlit *&localFlit, uint32_t inport, uint32_t direction) {
    if (m_sendFlit.at(direction) == nullptr) {
        // send flit to highway
        localFlit->ready_time = m_pBelongCS->m_currentTime;
        ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} receive a flit from ni : {:d} send to direction : {:d} flit: {}.", m_pBelongCS->m_currentTime, m_moduleName, inport,
                       direction, *localFlit);
        m_sendFlit.at(direction) = localFlit;
        m_linkNi.at(inport)->popCandidate(direction);
        m_localInputTokenList.at(direction) = inport;

        if (m_pBelongCS->isSameDirection(localFlit->outport_id, direction) == false) {
            // assert(m_linkNi.at(inport)->m_l1SwapState || m_linkNi.at(inport)->m_nocDeviceType == chi_interface::SLLC_D2D || m_linkNi.at(inport)->m_nocDeviceType == chi_interface::SLLC_D2U || m_linkNi.at(inport)->m_nocDeviceType == chi_interface::COC);
            if (m_linkNi.at(inport)->m_l1SwapState) {
                m_niSwapChangeRouCntList.at(inport)++;
            }
        }
        return true;
    } else {
        if (m_linkNi.at(inport)->m_l1SwapState && m_sendFlit.at(direction)->valid == false) {
            localFlit->ready_time = m_pBelongCS->m_currentTime;

            ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} receive a flit from ni : {:d} send to direction : {:d} flit: {}.", m_pBelongCS->m_currentTime, m_moduleName,
                           inport, direction, *localFlit);
            copyTagStatusToOther(m_sendFlit.at(direction), localFlit);
            delete_chi_flits_in_network_flit(m_sendFlit.at(direction));
            delete_network_flit(m_sendFlit.at(direction));  //FIXME: TODO: you did not delete the payload!
            m_sendFlit.at(direction) = localFlit;
            m_linkNi.at(inport)->popCandidate(direction);
            m_localInputTokenList.at(direction) = inport;

            if (m_pBelongCS->isSameDirection(localFlit->outport_id, direction) == false) {
                assert(m_linkNi.at(inport)->m_l1SwapState || m_linkNi.at(inport)->m_nocDeviceType == chi_interface::SLLC_D2D || m_linkNi.at(inport)->m_nocDeviceType == chi_interface::SLLC_D2U);
                m_niSwapChangeRouCntList.at(inport)++;
            }
            return true;
        }

        if (tryRbrgSlotProcess(localFlit, inport, direction)) {
            // TODO: trace log
            return true;
        }

        if (tryLeafTagProcess(localFlit, inport, direction)) {
            // trace log
            return true;
        }

        if (m_sendFlit.at(direction)->is_sta_leaf_tagged) {
            // TODO: add counter not log
            // ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} blocked by static leaf-tag : {:d} send to direction : {:d}.",
            //                 m_pBelongCS->m_currentTime, m_moduleName, inport, direction);
        }

        //try to itag
        if (wantItag(localFlit, inport)) {
            NetworkFlit *&CurFlit = m_sendFlit.at(direction);
            if (CurFlit->valid && !isSlotReservedFlit(CurFlit)) {
                //itag it
                CurFlit->sender_tagged = true;
                CurFlit->tagger_sender_ID.StationID = m_pBelongCS->m_csId;
                CurFlit->tagger_sender_ID.PortID = inport;
                CurFlit->sender_tagger_OutputPort = direction;
                CurFlit->m_canCancel = false;  // the first can not cancel, the second can cancel.
                //also mark this waiting flit as tagged, and do not tag other flits later
                localFlit->sent_tag = true;
                m_haveItag = true;
                ++m_itagIssuedCnt;
                if (m_linkNi.at(inport)->getPortConfig()->m_itagPolicy) ++m_itagLive;

                ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} itag a flit from ni : {:d} send to direction : {:d} itag flit : {}.", m_pBelongCS->m_currentTime,
                               m_moduleName, inport, direction, *CurFlit);
            }
        }
        ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} failed to Way from ni : {:d} send to direction : {:d} flit: {}.", m_pBelongCS->m_currentTime, m_moduleName, inport,
                       direction, *localFlit);
        return false;
    }
    return false;
}
//=======================================================================================================================
void TCsHighWay::updateMergeInfo() {
    for (uint32_t port_idx = 0; port_idx < LOCAL_DIRECTION_NUM; port_idx++) {
        if (m_linkNi.at(port_idx) == nullptr) {
            continue;
        }
        m_linkNi.at(port_idx)->updateMerge();
        m_linkNi.at(port_idx)->setCandidate();
    }
}
//=======================================================================================================================
void TCsHighWay::setSpecialStructLatecny() {
    if (m_specialStructForOneCycleLatency == false) {
        m_specialStructForOneCycleLatency = true;

        m_outLatency.at(CC_DIRECTION) = m_outLatency.at(CC_DIRECTION) + 1;
        m_outLatency.at(CW_DIRECTION) = m_outLatency.at(CW_DIRECTION) + 1;

        m_neighbourHighWay.at(CC_DIRECTION)->m_inLatency.at(CC_DIRECTION)++;
        m_neighbourHighWay.at(CW_DIRECTION)->m_inLatency.at(CW_DIRECTION)++;

        m_neighbourHighWay.at(CC_DIRECTION)->m_highWayBuf.at(CC_DIRECTION).set_capacity(m_outLatency.at(CC_DIRECTION) + 1);
        m_neighbourHighWay.at(CW_DIRECTION)->m_highWayBuf.at(CW_DIRECTION).set_capacity(m_outLatency.at(CW_DIRECTION) + 1);

        m_neighbourHighWay.at(CC_DIRECTION)->m_highWayFcBuf.at(CC_DIRECTION).set_capacity(m_outLatency.at(CC_DIRECTION)*2 + 1);
        m_neighbourHighWay.at(CW_DIRECTION)->m_highWayFcBuf.at(CW_DIRECTION).set_capacity(m_outLatency.at(CW_DIRECTION)*2 + 1);
    }
}
//=======================================================================================================================
TCsHighWay::~TCsHighWay() {}
// reserve slot begin
bool TCsHighWay::isSlotReservedFlit(NetworkFlit *flit) {
    assert(flit);

    if (flit->virtualChannelReserved || flit->interRingReserved || flit->sender_tagged || flit->changeRingReserved || flit->is_sta_leaf_tagged || flit->is_dyn_leaf_tagged) {
        return true;
    }
    return false;
}

bool TCsHighWay::isHighwayItag(HighwayDirection direction, uint32_t inport) {
    if (isHighwayEmpty(direction)) return false;
    NetworkFlit *flit = m_sendFlit[direction];
    bool itag_valid = flit->sender_tagged && !flit->m_canCancel && flit->tagger_sender_ID.StationID == m_pBelongCS->m_csId && flit->tagger_sender_ID.PortID == inport;
    return itag_valid;
}
// reserve slot end
//=======================================================================================================================
bool TCsHighWay::canUseResvervedSlot(NetworkFlit *flit, NetworkFlit *slotFlit, uint32_t inport) {
    if (slotFlit->valid || slotFlit->changeRingReserved == false) {
        return false;
    }
    if (slotFlit->changeRingCanUseFlagList[m_linkNi.at(inport)->m_nocDeviceType][m_pBelongCS->m_pBelongRing->getZoneInfo(flit->m_nocRouterInfo.m_tgtPortId)]) {
        if (slotFlit->changeRingReservedJustForMe) {
            if (slotFlit->changeRingReservedForCSID == m_pBelongCS->m_csId) {
                return true;
            }
        } else if (slotFlit->changeRingReservedJustForRing) {
            if (m_linkNi.at(inport)->m_nocDeviceType == chi_interface::RBRG && m_linkNi.at(inport)->m_rbrgNi->m_ringId == slotFlit->changeRingReservedForRingId) {
                return true;
            }
        } else {
            return true;
        }
    }
    return false;
}
//=======================================================================================================================
bool TCsHighWay::tryRbrgSlotProcess(NetworkFlit *&flit, uint32_t inport, uint32_t direction) {
    NetworkFlit *&CurFlit = m_sendFlit.at(direction);
    assert(CurFlit != nullptr);

    if (canUseResvervedSlot(flit, CurFlit, inport)) {
        if (CurFlit->is_sta_leaf_tagged) {
            // TODO: add counter not log
            // ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} use static leaf-tag : {:d} send to direction : {:d}.",
            //                 m_pBelongCS->m_currentTime, m_moduleName, inport, direction);
        }
        copyTagStatusToOther(CurFlit, flit);
        flit->changeRingReserved = true;

        delete_chi_flits_in_network_flit(CurFlit);
        delete_network_flit(CurFlit);

        assert(flit->valid);
        CurFlit = flit;
        m_linkNi.at(inport)->popCandidate(direction);
        m_localInputTokenList.at(direction) = inport;
        return true;
    } else {
        return false;
    }
}
//=======================================================================================================================
bool TCsHighWay::tryLeafTagProcess(NetworkFlit *&flit, uint32_t inport, uint32_t direction) {
    if (m_pBelongCS->m_pBelongRing->m_pRingConfig->m_dyn_leaf_tag_en == false) return false;

    NetworkFlit *&CurFlit = m_sendFlit.at(direction);
    assert(CurFlit != nullptr);
    if (CurFlit->valid == true) return false;

    if (CurFlit->is_dyn_leaf_tagged && m_linkNi.at(inport)->m_nocDeviceType == chi_interface::COC) {
        copyTagStatusToOther(m_sendFlit.at(direction), flit);

        delete_chi_flits_in_network_flit(CurFlit);
        delete_network_flit(CurFlit);

        assert(flit->valid);
        CurFlit = flit;
        m_linkNi.at(inport)->popCandidate(direction);
        m_localInputTokenList.at(direction) = inport;
        return true;
    }
    return false;
}
//=======================================================================================================================
bool TCsHighWay::isTgtCs(NetworkFlit *flit, bool &isInitTgt) {
    // the flit tgtId is groupID
    if (flit->m_nocRouterInfo.m_isGroupTgt) {
        for (uint32_t i = 0; i < m_linkNi.size(); i++) {
            if (m_linkNi.at(i) != nullptr && m_linkNi.at(i)->m_isGroupPort && flit->m_nocRouterInfo.m_groupId == m_linkNi.at(i)->m_groupId) {
                flit->outport_id = UP_PORT + i;
                return true;
            }
        }
    }

    bool canOut = BitValueInBool(flit->m_tgtCs, m_pBelongCS->m_csId);
    if (canOut) {
        uint32_t min_dist = UINT32_MAX;
        const TRouter *tmp_router = flit->m_nocRouterInfo.m_pRoute;
        // 下ring的节点不一定是最优的路径，根据当前实际的节点，更新对应的路径index
        for (uint32_t i = 0; i < tmp_router->m_routerPath.size(); i++) {
            if (flit->m_nocRouterInfo.m_routerLevel >= tmp_router->m_routerPath.at(i).size()) continue;
            const TRouterNode *tmp_node = &(tmp_router->m_routerPath.at(i).at(flit->m_nocRouterInfo.m_routerLevel));
            if (tmp_node->m_ringId == m_pBelongCS->m_pBelongRing->m_id && tmp_node->m_csId == m_pBelongCS->m_csId) {
                if (tmp_router->m_priDist.at(i) < min_dist) {
                    flit->m_nocRouterInfo.m_routeSelect = i;
                    min_dist = tmp_router->m_priDist.at(i);
                }
            }
        }

        if (BitValueInBool(flit->m_tgtport, m_pBelongCS->m_csId)) {
            flit->outport_id = DOWN_PORT;
        } else {
            flit->outport_id = UP_PORT;
        }
        isInitTgt = true;

        flit->m_tgtCs = flit->m_tgtAllCs;  // once we have arrived the preferred tgt, we now can use all possible tgts
    }
    return canOut;
}
//=======================================================================================================================
void TCsHighWay::copyTagStatusToOther(NetworkFlit *&src, NetworkFlit *&dst) {
    dst->changeRingReserved = src->changeRingReserved;
    dst->is_sta_leaf_tagged = src->is_sta_leaf_tagged;
    dst->is_dyn_leaf_tagged = src->is_dyn_leaf_tagged;
    dst->changeRingReservedForCSID = src->changeRingReservedForCSID;
    dst->changeRingReservedJustForMe = src->changeRingReservedJustForMe;
    dst->changeRingReservedJustForRing = src->changeRingReservedJustForRing;
    dst->changeRingReservedForRingId = src->changeRingReservedForRingId;
    for (uint32_t i = 0; i < chi_interface::DEVICE_TYPE_NUM; i++) {
        for (uint32_t j = 0; j < chi_interface::InfoNum; j++) {
            dst->changeRingCanUseFlagList[i][j] = src->changeRingCanUseFlagList[i][j];
        }
    }
    src->changeRingReserved = false;
    src->is_sta_leaf_tagged = false;
    src->is_dyn_leaf_tagged = false;

    dst->sender_tagged = src->sender_tagged;
    dst->tagger_sender_ID.StationID = src->tagger_sender_ID.StationID;
    dst->sender_tagger_OutputPort = src->sender_tagger_OutputPort;
    dst->tagger_sender_ID.PortID = src->tagger_sender_ID.PortID;
    dst->m_canCancel = src->m_canCancel;

    src->sender_tagged = false;

    src->dest_port_tagged = false;
}
//=======================================================================================================================
void TCsHighWay::tryUTurn() {
    NetworkFlit *ccFlit = m_sendFlit.at(CC_DIRECTION);
    NetworkFlit *cwFlit = m_sendFlit.at(CW_DIRECTION);

    if (ccFlit == nullptr && cwFlit == nullptr) {
        return;
    }
    bool cc_can_uturn, cw_can_uturn;
    cc_can_uturn = canUTurn(ccFlit, CC_DIRECTION);
    cw_can_uturn = canUTurn(cwFlit, CW_DIRECTION);
    if (cc_can_uturn && cw_can_uturn) {
        ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Cycle: {:d}, {:s} both direction can U-turn.", m_pBelongCS->m_currentTime, m_moduleName);
        // TODO: count for successful uturn
        doUTurn();
        return;
    }
    if (cc_can_uturn) {
        ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Cycle: {:d}, {:s} only CC direction can U-turn.", m_pBelongCS->m_currentTime, m_moduleName);
        // TODO: count for unsuccessful cc uturn
        // m_uturnCcFar++;
    }
    if (cw_can_uturn) {
        ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Cycle: {:d}, {:s} only CW direction can U-turn.", m_pBelongCS->m_currentTime, m_moduleName);
        // TODO: count for unsuccessful cw uturn
        // m_uturnCwFar++;
    }
}
//=======================================================================================================================
bool TCsHighWay::canUTurn(NetworkFlit *flit, uint32_t direction) {
    if (flit == nullptr) return true;
    if (isSlotReservedFlit(flit)) return false;
    if (!flit->valid) return true;

    if (!flit->can_uturn) return false;
    if (flit->uturn_times >= 3) return false;
    return true;

    // find the first target in the same direction, which is the same CS as the last target in the reversed direction
    uint32_t tgt_cs;
    tgt_cs = m_pBelongCS->m_csId;
    do {
        if (direction == CC_DIRECTION) {
            if (tgt_cs == 0) {
                tgt_cs = m_pBelongCS->m_pBelongRing->m_pRingConfig->m_nodeNum - 1;
            } else {
                tgt_cs--;
            }
        } else {
            tgt_cs++;
            tgt_cs = tgt_cs % m_pBelongCS->m_pBelongRing->m_pRingConfig->m_nodeNum;
        }
    } while (!BitValueInBool(flit->m_tgtCs, tgt_cs));
    ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Cycle: {:d}, {:s} U-turn target node is {:d}, flit: {}.", m_pBelongCS->m_currentTime, m_moduleName, tgt_cs, *flit);

    // calculate U-turn node to the target node in both CC and CW direction
    uint32_t dis_cc, dis_cw, tmp_idx;
    dis_cc = 0;
    tmp_idx = m_pBelongCS->m_csId;
    while (tmp_idx != tgt_cs) {
        dis_cc += m_pBelongCS->m_pBelongRing->m_pRingConfig->m_linkLatencyList.at(tmp_idx).at(CC_DIRECTION);
        if (tmp_idx == 0) {
            tmp_idx = m_pBelongCS->m_pBelongRing->m_pRingConfig->m_nodeNum - 1;
        } else {
            tmp_idx--;
        }
    }
    dis_cw = 0;
    tmp_idx = m_pBelongCS->m_csId;
    while (tmp_idx != tgt_cs) {
        dis_cw += m_pBelongCS->m_pBelongRing->m_pRingConfig->m_linkLatencyList.at(tmp_idx).at(CW_DIRECTION);
        tmp_idx++;
        tmp_idx = tmp_idx % m_pBelongCS->m_pBelongRing->m_pRingConfig->m_nodeNum;
    }
    ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Cycle: {:d}, {:s} U-turn CC distance is {:d}, CW distance is {:d}, flit direction is {:d}.", m_pBelongCS->m_currentTime, m_moduleName,
                   dis_cc, dis_cw, direction);

    // calculate distance to the first target in the same direction, Ds
    // calculate distance to the last target in the reversed direction, Dr
    // if Ds > Dr, then do uturn; otherwise do nothing
    // if direction is CC, then dis_cc is the distance of the same direction, vice versa
    if (direction == CC_DIRECTION) {
        return dis_cc > dis_cw;
    } else {
        return dis_cw > dis_cc;
    }
}
//=======================================================================================================================
void TCsHighWay::doUTurn() {
    NetworkFlit *ccFlit = m_sendFlit.at(CC_DIRECTION);
    NetworkFlit *cwFlit = m_sendFlit.at(CW_DIRECTION);
    m_sendFlit.at(CC_DIRECTION) = cwFlit;
    m_sendFlit.at(CW_DIRECTION) = ccFlit;
    if (cwFlit != nullptr) {
        cwFlit->uturn_times++;
        cwFlit->can_uturn = false;
        ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} swap uturn flit, cwflit : {}.", m_pBelongCS->m_currentTime, m_moduleName, *cwFlit);
    }
    if (ccFlit != nullptr) {
        ccFlit->uturn_times++;
        ccFlit->can_uturn = false;
        ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} swap uturn flit, ccflit : {}.", m_pBelongCS->m_currentTime, m_moduleName, *ccFlit);
    }
}

// flow ctrl begin
//=======================================================================================================================
    NetworkFlowCtrl* TCsHighWay::getFlowCtrl(unsigned direction)
    {
        if(m_highWayFcBuf.at(direction).empty() || m_highWayFcBuf.at(direction).at(0)->ready_time > m_pBelongCS->m_currentTime )
        {
            return nullptr;
        }

        NetworkFlowCtrl * fc = m_highWayFcBuf.at(direction).at(0);
        m_highWayFcBuf.at(direction).pop_front();
        ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} get flow ctrl .fc : {}.",
                        m_pBelongCS->m_currentTime, m_moduleName, *fc);
        return fc;
    }
//=======================================================================================================================
    void TCsHighWay::arbitrationFc()
    {
        for(unsigned direction = 0; direction < HIGHWAY_DIRECTION_NUM; direction++)
        {

            m_sendFlowCtrl.at(direction) = this->getFlowCtrl(direction);

            tryWayToLocalFc(direction);

            tryLocalToWayFc(direction);

        }

    }
//=======================================================================================================================
    void TCsHighWay::tryWayToLocalFc(unsigned direction)
    {
        if(m_localNiNum == 0)
        {
            return ;
        }

        if(m_sendFlowCtrl.at(direction) == nullptr)
        {
            return ;
        }

        NetworkFlowCtrl *& CurFc = m_sendFlowCtrl.at(direction);
        if(CurFc != nullptr && CurFc->m_fcSpreadCnt > 0) CurFc->m_fcSpreadCnt--;

        for(unsigned inPort = 0; inPort < LOCAL_DIRECTION_NUM; inPort++)
        {
            if(m_linkNi.at(inPort) == nullptr)
            {
                continue;
            }

            NetworkFlowCtrl * newFc = new NetworkFlowCtrl(*CurFc);

            newFc->ready_time = m_pBelongCS->m_currentTime + m_linkNi.at(inPort)->getPortConfig()->m_outLatency*2 - 1;

            m_linkNi.at(inPort)->pushFlowCtrlToOut(newFc, direction);
        }

        bool  canOut = (CurFc->m_csId == m_pBelongCS->m_csId);

        if(canOut || (CurFc != nullptr && CurFc->m_fcSpreadCnt <= 0))
        {
            delete CurFc;
            CurFc = nullptr;
        }

        return;
    }
//=======================================================================================================================
    void TCsHighWay::tryLocalToWayFc(unsigned direction)
    {
        if(m_localNiNum == 0)
        {
            return ;
        }

        for(unsigned inPort = 0; inPort < LOCAL_DIRECTION_NUM; inPort++)
        {
            if(m_linkNi.at(inPort) == nullptr)
            {
                continue;
            }

            NetworkFlowCtrl * FlowCtrl = m_linkNi.at(inPort)->getFlowCtrl(direction);

            if( FlowCtrl == nullptr)
            {
                continue;
            }

            m_sendFlowCtrlFlag.at(direction) = sendFlitToWayFc(FlowCtrl, inPort, direction);

        }

        return ;
    }
//=======================================================================================================================
    bool TCsHighWay::sendFlitToWayFc(NetworkFlowCtrl *&localFlit, uint32_t inport, uint32_t direction)
    {
        //std::cout << m_moduleName << " try flit to Way"<<std::endl;
        if(m_sendFlowCtrl.at(direction) == nullptr)
        {
            // send flit to highway
            localFlit->ready_time = m_pBelongCS->m_currentTime;

            ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} receive a flowctrl from ni : {:d} send to direction : {:d} fc: {} .",
                            m_pBelongCS->m_currentTime, m_moduleName, inport, direction, *localFlit);

            m_sendFlowCtrl.at(direction) = localFlit;
            m_linkNi.at(inport)->popFlowCtrl(direction);

            return true;
        }

        ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} flowctrl failed to Way from ni : {:d} send to direction : {:d} fc: {} .",
                        m_pBelongCS->m_currentTime, m_moduleName, inport, direction, *localFlit);

        return false;
    }
//=======================================================================================================================
// flow ctrl end
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================

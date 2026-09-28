//=======================================================================================================================
/*
 * TCsHighWay.h
 *
 *  Author	  : huangsibo
 *  Created on: Sep 19, 2020
 */
//=======================================================================================================================
#ifndef RING_INCLUDE_TCSHIGHWAY_H_
#define RING_INCLUDE_TCSHIGHWAY_H_
//=======================================================================================================================
#include <boost/circular_buffer.hpp>
#include <iostream>
#include <regex>
#include <sstream>
#include <string>
#include <unordered_map>
#include <vector>

#include "chi_ring_common.h"
//=======================================================================================================================
namespace totem_v2_chi_ring {
class TCrossStation;
class NetworkFlit;
class TNetworkInterfaceBase;
class NetworkFlowCtrl;

class TCsHighWay {
   public:
    TCsHighWay(std::string moduleName, TCrossStation *csTop, uint32_t ccOutLatency, uint32_t cwOutLatency);
    virtual ~TCsHighWay();

    void storeFlit(uint32_t direction, NetworkFlit * flit);
    
    inline void storeFlowCtrl(unsigned direction, NetworkFlowCtrl * fc)
    {
        assert( m_highWayFcBuf.at(direction).full() == false );
        m_highWayFcBuf.at(direction).push_back(fc);
        return ;
    };

    // inout begin
    // common
    // input
    bool isHighwayEmpty(HighwayDirection direction);
    // output
    // inout end

    // reserve slot begin
    bool isSlotReservedFlit(NetworkFlit *flit);
    bool isHighwayItag(HighwayDirection direction, uint32_t inport);
    // reserve slot end

    NetworkFlit *getFlit(uint32_t direction);

    void setCcCwHighWay(TCsHighWay *cc, TCsHighWay *cw);
    void setLinkNi(TNetworkInterfaceBase *upNi, TNetworkInterfaceBase *downNi);

    void tryWayToLocal(uint32_t direction);
    bool canSendFlitToLocal(NetworkFlit *CurFlit, TNetworkInterfaceBase *tgtNI, uint32_t direction);

    void tryLocalToWay(uint32_t direction);
    bool sendFlitToWay(NetworkFlit *&flit, uint32_t inport, uint32_t direction);
    void tryItagProcess(uint32_t direction);
    bool canUseResvervedSlot(NetworkFlit *flit, NetworkFlit *slotFlit, uint32_t inport);
    bool tryRbrgSlotProcess(NetworkFlit *&flit, uint32_t inport, uint32_t direction);

    void setSpecialStructLatecny();

    void work_phase();
    void xfer_phase();

    void updateMergeInfo();

    void arbitration();

    void tryDirectToNi(uint32_t direction, bool isPreventNonBlockFilt = true);

    bool isTgtCs(NetworkFlit *flit, bool &isInitTgt);

    void copyTagStatusToOther(NetworkFlit *&src, NetworkFlit *&dst);

    bool isDmtSplit(uint32_t outputID, NetworkFlit *flit);

    bool isTopDieRing();

    // uturn begin
    void tryUTurn();
    bool canUTurn(NetworkFlit *flit, uint32_t direction);
    void doUTurn();
    // uturn end

    // swap begin
    void mark_lvl2_swap();
    // swap end

    // leaf-tag begin
    std::vector<std::vector<uint32_t>> m_input_fail_cycle_list;
    std::vector<uint32_t> m_dyn_leaf_tag_th;
    std::vector<uint32_t> m_dyn_leaf_tag_num;
    std::vector<uint32_t> m_dyn_leaf_tag_curr_lvl;
    std::vector<uint32_t> m_dyn_leaf_tag_curr_num;
    void updateLeafTagStatus();
    bool tryLeafTagProcess(NetworkFlit *&flit, uint32_t inport, uint32_t direction);
    // leaf-tag end

    TCrossStation *m_pBelongCS;

    std::string m_moduleName;

    std::vector<TNetworkInterfaceBase *> m_linkNi;

    std::vector<boost::circular_buffer<NetworkFlit *>> m_highWayBuf;  // 0 --- cc  1 --- cw
    std::vector<uint32_t> m_inLatency;
    std::vector<uint32_t> m_outLatency;

    bool m_specialStructForOneCycleLatency = false;

    bool m_isSwapRR;

    bool m_haveItag;
    uint32_t m_itagLive = 0;
    uint64_t m_itagIssuedCnt = 0;
    uint64_t m_itagWinSucc = 0;
    uint64_t m_itagWinFail = 0;
    uint64_t m_itagBaseSucc = 0;
    uint64_t m_itagBaseFail = 0;
    uint64_t m_itagStamp = 0;
    uint32_t m_itagSatPeak = 0;

    bool wantItag(NetworkFlit* localFlit, uint32_t inport);
    bool wantItagUarch(NetworkFlit* localFlit, uint32_t inport);

    std::vector<uint32_t> m_directToNi;

    std::vector<NetworkFlit *> m_sendFlit;
    std::vector<TCsHighWay *> m_neighbourHighWay;

    std::vector<uint32_t> m_localInputTokenList;

    uint32_t m_localNiNum;

    // statistics begin
    std::vector<uint64_t> m_highWayBusyList;
    std::vector<uint64_t> m_highWayVailBusyList;
    std::vector<uint64_t> m_efailedPassCnt;
    std::vector<std::vector<uint64_t>> m_inputFailCntList;
    std::vector<std::vector<uint64_t>> m_outputFailCntList;

    std::vector<uint64_t> m_niInputCnt;
    std::vector<uint64_t> m_niOutputCnt;
    std::vector<std::vector<uint64_t>> m_niInputDirCnt;
    std::vector<std::vector<uint64_t>> m_niOutputDirCnt;

    std::vector<uint64_t> m_niSwapCntList;
    std::vector<uint64_t> m_niSecSwapCntList;
    std::vector<uint64_t> m_niSwapChangeRouCntList;
    // statistics end

    std::vector<bool> m_hasOutputFlit;

    std::vector<bool> m_sendFlitFlag;

    double m_ringTime_work;
    double m_ringTime_xfer;

    // flow ctrl begin
    NetworkFlowCtrl* getFlowCtrl(unsigned direction);
    void    tryWayToLocalFc(unsigned direction);
    void    tryLocalToWayFc(unsigned direction);
    bool    sendFlitToWayFc(NetworkFlowCtrl *& flit, uint32_t inport, uint32_t direction);
    void    arbitrationFc();
    std::vector<boost::circular_buffer<NetworkFlowCtrl *>> m_highWayFcBuf;  // 0 --- cc  1 --- cw
    std::vector<NetworkFlowCtrl *>  m_sendFlowCtrl;
    std::vector<uint64_t>           m_ejectFailCntList;
    std::vector<uint64_t>           m_ejectFailCntOldList;
    std::vector<uint64_t>           m_highWayBusyOldList;
    std::vector<uint64_t>           m_highWayVailBusyOldList;
    std::vector<uint64_t>           m_niSwapCntOldList;
    std::vector<uint64_t>           m_niSecSwapCntOldList;
    std::vector<uint64_t>           m_niSwapChangeRouCntOldList;
    std::vector<uint64_t>           m_secSwapRouCntList;
    std::vector<uint64_t>           m_secSwapRouCntOldList;
    std::vector<bool>               m_sendFlowCtrlFlag;
    // flow ctrl end
};
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================
#endif /* RING_INCLUDE_TCSHIGHWAY_H_ */
//=======================================================================================================================

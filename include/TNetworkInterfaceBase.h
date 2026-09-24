/*
 * @Author: h00425264
 * @Date: 2021-01-07 19:35:41
 * @Description: just a base class for NI
 */
//=======================================================================================================================
#ifndef RING_INCLUDE_TNETWORKINTERFACEBASE_H_
#define RING_INCLUDE_TNETWORKINTERFACEBASE_H_
//=======================================================================================================================
#include <boost/circular_buffer.hpp>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <unordered_map>
#include <vector>

#include "TBridge.h"
#include "TNetwork.h"
#include "TPortConfig.h"
#include "chi_common.h"
#include "chi_ring_common.h"
//=======================================================================================================================
namespace totem_v2_chi_ring {
class TNetwork;
class TCrossStation;
class TBridge;
class TReserveState;
class NetworkFlit;
class TRingConfig;
class TPortConfig;

class TNetworkInterfaceBase {
   public:
    // basic component begin
    std::string m_moduleName;
    EChannelType m_channel;
    uint32_t m_subChannel;
    uint32_t m_port;

    uint32_t m_ringId;
    uint32_t m_csId;
    chi_interface::ENocDeviceType m_nocDeviceType;
    uint32_t m_portId = 0xFFFFFFFF;

    bool m_isGroupPort = false;
    uint32_t m_groupId = 0;

    TNetwork* m_pBelongRing = nullptr;
    TCrossStation* m_pBelongCS = nullptr;
    TBridge* m_pConnectBridge = nullptr;
    TReserveState* m_pOutputReserve = nullptr;
    TRingConfig* m_pRingCfg = nullptr;
    TPortConfig* m_portConfig = nullptr;

    TNetworkInterfaceBase* m_rbrgNi = nullptr;

    TNetworkInterfaceBase(std::string moduleName, TCrossStation* csTop, EChannelType channel, uint32_t subChannel, uint32_t port, std::string portCfgPath);
    virtual ~TNetworkInterfaceBase(){};
    virtual void initBufList() = 0;

    virtual TPortConfig* getPortConfig() { return m_portConfig; }

    virtual uint32_t getNiPort() { return m_port; }

    inline void setrbrgNI(TNetworkInterfaceBase* rbrgNi) { m_rbrgNi = rbrgNi; }

    void setDeviceType(chi_interface::ENocDeviceType deviceType) { m_nocDeviceType = deviceType; }
    uint32_t getPortId() const { return m_portId; }
    chi_interface::ENocDeviceType getDeviceType() const { return m_nocDeviceType; }
    // basic component end

    // tick functions begin
    double m_ringTime_work;
    double m_ringTime_xfer;
    virtual void pre_work() = 0;
    virtual void work() = 0;
    virtual void xfer() = 0;
    // tick functions end

    // input begin
    std::vector<NetworkFlit*> m_shareBuffer;
    boost::circular_buffer<uint32_t> m_freeIdxOfShareBuffer;
    std::vector<boost::circular_buffer<uint32_t>> m_usedIdxOfShareBuffer;
    std::vector<boost::circular_buffer<NetworkFlit*>> m_splitBuffer;
    std::vector<boost::circular_buffer<NetworkFlit*>> m_inputHead;

    std::vector<bool> m_candidateVld;
    std::vector<HighwayDirection> m_candidateBuffDir;
    HighwayDirection m_lastInputDir;

    uint32_t m_shareCrdNum;
    std::vector<uint32_t> m_splitCrdNum;
    boost::circular_buffer<uint32_t> m_crdRdyTimeForShare;
    std::vector<boost::circular_buffer<uint32_t>> m_crdRdyTimeForSplit;
    // old
    std::vector<uint32_t>                               m_successIntowayNum;

    virtual void initInputBuffer();

    virtual void pushShareBuffer(NetworkFlit* flit, HighwayDirection direction);
    virtual NetworkFlit* peekShareBuffer(HighwayDirection direction);
    virtual void popShareBuffer(HighwayDirection direction);
    virtual void pushSplitBuffer(NetworkFlit* flit, HighwayDirection direction);
    virtual NetworkFlit* peekSplitBuffer(HighwayDirection direction);
    virtual void popSplitBuffer(HighwayDirection direction);

    virtual void pushFlitToInBuffer(NetworkFlit* flit, HighwayDirection direction);
    virtual void inputBufferFlow();
    virtual void pushFlitFromShareToSplit();
    virtual void pushFlitToHead();
    virtual void pushFlitToIn(NetworkFlit* flit) = 0;
    virtual bool isIntoWay();
    virtual bool hasNoInputInLast(uint32_t timeTh);

    virtual void candidateArb(HighwayDirection& highway_dir, HighwayDirection& buffer_dir);
    virtual void setCandidate();
    virtual NetworkFlit* peekCandidate(uint32_t highway_dir);
    virtual void popCandidate(uint32_t highway_dir);

    virtual void updateInputCreditHelper(boost::circular_buffer<uint32_t>* crdRdyTimeQueue, uint32_t* crdCounter);
    virtual void updateInputCredit();
    virtual uint32_t getCredit(HighwayDirection direction);
    virtual uint32_t getCreditNum();
    virtual uint32_t getInputBufferMaxFlitNum();
    virtual NetworkFlit* datFlitSplitProcess(NetworkFlit* flit) { return nullptr; }
    virtual bool canSplit(NetworkFlit* flit) { return false; }
    // statistical
    std::vector<std::string> m_lastInputBufStatus;
    uint64_t m_lastInputCycle = UINT64_MAX;
    uint64_t m_multicastCnt = 0;
    uint64_t m_multicastSplitCnt = 0;
    uint64_t m_lastMulticastCnt = 0;
    uint64_t m_lastMulticastSplitCnt = 0;
    double m_totalDelay = 0;
    uint64_t m_totalFlitCnt = 0;
    double m_totalDelayPreInterval = 0;
    uint64_t m_totalFlitCntPreInterval = 0;
    std::vector<uint32_t> m_currInputBufOccu;
    std::vector<uint64_t> m_totalInputBufOccu;
    std::vector<uint32_t> m_windowMaxInputBufOccu;
    uint32_t m_windowMaxInputBufOccuSum;
    std::vector<uint32_t> m_alltimeMaxInputBufOccu;
    uint32_t m_alltimeMaxInputBufOccuSum;

    boost::circular_buffer<bool> m_inputStatusQueue;
    uint32_t m_inputStatusFailCnt;

    bool isInjectFailed(uint32_t hw_direction);
    void updateInjectFailCnt();
    bool isInputFull(HighwayDirection direction);
    bool isInputEmpty(HighwayDirection direction);
    void printInputBufStatus();
    // input end

    // output begin
    boost::circular_buffer<NetworkFlit*> m_outputBufList;

    uint32_t m_mergeInCnt;
    uint32_t m_lastMergeInCnt;
    uint32_t m_lastMergeOutCnt;
    uint32_t m_mergeOutCnt;

    bool m_isOutFull;
    bool m_mergeRR;
    uint32_t m_rrMergeDirection;

    virtual void pushFlitToOut(NetworkFlit* flit, uint32_t direction) = 0;
    virtual uint32_t getOutBufDepth() = 0;
    virtual uint32_t getOutSlotWithCrd() = 0;

    virtual bool isOutFull() = 0;
    virtual void updateMerge();
    virtual bool noReservedBuf(uint32_t direction);
    // statistical
    uint32_t m_currOutputBufOccu;
    uint64_t m_totalOutputBufOccu;
    uint32_t m_windowMaxOutputBufOccu;
    uint32_t m_alltimeMaxOutputBufOccu;
    // output end

    // i-tag begin
    // i-tag end

    // e-tag begin
    void tryClearEtag();
    virtual TReserveState* getReserveState() { return m_pOutputReserve; }
    // e-tag end

    // swap begin
    virtual void updateSwapState();
    // level-1 swap
    bool m_l1SwapState;
    bool m_l1SwapStateByIngress;
    uint32_t m_l1SwapInputCurNum;
    uint64_t m_l1SwapInputAllNum;  // 2 次后swapRR
    HighwayDirection m_l1SwapCurrDirection;
    HighwayDirection m_l1SwapDirectionRR;
    HighwayDirection m_l1SwapCandidateDir;
    uint64_t m_l1SwapBlockInputCnt = 0;
    // level-2 swap
    bool m_l2SwapState = false;
    uint32_t m_l2SwapCycleRemain = 0;
    uint32_t m_inputStallCycle = 0;
    uint32_t m_outputStallCycle = 0;
    uint64_t m_etagFcStamp = 0;
    uint64_t m_etagFcBase = 0;
    uint32_t m_etagFcAvg = 0;
    // swap end

    // inter-sllc LP: swap 状态查询接口（供 InterSllcLpMgr 调用）
    bool isL1SwapActive() const { return m_l1SwapState; }
    bool isL2SwapActive() const { return m_l2SwapState; }
    bool isAnySwapActive() const { return m_l1SwapState || m_l2SwapState; }

    // cbusy begin
    uint32_t m_ejectCbusy = 0;
    uint64_t m_ejectFailWindowCnt = 0;
    // cbusy end

    // flow ctrl begin
    std::vector<boost::circular_buffer<uint32_t>>   m_injectFailNoFlowCtrlFlagWindow;
    std::vector<boost::circular_buffer<uint32_t>>   m_injectFailAllFlagWindow;
    double                                          m_flowCtrlRateBase;
    uint32_t                                        m_direction;
    std::vector<uint32_t>                           m_sendFcValue;
    uint32_t                                        m_flowCtrlSlide;
    std::vector<uint64_t>                           m_injectFailCntNoFlowCtrl;
    std::vector<uint64_t>                           m_injectFailCntNoFlowCtrlOld;
    std::vector<NetworkFlowCtrl *>                  m_sendFlowCtrlList;
    std::vector<std::vector<std::vector<uint32_t>>> m_flowCtrlTable;
    std::vector<std::vector<NetworkFlowCtrl *>>     m_outputFcBufList;
    std::vector<uint32_t>                           m_lastFlowCtrl;
    std::vector<bool>                               m_flowCtrlTimeout;
    std::vector<uint32_t>                           m_flowCtrlTimeOutCnt;
    std::vector<double>                             m_flowCtrlCreditRate;
    std::vector<double>                             m_flowCtrlCreditRateOld;
    std::vector<uint32_t>                           m_flowCtrlTotal;
    std::vector<uint32_t>                           m_flowCtrlTotalOld;
    std::vector<double>                             m_flowCtrlCreditRateTotal;
    std::vector<double>                             m_flowCtrlCreditRateTotalOld;
    std::vector<uint32_t>                           m_flowCtrlState;
    std::vector<uint32_t>                           m_injectFailCntAllAvg;
    std::vector<uint32_t>                           m_injectFailCntNoFlowCtrlAvg;
    std::vector<boost::circular_buffer<uint32_t>>   m_injectFailCntNoFlowCtrlSlide;
    std::vector<boost::circular_buffer<uint32_t>>   m_injectFailCntAllSlide;
    std::vector<uint64_t>                           m_injectAttemptCnt;
    std::vector<uint64_t>                           m_injectAttemptCntOld;
    std::vector<uint32_t>                           m_injectAttemptCntAvg;
    std::vector<boost::circular_buffer<uint32_t>>   m_injectAttemptCntSlide;
    std::vector<uint64_t>                           m_injectSuccCnt;
    std::vector<uint64_t>                           m_injectSuccCntOld;
    std::vector<uint32_t>                           m_injectSuccCntAvg;
    std::vector<boost::circular_buffer<uint32_t>>   m_injectSuccCntSlide;
    uint64_t                                    m_injectFailCnt = 0;
    uint64_t                                    m_injectFailOldCnt = 0;
    uint64_t                                    m_lastInjectFailCnt = 0;
    uint32_t                                    m_blockCtrl;
    uint32_t                                    m_blockId;
    std::vector<std::vector<FlowCtrl *>>        m_sendFlowCtrlBuf;
    std::vector<std::vector<FlowCtrl *>>        m_flowCtrlBuf;
    bool                                        m_isBlocked = false;
    uint32_t                                    m_blockCrd = 0;
    uint32_t                                    m_curBlockCycle = 0;
    bool                                        m_isLongTimeInRingFail;
    unsigned                                    m_firstDirection = 0;
    unsigned                                    m_lastFirstDirection = 0;
    std::vector<double>                         m_tokenBucketFc;
    std::vector<int>                            m_flowCtrl;
    std::vector<bool>                           m_injectAttemptFlag;
    std::vector<bool>                           m_injectFailNoFlowCtrlFlag;
    bool                                        m_injectFailByFc;
    std::vector<bool>                           m_injectFailAllFlag;
    std::vector<uint64_t>                       m_injectFailCntAllOld;
    std::vector<uint64_t>                       m_injectFailCntAll;
    std::vector<uint32_t>                       m_ownFcValue;
    std::vector<uint32_t>                       m_ownSuccValue;
    std::vector<uint32_t>                       m_rcvFcValue;
    bool                                        m_flowCtrlEn;
    uint32_t                                    m_flowCtrlCntWindow;
    uint32_t                                    m_flowCtrlTimeOutLine;
    uint64_t                                    m_flowCtrlTableUpMask;
    uint64_t                                    m_flowCtrlTableDownMask;
    bool                                        m_flowCtrlSteady = true;
    uint32_t                                    m_flowCtrlPunish = 0;
    uint32_t                                    m_flowCtrlPunishLast = 0;
    std::vector<double>                         m_flowCtrlCreditRateEnterPunish;
    uint32_t                                    m_flowCtrlCredit;
    bool                                        m_isFcInitialized = false;      
    void initBufListFc();
    void workFc();
    void xferFc();
    uint64_t getInjectFailCnt()
    {
        return m_injectFailCnt;
    }
    uint64_t getLastInjectFailCnt()
    {
        return m_lastInjectFailCnt;
    }
    uint64_t getInjectFailOldCnt()
    {
        return m_injectFailOldCnt;
    }
    void updateInjectFailOldCnt()
    {
        m_injectFailOldCnt = m_injectFailCnt;
        return ;
    }
    uint32_t getccFlowCtrlCnt()
    {
        return m_flowCtrlTotal.at(CC_DIRECTION);
    }
    uint32_t getccFlowCtrlOldCnt()
    {
        return m_flowCtrlTotalOld.at(CC_DIRECTION);
    }
    uint32_t getcwFlowCtrlCnt()
    {
        return m_flowCtrlTotal.at(CW_DIRECTION);
    }
    uint32_t getcwFlowCtrlOldCnt()
    {
        return m_flowCtrlTotalOld.at(CW_DIRECTION);
    }
    void updateFlowCtrlOldCnt()
    {
        m_flowCtrlTotalOld.at(CC_DIRECTION) = m_flowCtrlTotal.at(CC_DIRECTION);
        m_flowCtrlTotalOld.at(CW_DIRECTION) = m_flowCtrlTotal.at(CW_DIRECTION);
        return ;
    }
    uint32_t getccFlowCtrlBias()
    {
        return m_flowCtrlCreditRateTotal.at(CC_DIRECTION);
    }
    uint32_t getcwFlowCtrlBias()
    {
        return m_flowCtrlCreditRateTotal.at(CW_DIRECTION);
    }
    uint32_t getccFlowCtrlOldBias()
    {
        return m_flowCtrlCreditRateTotalOld.at(CC_DIRECTION);
    }
    uint32_t getcwFlowCtrlOldBias()
    {
        return m_flowCtrlCreditRateTotalOld.at(CW_DIRECTION);
    }
    void updateFlowCtrlOldBias()
    {
        m_flowCtrlCreditRateTotalOld.at(CC_DIRECTION) = m_flowCtrlCreditRateTotal.at(CC_DIRECTION);
        m_flowCtrlCreditRateTotalOld.at(CW_DIRECTION) = m_flowCtrlCreditRateTotal.at(CW_DIRECTION);
        return ;
    }
    void updateTokenBucket();
    void updateFlowCtrlResult();
    void updateFlowCtrlCounter();
    void genSendFlowCtrl();
    void getRecvFlowCtrl();
    void updateFlowCtrlTable(uint32_t direction);
    void popFlowCtrl(uint32_t direction);
    void pushFlowCtrlToOut(NetworkFlowCtrl* fc, uint32_t direction);
    NetworkFlowCtrl* getFlowCtrl(uint32_t direction);
    void setFlowCtrlConfig();
    void printFlowCtrlCredit(uint32_t dir);
    // flow ctrl end
};
}  // namespace totem_v2_chi_ring
//=======================================================================================================================
#endif
//=======================================================================================================================

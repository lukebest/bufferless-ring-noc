/*
 * @Author: h00425264
 * @Date: 2021-01-11 10:04:53
 * @Description:
 */
//=======================================================================================================================
/*
 * TMultiRing.h
 *
 *  Author	  : huangsibo
 *  Created on: Oct 26, 2020
 */
//=======================================================================================================================
#ifndef RING_INCLUDE_TMULTIRING_H_
#define RING_INCLUDE_TMULTIRING_H_
//=======================================================================================================================
#include <boost/circular_buffer.hpp>
#include <iostream>
#include <string>
#include <unordered_map>
#include <vector>

#include "TSpdLogger.h"
#include "chi_ring_common.h"
//=======================================================================================================================
namespace totem_v2_chi_ring {
class TRing;
class TBridge;
class TSchedulerBridge;
class TNetworkInterface;
class TNetworkInterfaceBase;
//=======================================================================================================================
class TConnectNode {
   public:
    uint32_t m_srcRing;
    uint32_t m_dstRing;
    std::vector<std::vector<uint32_t>> m_channelCsPort;  // channel  srcCs, srcPort,dstCs,dstPort
    std::vector<bool> m_isVail;                          // channel is Vail
    std::string m_srcCfg;
    std::string m_dstCfg;
    uint32_t m_portId;

    TConnectNode() {
        m_srcRing = 0xff;
        m_dstRing = 0xff;
        m_channelCsPort.clear();
        m_channelCsPort.resize(CHANNEL_NUM);
        m_isVail.resize(CHANNEL_NUM, false);
        for (uint32_t i = 0; i < CHANNEL_NUM; i++) {
            m_channelCsPort.at(i).resize(4, 0xffff);
        }
    }
};
//=======================================================================================================================
class TMultiRing {
   public:
    chi_interface::TSocCfg *m_pSocCfg;
    std::string m_moduleName;
    uint32_t m_ringCnt;
    uint32_t m_hRingCnt;
    vector<TConnectNode> m_connectList;
    vector<TRing *> m_ringList;
    vector<TBridge *> m_manyBridgeList;  //to be accessed by SoC to schedule,since it does not belong to any ring
    vector<TBridge *> m_bridgeList;
    vector<TSchedulerBridge *> m_schedulerBridgeList;
    vector<TBridge *> m_sllcOnePortBridgeList;
    uint32_t m_routingStrategy1Hop;
    uint32_t m_routingStrategy2Hop;

    vector<uint32_t> m_swapMainRingList;

    SPD_LOGGER::p_logger_t m_debugLogger;

    vector<vector<vector<vector<uint32_t>>>> m_ringToRingNextRing;  //channel  src  dst   list of Next Ring
    vector<vector<vector<uint32_t>>> m_ringDist;                    //chanel src dst distance

    const uint32_t defaultSubChannel = 0;
    vector<uint32_t> sub_channl_cnt = {1, 1, 1, 1};

    bool dmt_swap_tgt01_optimization = true;
    bool dmt_split_at_ringBridge_optimization = true;
    bool m_d2uSllcAllTgtEn = false;     // IO die 发往D2U SLLC时优选优先，失败后回退到任意D2U SLLC节点
    bool m_aic3dioAllTgtEn = false;     // AI_BOTTOM_DIE 路由时，tgtid为AIC且本Die目的节点为3DIO(非DAT channel)，
                                        // 若当前ring是该3DIO的ring，则把当前ring所有3DIO都作为目标CS

    vector<vector<vector<vector<TRouterNode>>>> m_connectRingVec;                             // Domain: Channel Ring Ring
    std::vector<std::map<TRouterNode, TRouterNode>> m_connectCsVecMap;                        // Domain: Channel
    vector<std::unordered_map<uint32_t, std::unordered_map<uint32_t, TRouter>>> m_routerMap;  // Domain: Channel portId portId
    vector<std::unordered_map<uint32_t, std::unordered_map<uint32_t, TRouter>>> m_specialRouterMap;

    std::unordered_map<uint32_t, std::vector<uint32_t>> m_portIdToChiId;  //portID 0x22000 =>  req <RING_ID CS_ID PORT_ID> rsp snp dat  req <RING_ID CS_ID PORT_ID> rsp snp dat
    std::unordered_map<uint32_t, std::string> m_portIdToCfg;

    std::unordered_map<uint32_t, uint32_t> m_portIdtoGroupId;
    std::unordered_map<uint32_t, uint32_t> m_sllcSpecialSecSwapGroup;
    std::unordered_map<uint32_t, std::vector<uint32_t>> m_groupIdtoPortIdList;
    std::vector<std::vector<std::unordered_map<uint32_t, chi_interface::ENocDeviceType>>> m_portIdToDevice;

   public:
    TMultiRing(string name, string config, chi_interface::TSocCfg *pSocCfg);
    virtual ~TMultiRing();

    void readConfigFile(string configFile);

    bool connectDevice(CHIPort *pChiPort, uint32_t portId, uint32_t freqDivision, chi_interface::ENocDeviceType deviceType, bool is_cross_die = false);
    void creatNI(CHIPort *pChiPort, vector<vector<TNetworkInterface *>> &NI_list, uint32_t iter_startID, uint32_t portId, chi_interface::ENocDeviceType deviceType);
    void connectNoChiRBRG(TConnectNode connect);
    bool connectSchedulerBridge(vector<CHIPort *> pChiPort, vector<uint32_t> portId, vector<chi_interface::ENocDeviceType> deviceType);
    void addConnect(TConnectNode con);
    void createRouter();
    void pickSrcRouteDst(uint32_t channel, uint32_t srcid, uint32_t tgtid, vector<uint32_t> src, vector<uint32_t> tgt);
    void mrgSameGrpRte();
    void generate0HopRouter(TRouter *router, uint32_t channel, TRouterNode srcNode, TRouterNode dstNode);
    void generate1HopRouter(TRouter *router, uint32_t channel, TRouterNode srcNode, TRouterNode dstNode, uint32_t short_sel = -1);
    void generate2HopRouter(TRouter *router, uint32_t channel, uint32_t srcid, uint32_t tgtid, TRouterNode srcNode, TRouterNode dstNode, uint32_t short_sel = -1);
    void generateVringDetourRouter(TRouter *router, uint32_t channel, uint32_t srcid, uint32_t tgtid, TRouterNode srcNode, TRouterNode tgtNode);

    uint32_t getRingIdFromPortId(uint32_t portId);
    uint32_t getCsIdFromPortId(uint32_t portId);
    bool isPortConnectToRing(uint32_t portId, uint32_t ringId);
    void getThisRingTgt(uint32_t channel, uint32_t srcRing, uint32_t srcCs, uint32_t TgtportId, uint64_t &TgtCs, uint64_t &TgtPort, uint32_t &direction);
    // 将 ringId 环上所有 devType 类设备的 CS 并入 tgtAllCs，并按其 UP/DOWN port 设置 tgtPort
    void expandTgtAllCsByDevType(uint32_t channel, uint32_t ringId,
                                 chi_interface::ENocDeviceType devType,
                                 uint64_t &tgtAllCs, uint64_t &tgtPort);
    // 将 ringId 环上所有连接到 tgtTopDieId 的 3DIO 设备的 CS 并入 tgtAllCs/tgtCs，
    // 并按其 UP/DOWN port 设置 tgtPort。用于 AI_BOTTOM_DIE AIC 路由时限制可出本Die的3DIO范围。
    void expandTgtAllCsBy3DioTopDie(uint32_t channel, uint32_t ringId, uint32_t tgtTopDieId,
                                    uint64_t &tgtAllCs, uint64_t &tgtPort);
    void getGoSwapMainRingCs(uint32_t channel, uint32_t srcRing, uint32_t srcCsId, uint64_t &TgtCs, uint64_t &TgtPort, uint32_t &direction);
    void getGoSwapAllRingCs(uint32_t channel, uint32_t srcRing, uint32_t srcCsId, uint64_t &TgtCs, uint64_t &TgtPort, uint32_t &direction);

    uint32_t getDistOfRingToTgtPort(uint32_t channel, uint32_t srcRing, uint32_t TgtPort);

    void getThisRingTgtForMultiCast(uint32_t channel, uint32_t srcRing, uint32_t grpNum, const std::vector<std::vector<uint32_t>> *const pTgtList, uint64_t &tgtCs, uint64_t &tgtPort);
    // Fixme:参数太多，bad
    void clearThisRingTgtCs(uint32_t channel, uint32_t srcRing, uint32_t tgtRing, uint64_t &tgtCsList, uint32_t grpNum, std::vector<std::vector<uint32_t>> *pTgtList,
                            std::vector<std::vector<uint32_t>> *pTxnList, std::vector<std::vector<TSmmuTimeStamp *>> *pTimeStampList, std::vector<std::vector<uint32_t>> *pNewTgtList,
                            std::vector<std::vector<uint32_t>> *pNewTxnList, std::vector<std::vector<TSmmuTimeStamp *>> *pNewTimeStampList);
    void clearCoreList(uint32_t channel, uint32_t ringId, uint32_t csId, uint32_t port, uint32_t &NewtgtId, uint32_t &NewtxnId, uint64_t &tgtCsList, uint32_t grpNum,
                       std::vector<std::vector<uint32_t>> *pTgtList, std::vector<std::vector<uint32_t>> *pTxnList, std::vector<std::vector<TSmmuTimeStamp *>> *pTimeStampList,
                       std::vector<std::vector<uint32_t>> *pNewTgtList, std::vector<std::vector<uint32_t>> *pNewTxnList, std::vector<std::vector<TSmmuTimeStamp *>> *pNewTimeStampList);

    bool isSllcSpecialSecSwap(uint32_t channel, uint32_t localDiePortId, uint32_t ringId, uint32_t &tgtId, bool &isTgtSllcRing);

    vector<uint32_t> getPortIDByRingPort(uint32_t RingID, uint32_t CSID, uint32_t portID, uint32_t channel);

    bool isHRing(uint32_t ring_id);
    bool isVRing(uint32_t ring_id);
    chi_interface::ENocDeviceType devTypeByPort(uint32_t full_port_id);
    chi_interface::ENocDeviceType convertDeviceType(std::string DeviceName);

    // inter-sllc LP: 按 portId 取该 port 对接的 NI 指针列表 (扁平化所有 channel/sub_channel)
    // 通过扫描 m_bridgeList 匹配 m_portId 实现, 供 InterSllcLpMgr swap 检测使用
    std::vector<TNetworkInterfaceBase*> getNisByPortId(uint32_t portId) const;

    void print_perf_log();
};
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================
#endif /* RING_INCLUDE_TMULTIRING_H_ */
//=======================================================================================================================

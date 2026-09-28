//======================================================================================================================
/*
 * TRingConfig.h
 *
 *  Created on: Apr 29, 2020
 *      Author: h00425264
 */
//======================================================================================================================
#ifndef __RING_CONFIG_H_
#define __RING_CONFIG_H_
//======================================================================================================================
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <deque>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <queue>
#include <set>
#include <sstream>
#include <string>
#include <vector>
//======================================================================================================================
#include "chi_ring_common.h"
//======================================================================================================================
namespace totem_v2_chi_ring {
class TCsConfig;
class TPortConfig;
//======================================================================================================================
class TRingConfig {
   public:
    const int INFINITE_LATENCY = 65535;

   public:
    topology_t m_topology;
    uint32_t m_nodeNum;
    uint32_t m_oneCycleLatency;
    uint32_t m_etagReserveCycle;
    bool m_etagFcEn = false;
    bool m_etagUarch = false;
    uint32_t m_etagMaxReserveSlots = 1;
    uint32_t m_etagFcWindow = 64;
    std::vector<uint32_t> m_etagFcLevel;

    std::string m_channel;

    std::vector<uint32_t> m_nodeIdList;
    std::vector<uint32_t> m_csIdToPosIdList;

    //m_topologyGraphList[src][dst] : latency of link from src to dst, infinite if there is no link between src and dst
    std::vector<std::vector<uint32_t>> m_topologyGraphList;

    std::vector<std::vector<uint32_t>> m_linkLatencyList;  // the latency of each link

    //neighboring_port_mapping[src_cs][dest_cs]: port_id of src_cs connecting to dest_cs
    std::vector<std::map<uint32_t, uint32_t>> m_neighboringPortMapList;

    std::vector<std::map<uint32_t, uint32_t>> m_specialRouteTableList;
    std::vector<std::map<uint32_t, uint32_t>> m_routeTableList;

    //m_nextNodeList[i][j] : the next node of the shortest path from node i to j
    std::vector<std::vector<uint32_t>> m_nextNodeList;

    //shortest_latency[src][dest]: shortest latency from src to dest
    std::vector<std::vector<uint32_t>> m_shortestLatencyList;

    std::vector<std::vector<bool>> m_isRingInnerPort;

    std::vector<TCsConfig *> m_csConfigList;

    chi_interface::TSocCfg *m_pSocCfg;
    bool m_reservedChangeRingSlotEn;
    std::vector<uint32_t> m_changeRingSlotForMeList;
    //m_changeRingSlotForRingIdList Cooperate with m_changeRingSlotForRingList,
    //m_changeRingSlotForRingIdList :  slot reserved for RingId
    std::vector<uint32_t> m_changeRingSlotForRingIdList;
    std::vector<std::vector<uint32_t>> m_changeRingSlotForRingList;
    std::vector<uint32_t> m_changeRingSlotList;
    std::vector<uint32_t> m_changeRingPaSlotList;
    std::vector<uint32_t> m_changeRingSllcSlotList;
    std::vector<uint32_t> m_changeRing3DIOSlotList;
    std::vector<uint32_t> m_changeRingCpuSlotList;
    uint32_t m_changeRingSlotNum;
    bool m_halfRingJustCCSlotFalg;
    std::vector<uint32_t> m_nodeInsertInterRingSlotList;
    std::vector<uint32_t> m_nodeInterRingCrossingList;

    std::vector<bool> m_csUturnList;

    std::vector<uint32_t> m_sta_leaf_tag_cc_cs;
    std::vector<uint32_t> m_sta_leaf_tag_cw_cs;

    bool m_dyn_leaf_tag_en;
    uint32_t m_dyn_leaf_tag_monitor_window;
    std::vector<uint32_t> m_dyn_leaf_tag_th;
    std::vector<uint32_t> m_dyn_leaf_tag_num;

    // flow ctrl begin
    bool                                    m_flowCtrl_en;
    std::vector<uint32_t>                   m_flowCtrlLevel;
    uint32_t                                m_flowCtrlWindow;
    uint32_t                                m_flowCtrlTimeOutLine;
    uint32_t                                m_flowCtrlSpreadCnt;
    uint32_t                                m_flowCtrlStaticRate;
    std::vector<uint64_t>                   m_flowCtrlStaticCs;
    uint32_t                                m_flowCtrlCredit;
    // flow ctrl end
    
   public:
    TRingConfig(std::string cfgFileName, chi_interface::TSocCfg *pSocCfg, std::string channel);
    virtual ~TRingConfig();
    void printConfig();
    void readConfigFile(std::string cfgFileName, bool fileMustExist);
    bool convertPortName(const string name, uint32_t &port_id);
    void generateCsConfig();
    void reset();
};
//======================================================================================================================
} /* namespace totem_v2_chi_ring */
//======================================================================================================================
#endif /* RING_1951_INCLUDE_TRINGCONFIG_H_ */

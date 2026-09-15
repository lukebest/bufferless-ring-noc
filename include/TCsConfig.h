//=======================================================================================================================
/*
 * TCsConfig.h
 *
 *  Author	  : h00425264
 *  Created on: May 4, 2020
 */
//=======================================================================================================================
#ifndef __CS_CONFIG_H_
#define __CS_CONFIG_H_
//=======================================================================================================================
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <deque>
#include <iomanip>
#include <iostream>
#include <map>
#include <queue>
#include <set>
#include <sstream>
#include <string>
#include <vector>
//=======================================================================================================================
#include "chi_ring_common.h"
//=======================================================================================================================
namespace totem_v2_chi_ring {
class TPortConfig;
class TRingConfig;
//=======================================================================================================================
class TCsConfig {
   public:
    chi_interface::TSocCfg *m_pSocCfg;
    uint32_t m_csId;
    std::string m_channelName;

    bool m_canInsertAfterRemove;
    bool m_directConnect;

    bool m_isEndPointNode;
    uint32_t m_singleDirection;

    std::map<uint32_t, uint32_t> m_routeTableMap;
    std::vector<uint32_t> m_highWaylatencyList;

    TRingConfig *m_pBelongRingConfig;
    uint32_t m_circleDirection;
    bool m_isUturn;

    // flow ctrl begin
    bool                                    m_upNiflowCtrlEn;
    uint64_t                                m_upNiflowCtrlTableUpMask;
    uint64_t                                m_upNiflowCtrlTableDownMask;
    uint32_t                                m_upNiflowCtrlRate;
    uint32_t                                m_upNiflowCtrlCntWindow;
    uint32_t                                m_upNiflowCtrlTimeOutLine;
    bool                                    m_downNiflowCtrlEn;
    uint64_t                                m_downNiflowCtrlTableUpMask;
    uint64_t                                m_downNiflowCtrlTableDownMask;
    uint32_t                                m_downNiflowCtrlRate;
    uint32_t                                m_downNiflowCtrlCntWindow;
    uint32_t                                m_downNiflowCtrlTimeOutLine;
    // flow ctrl end

   public:
    TCsConfig(string channelName, chi_interface::TSocCfg *pSocCfg);
    virtual ~TCsConfig();

    void setCsId(uint32_t csId);
    void setrouteTable(uint32_t key, uint32_t value);
    void setLatency(uint32_t port, uint32_t latency);
    void setRingConfig(TRingConfig *ringConfig);
    void setcircleDirection(uint32_t direction);
    void setInsertAfterRemove(bool isOpen);
    void setDirectConnect(bool directConnect);
    void setUturnCs(bool isUturn);
};
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================
#endif /* RING_1951_INCLUDE_TCSCONFIG_H_ */

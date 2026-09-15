/*
 * @Author: h00425264
 * @Date: 2021-01-08 11:03:41
 * @Description:
 */
//=======================================================================================================================
/*
 * TCrossStation.h
 *
 *  Author	  : huangsibo
 *  Created on: Sep 21, 2020
 */
//=======================================================================================================================
#ifndef RING_INCLUDE_TCROSSSTATION_H_
#define RING_INCLUDE_TCROSSSTATION_H_
//=======================================================================================================================
#include <boost/circular_buffer.hpp>
#include <iostream>
#include <string>
#include <unordered_map>
#include <vector>

#include "TUnit.hpp"
#include "chi_common.h"
#include "chi_ring_common.h"
//=======================================================================================================================
namespace totem_v2_chi_ring {
class TNetwork;
class TNetworkInterface;
class TNetworkInterfaceBase;
class TNetworkInterfaceRbrg;
class TCsHighWay;
class TRingConfig;
class NetworkFlit;
class TCsConfig;
//=======================================================================================================================
class TCrossStation : public TUnit {
   public:
    TCrossStation(std::string moduleName, TNetwork* ringTop, EChannelType channel, uint32_t subChannel, uint32_t csId, TCsConfig* pCsConfig);
    bool isSameDirection(uint32_t flitOutput, uint32_t output);
    void setNeighbourCS(TCsHighWay* ccHighway, TCsHighWay* cwHighway);
    void initRbrgSlot(uint32_t highWayDirection, chi_interface::ENocDeviceType device = chi_interface::RBRG, bool changeRingReservedJustForMe = false, bool changeRingResrvedJustForRing = false,
                      uint32_t changeRingResrvedJustForRingId = 0);
    TNetworkInterface* createNi(uint32_t direction, const std::string& portCfgPath);
    TNetworkInterfaceRbrg* createRbrgNi(uint32_t direction, const std::string& portCfgPath);

    void work();
    void xfer();
    virtual ~TCrossStation();
    uint32_t calOutputDirection(uint32_t tgtCsId);

    std::string m_moduleName;
    uint64_t m_currentTime;
    double m_ringTime_work;
    double m_ringTime_xfer;
    TNetwork* m_pBelongRing;
    uint32_t m_csId;

    TCsConfig* m_pCsConfig;
    TCsHighWay* m_pCsHighWay;

    std::vector<TNetworkInterfaceBase*> m_niList;
    EChannelType m_channel;
    uint32_t m_subChannel;

    // ring perf begin
    std::map<std::string, std::vector<uint64_t>> m_perfStatTotal;
    std::map<std::string, std::vector<uint64_t>> m_perfStatWindow;
    std::map<std::string, std::vector<uint64_t>> m_perfStatSample;
    void perfStatSnapshot();
    void printTotalPerfLog(uint64_t cycle);
    void printIntervalPerfLog(uint64_t cycle, uint64_t cur_cycle);
    // ring perf end

    // flow ctrl begin
    FlowCtrl *      m_flowCtrl;
    void    setUpNiFlowCtrl(uint64_t upmask, uint64_t downmask, uint32_t rate, uint32_t window, uint32_t timeout);
    void    setDownNiFlowCtrl(uint64_t upmask, uint64_t downmask, uint32_t rate, uint32_t window, uint32_t timeout);
    // flow ctrl end
};
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================
#endif /* RING_INCLUDE_TCROSSSTATION_H_ */
//=======================================================================================================================

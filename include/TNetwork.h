/*
 * @Author: h00425264
 * @Date: 2021-01-18 15:58:38
 * @Description:
 */
//=======================================================================================================================
/*
 * TNetwork.h
 *
 *  Author	  : huangsibo
 *  Created on: Sep 24, 2020
 */
//=======================================================================================================================
#ifndef RING_INCLUDE_TNETWORK_H_
#define RING_INCLUDE_TNETWORK_H_
//=======================================================================================================================
#include <boost/circular_buffer.hpp>
#include <iostream>
#include <string>
#include <vector>

#include "TSpdLogger.h"
#include "TUnit.hpp"
#include "chi_ring_common.h"
//=======================================================================================================================
class TEslLog;
//=======================================================================================================================

namespace totem_v2_chi_ring {
class TRingConfig;
class TCrossStation;
class TNetworkInterface;
class TMultiRing;
class TNetwork;
class TRing;
//=======================================================================================================================
class TNetwork : public TUnit {
   public:
    string m_moduleName;
    EChannelType m_channel;
    uint32_t m_subChannel;
    bool m_isSwapMainRing;
    uint64_t m_currentCycle;
    uint64_t m_flitId;
    uint32_t m_id;
    double m_ringTime_work;
    double m_ringTime_xfer;
    TMultiRing *m_top;
    TRing *m_pRing;
    std::vector<TCrossStation *> m_csList;
    chi_interface::TSocCfg *m_pSocCfg;
    TRingConfig *m_pRingConfig;

    SPD_LOGGER::p_logger_t m_debugLogger;
    SPD_LOGGER::p_logger_t m_perfLogger;
    void print_perf_log();

   public:
    TNetwork(string name, string configureFile, uint32_t id, EChannelType channel, uint32_t subChannel, chi_interface::TSocCfg *pSocCfg, TMultiRing *top, TRing *pRing);
    virtual ~TNetwork();
    void constructRing();
    uint32_t getZoneInfo(uint32_t portId);
    std::vector<uint32_t> getCoalesceDistList(uint32_t coaPortId);
    void work();
    void xfer();
    uint64_t getFlitId();
    uint32_t getNextNodeLatency(uint32_t csId, uint32_t direction);
};
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================
#endif /* RING_INCLUDE_TNETWORK_H_ */
//=======================================================================================================================

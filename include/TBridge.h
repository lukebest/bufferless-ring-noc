//=======================================================================================================================
/*
 * TBridge.h
 *
 *  Author	  : huangsibo
 *  Created on: Sep 22, 2020
 */
//=======================================================================================================================
#ifndef RING_INCLUDE_TBRIDGE_H_
#define RING_INCLUDE_TBRIDGE_H_
//=======================================================================================================================
#include <deque>
#include <sstream>
#include <unordered_map>

#include <boost/circular_buffer.hpp>

#include "ChiModule.h"
#include "TDaw.h++"
#include "TMultiRing.h"
#include "TPortConfig.h"
#include "TSpdLogger.h"
#include "TWrrArbitor.h++"
#include "chi_ring_common.h"
//=======================================================================================================================
namespace chi_interface {
class TSocCfg;
}
//=======================================================================================================================
namespace totem_v2_chi_ring {
class TMultiRing;
class TNetworkInterface;
//=======================================================================================================================
class TBridge : public chi_public_modules::ChiModule {
   public:
    TBridge(std::string name, uint32_t portID, chi_interface::TSocCfg* socCfg, std::string portCfgPath, uint32_t freqDivision, vector<uint32_t> sub_channl_cnt, TMultiRing* top);
    virtual ~TBridge();
    TMultiRing* m_top;
    std::string m_moduleName;
    uint32_t m_portId;
    vector<uint32_t> sub_channl_cnt;
    uint64_t m_belongRingCycle_work;
    uint64_t m_belongRingCycle_xfer;
    uint32_t m_freqDivision;
    double m_ringTime_work;
    double m_ringTime_prexfer;
    const vector<std::unordered_map<uint32_t, std::unordered_map<uint32_t, TRouter>>>* m_pRouterMap;  // Domain: Channel portId portId

    chi_interface::TSocCfg* m_pSocCfg;

    TPortConfig* m_portCfg[CHANNEL_NUM] = {nullptr, nullptr, nullptr, nullptr};

    vector<vector<vector<TNetworkInterface*>>> NIs;  //1d: NI port; 2d: req/rsp/snp/dat 3d: sub_channel
    uint32_t defaultCSNIID = 0;
    uint32_t cs_ni_cnt;
    bool oneToTwoBridge = false;

    std::vector<std::vector<uint32_t>> m_selectNiRRList;
    std::vector<std::vector<uint32_t>> m_sendToDeviceRRPtr;  // 1d: req/rsp/snp/dat 2d: sub_channel

    vector<vector<uint32_t>> m_credits;
    vector<vector<uint32_t>> m_credits_sent;
    vector<vector<uint32_t>> m_credits_rcvd;

    vector<vector<NetworkFlit*>> m_flitToCs;
    // Flits after the first one taken from the device in a cycle (endpointSendPerCycle > 1).
    vector<vector<std::deque<NetworkFlit*>>> m_flitToCsExtra;

    vector<vector<vector<boost::circular_buffer<NetworkFlit*>>>> m_flitToDevice;  //1d: req/rsp/snp/dat 2d: sub_channel 3d: NI port

    SPD_LOGGER::p_logger_t m_debugLogger;

    void work_phase();
    void preXfer();
    void xfer_phase();

    void setRouter(const vector<std::unordered_map<uint32_t, std::unordered_map<uint32_t, TRouter>>>* pRouterMap);
    uint32_t pick_NI_to_insert(NetworkFlit* m_FlitToCs, EChannelType chnl_type, uint32_t sub_chnl_id);

    void setNi(vector<vector<TNetworkInterface*>> _NIs);
    void setNi(vector<vector<TNetworkInterface*>> _NIs0, vector<vector<TNetworkInterface*>> _NIs1);

    std::vector<std::vector<TMultiPathWrrCounter>> m_wrrCounter;

    // 2 options each: index 0 = no detour (false), index 1 = detour (true).
    // Initialized from per-channel detour percentages: weight[0] = 100 - pct, weight[1] = pct.
    std::vector<std::vector<TWrrArbitor>> m_detourHa2HAArbitor;
    std::vector<std::vector<TWrrArbitor>> m_detour3dioArbitor;
    std::vector<std::vector<TWrrArbitor>> m_detourHa2TopArbitor;

    void initializeRoutingInfo(EChannelType chn_type, uint32_t sub, NetworkFlit* newFlit);
    void storeFlitFromOutside();

    void getFlitFromNI();

    void sendFlitOutFromNI();

    void applyEndpointLinkWidth();

    void updateCredit();
    void sendCredit();

   private:
    void setNi(vector<vector<vector<TNetworkInterface*>>> _NIs);
};
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================
#endif /* RING_INCLUDE_TRINGBRIDGE_H_ */
//=======================================================================================================================

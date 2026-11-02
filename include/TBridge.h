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
#include <sstream>
#include <unordered_map>

#include <boost/circular_buffer.hpp>

#include "ChiModule.h"
#include "TDaw.h++"
#include "TMultiRing.h"
#include "TPortConfig.h"
#include "TSpdLogger.h"
#include "TSrcfcPcb.h"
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

    void updateCredit();
    void sendCredit();

    // srcfc_pcb (read-side source flow control). All state is per bridge; nothing is shared across bridges.
    // Off (the default: SRCFC_PCB_EN unset or 0) keeps PcbRole::None, so no hook below does anything.
    enum class PcbRole { None, Dio, Aic };
    srcfc_pcb::RunParams m_pcbParams;  // parsed once in the ctor from the environment
    PcbRole m_pcbRole = PcbRole::None;
    srcfc_pcb::DioMonitor m_pcbDio;  // 3DIO bridge only: read beats owed on this link
    srcfc_pcb::PcbCore<8> m_pcbCore;  // AIC bridge only: per-link window/pool/hold
    uint32_t m_pcbLink = 0;           // 3DIO bridge: own link index (own raw port - 0x50)
    uint64_t m_pcbAicCycle = 0;       // AIC bridge: free-running AIC-cycle counter for the strobe
    uint32_t m_pcbInflight[8] = {};   // AIC bridge: in-flight reads per 3DIO link
    struct PcbTxn {
        uint32_t link;
        uint32_t beats_left;
    };
    std::unordered_map<uint32_t, PcbTxn> m_pcbTxn;  // AIC bridge: txnid -> link + remaining read DAT beats
    // diagnostics (printed once at destruction)
    uint64_t m_pcbFirstBusyNs = 0;  // 0 = never
    uint64_t m_pcbBorrowIssues = 0;
    uint64_t m_pcbPoolMismatch = 0;
    uint64_t m_pcbBeatsReleased = 0;

   private:
    void setNi(vector<vector<vector<TNetworkInterface*>>> _NIs);
    uint32_t pcb_derived_pool() const;                       // sum over links of max(0, inflight - priv)
    bool pcb_req_blocked(uint32_t chn_id, uint32_t sub) const;  // AIC: slot holds a gated REQ
    bool pcb_admit_req(NetworkFlit* flit);                   // AIC: window/pool admission for one REQ
};
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================
#endif /* RING_INCLUDE_TRINGBRIDGE_H_ */
//=======================================================================================================================

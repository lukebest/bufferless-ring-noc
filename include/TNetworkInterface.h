#ifndef RING_INCLUDE_TNETWORKINTERFACE_H_
#define RING_INCLUDE_TNETWORKINTERFACE_H_
//=======================================================================================================================
#include <boost/circular_buffer.hpp>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <vector>

#include "TNetworkInterfaceBase.h"
#include "chi_common.h"
//=======================================================================================================================
namespace totem_v2_chi_ring {
class NetworkFlit;
class TCrossStation;
class TPortConfig;
class TNetwork;
class TBridge;

class TNetworkInterface : public TNetworkInterfaceBase {
   public:
    // basic component begin
    TNetworkInterface(std::string moduleName, TCrossStation *csTop, EChannelType channel, uint32_t subChannel, uint32_t direction, std::string portCfgPath);
    virtual ~TNetworkInterface();
    void initBufList() override;
    // basic component end

    // tick functions begin
    void pre_work();  // called between xfer() and work(), which is required by CrossStation Highway 's work() to
                      // get last cycle's NI's xfer() information
    void work();
    void xfer();
    // tick functions end

    // input begin
    PRBS11 m_prbs11;
    unsigned m_directrionRR;

    void pushFlitToIn(NetworkFlit *flit) override;
    NetworkFlit *datFlitSplitProcess(NetworkFlit *flit);
    bool canSplit(NetworkFlit *flit);
    // input end

    // output begin
    void pushFlitToOut(NetworkFlit *flit, uint32_t direction) override;
    NetworkFlit *getFlitFromOut();
    void popFlitFromOut();
    bool isOutFull();
    uint32_t getOutBufDepth();
    uint32_t getOutSlotWithCrd() override;
    // output end

    // routing begin
    unsigned m_ha_special_routing_rr_dir;
    unsigned m_sllc_special_routing_rr_dir;
    // Per-entry WRR arbitors for ratioRouting; sized & init'd in constructor to
    // match m_portConfig->m_ratioRoutingEntries.size(). Each arbitor has 2 options:
    // index 0 = optimal (shortest) direction, index 1 = reverse direction.
    std::vector<TWrrArbitor> m_ratioRoutingArbitor;
    void dmtFlitRoutingOptimization(NetworkFlit *flit);
    // routing end
};

//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================
#endif /* RING_INCLUDE_TNETWORKINTERFACE_H_ */
//=======================================================================================================================

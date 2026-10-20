#ifndef RING_INCLUDE_TNETWORKINTERFACERBRG_H_
#define RING_INCLUDE_TNETWORKINTERFACERBRG_H_
//=======================================================================================================================
#include <boost/circular_buffer.hpp>
#include <deque>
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
class TReserveState;
class TPortConfig;
class TNetwork;
class TBridge;
class TRing;

class TNetworkInterfaceRbrg : public TNetworkInterfaceBase {
   public:
    // basic component begin
    TNetworkInterfaceRbrg(std::string moduleName, TCrossStation* csTop, EChannelType channel, uint32_t subChannel, uint32_t direction, std::string portCfgPath);
    virtual ~TNetworkInterfaceRbrg();
    void initBufList() override;
    // basic component end

    // tick functions begin
    void pre_work();  // called between xfer() and work(), which is required by CrossStation Highway 's work() to
                      // get last cycle's NI's xfer() information
    void work();
    void xfer();
    // tick functions end

    // input begin
    void pushFlitToIn(NetworkFlit* flit) override { assert(0); }
    void reInitializeNetworkFlit(NetworkFlit* flit);
    // input end

    // output begin
    std::vector<boost::circular_buffer<uint32_t>> m_indexOfMergeList;
    boost::circular_buffer<uint32_t> m_noUseIndexOfMergeList;

    void pushFlitToOut(NetworkFlit* flit, uint32_t direction) override;
    NetworkFlit* getFlitFromOut(uint32_t direction);
    void popFlitFromOut(uint32_t direction);
    bool isOutFull();
    bool noReservedBuf(uint32_t direction) override;
    uint32_t getOutSlotWithCrd() override;
    uint32_t getOutBufDepth();
    // output end

    // InnerSwitch. Touched only when port config innerSwitchEn is true.
    void advanceInnerSwitch();
    void addTurnCredit(uint32_t n);
    uint32_t freeExtended() const;
    uint32_t fifoOcc(uint32_t dir) const;
    NetworkFlit* m_isPipe[2][4] = {};
    std::deque<NetworkFlit*> m_isFifo[2];
    uint32_t m_turnCredits = 0;
    uint64_t m_isTurnRefuse = 0;
    uint64_t m_isStarve = 0;
    uint64_t m_isAdmitted = 0;
    uint64_t m_isLeft = 0;
    uint64_t m_isFifoStall = 0;
};
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================
#endif /* RING_INCLUDE_TNETWORKINTERFACERBRG_H_ */
//=======================================================================================================================

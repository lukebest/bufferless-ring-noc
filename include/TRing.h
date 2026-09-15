/*
 * @Author: h00425264
 * @Date: 2021-03-22 15:53:47
 * @Description:
 */
//=======================================================================================================================
/*
 * TRing.h
 *
 *  Author	  : huangsibo
 *  Created on: Oct 14, 2020
 */
//=======================================================================================================================
#ifndef RING_INCLUDE_TRING_H_
#define RING_INCLUDE_TRING_H_
//=======================================================================================================================
#include <algorithm>

#include "TUnit.hpp"
#include "chi_ring_common.h"
//=======================================================================================================================
namespace totem_v2_chi_ring {
class TNetwork;
class TBridge;
class TNetworkInterface;
class TMultiRing;
//=======================================================================================================================
class TRing : public TUnit {
   public:
    string m_moduleName;
    uint32_t m_ringId;
    vector<uint32_t> sub_channel_cnt;

    TMultiRing *m_top;
    std::vector<vector<TNetwork *>> m_networkList;
    std::vector<TBridge *> m_bridgeList;
    chi_interface::TSocCfg *m_pSocCfg;

    void add_bridge(TBridge *new_bridge) {
        if (std::find(m_bridgeList.begin(), m_bridgeList.end(), new_bridge) != m_bridgeList.end()) {
            assert(0 && "add the same bridge into the network");
        }
        m_bridgeList.push_back(new_bridge);
    }

   public:
    TRing(string name, string configureFile, uint32_t ringId, chi_interface::TSocCfg *pSocCfg, TMultiRing *top);
    virtual ~TRing();

    void work();

    void xfer();
};
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================
#endif /* RING_INCLUDE_TRING_H_ */
//=======================================================================================================================

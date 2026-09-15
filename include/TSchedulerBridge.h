/*
 * TSchedulerBridge.h
 *
 *  Created on: May 14, 2021
 *      Author: huangsibo
 */
//=======================================================================================================================
#ifndef RING_INCLUDE_TSCHEDULERBRIDGE_H_
#define RING_INCLUDE_TSCHEDULERBRIDGE_H_
//=======================================================================================================================
#include <boost/circular_buffer.hpp>
#include <iostream>
#include <string>
#include <vector>

#include "TUnit.hpp"
//=======================================================================================================================
namespace chi_interface {
class TSocCfg;
}
namespace totem_v2_chi_ring {
class TBridge;
//=======================================================================================================================
class TSchedulerBridge : public TUnit {
   public:
    std::vector<TBridge*> m_bridgeList;
    std::vector<uint32_t> m_token;
    chi_interface::TSocCfg* m_pSocCfg;
    double m_ringTime_work;
    double m_ringTime_xfer;

    void work();
    void xfer();
    TSchedulerBridge(std::vector<TBridge*> bridgeList, chi_interface::TSocCfg* socCfg);
    virtual ~TSchedulerBridge();
};
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================
#endif /* RING_INCLUDE_TSCHEDULERBRIDGE_H_ */
//=======================================================================================================================

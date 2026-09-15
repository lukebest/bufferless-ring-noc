/* $$$!!Warning: Huawei key information asset. No spread without permission.$$$ */
/* CODEMARK:RKeR1B8WMAfemkt1tTDGp4eOEddgxKn4NOPmdw0w+6Q3n1pxgDEX+kGBiRV20e1NKuLwOh60qWwx
7DOUvTqsDvrq/dE8ffW/PWwRCL3YmtlMyfxpAUih8AM/wLP033RA1IpTc25Ez5kBG4blUNBIrpC7
7EVMlh5UuysAQO4V7rvlBloo1nKXHiirVqsytCRI4VItwyJS/YGlrUhoHE3JEtTNvN7OA8jRq1/4
vuEp25B2Lu+b63YyOfmPP6amxoMOwYxCIus7H+Yz5pdtr7zdF7TW0PQnUcWCB7nkrc3RwTaylDGu
s+eM2/dPQE3JyCih# */
/* $$$!!Warning: Deleting or modifying the preceding information is prohibited.$$$ */
/*
 * TSchedulerBridge.cpp
 *
 *  Created on: May 14, 2021
 *      Author: huangsibo
 */
//=======================================================================================================================
#include "TSchedulerBridge.h"

#include "TBridge.h"
//=======================================================================================================================
namespace totem_v2_chi_ring {
//=======================================================================================================================
TSchedulerBridge::TSchedulerBridge(std::vector<TBridge*> bridgeList, chi_interface::TSocCfg* socCfg) : TUnit("scheduler") {
    m_pSocCfg = socCfg;
    m_ringTime_work = 0.0;
    m_ringTime_xfer = 0.0;
    // TODO Auto-generated constructor stub
    for (auto bridge : bridgeList) {
        m_bridgeList.push_back(bridge);
    }

    m_token.resize(CHANNEL_NUM, 0);

    return;
}
//=======================================================================================================================
void TSchedulerBridge::work() {
    for (auto bridge : m_bridgeList) {
        bridge->work();
    }
    // }
}
//=======================================================================================================================
void TSchedulerBridge::xfer() {
    for (auto bridge : m_bridgeList) {
        bridge->xfer();
    }
}
//=======================================================================================================================
TSchedulerBridge::~TSchedulerBridge() {
    // TODO Auto-generated destructor stub
    return;
}
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================

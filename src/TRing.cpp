/* $$$!!Warning: Huawei key information asset. No spread without permission.$$$ */
/* CODEMARK:RKeR1B8WMAfemkt1tTDGp4eOEddgxKn4NOPmdw0w+6Q3n1pxgDEX+kGBiRV20e1NKuLwOh60qWwx
7DOUvTqsDvrq/dE8ffW/PWwRCL3YmtlMyfxpAUih8AM/wLP033RA1IpTc25Ez5kBG4blUNBIrpC7
7EVMlh5UuysAQO4V7rvlBloo1nKXHiirVqsytCRI4VItwyJS/YGlrUhoHE3JEo1OlF7Ph+BWxHiP
Y9exP79XYFPG1s7USo6nJx4c4ZMBqJyIVzhVBPIBlIPeuv4b5eWP4bpkLslEJyQDeU/p+X6hhR5S
+NJV4MmuSUDJa9CQ# */
/* $$$!!Warning: Deleting or modifying the preceding information is prohibited.$$$ */
/*
 * @Author: h00425264
 * @Date: 2021-03-22 15:54:48
 * @Description:
 */
//=======================================================================================================================
/*
 * TRing.cpp
 *
 *  Author	  : huangsibo
 *  Created on: Oct 14, 2020
 */
//=======================================================================================================================
#include "TRing.h"

#include "FlowControlUnit.h"
#include "TBridge.h"
#include "TCrossStation.h"
#include "TMultiRing.h"
#include "TNetwork.h"
#include "TNetworkInterface.h"
#include "TRingConfig.h"
#include "TStringTool.hpp"
//=======================================================================================================================
namespace totem_v2_chi_ring {
//=======================================================================================================================
TRing::TRing(string name, string configureFile, uint32_t ringId, chi_interface::TSocCfg* pSocCfg, TMultiRing* top) : TUnit(name) {
    priority = 17;
    // TODO Auto-generated constructor stub
    m_moduleName = name;
    m_pSocCfg = pSocCfg;
    m_ringId = ringId;
    m_top = top;
    sub_channel_cnt = m_top->sub_channl_cnt;

    if (m_pSocCfg->m_globalFlowCtlRingEnable) {
        auto* fcu = static_cast<soc_platform::FlowControlUnit*>(m_pSocCfg->m_flowCtlUnit);
        fcu->addNoC(m_moduleName);
    }

    m_networkList.clear();
    m_networkList.resize(CHANNEL_NUM);
    for (uint32_t i = 0; i < CHANNEL_NUM; i++) {
        for (uint32_t k = 0; k < sub_channel_cnt.at(i); k++) {
            string module_name = name + CHANNEL_INDEX_NAME[i] + "_sub" + to_string(k);
            m_networkList.at(i).push_back(new TNetwork(module_name, configureFile, ringId, EChannelType(i), k, m_pSocCfg, top, this));
        }
    }
}
//=======================================================================================================================
TRing::~TRing() {
    // TODO Auto-generated destructor stub
    for (uint32_t i = 0; i < CHANNEL_NUM; i++) {
        for (uint32_t k = 0; k < sub_channel_cnt.at(i); k++) {
            delete m_networkList.at(i).at(k);
            m_networkList.at(i).at(k) = nullptr;
        }
    }
    return;
}
//=======================================================================================================================
void TRing::work() {
    for (uint32_t i = 0; i < CHANNEL_NUM; i++) {
        for (uint32_t k = 0; k < sub_channel_cnt.at(i); k++) {
            auto& network = m_networkList.at(i).at(k);
            network->work();
            for (uint32_t j = 0; j < network->m_csList.size(); j++) {
                network->m_csList.at(j)->work();
            }
        }
    }

    for (int i = 0; i < m_bridgeList.size(); i++) {
        m_bridgeList.at(i)->work();
    }
}
void TRing::xfer() {
    for (uint32_t i = 0; i < CHANNEL_NUM; i++) {
        for (uint32_t k = 0; k < sub_channel_cnt.at(i); k++) {
            auto& network = m_networkList.at(i).at(k);
            network->xfer();
            for (uint32_t j = 0; j < network->m_csList.size(); j++) {
                network->m_csList.at(j)->xfer();
            }
        }
    }

    for (int i = 0; i < m_bridgeList.size(); i++) {
        m_bridgeList.at(i)->xfer();
    }
}
//=======================================================================================================================
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================

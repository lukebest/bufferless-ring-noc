/* $$$!!Warning: Huawei key information asset. No spread without permission.$$$ */
/* CODEMARK:RKeR1B8WMAfemkt1tTDGp4eOEddgxKn4NOPmdw0w+6Q3n1pxgDEX+kGBiRV20e1NKuLwOh60qWwx
7DOUvTqsDvrq/dE8ffW/PWwRCL3YmtlMyfxpAUih8AM/wLP033RA1IpTc25Ez5kBG4blUNBIrpC7
7EVMlh5UuysAQO4V7rvlBloo1nKXHiirVqsytCRI4VItwyJS/YGlrUhoHE3JEiNdLkhwPe/U+Zu1
42wRP5Ieob/uI83LFKKGpQ1arVWtFcZIsiOSXR/U+iHPg0Dv+i1aFUS9sR6qBOPw7l5kSf+FwiLd
ey1xJS3hT334Fudb# */
/* $$$!!Warning: Deleting or modifying the preceding information is prohibited.$$$ */
//================================================================================================================
/*
 * TCsConfig.cpp
 *
 *  Author	  : h0025264
 *  Created on: May 4, 2020
 */
//=======================================================================================================================
#include "TCsConfig.h"
//=======================================================================================================================
#include "TPortConfig.h"
#include "chi_ring_common.h"
//=======================================================================================================================
namespace totem_v2_chi_ring {
//=======================================================================================================================
TCsConfig::TCsConfig(std::string channelName, chi_interface::TSocCfg *pSocCfg) {
    m_pSocCfg = pSocCfg;
    m_csId = 0;
    m_channelName = channelName;
    m_canInsertAfterRemove = false;
    m_pBelongRingConfig = nullptr;
    m_directConnect = false;

    m_isEndPointNode = false;
    m_singleDirection = 0;
    m_circleDirection = 1;
    m_isUturn = false;

    m_highWaylatencyList.resize(HIGHWAY_DIRECTION_NUM, 1);

    std::string commonFile = m_pSocCfg->m_cfgPath + "port_common.csv";
    m_canInsertAfterRemove = false;

    // flow ctrl begin
    m_upNiflowCtrlEn = false;
    m_upNiflowCtrlTableUpMask = 0;
    m_upNiflowCtrlTableDownMask = 0;
    m_upNiflowCtrlRate = 50;
    m_upNiflowCtrlCntWindow = 128;
    m_upNiflowCtrlTimeOutLine = 32;
    m_downNiflowCtrlEn = false;
    m_downNiflowCtrlTableUpMask = 0;
    m_downNiflowCtrlTableDownMask = 0;
    m_downNiflowCtrlRate = 50;
    m_downNiflowCtrlCntWindow = 128;
    m_downNiflowCtrlTimeOutLine = 32;
    // flow ctrl end
}
//=======================================================================================================================
TCsConfig::~TCsConfig() {}
//=======================================================================================================================
void TCsConfig::setCsId(uint32_t csId) {
    m_csId = csId;
    return;
}
//=======================================================================================================================
void TCsConfig::setrouteTable(uint32_t key, uint32_t value) {
    m_routeTableMap[key] = value;
    return;
}
//=======================================================================================================================
void TCsConfig::setLatency(uint32_t port, uint32_t latency) {
    assert(port == LEFT_PORT || port == RIGHT_PORT);

    m_highWaylatencyList.at(port) = latency;
    return;
}
//=======================================================================================================================
void TCsConfig::setRingConfig(TRingConfig *ringConfig) {
    m_pBelongRingConfig = ringConfig;
    return;
}
//=======================================================================================================================
void TCsConfig::setcircleDirection(uint32_t direction) {
    m_circleDirection = direction;
    return;
}
//=======================================================================================================================
void TCsConfig::setInsertAfterRemove(bool isOpen) {
    m_canInsertAfterRemove = m_canInsertAfterRemove || isOpen;
    return;
}
//=======================================================================================================================
void TCsConfig::setDirectConnect(bool directConnect) {
    m_directConnect = directConnect;
    return;
}
//=======================================================================================================================
void TCsConfig::setUturnCs(bool isUturn) {
    //assert(m_pBelongRingConfig->m_topology == HalfRing);
    m_isUturn = isUturn;
    return;
}
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================

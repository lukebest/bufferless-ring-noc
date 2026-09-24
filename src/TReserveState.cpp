/* $$$!!Warning: Huawei key information asset. No spread without permission.$$$ */
/* CODEMARK:RKeR1B8WMAfemkt1tTDGp4eOEddgxKn4NOPmdw0w+6Q3n1pxgDEX+kGBiRV20e1NKuLwOh60qWwx
7DOUvTqsDvrq/dE8ffW/PWwRCL3YmtlMyfxpAUih8AM/wLP033RA1IpTc25Ez5kBG4blUNBIrpC7
7EVMlh5UuysAQO4V7rvlBloo1nKXHiirVqsytCRI4VItwyJS/YGlrUhoHE3JEiC53rjGdL2fm9eJ
Wg1II/uEKw4lP6ipqFpBwfKjr942vu9bg/m/WMjCtXpvo5xyH0B9IzVSIMddcgT1OLscvji4cfZU
B7IkWDkUP3FGLKBC# */
/* $$$!!Warning: Deleting or modifying the preceding information is prohibited.$$$ */
/*
 * ReserveState.cpp
 *
 *  Created on: Mar 3, 2020
 *      Author: h00425264
 */

#include "TReserveState.h"

#include "TCrossStation.h"
#include "TCsConfig.h"
#include "TRingConfig.h"
//=======================================================================================================================
namespace totem_v2_chi_ring {
//=======================================================================================================================
TReserveState::TReserveState() {
    m_maxReserveSlots = 1;
    m_reservedSlots = 0;
    m_tagNum = 0;
    m_preGrantInput = 0;
    m_isHalfRing = false;

    m_inputPortPreviouseTaggedFlitDrop = 0;
    m_inputsTag.clear();           //resize(INPUT_NUM,false);
    m_inputSlotsReserved.clear();  //resize(INPUT_NUM, false);
}
//=======================================================================================================================
void TReserveState::setInputPortNum(uint32_t inportNum) {
    m_inputsTag.clear();
    m_inputsTag.resize(inportNum, false);
    m_inputSlotsReserved.clear();
    m_inputSlotsReserved.resize(inportNum, false);
    m_tagTime.resize(inportNum, 0);
}
//=======================================================================================================================
void TReserveState::setMaxReserveSlots(uint32_t num) { m_maxReserveSlots = num; }
//=======================================================================================================================
uint32_t TReserveState::getReservedSlots() { return m_reservedSlots; }
//=======================================================================================================================
bool TReserveState::tryToTag(uint32_t inputId, uint64_t cTime) {
    if (m_isHalfRing) {
        if (m_inputPortPreviouseTaggedFlitDrop != inputId) {
            return false;
        }
        inputId = 0;  //half ring only have "one" input port
    }

    if (m_inputsTag.at(inputId)) {
        // uint32_t timeout = m_top->m_pCsConfig->m_pBelongRingConfig->m_oneCycleLatency + 3;

        // if(m_tagTime.at(inputId) + timeout < cTime)     //time out due to the tag flit has gone another way to dest
        // {
        //     clearReserveBit(inputId);    //clear the reserved bit
        //     //possible performance loss due to that this flit might be able to get in but rejected here
        // }
        return false;
    } else {
        m_tagNum++;
        m_inputsTag.at(inputId) = true;
        m_tagTime.at(inputId) = cTime;
        ++m_etagIssuedCnt;
        return true;
    }
}
//=======================================================================================================================
bool TReserveState::checkSlotReserved(uint32_t inputId, uint64_t cTime) {
    if (m_isHalfRing) {
        inputId = 0;
    }
    m_tagTime.at(inputId) = cTime;  //update tag time
    return m_inputSlotsReserved.at(inputId);
}
//=======================================================================================================================
bool TReserveState::grantReserveSlot(uint64_t cTime) {
    if (m_reservedSlots < m_tagNum && m_reservedSlots < m_maxReserveSlots) {
        uint32_t size = m_inputsTag.size();
        uint32_t inputId = m_preGrantInput;

        for (uint32_t i = 0; i < size; i++) {
            inputId = (inputId + 1) % size;

            uint32_t reservCycle = m_tagTime.at(inputId) + m_top->m_pCsConfig->m_pBelongRingConfig->m_oneCycleLatency - cTime;
            if (m_inputsTag.at(inputId) && !m_inputSlotsReserved.at(inputId) && (reservCycle <= m_top->m_pCsConfig->m_pBelongRingConfig->m_etagReserveCycle)) {
                m_inputSlotsReserved.at(inputId) = true;
                m_reservedSlots++;
                m_preGrantInput = inputId;
                return true;
            }
        }
    }
    return false;
}
//=======================================================================================================================
bool TReserveState::clearReserveBit(uint32_t inputId) {
    m_inputPortPreviouseTaggedFlitDrop = inputId;

    if (m_isHalfRing) {
        inputId = 0;
    }

    m_tagNum--;
    assert(m_inputsTag.at(inputId));
    m_inputsTag.at(inputId) = false;

    if (m_inputSlotsReserved.at(inputId)) {
        m_inputSlotsReserved.at(inputId) = false;
        m_reservedSlots--;
    }

    return true;
}
//=======================================================================================================================
totem_v2_chi_ring::TReserveState::~TReserveState() {}
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================

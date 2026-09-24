/*
 * ReserveState.h
 *
 *  Created on: Mar 3, 2020
 *      Author: h00425264
 */
//=======================================================================================================================
#ifndef RING_1951_INCLUDE_RESERVESTATE_H_
#define RING_1951_INCLUDE_RESERVESTATE_H_
//=======================================================================================================================
#include <vector>

#include "stdint.h"
//=======================================================================================================================
using namespace std;
//=======================================================================================================================
namespace totem_v2_chi_ring {
//=======================================================================================================================
class TCrossStation;
//=======================================================================================================================
class TReserveState {
   public:
    uint32_t m_maxReserveSlots;
    uint32_t m_reservedSlots;           //how many slots have been reserved
    vector<bool> m_inputsTag;           //whether left or right or local input port has reserved
    vector<bool> m_inputSlotsReserved;  //whether an input port successfully gets a free slot
    vector<uint64_t> m_tagTime;
    uint32_t m_tagNum;         //number of inputs have reserved
    uint64_t m_etagIssuedCnt = 0;
    uint32_t m_preGrantInput;  //record the previous input port who has reserved this port for this slot
    bool m_isHalfRing;
    TCrossStation *m_top = nullptr;
    uint32_t m_inputPortPreviouseTaggedFlitDrop;  //used for Half Ring, only the port receive tagged flit can tag new flit

   public:
    TReserveState();
    virtual ~TReserveState();

    void setInputPortNum(uint32_t inportNum);
    void setMaxReserveSlots(uint32_t num);
    uint32_t getReservedSlots();
    bool tryToTag(uint32_t inputId, uint64_t cTime);
    bool checkSlotReserved(uint32_t inputId, uint64_t cTime);
    bool grantReserveSlot(uint64_t cTime);
    bool clearReserveBit(uint32_t inputId);
};
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================
#endif /* RING_1951_INCLUDE_RESERVESTATE_H_ */
//=======================================================================================================================

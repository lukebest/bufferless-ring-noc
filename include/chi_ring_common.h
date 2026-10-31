// ============================================================================
// CHI Ring common definition
//author: w319054
//Date: 20150617
// ============================================================================

#ifndef _CHI_RING_COMMON_H_
#define _CHI_RING_COMMON_H_

#include <bitset>
#include <cstdint>
#include <string>
#include <unordered_map>

#include "chi_common.h"
#include "common.h"
#include "signal.h"
#include "systemc.h"

#if SOCD_PLATFORM

#else
#include "CHIPort.h"
using namespace chi_interface;
#endif

using namespace std;
namespace totem_v2_chi_ring {
// ============================================================================
// Enum structure definitions
// ============================================================================
enum topology_t { HalfRing, FullRing, Topology_num };

const string CHANNEL_INDEX_NAME[] = {"Req", "Rsp", "Snp", "Dat", "ERROR"};

inline string get_chnl_name(uint32_t channel, uint32_t sub_channel) { return CHANNEL_INDEX_NAME[channel] + to_string(sub_channel); }

inline string get_chnl_name(uint32_t channel) { return CHANNEL_INDEX_NAME[channel]; }

enum port_name { LEFT_PORT = 0, RIGHT_PORT, UP_PORT, DOWN_PORT, SIDE_PORT, RR_PORT, TOTAL_PORT_NUM };

enum RingDist { TgtThisRing = 0, Change_1_Ring, Change_2_Ring, Change_3_Ring, Change_4_Ring, Ring_Dist_Num };

inline bool isLocalPort(uint32_t port_id) { return (port_id == UP_PORT) || (port_id == DOWN_PORT); }

inline std::string deviceTypeToString(chi_interface::ENocDeviceType type) {
    switch (type) {
        case chi_interface::NORMAL:    return "NORMAL";
        case chi_interface::PA:        return "PA";
        case chi_interface::SLLC_D2D:  return "SLLC_D2D";
        case chi_interface::SLLC_D2U:  return "SLLC_D2U";
        case chi_interface::RBRG:      return "RBRG";
        case chi_interface::CPU:       return "CPU";
        case chi_interface::L3T:       return "L3T";
        case chi_interface::T_3DIO:    return "3DIO";
        case chi_interface::AIC:       return "AIC";
        case chi_interface::COC:       return "COC";
        case chi_interface::HA:        return "HA";
        case chi_interface::STARS:     return "STARS";
        case chi_interface::SDMAM:     return "SDMAM";
        case chi_interface::UB:        return "UB";
        case chi_interface::TATP:      return "TATP";
        case chi_interface::CCU:       return "CCU";
        case chi_interface::PCIE:      return "PCIE";
        default:                       return "Unknown";
    }
}

enum HighwayDirection { CC_DIRECTION = 0, CW_DIRECTION, HIGHWAY_DIRECTION_NUM };

enum LocalDirection { UP_DIRECTION = 0, DOWN_DIRECTION, LOCAL_DIRECTION_NUM };

enum DirectLink { ALLOW_DIRECT = 0, NOT_ALLOW_DIRECT };

enum InSatusInfo {
    NOT_INJECT = 0,
    CC_IN_SUCC,
    CW_IN_SUCC,
    CC_IN_FAIL,
    CW_IN_FAIL,
    BI_IN_FAIL,
    IN_INFO_NUM,
};

const string DIRECTION_NAME[] = {"Left", "Right", "Up", "Down", "Side", "Invalid"};

#if SOCD_PLATFORM
// =============================================================================
// skyros link active state
// =============================================================================
enum CHI_LINK_ACTIVE_STATE { CHI_LA_STOP, CHI_LA_ACTIVATE, CHI_LA_RUN, CHI_LA_DEACTIVATE };
typedef enum CHI_LINK_ACTIVE_STATE CHI_LINK_ACTIVE_STATE;
#else
enum ChiRingERR {
    CHI_RING_NO_ERR,   // no error exist
    CHI_RING_SLV_ERR,  // slave error, internal error
    CHI_RING_DEC_ERR   // decode error
};

// ----------------------------------------------------------------------------
// ring direction
// ----------------------------------------------------------------------------

enum ChiRingDirection {
    CHI_RING_DIRECTION_LEFT = 0,  // ring left direction
    CHI_RING_DIRECTION_RIGHT,     // ring right direction

    CHI_RING_DIRECTION_NUM  // ring direction number
};

enum ChiRingOddEven {
    CHI_RING_EVEN = 0,
    CHI_RING_ODD,

    CHI_RING_ODDEVEN_NUM
};

#endif
// ============================================================================
// data structure : ChiRingChiFlitXXX
//
// ============================================================================

typedef CHIReqInfo ChiReqFlit;  //CHIReqInfo
typedef CHIRspInfo ChiRspFlit;
typedef CHISnpInfo ChiSnpFlit;
typedef CHIDatInfo ChiDatFlit;

typedef ChiReqFlit ChiRingChiFlitREQ;
typedef ChiRspFlit ChiRingChiFlitRSP;
typedef ChiSnpFlit ChiRingChiFlitSNP;
typedef ChiDatFlit ChiRingChiFlitDAT;

// ============================================================================
// data structure : PortID_t
// Facility for Routing
// ============================================================================
class PortID_t {
   public:
    uint32_t DieID;
    uint32_t StationID;
    uint32_t PortID;
    uint32_t local_outport_offset;
    bool is_SLLC_bypass;

    PortID_t(uint32_t _StationID, uint32_t _PortID, uint32_t _DieID = 0) {
        StationID = _StationID;
        PortID = _PortID;
        DieID = _DieID;
        local_outport_offset = 0xff;
        is_SLLC_bypass = false;
    }

    PortID_t(void) {
        DieID = 0xff;
        StationID = 0xff;
        PortID = 0xff;
        local_outport_offset = 0xff;
        is_SLLC_bypass = false;
    }

    PortID_t(const PortID_t &other) {
        DieID = other.DieID;
        StationID = other.StationID;
        PortID = other.PortID;
        local_outport_offset = other.local_outport_offset;
        is_SLLC_bypass = other.is_SLLC_bypass;
    }

    PortID_t &operator=(const PortID_t &other) {
        DieID = other.DieID;
        StationID = other.StationID;
        PortID = other.PortID;
        local_outport_offset = other.local_outport_offset;
        is_SLLC_bypass = other.is_SLLC_bypass;
        return *this;
    }
};

inline std::ostream &operator<<(std::ostream &out, const PortID_t &port) {
    out << std::hex << std::showbase << "<StationID:" << setw(4) << port.StationID << ", portID:" << setw(4) << port.PortID << ", direction:" << setw(7);

    if (port.local_outport_offset < 5) {
        out << DIRECTION_NAME[port.local_outport_offset];
    } else {
        out << port.local_outport_offset;
    }

    out << std::dec << std::noshowbase << ">";

    return out;
}
// ============================================================================
class PRBS11 {
   private:
    uint16_t shift_register;  // 使用16位寄存器，虽然只需要11位

   public:
    // 构造函数，设置初始种子（不能全为0）
    explicit PRBS11(uint16_t seed = 0x7FF) : shift_register(seed) {
        if (seed == 0) {
            shift_register = 0x7FF;  // 默认种子，确保不全为0
            std::cerr << "Warning: Seed cannot be all zeros. Using default seed 0x7FF.\n";
        }
    }

    // 生成下一个PRBS11位
    bool next_bit() {
        bool output = (shift_register >> 10) & 1;                              // 最高位作为输出
        bool feedback = ((shift_register >> 10) ^ (shift_register >> 8)) & 1;  // 抽头位：11和9
        shift_register = (shift_register << 1) | feedback;
        shift_register &= 0x7FF;  // 保持11位

        return output;
    }

    // 生成一个8位随机字节
    uint8_t next_byte() {
        uint8_t byte = 0;
        for (int i = 0; i < 8; ++i) {
            byte = (byte << 1) | next_bit();
        }
        return byte;
    }

    // 重置PRBS生成器
    void reset(uint16_t seed = 0x7FF) {
        if (seed == 0) {
            seed = 0x7FF;
            std::cerr << "Warning: Seed cannot be all zeros. Using default seed 0x7FF.\n";
        }
        shift_register = seed;
    }
};
// ============================================================================
// data structure : NetworkFlit
// The network flit definition. The flit could be req, rsp, snp or data.
// ============================================================================
class NetworkFlit {
   public:
    //a flit in the ring can be invalid, but it still need be transferred along the ring
    //For example, a tagged flit can use this flit to identify whether it is empty and can be used by sender-tagger
    uint64_t flitID;  //unique in the whole network
    tick inject_time;
    uint32_t looped_times;

    tick injectTimeFromDevice = 0;

    bool interRingReserved = false;
    uint32_t interRingReservedForCSID;
    uint32_t interRingReservedForDirection;

    bool virtualChannelReserved = false;
    uint32_t virtualChannelReservedForCSID;
    uint32_t virtualChannelReservedForInputID;

    bool changeRingReserved = false;
    bool changeRingReservedJustForRing = false;
    bool changeRingReservedJustForMe = false;
    std::vector<std::vector<bool>> changeRingCanUseFlagList;
    uint32_t changeRingReservedForCSID;
    uint32_t changeRingReservedForRingId;

    bool is_sta_leaf_tagged;
    bool is_dyn_leaf_tagged;

    bool valid;
    //when ready_time <=CURRENT_TME, the flit is really available at that location;
    //On the other hand, if ready_time > CURRENT_TME, the flit is in fact on the way
    tick ready_time;

    // PortID_t destID;  // destination ID
    TNoCRouterInf m_nocRouterInfo;

    uint64_t m_tgtCs;
    uint64_t m_tgtAllCs;  //maybe there are some cs with high priority,and other equivalent cs can send afer tring.
    uint64_t m_tgtport;
    uint32_t outport_id;  //the temporary  output_id in a cross-station

    bool dest_port_tagged;    //mark whether this flit is tagged at destination due to buffer full at dest
    PortID_t tagger_dest_ID;  //record which node has been tagged at output port
    bool sender_tagged;       //mark whether this flit is tagged by a src port who is trying to send flit out
    bool m_canCancel;
    PortID_t tagger_sender_ID;          //record who is trying to send flit out but fails and thus tag this passing flit
    uint32_t sender_tagger_OutputPort;  // Mark which direction can use/remove this tag,used in
    bool sent_tag;                      //This flit could be in a local buffer, this bit marks whether this waiting flit has already tagged passing flit
    tick checked_time;                  //the last time this flit is checked at the local buffer
    uint32_t eject_failed_times;
    // Set from CHI flit_cbusy_src==7 by the 3ddram harness. Ignored unless innerSwitchEn.
    uint32_t m_turnResvId = 0;
    // CMA+space route choice, from CHI flit_cbusy (0..4). Ignored unless routeHintEn.
    uint32_t m_routeHint = 0;
    bool can_uturn;  // mark true when egress failed, mark false when u-turn is done
    uint32_t uturn_times;
    bool data_combine_delay_added;  //add extra delay for combining data, RTL requirement
    EChannelType Channel_type;
    ChiRingChiFlitREQ *Reqflit;
    ChiRingChiFlitRSP *Rspflit;
    ChiRingChiFlitSNP *Snpflit;
    ChiRingChiFlitDAT *Datflit;
    //ChiRingChiFlitDAT*    Datflit2; //It is possible that two data flits are combined into single network flit

    bool send_SLLC_stop_signal;  //SLLC related

    bool m_isMultiCast;
    uint32_t m_multiCastGrpNum;
    std::vector<std::vector<uint32_t>> *m_pCoreMultiTgt;
    std::vector<std::vector<uint32_t>> *m_pCoreMultiTxnId;
    std::vector<std::vector<TSmmuTimeStamp *>> *m_pCoreMultiTimestamp;
    uint32_t m_eBlockCycle;
    uint32_t m_eFailedTotalCnt = 0;

    bool m_isDmtBroadCast;
    uint32_t m_otherTgtId;
    uint32_t m_otherTxnId;
    uint32_t m_otherTgtIdOnThisDie;  //if this tgt is a tgt on other die, we need know which SLLC/PA port to reach on current die

    void reset() {
        flitID = uint64_t(-1);
        valid = true;
        interRingReserved = false;
        interRingReservedForCSID = 1000;  //illegal one
        interRingReservedForDirection = 0;
        looped_times = 0;
        inject_time = 0;
        ready_time = 0;
        outport_id = -1;
        Reqflit = NULL;
        Rspflit = NULL;
        Snpflit = NULL;
        Datflit = NULL;
        //  Datflit2 = NULL;

        dest_port_tagged = false;
        sender_tagged = false;
        sender_tagger_OutputPort = 1000;  //illegal one
        sent_tag = false;
        m_canCancel = true;
        checked_time = 0;
        data_combine_delay_added = false;
        eject_failed_times = 0;
        m_turnResvId = 0;
        m_routeHint = 0;
        can_uturn = false;
        uturn_times = 0;
        send_SLLC_stop_signal = false;

        virtualChannelReserved = false;
        virtualChannelReservedForCSID = 1000;  //illegal one
        virtualChannelReservedForInputID = 0;

        changeRingReserved = false;
        changeRingReservedJustForMe = false;
        changeRingReservedJustForRing = false;
        changeRingReservedForCSID = 1000;  //illegal one

        is_sta_leaf_tagged = false;
        is_dyn_leaf_tagged = false;

        changeRingCanUseFlagList.resize(chi_interface::DEVICE_TYPE_NUM);
        for (uint32_t i = 0; i < chi_interface::DEVICE_TYPE_NUM; i++) {
            changeRingCanUseFlagList.at(i).resize(chi_interface::InfoNum, false);
        }

        m_tgtCs = 0x0;
        m_tgtAllCs = 0x0;
        m_tgtport = 0x0;

        m_isMultiCast = false;
        m_multiCastGrpNum = 0;

        m_pCoreMultiTgt = nullptr;
        m_pCoreMultiTxnId = nullptr;
        m_pCoreMultiTimestamp = nullptr;

        m_isDmtBroadCast = false;
        m_otherTgtId = uint32_t(-1);
        m_otherTxnId = uint32_t(-1);
    }

    uint32_t get_srcid() {
        uint32_t srcid;
        switch (Channel_type) {
            case Req_CHANNEL:
                srcid = Reqflit->flit_srcid;
                break;
            case Rsp_CHANNEL:
                srcid = Rspflit->flit_srcid;
                break;
            case Snp_CHANNEL:
                srcid = Snpflit->flit_srcid;
                break;
            case Dat_CHANNEL:
                srcid = Datflit->flit_srcid;
                break;
            default:
                srcid = 0x0;
                break;
        }
        return srcid;
    }

    uint32_t get_tgtid() {
        uint32_t tgtid;
        switch (Channel_type) {
            case Req_CHANNEL:
                tgtid = Reqflit->flit_tgtid;
                break;
            case Rsp_CHANNEL:
                tgtid = Rspflit->flit_tgtid;
                break;
            case Snp_CHANNEL:
                tgtid = Snpflit->flit_tgtid;
                break;
            case Dat_CHANNEL:
                tgtid = Datflit->flit_tgtid;
                break;
            default:
                tgtid = 0x0;
                break;
        }
        return tgtid;
    }

    NetworkFlit() { reset(); }

    NetworkFlit(ChiRingChiFlitREQ *_Req) {
        reset();
        Channel_type = Req_CHANNEL;
        Reqflit = _Req;
        m_nocRouterInfo = _Req->flit_router;
        m_turnResvId = (_Req->flit_cbusy_src == 7) ? 1 : 0;
        m_routeHint = _Req->flit_cbusy;
    }
    NetworkFlit(ChiRingChiFlitRSP *_Rsp) {
        reset();
        Channel_type = Rsp_CHANNEL;
        Rspflit = _Rsp;
        m_nocRouterInfo = _Rsp->flit_router;
        m_turnResvId = (_Rsp->flit_cbusy_src == 7) ? 1 : 0;
        m_routeHint = _Rsp->flit_cbusy;
    }
    NetworkFlit(ChiRingChiFlitSNP *_Snp) {
        reset();
        Channel_type = Snp_CHANNEL;
        Snpflit = _Snp;
        m_nocRouterInfo = _Snp->flit_router;
        m_turnResvId = (_Snp->flit_cbusy_src == 7) ? 1 : 0;
        m_routeHint = _Snp->flit_cbusy;
    }
    NetworkFlit(ChiRingChiFlitDAT *_Dat) {
        reset();
        Channel_type = Dat_CHANNEL;
        Datflit = _Dat;
        m_nocRouterInfo = _Dat->flit_router;
        m_turnResvId = (_Dat->flit_cbusy_src == 7) ? 1 : 0;
        m_routeHint = _Dat->flit_cbusy;
    }
};

inline std::ostream &operator<<(std::ostream &out, const NetworkFlit &nf) {
    out << "<"
        << " ID=" << nf.flitID << " ," << CHANNEL_INDEX_NAME[nf.Channel_type] << ", ready@:" << setw(6) << nf.ready_time << ", checked_time:" << setw(6) << nf.checked_time
        << ", outPort:" << nf.outport_id << ", tgtCs:" << bitset<65>(nf.m_tgtCs) << ", tgtAllCs:" << bitset<65>(nf.m_tgtAllCs) << ", tgtPort:" << bitset<65>(nf.m_tgtport)
        << ", m_isMultiCast:" << nf.m_isMultiCast;
    if (nf.m_isMultiCast) {
        out << ", <Id, txnid>: ";
        for (unsigned i = 0; i < nf.m_multiCastGrpNum; i++) {
            for (unsigned j = 0; j < nf.m_pCoreMultiTgt->at(i).size(); j++) {
                out << " <" << nf.m_pCoreMultiTgt->at(i).at(j) << " ," << nf.m_pCoreMultiTxnId->at(i).at(j) << "> ";
            }
        }
    }

    out << ", m_isDmtBroadCast:" << nf.m_isDmtBroadCast << ", <tgtId, txnid>: 0x" << hex << nf.m_otherTgtId << ", " << dec << nf.m_otherTxnId << ", NocRouterInfor:";

    if (nf.valid) {
        out << nf.m_nocRouterInfo;
    } else {
        out << " invalid";
    }
    out << ", payload flit:";

    if (nf.valid) {
        switch (nf.Channel_type) {
            case Req_CHANNEL:
                out << *(nf.Reqflit);
                break;

            case Rsp_CHANNEL:
                out << *(nf.Rspflit);
                break;

            case Snp_CHANNEL:
                out << *(nf.Snpflit);
                break;

            case Dat_CHANNEL:
                out << *(nf.Datflit);
                break;

            default:
                out << "ERROR: invalid flit!";
        }

    } else {
        out << " invalid, src-tagged empty flit.";
    }

    if (nf.sender_tagged)  //mark whether this flit is tagged by a src port who is trying to send flit out
    {
        out << " sender tagged, sender:" << nf.tagger_sender_ID << " , direction:" << nf.sender_tagger_OutputPort << " , canCancel:" << nf.m_canCancel;
    }

    if (nf.interRingReserved) {
        out << " inter Ring reserved for Node:" << nf.interRingReservedForCSID << ",direction:" << nf.interRingReservedForDirection;
    }

    if (nf.virtualChannelReserved) {
        out << " slot reserved for Node:" << nf.virtualChannelReservedForCSID << ",localPort:" << nf.virtualChannelReservedForInputID;
    }

    if (nf.changeRingReserved) {
        if (nf.changeRingReservedJustForMe) {
            out << " slot just for csId : " << nf.changeRingReservedForCSID << " ,";
        }
        if (nf.changeRingReservedForRingId) {
            out << " slot just for RingId : " << nf.changeRingReservedForRingId << " ,";
        }
        out << " slot reserved for deviceName:";
        out << " [NORMAL, PA, SLLC_D2D, SLLC_D2U, RBRG, CPU],[ThisDie, OtherDie, OtherChip, OtherChipByPa] :";
        for (uint32_t i = 0; i < chi_interface::DEVICE_TYPE_NUM; i++) {
            out << " <";
            for (uint32_t j = 0; j < chi_interface::InfoNum; j++) {
                out << " " << nf.changeRingCanUseFlagList[i][j] << ",";
            }
            out << " >";
        }
        out << " .";
    }

    if (nf.eject_failed_times) {
        out << " Has failed to eject: " << nf.eject_failed_times << " times.";
    }
    if (nf.dest_port_tagged) {
        out << " Has tagged the dest.";
    }
    if (nf.sent_tag) {
        out << " itag other file.";
    }
    if (nf.uturn_times) {
        out << "Has U-turned " << nf.uturn_times << " times.";
        ;
    }

    out << std::dec << std::noshowbase << ">";

    return out;
}

inline void delete_network_flit(NetworkFlit *&NI) {
    assert(NI->Reqflit == nullptr && NI->Rspflit == nullptr && NI->Snpflit == nullptr && NI->Datflit == nullptr);
    delete NI;
    NI = nullptr;
}
inline void delete_req_flit(ChiRingChiFlitREQ *&chi_flit) {
    assert(chi_flit);
    delete chi_flit;
    chi_flit = nullptr;
}
inline void delete_rsp_flit(ChiRingChiFlitRSP *&chi_flit) {
    assert(chi_flit);
    delete chi_flit;
    chi_flit = nullptr;
}
inline void delete_snp_flit(ChiRingChiFlitSNP *&chi_flit) {
    assert(chi_flit);
    delete chi_flit;
    chi_flit = nullptr;
}
inline void delete_dat_flit(ChiRingChiFlitDAT *&chi_flit) {
    assert(chi_flit);
    delete chi_flit;
    chi_flit = nullptr;
}

inline void delete_chi_flits_in_network_flit(NetworkFlit *&NI) {
    if (NI->Reqflit) {
        delete_req_flit(NI->Reqflit);
    }
    if (NI->Rspflit) {
        delete_rsp_flit(NI->Rspflit);
    }
    if (NI->Snpflit) {
        delete_snp_flit(NI->Snpflit);
    }
    if (NI->Datflit) {
        delete_dat_flit(NI->Datflit);
    }
}

// ============================================================================
// data structure : credit_type
// The credit signal definition.
// ============================================================================
class credit_type {
   public:
    uint8_t credits;
    //when ready_time <=CURRENT_TME, the credit is really available at that location;
    //On the other hand, if ready_time > CURRENT_TME, the credit is in fact on the way
    tick ready_time;
    credit_type() {
        credits = 1;
        ready_time = 0;
    }
    credit_type(const credit_type &other) {
        credits = other.credits;
        ready_time = other.ready_time;
    }
    credit_type &operator=(const credit_type &other) {
        credits = other.credits;
        ready_time = other.ready_time;
        return *this;
    }
    bool operator==(const credit_type &other) { return (credits == other.credits) && (ready_time == other.ready_time); }
};

// ============================================================================
// data structure : NetworkFlowCtrl
// The network flowctrl flit definition. The flit could be req, rsp, snp or data.
// ============================================================================
class NetworkFlowCtrl
{
public:
    uint32_t    m_csId;
    uint32_t    m_localPort;
    uint32_t    m_fcValue;
    uint32_t    m_fcSpreadCnt;
    tick        ready_time;
    void reset()
    {
        m_csId = 0;
        m_localPort = 0;
        m_fcValue = 0;
        m_fcSpreadCnt = 0;
        ready_time = 0;
    }
    NetworkFlowCtrl(void)
    {
        reset();
    }
};
inline std::ostream &operator<<(std::ostream &out, const NetworkFlowCtrl &nf)
{
    out << "<" << " csId = " << nf.m_csId << " ,"
        << ", m_fcValue: "  << nf.m_fcValue
        << ", m_fcSpreadCnt: "  << nf.m_fcSpreadCnt
        << ", ready_time: "  << nf.ready_time
        << std::dec << std::noshowbase << ">";
    
    return out;
}
class FlowCtrl
{
public:
    uint32_t m_blockId;
    tick     ready_time;
    std::vector<uint32_t>  blockCtrl;
    void reset()
    {
        ready_time = 0;
        m_blockId  = 0;
        blockCtrl.clear();
        blockCtrl.resize(128, 0);
        return;
    }
    FlowCtrl(void)
    {
        reset();
    }
};

}  // namespace totem_v2_chi_ring

#endif

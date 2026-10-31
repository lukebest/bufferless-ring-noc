/*
 * @Author: h00425264
 * @Date: 2021-03-22 15:31:39
 * @Description:
 */
//=======================================================================================================================
/*
 * TPortConfig.h
 *
 *  Author	  : h00425264
 *  Created on: May 4, 2020
 */
//=======================================================================================================================
#ifndef __PORT_CONFIG_H_
#define __PORT_CONFIG_H_
//=======================================================================================================================
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <deque>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <queue>
#include <set>
#include <sstream>
#include <string>
#include <vector>
//=======================================================================================================================
#include "chi_ring_common.h"
#include <toml.hpp>
//=======================================================================================================================
namespace totem_v2_chi_ring {
//=======================================================================================================================
// One weight-list entry, parsed from TOML [[common.wrrD2uWeight]] tables.
// TBridge matches its own port's ring id list and raw port id against these
// entries (OR logic: ring match OR port match). First match wins; empty result
// => equal weight. Empty ringIds/portIds = wildcard (match any).
struct WrrD2uWeight {
    std::vector<uint32_t> m_ringIds;   // empty = wildcard (match any ring)
    std::vector<uint32_t> m_portIds;   // empty = wildcard (match any port), raw port id
    std::vector<uint32_t> m_weights;
};
//=======================================================================================================================
// One ratio-routing entry, parsed from TOML [[channel.ratioRouting]] tables.
// A field absent from the TOML entry acts as a wildcard (matches any flit id),
// represented by the UINT32_MAX sentinel (an illegal masked port id). A masked
// port id can never equal UINT32_MAX because m_portIdBits < 32, so the sentinel
// is a safe "unset" marker. ratioOptimal/ratioReverse are WRR weights:
// ratioOptimal weights route to the shortest (optimal) direction, ratioReverse
// weights route to the opposite.
struct RatioRoutingEntry {
    uint32_t m_srcid = UINT32_MAX; // UINT32_MAX = srcid field absent (wildcard), else masked raw port id
    uint32_t m_tgtid = UINT32_MAX; // UINT32_MAX = tgtid field absent (wildcard), else masked raw port id
    uint32_t m_ratioOptimal = 0;   // WRR weight -> optimal (shortest) direction
    uint32_t m_ratioReverse = 0;   // WRR weight -> opposite direction
};
//=======================================================================================================================
class TPortConfig {
   public:
    chi_interface::TSocCfg* m_pSocCfg;
    std::string m_channel;

    // D2U WRR weights, matched by source ring id and/or port id.
    // Empty vector = no [[common.wrrD2uWeight]] table in this channel section => equal weight fallback.
    std::vector<WrrD2uWeight> m_wrrD2uWeights;
    // Ratio-routing entries from [[channel.ratioRouting]] tables.
    // A per-channel section completely replaces any values inherited from [common].
    std::vector<RatioRoutingEntry> m_ratioRoutingEntries;
    // inout begin
    // common
    bool m_canInsertAfterRemove;
    bool m_directConnect;
    // input
    bool m_shareBufferEn;
    bool m_singleSplitEn;
    bool m_doubleSplitEn;
    bool m_inputheadBypass;
    uint32_t m_shareBufferDepth;
    uint32_t m_splitBufferDepth;
    uint32_t m_maxSplitNum;
    uint32_t m_inLatency;
    uint32_t m_crdReadyTime;
    bool m_broadcastSplitEn;
    // output
    uint32_t m_outBufDepth;
    uint32_t m_outLatency;
    uint32_t m_NI2DeviceBufSize = 1;
    // Bridge <-> device flits per cycle per channel (gated; 1 keeps the single-flit link).
    uint32_t m_endpointRecvPerCycle = 1;
    uint32_t m_endpointSendPerCycle = 1;
    // inout end

    // i-tag begin
    uint32_t m_tagTriggerThreshold;
    // 0 fixed (legacy), 1 age, 2 deficit. Default keeps the legacy threshold.
    uint32_t m_itagPolicy = 0;
    uint32_t m_itagMaxTags = 1;
    uint32_t m_itagAgeBoost = 4;
    uint32_t m_itagWindow = 64;
    uint32_t m_itagThrMin = 1;
    // Cycle-level i-tag. Default false keeps the ideal double-ratio path.
    bool m_itagUarch = false;
    // i-tag end

    // routing begin
    bool m_adaptRouteFlag;
    double m_adaptThreshold;
    double m_adaptBridgeThreshold;

    bool m_dualRingRouteFlag;
    uint32_t m_dualRingLowCrd;
    uint32_t m_dualRingHighCrd;
    bool m_dualRingRRFlag;
    // CMA+space: let the CHI flit pick a route. Off by default, legacy behavior unchanged.
    bool m_routeHintEn = false;

    bool m_busyDirectionEn;
    uint32_t m_busyDirection;
    uint32_t m_busyDirectionTh;

    bool m_ha_special_routing;
    bool m_sllc_special_routing;

    bool m_ubDynRouting;
    uint32_t m_ubDynRoutingWinSize;
    uint32_t m_ubDynRoutingFailTh;

    bool m_inputHighwayRedirectEn;

    bool m_splitBufMixEn;
    uint32_t m_splitBufMixCrdTh;
    uint32_t m_splitBufMixOccuTh;
    // routing end

    // swap begin
    // level-1 swap
    bool m_l1SwapEn;
    uint32_t m_l1SwapDirection;
    // condition 1
    bool m_l1SwapEnterByIngress;
    bool m_l1SwapExitByIngress;
    uint32_t m_l1SwapIngressTh;
    // condition 2
    bool m_l1SwapEnterByOutBuffer;
    uint32_t m_l1SwapOutBufferThHigh;
    uint32_t m_l1SwapOutBufferThLow;
    // condition 3
    bool m_l1SwapExitByInBuffer;
    uint32_t m_l1SwapInBufferTh;
    // level-2 swap
    bool m_l2SwapEn;
    bool m_l2SwapEnterByIngress;
    bool m_l2SwapEnterByEgress;
    uint32_t m_l2SwapInOutTh;
    uint32_t m_l2SwapDuration;
    // swap end

    // cbusy begin
    bool m_ejectCbusyEn = false;
    uint64_t m_ejectCbusyWindowSize = 64;
    bool m_bufCbusyEn = false;
    float m_bufCbusyThd1 = 1;
    float m_bufCbusyThd2 = 1;
    float m_bufCbusyThd3 = 1;
    // cbusy end

    // InnerSwitch (gated; default off reproduces the shared output FIFO)
    bool m_innerSwitchEn = false;
    uint32_t m_isPipeStages = 4;
    uint32_t m_isDirFifoDepth = 7;
    uint32_t m_isNormalDepth = 5;
    uint32_t m_isStarve = 8;
    bool m_isTurnResvEn = false;

   public:
    TPortConfig(std::string cfgFileName, std::string channel, chi_interface::TSocCfg* pSocCfg);
    virtual ~TPortConfig();
    void parseToml(const std::string& filePath, const std::string& channel, bool isMustExist);
    void applySection(const toml::value& section);
    void reset();
    void printfConfig();
    void setLatency(uint32_t inLatency, uint32_t outLatency);
    void validateConfig();

    // General-purpose TOML integer parser: accepts string ("0x.." hex / "123" dec)
    // or native TOML integer, returns uint32_t. Shared by all TOML array-table
    // configs that need hex/decimal id parsing (e.g. ratioRouting, and future
    // ha_special_routing config optimization).
    static uint32_t parseHexDecId(const toml::value& v);
};
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================
#endif /* RING_1951_INCLUDE_TPORTCONFIG_H_ */

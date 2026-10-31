/* $$$!!Warning: Huawei key information asset. No spread without permission.$$$ */
/* CODEMARK:RKeR1B8WMAfemkt1tTDGp4eOEddgxKn4NOPmdw0w+6Q3n1pxgDEX+kGBiRV20e1NKuLwOh60qWwx
7DOUvTqsDvrq/dE8ffW/PWwRCL3YmtlMyfxpAUih8AM/wLP033RA1IpTc25Ez5kBG4blUNBIrpC7
7EVMlh5UuysAQO4V7rvlBloo1nKXHiirVqsytCRI4VItwyJS/YGlrUhoHE3JErqUQW2rAvS8aLkg
77vZopnehewOBLSxVLCYjY4ECaT6XVasb2cZgm2mROvsnFuwC1Z8T5K27VUCT44/R1isMUXXBCta
ZbZS8HmhjU4jWJ/0# */
/* $$$!!Warning: Deleting or modifying the preceding information is prohibited.$$$ */
//=======================================================================================================================
/*
 * TPortConfig.cpp
 *
 *  Author	  : h00425264
 *  Created on: May 4, 2020
 */
//=======================================================================================================================
#include "TPortConfig.h"

#include <algorithm>
#include <cctype>
#include <string>
//=======================================================================================================================
namespace totem_v2_chi_ring {
//=======================================================================================================================
TPortConfig::TPortConfig(std::string cfgFileName, std::string channel, chi_interface::TSocCfg *pSocCfg) {
    m_pSocCfg = pSocCfg;
    m_channel = channel;
    std::transform(m_channel.begin(), m_channel.end(), m_channel.begin(),
                   [](unsigned char c) { return std::tolower(c); });
    reset();
    if (!cfgFileName.empty()) {
        parseToml(cfgFileName, m_channel, true);
    }
    validateConfig();
}
//=======================================================================================================================
TPortConfig::~TPortConfig() {}
//=======================================================================================================================
void TPortConfig::parseToml(const std::string& filePath, const std::string& channel, bool isMustExist) {
    toml::value data;
    try {
        data = toml::parse(filePath);
    } catch (const std::exception& e) {
        std::cerr << "port config parse error: " << e.what() << " file: " << filePath << std::endl;
        if (isMustExist) {
            assert(0);
        }
        return;
    }
    if (data.contains("common")) {
        applySection(data.at("common"));
    }
    if (data.contains(channel)) {
        applySection(data.at(channel));
    }
}
//=======================================================================================================================
void TPortConfig::validateConfig() {
    // L1 swap constraints (only when l1Swap is enabled)
    if (m_l1SwapEn) {
        assert(m_canInsertAfterRemove &&
               "l1SwapEn=true requires insertAfterRemoval=true (output-before-input ordering)");

        if (m_maxSplitNum == 2) {
            assert(m_l1SwapDirection == HIGHWAY_DIRECTION_NUM &&
                   "l1SwapEn=true with maxSplitNum==2 requires l1SwapDirection==2 (bidirectional swap)");
        }
        if (m_l1SwapDirection == HIGHWAY_DIRECTION_NUM) {
            assert(m_maxSplitNum == 2 &&
                   "l1SwapEn=true with l1SwapDirection==2 requires maxSplitNum==2 (bidirectional swap)");
        }
    }
}
//=======================================================================================================================
// General-purpose TOML hex/decimal integer parser (public static).
// Accepts: string with "0x"/"0X" prefix (hex), string without prefix (dec),
// or native TOML integer. Used by array-table configs needing id parsing.
//=======================================================================================================================
uint32_t TPortConfig::parseHexDecId(const toml::value& v) {
    if (v.is_string()) {
        std::string s = toml::get<std::string>(v);
        if (s.size() >= 2 && s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) {
            return static_cast<uint32_t>(std::stoul(s, nullptr, 16));
        }
        return static_cast<uint32_t>(std::stoul(s, nullptr, 10));
    } else if (v.is_integer()) {
        return static_cast<uint32_t>(toml::get<int64_t>(v));
    }
    assert(false && "parseHexDecId: value must be string or integer");
    return 0;
}
//=======================================================================================================================
void TPortConfig::applySection(const toml::value& sec) {
    // inout - common
    m_canInsertAfterRemove = toml::find_or<bool>(sec,     "insertAfterRemoval",    m_canInsertAfterRemove);
    m_directConnect        = toml::find_or<bool>(sec,     "directConnect",         m_directConnect);
    // inout - input
    m_shareBufferEn        = toml::find_or<bool>(sec,     "shareBufferEn",         m_shareBufferEn);
    m_singleSplitEn        = toml::find_or<bool>(sec,     "singleSplitEn",         m_singleSplitEn);
    m_doubleSplitEn        = toml::find_or<bool>(sec,     "doubleSplitEn",         m_doubleSplitEn);
    m_inputheadBypass      = toml::find_or<bool>(sec,     "inputheadBypass",       m_inputheadBypass);
    m_shareBufferDepth     = toml::find_or<uint32_t>(sec, "shareBufferDepth",      m_shareBufferDepth);
    m_splitBufferDepth     = toml::find_or<uint32_t>(sec, "splitBufferDepth",      m_splitBufferDepth);
    m_maxSplitNum          = toml::find_or<uint32_t>(sec, "maxSplitNum",           m_maxSplitNum);
    m_inLatency            = toml::find_or<uint32_t>(sec, "inLatency",             m_inLatency);
    m_crdReadyTime         = toml::find_or<uint32_t>(sec, "crdReadyTime",          m_crdReadyTime);
    m_broadcastSplitEn     = toml::find_or<bool>(sec,     "broadcastSplitEn",     m_broadcastSplitEn);
    // inout - output
    m_outBufDepth          = toml::find_or<uint32_t>(sec, "outputBufferDepth",    m_outBufDepth);
    m_outLatency           = toml::find_or<uint32_t>(sec, "outLatency",            m_outLatency);
    m_NI2DeviceBufSize     = toml::find_or<uint32_t>(sec, "ni2DeviceBufSize",      m_NI2DeviceBufSize);
    m_endpointRecvPerCycle = toml::find_or<uint32_t>(sec, "endpointRecvPerCycle",  m_endpointRecvPerCycle);
    m_endpointSendPerCycle = toml::find_or<uint32_t>(sec, "endpointSendPerCycle",  m_endpointSendPerCycle);
    // i-tag
    m_tagTriggerThreshold  = toml::find_or<uint32_t>(sec, "itagThreshold",         m_tagTriggerThreshold);
    m_itagPolicy           = toml::find_or<uint32_t>(sec, "itagPolicy",            m_itagPolicy);
    m_itagMaxTags          = toml::find_or<uint32_t>(sec, "itagMaxTags",           m_itagMaxTags);
    m_itagAgeBoost         = toml::find_or<uint32_t>(sec, "itagAgeBoost",          m_itagAgeBoost);
    m_itagWindow           = toml::find_or<uint32_t>(sec, "itagWindow",            m_itagWindow);
    m_itagThrMin           = toml::find_or<uint32_t>(sec, "itagThrMin",            m_itagThrMin);
    m_itagUarch            = toml::find_or<bool>(sec,     "itagUarch",             m_itagUarch);
    // routing
    m_adaptRouteFlag       = toml::find_or<bool>(sec,     "adaptRouteFlag",        m_adaptRouteFlag);
    m_adaptThreshold       = toml::find_or<double>(sec,   "adaptThreshold",        m_adaptThreshold);
    m_adaptBridgeThreshold = toml::find_or<double>(sec,   "adaptBridgeThreshold",  m_adaptBridgeThreshold);
    m_dualRingRouteFlag    = toml::find_or<bool>(sec,     "dualRingRouteFlag",     m_dualRingRouteFlag);
    m_dualRingLowCrd       = toml::find_or<uint32_t>(sec, "dualRingLowCrd",        m_dualRingLowCrd);
    m_dualRingHighCrd      = toml::find_or<uint32_t>(sec, "dualRingHighCrd",       m_dualRingHighCrd);
    m_dualRingRRFlag       = toml::find_or<bool>(sec,     "dualRingRRFlag",        m_dualRingRRFlag);
    m_routeHintEn          = toml::find_or<bool>(sec,     "routeHintEn",           m_routeHintEn);
    m_busyDirectionEn      = toml::find_or<bool>(sec,     "busyDirectionEn",       m_busyDirectionEn);
    m_busyDirection        = toml::find_or<uint32_t>(sec, "busyDirection",         m_busyDirection);
    m_busyDirectionTh      = toml::find_or<uint32_t>(sec, "busyDirectionTh",       m_busyDirectionTh);
    m_ha_special_routing   = toml::find_or<bool>(sec,     "ha_special_routing",    m_ha_special_routing);
    m_sllc_special_routing = toml::find_or<bool>(sec,     "sllc_special_routing",  m_sllc_special_routing);
    m_ubDynRouting         = toml::find_or<bool>(sec,     "ubDynRouting",          m_ubDynRouting);
    m_ubDynRoutingWinSize  = toml::find_or<uint32_t>(sec, "ubDynRoutingWinSize",   m_ubDynRoutingWinSize);
    m_ubDynRoutingFailTh   = toml::find_or<uint32_t>(sec, "ubDynRoutingFailTh",    m_ubDynRoutingFailTh);
    m_inputHighwayRedirectEn = toml::find_or<bool>(sec,   "inputHighwayRedirectEn", m_inputHighwayRedirectEn);
    m_splitBufMixEn        = toml::find_or<bool>(sec,     "splitBufMixEn",         m_splitBufMixEn);
    m_splitBufMixCrdTh     = toml::find_or<uint32_t>(sec, "splitBufMixCrdTh",      m_splitBufMixCrdTh);
    m_splitBufMixOccuTh    = toml::find_or<uint32_t>(sec, "splitBufMixOccuTh",     m_splitBufMixOccuTh);
    // swap - level 1
    m_l1SwapEn             = toml::find_or<bool>(sec,     "l1SwapEn",              m_l1SwapEn);
    m_l1SwapDirection      = toml::find_or<uint32_t>(sec, "l1SwapDirection",       m_l1SwapDirection);
    m_l1SwapEnterByIngress = toml::find_or<bool>(sec,     "l1SwapEnterByIngress",  m_l1SwapEnterByIngress);
    m_l1SwapExitByIngress  = toml::find_or<bool>(sec,     "l1SwapExitByIngress",   m_l1SwapExitByIngress);
    m_l1SwapIngressTh      = toml::find_or<uint32_t>(sec, "l1SwapIngressTh",       m_l1SwapIngressTh);
    m_l1SwapEnterByOutBuffer = toml::find_or<bool>(sec,   "l1SwapEnterByOutBuffer", m_l1SwapEnterByOutBuffer);
    m_l1SwapOutBufferThHigh = toml::find_or<uint32_t>(sec, "l1SwapOutBufferThHigh", m_l1SwapOutBufferThHigh);
    m_l1SwapOutBufferThLow = toml::find_or<uint32_t>(sec, "l1SwapOutBufferThLow",  m_l1SwapOutBufferThLow);
    m_l1SwapExitByInBuffer = toml::find_or<bool>(sec,     "l1SwapExitByInBuffer",  m_l1SwapExitByInBuffer);
    m_l1SwapInBufferTh     = toml::find_or<uint32_t>(sec, "l1SwapInBufferTh",      m_l1SwapInBufferTh);
    // swap - level 2
    m_l2SwapEn             = toml::find_or<bool>(sec,     "l2SwapEn",              m_l2SwapEn);
    m_l2SwapEnterByIngress = toml::find_or<bool>(sec,     "l2SwapEnterByIngress",  m_l2SwapEnterByIngress);
    m_l2SwapEnterByEgress  = toml::find_or<bool>(sec,     "l2SwapEnterByEgress",   m_l2SwapEnterByEgress);
    m_l2SwapInOutTh        = toml::find_or<uint32_t>(sec, "l2SwapInOutTh",         m_l2SwapInOutTh);
    m_l2SwapDuration       = toml::find_or<uint32_t>(sec, "l2SwapDuration",        m_l2SwapDuration);
    // cbusy
    m_ejectCbusyEn         = toml::find_or<bool>(sec,     "ejectCbusyEn",          m_ejectCbusyEn);
    m_ejectCbusyWindowSize = toml::find_or<uint64_t>(sec, "ejectCbusyWindowSize",  m_ejectCbusyWindowSize);
    m_bufCbusyEn           = toml::find_or<bool>(sec,     "bufCbusyEn",            m_bufCbusyEn);
    m_bufCbusyThd1         = toml::find_or<float>(sec,    "bufCbusyThd1",          m_bufCbusyThd1);
    m_bufCbusyThd2         = toml::find_or<float>(sec,    "bufCbusyThd2",          m_bufCbusyThd2);
    m_bufCbusyThd3         = toml::find_or<float>(sec,    "bufCbusyThd3",          m_bufCbusyThd3);
    // InnerSwitch. Absent keys keep the legacy ChangeRing FIFO.
    m_innerSwitchEn        = toml::find_or<bool>(sec,     "innerSwitchEn",         m_innerSwitchEn);
    m_isPipeStages         = toml::find_or<uint32_t>(sec, "isPipeStages",          m_isPipeStages);
    m_isDirFifoDepth       = toml::find_or<uint32_t>(sec, "isDirFifoDepth",        m_isDirFifoDepth);
    m_isNormalDepth        = toml::find_or<uint32_t>(sec, "isNormalDepth",         m_isNormalDepth);
    m_isStarve             = toml::find_or<uint32_t>(sec, "isStarve",              m_isStarve);
    m_isTurnResvEn         = toml::find_or<bool>(sec,     "isTurnResvEn",          m_isTurnResvEn);

    // D2U WRR weights (TOML [[common.wrrD2uWeight]] array of tables).
    // Each entry has ringIds (list, empty=wildcard), portIds (list, empty=wildcard),
    // and weights (list). A per-channel section completely replaces any values
    // inherited from [common], so that [req]/[dat] overrides rather than concatenates.
    if (sec.contains("wrrD2uWeight")) {
        m_wrrD2uWeights.clear();
        std::vector<toml::value> arr = toml::find<std::vector<toml::value>>(sec, "wrrD2uWeight");
        for (auto& t : arr) {
            WrrD2uWeight entry;
            entry.m_ringIds = toml::find_or<std::vector<uint32_t>>(t, "ringIds", {});
            entry.m_portIds = toml::find_or<std::vector<uint32_t>>(t, "portIds", {});
            entry.m_weights = toml::find<std::vector<uint32_t>>(t, "weights");
            m_wrrD2uWeights.push_back(entry);
        }
    }

    // Ratio-routing entries (TOML [[channel.ratioRouting]] array of tables).
    // Each entry optionally has srcid, tgtid (hex with 0x prefix / dec), and
    // mandatory ratioOptimal, ratioReverse (non-negative integer WRR weights).
    // A per-channel section completely replaces any values inherited from [common].
    if (sec.contains("ratioRouting")) {
        m_ratioRoutingEntries.clear();
        std::vector<toml::value> arr = toml::find<std::vector<toml::value>>(sec, "ratioRouting");
        for (auto& t : arr) {
            RatioRoutingEntry entry;
            if (t.contains("srcid")) {
                entry.m_srcid = parseHexDecId(t.at("srcid"));
            }
            if (t.contains("tgtid")) {
                entry.m_tgtid = parseHexDecId(t.at("tgtid"));
            }
            entry.m_ratioOptimal = toml::find_or<uint32_t>(t, "ratioOptimal", 0);
            entry.m_ratioReverse  = toml::find_or<uint32_t>(t, "ratioReverse",  0);
            m_ratioRoutingEntries.push_back(entry);
        }
    }
}
//=======================================================================================================================
void TPortConfig::reset() {
    // inout begin
    // common
    m_canInsertAfterRemove = false;
    m_directConnect = false;
    // input
    m_shareBufferEn = false;
    m_singleSplitEn = true;
    m_doubleSplitEn = false;
    m_inputheadBypass = false;
    m_shareBufferDepth = 0;
    m_splitBufferDepth = 5;
    m_maxSplitNum = 1;
    m_inLatency = 1;
    m_crdReadyTime = 2;
    m_broadcastSplitEn = false;
    // output
    m_outBufDepth = 6;
    m_outLatency = 1;
    m_NI2DeviceBufSize = 1;
    m_endpointRecvPerCycle = 1;
    m_endpointSendPerCycle = 1;
    // inout end

    // i-tag begin
    m_tagTriggerThreshold = 100;
    m_itagPolicy = 0;
    m_itagMaxTags = 1;
    m_itagAgeBoost = 4;
    m_itagWindow = 64;
    m_itagThrMin = 1;
    m_itagUarch = false;
    // i-tag end

    m_innerSwitchEn = false;
    m_isPipeStages = 4;
    m_isDirFifoDepth = 7;
    m_isNormalDepth = 5;
    m_isStarve = 8;
    m_isTurnResvEn = false;

    // routing begin
    m_adaptRouteFlag = false;
    m_adaptThreshold = 1;
    m_adaptBridgeThreshold = 0.8;

    m_dualRingRouteFlag = false;
    m_dualRingLowCrd = 1;
    m_dualRingHighCrd = 4;
    m_dualRingRRFlag = false;
    m_routeHintEn = false;

    m_busyDirectionEn = false;
    m_busyDirection = 0;
    m_busyDirectionTh = 0;

    m_ha_special_routing = false;
    m_sllc_special_routing = false;

    m_ubDynRouting = false;
    m_ubDynRoutingWinSize = 0;
    m_ubDynRoutingFailTh = 0;

    m_splitBufMixEn = false;
    m_splitBufMixCrdTh = 0;
    m_splitBufMixOccuTh = 0;

    m_inputHighwayRedirectEn = false;
    // routing end

    // swap begin
    m_l1SwapEn = false;
    m_l1SwapDirection = 2;

    m_l1SwapEnterByIngress = false;
    m_l1SwapExitByIngress = false;
    m_l1SwapIngressTh = 0;

    m_l1SwapEnterByOutBuffer = true;
    m_l1SwapOutBufferThHigh = 0;
    m_l1SwapOutBufferThLow = 0;

    m_l1SwapExitByInBuffer = false;
    m_l1SwapInBufferTh = 0;

    m_l2SwapEn = false;
    m_l2SwapEnterByIngress = true;
    m_l2SwapEnterByEgress = false;
    m_l2SwapInOutTh = 0;
    m_l2SwapDuration = 42;
    // swap end

    // cbusy begin
    m_ejectCbusyEn = false;
    m_ejectCbusyWindowSize = 64;
    m_bufCbusyEn = false;
    m_bufCbusyThd1 = 1;
    m_bufCbusyThd2 = 1;
    m_bufCbusyThd3 = 1;
    // cbusy end

    // wrr d2u weights (empty = equal weight fallback)
    m_wrrD2uWeights.clear();
    // ratio routing entries (empty = no ratioRouting config)
    m_ratioRoutingEntries.clear();
}
//=======================================================================================================================
void TPortConfig::printfConfig() {
    std::cout << std::endl << std::string(80, '-') << std::endl;
    std::cout << "port config:\n" << std::dec << std::endl;
    std::cout << "splitBufferDepth     : " << m_splitBufferDepth << std::endl
              << "outputBufferDepth    : " << m_outBufDepth << std::endl
              << "doubleSplitEn        : " << m_doubleSplitEn << std::endl
              << "maxSplitNum          : " << m_maxSplitNum << std::endl
              << "insertAfterRemove    : " << m_canInsertAfterRemove << std::endl
              << "directConnect        : " << m_directConnect << std::endl
              << "tagTriggerThreshold  : " << m_tagTriggerThreshold << std::endl
              << "inlatency            : " << m_inLatency << std::endl
              << "outlatency           : " << m_outLatency << std::endl;
    std::cout << std::string(80, '-') << std::endl;
    std::cout << std::endl;
}
//=======================================================================================================================
void TPortConfig::setLatency(uint32_t inLatency, uint32_t outLatency) {
    m_inLatency = inLatency;
    m_outLatency = outLatency;
}
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================

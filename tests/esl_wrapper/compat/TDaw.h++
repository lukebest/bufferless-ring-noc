#pragma once
// Same-die test configuration, not a reconstruction of the production DAW.
// Raw port IDs are used without chip/die prefixes. Cross-die methods fail fast.
#include "chi_common.h"
#include "TWrrArbitor.h++"
#include <array>
#include <unordered_map>
#include <unordered_set>

namespace chi_interface {
struct TMultiPathWrrCounter {
    uint32_t m_d2dSllcCnt = 0;
    uint32_t m_3dioCnt = 0;
    TWrrArbitor m_d2uArbitor;
};
class TDaw {
    [[noreturn]] static void unsupported(const char* operation) {
        throw std::runtime_error(std::string("ESL wrapper excludes production DAW operation: ") + operation);
    }
public:
    static constexpr uint32_t kPortBits = 10; // Adapter address space, not a DV baseline parameter.
    uint32_t m_portIdMask = (1u << kPortBits) - 1;
    uint32_t m_d2uSllcNumPerDie = 0;
    soc_platform::DIE_TYPE m_dieType = soc_platform::DIE_TYPE::UT_DIE;
    std::vector<soc_platform::DIE_TYPE> dieTypes{soc_platform::DIE_TYPE::UT_DIE};
    std::vector<soc_platform::DIE_TYPE>* m_pDieTypeArray = &dieTypes;
    std::vector<uint32_t> m_d2dSllcPgDetourHa2HAPct = std::vector<uint32_t>(CHANNEL_NUM, 0);
    std::vector<uint32_t> m_d2dSllcPgDetour3dioPct = std::vector<uint32_t>(CHANNEL_NUM, 0);
    std::vector<uint32_t> m_d2dSllcPgDetourHa2TopPct = std::vector<uint32_t>(CHANNEL_NUM, 0);
    std::vector<uint32_t> m_coalesceBufPortList;
    std::vector<std::vector<uint32_t>> m_sllcPortList;
    std::unordered_map<uint32_t, uint32_t> m_hhaHomeRemoteMap;
    TDaw() = default;
    TDaw(const TDaw&) = delete;
    TDaw& operator=(const TDaw&) = delete;
    bool local(uint32_t port) const { return port <= m_portIdMask; }
    uint32_t getDieId(uint32_t port) const {
        if (!local(port)) unsupported("getDieId(cross-die port)");
        return 0;
    }
    uint32_t getPortId(uint32_t port) const {
        if (!local(port)) unsupported("getPortId(cross-die port)");
        return port;
    }
    uint32_t catChipDiePortId(uint32_t port) const { return getPortId(port); }
    bool isChannelDetourEn(uint32_t channel) const {
        if (channel >= CHANNEL_NUM) throw std::out_of_range("invalid CHI channel");
        return false; // Explicit test setting; no detour implementation is substituted.
    }
    // Ordinary-endpoint topology has no SLLC or HA services.
    bool isSllcPort(uint32_t port) const { getPortId(port); return false; }
    bool isHaPort(uint32_t port) const { getPortId(port); return false; }
    uint32_t getPaPort(uint32_t, uint32_t, uint32_t, uint32_t, bool, TMultiPathWrrCounter&) const { unsupported("getPaPort"); }
    uint32_t getSllcPortIdx(uint32_t) const { unsupported("getSllcPortIdx"); }
    uint32_t getPartitionIdFromPortId(uint32_t, bool) const { unsupported("getPartitionIdFromPortId"); }
    bool isD2DSllcNeedDetour(uint32_t, bool) const { unsupported("isD2DSllcNeedDetour"); }
    bool isPartitionNeedDetour(uint32_t, uint32_t) const { unsupported("isPartitionNeedDetour"); }
    bool isSameVgroup(uint32_t, uint32_t) const { unsupported("isSameVgroup"); }
    bool isTopDiePort(uint32_t) const { unsupported("isTopDiePort"); }
    uint32_t getD2DSllcDetourIdx(uint32_t) const { unsupported("getD2DSllcDetourIdx"); }
    uint32_t getVringDetour3DioPortId(uint32_t) const { unsupported("getVringDetour3DioPortId"); }
    std::unordered_set<uint32_t> get3DioPortIdsByTopDie(uint32_t) const { unsupported("get3DioPortIdsByTopDie"); }
};
class TSocCfg {
    double initialTime_ = 0;
    TDaw daw_;
public:
    double* m_pSocTime = &initialTime_;
    double m_nocClkPeriod = 1.0; // One simulation time unit per NoC cycle.
    double m_nocFrequency = 1.0; // Logging conversion only; not physical GHz.
    std::string m_cfgPath;
    uint32_t m_chipId = 0;
    uint32_t m_dieId = 0;
    uint32_t m_portIdBits = TDaw::kPortBits;
    soc_platform::DIE_TYPE m_dieType = soc_platform::DIE_TYPE::UT_DIE;
    TDaw* m_pDaw = &daw_;
    bool m_globalFlowCtlRingEnable = false;
    void* m_flowCtlUnit = nullptr;
    TSocCfg() = default;
    TSocCfg(const TSocCfg&) = delete;
    TSocCfg& operator=(const TSocCfg&) = delete;
    bool isLocalDie(uint32_t port) const {
        if (m_chipId != 0 || m_dieId != 0 || m_portIdBits != TDaw::kPortBits)
            throw std::runtime_error("ESL wrapper only supports die/chip zero and raw 10-bit test port IDs");
        return m_pDaw->local(port);
    }
    uint32_t catDiePortId(uint32_t port) const {
        if (!isLocalDie(port)) throw std::runtime_error("ESL wrapper excludes cross-die port configuration");
        return port;
    }
    uint32_t getZoneInfo(uint32_t port) const {
        if (!isLocalDie(port)) throw std::runtime_error("ESL wrapper excludes cross-die zone routing");
        return ThisDie;
    }
};
} // namespace chi_interface

#pragma once
// Die address window for the DV200 harness.
// Port encoding follows topology.md: 0x7010e = die 7, port 0x10e (die << 16 | port).
// Die ids follow topology.md 1.1: bottoms 0 and 7, tops 1-6 on bottom 0, tops 8-13 on bottom 7.
#include "chi_common.h"
#include "TUnit.hpp"
#include "TWrrArbitor.h++"
#include <array>
#include <cstdint>
#include <unordered_map>
#include <unordered_set>

namespace chi_interface {

struct TMultiPathWrrCounter {
    uint32_t m_d2dSllcCnt = 0;
    uint32_t m_3dioCnt = 0;
    TWrrArbitor m_d2uArbitor;
};

inline constexpr uint32_t kSocTopDieCount = 12;
inline constexpr uint32_t kSocBottomDieCount = 2;
inline constexpr uint32_t kDieIdLimit = 14;
inline constexpr uint32_t kTop3dioPerDie = 8;
inline constexpr uint32_t kBottom3dioCount = 48;
inline constexpr uint32_t kHaCount = 96;
inline constexpr uint32_t kHaPerPartition = 6;

inline constexpr uint32_t kTopDieIds[kSocTopDieCount] = {
    1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13};
inline constexpr uint32_t kBottomDieIds[kSocBottomDieCount] = {0, 7};

inline bool is_top_die_id(uint32_t id) {
    return (id >= 1 && id <= 6) || (id >= 8 && id <= 13);
}
inline bool is_bottom_die_id(uint32_t id) { return id == 0 || id == 7; }

inline uint32_t soc_bottom_for_top(uint32_t top_die) {
    if (top_die >= 1 && top_die <= 6) return 0;
    if (top_die >= 8 && top_die <= 13) return 7;
    return 0xffffffffu;
}
inline uint32_t soc_local_top_on_bottom(uint32_t top_die) {
    if (top_die >= 1 && top_die <= 6) return top_die - 1;
    if (top_die >= 8 && top_die <= 13) return top_die - 8;
    return 0xffffffffu;
}
inline uint32_t soc_top_for_local(uint32_t bottom, uint32_t local) {
    if (local >= 6) return 0xffffffffu;
    if (bottom == 0) return 1 + local;
    if (bottom == 7) return 8 + local;
    return 0xffffffffu;
}

// topology.md 4.4. Only partitions 0 and 1 are in the document.
// (topDie, bottom 3DIO idx, dual-ring port). The ring port is not applied:
// the reverted model selects the ring with dualRingRR.
struct Ha3dioRoute {
    uint32_t top;
    uint32_t dio_idx;
    uint32_t ring_port;
};

inline constexpr Ha3dioRoute kHa3dioPart0[] = {
    {1, 0, 1}, {2, 8, 1}, {3, 16, 1}, {4, 27, 0}, {5, 35, 0}, {6, 43, 0},
    {8, 0, 1}, {9, 8, 1}, {10, 16, 1}, {11, 27, 0}, {12, 35, 0}, {13, 43, 0},
};
inline constexpr Ha3dioRoute kHa3dioPart1[] = {
    {1, 7, 1}, {2, 15, 1}, {3, 23, 1}, {4, 28, 0}, {5, 36, 0}, {6, 44, 0},
    {8, 7, 1}, {9, 15, 1}, {10, 23, 1}, {11, 28, 0}, {12, 36, 0}, {13, 44, 0},
};

inline const Ha3dioRoute* ha_3dio_route(uint32_t partition, uint32_t top) {
    const Ha3dioRoute* table = nullptr;
    uint32_t n = 0;
    if (partition == 0) {
        table = kHa3dioPart0;
        n = sizeof(kHa3dioPart0) / sizeof(kHa3dioPart0[0]);
    } else if (partition == 1) {
        table = kHa3dioPart1;
        n = sizeof(kHa3dioPart1) / sizeof(kHa3dioPart1[0]);
    }
    for (uint32_t i = 0; table && i < n; ++i)
        if (table[i].top == top) return &table[i];
    return nullptr;
}

class TDaw {
 public:
    static constexpr uint32_t kPortBits = 16;

    uint32_t m_portIdMask = (1u << kPortBits) - 1;
    uint32_t m_chipId = 0;
    uint32_t m_dieId = 0;
    uint32_t m_d2uSllcNumPerDie = 10;
    soc_platform::DIE_TYPE m_dieType = soc_platform::DIE_TYPE::UT_DIE;
    std::vector<soc_platform::DIE_TYPE> dieTypes;
    std::vector<soc_platform::DIE_TYPE>* m_pDieTypeArray = &dieTypes;
    std::vector<uint32_t> m_d2dSllcPgDetourHa2HAPct = std::vector<uint32_t>(CHANNEL_NUM, 0);
    std::vector<uint32_t> m_d2dSllcPgDetour3dioPct = std::vector<uint32_t>(CHANNEL_NUM, 0);
    std::vector<uint32_t> m_d2dSllcPgDetourHa2TopPct = std::vector<uint32_t>(CHANNEL_NUM, 0);
    std::vector<uint32_t> m_coalesceBufPortList;
    std::vector<std::vector<uint32_t>> m_sllcPortList;
    std::unordered_map<uint32_t, uint32_t> m_hhaHomeRemoteMap;

    TDaw() { configure(0, 0, soc_platform::DIE_TYPE::UT_DIE, nullptr); }
    TDaw(const TDaw&) = delete;
    TDaw& operator=(const TDaw&) = delete;

    void configure(uint32_t chip, uint32_t die, soc_platform::DIE_TYPE type,
                   std::vector<soc_platform::DIE_TYPE>* shared_types) {
        m_chipId = chip;
        m_dieId = die;
        m_dieType = type;
        if (shared_types) {
            m_pDieTypeArray = shared_types;
        } else {
            dieTypes.assign(kDieIdLimit, soc_platform::DIE_TYPE::UT_DIE);
            for (uint32_t id : kTopDieIds) dieTypes[id] = soc_platform::DIE_TYPE::AI_TOP_DIE;
            for (uint32_t id : kBottomDieIds) dieTypes[id] = soc_platform::DIE_TYPE::AI_BOTTOM_DIE;
            m_pDieTypeArray = &dieTypes;
        }
        m_sllcPortList.assign(32, {});
        for (uint32_t i = 0; i < 32; ++i) m_sllcPortList[i] = {i};
        m_d2uSllcNumPerDie = 10;
    }

    uint32_t getChipId(uint32_t) const { return 0; }
    uint32_t getDieId(uint32_t port) const { return port >> kPortBits; }
    uint32_t getPortId(uint32_t port) const { return port & m_portIdMask; }
    uint32_t catChipDiePortId(uint32_t port) const {
        return (m_dieId << kPortBits) | (port & m_portIdMask);
    }
    uint32_t encode(uint32_t, uint32_t die, uint32_t port) const {
        return (die << kPortBits) | (port & m_portIdMask);
    }

    bool isChannelDetourEn(uint32_t channel) const {
        if (channel >= CHANNEL_NUM) throw std::out_of_range("invalid CHI channel");
        return false;
    }
    bool isSllcPort(uint32_t port) const {
        uint32_t raw = getPortId(port);
        if (raw > 0x29) return false;
        if (port > m_portIdMask) return is_bottom_die_id(getDieId(port));
        return m_dieType == soc_platform::DIE_TYPE::AI_BOTTOM_DIE;
    }
    bool isHaPort(uint32_t port) const {
        uint32_t raw = getPortId(port);
        return raw >= 0x200 && raw < 0x260;
    }
    bool isTopDiePort(uint32_t port) const {
        uint32_t die = getDieId(port);
        return die < m_pDieTypeArray->size() &&
               m_pDieTypeArray->at(die) == soc_platform::DIE_TYPE::AI_TOP_DIE;
    }
    bool is3DioPort(uint32_t port) const {
        uint32_t raw = getPortId(port);
        return (raw >= 0x50 && raw <= 0x57) || (raw >= 0x100 && raw < 0x130);
    }

    uint32_t getPaPort(uint32_t src, uint32_t tgt, uint32_t, uint32_t flit_srcid, bool,
                       TMultiPathWrrCounter& wrr) const {
        const bool from_top = m_dieType == soc_platform::DIE_TYPE::AI_TOP_DIE;
        uint32_t top = from_top ? m_dieId : getDieId(tgt);
        uint32_t ha_raw = getPortId(from_top ? tgt : (src ? src : flit_srcid));
        uint32_t part = (ha_raw >= 0x200 && ha_raw < 0x260) ? (ha_raw - 0x200) / kHaPerPartition : 0;
        uint32_t idx = 0;
        if (const Ha3dioRoute* route = ha_3dio_route(part, top)) {
            idx = route->dio_idx;
        } else {
            // Partitions 2-15 are not in topology.md. Round-robin the 8 links of this top.
            uint32_t local = soc_local_top_on_bottom(top);
            if (local == 0xffffffffu) local = 0;
            idx = local * kTop3dioPerDie + ((wrr.m_3dioCnt++) % kTop3dioPerDie);
        }
        if (from_top) return catChipDiePortId(0x50 + (idx % kTop3dioPerDie));
        return catChipDiePortId(0x100 + (idx % kBottom3dioCount));
    }

    uint32_t getSllcPortIdx(uint32_t port) const { return getPortId(port) % 32; }
    uint32_t getPartitionIdFromPortId(uint32_t port, bool) const { return getPortId(port) % 2; }
    bool isD2DSllcNeedDetour(uint32_t, bool) const { return false; }
    bool isPartitionNeedDetour(uint32_t, uint32_t) const { return false; }
    bool isSameVgroup(uint32_t a, uint32_t b) const {
        auto group = [](uint32_t raw) {
            static const uint8_t map[16] = {0, 1, 0, 1, 2, 3, 2, 3, 4, 5, 4, 5, 6, 7, 6, 7};
            return map[raw % 16];
        };
        return group(getPortId(a)) == group(getPortId(b));
    }
    uint32_t getD2DSllcDetourIdx(uint32_t sllc_idx) const { return (sllc_idx + 1) % 32; }
    uint32_t getVringDetour3DioPortId(uint32_t tgt_on_this_die) const {
        if (is3DioPort(tgt_on_this_die)) return tgt_on_this_die;
        return catChipDiePortId(0x100);
    }
    std::unordered_set<uint32_t> get3DioPortIdsByTopDie(uint32_t top_die) const {
        std::unordered_set<uint32_t> out;
        uint32_t local = soc_local_top_on_bottom(top_die);
        if (local == 0xffffffffu) return out;
        for (uint32_t i = 0; i < kTop3dioPerDie; ++i)
            out.insert(0x100 + local * kTop3dioPerDie + i);
        return out;
    }
};

class TSocCfg {
    TDaw daw_;
 public:
    double* m_pSocTime = &g_soc_time;
    double m_nocClkPeriod = 0.4;
    double m_nocFrequency = 2.5;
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

    void bind(uint32_t chip, uint32_t die, soc_platform::DIE_TYPE type, const std::string& cfg_path,
              double period, double freq, std::vector<soc_platform::DIE_TYPE>* shared_types) {
        m_chipId = chip;
        m_dieId = die;
        m_dieType = type;
        m_cfgPath = cfg_path;
        if (!m_cfgPath.empty() && m_cfgPath.back() != '/') m_cfgPath.push_back('/');
        m_nocClkPeriod = period;
        m_nocFrequency = freq;
        m_pSocTime = &g_soc_time;
        m_portIdBits = TDaw::kPortBits;
        daw_.configure(chip, die, type, shared_types);
    }

    bool isLocalDie(uint32_t port) const {
        return m_pDaw->getChipId(port) == m_chipId && m_pDaw->getDieId(port) == m_dieId;
    }
    uint32_t catDiePortId(uint32_t port) const { return m_pDaw->catChipDiePortId(port); }
    uint32_t getZoneInfo(uint32_t port) const { return isLocalDie(port) ? ThisDie : OtherDie; }
};

} // namespace chi_interface

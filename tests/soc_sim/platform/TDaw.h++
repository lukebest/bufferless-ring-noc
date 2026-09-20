#pragma once
// Reconstructed DAW / TSocCfg for the 12-top + 2-bottom address map.
// Encoding is chip[17:14] | die[13:10] | port[9:0]. Originals stay hashed.
#include "chi_common.h"
#include "TUnit.hpp"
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

inline constexpr uint32_t kSocTopDieCount = 12;
inline constexpr uint32_t kSocBottomDieCount = 2;
inline constexpr uint32_t kSocDieCount = kSocTopDieCount + kSocBottomDieCount;
inline constexpr uint32_t kTop3dioPerDie = 5;
inline constexpr uint32_t kTopsPerBottom = 6;

inline uint32_t soc_bottom_for_top(uint32_t top_die) { return kSocTopDieCount + (top_die / kTopsPerBottom); }
inline uint32_t soc_local_top_on_bottom(uint32_t top_die) { return top_die % kTopsPerBottom; }

class TDaw {
public:
    static constexpr uint32_t kPortBits = 10;
    static constexpr uint32_t kDieBits = 4;
    static constexpr uint32_t kChipShift = kPortBits + kDieBits;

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
            dieTypes.assign(kSocDieCount, soc_platform::DIE_TYPE::UT_DIE);
            for (uint32_t i = 0; i < kSocTopDieCount; ++i) dieTypes[i] = soc_platform::DIE_TYPE::AI_TOP_DIE;
            for (uint32_t i = 0; i < kSocBottomDieCount; ++i)
                dieTypes[kSocTopDieCount + i] = soc_platform::DIE_TYPE::AI_BOTTOM_DIE;
            m_pDieTypeArray = &dieTypes;
        }
        m_sllcPortList.assign(32, {});
        for (uint32_t i = 0; i < 32; ++i) m_sllcPortList[i] = {i};
        m_d2uSllcNumPerDie = 10;
    }

    uint32_t getChipId(uint32_t port) const { return port >> kChipShift; }
    uint32_t getDieId(uint32_t port) const { return (port >> kPortBits) & ((1u << kDieBits) - 1); }
    uint32_t getPortId(uint32_t port) const { return port & m_portIdMask; }
    uint32_t catChipDiePortId(uint32_t port) const {
        return (m_chipId << kChipShift) | (m_dieId << kPortBits) | (port & m_portIdMask);
    }
    uint32_t encode(uint32_t chip, uint32_t die, uint32_t port) const {
        return (chip << kChipShift) | (die << kPortBits) | (port & m_portIdMask);
    }

    bool isChannelDetourEn(uint32_t channel) const {
        if (channel >= CHANNEL_NUM) throw std::out_of_range("invalid CHI channel");
        return false;
    }
    bool isSllcPort(uint32_t port) const {
        uint32_t raw = getPortId(port);
        return raw < 0x40;
    }
    bool isHaPort(uint32_t port) const {
        uint32_t raw = getPortId(port);
        return raw >= 0x200 && raw < 0x280;
    }
    bool isTopDiePort(uint32_t port) const {
        uint32_t die = getDieId(port);
        return die < m_pDieTypeArray->size() &&
               m_pDieTypeArray->at(die) == soc_platform::DIE_TYPE::AI_TOP_DIE;
    }
    bool is3DioPort(uint32_t port) const {
        uint32_t raw = getPortId(port);
        return raw >= 0x100 && raw < 0x180;
    }

    static uint32_t ha_pair(uint32_t ha_raw) { return ((ha_raw - 0x200) / 6) % 16; }
    static uint32_t dio_pair(uint32_t dio_raw) {
        uint32_t want = dio_raw - 0x100;
        if (want >= 30) return 0xffffffffu;
        bool seen[8][4] = {};
        uint32_t pair = 0, slot = 0;
        for (uint32_t j = 0; j <= want; ++j) {
            uint32_t top = j / 5, local = j % 5;
            pair = (top + local * 3) % 8;
            slot = (top + local) % 4;
            if (seen[pair][slot]) {
                bool found = false;
                for (uint32_t s = 0; s < 4 && !found; ++s)
                    for (uint32_t p = 0; p < 8 && !found; ++p)
                        if (!seen[p][s]) { pair = p; slot = s; found = true; }
            }
            seen[pair][slot] = true;
        }
        return pair;
    }

    uint32_t getPaPort(uint32_t src, uint32_t tgt, uint32_t, uint32_t flit_srcid, bool, TMultiPathWrrCounter& wrr) const {
        uint32_t tgt_die = getDieId(tgt);
        if (m_dieType == soc_platform::DIE_TYPE::AI_TOP_DIE) {
            uint32_t idx = (wrr.m_3dioCnt++) % kTop3dioPerDie;
            return catChipDiePortId(0x100 + idx);
        }
        if (tgt_die < m_pDieTypeArray->size() &&
            m_pDieTypeArray->at(tgt_die) == soc_platform::DIE_TYPE::AI_TOP_DIE) {
            uint32_t home = soc_bottom_for_top(tgt_die);
            if (home != m_dieId) {
                uint32_t d2d = (wrr.m_d2dSllcCnt++) % 32;
                return catChipDiePortId(d2d);
            }
            uint32_t local = soc_local_top_on_bottom(tgt_die);
            uint32_t base = 0x100 + local * kTop3dioPerDie;
            uint32_t src_raw = getPortId(src ? src : flit_srcid);
            if (isHaPort(src_raw)) {
                uint32_t hp = ha_pair(src_raw);
                uint32_t want = hp / 2;  // disjoint pair index 0..7
                for (uint32_t k = 0; k < kTop3dioPerDie; ++k) {
                    uint32_t raw = base + k;
                    if (dio_pair(raw) == want) return catChipDiePortId(raw);
                }
            }
            uint32_t idx = (wrr.m_3dioCnt++) % kTop3dioPerDie;
            return catChipDiePortId(base + idx);
        }
        if (tgt_die != m_dieId) {
            uint32_t d2d = (wrr.m_d2dSllcCnt++) % 32;
            return catChipDiePortId(d2d);
        }
        return catChipDiePortId(getPortId(tgt));
    }

    uint32_t getSllcPortIdx(uint32_t port) const { return getPortId(port) % 32; }
    uint32_t getPartitionIdFromPortId(uint32_t port, bool) const { return getPortId(port) % 2; }
    bool isD2DSllcNeedDetour(uint32_t, bool) const { return false; }
    bool isPartitionNeedDetour(uint32_t, uint32_t) const { return false; }
    bool isSameVgroup(uint32_t a, uint32_t b) const {
        auto group = [](uint32_t raw) {
            static const uint8_t map[16] = {0, 1, 0, 1, 2, 3, 2, 3, 4, 5, 4, 5, 6, 7, 6, 7};
            uint32_t v = raw % 16;
            return map[v];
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
        for (uint32_t i = 0; i < kTop3dioPerDie; ++i) out.insert(0x100 + local * kTop3dioPerDie + i);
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
        daw_.configure(chip, die, type, shared_types);
    }

    bool isLocalDie(uint32_t port) const {
        return m_pDaw->getChipId(port) == m_chipId && m_pDaw->getDieId(port) == m_dieId;
    }
    uint32_t catDiePortId(uint32_t port) const { return m_pDaw->catChipDiePortId(port); }
    uint32_t getZoneInfo(uint32_t port) const { return isLocalDie(port) ? ThisDie : OtherDie; }
};

} // namespace chi_interface

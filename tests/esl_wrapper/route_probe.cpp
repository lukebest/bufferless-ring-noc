// Construction and route-table inspection only. No traffic or cycle execution.
#include "TMultiRing.h"
#include "TRing.h"
#include "TNetwork.h"
#include "TCrossStation.h"
#include "TRingConfig.h"
#include <filesystem>
#include <iostream>
using namespace totem_v2_chi_ring;
int main(int argc, char** argv) {
    if (argc != 2) return 2;
    std::filesystem::path config = std::filesystem::absolute(argv[1]);
    chi_interface::TSocCfg cfg;
    cfg.m_pSocTime = &g_soc_time;
    cfg.m_cfgPath = config.string() + "/";
    auto* noc = new TMultiRing("construction_probe", (config/"topology.csv").string(), &cfg);
    std::cout << "CONSTRUCTION_SUCCESS\n";
    for (const auto& src : noc->m_routerMap.at(Req_CHANNEL)) {
        for (const auto& dst : src.second) {
            const auto& router = dst.second;
            std::cout << "REQ_ROUTE " << src.first << " " << dst.first << " "
                      << router.m_isCanArrived << " " << router.m_routerPath.size() << "\n";
        }
    }
    std::cout.flush();
    // The explicit scope is constructor + tables. No scheduler or NI endpoint is driven.
    // Process teardown intentionally avoids an unrelated destructor test; leak checks disabled.
    return 0;
}

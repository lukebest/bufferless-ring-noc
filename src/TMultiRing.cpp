/* $$$!!Warning: Huawei key information asset. No spread without permission.$$$ */
/* CODEMARK:RKeR1B8WMAfemkt1tTDGp4eOEddgxKn4NOPmdw0w+6Q3n1pxgDEX+kGBiRV20e1NKuLwOh60qWwx
7DOUvTqsDvrq/dE8ffW/PWwRCL3YmtlMyfxpAUih8AM/wLP033RA1IpTc25Ez5kBG4blUNBIrpC7
7EVMlh5UuysAQO4V7rvlBloo1nKXHiirVqsytCRI4VItwyJS/YGlrUhoHE3JEkih/fPlzjRzQl+n
bVpF4OIns78GRSVi4c50p9Ov8b12z5wyzFbGh4iL21QyD4+qP1Ac4WBqKyhRUbyB3ZfCXR1g3M/r
VUCsrk53wpMg97LM# */
/* $$$!!Warning: Deleting or modifying the preceding information is prohibited.$$$ */
//=======================================================================================================================
/*
 * TMultiRing.cpp
 *
 *  Author	  : huangsibo
 *  Created on: Oct 26, 2020
 */
//=======================================================================================================================
#include "TMultiRing.h"

#include <spdlog/fmt/bundled/format.h>

#include "TBridge.h"
#include "TCrossStation.h"
#include "TCsHighWay.h"
#include "TDaw.h++"
#include "TEslLog.hpp"
#include "TNetwork.h"
#include "TNetworkInterface.h"
#include "TNetworkInterfaceRbrg.h"
#include "TRing.h"
#include "TRingConfig.h"
#include "TSchedulerBridge.h"
#include "TSpdLogger.h"
#include "TStringTool.hpp"
#include "chi_common.h"
//=======================================================================================================================
namespace totem_v2_chi_ring {
//=======================================================================================================================
bool convert_portName(const string name, uint32_t &portId) {
    if (name == "UP_PORT" || name == "UP" || name == "U") {
        portId = UP_PORT;
    } else if (name == "DOWN_PORT" || name == "DOWN" || name == "D") {
        portId = DOWN_PORT;
    } else if (name == "SIDE_PORT" || name == "SIDE") {
        portId = SIDE_PORT;
    } else if (is_number(name)) {
        portId = string_to_int(name);
    } else {
        assert(0 && "Port Name is error");
        return false;
    }
    return true;
}
//=======================================================================================================================
uint32_t covertChannel(const string name) {
    if (name == "Req") {
        return Req_CHANNEL;
    } else if (name == "Rsp") {
        return Rsp_CHANNEL;
    } else if (name == "Snp") {
        return Snp_CHANNEL;
    } else if (name == "Dat") {
        return Dat_CHANNEL;
    } else {
        assert(0);
    }
    return 0;
}
//=======================================================================================================================
TMultiRing::TMultiRing(string name, string config, chi_interface::TSocCfg *pSocCfg) {
    // TODO Auto-generated constructor stub
    m_moduleName = name;
    m_pSocCfg = pSocCfg;
    m_ringCnt = 0;
    m_hRingCnt = 0;
    m_routingStrategy1Hop = 1;
    m_routingStrategy2Hop = 0;
    m_connectList.clear();
    m_ringList.clear();
    m_manyBridgeList.clear();
    m_schedulerBridgeList.clear();
    m_sllcOnePortBridgeList.clear();
    m_connectCsVecMap.clear();
    m_connectCsVecMap.resize(CHANNEL_NUM);
    m_connectRingVec.clear();
    m_connectRingVec.resize(CHANNEL_NUM);
    m_routerMap.clear();
    m_routerMap.resize(CHANNEL_NUM);
    m_specialRouterMap.clear();
    m_specialRouterMap.resize(CHANNEL_NUM);
    m_swapMainRingList.clear();

    readConfigFile(config);

    vector<vector<vector<uint32_t>>> ringGraph;
    ringGraph.resize(CHANNEL_NUM);
    m_ringDist.resize(CHANNEL_NUM);
    m_ringToRingNextRing.resize(CHANNEL_NUM);

    for (uint32_t chnl_id = 0; chnl_id < CHANNEL_NUM; chnl_id++) {
        ringGraph.at(chnl_id).resize(m_ringCnt);
    }

    m_ringList.resize(m_ringCnt);

    std::string debug_log_fullpath = name + "_status.txt";
    m_debugLogger = SPD_LOGGER::esl_log::create_logger("RingDebug", debug_log_fullpath);

    for (uint32_t i = 0; i < m_ringCnt; i++) {
        string ringName = name + "_" + std::to_string(i);
        string paraname = m_pSocCfg->m_cfgPath + "ring_cfg/Network_parameter" + std::to_string(i) + ".csv";
        m_ringList.at(i) = new TRing(ringName, paraname, i, m_pSocCfg, this);

        for (uint32_t chnl_id = 0; chnl_id < CHANNEL_NUM; chnl_id++) {
            ringGraph.at(chnl_id).at(i).resize(m_ringCnt, INT_MAX);
            ringGraph.at(chnl_id).at(i).at(i) = 1;
        }
    }

    for (auto &con : m_connectList) {
        for (uint32_t chnl_id = 0; chnl_id < CHANNEL_NUM; chnl_id++) {
            if (con.m_isVail.at(chnl_id)) {
                ringGraph.at(chnl_id).at(con.m_srcRing).at(con.m_dstRing) = 2;
                ringGraph.at(chnl_id).at(con.m_dstRing).at(con.m_srcRing) = 2;
            }
        }
        connectNoChiRBRG(con);  // create special NI(can send/receive), but no ringBridge , and connect two NIs directly to make two networks connected
        addConnect(con);        // store change_ring_node info, to route data in routing algorithm
    }

    for (uint32_t chnl_id = 0; chnl_id < CHANNEL_NUM; chnl_id++) {
        MultiFloyedShortestPath(ringGraph.at(chnl_id), m_ringToRingNextRing.at(chnl_id), m_ringDist.at(chnl_id));
    }

    for (uint32_t i = 0; i < CHANNEL_NUM; i++) {
        ESL_LOG_INFOI(m_debugLogger, "Channel {}", i);
        for (uint32_t j = 0; j < m_ringCnt; j++) {
            ESL_LOG_INFOI(m_debugLogger, "src ring {}", j);
            for (uint32_t k = 0; k < m_ringCnt; k++) {
                ESL_LOG_INFOI(m_debugLogger, "dst ring {}", k);
                if (m_ringDist.at(i).at(j).at(k) == INT_MAX) {
                    m_ringToRingNextRing.at(i).at(j).at(k).clear();
                }
                std::string str = "";
                for (uint32_t m = 0; m < m_ringToRingNextRing.at(i).at(j).at(k).size(); m++) {
                    fmt::format("{}{} ", str, m_ringToRingNextRing.at(i).at(j).at(k).at(m));
                }
                ESL_LOG_INFOI(m_debugLogger, "{}", str);
            }
        }
    }

    createRouter();

    assert(m_swapMainRingList.size() == 0 || m_swapMainRingList.size() == 2 || m_swapMainRingList.size() == 4);
    for (auto i : m_swapMainRingList) {
        for (uint32_t k = 0; k < CHANNEL_NUM; k++) {
            for (uint32_t sub_chnl = 0; sub_chnl < sub_channl_cnt.at(k); sub_chnl++) {
                m_ringList.at(i)->m_networkList.at(k).at(sub_chnl)->m_isSwapMainRing = true;
            }
        }
    }
}
//=======================================================================================================================
TMultiRing::~TMultiRing() {
    // TODO Auto-generated destructor stub
    for (uint i = 0; i < m_manyBridgeList.size(); i++) {
        delete m_manyBridgeList.at(i);
        m_manyBridgeList.at(i) = nullptr;
    }

    for (auto ring : m_ringList) {
        delete ring;
        ring = nullptr;
    }

    for (auto bridge : m_bridgeList) {
        delete bridge;
        bridge = nullptr;
    }

    for (auto bridge : m_sllcOnePortBridgeList) {
        delete bridge;
        bridge = nullptr;
    }

    for (auto scheduler : m_schedulerBridgeList) {
        for (auto bridge : scheduler->m_bridgeList) {
            delete bridge;
            bridge = nullptr;
        }
        delete scheduler;
        scheduler = nullptr;
    }
}
//=======================================================================================================================
void TMultiRing::readConfigFile(string configFile) {
    std::ifstream infile(configFile.c_str());
    std::string line;
    std::vector<std::string> inputs;
    TStringTool stringTool;
    stringTool.AddSplitToken("()");

    if (!infile.good()) {
        ESL_LOG_ERRORI(m_debugLogger, "Fail read configuration file in Network, FILE: {:s} ", configFile);
        assert(0);
        return;
    }

    while (std::getline(infile, line)) {
        inputs = stringTool.split(line);
        if (inputs.size() == 0) {
            continue;
        }

        std::string key = inputs.at(0);
        if (key == "dmt_swap_tgt01_optimization") {
            dmt_swap_tgt01_optimization = stringTool.to<uint32_t>(inputs.at(1));
        } else if (key == "dmt_split_at_ringBridge_optimization") {
            dmt_split_at_ringBridge_optimization = stringTool.to<uint32_t>(inputs.at(1));
        } else if (key == "d2uSllcAllTgtEn") {
            m_d2uSllcAllTgtEn = stringTool.to<uint32_t>(inputs.at(1));
        } else if (key == "aic3dioAllTgtEn") {
            m_aic3dioAllTgtEn = stringTool.to<uint32_t>(inputs.at(1));
        } else if (key == "sub_channel_cnt") {
            assert(inputs.at(1) == "req");
            assert(inputs.at(3) == "rsp");
            assert(inputs.at(5) == "snp");
            assert(inputs.at(7) == "dat");
            sub_channl_cnt.resize(CHANNEL_NUM);
            for (uint32_t i = 0; i < CHANNEL_NUM; i++) {
                sub_channl_cnt.at(i) = stringTool.to<uint32_t>(inputs.at(2 + 2 * i));
            }
        } else if (key == "ring_cnt") {
            m_ringCnt = stringTool.to<uint32_t>(inputs.at(1));
            for (unsigned i = 0; i < CHANNEL_NUM; i++) {
                m_connectRingVec.at(i).resize(m_ringCnt);
                for (unsigned j = 0; j < m_ringCnt; j++) {
                    m_connectRingVec.at(i).at(j).resize(m_ringCnt);
                }
            }
            m_portIdToDevice.resize(m_ringCnt, std::vector<std::unordered_map<uint32_t, chi_interface::ENocDeviceType>>(CHANNEL_NUM));
        } else if (key == "Hring_cnt") {
            m_hRingCnt = stringTool.to<uint32_t>(inputs.at(1));
        } else if (key == "ConnectPoint") {
            assert(inputs.size() > 8 && "ConnectPoint must provide src and dst cfg paths");
            uint32_t srcRing = stringTool.to<uint32_t>(inputs.at(1));
            uint32_t srcCs = stringTool.to<uint32_t>(inputs.at(2));
            uint32_t srcPortName;
            assert(convert_portName(inputs.at(3), srcPortName));

            uint32_t dstRing = stringTool.to<uint32_t>(inputs.at(4));
            uint32_t dstCs = stringTool.to<uint32_t>(inputs.at(5));
            uint32_t dstPortName;
            assert(convert_portName(inputs.at(6), dstPortName));

            TConnectNode temp;
            temp.m_srcRing = srcRing;

            for (uint32_t k = 0; k < CHANNEL_NUM; k++) {
                temp.m_isVail.at(k) = true;
                temp.m_channelCsPort.at(k).at(0) = srcCs;
                temp.m_channelCsPort.at(k).at(1) = srcPortName;
                temp.m_dstRing = dstRing;
                temp.m_channelCsPort.at(k).at(2) = dstCs;
                temp.m_channelCsPort.at(k).at(3) = dstPortName;
            }

            temp.m_srcCfg = inputs.at(7);
            temp.m_dstCfg = inputs.at(8);

            m_connectList.push_back(temp);
        } else if (key == "ConnectDev") {
            assert(inputs.size() == 16 || inputs.size() == 28);
            uint32_t portId = stringTool.to<uint32_t>(inputs.at(2));
            chi_interface::ENocDeviceType deviceType = convertDeviceType(inputs.at(1));
            if (m_pSocCfg != nullptr) {
                portId = m_pSocCfg->catDiePortId(portId);
            }

            std::vector<uint32_t> tmpCon;
            for (unsigned i = 3; i < inputs.size() - 1; i = i + 3) {
                tmpCon.push_back(stringTool.to<uint32_t>(inputs.at(i)));
                tmpCon.push_back(stringTool.to<uint32_t>(inputs.at(i + 1)));
                uint32_t port = 0xff;
                convert_portName(inputs.at(i + 2), port);
                tmpCon.push_back(port);
                m_portIdToDevice.at(stringTool.to<uint32_t>(inputs.at(i))).at(((tmpCon.size() - 3) / 3) % CHANNEL_NUM).insert({stringTool.to<uint32_t>(inputs.at(i + 1)), deviceType});
            }
            pair<unordered_map<uint32_t, vector<uint32_t>>::iterator, bool> insertPair;
            insertPair = m_portIdToChiId.insert(pair<uint32_t, vector<uint32_t>>(portId, tmpCon));
            assert(insertPair.second);

            string cfg = inputs.at(inputs.size() - 1);
            pair<unordered_map<uint32_t, string>::iterator, bool> insertCfg;
            insertCfg = m_portIdToCfg.insert(pair<uint32_t, string>(portId, cfg));
            assert(insertCfg.second);
        } else if (key == "SpecialRoute") {
            TRouter router;
            router.m_isCanArrived = true;

            uint32_t channel = covertChannel(inputs.at(1));
            uint32_t srcPort = stringTool.to<uint32_t>(inputs.at(2));
            uint32_t dstPort = stringTool.to<uint32_t>(inputs.at(3));
            if (m_pSocCfg != nullptr) {
                srcPort = m_pSocCfg->catDiePortId(srcPort);
                dstPort = m_pSocCfg->catDiePortId(dstPort);
            }
            assert(inputs.at(4) == "Choice");
            uint32_t routerSize = stringTool.to<uint32_t>(inputs.at(5));
            if (routerSize == 0) {
                router.m_isCanArrived = false;
                m_specialRouterMap.at(channel)[srcPort][dstPort] = router;
                continue;
            }
            router.m_routerPath.resize(routerSize);
            uint32_t routeId = 0;
            assert(inputs.at(6) == "Route");
            uint32_t i = 7;
            while (i < inputs.size()) {
                if (inputs.at(i) == "Route") {
                    routeId++;
                    i = i + 1;
                    continue;
                }
                if (inputs.at(i) == "highLevel") {
                    i = i + 1;
                    break;
                }
                TRouterNode node;
                node.m_ringId = stringTool.to<uint32_t>(inputs.at(i));
                node.m_csId = stringTool.to<uint32_t>(inputs.at(i + 1));
                convert_portName(inputs.at(i + 2), node.m_port);
                node.m_direction = stringTool.to<uint32_t>(inputs.at(i + 3));
                i = i + 4;
                router.m_routerPath.at(routeId).push_back(node);
            }

            m_specialRouterMap.at(channel)[srcPort][dstPort] = router;
        } else if (key == "SpecialPRBSRoute") {
            TRouter router;
            router.m_isCanArrived = true;

            uint32_t channel = covertChannel(inputs.at(1));
            uint32_t srcPort = stringTool.to<uint32_t>(inputs.at(2));
            uint32_t dstPort = stringTool.to<uint32_t>(inputs.at(3));
            if (m_pSocCfg != nullptr) {
                srcPort = m_pSocCfg->catDiePortId(srcPort);
                dstPort = m_pSocCfg->catDiePortId(dstPort);
            }
            assert(inputs.at(4) == "Choice");
            uint32_t routerSize = stringTool.to<uint32_t>(inputs.at(5));
            if (routerSize == 0) {
                router.m_isCanArrived = false;
                m_specialRouterMap.at(channel)[srcPort][dstPort] = router;
                continue;
            }
            router.m_routerPath.resize(routerSize);
            uint32_t routeId = 0;
            assert(inputs.at(6) == "Route");
            uint32_t i = 7;
            while (i < inputs.size()) {
                if (inputs.at(i) == "Route") {
                    routeId++;
                    i = i + 1;
                    continue;
                }
                if (inputs.at(i) == "highLevel") {
                    i = i + 1;
                    break;
                }
                TRouterNode node;
                node.m_ringId = stringTool.to<uint32_t>(inputs.at(i));
                node.m_csId = stringTool.to<uint32_t>(inputs.at(i + 1));
                convert_portName(inputs.at(i + 2), node.m_port);
                node.m_direction = stringTool.to<uint32_t>(inputs.at(i + 3));
                i = i + 4;
                router.m_routerPath.at(routeId).push_back(node);
            }

            m_specialRouterMap.at(channel)[srcPort][dstPort] = router;
        } else if (key == "routingStrategy1Hop") {
            m_routingStrategy1Hop = stringTool.to<uint32_t>(inputs.at(1));
            assert(m_routingStrategy1Hop <= 4);
        } else if (key == "routingStrategy2Hop") {
            m_routingStrategy2Hop = stringTool.to<uint32_t>(inputs.at(1));
            assert(m_routingStrategy2Hop <= 1);
        } else if (key == "portIdGroup") {
            //std::cout << " portId Group : ";
            unsigned groupId = stringTool.to<uint32_t>(inputs.at(1));
            vector<uint32_t> portIdList;
            portIdList.clear();
            for (unsigned i = 2; i < inputs.size(); i++) {
                unsigned portId = stringTool.to<uint32_t>(inputs.at(i));
                if (m_pSocCfg != nullptr) {
                    portId = m_pSocCfg->catDiePortId(portId);
                }
                portIdList.push_back(portId);
                pair<unordered_map<uint32_t, uint32_t>::iterator, bool> insert;
                insert = m_portIdtoGroupId.insert(pair<uint32_t, uint32_t>(portId, groupId));
                assert(insert.second);
                //std::cout << std::hex << portId << " ";
            }

            pair<unordered_map<uint32_t, vector<uint32_t>>::iterator, bool> insertPair;
            insertPair = m_groupIdtoPortIdList.insert(pair<uint32_t, vector<uint32_t>>(groupId, portIdList));
            assert(insertPair.second);

            //std::cout << std::dec << std::endl;
        } else if (key == "sllcSpecialSecSwap") {
            //std::cout << " portId Group : ";
            unsigned groupId = stringTool.to<uint32_t>(inputs.at(1));
            for (unsigned i = 2; i < inputs.size(); i++) {
                unsigned portId = stringTool.to<uint32_t>(inputs.at(i));
                if (m_pSocCfg != nullptr) {
                    portId = m_pSocCfg->catDiePortId(portId);
                }
                pair<unordered_map<uint32_t, uint32_t>::iterator, bool> insert;
                insert = m_sllcSpecialSecSwapGroup.insert(pair<uint32_t, uint32_t>(portId, groupId));
                assert(insert.second);
                //std::cout << std::hex << portId << " ";
            }

            //std::cout << std::dec << std::endl;
        } else if (key == "swapMainRing") {
            uint32_t i = 1;
            while (i < inputs.size()) {
                uint32_t ringId = stringTool.to<uint32_t>(inputs.at(i));
                m_swapMainRingList.push_back(ringId);
                i++;
            }
        } else {
            ESL_LOG_ERRORI(m_debugLogger, "we don't find the key . key : {:s} ", key);
            assert(0);
        }
    }
    infile.close();
}
//=======================================================================================================================
void TMultiRing::creatNI(CHIPort *pChiPort, vector<vector<TNetworkInterface *>> &NI_list, uint32_t iter_startID, uint32_t portId, chi_interface::ENocDeviceType deviceType) {
    std::unordered_map<uint32_t, vector<uint32_t>>::iterator iter = m_portIdToChiId.find(portId);
    NI_list.resize(CHANNEL_NUM);

    vector<uint32_t> ring_id_list(CHANNEL_NUM, -1);
    vector<uint32_t> cs_id_list(CHANNEL_NUM, -1);
    vector<uint32_t> port_id_list(CHANNEL_NUM, -1);
    for (uint32_t i = 0; i < CHANNEL_NUM; i++) {
        ring_id_list.at(i) = iter->second.at(iter_startID + 0 + i * 3);
        cs_id_list.at(i) = iter->second.at(iter_startID + 1 + i * 3);
        port_id_list.at(i) = iter->second.at(iter_startID + 2 + i * 3);
    }

    for (uint32_t channel = 0; channel < CHANNEL_NUM; channel++) {
        NI_list.at(channel).resize(sub_channl_cnt.at(channel));
        for (uint32_t sub = 0; sub < sub_channl_cnt.at(channel); sub++) {
            auto &cur_ni = NI_list.at(channel).at(sub);

            TNetwork *network = m_ringList.at(ring_id_list.at(channel))->m_networkList.at(channel).at(sub);
            cur_ni = network->m_csList.at(cs_id_list.at(channel))->createNi(port_id_list.at(channel), m_portIdToCfg.at(portId));

            cur_ni->m_channel = static_cast<EChannelType>(channel);
            cur_ni->m_ringId = ring_id_list.at(channel);
            cur_ni->m_csId = cs_id_list.at(channel);
            cur_ni->m_port = port_id_list.at(channel);

            std::unordered_map<uint32_t, uint32_t>::iterator groupIter;
            groupIter = m_portIdtoGroupId.find(portId);
            if (groupIter != m_portIdtoGroupId.end()) {
                cur_ni->m_isGroupPort = true;
                cur_ni->m_groupId = m_portIdtoGroupId.at(portId);
            }

            cur_ni->setDeviceType(deviceType);
            cur_ni->m_portId = portId;
        }
    }
}

bool TMultiRing::connectDevice(CHIPort *pChiPort, uint32_t portId, uint32_t freqDivision, chi_interface::ENocDeviceType deviceType, bool is_cross_die) {
    std::unordered_map<uint32_t, vector<uint32_t>>::iterator iter;
    iter = m_portIdToChiId.find(portId);
    if (iter != m_portIdToChiId.end()) {
        uint32_t oneChiPortCnt = CHANNEL_NUM * 3;  //3 is ring /cs /port
        uint32_t iter_startID = 0;
        if (iter->second.size() == oneChiPortCnt) {       //one to one bridge
            vector<vector<TNetworkInterface *>> NI_list;  //first dimension: req/rsp/snp/dat; second dimension: sub_channel
            creatNI(pChiPort, NI_list, iter_startID, portId, deviceType);

            TRing *ring = m_ringList.at(iter->second.at(0));  //they share the same ring ID l

            string name = m_moduleName + "_1x1bridge_" + int_to_hex_string(portId);
            // if (is_cross_die) {name =  m_moduleName + "_bridge_" + int_to_string(portId);}//to be compatible with old

            TBridge *bridge = new TBridge(name, portId, m_pSocCfg, m_portIdToCfg.at(portId), freqDivision, sub_channl_cnt, this);

            bridge->setNi(NI_list);

            m_bridgeList.push_back(bridge);
            bridge->setRouter(&m_routerMap);
            pChiPort->setOppositePort(bridge->get_chi_port(0));
            bridge->applyEndpointLinkWidth();

            ring->add_bridge(bridge);  //ring will call this bridge's work()/xfer()
        } else {                       //one to two bridge
            assert(iter->second.size() == 2 * oneChiPortCnt);
            vector<vector<TNetworkInterface *>> NI_list;  //first dimension: port, second dimension: req/rsp/snp/dat; third dimension: sub_channel
            iter_startID = 0;
            creatNI(pChiPort, NI_list, iter_startID, portId, deviceType);

            vector<vector<TNetworkInterface *>> NI_list2;
            iter_startID = oneChiPortCnt;
            creatNI(pChiPort, NI_list2, iter_startID, portId, deviceType);

            string name = m_moduleName + "_1x2bridge_" + int_to_hex_string(portId);
            // if (is_cross_die) { name =  m_moduleName + "_TwoBridge_" + int_to_string(portId);}//to be compatible with old
            TBridge *bridge = new TBridge(name, portId, m_pSocCfg, m_portIdToCfg.at(portId), freqDivision, sub_channl_cnt, this);
            bridge->setRouter(&m_routerMap);
            bridge->setNi(NI_list, NI_list2);
            pChiPort->setOppositePort(bridge->get_chi_port(0));
            bridge->applyEndpointLinkWidth();

            if (!is_cross_die) {
                m_manyBridgeList.push_back(bridge);
            } else {
                vector<TBridge *> tmpBridge;
                tmpBridge.push_back(bridge);
                TSchedulerBridge *schedulerBridge = new TSchedulerBridge(tmpBridge, m_pSocCfg);
                m_schedulerBridgeList.push_back(schedulerBridge);
            }
        }
    } else {
        cout << "we dont have the Port. portId : " << portId;
        assert(0);
    }
    return true;
}
//=======================================================================================================================
void TMultiRing::connectNoChiRBRG(TConnectNode node) {
    for (uint32_t chanlID = 0; chanlID < CHANNEL_NUM; chanlID++) {
        for (uint32_t subID = 0; subID < sub_channl_cnt.at(chanlID); subID++) {
            TNetworkInterfaceRbrg *Ni = nullptr;
            TNetworkInterfaceRbrg *NiOther = nullptr;
            if (node.m_isVail.at(chanlID)) {
                TNetwork *srcNetwork = m_ringList.at(node.m_srcRing)->m_networkList.at(chanlID).at(subID);
                Ni = srcNetwork->m_csList.at(node.m_channelCsPort.at(chanlID).at(0))->createRbrgNi(node.m_channelCsPort.at(chanlID).at(1), node.m_srcCfg);
                Ni->m_nocDeviceType = chi_interface::RBRG;
                Ni->m_channel = static_cast<EChannelType>(chanlID);
                Ni->m_ringId = node.m_srcRing;
                Ni->m_csId = node.m_channelCsPort.at(chanlID).at(0);
                Ni->m_port = node.m_channelCsPort.at(chanlID).at(1);

                TNetwork *dstNetwork = m_ringList.at(node.m_dstRing)->m_networkList.at(chanlID).at(subID);
                NiOther = dstNetwork->m_csList.at(node.m_channelCsPort.at(chanlID).at(2))->createRbrgNi(node.m_channelCsPort.at(chanlID).at(3), node.m_dstCfg);
                NiOther->m_nocDeviceType = chi_interface::RBRG;
                NiOther->m_channel = static_cast<EChannelType>(chanlID);
                NiOther->m_ringId = node.m_dstRing;
                NiOther->m_csId = node.m_channelCsPort.at(chanlID).at(2);
                NiOther->m_port = node.m_channelCsPort.at(chanlID).at(3);

                Ni->setrbrgNI(NiOther);
                NiOther->setrbrgNI(Ni);
            }
        }
    }
}
//=======================================================================================================================
void TMultiRing::addConnect(TConnectNode con) {
    for (unsigned channel = 0; channel < CHANNEL_NUM; channel++) {
        if (con.m_isVail.at(channel)) {
            TRouterNode node, otherNode;
            node.m_ringId = con.m_srcRing;
            node.m_csId = con.m_channelCsPort.at(channel).at(0);
            node.m_port = con.m_channelCsPort.at(channel).at(1);
            otherNode.m_ringId = con.m_dstRing;
            otherNode.m_csId = con.m_channelCsPort.at(channel).at(2);
            otherNode.m_port = con.m_channelCsPort.at(channel).at(3);

            m_connectCsVecMap.at(channel)[node] = otherNode;
            m_connectRingVec.at(channel).at(con.m_srcRing).at(con.m_dstRing).push_back(node);
            m_connectCsVecMap.at(channel)[otherNode] = node;
            m_connectRingVec.at(channel).at(con.m_dstRing).at(con.m_srcRing).push_back(otherNode);
        }
    }
}

//=======================================================================================================================
void TMultiRing::mrgSameGrpRte() {
    vector<std::unordered_map<uint32_t, std::unordered_map<uint32_t, TRouter>>> NewRouter;
    NewRouter.clear();
    NewRouter.resize(CHANNEL_NUM);

    for (unsigned channel = 0; channel < CHANNEL_NUM; channel++) {
        if (sub_channl_cnt.at(channel) == 0) {
            continue;
        }
        for (auto srcIter = m_portIdToChiId.begin(); srcIter != m_portIdToChiId.end(); srcIter++) {
            for (auto groupIter = m_groupIdtoPortIdList.begin(); groupIter != m_groupIdtoPortIdList.end(); ++groupIter) {
                if (std::find(groupIter->second.begin(), groupIter->second.end(), srcIter->first) != groupIter->second.end()) {
                    continue;
                }

                for (auto tgtId : groupIter->second) {
                    NewRouter.at(channel)[srcIter->first][tgtId] = m_routerMap.at(channel).at(srcIter->first).at(tgtId);
                    TRouter *pRouter = &(NewRouter.at(channel).at(srcIter->first).at(tgtId));
                    for (auto sameTgtId : groupIter->second) {
                        if (tgtId == sameTgtId) {
                            continue;
                        }
                        TRouter *pGrpRouter = &(m_routerMap.at(channel).at(srcIter->first).at(sameTgtId));
                        assert(pGrpRouter->m_routerPath.size() < 200);
                        assert(pRouter->m_routerPath.size() < 200);

                        if (pGrpRouter->m_isCanArrived) {
                            if (pRouter->m_isCanArrived == false) {
                                *pRouter = *pGrpRouter;
                            } else {
                                for (uint32_t pathIndex = 0; pathIndex < pGrpRouter->m_routerPath.size(); pathIndex++) {
                                    pRouter->m_routerPath.push_back(pGrpRouter->m_routerPath.at(pathIndex));
                                    pRouter->m_priDist.push_back(pGrpRouter->m_priDist.at(pathIndex));
                                    pRouter->m_secDist.push_back(pGrpRouter->m_secDist.at(pathIndex));
                                    assert(pRouter->m_routerPath.size() == pRouter->m_priDist.size());
                                    assert(pRouter->m_routerPath.size() == pRouter->m_secDist.size());
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    for (unsigned channel = 0; channel < CHANNEL_NUM; channel++) {
        if (sub_channl_cnt.at(channel) == 0) {
            continue;
        }
        for (auto srcId : NewRouter.at(channel)) {
            for (auto tgtId : srcId.second) {
                m_routerMap.at(channel).at(srcId.first).at(tgtId.first) = tgtId.second;
            }
        }
    }
}
//=======================================================================================================================
void TMultiRing::createRouter() {
    std::unordered_map<uint32_t, std::vector<uint32_t>>::iterator srcIter, tgtIter;
    for (unsigned channel = 0; channel < CHANNEL_NUM; channel++) {
        if (sub_channl_cnt.at(channel) == 0) {
            continue;
        }
        for (srcIter = m_portIdToChiId.begin(); srcIter != m_portIdToChiId.end(); srcIter++) {
            for (tgtIter = m_portIdToChiId.begin(); tgtIter != m_portIdToChiId.end(); tgtIter++) {
                pickSrcRouteDst(channel, srcIter->first, tgtIter->first, srcIter->second, tgtIter->second);
            }
        }
    }

    mrgSameGrpRte();

    for (unsigned channel = 0; channel < CHANNEL_NUM; channel++) {
        if (sub_channl_cnt.at(channel) == 0) {
            continue;
        }
        unordered_map<uint32_t, unordered_map<uint32_t, TRouter>>::iterator multitr;
        unordered_map<uint32_t, TRouter>::iterator iter;
        for (multitr = m_specialRouterMap.at(channel).begin(); multitr != m_specialRouterMap.at(channel).end(); multitr++) {
            for (iter = multitr->second.begin(); iter != multitr->second.end(); iter++) {
                m_routerMap.at(channel)[multitr->first][iter->first] = iter->second;
                auto& forced = m_routerMap.at(channel)[multitr->first][iter->first];
                forced.m_selectId = 0;
                // Config routes carry no distance column. A single forced path
                // needs a distance entry or the bridge NI picker reads off the end.
                if (forced.m_priDist.size() != forced.m_routerPath.size()) {
                    forced.m_priDist.assign(forced.m_routerPath.size(), 1);
                    forced.m_secDist.assign(forced.m_routerPath.size(), 0xffff);
                }
            }
        }
    }

    for (unsigned channel = 0; channel < CHANNEL_NUM; channel++) {
        if (sub_channl_cnt.at(channel) == 0) {
            continue;
        }
        std::string router_debug_log_path = m_moduleName + "_router_" + CHANNEL_INDEX_NAME[channel] + ".txt";
        SPD_LOGGER::p_logger_t routerDebugLogger = SPD_LOGGER::esl_log::create_logger("RingDebug", router_debug_log_path);
        const auto &src_dict = m_routerMap.at(channel);
        for (auto src_iter = src_dict.begin(); src_iter != src_dict.end(); ++src_iter) {
            const auto &dst_dict = src_iter->second;
            for (auto dst_iter = dst_dict.begin(); dst_iter != dst_dict.end(); ++dst_iter) {
                const auto &tmp_router = dst_iter->second;
                if (!tmp_router.m_isCanArrived) continue;
                ESL_LOG_INFOI(routerDebugLogger, "src: {:#x}, dst: {:#x}, router: {}", src_iter->first, dst_iter->first, tmp_router);
            }
        }
    }
}

//=======================================================================================================================
vector<uint32_t> TMultiRing::getPortIDByRingPort(uint32_t RingID, uint32_t CSID, uint32_t portDirection, uint32_t channel) {
    vector<uint32_t> portIDInSystem;
    for (const auto &port : m_portIdToChiId) {
        uint32_t portID = port.first;
        vector<uint32_t> portsInfo = port.second;
        uint32_t perPortCnt = 12;
        uint32_t perChannelCnt = 3;
        for (uint32_t pIdx = 0; pIdx < portsInfo.size() / perPortCnt; pIdx++) {
            uint32_t Ring = portsInfo.at(pIdx * perPortCnt + channel * perChannelCnt + 0);
            uint32_t Cs = portsInfo.at(pIdx * perPortCnt + channel * perChannelCnt + 1);
            uint32_t Port = portsInfo.at(pIdx * perPortCnt + channel * perChannelCnt + 2);

            if ((RingID == Ring) && (CSID == Cs) && (Port == portDirection)) {
                portIDInSystem.push_back(portID);
            }
        }
    }
    //assert(!portIDInSystem.empty());
    return portIDInSystem;
}
//=======================================================================================================================
bool TMultiRing::isHRing(uint32_t ring_id) { return ring_id < m_hRingCnt; }
//=======================================================================================================================
bool TMultiRing::isVRing(uint32_t ring_id) { return ring_id >= m_hRingCnt; }
//=======================================================================================================================
chi_interface::ENocDeviceType TMultiRing::devTypeByPort(uint32_t full_port_id) {
    uint32_t die_id = m_pSocCfg->m_pDaw->getDieId(full_port_id);
    uint32_t port_id = m_pSocCfg->m_pDaw->getPortId(full_port_id);
    if (m_pSocCfg->m_pDaw->m_pDieTypeArray->at(die_id) == soc_platform::DIE_TYPE::AI_TOP_DIE) {
        if (port_id < 0x40) {
            return chi_interface::AIC;
        }
        if (port_id >= 0x40 && port_id < 0x80) {
            return chi_interface::COC;
        }
    } else if (m_pSocCfg->m_pDaw->m_pDieTypeArray->at(die_id) == soc_platform::DIE_TYPE::AI_BOTTOM_DIE) {
        if (port_id < 0x20) {
            return chi_interface::SLLC_D2D;
        }
        if (port_id >= 0x20 && port_id < 0x40) {
            return chi_interface::SLLC_D2U;
        }
        if (port_id >= 0x100 && port_id < 0x180) {
            return chi_interface::T_3DIO;
        }
        if (port_id >= 0x200 && port_id < 0x280) {
            return chi_interface::HA;
        }
        if (port_id >= 0x280 && port_id < 0x288) {
            return chi_interface::STARS;
        }
        if (port_id >= 0x288 && port_id < 0x290) {
            return chi_interface::SDMAM;
        }
        if (port_id >= 0x290 && port_id < 0x2a0) {
            return chi_interface::L3T;
        }
    } else if (m_pSocCfg->m_pDaw->m_pDieTypeArray->at(die_id) == soc_platform::DIE_TYPE::IO_DIE) {
        if (port_id < 0x40) {
            return chi_interface::SLLC_D2U;
        }
        if (port_id >= 0x40 && port_id < 0x60) {
            return chi_interface::TATP;
        }
        if (port_id >= 0x60 && port_id < 0x70) {
            return chi_interface::CCU;
        }
        if (port_id >= 0x70 && port_id < 0x80) {
            return chi_interface::PCIE;
        }
        if (port_id >= 0x100 && port_id < 0x180) {
            return chi_interface::UB;
        }
    }
    return chi_interface::DEVICE_TYPE_NUM;
}
//=======================================================================================================================
void TMultiRing::pickSrcRouteDst(uint32_t channel, uint32_t srcid, uint32_t tgtid, vector<uint32_t> src, vector<uint32_t> tgt) {
    // vector<uint32_t> src: ring_cs_port0 X req,rsp,snp,dat + ring_cs_port1 X req,rsp,snp,dat
    TRouter *router = &(m_routerMap.at(channel)[srcid][tgtid]);
    router->m_isCanArrived = false;

    uint32_t conNum = 12;  // channel  (ring cs port)  4*3
    for (uint32_t i = 0; i < src.size(); i = i + conNum) {
        TRouterNode srcNode;
        srcNode.m_ringId = src.at(channel * 3 + 0 + i);
        srcNode.m_csId = src.at(channel * 3 + 1 + i);
        srcNode.m_port = src.at(channel * 3 + 2 + i);

        for (uint32_t j = 0; j < tgt.size(); j = j + conNum) {
            TRouterNode tgtNode;
            tgtNode.m_ringId = tgt.at(channel * 3 + 0 + j);
            tgtNode.m_csId = tgt.at(channel * 3 + 1 + j);
            tgtNode.m_port = tgt.at(channel * 3 + 2 + j);

            if (srcNode.m_ringId == tgtNode.m_ringId) {
                generate0HopRouter(router, channel, srcNode, tgtNode);
            } else if ((isHRing(srcNode.m_ringId) && isVRing(tgtNode.m_ringId)) || (isVRing(srcNode.m_ringId) && isHRing(tgtNode.m_ringId))) {
                // H->V or V->H
                generate1HopRouter(router, channel, srcNode, tgtNode);
            } else if ((isVRing(srcNode.m_ringId) && isVRing(tgtNode.m_ringId))) {
                // V->H->V. The detour table is indexed for bottom-die V rings 12..27.
                generate2HopRouter(router, channel, srcid, tgtid, srcNode, tgtNode);
                if (srcNode.m_ringId >= 12 && tgtNode.m_ringId >= 12 && srcNode.m_ringId < 28 && tgtNode.m_ringId < 28) {
                    generateVringDetourRouter(router, channel, srcid, tgtid, srcNode, tgtNode);
                }
            }
        }
    }
}
//=======================================================================================================================
void TMultiRing::generate0HopRouter(TRouter *router, uint32_t channel, TRouterNode srcNode, TRouterNode tgtNode) {
    assert(srcNode.m_ringId == tgtNode.m_ringId);
    TNetwork *network = m_ringList.at(srcNode.m_ringId)->m_networkList.at(channel).at(defaultSubChannel);

    router->m_isCanArrived = true;

    if (srcNode.m_csId == tgtNode.m_csId) {
        srcNode.m_direction = tgtNode.m_port;
    } else {
        srcNode.m_direction = network->m_csList.at(srcNode.m_csId)->calOutputDirection(tgtNode.m_csId);
    }

    std::vector<TRouterNode> path;
    path.clear();
    path.push_back(srcNode);
    path.push_back(tgtNode);
    router->m_routerPath.push_back(path);

    uint32_t len = network->m_pRingConfig->m_shortestLatencyList.at(srcNode.m_csId).at(tgtNode.m_csId);
    if (router->m_priDist.empty() || len < router->m_priDist.at(router->m_selectId)) {
        router->m_selectId = router->m_priDist.size();
    }
    router->m_priDist.push_back(len);
    router->m_secDist.push_back(0xffff);
    assert(router->m_routerPath.size() == router->m_priDist.size());
    assert(router->m_routerPath.size() == router->m_secDist.size());
}
//=======================================================================================================================
void TMultiRing::generate1HopRouter(TRouter *router, uint32_t channel, TRouterNode srcNode, TRouterNode tgtNode, uint32_t short_sel) {
    assert(srcNode.m_ringId != tgtNode.m_ringId);
    assert((isHRing(srcNode.m_ringId) && isVRing(tgtNode.m_ringId)) || (isVRing(srcNode.m_ringId) && isHRing(tgtNode.m_ringId)));

    if (m_connectRingVec.at(channel).at(srcNode.m_ringId).at(tgtNode.m_ringId).size() == 0) {
        // no connection between these two rings
        return;
    }

    router->m_isCanArrived = true;

    if (short_sel == -1) {
        short_sel = m_routingStrategy1Hop;
    }

    for (uint32_t con_idx = 0; con_idx < m_connectRingVec.at(channel).at(srcNode.m_ringId).at(tgtNode.m_ringId).size(); con_idx++) {
        TNetwork *s_net = m_ringList.at(srcNode.m_ringId)->m_networkList.at(channel).at(defaultSubChannel);
        TNetwork *d_net = m_ringList.at(tgtNode.m_ringId)->m_networkList.at(channel).at(defaultSubChannel);
        TRouterNode conSrcNode = m_connectRingVec.at(channel).at(srcNode.m_ringId).at(tgtNode.m_ringId).at(con_idx);
        TRouterNode conDstNode = m_connectCsVecMap.at(channel).at(conSrcNode);

        assert(srcNode.m_ringId == conSrcNode.m_ringId);
        assert(conDstNode.m_ringId == tgtNode.m_ringId);

        if (srcNode.m_csId == conSrcNode.m_csId) {
            srcNode.m_direction = conSrcNode.m_port;
        } else {
            srcNode.m_direction = s_net->m_csList.at(srcNode.m_csId)->calOutputDirection(conSrcNode.m_csId);
        }

        if (conDstNode.m_csId == tgtNode.m_csId) {
            conDstNode.m_direction = tgtNode.m_port;
        } else {
            conDstNode.m_direction = d_net->m_csList.at(conDstNode.m_csId)->calOutputDirection(tgtNode.m_csId);
        }

        std::vector<TRouterNode> path;
        path.clear();
        path.push_back(srcNode);
        path.push_back(conSrcNode);
        path.push_back(conDstNode);
        path.push_back(tgtNode);
        router->m_routerPath.push_back(path);

        uint32_t pri_len = 0xffff;
        uint32_t sec_len = 0xffff;
        if (short_sel == 0) {
            // shortest route on the src ring
            pri_len = s_net->m_pRingConfig->m_shortestLatencyList.at(srcNode.m_csId).at(conSrcNode.m_csId);
            sec_len = d_net->m_pRingConfig->m_shortestLatencyList.at(conDstNode.m_csId).at(tgtNode.m_csId);
        } else if (short_sel == 1) {
            // shortest route on the dst ring
            pri_len = d_net->m_pRingConfig->m_shortestLatencyList.at(conDstNode.m_csId).at(tgtNode.m_csId);
            sec_len = s_net->m_pRingConfig->m_shortestLatencyList.at(srcNode.m_csId).at(conSrcNode.m_csId);
        } else if (short_sel == 2) {
            // shortest route at the total length
            pri_len = s_net->m_pRingConfig->m_shortestLatencyList.at(srcNode.m_csId).at(conSrcNode.m_csId);
            pri_len += d_net->m_pRingConfig->m_shortestLatencyList.at(conDstNode.m_csId).at(tgtNode.m_csId);
            sec_len = 0xffff;
        } else if (short_sel == 3) {
            // shortest on HRing
            if (isHRing(srcNode.m_ringId)) {
                // src is HRing
                pri_len = s_net->m_pRingConfig->m_shortestLatencyList.at(srcNode.m_csId).at(conSrcNode.m_csId);
                sec_len = d_net->m_pRingConfig->m_shortestLatencyList.at(conDstNode.m_csId).at(tgtNode.m_csId);
            } else {
                // dst is HRing
                pri_len = d_net->m_pRingConfig->m_shortestLatencyList.at(conDstNode.m_csId).at(tgtNode.m_csId);
                sec_len = s_net->m_pRingConfig->m_shortestLatencyList.at(srcNode.m_csId).at(conSrcNode.m_csId);
            }
        } else if (short_sel == 4) {
            // shortest on VRing
            if (isVRing(srcNode.m_ringId)) {
                // src is VRing
                pri_len = s_net->m_pRingConfig->m_shortestLatencyList.at(srcNode.m_csId).at(conSrcNode.m_csId);
                sec_len = d_net->m_pRingConfig->m_shortestLatencyList.at(conDstNode.m_csId).at(tgtNode.m_csId);
            } else {
                // dst is VRing
                pri_len = d_net->m_pRingConfig->m_shortestLatencyList.at(conDstNode.m_csId).at(tgtNode.m_csId);
                sec_len = s_net->m_pRingConfig->m_shortestLatencyList.at(srcNode.m_csId).at(conSrcNode.m_csId);
            }
        } else {
            assert(0);
        }
        assert(router->m_priDist.size() == router->m_secDist.size());
        if (router->m_priDist.empty() || pri_len < router->m_priDist.at(router->m_selectId) ||
            (pri_len == router->m_priDist.at(router->m_selectId) && sec_len < router->m_secDist.at(router->m_selectId))) {
            router->m_selectId = router->m_priDist.size();
        }
        router->m_priDist.push_back(pri_len);
        router->m_secDist.push_back(sec_len);
        assert(router->m_routerPath.size() == router->m_priDist.size());
        assert(router->m_routerPath.size() == router->m_secDist.size());
    }
}
//=======================================================================================================================
void TMultiRing::generate2HopRouter(TRouter *router, uint32_t channel, uint32_t srcid, uint32_t tgtid, TRouterNode srcNode, TRouterNode tgtNode, uint32_t short_sel) {
    assert(srcNode.m_ringId != tgtNode.m_ringId);
    assert(isVRing(srcNode.m_ringId) && isVRing(tgtNode.m_ringId));

    uint32_t srcid_mask = srcid & 0xffff;
    uint32_t tgtid_mask = tgtid & 0xffff;
    /*
        allowed path:
        1. HA <-> D2D
        2. STARS/SDMAM <-> HA
        3. STARS/SDMAM <-> D2D
        4. 3DIO <-> D2D
        5. 3DIO <-> HA
        6. HA <-> D2U
        7. 3DIO <-> D2U
        8. D2D <-> D2U
         */
    bool path_allowed = false;
    if ((devTypeByPort(srcid) == chi_interface::HA && devTypeByPort(tgtid) == chi_interface::SLLC_D2D) ||
        (devTypeByPort(tgtid) == chi_interface::HA && devTypeByPort(srcid) == chi_interface::SLLC_D2D)) {
        path_allowed = true;
    }
    if (((devTypeByPort(srcid) == chi_interface::STARS || devTypeByPort(srcid) == chi_interface::SDMAM) && devTypeByPort(tgtid) == chi_interface::HA) ||
        ((devTypeByPort(tgtid) == chi_interface::STARS || devTypeByPort(tgtid) == chi_interface::SDMAM) && devTypeByPort(srcid) == chi_interface::HA)) {
        path_allowed = true;
    }
    if (((devTypeByPort(srcid) == chi_interface::STARS || devTypeByPort(srcid) == chi_interface::SDMAM) && devTypeByPort(tgtid) == chi_interface::SLLC_D2D) ||
        ((devTypeByPort(tgtid) == chi_interface::STARS || devTypeByPort(tgtid) == chi_interface::SDMAM) && devTypeByPort(srcid) == chi_interface::SLLC_D2D)) {
        path_allowed = true;
    }
    if (((devTypeByPort(srcid) == chi_interface::STARS || devTypeByPort(srcid) == chi_interface::SDMAM) && devTypeByPort(tgtid) == chi_interface::SLLC_D2U) ||
        ((devTypeByPort(tgtid) == chi_interface::STARS || devTypeByPort(tgtid) == chi_interface::SDMAM) && devTypeByPort(srcid) == chi_interface::SLLC_D2U)) {
        path_allowed = true;
    }
    if ((devTypeByPort(srcid) == chi_interface::T_3DIO && devTypeByPort(tgtid) == chi_interface::SLLC_D2D) ||
        (devTypeByPort(tgtid) == chi_interface::T_3DIO && devTypeByPort(srcid) == chi_interface::SLLC_D2D)) {
        path_allowed = true;
    }
    if ((devTypeByPort(srcid) == chi_interface::T_3DIO && devTypeByPort(tgtid) == chi_interface::HA) || (devTypeByPort(tgtid) == chi_interface::T_3DIO && devTypeByPort(srcid) == chi_interface::HA)) {
        path_allowed = true;
    }
    if ((devTypeByPort(srcid) == chi_interface::HA && devTypeByPort(tgtid) == chi_interface::SLLC_D2U) ||
        (devTypeByPort(tgtid) == chi_interface::HA && devTypeByPort(srcid) == chi_interface::SLLC_D2U)) {
        path_allowed = true;
    }
    if ((devTypeByPort(srcid) == chi_interface::T_3DIO && devTypeByPort(tgtid) == chi_interface::SLLC_D2U) ||
        (devTypeByPort(tgtid) == chi_interface::T_3DIO && devTypeByPort(srcid) == chi_interface::SLLC_D2U)) {
        path_allowed = true;
    }
    if ((devTypeByPort(srcid) == chi_interface::SLLC_D2D && devTypeByPort(tgtid) == chi_interface::SLLC_D2U) ||
        (devTypeByPort(tgtid) == chi_interface::SLLC_D2D && devTypeByPort(srcid) == chi_interface::SLLC_D2U)) {
        path_allowed = true;
    }
    if ((devTypeByPort(srcid) == chi_interface::HA && devTypeByPort(tgtid) == chi_interface::SLLC_D2U) ||
        (devTypeByPort(tgtid) == chi_interface::HA && devTypeByPort(srcid) == chi_interface::SLLC_D2U)) {
        path_allowed = true;
    }
    if ((devTypeByPort(srcid) == chi_interface::T_3DIO && devTypeByPort(tgtid) == chi_interface::SLLC_D2U) ||
        (devTypeByPort(tgtid) == chi_interface::T_3DIO && devTypeByPort(srcid) == chi_interface::SLLC_D2U)) {
        path_allowed = true;
    }
    if ((devTypeByPort(srcid) == chi_interface::SLLC_D2D && devTypeByPort(tgtid) == chi_interface::SLLC_D2U) ||
        (devTypeByPort(tgtid) == chi_interface::SLLC_D2D && devTypeByPort(srcid) == chi_interface::SLLC_D2U)) {
        path_allowed = true;
    }
    if (!path_allowed) return;

    // split policy, get assgined HRing
    uint32_t mapped_hring_id = UINT32_MAX;
    // HA is src or tgt
    if (devTypeByPort(srcid) == chi_interface::HA || devTypeByPort(tgtid) == chi_interface::HA) {
        uint32_t ha_updown_id;
        uint32_t vring_id;
        std::vector<uint32_t> hring_group0 = {11, 8, 7, 4, 3, 0};
        std::vector<uint32_t> hring_group1 = {10, 9, 6, 5, 2, 1};
        // std::vector<uint32_t> hring_group0 = {11};
        // std::vector<uint32_t> hring_group1 = {10};
        assert(hring_group0.size() == hring_group1.size());
        if (devTypeByPort(srcid) == chi_interface::HA) {
            ha_updown_id = (srcid_mask - 0x200) % hring_group0.size();
            vring_id = srcNode.m_ringId;
        } else {  // tgt id HA
            ha_updown_id = (tgtid_mask - 0x200) % hring_group0.size();
            vring_id = tgtNode.m_ringId;
        }
        if ((vring_id < 20 && vring_id % 2 == 0) || (vring_id >= 20 && vring_id % 2 == 1)) {
            mapped_hring_id = hring_group0.at(ha_updown_id);
        } else {
            mapped_hring_id = hring_group1.at(ha_updown_id);
        }
    }
    // STARS/SDMAM is src or tgt
    if (devTypeByPort(srcid) == chi_interface::STARS || devTypeByPort(srcid) == chi_interface::SDMAM) {
        mapped_hring_id = 8 + srcNode.m_ringId % 2;
    } else if (devTypeByPort(tgtid) == chi_interface::STARS || devTypeByPort(tgtid) == chi_interface::SDMAM) {
        mapped_hring_id = 8 + tgtNode.m_ringId % 2;
    }

    if (short_sel == -1) {
        short_sel = m_routingStrategy2Hop;
    }

    for (uint32_t hring_id = 0; hring_id < m_hRingCnt; hring_id++) {
        // skip if hring is NOT connected to either src ring or tgt ring
        if (m_connectRingVec.at(channel).at(srcNode.m_ringId).at(hring_id).size() == 0 || m_connectRingVec.at(channel).at(tgtNode.m_ringId).at(hring_id).size() == 0) {
            continue;
        }
        // skip if hring is NOT the mapped one
        if (mapped_hring_id != UINT32_MAX && mapped_hring_id != hring_id) {
            continue;
        }
        // otherwise there must be an accessable path
        router->m_isCanArrived = true;

        TNetwork *s_net = m_ringList.at(srcNode.m_ringId)->m_networkList.at(channel).at(defaultSubChannel);
        TNetwork *d_net = m_ringList.at(tgtNode.m_ringId)->m_networkList.at(channel).at(defaultSubChannel);
        TNetwork *h_net = m_ringList.at(hring_id)->m_networkList.at(channel).at(defaultSubChannel);

        const auto &con_1st_list = m_connectRingVec.at(channel).at(srcNode.m_ringId).at(hring_id);
        const auto &con_2nd_list = m_connectRingVec.at(channel).at(hring_id).at(tgtNode.m_ringId);

        for (const TRouterNode &tmp_1st_node : con_1st_list) {
            TRouterNode con_1st_vnode = tmp_1st_node;
            TRouterNode con_1st_hnode = m_connectCsVecMap.at(channel).at(tmp_1st_node);
            assert(srcNode.m_ringId == con_1st_vnode.m_ringId);
            assert(con_1st_hnode.m_ringId == hring_id);
            for (const TRouterNode &tmp_2nd_node : con_2nd_list) {
                TRouterNode con_2nd_hnode = tmp_2nd_node;
                TRouterNode con_2nd_vnode = m_connectCsVecMap.at(channel).at(tmp_2nd_node);
                assert(con_2nd_hnode.m_ringId == hring_id);
                assert(con_2nd_vnode.m_ringId == tgtNode.m_ringId);

                // create path
                if (srcNode.m_csId == con_1st_vnode.m_csId) {
                    srcNode.m_direction = con_1st_vnode.m_port;
                } else {
                    srcNode.m_direction = s_net->m_csList.at(srcNode.m_csId)->calOutputDirection(con_1st_vnode.m_csId);
                }
                if (con_1st_hnode.m_csId == con_2nd_hnode.m_csId) {
                    con_1st_hnode.m_direction = con_2nd_hnode.m_port;
                } else {
                    con_1st_hnode.m_direction = h_net->m_csList.at(con_1st_hnode.m_csId)->calOutputDirection(con_2nd_hnode.m_csId);
                }
                if (con_2nd_vnode.m_csId == tgtNode.m_csId) {
                    con_2nd_vnode.m_direction = tgtNode.m_port;
                } else {
                    con_2nd_vnode.m_direction = d_net->m_csList.at(con_2nd_vnode.m_csId)->calOutputDirection(tgtNode.m_csId);
                }
                std::vector<TRouterNode> path;
                path.clear();
                path.push_back(srcNode);
                path.push_back(std::move(con_1st_vnode));
                path.push_back(std::move(con_1st_hnode));
                path.push_back(std::move(con_2nd_hnode));
                path.push_back(std::move(con_2nd_vnode));
                path.push_back(tgtNode);
                router->m_routerPath.push_back(std::move(path));
                // compute distance
                uint32_t pri_len = 0xffff;
                uint32_t sec_len = 0xffff;
                if (short_sel == 0) {
                    // 1+3 part shortest, 2 part secondary
                    pri_len = s_net->m_pRingConfig->m_shortestLatencyList.at(srcNode.m_csId).at(con_1st_vnode.m_csId);
                    pri_len += d_net->m_pRingConfig->m_shortestLatencyList.at(con_2nd_vnode.m_csId).at(tgtNode.m_csId);
                    sec_len = h_net->m_pRingConfig->m_shortestLatencyList.at(con_1st_hnode.m_csId).at(con_2nd_hnode.m_csId);
                } else if (short_sel == 1) {
                    // total path shortest
                    pri_len = s_net->m_pRingConfig->m_shortestLatencyList.at(srcNode.m_csId).at(con_1st_vnode.m_csId);
                    pri_len += h_net->m_pRingConfig->m_shortestLatencyList.at(con_1st_hnode.m_csId).at(con_2nd_hnode.m_csId);
                    pri_len += d_net->m_pRingConfig->m_shortestLatencyList.at(con_2nd_vnode.m_csId).at(tgtNode.m_csId);
                    sec_len = 0xffff;
                } else {
                    assert(0);
                }
                assert(router->m_priDist.size() == router->m_secDist.size());
                if (router->m_priDist.empty() || pri_len < router->m_priDist.at(router->m_selectId) ||
                    (pri_len == router->m_priDist.at(router->m_selectId) && sec_len < router->m_secDist.at(router->m_selectId))) {
                    router->m_selectId = router->m_priDist.size();
                }
                router->m_priDist.push_back(pri_len);
                router->m_secDist.push_back(sec_len);
                assert(router->m_routerPath.size() == router->m_priDist.size());
                assert(router->m_routerPath.size() == router->m_secDist.size());
            }
        }
    }
}
//=======================================================================================================================
void TMultiRing::generateVringDetourRouter(TRouter *router, uint32_t channel, uint32_t srcid, uint32_t tgtid, TRouterNode srcNode, TRouterNode tgtNode) {
    assert(srcNode.m_ringId != tgtNode.m_ringId);
    assert(isVRing(srcNode.m_ringId) && isVRing(tgtNode.m_ringId));

    uint32_t srcid_mask = srcid & 0xffff;
    uint32_t tgtid_mask = tgtid & 0xffff;
    /*
        allowed path:
        1. src and tgt on adjacent Vring
        2. HA <-> D2D
        3. 3DIO <-> D2D
        */
    bool path_allowed = false;
    static const uint8_t vring_group_map[16] = {
            0, 1, 0, 1, 2, 3, 2, 3,  // 12-19
            4, 5, 4, 5, 6, 7, 6, 7   // 20-27
    };
    if (vring_group_map[srcNode.m_ringId - 12] == vring_group_map[tgtNode.m_ringId - 12]) {
        if ((devTypeByPort(srcid) == chi_interface::HA && devTypeByPort(tgtid) == chi_interface::SLLC_D2D) ||
            (devTypeByPort(tgtid) == chi_interface::HA && devTypeByPort(srcid) == chi_interface::SLLC_D2D)) {
            path_allowed = true;
        }
        if ((devTypeByPort(srcid) == chi_interface::T_3DIO && devTypeByPort(tgtid) == chi_interface::SLLC_D2D) ||
            (devTypeByPort(tgtid) == chi_interface::T_3DIO && devTypeByPort(srcid) == chi_interface::SLLC_D2D)) {
            path_allowed = true;
        }
    }
    if (!path_allowed) return;

    // select 2 Hrings that closest to the D2D_SLLC
    uint32_t mapped_hring_id;
    uint32_t updown_half_id = 0; // 0 means lower half, 1 means upper half
    uint32_t vring_id = srcNode.m_ringId;
    std::vector<uint32_t> hring_forward_group0 = {8, 8};
    std::vector<uint32_t> hring_forward_group1 = {9, 9};
    std::vector<uint32_t> hring_backward_group0 = {11};
    std::vector<uint32_t> hring_backward_group1 = {10};
    if (devTypeByPort(tgtid) == chi_interface::SLLC_D2D) {
        // detour forward
        if (devTypeByPort(srcid) == chi_interface::HA) {
            updown_half_id = (srcid_mask - 0x200) % hring_forward_group0.size();
        }
        else if (devTypeByPort(srcid) == chi_interface::T_3DIO) {
            updown_half_id = ((srcid_mask % 16) / 8) % hring_forward_group0.size(); // 16 3DIO on Vring per top die
        }
        if ((vring_id < 20 && vring_id % 2 == 0) || (vring_id >= 20 && vring_id % 2 == 1)) {
            mapped_hring_id = hring_forward_group0.at(updown_half_id);
        }
        else {
            mapped_hring_id = hring_forward_group1.at(updown_half_id);
        }
    }
    else {
        // detour backward after cross Die
        if ((vring_id < 20 && vring_id % 2 == 0) || (vring_id >= 20 && vring_id % 2 == 1)) {
            mapped_hring_id = hring_backward_group0.at(0);
        }
        else {
            mapped_hring_id = hring_backward_group1.at(0);
        }
    }

    assert(m_connectRingVec.at(channel).at(srcNode.m_ringId).at(mapped_hring_id).size() != 0 && m_connectRingVec.at(channel).at(tgtNode.m_ringId).at(mapped_hring_id).size() != 0);

    router->m_isCanArrived = true;

    TNetwork *s_net = m_ringList.at(srcNode.m_ringId)->m_networkList.at(channel).at(defaultSubChannel);
    TNetwork *d_net = m_ringList.at(tgtNode.m_ringId)->m_networkList.at(channel).at(defaultSubChannel);
    TNetwork *h_net = m_ringList.at(mapped_hring_id)->m_networkList.at(channel).at(defaultSubChannel);

    const auto &con_1st_list = m_connectRingVec.at(channel).at(srcNode.m_ringId).at(mapped_hring_id);
    const auto &con_2nd_list = m_connectRingVec.at(channel).at(mapped_hring_id).at(tgtNode.m_ringId);

    TRouterNode con_1st_vnode, con_1st_hnode, con_2nd_hnode, con_2nd_vnode;
    uint32_t v_dist = UINT32_MAX;
    uint32_t h_dist = UINT32_MAX;
    if (devTypeByPort(tgtid) == chi_interface::SLLC_D2D) {
        for (const TRouterNode &tmp_vnode : con_1st_list) {
            TRouterNode &tmp_hnode = m_connectCsVecMap.at(channel).at(tmp_vnode);
            assert(srcNode.m_ringId == tmp_vnode.m_ringId);
            assert(tmp_hnode.m_ringId == mapped_hring_id);
            uint32_t tmp_dist = s_net->m_pRingConfig->m_shortestLatencyList.at(srcNode.m_csId).at(tmp_vnode.m_csId);
            if (tmp_dist < v_dist) {
                v_dist = tmp_dist;
                con_1st_vnode = tmp_vnode;
                con_1st_hnode = tmp_hnode;
            }
        }
        for (const TRouterNode &tmp_hnode : con_2nd_list) {
            TRouterNode &tmp_vnode = m_connectCsVecMap.at(channel).at(tmp_hnode);
            assert(tmp_hnode.m_ringId == mapped_hring_id);
            assert(tmp_vnode.m_ringId == tgtNode.m_ringId);
            uint32_t tmp_dist = h_net->m_pRingConfig->m_shortestLatencyList.at(con_1st_hnode.m_csId).at(tmp_hnode.m_csId);
            if (tmp_dist < h_dist) {
                h_dist = tmp_dist;
                con_2nd_hnode = tmp_hnode;
                con_2nd_vnode = tmp_vnode;
            }
        }
    } else if (devTypeByPort(srcid) == chi_interface::SLLC_D2D) {
        uint32_t cs_num = s_net->m_pRingConfig->m_nodeNum;
        uint32_t cur_cs = srcNode.m_csId;
        bool rbrg_found = false;
        for (uint32_t i = 0; i < cs_num; i++) {
            // break if this is RBRG to mapped Hring, loop cs_num times at most
            for (const TRouterNode &tmp_vnode : con_1st_list) {
                if (tmp_vnode.m_csId == cur_cs) {
                    rbrg_found = true;
                    con_1st_vnode = tmp_vnode;
                    con_1st_hnode = m_connectCsVecMap.at(channel).at(tmp_vnode);
                    break;
                }
            }
            if (rbrg_found) {
                break;
            }
            // if on Vring 12-19, go cw direction first (CS32 -> CS0); otherwise go cc
            if (srcNode.m_ringId < 20) {
                cur_cs = (cur_cs == cs_num) ? 0 : cur_cs + 1;
            } else {
                cur_cs = (cur_cs == 0) ? cs_num - 1 : cur_cs - 1;
            }
        }
        // reach at the first RBRG to mapped_hring
        assert(rbrg_found);
        // select shortest path on Hring
        uint32_t h_dist = UINT32_MAX;
        for (const TRouterNode &tmp_hnode : con_2nd_list) {
            TRouterNode &tmp_vnode = m_connectCsVecMap.at(channel).at(tmp_hnode);
            uint32_t tmp_dist = h_net->m_pRingConfig->m_shortestLatencyList.at(con_1st_hnode.m_csId).at(tmp_hnode.m_csId);
            if (tmp_dist < h_dist) {
                h_dist = tmp_dist;
                con_2nd_hnode = tmp_hnode;
                con_2nd_vnode = tmp_vnode;
            }
        }
    }
    // create path
    if (srcNode.m_csId == con_1st_vnode.m_csId) {
        srcNode.m_direction = con_1st_vnode.m_port;
    } else {
        srcNode.m_direction = s_net->m_csList.at(srcNode.m_csId)->calOutputDirection(con_1st_vnode.m_csId);
    }
    if (con_1st_hnode.m_csId == con_2nd_hnode.m_csId) {
        con_1st_hnode.m_direction = con_2nd_hnode.m_port;
    } else {
        con_1st_hnode.m_direction = h_net->m_csList.at(con_1st_hnode.m_csId)->calOutputDirection(con_2nd_hnode.m_csId);
    }
    if (con_2nd_vnode.m_csId == tgtNode.m_csId) {
        con_2nd_vnode.m_direction = tgtNode.m_port;
    } else {
        con_2nd_vnode.m_direction = d_net->m_csList.at(con_2nd_vnode.m_csId)->calOutputDirection(tgtNode.m_csId);
    }
    std::vector<TRouterNode> path;
    path.clear();
    path.push_back(srcNode);
    path.push_back(std::move(con_1st_vnode));
    path.push_back(std::move(con_1st_hnode));
    path.push_back(std::move(con_2nd_hnode));
    path.push_back(std::move(con_2nd_vnode));
    path.push_back(tgtNode);
    uint32_t pri_len = d_net->m_pRingConfig->m_shortestLatencyList.at(con_2nd_vnode.m_csId).at(tgtNode.m_csId);
    router->m_routerPath.push_back(std::move(path));
    router->m_priDist.push_back(pri_len);
    router->m_secDist.push_back(UINT32_MAX);
    router->m_vringDetourIdx = router->m_routerPath.size() - 1;
}
//=======================================================================================================================
bool TMultiRing::connectSchedulerBridge(vector<CHIPort *> pChiPort, vector<uint32_t> portId, vector<chi_interface::ENocDeviceType> deviceType) {
    assert(pChiPort.size() == portId.size());
    assert(pChiPort.size() == deviceType.size());

    bool cross_die_bridge = true;
    for (uint32_t i = 0; i < pChiPort.size(); i++) {
        connectDevice(pChiPort.at(i), portId.at(i), 1, deviceType.at(i), cross_die_bridge);
    }

    return true;
}
//=======================================================================================================================
uint32_t TMultiRing::getDistOfRingToTgtPort(uint32_t channel, uint32_t srcRing, uint32_t TgtPort) {
    std::unordered_map<uint32_t, std::vector<uint32_t>>::iterator tgtIter;
    tgtIter = m_portIdToChiId.find(TgtPort);

    if (tgtIter == m_portIdToChiId.end()) {
        //std::cout << "we can not find the TgtId : " << TgtPort << std::endl;
        ESL_LOG_ERRORI(m_debugLogger, "we can not find the TgtId : {:x} ", TgtPort);
        assert(0);
    }

    uint32_t dist = INT_MAX;
    uint32_t conNum = 12;
    // link many Ring. chose a shortest dist of Ring
    for (uint32_t j = 0; j < tgtIter->second.size(); j = j + conNum) {
        uint32_t ringId = tgtIter->second.at(channel * 3 + 0 + j);
        if (m_ringDist.at(channel).at(srcRing).at(ringId) < dist) {
            dist = m_ringDist.at(channel).at(srcRing).at(ringId);
        }
    }
    // assert(dist != INT_MAX);
    return dist;
}

//=======================================================================================================================
void TMultiRing::getThisRingTgtForMultiCast(uint32_t channel, uint32_t srcRing, uint32_t grpNum, const std::vector<std::vector<uint32_t>> *const pTgtList, uint64_t &tgtCs, uint64_t &tgtPort) {
    uint32_t i = 0;
    tgtCs = 0;
    tgtPort = 0;
    for (unsigned i = 0; i < grpNum; i++) {
        for (unsigned j = 0; j < pTgtList->at(i).size(); j++) {
            uint32_t portId = pTgtList->at(i).at(j);

            uint64_t thisPortTgtCs = 0;
            uint64_t thisPortTgtPort = 0;
            uint32_t direction = 0;
            getThisRingTgt(channel, srcRing, 0, portId, thisPortTgtCs, thisPortTgtPort, direction);
            tgtCs = tgtCs | thisPortTgtCs;
            tgtPort = tgtPort | thisPortTgtPort;
        }
    }
}
//=======================================================================================================================
void TMultiRing::clearThisRingTgtCs(uint32_t channel, uint32_t srcRing, uint32_t tgtRing, uint64_t &tgtCs, uint32_t grpNum, std::vector<std::vector<uint32_t>> *pTgtList,
                                    std::vector<std::vector<uint32_t>> *pTxnList, std::vector<std::vector<TSmmuTimeStamp *>> *pTimeStampList, std::vector<std::vector<uint32_t>> *pNewTgtList,
                                    std::vector<std::vector<uint32_t>> *pNewTxnList, std::vector<std::vector<TSmmuTimeStamp *>> *pNewTimeStampList) {
    std::vector<std::vector<uint32_t>> remainderTgt;
    std::vector<std::vector<uint32_t>> remainderTxn;
    std::vector<std::vector<TSmmuTimeStamp *>> remainderStamp;
    remainderTgt.resize(grpNum);
    remainderTxn.resize(grpNum);
    remainderStamp.resize(grpNum);
    tgtCs = 0;
    for (unsigned i = 0; i < grpNum; i++) {
        for (unsigned j = 0; j < pTgtList->at(i).size(); j++) {
            uint32_t portId = pTgtList->at(i).at(j);
            std::unordered_map<uint32_t, vector<uint32_t>>::iterator iter;
            iter = m_portIdToChiId.find(portId);
            assert(iter != m_portIdToChiId.end());
            uint32_t oneChiPortCnt = 12;
            assert(iter->second.size() == oneChiPortCnt || iter->second.at(0 + channel * 3) == iter->second.at(0 + channel * 3 + oneChiPortCnt));
            uint32_t tgtRingId = iter->second.at(0 + channel * 3);
            if (srcRing != tgtRingId && m_ringDist.at(channel).at(tgtRing).at(tgtRingId) < m_ringDist.at(channel).at(srcRing).at(tgtRingId)) {
                // change to tgtRing
                pNewTgtList->at(i).push_back(pTgtList->at(i).at(j));
                pNewTxnList->at(i).push_back(pTxnList->at(i).at(j));
                pNewTimeStampList->at(i).push_back(pTimeStampList->at(i).at(j));
            } else {
                // save in thisRing
                remainderTgt.at(i).push_back(pTgtList->at(i).at(j));
                remainderTxn.at(i).push_back(pTxnList->at(i).at(j));
                remainderStamp.at(i).push_back(pTimeStampList->at(i).at(j));
                uint64_t thisPortTgtCs = 0;
                uint64_t thisPortTgtPort = 0;
                uint32_t direction = 0;
                getThisRingTgt(channel, srcRing, 0, portId, thisPortTgtCs, thisPortTgtPort, direction);
                tgtCs = tgtCs | thisPortTgtCs;
            }
        }
    }
    (*pTgtList).clear();
    *pTgtList = remainderTgt;
    *pTxnList = remainderTxn;
    *pTimeStampList = remainderStamp;
    return;
}
//=======================================================================================================================
void TMultiRing::clearCoreList(uint32_t channel, uint32_t ringId, uint32_t csId, uint32_t port, uint32_t &NewtgtId, uint32_t &NewtxnId, uint64_t &tgtCsList, uint32_t grpNum,
                               std::vector<std::vector<uint32_t>> *pTgtList, std::vector<std::vector<uint32_t>> *pTxnList, std::vector<std::vector<TSmmuTimeStamp *>> *pTimeStampList,
                               std::vector<std::vector<uint32_t>> *pNewTgtList, std::vector<std::vector<uint32_t>> *pNewTxnList, std::vector<std::vector<TSmmuTimeStamp *>> *pNewTimeStampList) {
    std::vector<std::vector<uint32_t>> remainderTgt;
    std::vector<std::vector<uint32_t>> remainderTxn;
    std::vector<std::vector<TSmmuTimeStamp *>> remainderStamp;
    remainderTgt.resize(grpNum);
    remainderTxn.resize(grpNum);
    remainderStamp.resize(grpNum);
    for (unsigned i = 0; i < grpNum; i++) {
        pNewTgtList->at(i).clear();
        pNewTxnList->at(i).clear();
        pNewTimeStampList->at(i).clear();
        for (unsigned j = 0; j < pTgtList->at(i).size(); j++) {
            uint32_t portId = pTgtList->at(i).at(j);
            std::unordered_map<uint32_t, vector<uint32_t>>::iterator iter;
            iter = m_portIdToChiId.find(portId);
            assert(iter != m_portIdToChiId.end());
            uint32_t oneChiPortCnt = 12;
            //assert(iter->second.size() == oneChiPortCnt ||
            //       iter->second.at(0 + channel * 3) == iter->second.at(0 + channel * 3 + oneChiPortCnt));
            uint32_t tgtRingId = iter->second.at(0 + channel * 3);
            assert(iter != m_portIdToChiId.end());
            bool isArrivalTgt = false;
            if (iter->second.size() == oneChiPortCnt) {
                uint32_t tgtRingId = iter->second.at(0 + channel * 3);
                uint32_t tgtCsId = iter->second.at(1 + channel * 3);
                uint32_t tgtPort = iter->second.at(2 + channel * 3);

                if (tgtRingId == ringId && tgtCsId == csId && port == tgtPort) {
                    NewtgtId = portId;
                    ClrBitValue(tgtCsList, tgtCsId);
                    isArrivalTgt = true;
                }
            } else if (iter->second.size() == oneChiPortCnt * 2) {
                uint32_t tgtRingId = iter->second.at(0 + channel * 3);
                uint32_t tgtCsId = iter->second.at(1 + channel * 3);
                uint32_t tgtPort = iter->second.at(2 + channel * 3);
                uint32_t tgtRingId2 = iter->second.at(0 + channel * 3 + oneChiPortCnt);
                uint32_t tgtCsId2 = iter->second.at(1 + channel * 3 + oneChiPortCnt);
                uint32_t tgtPort2 = iter->second.at(2 + channel * 3 + oneChiPortCnt);

                if ((tgtRingId == ringId && tgtCsId == csId && port == tgtPort) || (tgtRingId2 == ringId && tgtCsId2 == csId && port == tgtPort2)) {
                    NewtgtId = portId;
                    ClrBitValue(tgtCsList, tgtCsId);
                    ClrBitValue(tgtCsList, tgtCsId2);
                    isArrivalTgt = true;
                }
            } else {
                assert(0);
            }
            if (isArrivalTgt) {
                // change to new
                NewtgtId = portId;
                NewtxnId = pTxnList->at(i).at(j);
                pNewTgtList->at(i).push_back(pTgtList->at(i).at(j));
                pNewTxnList->at(i).push_back(pTxnList->at(i).at(j));
                pNewTimeStampList->at(i).push_back(pTimeStampList->at(i).at(j));
            } else {
                // save in thisRing
                remainderTgt.at(i).push_back(pTgtList->at(i).at(j));
                remainderTxn.at(i).push_back(pTxnList->at(i).at(j));
                remainderStamp.at(i).push_back(pTimeStampList->at(i).at(j));
            }
        }
    }
    (*pTgtList).clear();
    *pTgtList = remainderTgt;
    *pTxnList = remainderTxn;
    *pTimeStampList = remainderStamp;
    return;
}
//=======================================================================================================================
void TMultiRing::getGoSwapMainRingCs(uint32_t channel, uint32_t srcRing, uint32_t srcCsId, uint64_t &TgtCs, uint64_t &TgtPort, uint32_t &direction) {
    uint32_t firstDistance = 0xff;
    TgtCs = 0;
    TgtPort = 0;
    for (auto tgtRing : m_swapMainRingList) {
        uint32_t dist = m_ringDist.at(channel).at(srcRing).at(tgtRing);
        if (dist != 2) {
            continue;
        }

        for (uint32_t j = 0; j < m_connectRingVec.at(channel).at(srcRing).at(tgtRing).size(); j++) {
            uint32_t thisRing = m_connectRingVec.at(channel).at(srcRing).at(tgtRing).at(j).m_ringId;
            uint32_t thisCs = m_connectRingVec.at(channel).at(srcRing).at(tgtRing).at(j).m_csId;
            uint32_t thisPort = m_connectRingVec.at(channel).at(srcRing).at(tgtRing).at(j).m_port;
            assert(thisRing == srcRing);

            if (firstDistance > m_ringList.at(srcRing)->m_networkList.at(channel).at(defaultSubChannel)->m_pRingConfig->m_shortestLatencyList.at(srcCsId).at(thisCs)) {
                direction = m_ringList.at(srcRing)->m_networkList.at(channel).at(defaultSubChannel)->m_csList.at(srcCsId)->calOutputDirection(thisCs);
                firstDistance = m_ringList.at(srcRing)->m_networkList.at(channel).at(defaultSubChannel)->m_pRingConfig->m_shortestLatencyList.at(srcCsId).at(thisCs);
            }

            SetBitValue(TgtCs, thisCs);
            if (thisPort == DOWN_PORT) {
                SetBitValue(TgtPort, thisCs);
            }
        }
    }
}
//=======================================================================================================================
void TMultiRing::getGoSwapAllRingCs(uint32_t channel, uint32_t srcRing, uint32_t srcCsId, uint64_t &TgtCs, uint64_t &TgtPort, uint32_t &direction) {
    uint32_t firstDistance = 0xff;
    TgtCs = 0;
    TgtPort = 0;
    for (auto tgtRing : m_ringList) {
        uint32_t dist = m_ringDist.at(channel).at(srcRing).at(tgtRing->m_ringId);
        if (dist != 2) {
            continue;
        }

        for (uint32_t j = 0; j < m_connectRingVec.at(channel).at(srcRing).at(tgtRing->m_ringId).size(); j++) {
            uint32_t thisRing = m_connectRingVec.at(channel).at(srcRing).at(tgtRing->m_ringId).at(j).m_ringId;
            uint32_t thisCs = m_connectRingVec.at(channel).at(srcRing).at(tgtRing->m_ringId).at(j).m_csId;
            uint32_t thisPort = m_connectRingVec.at(channel).at(srcRing).at(tgtRing->m_ringId).at(j).m_port;
            assert(thisRing == srcRing);

            if (firstDistance > m_ringList.at(srcRing)->m_networkList.at(channel).at(defaultSubChannel)->m_pRingConfig->m_shortestLatencyList.at(srcCsId).at(thisCs)) {
                direction = m_ringList.at(srcRing)->m_networkList.at(channel).at(defaultSubChannel)->m_csList.at(srcCsId)->calOutputDirection(thisCs);
                firstDistance = m_ringList.at(srcRing)->m_networkList.at(channel).at(defaultSubChannel)->m_pRingConfig->m_shortestLatencyList.at(srcCsId).at(thisCs);
            }

            SetBitValue(TgtCs, thisCs);
            if (thisPort == DOWN_PORT) {
                SetBitValue(TgtPort, thisCs);
            }
        }
    }
}
//=======================================================================================================================
//FIXME:TODO: make it simple
void TMultiRing::getThisRingTgt(uint32_t channel, uint32_t srcRing, uint32_t srcCs, uint32_t TgtportId, uint64_t &TgtCs, uint64_t &TgtPort, uint32_t &direction) {
    TgtCs = 0x0;
    TgtPort = 0x0;
    uint32_t distance = 0xffff;
    std::unordered_map<uint32_t, std::vector<uint32_t>>::iterator tgtIter;
    std::vector<std::unordered_map<uint32_t, std::vector<uint32_t>>::iterator> tgtIterList;

    std::unordered_map<uint32_t, uint32_t>::iterator iterGroupId;
    std::unordered_map<uint32_t, vector<uint32_t>>::iterator iterGroupPort;
    iterGroupId = m_portIdtoGroupId.find(TgtportId);
    if (iterGroupId != m_portIdtoGroupId.end()) {
        iterGroupPort = m_groupIdtoPortIdList.find(iterGroupId->second);
        for (uint32_t index = 0; index < iterGroupPort->second.size(); index++) {
            std::unordered_map<uint32_t, vector<uint32_t>>::iterator iter;
            iter = m_portIdToChiId.find(iterGroupPort->second.at(index));
            if (iter != m_portIdToChiId.end()) {
                tgtIterList.push_back(iter);
            }
        }
    } else {
        tgtIter = m_portIdToChiId.find(TgtportId);
        if (tgtIter == m_portIdToChiId.end()) {
            ESL_LOG_ERRORI(m_debugLogger, "we can not find the TgtId : {:x} ", TgtportId);
            assert(0);
        }
        tgtIterList.push_back(tgtIter);
    }

    uint32_t conNum = 12;
    uint32_t firstDistance = 0xff;
    // tgt and src is same ring.
    for (auto iter : tgtIterList) {
        for (uint32_t j = 0; j < iter->second.size(); j = j + conNum) {
            uint32_t ringId = iter->second.at(channel * 3 + 0 + j);
            uint32_t csId = iter->second.at(channel * 3 + 1 + j);
            uint32_t port = iter->second.at(channel * 3 + 2 + j);

            if (srcRing == ringId) {
                if (firstDistance > m_ringList.at(srcRing)->m_networkList.at(channel).at(defaultSubChannel)->m_pRingConfig->m_shortestLatencyList.at(srcCs).at(csId)) {
                    direction = m_ringList.at(srcRing)->m_networkList.at(channel).at(defaultSubChannel)->m_csList.at(srcCs)->calOutputDirection(csId);
                    firstDistance = m_ringList.at(srcRing)->m_networkList.at(channel).at(defaultSubChannel)->m_pRingConfig->m_shortestLatencyList.at(srcCs).at(csId);
                }

                SetBitValue(TgtCs, csId);
                if (port == DOWN_PORT) {
                    SetBitValue(TgtPort, csId);
                }
                assert(direction <= 4);
            }
        }
    }

    if (firstDistance != 0xff) {
        return;
    }

    //chose dst Ring.
    uint32_t dist = INT_MAX;
    vector<uint32_t> tgtRingList;
    tgtRingList.clear();
    for (auto iter : tgtIterList) {
        for (uint32_t j = 0; j < iter->second.size(); j = j + conNum) {
            uint32_t ringId = iter->second.at(channel * 3 + 0 + j);
            uint32_t csId = iter->second.at(channel * 3 + 1 + j);
            uint32_t port = iter->second.at(channel * 3 + 2 + j);

            if (m_ringDist.at(channel).at(srcRing).at(ringId) < dist) {
                tgtRingList.clear();
                tgtRingList.push_back(ringId);
                dist = m_ringDist.at(channel).at(srcRing).at(ringId);
            } else if (m_ringDist.at(channel).at(srcRing).at(ringId) == dist && dist != INT_MAX) {
                tgtRingList.push_back(ringId);
            }
        }
    }

    assert(tgtRingList.size() != 0 && "there is no way from srcRing to DstRing!");

    for (uint32_t i = 0; i < tgtRingList.size(); i++) {
        //uint32_t tgtRing = tgtRingList.at(i);
        for (uint32_t tgtRing : m_ringToRingNextRing.at(channel).at(srcRing).at(tgtRingList.at(i))) {
            for (uint32_t j = 0; j < m_connectRingVec.at(channel).at(srcRing).at(tgtRing).size(); j++) {
                uint32_t thisRing = m_connectRingVec.at(channel).at(srcRing).at(tgtRing).at(j).m_ringId;
                uint32_t thisCs = m_connectRingVec.at(channel).at(srcRing).at(tgtRing).at(j).m_csId;
                uint32_t thisPort = m_connectRingVec.at(channel).at(srcRing).at(tgtRing).at(j).m_port;
                assert(thisRing == srcRing);

                if (m_ringList.at(srcRing)->m_networkList.at(channel).at(defaultSubChannel)->m_pRingConfig->m_shortestLatencyList.at(srcCs).at(thisCs) < distance) {
                    distance = m_ringList.at(srcRing)->m_networkList.at(channel).at(defaultSubChannel)->m_pRingConfig->m_shortestLatencyList.at(srcCs).at(thisCs);
                    direction = m_ringList.at(srcRing)->m_networkList.at(channel).at(defaultSubChannel)->m_csList.at(srcCs)->calOutputDirection(thisCs);
                }

                SetBitValue(TgtCs, thisCs);
                if (thisPort == DOWN_PORT) {
                    SetBitValue(TgtPort, thisCs);
                }
            }
        }
    }
}
//=======================================================================================================================
void TMultiRing::expandTgtAllCsByDevType(uint32_t channel, uint32_t ringId,
                                         chi_interface::ENocDeviceType devType,
                                         uint64_t &tgtAllCs, uint64_t &tgtPort) {
    const uint32_t conNum = 12;       // 每环连接 4通道×3字段
    const uint32_t perChannel = 3;
    for (const auto &kv : m_portIdToChiId) {
        if (devTypeByPort(kv.first) != devType) continue;
        const std::vector<uint32_t> &info = kv.second;
        for (uint32_t j = 0; j < info.size(); j += conNum) {
            uint32_t ring = info.at(channel * perChannel + 0 + j);
            uint32_t cs   = info.at(channel * perChannel + 1 + j);
            uint32_t port = info.at(channel * perChannel + 2 + j);
            if (ring == ringId) {
                SetBitValue(tgtAllCs, cs);
                if (port == DOWN_PORT) SetBitValue(tgtPort, cs);
            }
        }
    }
}
//=======================================================================================================================
void TMultiRing::expandTgtAllCsBy3DioTopDie(uint32_t channel, uint32_t ringId, uint32_t tgtTopDieId,
                                             uint64_t &tgtAllCs, uint64_t &tgtPort) {
    // 收集连接到 tgtTopDieId 的所有 3DIO masked portId
    std::unordered_set<uint32_t> dioPortSet = m_pSocCfg->m_pDaw->get3DioPortIdsByTopDie(tgtTopDieId);
    if (dioPortSet.empty()) return;
    const uint32_t conNum = 12;       // 每环连接 4通道×3字段
    const uint32_t perChannel = 3;
    for (const auto &kv : m_portIdToChiId) {
        if (devTypeByPort(kv.first) != chi_interface::T_3DIO) continue;
        // m_3DioPerBottomDiePortList 存的是 masked portId；用 getPortId 取 kv.first 的端口部分比较
        if (dioPortSet.find(m_pSocCfg->m_pDaw->getPortId(kv.first)) == dioPortSet.end()) continue;
        const std::vector<uint32_t> &info = kv.second;
        for (uint32_t j = 0; j < info.size(); j += conNum) {
            uint32_t ring = info.at(channel * perChannel + 0 + j);
            uint32_t cs   = info.at(channel * perChannel + 1 + j);
            uint32_t port = info.at(channel * perChannel + 2 + j);
            if (ring == ringId) {
                SetBitValue(tgtAllCs, cs);
                if (port == DOWN_PORT) SetBitValue(tgtPort, cs);
            }
        }
    }
}
//=======================================================================================================================
bool TMultiRing::isSllcSpecialSecSwap(uint32_t channel, uint32_t localDiePortId, uint32_t ringId, uint32_t &tgtId, bool &isTgtSllcRing) {
    std::unordered_map<uint32_t, uint32_t>::iterator iterGroupId;
    std::unordered_map<uint32_t, vector<uint32_t>>::iterator iterGroupPort;

    if (m_sllcSpecialSecSwapGroup.find(localDiePortId) != m_sllcSpecialSecSwapGroup.end()) {
        iterGroupId = m_portIdtoGroupId.find(localDiePortId);
        if (iterGroupId != m_portIdtoGroupId.end()) {
            iterGroupPort = m_groupIdtoPortIdList.find(iterGroupId->second);
            for (uint32_t index = 0; index < iterGroupPort->second.size(); index++) {
                std::unordered_map<uint32_t, vector<uint32_t>>::iterator iter;
                iter = m_portIdToChiId.find(iterGroupPort->second.at(index));
                if (iter != m_portIdToChiId.end() && (iter->second.at(channel * 3 + 0) == ringId)) {
                    isTgtSllcRing = true;
                    tgtId = iterGroupPort->second.at(index);
                    return true;
                }
            }
        } else {
            return true;
        }
    }

    return false;
}
//=======================================================================================================================
uint32_t TMultiRing::getRingIdFromPortId(uint32_t portId) {
    auto iter = m_portIdToChiId.find(portId);
    assert(iter != m_portIdToChiId.end());
    uint32_t channelInfoSize = 3;
    uint32_t channelRingIdIndex = 0;
    return iter->second.at(Dat_CHANNEL * channelInfoSize + channelRingIdIndex);  //FIXME: 2Rings? //TODO: why use data?
}
//=======================================================================================================================
uint32_t TMultiRing::getCsIdFromPortId(uint32_t portId) {
    auto iter = m_portIdToChiId.find(portId);
    if (iter == m_portIdToChiId.end()) {
        return false;
    }
    uint32_t channelInfoSize = 3;
    uint32_t channelCsIdIndex = 1;
    return iter->second.at(Dat_CHANNEL * channelInfoSize + channelCsIdIndex);  //FIXME: 2Rings?
}

bool TMultiRing::isPortConnectToRing(uint32_t portId, uint32_t ringId) {
    auto iter = m_portIdToChiId.find(portId);
    assert(iter != m_portIdToChiId.end());
    uint32_t channelInfoSize = 3;
    for (uint32_t i = 0; i < iter->second.size(); i += channelInfoSize) {
        if (iter->second.at(i) == ringId) {
            return true;
        }
    }
    return false;
}
//=======================================================================================================================
chi_interface::ENocDeviceType TMultiRing::convertDeviceType(std::string DeviceName) {
    chi_interface::ENocDeviceType DeviceType;
    if (DeviceName == "AIC") {
        DeviceType = chi_interface::AIC;
    } else if (DeviceName == "COC") {
        DeviceType = chi_interface::COC;
    } else if (DeviceName == "HA") {
        DeviceType = chi_interface::HA;
    } else if (DeviceName == "D2D_SLLC") {
        DeviceType = chi_interface::SLLC_D2D;
    } else if (DeviceName == "D2U_SLLC") {
        DeviceType = chi_interface::SLLC_D2U;
    } else if (DeviceName == "3DIO") {
        DeviceType = chi_interface::T_3DIO;
    } else {
        DeviceType = chi_interface::NORMAL;
    }
    return DeviceType;
}
//=======================================================================================================================
void TMultiRing::print_perf_log() {
    for (const auto &ring : m_ringList) {
        for (const auto &n_list : ring->m_networkList) {
            for (const auto &network : n_list) {
                network->print_perf_log();
            }
        }
    }
}
//=======================================================================================================================
// inter-sllc LP: 按 portId 取该 port 对接的 NI 指针列表 (扁平化所有 channel/sub_channel)
// 通过扫描 m_bridgeList 匹配 m_portId 实现。
std::vector<TNetworkInterfaceBase*> TMultiRing::getNisByPortId(uint32_t portId) const {
    std::vector<TNetworkInterfaceBase*> result;
    for (const auto& bridge : m_bridgeList) {
        if (bridge && bridge->m_portId == portId) {
            // TBridge::NIs 维度: 1d=NI port, 2d=channel, 3d=sub_channel
            for (const auto& niPort : bridge->NIs) {
                for (const auto& chn : niPort) {
                    for (const auto& ni : chn) {
                        if (ni) result.push_back(ni);
                    }
                }
            }
        }
    }
    return result;
}
//=======================================================================================================================
} /* namespace totem_v2_chi_ring */
//=======================================================================================================================

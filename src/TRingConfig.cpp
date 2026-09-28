/* $$$!!Warning: Huawei key information asset. No spread without permission.$$$ */
/* CODEMARK:RKeR1B8WMAfemkt1tTDGp4eOEddgxKn4NOPmdw0w+6Q3n1pxgDEX+kGBiRV20e1NKuLwOh60qWwx
7DOUvTqsDvrq/dE8ffW/PWwRCL3YmtlMyfxpAUih8AM/wLP033RA1IpTc25Ez5kBG4blUNBIrpC7
7EVMlh5UuysAQO4V7rvlBloo1nKXHiirVqsytCRI4VItwyJS/YGlrUhoHE3JEhOW+hdeq/ulNioP
pfCpOpCeGZ21kA0pTHPBkuEgIbKAbrPjM+ca8oVSLDpbQqHmfSd+2O7yQpud6hn2Ro6fnSqbYuwN
jlR0rx0FpB+O9/Oh# */
/* $$$!!Warning: Deleting or modifying the preceding information is prohibited.$$$ */
//======================================================================================================================
/*
 * TRingConfig.cpp
 *
 *   Author  : h00425264
 * Created on: Apr 29, 2020
 */
//======================================================================================================================
#include "TRingConfig.h"

#include "TCsConfig.h"
#include "TPortConfig.h"
#include "TStringTool.hpp"
#include "chi_common.h"
#include "common.h"
//======================================================================================================================
namespace totem_v2_chi_ring {
//======================================================================================================================
TRingConfig::TRingConfig(std::string cfgFileName, chi_interface::TSocCfg *pSocCfg, std::string channel) : m_pSocCfg(pSocCfg), m_channel(channel) {
    reset();

    readConfigFile(m_pSocCfg->m_cfgPath + "ring_cfg/Network_parameter_common.csv", false);
    readConfigFile(cfgFileName, false);
    channel.erase(remove_if(channel.begin(), channel.end(), ::isdigit), channel.end());  //remove Rsp0's 0 to Rsp
    readConfigFile(cfgFileName + "_" + channel, false);

    generateCsConfig();
}
//======================================================================================================================
TRingConfig::~TRingConfig() {
    for (uint32_t i = 0; i < m_nodeNum; i++) {
        if (m_csConfigList.at(i) != nullptr) {
            delete m_csConfigList.at(i);
            m_csConfigList.at(i) = nullptr;
        }
    }
}
//======================================================================================================================
void TRingConfig::printConfig() {}
//======================================================================================================================
void TRingConfig::readConfigFile(std::string cfgFileName, bool fileMustExist) {
    std::ifstream infile(cfgFileName.c_str());
    std::string line;
    std::vector<std::string> inputs;
    TStringTool stringTool;
    stringTool.AddSplitToken("()");

    if ((m_pSocCfg->m_cfgPath + "ring_cfg/Network_parameter_common.csv") == cfgFileName) {
        if (!infile.good()) {
            std::cout << "No Network common configure file !" << std::endl;
            return;
        }
    } else if (!infile.good()) {
        if (fileMustExist) {
            exit(0);
        }
    }

    while (std::getline(infile, line)) {
        inputs = stringTool.split(line);
        if (inputs.size() == 0) {
            continue;
        }

        std::string key = inputs.at(0);

        if (key == "CS_NUM") {
            m_nodeNum = stringTool.to<uint32_t>(inputs.at(1));

            assert(m_nodeNum <= 64 && "m_tgtCs and m_tgtport of NetworkFlit is uint64_t.");

            m_topologyGraphList.resize(m_nodeNum);
            m_neighboringPortMapList.resize(m_nodeNum);
            m_specialRouteTableList.resize(m_nodeNum);
            m_routeTableList.resize(m_nodeNum);
            m_linkLatencyList.resize(m_nodeNum);

            m_isRingInnerPort.resize(m_nodeNum);
            m_csIdToPosIdList.resize(m_nodeNum);

            m_csUturnList.clear();
            m_csUturnList.resize(m_nodeNum);

            for (uint32_t i = 0; i < m_nodeNum; i++) {
                m_topologyGraphList.at(i).resize(m_nodeNum, INFINITE_LATENCY);
                m_topologyGraphList.at(i).at(i) = 0;

                m_isRingInnerPort.at(i).resize(TOTAL_PORT_NUM, false);
                m_linkLatencyList.at(i).resize(TOTAL_PORT_NUM, 1);
            }
        } else if (key == "Node_list") {
            m_nodeIdList.clear();

            for (uint32_t i = 1; i < inputs.size(); i++) {
                m_nodeIdList.push_back(stringTool.to<uint32_t>(inputs.at(i)));
                assert(stringTool.to<uint32_t>(inputs[i]) < m_nodeNum && "the node id should be from 0 to Node_NUM-1 ");
                m_csIdToPosIdList.at(stringTool.to<uint32_t>(inputs.at(i))) = i - 1;
            }
        } else if (key == "Topology") {
            if (inputs.size() >= 2 && (inputs.at(1) == "HalfRing" || inputs.at(1) == "FullRing")) {
                uint32_t nodeCnt = m_nodeIdList.size();
                uint32_t checkNode = nodeCnt - 1;

                if (inputs.at(1) == "FullRing") {
                    checkNode = nodeCnt;
                    m_topology = FullRing;
                } else {
                    m_topology = HalfRing;
                }

                for (int i = 0; i < checkNode; i++) {
                    uint32_t srcCs = m_nodeIdList.at(i);
                    uint32_t srcPort = 1;
                    uint32_t dstCs = m_nodeIdList.at((i + 1) % nodeCnt);  //From last node to first connect in Full Ring
                    uint32_t dstPort = 0;
                    uint32_t latency = 1;
                    m_topologyGraphList.at(srcCs).at(dstCs) = latency;
                    m_topologyGraphList.at(dstCs).at(srcCs) = latency;

                    m_neighboringPortMapList.at(srcCs)[dstCs] = srcPort;
                    m_neighboringPortMapList.at(dstCs)[srcCs] = dstPort;

                    m_neighboringPortMapList.at(srcCs)[srcCs] = 0;  //self mapping to port 0: left direction
                    m_neighboringPortMapList.at(dstCs)[dstCs] = 0;

                    m_linkLatencyList.at(srcCs).at(srcPort) = latency;
                    m_linkLatencyList.at(dstCs).at(dstPort) = latency;
                }
            }
        } else if (key == "singleDirAddLink")  //singleDirectionAddLink
        {
            assert(inputs.size() % 2 == 1);
            for (uint32_t i = 1; i < inputs.size(); i = i + 2) {
                uint32_t cs = stringTool.to<uint32_t>(inputs.at(i));
                uint32_t direction = stringTool.to<uint32_t>(inputs.at(i + 1));
                assert(cs < m_nodeNum && direction < HIGHWAY_DIRECTION_NUM);
                m_linkLatencyList.at(cs).at(direction)++;
            }
        } else if (key == "Link") {
            assert("CS" == inputs.at(1));
            uint32_t srcCs = stringTool.to<uint32_t>(inputs.at(2));
            uint32_t srcPort = stringTool.to<uint32_t>(inputs.at(3));
            assert("CS" == inputs.at(4));
            uint32_t dstCs = stringTool.to<uint32_t>(inputs.at(5));
            uint32_t dstPort = stringTool.to<uint32_t>(inputs.at(6));
            uint32_t latency = stringTool.to<uint32_t>(inputs.at(7));
            uint32_t weighted_latency = 0;
            if (inputs.size() == 9) {
                weighted_latency = stringTool.to<uint32_t>(inputs.at(8));
            }

            auto src_iter = find(m_nodeIdList.begin(), m_nodeIdList.end(), srcCs);
            auto dst_iter = find(m_nodeIdList.begin(), m_nodeIdList.end(), dstCs);

            if (src_iter + 1 == dst_iter || dst_iter + 1 == src_iter ||
                (m_topology == FullRing && (dst_iter - src_iter + 1 == m_nodeIdList.size() || src_iter - dst_iter + 1 == m_nodeIdList.size()))) {
                if (inputs.size() == 9) {
                    m_topologyGraphList.at(srcCs).at(dstCs) = weighted_latency;
                    m_topologyGraphList.at(dstCs).at(srcCs) = weighted_latency;
                } else {
                    m_topologyGraphList.at(srcCs).at(dstCs) = latency;
                    m_topologyGraphList.at(dstCs).at(srcCs) = latency;
                }
            } else  //cut-through path, two extra cycles are required
            {
                if (inputs.size() == 9) {
                    m_topologyGraphList.at(srcCs).at(dstCs) = weighted_latency + 2;
                    m_topologyGraphList.at(dstCs).at(srcCs) = weighted_latency + 2;
                } else {
                    m_topologyGraphList.at(srcCs).at(dstCs) = latency + 2;
                    m_topologyGraphList.at(dstCs).at(srcCs) = latency + 2;
                }
                m_isRingInnerPort.at(srcCs).at(srcPort) = true;
                m_isRingInnerPort.at(dstCs).at(dstPort) = true;
            }
            m_neighboringPortMapList.at(srcCs)[dstCs] = srcPort;
            m_neighboringPortMapList.at(dstCs)[srcCs] = dstPort;
            m_linkLatencyList.at(srcCs).at(srcPort) = latency;
            m_linkLatencyList.at(dstCs).at(dstPort) = latency;
        } else if (key == "Special_Routing") {
            for (uint32_t i = 1; i < inputs.size(); i = i + 4) {
                assert(inputs.at(i) == "CS");
                uint32_t csId = stringTool.to<uint32_t>(inputs.at(i + 1));
                uint32_t dstId = stringTool.to<uint32_t>(inputs.at(i + 2));
                uint32_t outputPort = stringTool.to<uint32_t>(inputs.at(i + 3));
                m_specialRouteTableList.at(csId)[dstId] = outputPort;
            }
        } else if (key == "NodesInsertInterRingSlot") {
            for (uint32_t i = 1; i < inputs.size(); i++) {
                m_nodeInsertInterRingSlotList.push_back(stringTool.to<uint32_t>(inputs[i]));
            }
        } else if (key == "NodesInterRingCrossing") {
            for (uint32_t i = 1; i < inputs.size(); i++) {
                m_nodeInterRingCrossingList.push_back(stringTool.to<uint32_t>(inputs[i]));
            }
        } else if (key == "reservedChangeRingSlot") {
            m_reservedChangeRingSlotEn = stringTool.to<bool>(inputs.at(1));
        } else if (key == "justCcRingSlot") {
            m_halfRingJustCCSlotFalg = stringTool.to<bool>(inputs.at(1));
        } else if (key == "reservedChangeRingSlotNum") {
            m_changeRingSlotNum = stringTool.to<uint32_t>(inputs.at(1));
        } else if (key == "Change_Ring_Slot_For_Me") {
            for (uint32_t i = 1; i < inputs.size(); i++) {
                m_changeRingSlotForMeList.push_back(stringTool.to<uint32_t>(inputs[i]));

                assert(string_to_int(inputs[i]) < m_nodeNum && "Change_Ring_Slot_For_Me !! the node id should be from 0 to Node_NUM-1 ");
            }
        } else if (key == "Change_Ring_Slot_For_Ring") {
            m_changeRingSlotForRingIdList.push_back(stringTool.to<uint32_t>(inputs[1]));
            std::vector<uint32_t> csIdList;
            csIdList.clear();
            for (uint32_t i = 2; i < inputs.size(); i++) {
                csIdList.push_back(stringTool.to<uint32_t>(inputs[i]));

                assert(string_to_int(inputs[i]) < m_nodeNum && "Change_Ring_Slot_For_Ring !! the node id should be from 0 to Node_NUM-1 ");
            }
            m_changeRingSlotForRingList.push_back(csIdList);
            assert(m_changeRingSlotForRingIdList.size() == m_changeRingSlotForRingList.size());
        } else if (key == "Change_Ring_Slot") {
            for (uint32_t i = 1; i < inputs.size(); i++) {
                m_changeRingSlotList.push_back(stringTool.to<uint32_t>(inputs[i]));

                assert(string_to_int(inputs[i]) < m_nodeNum && "Change_Ring_Slot !! the node id should be from 0 to Node_NUM-1 ");
            }
        } else if (key == "Change_Ring_Pa_Slot") {
            for (uint32_t i = 1; i < inputs.size(); i++) {
                m_changeRingPaSlotList.push_back(stringTool.to<uint32_t>(inputs[i]));

                assert(string_to_int(inputs[i]) < m_nodeNum && "Change_Ring_Slot !! the node id should be from 0 to Node_NUM-1 ");
            }
        } else if (key == "Change_Ring_Sllc_Slot") {
            for (uint32_t i = 1; i < inputs.size(); i++) {
                m_changeRingSllcSlotList.push_back(stringTool.to<uint32_t>(inputs[i]));

                assert(string_to_int(inputs[i]) < m_nodeNum && "Change_Ring_Slot !! the node id should be from 0 to Node_NUM-1 ");
            }
        } else if (key == "Change_Ring_3DIO_Slot") {
            for (uint32_t i = 1; i < inputs.size(); i++) {
                m_changeRing3DIOSlotList.push_back(stringTool.to<uint32_t>(inputs[i]));

                assert(string_to_int(inputs[i]) < m_nodeNum && "Change_Ring_Slot !! the node id should be from 0 to Node_NUM-1 ");
            }
        } else if (key == "Change_Ring_cpu_Slot") {
            for (uint32_t i = 1; i < inputs.size(); i++) {
                m_changeRingCpuSlotList.push_back(stringTool.to<uint32_t>(inputs[i]));

                assert(string_to_int(inputs[i]) < m_nodeNum && "Change_Ring_Slot !! the node id should be from 0 to Node_NUM-1 ");
            }
        } else if (key == "etagReserveCycle") {
            m_etagReserveCycle = stringTool.to<uint32_t>(inputs.at(1));
        } else if (key == "etagFcEn") {
            m_etagFcEn = inputs.size() > 1 && inputs.at(1) == "true";
        } else if (key == "etagUarch") {
            m_etagUarch = inputs.size() > 1 && inputs.at(1) == "true";
        } else if (key == "etagMaxReserveSlots") {
            m_etagMaxReserveSlots = std::max<uint32_t>(1, stringTool.to<uint32_t>(inputs.at(1)));
        } else if (key == "etagFcWindow") {
            m_etagFcWindow = std::max<uint32_t>(1, stringTool.to<uint32_t>(inputs.at(1)));
        } else if (key == "etagFcLevel") {
            m_etagFcLevel.clear();
            for (uint32_t i = 1; i < inputs.size(); ++i)
                m_etagFcLevel.push_back(stringTool.to<uint32_t>(inputs.at(i)));
        } else if (key == "UturnConnect") {
            for (uint32_t i = 1; i < inputs.size(); i = i + 2) {
                assert(inputs.at(i) == "CS");
                uint32_t csId = stringTool.to<uint32_t>(inputs.at(i + 1));
                m_csUturnList.at(csId) = true;
            }
        } else if (key == "sta_leaf_tag_cc_cs") {
            for (uint32_t i = 1; i < inputs.size(); i++) {
                uint32_t cs_id = stringTool.to<uint32_t>(inputs.at(i));
                m_sta_leaf_tag_cc_cs.push_back(cs_id);
            }
        } else if (key == "sta_leaf_tag_cw_cs") {
            for (uint32_t i = 1; i < inputs.size(); i++) {
                uint32_t cs_id = stringTool.to<uint32_t>(inputs.at(i));
                m_sta_leaf_tag_cw_cs.push_back(cs_id);
            }
        } else if (key == "dyn_leaf_tag_en") {
            m_dyn_leaf_tag_en = stringTool.to<bool>(inputs.at(1));
        } else if (key == "dyn_leaf_tag_monitor_window") {
            m_dyn_leaf_tag_monitor_window = stringTool.to<uint32_t>(inputs.at(1));
        } else if (key == "dyn_leaf_tag_num") {
            for (uint32_t i = 1; i < inputs.size(); i++) {
                uint32_t tag_num = stringTool.to<uint32_t>(inputs.at(i));
                m_dyn_leaf_tag_num.push_back(tag_num);
            }
        } else if (key == "dyn_leaf_tag_th") {
            for (uint32_t i = 1; i < inputs.size(); i++) {
                uint32_t tag_th = stringTool.to<uint32_t>(inputs.at(i));
                m_dyn_leaf_tag_th.push_back(tag_th);
            }
        } else if(key == "flowCtrl_En")
        {
            m_flowCtrl_en = stringTool.to<bool>(inputs.at(1));
        }
        else if(key == "flowCtrlLevel")
        {
            m_flowCtrlLevel.clear();
            for(uint32_t i = 1; i < inputs.size(); i++)
            {
                m_flowCtrlLevel.push_back(stringTool.to<uint32_t>(inputs.at(i)));
            }
        }
        else if(key == "flowCtrlWindow")
        {
            m_flowCtrlWindow = stringTool.to<uint32_t>(inputs.at(1));
        }
        else if(key == "flowCtrlTimeoutLine")
        {
            m_flowCtrlTimeOutLine = stringTool.to<uint32_t>(inputs.at(1));
        }
        else if(key == "flowCtrlSpreadCnt")
        {
            m_flowCtrlSpreadCnt = stringTool.to<uint32_t>(inputs.at(1));
        }
        else if(key == "flowCtrl_Static_Rate")
        {
            m_flowCtrlStaticRate = stringTool.to<uint32_t>(inputs.at(1));
        }
        else if(key == "flowCtrl_Static_CS")
        {
            m_flowCtrlStaticCs.push_back(stringTool.to<uint64_t>(inputs.at(1)));
            m_flowCtrlStaticCs.push_back(stringTool.to<uint64_t>(inputs.at(2)));
        }
        else if(key == "flowCtrl_Credit")
        {
            m_flowCtrlCredit = stringTool.to<uint32_t>(inputs.at(1));
        }
        else {
            std::string infoStr = "in config File, we can't know key! key = " + key + " in " + cfgFileName;
            std::cout << infoStr << std::endl;
            // assert(0);
        }
    }
    infile.close();
}
//======================================================================================================================
bool TRingConfig::convertPortName(const string name, uint32_t &port_id) {
    if (name == "UP_PORT" || name == "UP") {
        port_id = UP_PORT;
    } else if (name == "DOWN_PORT" || name == "DOWN") {
        port_id = DOWN_PORT;
    } else if (name == "SIDE_PORT" || name == "SIDE") {
        port_id = SIDE_PORT;
    } else if (is_number(name)) {
        port_id = string_to_int(name);
    } else {
        return false;
    }
    return true;
}
//======================================================================================================================
void TRingConfig::generateCsConfig() {
    m_csConfigList.resize(m_nodeNum);
    uint32_t leftNode = m_nodeIdList.at(0);
    uint32_t rightNode = m_nodeIdList.at(m_nodeNum - 1);

    FloyedShortestPath(m_topologyGraphList, m_nextNodeList, m_shortestLatencyList);

    for (uint32_t i = 0; i < m_nodeNum; i++) {
        m_csConfigList.at(i) = new TCsConfig(m_channel, m_pSocCfg);

        m_csConfigList.at(i)->setCsId(i);

        if (m_topology == FullRing) {
            m_csConfigList.at(i)->setcircleDirection(m_csIdToPosIdList.at(i) % 2);
        } else {
            if (m_shortestLatencyList.at(i).at(leftNode) < m_shortestLatencyList.at(i).at(rightNode)) {
                m_csConfigList.at(i)->setcircleDirection(0);
            } else {
                m_csConfigList.at(i)->setcircleDirection(1);
            }
        }

        m_csConfigList.at(i)->setLatency(LEFT_PORT, m_linkLatencyList.at(i).at(LEFT_PORT));
        m_csConfigList.at(i)->setLatency(RIGHT_PORT, m_linkLatencyList.at(i).at(RIGHT_PORT));

        m_csConfigList.at(i)->setRingConfig(this);
        m_csConfigList.at(i)->setUturnCs(m_csUturnList.at(i));
    }

    if (m_topology == HalfRing) {
        m_csConfigList.at(m_nodeIdList.at(0))->m_isEndPointNode = true;
        m_csConfigList.at(m_nodeIdList.at(0))->m_singleDirection = RIGHT_PORT;
        m_csConfigList.at(m_nodeIdList.at(m_nodeNum - 1))->m_isEndPointNode = true;
        m_csConfigList.at(m_nodeIdList.at(m_nodeNum - 1))->m_singleDirection = LEFT_PORT;
    }

    for (uint32_t i = 0; i < m_nodeIdList.size(); i++) {
        uint32_t srcCsId = m_nodeIdList.at(i);

        m_neighboringPortMapList.at(srcCsId)[srcCsId] = m_csConfigList.at(i)->m_circleDirection;
        //construct routing table based on the shortest path
        for (uint32_t j = 0; j < m_nodeIdList.size(); j++) {
            uint32_t destCsId = m_nodeIdList.at(j);
            m_csConfigList.at(srcCsId)->setrouteTable(destCsId, m_neighboringPortMapList.at(srcCsId)[m_nextNodeList[srcCsId][destCsId]]);
            assert(m_neighboringPortMapList.at(srcCsId)[m_nextNodeList[srcCsId][destCsId]] <= SIDE_PORT);
            assert(m_csConfigList.at(srcCsId)->m_csId == srcCsId);
        }

        //changed the routing table based on special routing table
        for (uint32_t j = 0; j < m_nodeIdList.size(); j++) {
            uint32_t destCsId = m_nodeIdList.at(j);
            if (m_specialRouteTableList.at(srcCsId).find(destCsId) != m_specialRouteTableList.at(srcCsId).end()) {
                m_csConfigList.at(srcCsId)->setrouteTable(destCsId, m_specialRouteTableList.at(srcCsId)[destCsId]);
                assert(m_specialRouteTableList.at(srcCsId)[destCsId] <= SIDE_PORT);
            }
        }
    }

    assert(m_oneCycleLatency < 200);
    if (m_topology == HalfRing) {
        for (uint32_t i = 1; i < m_nodeIdList.size(); i++) {
            uint32_t src = m_nodeIdList.at(i - 1);
            uint32_t dst = m_nodeIdList.at(i);
            assert(m_topologyGraphList.at(src).at(dst) < 200);
            m_oneCycleLatency += m_topologyGraphList.at(src).at(dst);
        }
        m_oneCycleLatency = m_oneCycleLatency * 2 + 2;  //2 extra at the 2 endpoints
    } else if (m_topology == FullRing) {
        for (uint32_t i = 0; i < m_nodeIdList.size(); i++) {
            uint32_t nodeId = m_nodeIdList.at(i);
            assert(m_linkLatencyList.at(nodeId).at(0) < 200);
            m_oneCycleLatency += m_linkLatencyList.at(nodeId).at(LEFT_PORT);
        }
        // m_oneCycleLatency = m_oneCycleLatency + m_topologyGraphList.at(m_nodeIdList.at(0)).at(m_nodeIdList.at(m_nodeIdList.size()-1));
    } else {
        assert(0);
    }

    assert(m_oneCycleLatency % 2 == 0);
    assert(m_oneCycleLatency < 200);
}
//======================================================================================================================
void TRingConfig::reset() {
    m_nodeNum = 0;
    m_oneCycleLatency = 0;

    m_nodeIdList.clear();
    m_csIdToPosIdList.clear();
    m_nodeInsertInterRingSlotList.clear();
    m_nodeInterRingCrossingList.clear();

    m_topologyGraphList.clear();

    m_nextNodeList.clear();

    m_linkLatencyList.clear();

    m_neighboringPortMapList.clear();

    m_specialRouteTableList.clear();
    m_routeTableList.clear();
    m_shortestLatencyList.clear();

    m_isRingInnerPort.clear();

    m_topology = HalfRing;
    m_changeRingSlotNum = 2;

    m_csConfigList.clear();
    m_reservedChangeRingSlotEn = false;
    m_halfRingJustCCSlotFalg = false;
    m_changeRingSlotForMeList.clear();
    m_changeRingSlotForRingList.clear();
    m_changeRingSlotList.clear();
    m_changeRingSllcSlotList.clear();
    m_changeRing3DIOSlotList.clear();
    m_changeRingPaSlotList.clear();
    m_changeRingCpuSlotList.clear();
    m_csUturnList.clear();

    m_sta_leaf_tag_cc_cs.clear();
    m_sta_leaf_tag_cw_cs.clear();

    m_dyn_leaf_tag_en = false;
    m_dyn_leaf_tag_monitor_window = 0;
    m_dyn_leaf_tag_th.clear();
    m_dyn_leaf_tag_num.clear();

    // flow ctrl begin
    m_flowCtrl_en = false;
    m_etagFcEn = false;
    m_etagUarch = false;
    m_etagMaxReserveSlots = 1;
    m_etagFcWindow = 64;
    m_etagFcLevel.clear();
    m_flowCtrlLevel.clear();
    m_flowCtrlWindow = 64;
    m_flowCtrlTimeOutLine = 128;
    m_flowCtrlStaticRate = 128;
    m_flowCtrlStaticCs.clear();
    m_flowCtrlCredit = uint32_t(-1);
    // flow ctrl end
}
//======================================================================================================================
} /* namespace totem_v2_chi_ring */
//======================================================================================================================

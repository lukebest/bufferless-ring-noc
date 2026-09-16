// External stimulus and observation only. The imported include/ and src/ are unchanged.
#include "TMultiRing.h"
#include "TRing.h"
#include "TNetwork.h"
#include "TCrossStation.h"
#include "TCsHighWay.h"
#include "TNetworkInterface.h"
#include "TBridge.h"
#include "TRingConfig.h"
#include "ChiModule.h"
#include <algorithm>
#include <array>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <map>
#include <memory>
#include <set>
#include <sstream>
#include <stdexcept>

namespace fs = std::filesystem;
using namespace totem_v2_chi_ring;
using chi_public_modules::ChiModule;
using chi_interface::CHIReqInfo;

static void require(bool ok, const std::string& why) {
    if (!ok) throw std::runtime_error(why);
}
static std::string read_text(const fs::path& p) {
    std::ifstream in(p);
    require(bool(in), "Cannot read " + p.string());
    return {std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>()};
}
static std::string json_string(const std::string& s) {
    std::ostringstream out; out << '"';
    for (char c : s) {
        if (c == '\\' || c == '"') out << '\\' << c;
        else if (c == '\n') out << "\\n";
        else if (c == '\r') out << "\\r";
        else if (c == '\t') out << "\\t";
        else out << c;
    }
    return out.str() + '"';
}
struct Packet {
    uint32_t id, src, dst;
    uint64_t offer, accepted = 0, delivered = 0;
};
struct Stats {
    uint64_t accepted = 0, delivered = 0, cycles = 0, last_delivery = 0;
    uint64_t blocked = 0, paused_blocked = 0, stable_pause_accepts = 0;
    uint64_t resumed_delivery = 0, injection_failed = 0, fc_block_ticks = 0;
    uint64_t max_live = 0, max_input = 0, max_output = 0;
    uint64_t cc_injected = 0, cw_injected = 0, max_fc_received = 0;
    uint64_t consistency_checks = 0, ni_credit_checks = 0, bridge_credit_checks = 0;
    std::array<uint64_t,4> per_source{};
};

// Independently enumerate actual storage, excluding empty ring slots and stale
// non-owning references. At the observation point all xfers and commits finished.
static std::map<uint32_t, std::string> inspect(TMultiRing& top, Stats& stats) {
    std::map<uint32_t,std::string> live;
    std::set<const NetworkFlit*> owners;
    auto add = [&](NetworkFlit* f, const std::string& where) {
        if (!f || !f->valid) return;
        require(f->Reqflit && f->Channel_type == Req_CHANNEL,
                "Unexpected non-REQ business flit at " + where);
        require(owners.insert(f).second, "Same live NetworkFlit owned twice: " + where);
        require(live.emplace(f->Reqflit->flit_txnid, where).second,
                "Duplicate live transaction ID at " + where);
    };
    auto queue = [&](const auto& q, const std::string& name) {
        require(q.size() <= q.capacity(), "Queue capacity exceeded: " + name);
        for (auto* f : q) add(f,name);
    };
    stats.injection_failed = stats.cc_injected = stats.cw_injected = 0;
    for (auto* ring : top.m_ringList) {
        for (auto& channel : ring->m_networkList) for (auto* net : channel) {
            require(net->m_currentCycle == stats.cycles, "Network clock diverged");
            for (auto* cs : net->m_csList) {
                require(cs->m_currentTime == stats.cycles, "CS clock diverged");
                auto* hw = cs->m_pCsHighWay;
                for (auto& q : hw->m_highWayBuf) queue(q,hw->m_moduleName);
                for (auto* f : hw->m_sendFlit) {
                    require(f == nullptr, "Highway retained untransferred flit");
                }
                for (auto& row : hw->m_inputFailCntList)
                    for (auto value : row) stats.injection_failed += value;
                for (auto& row : hw->m_niInputDirCnt) {
                    stats.cc_injected += row.at(0);
                    stats.cw_injected += row.at(1);
                }
                for (auto* ni : cs->m_niList) {
                    if (!ni) continue;
                    uint64_t input = 0;
                    for (auto* f : ni->m_shareBuffer) { add(f,ni->m_moduleName); input += f != nullptr; }
                    for (auto& q : ni->m_splitBuffer) { queue(q,ni->m_moduleName); input += q.size(); }
                    for (auto& q : ni->m_inputHead) { queue(q,ni->m_moduleName); input += q.size(); }
                    queue(ni->m_outputBufList,ni->m_moduleName);
                    stats.max_input = std::max(stats.max_input,input);
                    stats.max_output = std::max<uint64_t>(stats.max_output,ni->m_outputBufList.size());
                    require(ni->getCreditNum() <= ni->m_portConfig->m_splitBufferDepth, "NI credit overflow");
                    for (auto value : ni->m_splitCrdNum)
                        require(value <= ni->m_portConfig->m_splitBufferDepth, "Split credit overflow");
                    for (unsigned direction=0;direction<2;direction++) {
                        require(ni->m_splitCrdNum.at(direction) + ni->m_splitBuffer.at(direction).size() +
                                    ni->m_crdRdyTimeForSplit.at(direction).size() == ni->m_portConfig->m_splitBufferDepth,
                                "NI split slots != credits + occupied slots + pending returned credits");
                        require(ni->m_currInputBufOccu.at(direction) == ni->m_splitBuffer.at(direction).size()+ni->m_inputHead.at(direction).size(),
                                "NI input occupancy statistic disagrees with actual split/head storage");
                        stats.ni_credit_checks++;
                    }
                    require(ni->m_shareCrdNum <= ni->m_portConfig->m_shareBufferDepth,"Shared credit overflow");
                    for (auto value : ni->m_rcvFcValue)
                        stats.max_fc_received = std::max<uint64_t>(stats.max_fc_received,value);
                }
            }
        }
    }
    for (auto* bridge : top.m_bridgeList) {
        for (auto& row : bridge->m_flitToCs) for (auto* f : row) add(f,bridge->m_moduleName);
        for (auto& channel : bridge->m_flitToDevice)
            for (auto& sub : channel) for (auto& q : sub) queue(q,bridge->m_moduleName);
    }
    return live;
}

int main(int argc, char** argv) {
    std::string case_name;
    std::string initialization="raw";
    fs::path output, fixtures;
    for (int i = 1; i < argc; i += 2) {
        require(i+1 < argc, "Every argument needs a value");
        std::string key = argv[i];
        if (key == "--case") case_name=argv[i+1];
        else if (key == "--output") output=fs::absolute(argv[i+1]);
        else if (key == "--fixtures") fixtures=fs::absolute(argv[i+1]);
        else if (key == "--initialization") initialization=argv[i+1];
        else throw std::runtime_error("Unknown argument " + key);
    }
    require(!output.empty() && !fixtures.empty() && !case_name.empty(),
            "Usage: esl_wrapper --case S0|S1|S2|S3|S4|S5_off|S5_on --fixtures PATH --output PATH [--initialization raw|explicit]");
    require(initialization=="raw" || initialization=="explicit","Initialization must be raw or explicit");
    fs::create_directories(output);
    Stats stats;
    std::vector<std::string> errors;
    std::map<uint32_t,Packet> packets;
    std::ofstream events(output/"events.csv"), cycles(output/"cycles.csv");
    events << "event,cycle,id,src_cs,dst_cs,offer_cycle,accepted_cycle,latency_cycles,offer_to_delivery_cycles\n";
    cycles << "cycle,accepted,delivered,live,source_credit_blocks,ni_injection_failures,fc_block_ticks,max_input,max_output\n";
    bool fc_enabled = case_name == "S5_on";
    bool slow_sink = case_name == "S5_off" || fc_enabled;
    try {
        require(case_name == "S0" || case_name == "S1" || case_name == "S2" ||
                case_name == "S3" || case_name == "S4" || slow_sink,"Unknown case");
        std::array<std::vector<uint32_t>,4> offered;
        std::array<size_t,4> next{};
        std::string stimulus = slow_sink ? "S5" : case_name;
        std::ifstream input(fixtures.parent_path()/"stimuli"/(stimulus+".csv"));
        require(bool(input), "Stimulus file missing");
        std::string line; std::getline(input,line);
        while (std::getline(input,line)) {
            if (line.empty()) continue;
            std::replace(line.begin(),line.end(),',',' ');
            std::istringstream row(line);
            Packet p{}; require(bool(row >> p.id >> p.src >> p.dst >> p.offer),"Malformed stimulus");
            require(p.id && p.src<4 && p.dst<4 && p.src!=p.dst,"Unsupported packet fixture");
            require(packets.emplace(p.id,p).second,"Duplicate offered ID");
            offered[p.src].push_back(p.id);
        }
        std::string topology = read_text(fixtures/"topology.csv.in");
        const std::string token = "@PORT_CONFIG@", port_path = (fixtures/"ports.toml").string();
        require(port_path.find_first_of(" \t\n") == std::string::npos,
                "Original topology parser cannot safely handle whitespace in config path");
        size_t at = 0;
        while ((at=topology.find(token,at)) != std::string::npos) {
            topology.replace(at,token.size(),port_path); at += port_path.size();
        }
        { std::ofstream topo(output/"effective_topology.csv"); topo << topology; }
        fs::copy_file(fixtures.parent_path()/"stimuli"/(stimulus+".csv"),output/"stimulus.csv",fs::copy_options::overwrite_existing);
        g_soc_time = 0;
        chi_interface::TSocCfg cfg;
        cfg.m_pSocTime = &g_soc_time;
        cfg.m_cfgPath = (fixtures/(fc_enabled ? "flow_on" : "base")).string()+"/";
        std::array<std::unique_ptr<ChiModule>,4> endpoints;
        for (unsigned e=0;e<4;e++) {
            endpoints[e] = std::make_unique<ChiModule>("stimulus_cs"+std::to_string(e));
            endpoints[e]->initial_ports(1,0,{1,1,1,1});
            for (unsigned ch=0;ch<4;ch++) endpoints[e]->get_chi_port(0)->configure_receive_capacity(static_cast<chi_interface::EChannelType>(ch),4,0);
        }
        TMultiRing top("wrapper_ring",(output/"effective_topology.csv").string(),&cfg);
        for (unsigned e=0;e<4;e++)
            require(top.connectDevice(endpoints[e]->get_chi_port(0),16+e,1,chi_interface::NORMAL),"Cannot connect endpoint");
        require(top.m_ringList.size()==1 && top.m_manyBridgeList.empty() && top.m_schedulerBridgeList.empty(),
                "Harness scheduler only supports the declared single-ring fixture");
        for (auto* bridge : top.m_bridgeList) for (unsigned ch=0;ch<4;ch++) {
            auto* ni=bridge->NIs.at(0).at(ch).at(0);
            // Explicit, recorded external reset workaround for the imported
            // uninitialized bool. Raw mode preserves the original defect.
            if (initialization=="explicit") ni->m_injectFailByFc=false;
            bridge->get_chi_port(0)->configure_receive_capacity(static_cast<chi_interface::EChannelType>(ch),ni->getCreditNum(),0);
            require(ni->m_flowCtrlEn == (fc_enabled && ch==Req_CHANNEL),
                    "Effective NI flow-control enable disagrees with fixture");
        }
        std::array<uint32_t,4> grants_to_send{4,4,4,4};
        std::set<uint32_t> delivered;
        uint64_t drain_ticks=0;
        const uint64_t timeout=6000;
        for (uint64_t tick=1;tick<=timeout;tick++) {
            stats.cycles=tick; g_soc_time=static_cast<double>(tick);
            // Endpoint stimuli read only last committed state. Return one credit
            // per consumed packet, with four explicit initial receive slots.
            for (unsigned e=0;e<4;e++) {
                bool service = !slow_sink || e!=2 || tick%4==0;
                if (service && endpoints[e]->chi_check_flit(Req_CHANNEL,0,0)) {
                    CHIReqInfo req{};
                    require(endpoints[e]->chi_get_flit(Req_CHANNEL,&req,0,0),"Receive disappeared");
                    require(packets.count(req.flit_txnid),"Unexpected transaction at endpoint");
                    auto& p=packets.at(req.flit_txnid);
                    require(p.accepted && !p.delivered,"Unsent or duplicate transaction delivered");
                    require(p.dst==e && req.flit_tgtid==16+e && req.flit_srcid==16+p.src,
                            "Wrong source/target endpoint");
                    require(req.flit_addr==0x100000ULL+uint64_t(p.id)*64,"REQ payload address changed");
                    p.delivered=tick; delivered.insert(p.id);
                    stats.delivered++; stats.per_source[p.src]++; stats.last_delivery=tick;
                    if (case_name=="S3" && tick>=176) stats.resumed_delivery++;
                    grants_to_send[e]++;
                    events << "delivered," << tick << ',' << p.id << ',' << p.src << ',' << p.dst << ',' << p.offer << ',' << p.accepted << ',' << tick-p.accepted << ',' << tick-p.offer << '\n';
                }
                for (unsigned ch=1;ch<4;ch++)
                    require(!endpoints[e]->chi_check_flit(static_cast<chi_interface::EChannelType>(ch),0,0),"Unexpected response/data channel activity");
                bool pause_grant=case_name=="S3" && e==2 && tick>=48 && tick<176;
                if (grants_to_send[e] && !pause_grant) {
                    endpoints[e]->chi_send_credit(Req_CHANNEL,0,0); grants_to_send[e]--;
                }
                if (next[e] < offered[e].size()) {
                    auto& p=packets.at(offered[e][next[e]]);
                    if (tick>=p.offer) {
                        if (endpoints[e]->chi_exist_credit(Req_CHANNEL,0,0)) {
                            CHIReqInfo req{};
                            req.flit_srcid=16+p.src; req.flit_tgtid=16+p.dst;
                            req.flit_txnid=p.id; req.flit_addr=0x100000ULL+uint64_t(p.id)*64;
                            require(endpoints[e]->chi_send_req(req,0,0),"Credit-valid send rejected");
                            p.accepted=tick; next[e]++; stats.accepted++;
                            if (case_name=="S3" && tick>=144 && tick<176) stats.stable_pause_accepts++;
                            events << "accepted," << tick << ',' << p.id << ',' << p.src << ',' << p.dst << ',' << p.offer << ',' << tick << ",0,\n";
                        } else {
                            stats.blocked++;
                            if (case_name=="S3" && tick>=48 && tick<176) stats.paused_blocked++;
                        }
                    }
                }
            }
            // The original TRing methods schedule network, CS, NI, highway and
            // attached Bridge once. Do not schedule top.m_bridgeList again.
            for (auto* ring : top.m_ringList) ring->work();
            for (auto* bridge : top.m_bridgeList) for (auto& channel : bridge->NIs.at(0))
                for (auto* ni : channel) if (tick>1 && ni->m_flowCtrlEn && ni->m_injectFailByFc) stats.fc_block_ticks++;
            for (auto* ring : top.m_ringList) ring->xfer();
            CHIPort::commit_all();
            CHIPort::validate_all();
            auto live=inspect(top,stats);
            for (auto* bridge : top.m_bridgeList) for (unsigned ch=0;ch<4;ch++) {
                auto channel=static_cast<chi_interface::EChannelType>(ch);
                auto* port=bridge->get_chi_port(0);
                auto* endpoint=endpoints.at(bridge->m_portId-16)->get_chi_port(0);
                auto* ni=bridge->NIs.at(0).at(ch).at(0);
                auto reservations=port->outstanding_reservations(channel);
                require(bridge->m_credits_sent.at(ch).at(0)==reservations,
                        "Bridge original credit reservations disagree with port adapter");
                require(reservations==endpoint->peek_credit(channel)+port->ready_count(channel),
                        "Bridge reservations != source credits + committed input flits");
                require(reservations<=ni->getCreditNum(),"Bridge promises more input slots than actual NI credits");
                stats.bridge_credit_checks++;
            }
            for (auto& endpoint : endpoints) for (auto id : endpoint->get_chi_port(0)->pending_req_ids())
                require(live.emplace(id,"endpoint transport").second,"Duplicate transport transaction");
            for (auto* bridge : top.m_bridgeList) for (auto id : bridge->get_chi_port(0)->pending_req_ids())
                require(live.emplace(id,"bridge transport").second,"Duplicate bridge transport transaction");
            require(stats.accepted == stats.delivered+live.size(),"Accepted != delivered + actual live transaction count");
            for (auto& entry : packets) {
                auto& p=entry.second;
                require(live.count(p.id)==(p.accepted && !p.delivered ? 1u : 0u),"Live transaction set disagrees with acceptance ledger");
                if (p.accepted && !p.delivered) require(tick-p.accepted<4096,"Packet timeout");
            }
            stats.consistency_checks++; stats.max_live=std::max<uint64_t>(stats.max_live,live.size());
            cycles << tick << ',' << stats.accepted << ',' << stats.delivered << ',' << live.size() << ',' << stats.blocked << ',' << stats.injection_failed << ',' << stats.fc_block_ticks << ',' << stats.max_input << ',' << stats.max_output << '\n';
            // Preserve the last fully checked cycle if an imported assertion or
            // sanitizer aborts on the next tick. Host wall time is not a metric.
            events.flush(); cycles.flush();
            if (stats.delivered==packets.size() && live.empty()) drain_ticks++; else drain_ticks=0;
            if (drain_ticks>=32 && (case_name!="S3" || tick>=208)) break;
        }
        require(stats.accepted==packets.size() && stats.delivered==packets.size(),"Simulation timeout before completion");
        require(drain_ticks>=32,"No final 32-cycle empty drain window");
        if (case_name=="S1") require(stats.cc_injected && stats.cw_injected,"S1 did not exercise both ring directions");
        if (case_name=="S3") {
            require(stats.paused_blocked>0,"Pause failed to propagate source backpressure");
            require(stats.stable_pause_accepts==0,"Source still accepted during settled credit pause");
            require(stats.resumed_delivery>0,"No delivery after credits resumed");
        }
        if (case_name=="S4") require(stats.per_source[0]==128 && stats.per_source[2]==128,"Contended source did not complete");
        if (fc_enabled) {
            require(stats.max_fc_received>0,"S5_on did not receive a nonzero original local-FC message");
            require(stats.fc_block_ticks>0,"S5_on did not exercise original token-bucket blocking");
        }
        if (case_name=="S5_off")
            require(stats.max_fc_received==0 && stats.fc_block_ticks==0,"S5_off unexpectedly exercised flow control");
    } catch (const std::exception& e) { errors.push_back(e.what()); }
    uint64_t latency_sum=0, latency_max=0, application_sum=0, application_max=0;
    for (const auto& entry : packets) if (entry.second.delivered) {
        auto latency=entry.second.delivered-entry.second.accepted;
        latency_sum+=latency; latency_max=std::max(latency_max,latency);
        auto application=entry.second.delivered-entry.second.offer;
        application_sum+=application; application_max=std::max(application_max,application);
    }
    std::ofstream result(output/"result.json");
    result << "{\n  \"case\": " << json_string(case_name) << ",\n  \"status\": \"" << (errors.empty()?"pass":"fail") << "\",\n"
           << "  \"scope\": \"synthetic single-die unicast REQ transport; not calibrated hardware performance\",\n"
           << "  \"initialization\": " << json_string(initialization) << ",\n"
           << "  \"initialization_overrides\": " << (initialization=="explicit" ?
                "[{\"field\":\"TNetworkInterfaceBase.m_injectFailByFc\",\"value\":false,\"instances\":16,\"phase\":\"after connect, before first tick\"}]" : "[]") << ",\n"
           << "  \"external_port_model\": {\"endpoint_receive_slots_per_channel\":4,\"data_visibility_delay_cycles\":1,\"credit_visibility_delay_cycles\":1,\"max_returned_credits_per_channel_per_cycle\":1,\"bridge_input_credits\":\"original initial NI credit count\"},\n"
           << "  \"flow_control_enabled\": " << (fc_enabled?"true":"false") << ",\n"
           << "  \"offered\": " << packets.size() << ",\n  \"accepted\": " << stats.accepted << ",\n  \"delivered\": " << stats.delivered
           << ",\n  \"outstanding\": " << stats.accepted-stats.delivered << ",\n  \"cycles\": " << stats.cycles
           << ",\n  \"last_delivery_cycle\": " << stats.last_delivery
           << ",\n  \"mean_transport_latency_cycles\": " << (stats.delivered?double(latency_sum)/stats.delivered:0)
           << ",\n  \"max_transport_latency_cycles\": " << latency_max
           << ",\n  \"mean_offer_to_delivery_cycles\": " << (stats.delivered?double(application_sum)/stats.delivered:0)
           << ",\n  \"max_offer_to_delivery_cycles\": " << application_max
           << ",\n  \"source_credit_block_cycles\": " << stats.blocked
           << ",\n  \"pause_source_credit_block_cycles\": " << stats.paused_blocked
           << ",\n  \"settled_pause_accepts\": " << stats.stable_pause_accepts
           << ",\n  \"deliveries_after_resume\": " << stats.resumed_delivery
           << ",\n  \"ni_injection_failures\": " << stats.injection_failed
           << ",\n  \"fc_block_observations\": " << stats.fc_block_ticks
           << ",\n  \"max_received_fc_level\": " << stats.max_fc_received
           << ",\n  \"max_live_packets\": " << stats.max_live
           << ",\n  \"max_ni_input_occupancy\": " << stats.max_input
           << ",\n  \"max_ni_output_occupancy\": " << stats.max_output
           << ",\n  \"cc_injections\": " << stats.cc_injected << ",\n  \"cw_injections\": " << stats.cw_injected
           << ",\n  \"independent_conservation_checks\": " << stats.consistency_checks
           << ",\n  \"ni_slot_credit_checks\": " << stats.ni_credit_checks
           << ",\n  \"bridge_credit_checks\": " << stats.bridge_credit_checks
           << ",\n  \"delivered_by_source\": [" << stats.per_source[0] << ',' << stats.per_source[1] << ',' << stats.per_source[2] << ',' << stats.per_source[3]
           << "],\n  \"errors\": [";
    for (size_t i=0;i<errors.size();i++) result << (i?", ":"") << json_string(errors[i]);
    result << "]\n}\n";
    std::cout << case_name << ": " << (errors.empty()?"PASS":"FAIL") << " accepted=" << stats.accepted << " delivered=" << stats.delivered << " cycles=" << stats.cycles << '\n';
    for (const auto& error : errors) std::cerr << error << '\n';
    return errors.empty()?0:1;
}

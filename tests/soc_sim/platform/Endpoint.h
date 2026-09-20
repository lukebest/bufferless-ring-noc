#pragma once
#include "Afifo.h"
#include "CHIPort.h"
#include "ChiModule.h"
#include "TDaw.h++"
#include <cstdint>
#include <deque>
#include <string>
#include <type_traits>
#include <unordered_map>
#include <vector>

namespace soc_sim {

// Per-tick DAT tokens matching 3DIO mux egress (1 flit/link/tick), plus a
// bottom-NoC DAT occupancy cap. The reconstructed bufferless ring has no
// end-to-end DAT credit loop; unconstrained 8-beat/512-os inject fills
// ChangeRing output buffers and livelocks.
inline uint32_t g_cross_dat_tokens = 0;
inline uint32_t g_bottom_dat_inflight = 0;
inline uint32_t g_bottom_dat_cap = 48;
inline uint32_t g_bottom_dat_in[2] = {0, 0};
inline uint32_t g_bottom_dat_cap_each = 48;
inline uint32_t g_bottom_req_in[2] = {0, 0};
inline uint32_t g_bottom_req_cap_each = 48;

inline int bottom_dat_idx(uint32_t die_id) {
    if (die_id < 12) return -1;
    int idx = static_cast<int>(die_id - 12);
    return idx < 2 ? idx : -1;
}
inline bool bottom_dat_can_inject(uint32_t die_id) {
    int idx = bottom_dat_idx(die_id);
    if (idx < 0) return g_bottom_dat_inflight < g_bottom_dat_cap;
    return g_bottom_dat_in[idx] < g_bottom_dat_cap_each;
}
inline void bottom_dat_add(uint32_t die_id, int delta) {
    if (delta > 0) ++g_bottom_dat_inflight;
    else if (g_bottom_dat_inflight) --g_bottom_dat_inflight;
    int idx = bottom_dat_idx(die_id);
    if (idx < 0) return;
    if (delta > 0) ++g_bottom_dat_in[idx];
    else if (g_bottom_dat_in[idx]) --g_bottom_dat_in[idx];
}
inline bool bottom_req_can_inject(uint32_t die_id) {
    int idx = bottom_dat_idx(die_id);
    if (idx < 0) return true;
    return g_bottom_req_in[idx] < g_bottom_req_cap_each;
}
inline void bottom_req_add(uint32_t die_id, int delta) {
    int idx = bottom_dat_idx(die_id);
    if (idx < 0) return;
    if (delta > 0) ++g_bottom_req_in[idx];
    else if (g_bottom_req_in[idx]) --g_bottom_req_in[idx];
}

enum class EndpointRole { Aic, Coc, Ha, Dio, Sllc, Stars, Other };

struct PendingReply {
    uint64_t ready_tick = 0;
    uint32_t dat_beats = 0;
    bool send_rsp = false;
    chi_interface::CHIReqInfo req{};
};

class Endpoint : public chi_public_modules::ChiModule {
 public:
    EndpointRole role = EndpointRole::Other;
    uint32_t die_id = 0;
    uint32_t raw_port = 0;
    uint32_t encoded_port = 0;
    uint32_t freq_div = 1;
    uint32_t ha_service_delay = 8;
    uint32_t service_delay = 8;
    uint32_t beats_per_txn = 1;
    bool responder = false;
    uint64_t rx_req = 0, rx_rsp = 0, rx_snp = 0, rx_dat = 0;
    uint64_t tx_req = 0, tx_rsp = 0, tx_snp = 0, tx_dat = 0;
    uint64_t credit_grants = 0;
    uint64_t blocked_sends = 0;
    std::deque<chi_interface::CHIReqInfo> ingress_req;
    std::deque<chi_interface::CHIRspInfo> ingress_rsp;
    std::deque<chi_interface::CHISnpInfo> ingress_snp;
    std::deque<chi_interface::CHIDatInfo> ingress_dat;
    std::deque<PendingReply> replies;
    std::deque<uint32_t> completed_txns;
    std::deque<uint32_t> completed_dat;
    std::deque<uint32_t> completed_snp;
    std::unordered_map<uint32_t, uint32_t> write_beats_left;
    std::unordered_map<uint32_t, uint32_t> early_write_dat;

    Endpoint(std::string name, EndpointRole r, uint32_t die, uint32_t raw, uint32_t encoded,
             const std::vector<uint32_t>& subs)
        : ChiModule(std::move(name)), role(r), die_id(die), raw_port(raw), encoded_port(encoded) {
        initial_ports(1, 0, subs);
    }

    chi_interface::CHIPort* port() { return get_chi_port(0); }

    void configure_all_capacity(uint32_t cap) {
        for (uint32_t ch = 0; ch < 4; ++ch) {
            auto channel = static_cast<chi_interface::EChannelType>(ch);
            for (uint32_t sub = 0; sub < port()->sub_count(channel); ++sub)
                port()->configure_receive_capacity(channel, cap, sub);
        }
    }

    static void reset_route(chi_interface::CHIFlitFields& f) {
        f.flit_router = {};
        f.m_isVringDetour = false;
        f.ctrl = {};
    }

    template <class T>
    void accept_ingress(T flit) {
        reset_route(flit);
        if constexpr (std::is_same_v<T, chi_interface::CHIReqInfo>) ingress_req.push_back(flit);
        if constexpr (std::is_same_v<T, chi_interface::CHIRspInfo>) ingress_rsp.push_back(flit);
        if constexpr (std::is_same_v<T, chi_interface::CHISnpInfo>) ingress_snp.push_back(flit);
        if constexpr (std::is_same_v<T, chi_interface::CHIDatInfo>) ingress_dat.push_back(flit);
    }

    bool try_send_req(chi_interface::CHIReqInfo flit) {
        reset_route(flit);
        if ((role == EndpointRole::Dio && die_id >= 12 && !bottom_req_can_inject(die_id)) ||
            !chi_exist_credit(chi_interface::Req_CHANNEL)) {
            ++blocked_sends;
            return false;
        }
        chi_send_req(flit);
        ++tx_req;
        if (role == EndpointRole::Dio && die_id >= 12) bottom_req_add(die_id, 1);
        return true;
    }
    bool try_send_rsp(chi_interface::CHIRspInfo flit) {
        reset_route(flit);
        if (!chi_exist_credit(chi_interface::Rsp_CHANNEL)) {
            ++blocked_sends;
            return false;
        }
        chi_send_rsp(flit);
        ++tx_rsp;
        return true;
    }
    bool try_send_snp(chi_interface::CHISnpInfo flit) {
        reset_route(flit);
        if (!chi_exist_credit(chi_interface::Snp_CHANNEL)) {
            ++blocked_sends;
            return false;
        }
        chi_send_snp(flit);
        ++tx_snp;
        return true;
    }
    bool try_send_dat(chi_interface::CHIDatInfo flit) {
        reset_route(flit);
        if (!chi_exist_credit(chi_interface::Dat_CHANNEL)) {
            ++blocked_sends;
            return false;
        }
        chi_send_dat(flit);
        ++tx_dat;
        if (role == EndpointRole::Dio && die_id >= 12) bottom_dat_add(die_id, 1);
        return true;
    }

    void work_phase() override {
        drain_noc();
        service_replies();
        grant_credits();
    }

 private:
    static constexpr uint32_t kWriteOp = 1;

    void grant_credits() {
        for (uint32_t ch = 0; ch < 4; ++ch) {
            auto channel = static_cast<chi_interface::EChannelType>(ch);
            for (uint32_t sub = 0; sub < port()->sub_count(channel); ++sub) {
                if (port()->outstanding_reservations(channel, sub) < 512) {
                    try {
                        chi_send_credit(channel, 0, sub);
                        ++credit_grants;
                    } catch (...) {
                    }
                }
            }
        }
    }

    void enqueue_read_reply(const chi_interface::CHIReqInfo& req) {
        PendingReply reply;
        reply.ready_tick = static_cast<uint64_t>(g_soc_time) + service_delay;
        reply.dat_beats = req.flit_paid ? req.flit_paid : beats_per_txn;
        if (!reply.dat_beats) reply.dat_beats = 1;
        reply.req = req;
        replies.push_back(reply);
    }

    void enqueue_write_comp(const chi_interface::CHIReqInfo& req) {
        PendingReply reply;
        reply.ready_tick = static_cast<uint64_t>(g_soc_time) + service_delay;
        reply.send_rsp = true;
        reply.req = req;
        replies.push_back(reply);
    }

    void drain_noc() {
        chi_interface::CHIReqInfo req{};
        chi_interface::CHIRspInfo rsp{};
        chi_interface::CHISnpInfo snp{};
        chi_interface::CHIDatInfo dat{};
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Req_CHANNEL); ++sub) {
            while (chi_get_flit(chi_interface::Req_CHANNEL, &req, 0, sub)) {
                ++rx_req;
                if (role == EndpointRole::Ha || responder) {
                    if (role == EndpointRole::Ha) bottom_req_add(die_id, -1);
                    if (req.flit_opcode == kWriteOp) {
                        uint32_t beats = req.flit_paid ? req.flit_paid : beats_per_txn;
                        if (!beats) beats = 1;
                        auto early = early_write_dat.find(req.flit_txnid);
                        uint32_t already = early == early_write_dat.end() ? 0 : early->second;
                        if (early != early_write_dat.end()) early_write_dat.erase(early);
                        if (already >= beats) {
                            enqueue_write_comp(req);
                        } else {
                            write_beats_left[req.flit_txnid] = beats - already;
                        }
                    } else {
                        enqueue_read_reply(req);
                    }
                } else if (role == EndpointRole::Dio || role == EndpointRole::Sllc) {
                    ingress_req.push_back(req);
                }
            }
        }
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Rsp_CHANNEL); ++sub) {
            while (chi_get_flit(chi_interface::Rsp_CHANNEL, &rsp, 0, sub)) {
                ++rx_rsp;
                if ((role == EndpointRole::Aic || role == EndpointRole::Coc) && !responder)
                    completed_txns.push_back(rsp.flit_txnid);
                else if (role == EndpointRole::Dio || role == EndpointRole::Sllc)
                    ingress_rsp.push_back(rsp);
            }
        }
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Snp_CHANNEL); ++sub) {
            while (chi_get_flit(chi_interface::Snp_CHANNEL, &snp, 0, sub)) {
                ++rx_snp;
                if ((role == EndpointRole::Aic || role == EndpointRole::Coc) && !responder)
                    completed_snp.push_back(snp.flit_txnid);
                else if (role == EndpointRole::Dio || role == EndpointRole::Sllc)
                    ingress_snp.push_back(snp);
            }
        }
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Dat_CHANNEL); ++sub) {
            while (chi_get_flit(chi_interface::Dat_CHANNEL, &dat, 0, sub)) {
                ++rx_dat;
                if (role == EndpointRole::Ha || responder) {
                    if (role == EndpointRole::Ha) bottom_dat_add(die_id, -1);
                    auto it = write_beats_left.find(dat.flit_txnid);
                    if (it != write_beats_left.end()) {
                        if (it->second) --it->second;
                        if (it->second == 0) {
                            chi_interface::CHIReqInfo req{};
                            req.flit_srcid = dat.flit_srcid;
                            req.flit_tgtid = dat.flit_tgtid;
                            req.flit_txnid = dat.flit_txnid;
                            req.flit_addr = dat.flit_addr;
                            enqueue_write_comp(req);
                            write_beats_left.erase(it);
                        }
                    } else {
                        ++early_write_dat[dat.flit_txnid];
                    }
                } else if (role == EndpointRole::Dio && die_id >= 12) {
                    bottom_dat_add(die_id, -1);
                    ingress_dat.push_back(dat);
                } else if (role == EndpointRole::Aic || (role == EndpointRole::Coc && !responder)) {
                    completed_dat.push_back(dat.flit_txnid);
                } else if (role == EndpointRole::Dio || role == EndpointRole::Sllc) {
                    ingress_dat.push_back(dat);
                }
            }
        }
    }

    void service_replies() {
        uint64_t now = static_cast<uint64_t>(g_soc_time);
        std::deque<PendingReply> keep;
        while (!replies.empty()) {
            auto reply = replies.front();
            replies.pop_front();
            if (reply.ready_tick > now) {
                keep.push_back(reply);
                continue;
            }
            bool stalled = false;
            if (reply.send_rsp) {
                if (!chi_exist_credit(chi_interface::Rsp_CHANNEL)) {
                    stalled = true;
                } else {
                    chi_interface::CHIRspInfo rsp{};
                    rsp.flit_srcid = encoded_port;
                    rsp.flit_tgtid = reply.req.flit_srcid;
                    rsp.flit_txnid = reply.req.flit_txnid;
                    rsp.flit_addr = reply.req.flit_addr;
                    reset_route(rsp);
                    chi_send_rsp(rsp);
                    ++tx_rsp;
                    reply.send_rsp = false;
                }
            }
            if (!stalled && reply.dat_beats) {
                const bool gate_bottom = role == EndpointRole::Ha &&
                    (!g_cross_dat_tokens || !bottom_dat_can_inject(die_id));
                if (gate_bottom || !chi_exist_credit(chi_interface::Dat_CHANNEL)) {
                    stalled = true;
                } else {
                    chi_interface::CHIDatInfo dat{};
                    dat.flit_srcid = encoded_port;
                    dat.flit_tgtid = reply.req.flit_srcid;
                    dat.flit_txnid = reply.req.flit_txnid;
                    dat.flit_addr = reply.req.flit_addr;
                    reset_route(dat);
                    chi_send_dat(dat);
                    ++tx_dat;
                    --reply.dat_beats;
                    if (role == EndpointRole::Ha) {
                        bottom_dat_add(die_id, 1);
                        if (g_cross_dat_tokens) --g_cross_dat_tokens;
                    }
                }
            }
            if (reply.send_rsp || reply.dat_beats) keep.push_back(reply);
        }
        replies.swap(keep);
    }
};

} // namespace soc_sim

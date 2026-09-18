#pragma once
#include "Afifo.h"
#include "CHIPort.h"
#include "ChiModule.h"
#include "TDaw.h++"
#include <cstdint>
#include <deque>
#include <string>
#include <type_traits>
#include <vector>

namespace soc_sim {

enum class EndpointRole { Aic, Coc, Ha, Dio, Sllc, Stars, Other };

struct PendingReply {
    uint64_t ready_tick = 0;
    bool send_rsp = false;
    bool send_dat = false;
    bool send_snp = false;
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
    // HA→3DIO SNP/RSP cannot use TBridge:393 (null flit_addr) or the observed
    // V-ring wrap of device-injected SNP. Mux carries the reverse hop.
    std::deque<chi_interface::CHISnpInfo> reverse_q;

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
        if (!chi_exist_credit(chi_interface::Req_CHANNEL)) {
            ++blocked_sends;
            return false;
        }
        chi_send_req(flit);
        ++tx_req;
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
        return true;
    }

    void work_phase() override {
        drain_noc();
        service_replies();
        flush_ingress();
        grant_credits();
    }

 private:
    void grant_credits() {
        for (uint32_t ch = 0; ch < 4; ++ch) {
            auto channel = static_cast<chi_interface::EChannelType>(ch);
            for (uint32_t sub = 0; sub < port()->sub_count(channel); ++sub) {
                if (port()->outstanding_reservations(channel, sub) < 8) {
                    try {
                        chi_send_credit(channel, 0, sub);
                        ++credit_grants;
                    } catch (...) {
                    }
                }
            }
        }
    }

    void drain_noc() {
        chi_interface::CHIReqInfo req{};
        chi_interface::CHIRspInfo rsp{};
        chi_interface::CHISnpInfo snp{};
        chi_interface::CHIDatInfo dat{};
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Req_CHANNEL); ++sub) {
            while (chi_get_flit(chi_interface::Req_CHANNEL, &req, 0, sub)) {
                ++rx_req;
                if (role == EndpointRole::Ha) {
                    chi_interface::CHISnpInfo snp{};
                    snp.flit_srcid = encoded_port;
                    snp.flit_tgtid = req.flit_srcid;
                    snp.flit_txnid = req.flit_txnid;
                    snp.flit_addr = req.flit_addr;
                    reset_route(snp);
                    reverse_q.push_back(snp);
                } else if (role == EndpointRole::Aic || role == EndpointRole::Coc) {
                    completed_txns.push_back(req.flit_txnid);
                } else if (role == EndpointRole::Dio || role == EndpointRole::Sllc) {
                    ingress_req.push_back(req);
                }
            }
        }
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Rsp_CHANNEL); ++sub) {
            while (chi_get_flit(chi_interface::Rsp_CHANNEL, &rsp, 0, sub)) {
                ++rx_rsp;
                if (role == EndpointRole::Aic || role == EndpointRole::Coc) completed_txns.push_back(rsp.flit_txnid);
                else if (role == EndpointRole::Dio || role == EndpointRole::Sllc) ingress_rsp.push_back(rsp);
            }
        }
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Snp_CHANNEL); ++sub) {
            while (chi_get_flit(chi_interface::Snp_CHANNEL, &snp, 0, sub)) {
                ++rx_snp;
                if (role == EndpointRole::Aic || role == EndpointRole::Coc) {
                    completed_snp.push_back(snp.flit_txnid);
                } else if (role == EndpointRole::Dio || role == EndpointRole::Sllc) {
                    ingress_snp.push_back(snp);
                }
            }
        }
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Dat_CHANNEL); ++sub) {
            while (chi_get_flit(chi_interface::Dat_CHANNEL, &dat, 0, sub)) {
                ++rx_dat;
                if (role == EndpointRole::Aic || role == EndpointRole::Coc) completed_dat.push_back(dat.flit_txnid);
                else if (role == EndpointRole::Dio || role == EndpointRole::Sllc) ingress_dat.push_back(dat);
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
            bool progress = true;
            if (reply.send_rsp) {
                if (!chi_exist_credit(chi_interface::Rsp_CHANNEL)) {
                    progress = false;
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
            if (progress && reply.send_dat) {
                if (!chi_exist_credit(chi_interface::Dat_CHANNEL)) {
                    progress = false;
                } else {
                    chi_interface::CHIDatInfo dat{};
                    dat.flit_srcid = encoded_port;
                    dat.flit_tgtid = reply.req.flit_srcid;
                    dat.flit_txnid = reply.req.flit_txnid;
                    dat.flit_addr = reply.req.flit_addr;
                    reset_route(dat);
                    chi_send_dat(dat);
                    ++tx_dat;
                    reply.send_dat = false;
                }
            }
            if (progress && reply.send_snp) {
                if (!chi_exist_credit(chi_interface::Snp_CHANNEL)) {
                    progress = false;
                } else {
                    chi_interface::CHISnpInfo snp{};
                    snp.flit_srcid = encoded_port;
                    snp.flit_tgtid = reply.req.flit_srcid;
                    snp.flit_txnid = reply.req.flit_txnid;
                    snp.flit_addr = reply.req.flit_addr;
                    reset_route(snp);
                    chi_send_snp(snp);
                    ++tx_snp;
                    reply.send_snp = false;
                }
            }
            if (reply.send_rsp || reply.send_dat || reply.send_snp) keep.push_back(reply);
        }
        replies.swap(keep);
    }

    void flush_ingress() {
        // Dio/Sllc ingress is consumed by Mux3dio, not injected back here.
        (void)0;
    }
};

} // namespace soc_sim

#pragma once
#include "Afifo.h"
#include "CHIPort.h"
#include "ChiModule.h"
#include "TDaw.h++"
#include <cstdint>
#include <deque>
#include <string>
#include <unordered_map>
#include <vector>

namespace soc_sim {

// Simulation step is only the time base. Each device runs on its own clock.
inline constexpr double kSimStepNs = 0.2;
inline constexpr double kTopNocPeriodNs = 0.4;          // noc_setup 9.1, 2.5 GHz
inline constexpr double kBottomNocPeriodNs = 1.0 / 1.8; // noc_setup 9.2, 1.8 GHz
inline constexpr double kAicPeriodNs = 1.0 / 1.5;       // TopologyAndIDMap aic_clk
inline constexpr double kHaPeriodNs = 1.0 / 1.8;        // bottom hha_clk; hardware_setup also says 2.2
inline constexpr double kMuxPeriodNs = 0.4;             // mux3dio p_frequency 2.5
inline constexpr double kAicBandwidthBPerNs = 600.0;    // hardware_setup 1.3, GB/s == B/ns
inline constexpr double kHaBandwidthBPerNs = 134.0;     // hardware_setup 2.2, per HA instance
inline constexpr uint32_t kHaTrackers = 512;            // hardware_setup 2.7 p_req_mem_size
inline constexpr uint32_t kDioBuffer = 5;               // noc_setup mux3dio rx/tx buffer
inline constexpr uint32_t kTerminalRx = 4;              // esl_wrapper contract; no AIC RX depth in the docs
inline constexpr uint32_t kBeatBytes = 64;              // top ai_flit_min_size

enum class EndpointRole { Aic, Coc, Ha, Dio, Sllc, Stars, Other };

struct PendingReply {
    double ready_ns = 0;
    uint32_t dat_beats = 0;
    bool send_rsp = false;
    chi_interface::CHIReqInfo req{};
};

struct HeldReq {
    double ready_ns = 0;
    chi_interface::CHIReqInfo req{};
};

class Endpoint : public chi_public_modules::ChiModule {
 public:
    EndpointRole role = EndpointRole::Other;
    uint32_t die_id = 0;
    uint32_t raw_port = 0;
    uint32_t encoded_port = 0;
    uint32_t beats_per_txn = 1;
    bool clock_due = true;
    uint64_t rx_req = 0, rx_rsp = 0, rx_snp = 0, rx_dat = 0;
    uint64_t tx_req = 0, tx_rsp = 0, tx_snp = 0, tx_dat = 0;
    uint64_t credit_grants = 0;
    uint64_t blocked_sends = 0;
    double rd_bw = 0;
    double wr_bw = 0;
    std::deque<chi_interface::CHIReqInfo> ingress_req;
    std::deque<chi_interface::CHIRspInfo> ingress_rsp;
    std::deque<chi_interface::CHISnpInfo> ingress_snp;
    std::deque<chi_interface::CHIDatInfo> ingress_dat;

    Endpoint(std::string name, EndpointRole r, uint32_t die, uint32_t raw, uint32_t encoded,
             const std::vector<uint32_t>& subs)
        : ChiModule(std::move(name)), role(r), die_id(die), raw_port(raw), encoded_port(encoded) {
        initial_ports(1, 0, subs);
    }

    chi_interface::CHIPort* port() { return get_chi_port(0); }

    void configure_rx() {
        uint32_t rx[4] = {kTerminalRx, kTerminalRx, kTerminalRx, kTerminalRx};
        if (role == EndpointRole::Ha) {
            // hardware_setup 2.6 RX: req 10, rsp 13, snp 10, dat 13
            rx[0] = 10;
            rx[1] = 13;
            rx[2] = 10;
            rx[3] = 13;
        } else if (role == EndpointRole::Dio) {
            rx[0] = rx[1] = rx[2] = rx[3] = kDioBuffer;
        }
        for (uint32_t ch = 0; ch < 4; ++ch) {
            auto channel = static_cast<chi_interface::EChannelType>(ch);
            for (uint32_t sub = 0; sub < port()->sub_count(channel); ++sub)
                port()->configure_receive_capacity(channel, rx[ch], sub);
            rx_depth_[ch] = rx[ch];
        }
        if (role == EndpointRole::Ha) {
            // hardware_setup 2.6 TX
            tx_depth_[0] = 17;
            tx_depth_[1] = 16;
            tx_depth_[2] = 16;
            tx_depth_[3] = 20;
        }
    }

    void refill_bw() {
        const double step = kSimStepNs;
        if (role == EndpointRole::Aic) {
            rd_bw += step * kAicBandwidthBPerNs;
            wr_bw += step * kAicBandwidthBPerNs;
        } else if (role == EndpointRole::Ha) {
            rd_bw += step * kHaBandwidthBPerNs;
            wr_bw += step * kHaBandwidthBPerNs;
        } else {
            return;
        }
        const double cap_ns = (role == EndpointRole::Aic) ? kAicPeriodNs * 4 : kHaPeriodNs * 4;
        const double rate = (role == EndpointRole::Aic) ? kAicBandwidthBPerNs : kHaBandwidthBPerNs;
        const double cap = rate * cap_ns;
        if (rd_bw > cap) rd_bw = cap;
        if (wr_bw > cap) wr_bw = cap;
    }

    bool take_rd(uint32_t bytes) {
        if (rd_bw + 1e-9 < bytes) return false;
        rd_bw -= bytes;
        return true;
    }
    bool take_wr(uint32_t bytes) {
        if (wr_bw + 1e-9 < bytes) return false;
        wr_bw -= bytes;
        return true;
    }

    static void reset_route(chi_interface::CHIFlitFields& f) {
        f.flit_router = {};
        f.m_isVringDetour = false;
        f.ctrl = {};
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
        if (!clock_due) return;
        drain_noc();
        service_replies();
        grant_credits();
    }

    uint32_t tracked() const {
        return static_cast<uint32_t>(held_.size() + replies_.size() + write_beats_left_.size());
    }

 private:
    static constexpr uint32_t kWriteOp = 1;
    uint32_t rx_depth_[4] = {kTerminalRx, kTerminalRx, kTerminalRx, kTerminalRx};
    uint32_t tx_depth_[4] = {64, 64, 64, 64};
    std::deque<HeldReq> held_;
    std::deque<PendingReply> replies_;
    std::unordered_map<uint32_t, uint32_t> write_beats_left_;
    std::unordered_map<uint32_t, uint32_t> early_write_dat_;

    static double ha_delay_ns(uint32_t channel) {
        // hardware_setup 2.8, HA cycles. HBM access latency is not in the docs (0).
        static const uint32_t cycles[4] = {9, 2, 7, 2};
        return cycles[channel] * kHaPeriodNs;
    }

    uint32_t ingress_size(uint32_t ch) const {
        if (ch == 0) return static_cast<uint32_t>(ingress_req.size());
        if (ch == 1) return static_cast<uint32_t>(ingress_rsp.size());
        if (ch == 2) return static_cast<uint32_t>(ingress_snp.size());
        return static_cast<uint32_t>(ingress_dat.size());
    }

    uint32_t tx_queued(uint32_t ch) const {
        if (ch == chi_interface::Dat_CHANNEL) {
            uint32_t n = 0;
            for (const auto& r : replies_) n += r.dat_beats;
            return n;
        }
        if (ch == chi_interface::Rsp_CHANNEL) {
            uint32_t n = 0;
            for (const auto& r : replies_) n += r.send_rsp ? 1 : 0;
            return n;
        }
        return 0;
    }

    void grant_credits() {
        for (uint32_t ch = 0; ch < 4; ++ch) {
            auto channel = static_cast<chi_interface::EChannelType>(ch);
            for (uint32_t sub = 0; sub < port()->sub_count(channel); ++sub) {
                const uint64_t reserved = port()->outstanding_reservations(channel, sub);
                uint32_t held = ingress_size(ch) + port()->ready_count(channel, sub);
                if (role == EndpointRole::Ha && ch == chi_interface::Req_CHANNEL &&
                    tracked() >= kHaTrackers)
                    continue;
                if (held >= rx_depth_[ch] || reserved >= rx_depth_[ch]) continue;
                try {
                    chi_send_credit(channel, 0, sub);
                    ++credit_grants;
                } catch (...) {
                }
            }
        }
    }

    void accept_read(const chi_interface::CHIReqInfo& req) {
        HeldReq held;
        held.req = req;
        held.ready_ns = g_soc_time + ha_delay_ns(chi_interface::Req_CHANNEL);
        held_.push_back(held);
    }

    void accept_write_req(const chi_interface::CHIReqInfo& req) {
        uint32_t beats = req.flit_paid ? req.flit_paid : beats_per_txn;
        if (!beats) beats = 1;
        auto early = early_write_dat_.find(req.flit_txnid);
        if (early != early_write_dat_.end()) {
            beats = beats > early->second ? beats - early->second : 0;
            early_write_dat_.erase(early);
        }
        if (beats) write_beats_left_[req.flit_txnid] = beats;
        else enqueue_write_comp(req);
    }

    void enqueue_write_comp(const chi_interface::CHIReqInfo& req) {
        PendingReply reply;
        reply.ready_ns = g_soc_time + ha_delay_ns(chi_interface::Rsp_CHANNEL);
        reply.send_rsp = true;
        reply.req = req;
        replies_.push_back(reply);
    }

    void promote_held() {
        std::deque<HeldReq> keep;
        while (!held_.empty()) {
            auto held = held_.front();
            held_.pop_front();
            if (held.ready_ns > g_soc_time) {
                keep.push_back(held);
                continue;
            }
            if (held.req.flit_opcode == kWriteOp) {
                accept_write_req(held.req);
                continue;
            }
            uint32_t beats = held.req.flit_paid ? held.req.flit_paid : beats_per_txn;
            if (!beats) beats = 1;
            if (tx_queued(chi_interface::Dat_CHANNEL) + beats > tx_depth_[chi_interface::Dat_CHANNEL]) {
                keep.push_back(held);
                continue;
            }
            PendingReply reply;
            reply.ready_ns = g_soc_time;
            reply.dat_beats = beats;
            reply.req = held.req;
            replies_.push_back(reply);
        }
        held_.swap(keep);
    }

    void drain_noc() {
        chi_interface::CHIReqInfo req{};
        chi_interface::CHIRspInfo rsp{};
        chi_interface::CHISnpInfo snp{};
        chi_interface::CHIDatInfo dat{};
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Req_CHANNEL); ++sub) {
            while ((role != EndpointRole::Dio && role != EndpointRole::Sllc ||
                    ingress_req.size() < rx_depth_[0]) &&
                   chi_get_flit(chi_interface::Req_CHANNEL, &req, 0, sub)) {
                ++rx_req;
                if (role == EndpointRole::Ha) {
                    accept_read(req);
                } else if (role == EndpointRole::Dio || role == EndpointRole::Sllc) {
                    ingress_req.push_back(req);
                }
            }
        }
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Rsp_CHANNEL); ++sub) {
            while ((role != EndpointRole::Dio && role != EndpointRole::Sllc ||
                    ingress_rsp.size() < rx_depth_[1]) &&
                   chi_get_flit(chi_interface::Rsp_CHANNEL, &rsp, 0, sub)) {
                ++rx_rsp;
                if (role == EndpointRole::Aic || role == EndpointRole::Coc)
                    completed_rsp_.push_back(rsp.flit_txnid);
                else if (role == EndpointRole::Dio || role == EndpointRole::Sllc)
                    ingress_rsp.push_back(rsp);
            }
        }
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Snp_CHANNEL); ++sub) {
            while ((role != EndpointRole::Dio && role != EndpointRole::Sllc ||
                    ingress_snp.size() < rx_depth_[2]) &&
                   chi_get_flit(chi_interface::Snp_CHANNEL, &snp, 0, sub)) {
                ++rx_snp;
                if (role == EndpointRole::Aic || role == EndpointRole::Coc)
                    completed_snp_.push_back(snp.flit_txnid);
                else if (role == EndpointRole::Dio || role == EndpointRole::Sllc)
                    ingress_snp.push_back(snp);
            }
        }
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Dat_CHANNEL); ++sub) {
            while ((role != EndpointRole::Dio && role != EndpointRole::Sllc ||
                    ingress_dat.size() < rx_depth_[3]) &&
                   chi_get_flit(chi_interface::Dat_CHANNEL, &dat, 0, sub)) {
                ++rx_dat;
                if (role == EndpointRole::Ha) {
                    auto it = write_beats_left_.find(dat.flit_txnid);
                    if (it != write_beats_left_.end()) {
                        if (it->second) --it->second;
                        if (it->second == 0) {
                            chi_interface::CHIReqInfo done{};
                            done.flit_srcid = dat.flit_srcid;
                            done.flit_tgtid = dat.flit_tgtid;
                            done.flit_txnid = dat.flit_txnid;
                            done.flit_addr = dat.flit_addr;
                            enqueue_write_comp(done);
                            write_beats_left_.erase(it);
                        }
                    } else {
                        ++early_write_dat_[dat.flit_txnid];
                    }
                } else if (role == EndpointRole::Aic || role == EndpointRole::Coc) {
                    completed_dat_.push_back(dat.flit_txnid);
                } else if (role == EndpointRole::Dio || role == EndpointRole::Sllc) {
                    ingress_dat.push_back(dat);
                }
            }
        }
        if (role == EndpointRole::Ha) promote_held();
    }

    void service_replies() {
        if (role != EndpointRole::Ha && role != EndpointRole::Coc) return;
        std::deque<PendingReply> keep;
        while (!replies_.empty()) {
            auto reply = replies_.front();
            replies_.pop_front();
            if (reply.ready_ns > g_soc_time) {
                keep.push_back(reply);
                continue;
            }
            bool stalled = false;
            if (reply.send_rsp) {
                if (tx_queued(chi_interface::Rsp_CHANNEL) > tx_depth_[chi_interface::Rsp_CHANNEL] ||
                    !chi_exist_credit(chi_interface::Rsp_CHANNEL)) {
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
                if (!chi_exist_credit(chi_interface::Dat_CHANNEL) || !take_rd(kBeatBytes)) {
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
                }
            }
            if (reply.send_rsp || reply.dat_beats) keep.push_back(reply);
        }
        replies_.swap(keep);
    }

 public:
    std::deque<uint32_t> completed_rsp_;
    std::deque<uint32_t> completed_dat_;
    std::deque<uint32_t> completed_snp_;
};

} // namespace soc_sim
